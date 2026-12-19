"""The code graph of a project, built without a model: entry points (routes,
error handlers, hooks, mains, commands, app factories, tests), calls resolved
inside the project, calls on error paths and the status codes a unit can
produce, data (module names, SQL tables, env vars, session/g/config keys,
opened files) and references to project files (templates, template ->
template, url_for endpoints). Then, for each unit, who calls it and which
entry points reach it.

Python only, by `ast`; other files are leaves, except templates, whose
`{% extends/include/import %}` and `url_for(...)` are read. The ideas come
from aiblob/analyze.py (tree-sitter there): its entry kinds, error paths,
sql_tables and file-literal matching. Keyed by the unit ids of
concepts.scan(); one graph per project, its per-file facts cached by content
hash in `.aic/concepts/graph.json`. See DESIGN.md "Concept programming" and
PROTOCOL.md "Concepts".
"""
import ast
import collections
import hashlib
import json
import os
import posixpath
import re

from . import markup, paths, style

VERSION = 3
ROUTE_VERBS = {"route", "get", "post", "put", "delete", "patch"}
HOOKS = {"before_request", "after_request", "teardown_request", "before_app_request", "after_app_request",
         "teardown_app_request", "teardown_appcontext", "before_first_request", "context_processor",
         "app_context_processor", "url_value_preprocessor", "url_defaults"}
HANDLERS = {"errorhandler", "app_errorhandler"}
ERROR_CALLEES = {"abort", "error", "exception", "warning", "critical", "fail", "flash"}
HTTP_ERRORS = {"BadRequest": 400, "Unauthorized": 401, "Forbidden": 403, "NotFound": 404, "MethodNotAllowed": 405,
               "NotAcceptable": 406, "Conflict": 409, "Gone": 410, "RequestEntityTooLarge": 413,
               "UnsupportedMediaType": 415, "UnprocessableEntity": 422, "TooManyRequests": 429,
               "InternalServerError": 500, "ServiceUnavailable": 503, "HTTPException": None}
FRAMEWORK = {"Flask", "Quart", "Blueprint", "FastAPI", "APIRouter", "Starlette", "Sanic", "Typer", "Celery",
             "getLogger", "SQLAlchemy", "LoginManager", "ArgumentParser"}
CTX = {"session", "g", "current_app", "request"}
CTX_FROM = {"flask", "quart"}
TEST_VERBS = {"get", "post", "put", "delete", "patch", "head", "options", "open"}
FACTORIES = {"create_app", "make_app"}
TEMPLATE_EXT = {"html", "htm", "jinja", "jinja2", "j2"}
# method names too common to guess an object's class from (obj.get() is a dict far more often than an app class)
COMMON = set("""get set pop update items keys values append extend add remove discard close copy clear read write
readline split join strip format replace startswith endswith encode decode lower upper count index sort insert
setdefault find open run send start stop wait put flush seek tell save delete commit rollback execute executemany
executescript fetch fetchone fetchall load loads dump dumps parse render process handle call apply validate reset
refresh build connect emit log info debug warning error exception query filter all first one next match search sub
create insert_one find_one save_all send_all post patch head options submit result done cancel""".split())
KIND_ORDER = ["route", "error-handler", "hook", "command", "main", "factory", "test"]

# a string is SQL only when it reads like a statement (aiblob's sql_tables): a verb first (after blanks, comments
# and BEGIN;), all upper or all lower case, in that verb's own shape
SQL_STMT = re.compile(r"""\s*(?:(?:--[^\n]*(?:\n|$)|/\*(?:[^*]|\*(?!/))*\*/
                          |begin(?:\s+(?:deferred|immediate|exclusive))?(?:\s+transaction)?\s*;)\s*)*(?P<stmt>
    select\b
  | with(?:\s+recursive)?\s+\w+(?:\s*\([^()]*\))?\s+as\s*\(
  | (?:insert|replace)(?:\s+or\s+\w+)?\s+into\s
  | update(?:\s+or\s+\w+)?\s+[\w"`\[\].]+\s+set\s
  | delete\s+from\s
  | (?:create|drop|alter)\s+(?:(?:temp|temporary|unique|virtual|or\s+replace)\s+)*(?:table|index|view|trigger)\s
  | truncate\s+(?:table\s+)?[\w"`\[]
  | pragma\s+\w)""", re.I | re.S | re.X)
_SQL_ID = r"""(?:"\w+"|`\w+`|\[\w+\]|[A-Za-z_][A-Za-z_0-9]*)"""
SQL_TABLE = re.compile(r"""\b(?:FROM|JOIN|INTO|UPDATE(?:\s+OR\s+\w+)?|TRUNCATE(?:\s+TABLE)?|TABLE(?:\s+IF(?:\s+NOT)?\s+EXISTS)?)
    \s+(?:%s\.)?(%s)""" % (_SQL_ID, _SQL_ID), re.I | re.X)
SQL_NOT_TABLE = frozenset("""select from where set values on as using natural inner outer left right cross full join
lateral only if not exists or and ignore replace abort fail rollback default the a an this that these those its it
their them our your my his her each every all any some one no none which what whose where there here then
now""".split())
PATH_LIT = re.compile(r"[\w.@+~-]+(?:/[\w.@+~-]+)*/?")
JINJA_REF = re.compile(r"""\{%-?\s*(?:extends|include|import|from)\s+(?:"([^"\n]{1,512})"|'([^'\n]{1,512})')""")
URL_FOR = re.compile(r"""url_for\(\s*(?:"([^"\n]{1,200})"|'([^'\n]{1,200})')(?:\s*,\s*filename\s*=\s*"""
                     r"""(?:"([^"\n]{1,512})"|'([^'\n]{1,512})'))?""")


def sql_tables(s):
    """{'table:users', ...}: the tables a SQL statement names; nothing when s does not read like one."""
    m = SQL_STMT.match(s)
    verb = re.match(r"[A-Za-z]+", m.group("stmt")).group() if m else ""
    if not (verb.isupper() or verb.islower()):
        return set()
    return {"table:" + t for t in (x.strip('"`[]').lower() for x in SQL_TABLE.findall(s)) if t not in SQL_NOT_TABLE}


def _modname(rel):
    if not rel.endswith(".py"):  # a script (python_script)
        return rel.replace("/", ".")
    m = rel[:-3].replace("/", ".")
    return m[:-9] if m.endswith(".__init__") else m


def interpreter(text):
    """The program a shebang names (`#!/usr/bin/env -S bash -e` -> 'bash'), or ''."""
    if not text.startswith("#!"):
        return ""
    words = text[2:].split("\n", 1)[0].split()
    if words and os.path.basename(words[0]) == "env":
        words = [w for w in words[1:] if not w.startswith("-") and "=" not in w]
    return os.path.basename(words[0]) if words else ""


def python_script(rel, text):
    """An extensionless file whose first line is a python shebang (bin/aic)."""
    base = rel.rsplit("/", 1)[-1]
    return "." not in base and re.fullmatch(r"python[\d.]*", interpreter(text)) is not None


def _dotted(n):
    """a / a.b.c as text; None for anything else (a call, a subscript)."""
    if isinstance(n, ast.Name):
        return n.id
    if isinstance(n, ast.Attribute):
        base = _dotted(n.value)
        return base + "." + n.attr if base else None
    return None


def _str(n):
    return n.value if isinstance(n, ast.Constant) and isinstance(n.value, str) else None


def _int(n):
    return n.value if isinstance(n, ast.Constant) and type(n.value) is int else None


def _code(n):
    v = _int(n)
    return v if v is not None and 100 <= v <= 599 else None


def _kw(call, name):
    return next((k.value for k in call.keywords if k.arg == name), None)


def _strs(n):
    """A literal tuple/list/set of strings -> list, else None."""
    if isinstance(n, (ast.Tuple, ast.List, ast.Set)) and all(_str(e) is not None for e in n.elts):
        return [_str(e) for e in n.elts]
    return None


# -- per-file facts (no other file needed; cached by content hash) -------------
def _bound(nodes, module_scope):
    """Names a unit binds: parameters, assignments, loop/with/except targets,
    imports, nested defs; minus `global` ones. At module scope only what nested
    functions, lambdas and comprehensions bind (the rest are module names)."""
    out, glob = set(), set()

    def walk(n, inner, top=False):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            for a in n.args.posonlyargs + n.args.args + n.args.kwonlyargs + \
                    [x for x in (n.args.vararg, n.args.kwarg) if x]:
                out.add(a.arg)
            if inner and not top and not isinstance(n, ast.Lambda):
                out.add(n.name)
            inner = True
        elif isinstance(n, ast.ClassDef) and inner:
            out.add(n.name)
        elif isinstance(n, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            inner = True
        elif isinstance(n, ast.Global):
            glob.update(n.names)
        elif isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)) and inner:
            out.add(n.id)
        elif isinstance(n, ast.ExceptHandler) and n.name and inner:
            out.add(n.name)
        elif isinstance(n, (ast.Import, ast.ImportFrom)) and inner:
            out.update((a.asname or a.name.split(".")[0]) for a in n.names if a.name != "*")
        for c in ast.iter_child_nodes(n):
            walk(c, inner)

    for n in nodes:
        walk(n, not module_scope, True)
    return out - glob


def _bindings(n, pkg):
    """An import statement -> {bound name: dotted target} ('*' -> [modules])."""
    out = {}
    if isinstance(n, ast.Import):
        for a in n.names:
            out[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
        return out
    base = n.module or ""
    if n.level:
        up = pkg[:len(pkg) - (n.level - 1)] if n.level - 1 <= len(pkg) else []
        base = ".".join(up + ([base] if base else []))
    for a in n.names:
        if a.name == "*":
            out.setdefault("*", []).append(base)
        else:
            out[a.asname or a.name] = (base + "." + a.name) if base else a.name
    return out


class _Unit:
    """Walks one unit's code and keeps what it does, unresolved (names as written)."""

    def __init__(self, ctx, locs, test, pkg=()):
        self.ctx, self.locals, self.test, self.pkg = ctx, locs, test, list(pkg)
        self.calls, self.names, self.data = [], [], set()
        self.codes, self.aborts, self.strings, self.endpoints, self.static = set(), set(), [], [], []
        self.urls, self.registers, self.prefixes, self.cmds = [], [], [], []
        self.imports, self.types, self.loops, self.parsers, self.attrs = {}, {}, {}, {}, {}
        self.routes, self.subcommands = [], []

    def facts(self):
        d = {"calls": self.calls, "names": self.names, "data": sorted(self.data), "codes": sorted(self.codes),
             "aborts": sorted(self.aborts), "strings": self.strings, "endpoints": self.endpoints,
             "static": self.static, "urls": self.urls, "registers": self.registers, "prefixes": self.prefixes,
             "cmds": self.cmds, "imports": self.imports, "types": self.types, "attrs": self.attrs,
             "locals": sorted(self.locals), "routes": self.routes, "subcommands": self.subcommands}
        return {k: v for k, v in d.items() if v}

    def visit(self, n, err=False):
        getattr(self, "v_" + type(n).__name__, self.generic)(n, err)

    def generic(self, n, err):
        for c in ast.iter_child_nodes(n):
            self.visit(c, err)

    def block(self, stmts, err):
        tail = _error_tail(stmts)
        for i, s in enumerate(stmts):
            self.visit(s, err or i in tail)

    # scopes: annotations are skipped (a type named in a signature is not a use)
    def v_FunctionDef(self, n, err):
        for d in n.decorator_list:
            r = _route(d)
            if r:  # a route defined inside a function (create_app's @app.route)
                self.routes.append(dict(r, name=n.name))
            else:
                self.deco(d, err)
        self.args(n.args, err)
        self.block(n.body, err)

    v_AsyncFunctionDef = v_FunctionDef

    def v_Lambda(self, n, err):
        self.args(n.args, err)
        self.visit(n.body, err)

    def args(self, a, err):
        for d in a.defaults + [x for x in a.kw_defaults if x is not None]:
            self.visit(d, err)

    def v_ClassDef(self, n, err):
        for d in n.decorator_list:
            self.deco(d, err)
        for b in n.bases + [k.value for k in n.keywords]:
            self.visit(b, err)
        self.block(n.body, err)

    def deco(self, d, err):
        name = _dotted(d)
        if name:  # @login_required wraps the function: a call of it
            self.calls.append([name, err])
        else:
            self.visit(d, err)

    def v_AnnAssign(self, n, err):
        self.visit(n.target, err)
        if n.value is not None:
            self.visit(n.value, err)

    def v_arg(self, n, err):
        pass

    def v_Expr(self, n, err):
        if _str(n.value) is None:  # (a bare string is a docstring)
            self.visit(n.value, err)

    def v_If(self, n, err):
        self.visit(n.test, err)
        self.block(n.body, err)
        self.block(n.orelse, err)

    def v_Try(self, n, err):
        self.block(n.body, err)
        for h in n.handlers:
            if h.type is not None:
                self.visit(h.type, err)
            self.block(h.body, True)
        self.block(n.orelse, err)
        self.block(n.finalbody, err)

    v_TryStar = v_Try

    def v_Raise(self, n, err):
        x = n.exc.func if isinstance(n.exc, ast.Call) else n.exc
        name = _dotted(x) if x is not None else None
        code = HTTP_ERRORS.get(name.rsplit(".", 1)[-1]) if name else None
        if code:
            self.codes.add(code)
            self.aborts.add(code)
        self.generic(n, True)

    def v_Return(self, n, err):
        if isinstance(n.value, ast.Tuple):
            self.codes.update(c for c in (_code(e) for e in n.value.elts[1:]) if c)
        self.generic(n, err)

    def v_For(self, n, err):
        it = _dotted(n.iter)
        if isinstance(n.target, ast.Name) and it:
            self.loops[n.target.id] = it
        self.generic(n, err)

    v_AsyncFor = v_For

    def v_Assign(self, n, err):
        if len(n.targets) == 1 and isinstance(n.targets[0], ast.Name) and isinstance(n.value, ast.Call):
            t, f = n.targets[0].id, _dotted(n.value.func)
            if f and t in self.locals:
                self.types.setdefault(t, f)
            p = _parser(n.value)
            if p:
                self.parsers[t] = p
        for t in n.targets:  # self.x = Cls(...): self.x.m() is Cls.m
            if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == "self" and \
                    isinstance(n.value, ast.Call) and _dotted(n.value.func):
                self.attrs.setdefault(t.attr, _dotted(n.value.func))
        self.generic(n, err)

    def v_withitem(self, n, err):
        if isinstance(n.optional_vars, ast.Name) and isinstance(n.context_expr, ast.Call):
            f = _dotted(n.context_expr.func)
            if f:
                self.types.setdefault(n.optional_vars.id, f)
        self.generic(n, err)

    def v_Import(self, n, err):
        self.imports.update({k: v for k, v in _bindings(n, self.pkg).items() if k != "*"})

    v_ImportFrom = v_Import

    def v_Name(self, n, err):
        if n.id in self.locals:
            return
        if n.id in self.ctx:
            return  # (`session` alone: a whole-object use, e.g. passed along)
        self.names.append([n.id, err, isinstance(n.ctx, ast.Store)])

    def v_Attribute(self, n, err):
        chain = _dotted(n)
        if not chain:
            return self.visit(n.value, err)
        head = chain.split(".")[0]
        if head in self.locals and head not in ("self", "cls"):
            return
        if head in self.ctx:
            what = self.ctx[head]
            if what in ("g", "session") and "." in chain:
                self.data.add("%s:%s" % (what, chain.split(".")[1]))
            return
        self.names.append([chain, err, isinstance(n.ctx, ast.Store)])

    def v_Subscript(self, n, err):
        key = _str(n.slice.value if isinstance(n.slice, getattr(ast, "Index", ())) else n.slice)  # (3.8: Index)
        chain = _dotted(n.value)
        if key is not None and chain:
            head = chain.split(".")[0]
            if head in self.ctx and self.ctx[head] in ("session", "g") and "." not in chain:
                self.data.add("%s:%s" % (self.ctx[head], key))
            elif chain in ("os.environ", "environ"):
                self.data.add("env:" + key)
            elif chain.endswith("config") and (chain == "config" or chain.endswith(".config")):
                self.data.add("config:" + key)
        self.generic(n, err)

    def v_Compare(self, n, err):
        if len(n.ops) == 1 and isinstance(n.ops[0], (ast.In, ast.NotIn)) and _str(n.left) is not None:
            c = _dotted(n.comparators[0])
            if c in self.ctx and self.ctx[c] in ("session", "g"):
                self.data.add("%s:%s" % (self.ctx[c], _str(n.left)))
            elif c in ("os.environ", "environ"):
                self.data.add("env:" + _str(n.left))
        self.generic(n, err)

    def v_Constant(self, n, err):
        if isinstance(n.value, str):
            self.data |= sql_tables(n.value)
            if len(n.value) < 300 and PATH_LIT.fullmatch(n.value) and ("." in n.value or "/" in n.value):
                self.strings.append(n.value)

    def v_JoinedStr(self, n, err):
        self.data |= sql_tables("".join(_str(v) if _str(v) is not None else "?" for v in n.values))
        for v in n.values:
            if isinstance(v, ast.FormattedValue):
                self.visit(v.value, err)

    def v_Call(self, n, err):
        fn = _dotted(n.func)
        last = fn.rsplit(".", 1)[-1] if fn else None
        e = err or last in ERROR_CALLEES
        if fn:
            if fn.split(".")[0] in self.ctx:
                self.ctx_call(fn, n)
            else:
                self.calls.append([fn, e])
        else:
            if isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Call) and \
                    _dotted(n.func.value.func):  # Cls(...).method()
                self.calls.append([_dotted(n.func.value.func) + "()." + n.func.attr, e])
            elif isinstance(n.func, ast.Attribute):  # x[k].method(): only a method name to go by
                self.calls.append(["?." + n.func.attr, e])
            self.visit(n.func, e)
        if fn:
            self.special(fn, last, n)
        for a in n.args:
            self.visit(a, e)
        for k in n.keywords:
            self.visit(k.value, e)

    def ctx_call(self, fn, n):
        parts = fn.split(".")
        what = self.ctx[parts[0]]
        key = _str(n.args[0]) if n.args else None
        if what in ("session", "g") and len(parts) == 2:
            if parts[1] in ("get", "pop", "setdefault") and key is not None:
                self.data.add("%s:%s" % (what, key))
            elif parts[1] in ("clear", "update", "popitem"):
                self.data.add(what)
        elif len(parts) >= 3 and parts[-2] == "config":
            self.config(parts[-1], n)

    def config(self, meth, n):
        key = _str(n.args[0]) if n.args else None
        if meth in ("get", "setdefault", "pop") and key is not None:
            self.data.add("config:" + key)
        elif meth in ("from_mapping", "update"):
            self.data.update("config:" + k.arg for k in n.keywords if k.arg)

    def special(self, fn, last, n):
        first = n.args[0] if n.args else None
        parts = fn.split(".")
        if last == "abort":
            c = _code(first) if first is not None else None
            if c:
                self.codes.add(c)
                self.aborts.add(c)
        elif last == "redirect":
            c = _code(_kw(n, "code")) if _kw(n, "code") is not None else (_code(n.args[1]) if len(n.args) > 1 else None)
            self.codes.add(c or 302)
        elif last in ("make_response", "Response") and len(n.args) > 1 and _code(n.args[1]):
            self.codes.add(_code(n.args[1]))
        elif last in HTTP_ERRORS and HTTP_ERRORS[last]:
            self.codes.add(HTTP_ERRORS[last])
        elif last == "url_for" and _str(first):
            if _str(first) == "static" and _str(_kw(n, "filename")):
                self.static.append(_str(_kw(n, "filename")))
            elif _str(first) != "static":
                self.endpoints.append(_str(first))
        elif fn in ("os.getenv", "getenv", "os.environ.get", "environ.get", "os.environ.setdefault",
                    "environ.setdefault", "os.environ.pop", "os.putenv") and _str(first):
            self.data.add("env:" + _str(first))
        elif fn in ("open", "io.open", "codecs.open") and _str(first):
            self.data.add("file:" + _str(first))
        elif len(parts) >= 3 and parts[-2] == "config":
            self.config(last, n)
        elif last == "register_error_handler" and len(n.args) == 2:
            self.register("error-handler", n.args[0], n.args[1])
        elif last in HOOKS and len(parts) > 1 and len(n.args) == 1 and _dotted(n.args[0]):
            self.registers.append(["hook", last, None, _dotted(n.args[0]), None])
        elif last == "register_blueprint" and first is not None and _dotted(first):
            p = _str(_kw(n, "url_prefix"))
            if p is not None:
                self.prefixes.append([_dotted(first), p])
        elif last == "add_parser" and _str(first) and _str(first) not in self.subcommands:
            self.subcommands.append(_str(first))
        elif last == "set_defaults" and isinstance(n.func, ast.Attribute) and _dotted(_kw(n, "func")):
            obj = n.func.value
            name = self.parsers.get(obj.id) if isinstance(obj, ast.Name) else _parser(obj)
            if name:
                self.cmds.append([name, _dotted(_kw(n, "func"))])
        if self.test and last in TEST_VERBS and len(parts) > 1 and first is not None:
            url = _str(first) if _str(first) is not None else (
                "".join(_str(v) if _str(v) is not None else "{}" for v in first.values)
                if isinstance(first, ast.JoinedStr) else None)
            if url and url.startswith("/"):
                meth = (_str(_kw(n, "method")) or "GET") if last == "open" else last
                self.urls.append([meth.upper(), url.split("?")[0].split("#")[0]])

    def register(self, kind, code, target):
        t = _dotted(target)
        if not t:
            return
        c, it = None, None
        if _code(code):
            c = [_code(code)]
        elif _dotted(code):
            name = _dotted(code)
            if HTTP_ERRORS.get(name.rsplit(".", 1)[-1]):
                c = [HTTP_ERRORS[name.rsplit(".", 1)[-1]]]
            else:
                it = self.loops.get(name) or name  # for code in HANDLED_CODES: ...(code, fn)
        self.registers.append([kind, "register_error_handler", c, t, it])


def _parser(call):
    """sub.add_parser("name", ...) -> 'name'."""
    if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "add_parser":
        return _str(call.args[0]) if call.args else None
    return None


def _error_tail(stmts):
    """Indexes of a block's statements on its error path: when the block ends in
    abort / raise / a 4xx-5xx return, those after the last one that can still
    leave normally (aiblob's _error_children)."""
    if not stmts or not _error_exit(stmts[-1]):
        return set()
    start = max((i + 1 for i, s in enumerate(stmts[:-1]) if _normal_exit(s)), default=0)
    return set(range(start, len(stmts)))


def _error_return(n):
    return isinstance(n, ast.Return) and isinstance(n.value, ast.Tuple) and any(
        (_code(e) or 0) >= 400 for e in n.value.elts[1:])


def _error_exit(n):
    if isinstance(n, ast.Raise) or _error_return(n):
        return True
    return isinstance(n, ast.Expr) and isinstance(n.value, ast.Call) and \
        (_dotted(n.value.func) or "").rsplit(".", 1)[-1] == "abort"


def _normal_exit(n):
    if isinstance(n, ast.Return):
        return not _error_return(n)
    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
        return False
    return any(_normal_exit(c) for c in ast.iter_child_nodes(n))


def _route(d):
    """A route decorator (@bp.route("/x", methods=...), @app.get("/x")) -> {obj, path, methods[, endpoint]}."""
    call = d if isinstance(d, ast.Call) else None
    full = _dotted(call.func if call else d) or ""
    last = full.rsplit(".", 1)[-1]
    obj = full.rsplit(".", 1)[0] if "." in full else None
    first = call.args[0] if call and call.args else None
    rule = _str(first) if first is not None else (_str(_kw(call, "rule")) if call else None)
    if not (last in ROUTE_VERBS and obj and rule is not None and (last == "route" or rule.startswith("/"))):
        return None
    meths = _strs(_kw(call, "methods")) if call and _kw(call, "methods") is not None else None
    r = {"obj": obj, "path": rule, "methods": [m.upper() for m in meths] if meths else
         (["GET"] if last == "route" else [last.upper()])}
    if call and _str(_kw(call, "endpoint")):
        r["endpoint"] = _str(_kw(call, "endpoint"))
    return r


def _decorators(u, fn, name, test):
    """A function's decorators: entry facts, or calls (a wrapping decorator)."""
    entry, fixture = {}, False
    for d in fn.decorator_list:
        call = d if isinstance(d, ast.Call) else None
        full = _dotted(call.func if call else d) or ""
        last = full.rsplit(".", 1)[-1]
        obj = full.rsplit(".", 1)[0] if "." in full else None
        first = call.args[0] if call and call.args else None
        if _route(d):
            entry.setdefault("routes", []).append(_route(d))
        elif last in HANDLERS:
            c = _code(first) if first is not None else None
            if c is None and first is not None and _dotted(first):
                c = HTTP_ERRORS.get(_dotted(first).rsplit(".", 1)[-1])
            entry.setdefault("handles", []).append(c)
        elif last in HOOKS and obj:
            entry.setdefault("hook", last)
        elif last in ("command", "group") and (obj or call):
            n = _str(first) if first is not None else (_str(_kw(call, "name")) if call else None)
            entry.setdefault("command", n or name.replace("_", "-"))
        elif last == "fixture":
            fixture = True
        else:
            u.deco(d, False)
    return entry, fixture


def _py_facts(rel, text, test):
    """One Python file's facts: its imports, top-level names, blueprints, and
    per unit (the same ids as concepts._py_units) what the code does, unresolved."""
    mod = ast.parse(text)
    name = _modname(rel)
    pkg = name.split(".") if rel.endswith("__init__.py") else name.split(".")[:-1]
    # at: name -> [statement index, "def"|"import"] of its last binding; stars: [[module, index]] (the last
    # binding of a name, in source order, is the one that counts)
    out = {"kind": "py", "module": name, "imports": {}, "defs": {}, "classes": {}, "blueprints": {},
           "framework": [], "consts": {}, "units": {}, "at": {}, "stars": []}
    todo, rest = [], []  # (uid, kind, nodes, cls)

    def bind_imports(n, i, nested):
        for k, v in _bindings(n, pkg).items():
            if k == "*":
                out["stars"] += [[b, i] for b in v]
            elif not nested or k not in out["imports"]:  # (try: import a / except: import b as a: the first)
                out["imports"][k] = v
                out["at"][k] = [i, "import"]

    for i, n in enumerate(mod.body):
        for k in _defined(n):
            out["at"][k] = [i, "def"]
        if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom)):
            for x in _walk_module_level(n):  # imports inside module-level try / if / with blocks
                bind_imports(x, i, True)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out["defs"][n.name] = "def"
            todo.append((n.name, "def", n, None))
        elif isinstance(n, ast.ClassDef):
            out["defs"][n.name] = "class"
            meths = [m for m in n.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))]
            out["classes"][n.name] = {"methods": [m.name for m in meths],
                                      "bases": [b for b in (_dotted(x) for x in n.bases) if b],
                                      "aliases": {t.id: _dotted(m.value) for m in n.body if isinstance(m, ast.Assign)
                                                  and _dotted(m.value) for t in m.targets
                                                  if isinstance(t, ast.Name)}}
            todo.append((n.name, "class", n, None))
            todo += [("%s.%s" % (n.name, m.name), "def", m, n.name) for m in meths]
        elif isinstance(n, (ast.Assign, ast.AnnAssign)) and all(
                isinstance(t, ast.Name) for t in (n.targets if isinstance(n, ast.Assign) else [n.target])):
            for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                out["defs"][t.id] = "name"
                todo.append((t.id, "name", n, None))
                _module_name(out, t.id, n.value)
        elif isinstance(n, ast.If) and "'__name__'" in ast.dump(n.test):
            todo.append(("__main__", "main", n, None))
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            bind_imports(n, i, False)
        elif not (i == 0 and isinstance(n, ast.Expr) and _str(n.value) is not None):
            rest.append(n)
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Tuple) and \
                    isinstance(n.value, ast.Tuple) and len(n.targets[0].elts) == len(n.value.elts):
                for t, v in zip(n.targets[0].elts, n.value.elts):  # A, B = mod.A, mod.B: aliases
                    if isinstance(t, ast.Name) and _dotted(v) and _dotted(v).split(".")[0] in out["imports"]:
                        head, _, tail = _dotted(v).partition(".")
                        out["imports"].setdefault(t.id, out["imports"][head] + ("." + tail if tail else ""))
    ctx = {}
    for k, v in out["imports"].items():
        if v.split(".")[0] in CTX_FROM and v.rsplit(".", 1)[-1] in CTX:
            ctx[k] = v.rsplit(".", 1)[-1]
    if {b for b, _ in out["stars"]} & CTX_FROM:
        ctx.update({c: c for c in CTX if c not in out["defs"]})
    # everyone reads the request: no shared-data signal (aiblob's NOT_SHARED)
    ctx = {k: v for k, v in ctx.items() if v != "request"}
    if rest:
        todo.append(("<module>", "module", rest, None))
    for sym, kind, node, cls in todo:
        uid = "%s:%s" % (rel, sym)
        nodes = node if isinstance(node, list) else [node]
        u = _Unit(ctx, _bound(nodes, kind != "def"), test, pkg)
        f = {}
        if kind == "def":
            entry, fixture = _decorators(u, node, sym.rsplit(".", 1)[-1], test)
            if entry:
                f["entry"] = entry
            if fixture:
                f["fixture"] = True
            u.args(node.args, False)
            a = node.args
            f["params"] = [x.arg for x in a.posonlyargs + a.args + a.kwonlyargs]
            u.block(node.body, False)
        elif kind == "class":  # (its methods are units of their own)
            for d in node.decorator_list:
                u.deco(d, False)
            for b in node.bases + [k.value for k in node.keywords]:
                u.visit(b)
            u.block([m for m in node.body if not isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))], False)
        elif kind == "name":
            if node.value is not None:
                u.visit(node.value)
        else:
            for x in nodes:
                u.visit(x)
        f.update(u.facts())
        if cls:
            f["cls"] = cls
        if uid in out["units"]:  # same-named definitions are one unit
            for k, v in f.items():
                if isinstance(v, list) and isinstance(out["units"][uid].get(k), list):
                    out["units"][uid][k] = out["units"][uid][k] + [x for x in v if x not in out["units"][uid][k]]
                else:
                    out["units"][uid].setdefault(k, v)
        else:
            out["units"][uid] = f
    return out


def _defined(n):
    """Module names a top-level def / class / plain assignment binds."""
    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [n.name]
    if isinstance(n, (ast.Assign, ast.AnnAssign)):
        ts = n.targets if isinstance(n, ast.Assign) else [n.target]
        return [t.id for t in ts if isinstance(t, ast.Name)]
    return []


def _walk_module_level(n):
    """Import statements inside a module-level statement, not inside a def or class."""
    if isinstance(n, (ast.Import, ast.ImportFrom)):
        yield n
    elif not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
        for c in ast.iter_child_nodes(n):
            yield from _walk_module_level(c)


def _module_name(out, name, value):
    if isinstance(value, ast.Call):
        f = _dotted(value.func) or ""
        last = f.rsplit(".", 1)[-1]
        if last in FRAMEWORK:
            out["framework"].append(name)
        if last == "Blueprint":
            bp = {"name": _str(value.args[0]) if value.args else None}
            if _str(_kw(value, "url_prefix")) is not None:
                bp["prefix"] = _str(_kw(value, "url_prefix"))
            out["blueprints"][name] = bp
        elif last in ("Flask", "Quart"):
            out["blueprints"][name] = {"name": None, "app": True}
    elif isinstance(value, (ast.Tuple, ast.List, ast.Set)) and value.elts and \
            all(_int(e) is not None for e in value.elts):
        out["consts"][name] = [_int(e) for e in value.elts]


def _file_facts(rel, text):
    """A template's references: {% extends/include/import/from %}, url_for(...)."""
    if not markup.syntax(rel):
        return {"kind": "file"}
    return {"kind": "file", "parts": markup.facts(rel, text)}


def facts(rel, text, test=False):
    if rel.endswith(".py") or python_script(rel, text):
        try:
            return _py_facts(rel, text, test)
        except (SyntaxError, ValueError, RecursionError):
            return {"kind": "file"}
    return _file_facts(rel, text)


# -- the project's graph ------------------------------------------------------
_SIGNATURE = []


def signature(root=None):
    """VERSION and a hash of this file's source, markup.py's (which reads
    templates), foreign.py's and readers.py's, the version of aiblob's export
    and of the readers engine with its packages, and the reader extensions
    active in project `root` (their files' hashes: readers.fingerprint; which
    read other languages): what makes cached facts and the index's graph hashes
    comparable (any change to a reader, an extension included, changes it)."""
    from . import foreign, readers  # (they import this module)
    if not _SIGNATURE:
        h = hashlib.sha1()
        for src in (__file__, markup.__file__, foreign.__file__, readers.__file__):
            try:
                with open(src, "rb") as f:
                    h.update(f.read())
            except OSError:
                h.update(b"?")
        d, _ = foreign.locate()
        h.update(str(d and foreign.expected_version(d)).encode())
        _SIGNATURE.append(h)
    h = _SIGNATURE[0].copy()
    h.update(readers.fingerprint(root).encode())
    return "%d-%s" % (VERSION, h.hexdigest()[:12])


def cache_path(root):
    return os.path.join(paths.aic_dir(root), "concepts", "graph.json")


def _read(root, rel):
    try:
        with open(os.path.join(root, rel), encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return None


def build(root, units, cache=True):
    """The graph of the project whose units concepts.scan() found:
    -> {version, entries: [id], units: {id: {entry, calls, error_calls, refs,
    uses, data, codes, aborts, handled_by, called_by, used_by, refd_by,
    reached_from: {entry id: hops}}}} (empty fields left out). Each file's
    facts are reused from the cache while its content hash is the same."""
    old = paths.read_json(cache_path(root), {}) if cache else {}
    old = old.get("files") if isinstance(old, dict) and old.get("version") == signature(root) else {}
    old = old if isinstance(old, dict) else {}
    tests = {}
    for u in units.values():
        tests[u["file"]] = tests.get(u["file"], False) or bool(u.get("test"))
    new, changed = {}, False
    for rel in sorted(tests):
        text = _read(root, rel)
        if text is None:
            continue
        h = hashlib.sha1(text.encode("utf-8")).hexdigest()
        hit = old.get(rel)
        if not (isinstance(hit, dict) and hit.get("hash") == h and isinstance(hit.get("facts"), dict)):
            hit, changed = {"hash": h, "facts": facts(rel, text, tests[rel])}, True
        new[rel] = hit
    if cache and (changed or set(new) != set(old)):
        paths.write_json(cache_path(root), {"version": signature(root), "files": new})
    return link({rel: x["facts"] for rel, x in new.items()}, units)


class _Project:
    """Name resolution over every file's facts."""

    def __init__(self, files, units):
        self.files, self.units = files, units
        self.mods = {rel: f for rel, f in files.items() if f.get("kind") == "py"}
        self.by_tail = collections.defaultdict(list)
        for rel in self.mods:
            if rel.endswith(".py"):  # (a script is run, not imported)
                self.by_tail[_modname(rel).rsplit(".", 1)[-1]].append(rel)
        self.methods = collections.defaultdict(list)  # method name -> unit ids (app code only)
        for rel, f in self.mods.items():
            for c, info in f["classes"].items():
                for m in info["methods"]:
                    if not units.get("%s:%s.%s" % (rel, c, m), {}).get("test"):
                        self.methods[m].append((rel, c))
        self._imported, self._attrs = {}, None
        self.guessed = set()  # ids the last lookups found only by guess()

    def module(self, importer, dotted):
        """The project file a dotted module name names, seen from `importer`:
        its own path from the root, else the one under the importer's directory
        or an ancestor (a script's sys.path), the nearest."""
        want = dotted.replace(".", "/")
        best, depth = None, -1
        for rel in self.by_tail.get(dotted.rsplit(".", 1)[-1], ()):
            stem = rel[:-12] if rel.endswith("/__init__.py") else rel[:-3]
            if stem == want:
                return rel
            if stem.endswith("/" + want):
                base = stem[:-len(want)]
                if (os.path.dirname(importer) + "/").startswith(base) and len(base) > depth:
                    best, depth = rel, len(base)
        return best

    def imported(self, rel):
        """Files rel imports."""
        if rel not in self._imported:
            out = set()
            f = self.mods[rel]
            for x in list(f["imports"].values()) + [b for b, _ in f.get("stars", [])]:
                if x:
                    parts = x.split(".")
                    for i in range(len(parts), 0, -1):
                        m = self.module(rel, ".".join(parts[:i]))
                        if m:
                            out.add(m)
                            break
            self._imported[rel] = out
        return self._imported[rel]

    def symbol(self, rel, parts, depth=0, call=False):
        """[unit id] for `a.b` inside file rel (a class: also its __init__; a
        module name read through an attribute, `REGISTRY.store`: the name)."""
        f = self.mods.get(rel)
        if not f or not parts or depth > 3:
            return []
        name, kind = parts[0], f["defs"].get(parts[0])
        if kind is None:
            t = f["imports"].get(name)  # re-exported (from .x import name)
            if isinstance(t, str):
                return self.absolute(rel, ".".join([t] + parts[1:]), depth + 1)
            return []
        if len(parts) == 1:
            out = ["%s:%s" % (rel, name)]
            if kind == "class" and "__init__" in f["classes"][name]["methods"]:
                out.append("%s:%s.__init__" % (rel, name))
            return out
        if kind == "class" and len(parts) == 2:
            m = self.method(rel, name, parts[1])
            return [m] if m else []
        if kind == "name" and not call:
            return ["%s:%s" % (rel, name)]
        return []

    def method(self, rel, cls, name, depth=0):
        info = self.mods.get(rel, {}).get("classes", {}).get(cls)
        if not info or depth > 3:
            return None
        if name in info["methods"]:
            return "%s:%s.%s" % (rel, cls, name)
        if name in info.get("aliases", {}):
            hit = [x for x in self.lookup(rel, {}, info["aliases"][name]) if self.kind(x) == "def"]
            if hit:
                return hit[0]
        for b in info["bases"]:
            for x in self.lookup(rel, {}, b):
                r, _, c = x.partition(":")
                if c in self.mods.get(r, {}).get("classes", {}):
                    m = self.method(r, c, name, depth + 1)
                    if m:
                        return m
        return None

    def absolute(self, importer, target, depth=0, call=False):
        parts = target.split(".")
        for i in range(len(parts), 0, -1):
            m = self.module(importer, ".".join(parts[:i]))
            if m:
                return self.symbol(m, parts[i:], depth, call) if parts[i:] else []
        return []

    def lookup(self, rel, raw, text, call=False):
        """[unit id] that `text` (a.b.c as written in a unit of rel) names (a
        class called: also its __init__)."""
        ids = self._lookup(rel, raw, text, call)
        return ids if call else [i for i in ids if not i.endswith(".__init__") or text.endswith("__init__")]

    def _lookup(self, rel, raw, text, call):
        f = self.mods[rel]
        if text.startswith("?."):
            return self.guess(rel, text[2:]) if call else []
        if "()." in text:  # Cls(...).method()
            base, _, m = text.partition("().")
            c = self.class_of(rel, raw, base)
            hit = self.method(c[0], c[1], m) if c and "." not in m else None
            return [hit] if hit else []
        parts = text.split(".")
        head = parts[0]
        imps = dict(f["imports"], **raw.get("imports", {}))
        if head in ("self", "cls") and raw.get("cls"):
            if len(parts) == 2:
                m = self.method(rel, raw["cls"], parts[1])
                if m or not call:
                    return [m] if m else []
            c = self.attr_type(rel, raw["cls"], parts[1]) if len(parts) in (2, 3) else None
            m = self.method(c[0], c[1], parts[2] if len(parts) == 3 else "__call__") if c else None
            return [m] if m else []
        if isinstance(raw.get("imports", {}).get(head), str):  # imported inside the function: shadows the module's
            return self.absolute(rel, ".".join([raw["imports"][head]] + parts[1:]), call=call)
        if head in raw.get("locals", ()):
            t = raw.get("types", {}).get(head)
            if t and len(parts) <= 2:  # x = Cls(...); x.m() / x()
                c = self.class_of(rel, {}, t)
                m = self.method(c[0], c[1], parts[1] if len(parts) == 2 else "__call__") if c else None
                if m or len(parts) == 1:
                    return [m] if m else []
            return self.guess(rel, parts[1]) if call and len(parts) == 2 else []
        at, kind = (f.get("at", {}).get(head) or [-1, None])
        for base, i in reversed(f.get("stars", [])):  # a star import after the last named binding wins
            m = self.module(rel, base) if i > at else None
            if m and head in self.mods[m]["defs"]:
                return self.symbol(m, parts, call=call)
        if head in f["defs"] and not (kind == "import" and isinstance(imps.get(head), str)):
            return self.symbol(rel, parts, call=call)
        if isinstance(imps.get(head), str):
            return self.absolute(rel, ".".join([imps[head]] + parts[1:]), call=call)
        return []

    def guess(self, rel, name):
        """obj.name() on an object of unknown class: the one app method of that
        name, when rel can see its module (aiblob's rule), never a common name."""
        cands = self.methods.get(name, [])
        if name in COMMON or name.startswith("__") or len(cands) != 1:
            return []
        r, c = cands[0]
        if r != rel and r not in self.imported(rel):
            return []
        self.guessed.add("%s:%s.%s" % (r, c, name))
        return ["%s:%s.%s" % (r, c, name)]

    def class_of(self, rel, raw, text):
        """(file, class) a dotted name names, or None."""
        for x in self.lookup(rel, raw, text):
            r, _, c = x.partition(":")
            if c in self.mods.get(r, {}).get("classes", {}):
                return r, c
        return None

    def attr_type(self, rel, cls, attr):
        """(file, class) of self.attr, from `self.attr = Cls(...)` in any method of the class."""
        if self._attrs is None:
            self._attrs = {}
            for r, f in self.mods.items():
                for raw in f["units"].values():
                    for a, t in raw.get("attrs", {}).items() if raw.get("cls") else ():
                        c = self.class_of(r, raw, t)
                        if c:
                            self._attrs.setdefault((r, raw["cls"], a), c)
        return self._attrs.get((rel, cls, attr))

    def kind(self, uid):
        rel, _, sym = uid.partition(":")
        f = self.mods.get(rel)
        if not f or not sym:
            return None
        if "." in sym:
            return "def"
        return f["defs"].get(sym) or ("main" if sym == "__main__" else "module")

    def blueprint(self, rel, raw, text):
        """(file, blueprint facts) of the blueprint/app object a route decorator names."""
        parts = text.split(".")
        if len(parts) == 1 and parts[0] in self.mods[rel]["blueprints"]:
            return rel, parts[0]
        for x in self.lookup(rel, raw, text):
            r, _, name = x.partition(":")
            if name in self.mods.get(r, {}).get("blueprints", {}):
                return r, name
        return None


def link(files, units):
    """The graph from every file's facts (see build)."""
    P = _Project(files, units)
    out = {i: {} for i in units}
    raws = {}
    for rel, f in P.mods.items():
        for uid, raw in f["units"].items():
            raws[uid if uid in units else rel] = (rel, raw)

    def add(uid, field, x):
        if uid in out and x is not None and x != uid:
            out[uid].setdefault(field, [])
            if x not in out[uid][field]:
                out[uid][field].append(x)

    # blueprint url prefixes set where they are registered (register_blueprint(bp, url_prefix=...))
    prefixes = {}
    for uid, (rel, raw) in raws.items():
        for target, p in raw.get("prefixes", []):
            b = P.blueprint(rel, raw, target)
            if b:
                prefixes[b] = p
    def routes_of(rel, raw, rs_raw, sym):
        rs, eps = [], []
        for r in rs_raw:
            b = P.blueprint(rel, raw, r["obj"])
            bp = P.mods[b[0]]["blueprints"][b[1]] if b else {}
            pre = prefixes.get(b, bp.get("prefix") or "")
            url = (pre.rstrip("/") + r["path"]) if pre else r["path"]
            rs.append([r["methods"], url or "/"])
            name = r.get("name", sym)
            eps.append(r.get("endpoint") or ("%s.%s" % (bp["name"], name) if bp.get("name") else name))
        return rs, eps, " | ".join("%s %s" % (",".join(m), u) for m, u in rs)

    # entries
    entries = {}
    for uid, (rel, raw) in raws.items():
        e, sym = raw.get("entry") or {}, uid.partition(":")[2]
        script = not rel.endswith(".py")
        if e.get("routes"):
            rs, eps, lab = routes_of(rel, raw, e["routes"], sym)
            entries[uid] = {"kind": "route", "label": lab, "routes": rs, "endpoint": eps[0], "endpoints": eps}
        elif "handles" in e:
            entries[uid] = _handler(sorted({c for c in e["handles"] if c}) if None not in e["handles"] else [])
        elif e.get("hook"):
            entries[uid] = {"kind": "hook", "label": "hook " + e["hook"]}
        elif e.get("command"):
            entries[uid] = {"kind": "command", "label": "command " + e["command"]}
        elif units.get(uid, {}).get("test") and P.kind(uid) == "def" and sym.rsplit(".", 1)[-1].startswith("test"):
            entries[uid] = {"kind": "test", "label": "test " + sym}
        elif not units.get(uid, {}).get("test") and sym == "__main__":
            entries[uid] = {"kind": "main", "label": ("run " if script else "python ") + rel}
        elif not units.get(uid, {}).get("test") and sym == "<module>" and rel.endswith("__main__.py"):
            entries[uid] = {"kind": "main", "label": "python -m " + _modname(rel).rsplit(".", 1)[0]}
        elif not units.get(uid, {}).get("test") and sym == "<module>" and script and \
                "%s:__main__" % rel not in units:
            entries[uid] = {"kind": "main", "label": "run " + rel}
        elif not units.get(uid, {}).get("test") and sym in FACTORIES:
            entries[uid] = {"kind": "factory", "label": "app factory"}
        elif raw.get("subcommands"):  # argparse: the function that declares the subcommands dispatches them
            sc = raw["subcommands"]
            entries[uid] = {"kind": "command", "label": "commands " + ", ".join(sc[:6]) + (
                " +%d more" % (len(sc) - 6) if len(sc) > 6 else "")}
        if raw.get("routes"):  # routes defined inside it (create_app's @app.route)
            rs, eps, lab = routes_of(rel, raw, raw["routes"], sym)
            x = entries.setdefault(uid, {"kind": "route", "label": "", "endpoint": eps[0]})
            x["label"] = "; ".join(y for y in (x["label"], lab) if y)
            x["routes"] = x.get("routes", []) + rs
            x["endpoints"] = x.get("endpoints", []) + eps
    for uid, (rel, raw) in raws.items():  # app.register_error_handler(code, fn), app.teardown_appcontext(fn)
        for kind, how, codes, target, it in raw.get("registers", []):
            for t in P.lookup(rel, raw, target):
                if codes is None and it:
                    codes = next((P.mods[x.partition(":")[0]]["consts"].get(x.partition(":")[2])
                                  for x in P.lookup(rel, raw, it) if P.kind(x) == "name"), None)
                if kind == "hook":
                    entries.setdefault(t, {"kind": "hook", "label": "hook " + how})
                else:
                    old = entries.get(t, {}).get("codes", []) if entries.get(t, {}).get("kind") == "error-handler" \
                        else []
                    entries[t] = _handler(sorted(set(old) | set(codes or [])))
        for name, target in raw.get("cmds", []):
            for t in P.lookup(rel, raw, target):
                entries.setdefault(t, {"kind": "command", "label": "command " + name})
    for uid, u in units.items():  # other languages: aiblob's entries (foreign.py)
        e = (u.get("foreign") or {}).get("entry")
        if isinstance(e, dict) and e.get("kind"):
            entries.setdefault(uid, _foreign_entry(u, e))
    for uid, e in entries.items():
        if uid in out:
            out[uid]["entry"] = e
    routes = [(uid, e) for uid, e in entries.items() if e.get("routes")]
    endpoints = {ep: uid for uid, e in routes for ep in e.get("endpoints", [])}
    handlers = [(uid, e["codes"]) for uid, e in entries.items() if e["kind"] == "error-handler"]
    fixtures = {}
    for uid, (rel, raw) in raws.items():
        if raw.get("fixture"):
            fixtures.setdefault(uid.partition(":")[2], []).append(uid)
    index = _path_index([i for i, u in units.items() if u.get("kind") == "file" and not i.endswith(".py")])

    # edges
    for uid, (rel, raw) in raws.items():
        main, errs, names = set(), set(), list(raw.get("names", []))
        P.guessed = set()
        for text, err in raw.get("calls", []):
            hit = P.lookup(rel, raw, text, call=True)
            for t in hit:
                (errs if err else main).add(t)
            if not hit and "." in text and "()." not in text and not text.startswith("?."):
                names.append([text.rsplit(".", 1)[0], err, False])  # NAME.match(...): a use of module name NAME
        for text, err, store in names:
            for t in P.lookup(rel, raw, text):
                k = P.kind(t)
                if k == "name":
                    r, _, n = t.partition(":")
                    if n not in P.mods[r]["framework"]:
                        add(uid, "uses", t)
                        for d in files[r]["units"].get(t, {}).get("data", []):
                            if d.startswith("table:"):
                                add(uid, "data", d)
                elif k in ("def", "class"):
                    add(uid, "refs", t)
        if units.get(uid, {}).get("test"):
            for m, url in raw.get("urls", []):
                main.update(_routes_for(routes, m, url))
            if raw.get("fixture") or entries.get(uid, {}).get("kind") == "test":  # (pytest passes fixtures in)
                for p in raw.get("params", []):
                    main.update(_fixture(fixtures, rel, p))
        for t in main:
            add(uid, "calls", t)
        for t in errs:
            add(uid, "error_calls", t)
        for t in P.guessed & (main | errs):  # edges found only by a method name (_Project.guess)
            add(uid, "guessed", t)
        for d in raw.get("data", []):
            add(uid, "data", d)
        for c in raw.get("codes", []):
            add(uid, "codes", c)
        for c in raw.get("aborts", []):
            add(uid, "aborts", c)
            for h, hc in handlers:
                if not hc or c in hc:
                    add(uid, "handled_by", h)
        for ep in raw.get("endpoints", []):
            add(uid, "refs", _endpoint(endpoints, P, rel, ep))
        for lit in raw.get("strings", []):
            p = _match_path(lit, index)
            if p and p != rel:
                add(uid, "refs", p)
        for lit in raw.get("static", []):
            add(uid, "refs", _match_path("static/" + lit.lstrip("/"), index))
        for _, _, _, target, _ in raw.get("registers", []):
            for t in P.lookup(rel, raw, target):
                add(uid, "refs", t)
    known = {u["file"] for u in units.values()}
    for uid, u in units.items():  # other languages: aiblob's resolved facts, by aic unit id
        r = u.get("foreign")
        if not isinstance(r, dict):
            continue
        for k, field in (("calls", "calls"), ("error_calls", "error_calls"), ("deferred", "refs"), ("guessed", "guessed")):
            for t in r.get(k) or []:
                add(uid, field, _foreign_id(t, units, known))
        for d in r.get("data") or []:
            add(uid, "data", d)
        for p in r.get("refs") or []:
            add(uid, "refs", p if p in units else None)
        _engine_facts(uid, r, out, add, index, routes, endpoints, handlers)
    _template_edges(files, out, add, index, routes, endpoints)
    for x in out.values():
        for k in ("calls", "error_calls", "refs", "uses", "data", "codes", "aborts", "handled_by", "guessed"):
            if k in x:
                x[k] = sorted(x[k])
    # derived: reverse edges, and which entries reach each unit (an entry is never entered through a
    # reference: registering a handler or linking to a route does not run it)
    for uid in units:
        for k, back in (("calls", "called_by"), ("error_calls", "called_by"), ("uses", "used_by"),
                        ("refs", "refd_by")):
            for t in out[uid].get(k, []):
                add(t, back, uid)
    for x in out.values():
        for k in ("called_by", "used_by", "refd_by"):
            if k in x:
                x[k] = sorted(x[k])
    for e in entries:  # (tests: tests_reaching, from the units asked about, not tests x units here)
        if e in out and entries[e]["kind"] != "test":
            for u, d in _forward(out, e).items():
                out[u].setdefault("reached_from", {})[e] = d
    for uid, u in units.items():
        if u.get("test"):
            out[uid]["test"] = True
    order = {k: i for i, k in enumerate(KIND_ORDER)}
    ents = sorted((e for e in entries if e in out), key=lambda e: (order.get(entries[e]["kind"], 9), e))
    return {"version": VERSION, "entries": ents, "units": out}


def _template_edges(files, out, add, index, routes, endpoints):
    """A template's units' edges (markup.facts, per unit of it). Rendering a template runs the pieces it holds
    (`calls`) and what it includes (`refs`); macro calls are `calls`. The layout it extends, the layout's block
    it overrides and a template it imports are `uses`: reached, never walked into, so a page's tests reach its
    own pieces but not its layout's (else `base.html:nav` would list every test: tests_through_layouts keeps
    those apart); the layout's own unit, asked about itself, still has them (a use counts into the units asked
    about)."""
    tpl = {rel: f["parts"] for rel, f in files.items() if f.get("kind") == "file" and isinstance(f.get("parts"), dict)
           and rel in out}

    def uid(rel, sym):
        return ("%s:%s" % (rel, sym)) if sym else rel

    parent = {}  # the template each template extends
    for rel, parts in tpl.items():
        for x in parts.values():
            for lit in x.get("extends", [])[:1]:
                parent[rel] = _template(rel, lit, index)
    for rel, parts in tpl.items():
        aliases, names = {}, {}  # {% import "f" as alias %}, {% from "f" import name as n %}
        for x in parts.values():
            for lit, alias, pairs in x.get("imports", []):
                t = _template(rel, lit, index)
                if t and alias:
                    aliases[alias] = t
                for name, as_ in pairs if t else ():
                    names[as_] = "%s:macro %s" % (t, name)
        for sym, x in parts.items():
            me = uid(rel, sym)
            if me not in out:  # (the scan did not split it as the facts say: the file's own unit)
                me = rel
            for c in x.get("children", []):
                add(me, "calls", uid(rel, c) if uid(rel, c) in out else None)
            for lit in x.get("extends", []):
                add(me, "uses", _template(rel, lit, index))
                add(me, "extends", _template(rel, lit, index))  # (which uses are a layout: tests_through_layouts)
            for lit in x.get("includes", []):
                add(me, "refs", _template(rel, lit, index))
            for lit, _, _ in x.get("imports", []):
                add(me, "uses", _template(rel, lit, index))
            for b in x.get("blocks", []):  # the nearest layout up the {% extends %} chain with that block
                p, seen = parent.get(rel), {rel}
                while p and p not in seen and "%s:block %s" % (p, b) not in out:
                    seen.add(p)
                    p = parent.get(p)
                add(me, "uses", "%s:block %s" % (p, b) if p and p not in seen else None)
                add(me, "extends", "%s:block %s" % (p, b) if p and p not in seen else None)
            for name in x.get("calls", []):
                head, _, tail = name.partition(".")
                t = ("%s:macro %s" % (aliases[head], tail)) if tail and head in aliases else \
                    names.get(name) or ("%s:macro %s" % (rel, name)) if not tail else None
                add(me, "calls", t if t in out else None)
            for ep in x.get("endpoints", []):
                add(me, "refs", endpoints.get(ep))
            for lit in x.get("static", []):
                add(me, "refs", _match_path("static/" + lit.lstrip("/"), index))
            for method, url in x.get("forms", []):
                for t in _routes_for(routes, method, url):
                    add(me, "refs", t)
            for url in x.get("assets", []):
                p = _match_path(url, index)
                name = None if p else markup.asset_name(url)
                add(me, "refs", p)
                add(me, "data", "asset:" + name if name else None)
            for d in x.get("data", []):
                add(me, "data", d)


def is_template(uid):
    """Is uid a template's unit (the file's own, or a piece of it)?"""
    return bool(markup.syntax(uid.split(":", 1)[0]))


def _foreign_entry(u, e):
    """aiblob's and the readers engine's entry kinds as aic's: its `entry` (a program's main or file-level
    code) is a main; a route keeps its routes (a reader extension's @route.path)."""
    kind, lab = e["kind"], str(e.get("label") or "")
    if kind == "entry":
        return {"kind": "main", "label": ("main " + u["file"]) if u["symbol"] == "main" else "run " + u["file"]}
    if kind in ("hook", "command"):
        return {"kind": kind, "label": "%s %s" % (kind, lab)}
    if kind == "error-handler":
        return _handler([])
    out = {"kind": kind if kind in ("route", "test") else "main", "label": lab}
    if kind == "route" and isinstance(e.get("routes"), list):
        out.update(routes=e["routes"], endpoint=lab, endpoints=[lab])
    return out


def _engine_facts(uid, r, out, add, index, routes, endpoints, handlers):
    """What reader extensions add to a unit of the readers engine (readers.py): status codes, links to
    templates, files, endpoints, form actions and assets (resolved here, as Python's and templates' are),
    and the open kinds (`@fact.<name>`: `facts`, {name: [values]})."""
    for c in r.get("codes") or []:
        add(uid, "codes", c)
    for c in r.get("aborts") or []:
        add(uid, "aborts", c)
        for h, hc in handlers:
            if not hc or c in hc:
                add(uid, "handled_by", h)
    rel = uid.split(":", 1)[0]
    for x in r.get("links") or []:
        k, v = x.get("kind"), str(x.get("value") or "")
        if k == "template":
            add(uid, "refs", _template(rel, v, index))
        elif k == "file":
            add(uid, "refs", _match_path(v, index))
        elif k == "url_for":
            add(uid, "refs", endpoints.get(v))
        elif k == "form":
            for t in _routes_for(routes, x.get("method") or "POST", v):
                add(uid, "refs", t)
        elif k == "request":  # (a test's request to a url: it calls the routes it reaches)
            for t in _routes_for(routes, x.get("method") or "GET", v):
                add(uid, "calls", t)
        elif k == "asset":
            p = _match_path(v, index)
            add(uid, "refs", p)
            add(uid, "data", None if p else "asset:" + (markup.asset_name(v) or v))
    for x in r.get("facts") or []:
        k, v = str(x.get("kind") or "fact"), str(x.get("value") or "")
        vs = out[uid].setdefault("facts", {}).setdefault(k, [])
        if v not in vs:
            vs.append(v)


def split_id(uid, files):
    """(file, symbol) of a unit id, the file being one of `files` (a symbol may hold ':', `<GET /u/:id>`, and
    so may a file name); else split at the first ':'."""
    for i, ch in enumerate(uid):
        if ch == ":" and uid[:i] in files:
            return uid[:i], uid[i + 1:]
    f, _, sym = uid.partition(":")
    return f, sym


def _foreign_id(t, units, files):
    """An aiblob call target as an aic unit id (its file-level code of a Python
    file is aic's `__main__` block or the file when there is no `<module>` unit)."""
    if t in units:
        return t
    f, sym = split_id(t, files)
    if sym == "<module>":
        return next((x for x in (f + ":__main__", f) if x in units), None)
    return None


def _edges(x):
    return [(t, "call") for t in x.get("calls", []) + x.get("error_calls", [])] + \
        [(t, "ref") for t in x.get("refs", [])] + [(t, "use") for t in x.get("uses", [])]


def _forward(U, e):
    """{unit: hops} that entry e reaches: through calls, error calls, refs and
    uses; never into another entry through a ref or a use (linking to a route or
    registering a handler does not run it); a unit reached only as a use (a
    module name) is not walked on from, one reached by a call or ref is."""
    seen, walked, todo = {e: 0}, {e}, collections.deque([e])
    while todo:
        u = todo.popleft()
        for t, how in _edges(U[u]):
            if t not in U or (how != "call" and "entry" in U[t] and t != e):
                continue
            seen.setdefault(t, seen[u] + 1)
            if how != "use" and t not in walked:
                walked.add(t)
                todo.append(t)
    return seen


def reach(g, e):
    """{unit: hops} that one entry (a test too) reaches."""
    return _forward(g["units"], e) if e in g["units"] else {}


def tests_reaching(g, ids):
    """{test id: hops} of the tests that reach any of `ids`: _forward's rules
    walked backwards from them (a use counts only into `ids` themselves)."""
    U = g["units"]
    ids = [i for i in ids if i in U]
    good, todo = {i: 0 for i in ids}, collections.deque(ids)
    while todo:
        y = todo.popleft()
        x = U[y]
        preds = list(x.get("called_by", []))
        if "entry" not in x:
            preds += x.get("refd_by", []) + (x.get("used_by", []) if y in ids else [])
        for p in preds:
            if p in U and p not in good:
                good[p] = good[y] + 1
                todo.append(p)
    return {t: d for t, d in good.items() if (U[t].get("entry") or {}).get("kind") == "test"}


def tests_through_layouts(g, ids):
    """The tests that reach `ids` only through a template a page uses (the layout it extends, a block it
    overrides, a macro file it imports): tests_reaching's walk, also taking a template's `used_by` where it
    is not one of `ids`. -> ({test id: hops} not in tests_reaching(g, ids), [(verb, template file)] crossed,
    verb `extend` or `import`). Kept apart so a layout's nav is not listed with every test of the app."""
    U = g["units"]
    ids = [i for i in ids if i in U]
    direct = tests_reaching(g, ids)
    good, todo, via = {i: 0 for i in ids}, collections.deque(ids), set()
    while todo:
        y = todo.popleft()
        x = U[y]
        preds = list(x.get("called_by", []))
        if "entry" not in x:
            preds += x.get("refd_by", [])
            if y in ids or is_template(y):
                for p in x.get("used_by", []):
                    preds.append(p)
                    if y not in ids and p in U:
                        via.add(("extend" if y in U[p].get("extends", []) else "import", y.split(":", 1)[0]))
        for p in preds:
            if p in U and p not in good:
                good[p] = good[y] + 1
                todo.append(p)
    tests = {t: d for t, d in good.items() if (U[t].get("entry") or {}).get("kind") == "test" and t not in direct}
    return tests, sorted(via) if tests else []


def _handler(codes):
    return {"kind": "error-handler", "codes": codes,
            "label": "error handler " + ",".join(str(c) for c in codes) if codes else "error handler"}


def _routes_for(routes, method, url):
    """Route units a test's client.get/post(url) reaches: same segments, a
    route's <var> or the test's {…} matching any one. Routes with that method first; among them, those
    matching every segment as written first (`/notes/new` is `/notes/new`, not also `/notes/<int:id>`)."""
    segs = url.rstrip("/").split("/") if url != "/" else [""]
    tiers = ([], [], [], [])  # (method, exact), (method, a var), (other method, exact), (other method, a var)
    for uid, e in routes:
        for meths, rurl in e["routes"]:
            rs = rurl.rstrip("/").split("/") if rurl != "/" else [""]
            if len(rs) == len(segs) and all(a == b or (a.startswith("<") and a.endswith(">")) or "{}" in b
                                            for a, b in zip(rs, segs)):
                tiers[(0 if method in meths else 2) + (0 if rs == segs else 1)].append(uid)
    return sorted(set(next((t for t in tiers if t), [])))


def _fixture(fixtures, rel, name):
    """A pytest fixture a test's parameter names: in its file, else in a conftest.py above it."""
    cands = fixtures.get(name, [])
    same = [u for u in cands if u.partition(":")[0] == rel]
    if same:
        return same[:1]
    d = posixpath.dirname(rel)
    up = [u for u in cands if posixpath.basename(u.partition(":")[0]) == "conftest.py"
          and _under(d, posixpath.dirname(u.partition(":")[0]))]
    return sorted(up, key=lambda u: -len(u))[:1]


def _under(d, base):
    return not base or d == base or d.startswith(base + "/")


def _endpoint(endpoints, P, rel, ep):
    if ep.startswith("."):  # url_for(".view"): the same blueprint
        bps = [b["name"] for b in P.mods.get(rel, {}).get("blueprints", {}).values() if b.get("name")]
        ep = (bps[0] + ep) if bps else ep[1:]
    return endpoints.get(ep)


def _path_index(ps):
    """(set of paths, path below templates/ or static/ -> [paths], basename -> [paths])"""
    stripped, base = collections.defaultdict(list), collections.defaultdict(list)
    for p in ps:
        parts = p.split("/")
        base[parts[-1]].append(p)
        for i, part in enumerate(parts[:-1]):
            if part in ("templates", "static"):
                stripped["/".join(parts[i + 1:])].append(p)
    return set(ps), stripped, base


def _match_path(lit, index):
    """The project file a literal names: the path itself, the path below
    templates/ or static/, or a basename (with an extension) only one file has;
    a literal with directories must then be a tail of that file's path."""
    ps, stripped, base = index
    lit = lit[2:] if lit.startswith("./") else lit.lstrip("/")
    if not lit or not PATH_LIT.fullmatch(lit):
        return None
    if lit in ps:
        return lit
    if len(stripped.get(lit, ())) == 1:
        return stripped[lit][0]
    b = lit.rstrip("/").rsplit("/", 1)[-1]
    if "." in b.strip(".") and len(base.get(b, ())) == 1 and ("/" not in lit or base[b][0].endswith("/" + lit)):
        return base[b][0]
    return None


def _template(rel, lit, index):
    """A template a template names: from the nearest templates/ dir above it, else by _match_path."""
    parts = rel.split("/")
    tpl = next(("/".join(parts[:i + 1]) for i in range(len(parts) - 2, -1, -1) if parts[i] == "templates"), None)
    for c in ([posixpath.join(tpl, lit)] if tpl else []) + [posixpath.join(posixpath.dirname(rel), lit)]:
        c = posixpath.normpath(c)
        if c in index[0]:
            return c
    return _match_path(lit, index)


# -- reading the graph --------------------------------------------------------
def own_hash(g, uid):
    """A hash of what a unit's own code does in the graph (its entry and its
    outgoing edges and facts), not who calls it: what a compile re-asks on."""
    x = g["units"].get(uid) or {}
    keep = {k: x[k] for k in ("calls", "error_calls", "refs", "uses", "data", "codes", "aborts", "facts") if k in x}
    if x.get("entry"):
        keep["entry"] = x["entry"]["label"]
    return hashlib.sha1(json.dumps(keep, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def find_unit(g, q):
    """A unit id from an id, or a symbol / file:symbol ending naming one unit."""
    if q in g["units"]:
        return q
    # (a template's piece: its symbol whole, `nav`, or with the end of its file, `base.html:nav`; never a `.` or
    # `/` inside the symbol, so `login` does not name `templates/login.html:form /auth/login`)
    hits = [i for i in g["units"] if i.endswith(":" + q) or (
        i.endswith("." + q) or i.endswith("/" + q) if not (":" in i and is_template(i)) else
        ":" in q and i.endswith("/" + q) and i[:-len(q) - 1].count(":") == 0)]
    if len(hits) == 1:
        return hits[0]
    raise KeyError("%r names %s" % (q, ("%d units: %s" % (len(hits), ", ".join(sorted(hits)[:8]))) if hits
                                     else "no unit"))


def _short(ids, here, limit):
    f = here.partition(":")[0]
    xs = [i.partition(":")[2] if i.partition(":")[0] == f and ":" in i else i for i in ids]
    return ", ".join(xs[:limit]) + (" +%d more" % (len(xs) - limit) if len(xs) > limit else "")


def label(g, uid):
    e = (g["units"].get(uid) or {}).get("entry")
    return e["label"] if e else ""


def reached(g, uid):
    """The entries (not tests) reaching uid, nearest first, as (id, hops)."""
    r = (g["units"].get(uid) or {}).get("reached_from") or {}
    return sorted(r.items(), key=lambda x: (x[1], x[0]))


def facts_line(g, uid, limit=6, hide=(), shown=()):
    """One compact line of a unit's graph facts, for a prompt ('' when none).
    `hide`: unit ids left out (the outline leaves tests out); `shown`: the
    units whose facts the prompt shows too (their `calls` already say they
    call this one, so they are not repeated under `called by`)."""
    U = g["units"]
    x = {k: [i for i in v if i not in hide] if isinstance(v, list) else v for k, v in (U.get(uid) or {}).items()}
    out = []
    if x.get("entry") and not x.get("test"):
        out.append("[%s]" % label(g, uid))
    ex = exercises(g, uid) if x.get("test") else {}
    if ex:
        es = sorted(ex, key=lambda e: (ex[e], e))
        out.append("exercises " + ", ".join(label(g, e) for e in es[:limit]) +
                   (" +%d more" % (len(es) - limit) if len(es) > limit else ""))
    for k, name in (("calls", "calls"), ("error_calls", "on error calls")):
        xs = [i for i in x.get(k, []) if not (U.get(i) or {}).get("test") and i not in ex]
        if xs:  # (a test's helpers and fixtures: what they reach is under `exercises`)
            out.append("%s %s%s" % (name, _short(xs, uid, limit),
                                    " (guessed: %s)" % _short(x["guessed"], uid, limit) if x.get("guessed") else ""))
    callers = [i for i in x.get("called_by", []) if (x.get("test") or not (U.get(i) or {}).get("test"))
               and i not in shown]
    if callers:  # (app code: the tests that call it are counted under `reached from`)
        out.append("called by " + _short(callers, uid, limit))
    users = [i for i in x.get("used_by", []) if not (U.get(i) or {}).get("test") and i not in shown]
    if users:
        out.append("used by " + _short(users, uid, limit))
    if x.get("codes"):
        out.append("codes " + ", ".join("%d%s" % (c, " (abort)" if c in x.get("aborts", []) else "")
                                         for c in x["codes"]))
    tpl = [i for i in x.get("uses", []) if is_template(i)]  # (the layout, block or macros a template uses)
    data = [i for i in x.get("uses", []) if i not in tpl] + x.get("data", [])
    if data:
        out.append("data " + _short(data, uid, limit))
    if tpl:
        out.append("uses " + _short(tpl, uid, limit))
    if x.get("refs"):
        out.append("refs " + _short(x["refs"], uid, limit))
    for k, vs in sorted((x.get("facts") or {}).items()):  # (a reader extension's own kinds: @fact.<name>)
        out.append("%s %s" % (k, ", ".join(vs[:limit]) + (" +%d more" % (len(vs) - limit) if len(vs) > limit else "")))
    other = [(e, d) for e, d in reached(g, uid) if e != uid]
    if other:
        out.append("reached from " + ", ".join(label(g, e) for e, _ in other[:3]) +
                   (" +%d more" % (len(other) - 3) if len(other) > 3 else ""))
    return "; ".join(out)


def exercises(g, t):
    """{entry id: hops} of the routes, handlers, hooks and commands a test reaches."""
    U = g["units"]
    return {e: d for e, d in reach(g, t).items() if e != t and (U[e].get("entry") or {}).get("kind") in
            ("route", "error-handler", "hook", "command")}


def unit_text(g, uid, st=style.PLAIN):
    """Every graph fact of one unit, a line each (for `aic graph`); st: its colours (style.py tokens)."""
    x = g["units"].get(uid) or {}
    lines = [st.unit(uid) + ("  " + st("dim", "[") + st.entry(label(g, uid)) + st("dim", "]") if x.get("entry")
                             else "")]
    ex = exercises(g, uid) if x.get("test") else {}
    if ex:
        lines.append("  %s %s" % (st.pad("head", "exercises:", 14), "; ".join("%s %s" % (
            st.entry(label(g, e)), st("dim", "(") + st.unit(e) + st("dim", ")")) for e in sorted(
            ex, key=lambda e: (ex[e], e)))))
    for k, name in (("calls", "calls"), ("error_calls", "on error"), ("guessed", "guessed"), ("called_by", "called by"),
                    ("uses", "uses"), ("used_by", "used by"), ("data", "data"), ("refs", "refs"),
                    ("refd_by", "referenced by"), ("handled_by", "errors handled by")):
        if x.get(k):
            lines.append("  %s %s" % (st.pad("head", name + ":", 14), ", ".join(st.auto(i) for i in x[k])))
    if x.get("codes"):
        lines.append("  %s %s" % (st.pad("head", "codes:", 14), ", ".join(
            st.code(c) + (st.aside(" (abort)") if c in x.get("aborts", []) else "") for c in x["codes"])))
    for k, vs in sorted((x.get("facts") or {}).items()):  # (a reader extension's own kinds: @fact.<name>)
        lines.append("  %s %s" % (st.pad("head", k + ":", 14), ", ".join(st.auto(v) for v in vs)))
    other, tests = reached(g, uid), 0 if x.get("test") else len(tests_reaching(g, [uid]))
    if other or tests:
        lines.append("  %s %s" % (st.pad("head", "reached from:", 14), "; ".join(
            "%s %s" % (st.entry(label(g, e)), st("dim", "(") + st.unit(e) + st.aside(", %d hop%s)" % (
                d, "" if d == 1 else "s"))) for e, d in other)
            + ("%s%s" % ("; " if other else "", st.figures("%d tests" % tests)) if tests else "")))
    return "\n".join(lines)


def summary_text(g, st=style.PLAIN):
    """The entry points, by kind, and edge counts."""
    lines = []
    for e in g["entries"]:
        x = g["units"][e]["entry"]
        if x["kind"] != "test":
            lines.append("%s %s %s" % (st.pad("dim", x["kind"], 14), st.entry(x["label"]) + " " * max(
                40 - len(x["label"]), 0), st.unit(e)))
    n = sum(1 for e in g["entries"] if g["units"][e]["entry"]["kind"] == "test")
    if n:
        lines.append("%s %s" % (st.pad("dim", "test", 14), st.figures("%d test functions" % n)))
    c = sum(len(x.get("calls", [])) + len(x.get("error_calls", [])) for x in g["units"].values())
    lines.append(st.figures("%d units, %d call edges, %d entry points" % (len(g["units"]), c, len(g["entries"]))))
    return "\n".join(lines)


def view_text(r, st=style.PLAIN):
    """concepts.graph_view as text: the summary, or each asked unit's facts (with `why`, --why: after each
    unit, which reader and which query file:line made each of its facts)."""
    g = r["graph"]
    why = r.get("why")
    if "concept" not in r and len(r["units"]) == len(g["units"]) and why is None:
        return summary_text(g, st)
    head = ["%s %s%s" % (st.key(r["concept"]["key"]), st("cyan", "(line %d)" % r["concept"]["line"]),
                         st.figures(": %d units" % len(r["units"])))] if "concept" in r else []
    out = []
    for i in r["units"]:
        out.append(unit_text(g, i, st))
        if why is not None:
            ws = why.get(i) or []
            out.append("  %s %s" % (st.pad("head", "why:", 14), "" if ws else st.aside("(no reader facts)")))
            w = max([len(x["fact"]) for x in ws] + [0])
            out += ["    %s  %s %s" % (st.auto(x["fact"]) + " " * (w - len(x["fact"])), st("bold", str(x["by"])),
                                       st.path(str(x["at"])) if x.get("at") else "") for x in ws]
    return "\n".join(head + out) or st.aside("(no code)")
