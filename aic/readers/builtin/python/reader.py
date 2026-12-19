"""The Python half of reader extension python: what Python code does, from tree-sitter's trees, resolved across the
project. Units come from the engine's base layer (split.py's Python rule: the ids aic's ast reader gave); this
adds their facts, no framework meaning (that is the extensions on top of it: flask):

- calls resolved through imports (module, alias, from-import, relative, packages, re-exports, star imports, the
  last binding winning), `self.`/`cls.` methods with base classes, `x = Cls(); x.m()`, `self.x = Cls()`, and
  `obj.m()` on an object of unknown class guessed when `m` is the one app method of that name (`guessed`);
  calls on an error path (an except body, the statements of a block that ends in raise / abort / a 4xx
  return, a raise's own calls, logging's error calls) are `error_calls`; a wrapping decorator is a call;
- module-level names a unit uses (`uses`, with the SQL tables they hold), functions and classes it names
  without calling them (`refs`), project files its string literals name (links, resolved by aic);
- data: env vars (`os.environ[...]`, `getenv`), files opened, SQL tables of statement-like strings;
- tests (`test…` functions in a test file), pytest fixtures a test or fixture takes (calls), the urls a test
  requests (`client.get("/x")`: links aic resolves to the routes they reach), mains (`if __name__ ...`, a
  package's `__main__.py`, a script), click-style commands (`@x.command`, `@x.group`) and argparse
  subcommands and `set_defaults(func=...)` handlers.

It leaves its project in ctx.shared["python"] (this module's names and `project`): flask walks the same units
with the same Walker and resolves names with it. Every fact carries `src` (the byte offsets that made it), so an
extension that owns a decorator (flask's routes) can drop what this one read there.
"""
import ast  # (only literal_eval: a string literal's value)
import collections
import re
import sys
import types

TEST_VERBS = {"get", "post", "put", "delete", "patch", "head", "options", "open"}
ERROR_CALLEES = {"abort", "error", "exception", "warning", "critical", "fail", "flash"}
FRAMEWORK = {"Flask", "Quart", "Blueprint", "FastAPI", "APIRouter", "Starlette", "Sanic", "Typer", "Celery",
             "getLogger", "SQLAlchemy", "LoginManager", "ArgumentParser"}
# method names too common to guess an object's class from (obj.get() is a dict far more often than an app class)
COMMON = set("""get set pop update items keys values append extend add remove discard close copy clear read write
readline split join strip format replace startswith endswith encode decode lower upper count index sort insert
setdefault find open run send start stop wait put flush seek tell save delete commit rollback execute executemany
executescript fetch fetchone fetchall load loads dump dumps parse render process handle call apply validate reset
refresh build connect emit log info debug warning error exception query filter all first one next match search sub
create insert_one find_one save_all send_all post patch head options submit result done cancel""".split())
ENV_CALLS = ("os.getenv", "getenv", "os.environ.get", "environ.get", "os.environ.setdefault", "environ.setdefault",
             "os.environ.pop", "os.putenv")
OPEN_CALLS = ("open", "io.open", "codecs.open")
DEFS = ("function_definition", "class_definition", "decorated_definition")
IMPORTS = ("import_statement", "import_from_statement", "future_import_statement")
COMPREHENSIONS = ("list_comprehension", "set_comprehension", "dictionary_comprehension", "generator_expression")
SEQUENCES = ("pattern_list", "tuple_pattern", "list_pattern", "tuple", "list", "expression_list", "list_splat_pattern",
             "list_splat", "parenthesized_expression")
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


def sql_tables(s):
    """{'table:users', ...}: the tables a SQL statement names; nothing when s does not read like one."""
    m = SQL_STMT.match(s)
    verb = re.match(r"[A-Za-z]+", m.group("stmt")).group() if m else ""
    if not (verb.isupper() or verb.islower()):
        return set()
    return {"table:" + t for t in (x.strip('"`[]').lower() for x in SQL_TABLE.findall(s)) if t not in SQL_NOT_TABLE}


# -- the tree -------------------------------------------------------------------
def T(n):
    return n.text.decode("utf-8", "replace")


def kids(n):
    """A node's named children, comments left out."""
    return [c for c in n.named_children if c.type != "comment"] if n is not None else []


def un(n):
    """A node without the parentheses around it (Python's own tree has none)."""
    while n is not None and n.type == "parenthesized_expression" and len(kids(n)) == 1:
        n = kids(n)[0]
    return n


def field(n, name):
    return n.child_by_field_name(name) if n is not None else None


def dotted(n):
    """a / a.b.c as text; None for anything else (a call, a subscript)."""
    n = un(n)
    if n is None:
        return None
    if n.type == "identifier":
        return T(n)
    if n.type == "attribute":
        base = dotted(field(n, "object"))
        return base + "." + T(field(n, "attribute")) if base else None
    return None


def _parts(n):
    n = un(n)
    return [n] if n is not None and n.type == "string" else kids(n) if n is not None and \
        n.type == "concatenated_string" else []


def _prefix(p):
    """A string's prefix letters, lower case (`rb"x"` -> 'rb')."""
    return T(p.children[0]).lower().rstrip("'\"") if p.children else ""


def is_fstring(n):
    """A string (or a concatenation) that is an f-string: Python's JoinedStr."""
    return any("f" in _prefix(p) for p in _parts(n))


def str_value(n):
    """A plain string literal's value (`"a" "b"` too); None for anything else (bytes, an f-string)."""
    ps = _parts(n)
    if not ps or any(p.type != "string" or set(_prefix(p)) & set("bf") for p in ps):
        return None
    try:
        v = ast.literal_eval(" ".join(T(p) for p in ps))
    except (ValueError, SyntaxError, MemoryError, RecursionError):
        return None
    return v if isinstance(v, str) else None


def joined(n, hole):
    """An f-string's text with `hole` for each {…} (its constants as Python reads them)."""
    out = []
    for p in _parts(n):
        raw = "r" in _prefix(p)
        for c in p.children:
            if c.type == "interpolation":
                out.append(hole)
            elif c.type == "string_content":
                s = T(c).replace("{{", "{").replace("}}", "}") if "f" in _prefix(p) else T(c)
                if not raw:
                    try:
                        s = ast.literal_eval('"""' + s.replace('"', '\\"') + '"""')
                    except (ValueError, SyntaxError, MemoryError, RecursionError):
                        pass
                out.append(s)
    return "".join(out)


def interpolations(n):
    """The expressions an f-string formats (not their format specs)."""
    return [field(c, "expression") for p in _parts(n) for c in p.children if c.type == "interpolation"
            and field(c, "expression") is not None]


def int_value(n):
    n = un(n)
    if n is None or n.type != "integer":
        return None
    try:
        v = ast.literal_eval(T(n))
    except (ValueError, SyntaxError):
        return None
    return v if type(v) is int else None


def code(n):
    v = int_value(n)
    return v if v is not None and 100 <= v <= 599 else None


def call_parts(n):
    """A call -> (function, [positional args], [(keyword or None for **, value)])."""
    f, a = field(n, "function"), field(n, "arguments")
    args, kws = [], []
    if a is not None and a.type == "generator_expression":
        args.append(a)
    else:
        for c in kids(a):
            if c.type == "keyword_argument":
                kws.append((T(field(c, "name")), field(c, "value")))
            elif c.type == "dictionary_splat":
                kws.append((None, (kids(c) or [None])[0]))
            else:
                args.append(c)
    return f, args, kws


def kw(n, name):
    return next((v for k, v in call_parts(n)[2] if k == name), None) if n is not None else None


def strs(n):
    """A literal tuple/list/set of strings -> list, else None."""
    n = un(n)
    if n is not None and n.type in ("tuple", "list", "set", "expression_list"):
        vs = [str_value(e) for e in kids(n)]
        return vs if all(v is not None for v in vs) else None
    return None


def elts(n):
    """The elements of a tuple / list / set (and `a, b` without parentheses), else None."""
    n = un(n)
    return kids(n) if n is not None and n.type in ("tuple", "list", "set", "expression_list") else None


def definition(n):
    """(definition node, [decorator expressions]) of a def / class, decorated or not."""
    if n.type == "decorated_definition":
        return field(n, "definition"), [un(kids(d)[0]) for d in kids(n) if d.type == "decorator" and kids(d)]
    return n, []


def name_of(n):
    return T(field(n, "name"))


def body(n):
    return kids(field(n, "body"))


def assign_parts(n):
    """An assignment -> (targets, value, annotated): `a = b = f()` -> ([a, b], f(), False)."""
    targets = []
    annotated = field(n, "type") is not None
    while n is not None and n.type == "assignment":
        left = un(field(n, "left"))
        if left is not None and left.type == "tuple_pattern" and len(kids(left)) == 1 and \
                not any(c.type == "," for c in left.children):
            left = kids(left)[0]
        targets.append(left)
        n = field(n, "right")
    return targets, n, annotated


def store_names(t):
    """The names an assignment target binds (`a, (b, *c)` -> a, b, c)."""
    t = un(t)
    if t is None:
        return []
    if t.type == "identifier":
        return [T(t)]
    if t.type in SEQUENCES:
        return [x for c in kids(t) for x in store_names(c)]
    return []


def params(n):
    """A def's / lambda's parameters: -> ([(name, kind)], [default values]); kind: '' or 'var' (*a, **k)."""
    out, defaults = [], []
    for c in kids(field(n, "parameters")):
        if c.type == "identifier":
            out.append((T(c), ""))
        elif c.type in ("default_parameter", "typed_default_parameter"):
            nm = field(c, "name")
            if nm is not None and nm.type == "identifier":
                out.append((T(nm), ""))
            if field(c, "value") is not None:
                defaults.append(field(c, "value"))
        elif c.type in ("typed_parameter", "list_splat_pattern", "dictionary_splat_pattern"):
            x = c if c.type != "typed_parameter" else (kids(c) or [None])[0]
            if x is None:
                continue
            if x.type == "identifier":
                out.append((T(x), ""))
            else:
                ids = [y for y in kids(x) if y.type == "identifier"]
                if ids:
                    out.append((T(ids[0]), "var"))
    return out, defaults


def walk_module_level(n):
    """Import statements inside a module-level statement, not inside a def, class or lambda."""
    if n.type in IMPORTS:
        yield n
    elif n.type not in DEFS + ("lambda",):
        for c in kids(n):
            yield from walk_module_level(c)


def bindings(n, pkg):
    """An import statement -> {bound name: dotted target} ('*' -> [modules])."""
    out = {}

    def clean(x):
        return "".join(T(x).split())
    if n.type == "import_statement":
        for c in kids(n):
            if c.type == "aliased_import":
                out[T(field(c, "alias"))] = clean(field(c, "name"))
            elif c.type == "dotted_name":
                out[clean(c).split(".")[0]] = clean(c).split(".")[0]
        return out
    level, base = 0, ""
    if n.type == "future_import_statement":
        base = "__future__"
    else:
        m = field(n, "module_name")
        if m is not None and m.type == "relative_import":
            level = sum(T(c).count(".") for c in m.children if c.type == "import_prefix")
            base = "".join(clean(c) for c in kids(m) if c.type == "dotted_name")
        elif m is not None:
            base = clean(m)
    if level:
        up = pkg[:len(pkg) - (level - 1)] if level - 1 <= len(pkg) else []
        base = ".".join(up + ([base] if base else []))
    if any(c.type == "wildcard_import" for c in n.children):
        out.setdefault("*", []).append(base)
    for c in n.children_by_field_name("name"):
        if c.type == "aliased_import":
            nm, alias = clean(field(c, "name")), T(field(c, "alias"))
        else:
            nm = alias = clean(c)
        out[alias] = (base + "." + nm) if base else nm
    return out


def bound(nodes, module_scope):
    """Names a unit binds: parameters, assignments, loop/with/except targets, imports, nested defs; minus
    `global` ones. At module scope only what nested functions, lambdas and comprehensions bind."""
    out, glob = set(), set()

    def walk(n, inner, top=False, extra=()):
        t = n.type
        if t == "decorated_definition":
            d, _ = definition(n)
            if d is not None:
                walk(d, inner, top, [x for x in kids(n) if x.type == "decorator"])
            return
        if t in ("function_definition", "lambda"):
            out.update(p for p, _ in params(n)[0])
            if inner and not top and t != "lambda":
                out.add(name_of(n))
            inner = True
        elif t == "class_definition" and inner:
            out.add(name_of(n))
        elif t in COMPREHENSIONS:
            inner = True
        elif t == "global_statement":
            glob.update(T(c) for c in kids(n) if c.type == "identifier")
        elif t in IMPORTS and inner:
            out.update(k for k in bindings(n, []) if k != "*")
        if inner:
            if t == "assignment":
                for x in assign_parts(n)[0]:
                    out.update(store_names(x))
            elif t in ("augmented_assignment", "for_statement", "for_in_clause"):
                out.update(store_names(field(n, "left")))
            elif t == "named_expression":
                out.update(store_names(field(n, "name")))
            elif t == "delete_statement":
                out.update(x for c in kids(n) for x in store_names(c))
            elif t == "with_item" and un(field(n, "value")) is not None and un(field(n, "value")).type == "as_pattern":
                out.update(x for c in kids(field(un(field(n, "value")), "alias")) for x in store_names(c))
            elif t in ("except_clause", "except_group_clause"):
                v = field(n, "value")
                if v is not None and v.type == "as_pattern":
                    out.update(T(c) for c in kids(field(v, "alias")) if c.type == "identifier")
        for c in n.named_children:  # (a comment binds nothing)
            walk(c, inner)
        for c in extra:
            walk(c, inner)

    for n in nodes:
        walk(n, not module_scope, True)
    return out - glob


def error_return(n):
    if n.type != "return_statement":
        return False
    v = elts((kids(n) or [None])[0])
    return v is not None and any((code(e) or 0) >= 400 for e in v[1:])


def error_exit(n):
    if n.type == "raise_statement" or error_return(n):
        return True
    n = un(n)
    return n.type == "call" and (dotted(field(n, "function")) or "").rsplit(".", 1)[-1] == "abort"


def normal_exit(n):
    if n.type == "return_statement":
        return not error_return(n)
    if n.type in DEFS + ("lambda",):
        return False
    return any(normal_exit(c) for c in kids(n))


def error_tail(stmts):
    """Indexes of a block's statements on its error path: when the block ends in abort / raise / a 4xx-5xx
    return, those after the last one that can still leave normally."""
    if not stmts or not error_exit(stmts[-1]):
        return set()
    start = max((i + 1 for i, s in enumerate(stmts[:-1]) if normal_exit(s)), default=0)
    return set(range(start, len(stmts)))


# -- walking a unit --------------------------------------------------------------
class Walker:
    """Walks one unit's code the way aic's ast reader did: what is visited (not annotations, not a bare string
    statement, a decorator as a call of it), in which order, and which statements are on an error path. The
    hooks (on_*) are where a reader keeps what it wants; this one keeps calls, names and generic data.
    `skip_decorator(d, top)`: a decorator a reader reads itself (not visited)."""

    def __init__(self, locs, test=False, pkg=()):
        self.locals, self.test, self.pkg = locs, test, list(pkg)
        self.calls, self.names, self.data, self.strings, self.urls = [], [], {}, [], []
        self.imports, self.types, self.parsers, self.attrs, self.loops = {}, {}, {}, {}, {}
        self.subcommands, self.cmds = [], []

    def skip_decorator(self, d, top):
        return False

    def keep(self, value, n):
        self.data.setdefault(value, set()).add(n.start_byte)

    # -- the walk
    def visit(self, n, err=False):
        if n is None or n.type == "comment":
            return
        getattr(self, "v_" + n.type, self.generic)(n, err)

    def generic(self, n, err):
        for c in kids(n):
            self.visit(c, err)

    def stmt(self, s, err):
        if str_value(s) is None:  # (a bare string is a docstring)
            self.visit(s, err)

    def block(self, stmts, err):
        tail = error_tail(stmts)
        for i, s in enumerate(stmts):
            self.stmt(s, err or i in tail)

    def v_block(self, n, err):  # (a loop's / with's body: no error path of its own)
        for s in kids(n):
            self.stmt(s, err)

    def v_module(self, n, err):
        self.v_block(n, err)

    def deco(self, d, err):
        name = dotted(d)
        if name:  # @login_required wraps the function: a call of it
            self.calls.append([name, err, d.start_byte])
        else:
            self.visit(d, err)

    def args(self, n, err):
        for d in params(n)[1]:
            self.visit(d, err)

    def v_decorated_definition(self, n, err):
        d, decs = definition(n)
        if d is not None and d.type == "function_definition":
            self.nested_def(d, decs, err)
        elif d is not None:
            self.nested_class(d, decs, err)

    def v_function_definition(self, n, err):
        self.nested_def(n, [], err)

    def v_class_definition(self, n, err):
        self.nested_class(n, [], err)

    def nested_def(self, n, decs, err):
        for d in decs:
            if not self.skip_decorator(d, False):
                self.deco(d, err)
            self.on_nested_decorator(d, n)
        self.args(n, err)
        self.block(body(n), err)

    def on_nested_decorator(self, d, fn):
        pass

    def nested_class(self, n, decs, err):
        for d in decs:
            self.deco(d, err)
        self.bases(n, err)
        self.block(body(n), err)

    def bases(self, n, err):
        sup = field(n, "superclasses")
        cs = kids(sup)
        for b in [c for c in cs if c.type != "keyword_argument"] + [field(c, "value") for c in cs
                                                                    if c.type == "keyword_argument"]:
            self.visit(b, err)

    def v_lambda(self, n, err):
        self.args(n, err)
        self.visit(field(n, "body"), err)

    def v_type(self, n, err):  # (an annotation: a type named in a signature is not a use)
        pass

    def v_keyword_argument(self, n, err):
        self.visit(field(n, "value"), err)

    def v_global_statement(self, n, err):
        pass

    v_nonlocal_statement = v_global_statement

    def v_dotted_name(self, n, err):
        pass

    def v_if_statement(self, n, err):
        self._if(field(n, "condition"), field(n, "consequence"), n.children_by_field_name("alternative"), err)

    def _if(self, cond, cons, alts, err):
        self.visit(cond, err)
        self.block(kids(cons), err)
        if alts and alts[0].type == "elif_clause":  # (Python's tree: an `elif` is an `if` in the `else`)
            e = alts[0]
            self._if(field(e, "condition"), field(e, "consequence"), alts[1:], err)
        elif alts:
            self.block(body(alts[0]), err)

    def v_try_statement(self, n, err):
        self.block(body(n), err)
        for c in kids(n):
            if c.type in ("except_clause", "except_group_clause"):
                v = field(c, "value")
                if v is not None:  # (its type is visited; `as e` is not a name used)
                    self.visit(kids(v)[0] if v.type == "as_pattern" else v, err)
                self.block(kids([x for x in kids(c) if x.type == "block"][-1]), True)
            elif c.type in ("else_clause", "finally_clause"):
                self.block(kids([x for x in kids(c) if x.type == "block"][-1]), err)

    def v_match_statement(self, n, err):  # (a case's pattern is not visited)
        self.visit(field(n, "subject"), err)
        for c in kids(field(n, "body")):
            if c.type == "case_clause":
                self.visit(field(c, "guard"), err)
                self.v_block(field(c, "consequence"), err)

    def v_raise_statement(self, n, err):
        self.on_raise(n)
        self.generic(n, True)

    def on_raise(self, n):
        pass

    def v_return_statement(self, n, err):
        self.on_return(n)
        self.generic(n, err)

    def on_return(self, n):
        pass

    def v_for_statement(self, n, err):
        it = dotted(field(n, "right"))
        t = un(field(n, "left"))
        if t is not None and t.type == "identifier" and it:
            self.loops[T(t)] = it
        self.generic(n, err)

    def v_assignment(self, n, err):
        targets, value, annotated = assign_parts(n)
        if annotated:
            for t in targets:
                self.visit(t, err)
            self.visit(value, err)
            return
        v = un(value)
        if len(targets) == 1 and targets[0] is not None and targets[0].type == "identifier" and v is not None \
                and v.type == "call":
            t, f = T(targets[0]), dotted(field(v, "function"))
            if f and t in self.locals:
                self.types.setdefault(t, f)
            p = parser_name(v)
            if p:
                self.parsers[t] = p
        for t in targets:  # self.x = Cls(...): self.x.m() is Cls.m
            if t is not None and t.type == "attribute" and un(field(t, "object")).type == "identifier" and \
                    T(un(field(t, "object"))) == "self" and v is not None and v.type == "call" and \
                    dotted(field(v, "function")):
                self.attrs.setdefault(T(field(t, "attribute")), dotted(field(v, "function")))
        for t in targets:
            self.visit(t, err)
        self.visit(value, err)

    def v_with_item(self, n, err):
        v = un(field(n, "value"))
        if v is not None and v.type == "as_pattern":
            e, al = un(kids(v)[0]) if kids(v) else None, kids(field(v, "alias"))
            if al and un(al[0]).type == "identifier" and e is not None and e.type == "call" and \
                    dotted(field(e, "function")):
                self.types.setdefault(T(un(al[0])), dotted(field(e, "function")))
        self.generic(n, err)

    def v_import_statement(self, n, err):
        self.imports.update({k: v for k, v in bindings(n, self.pkg).items() if k != "*"})

    v_import_from_statement = v_future_import_statement = v_import_statement

    def v_identifier(self, n, err):
        if T(n) in self.locals or self.ctx_name(T(n)):
            return
        self.names.append([T(n), err, n.start_byte])

    def ctx_name(self, name):
        """A name a reader reads itself (flask's session / g); not a use."""
        return False

    def v_attribute(self, n, err):
        chain = dotted(n)
        if not chain:
            return self.visit(field(n, "object"), err)
        head = chain.split(".")[0]
        if head in self.locals and head not in ("self", "cls"):
            return
        if self.ctx_name(head):
            return self.on_ctx_attribute(chain, n)
        self.names.append([chain, err, n.start_byte])

    def on_ctx_attribute(self, chain, n):
        pass

    def v_subscript(self, n, err):
        subs = n.children_by_field_name("subscript")
        key = str_value(subs[0]) if len(subs) == 1 else None
        chain = dotted(field(n, "value"))
        if key is not None and chain:
            self.on_key(chain, key, n)
        self.generic(n, err)

    def on_key(self, chain, key, n):
        if chain in ("os.environ", "environ"):
            self.keep("env:" + key, n)

    def v_comparison_operator(self, n, err):
        ops = n.children_by_field_name("operators")
        xs = kids(n)
        if len(ops) == 1 and len(xs) == 2 and T(ops[0]).split() in (["in"], ["not", "in"]) and \
                str_value(xs[0]) is not None:
            self.on_in(dotted(xs[1]), str_value(xs[0]), n)
        self.generic(n, err)

    def on_in(self, c, key, n):
        if c in ("os.environ", "environ"):
            self.keep("env:" + key, n)

    def v_string(self, n, err):
        if is_fstring(n):
            for x in sql_tables(joined(n, "?")):
                self.keep(x, n)
            for e in interpolations(n):
                self.visit(e, err)
            return
        v = str_value(n)
        if v is None:
            return
        for x in sql_tables(v):
            self.keep(x, n)
        if len(v) < 300 and PATH_LIT.fullmatch(v) and ("." in v or "/" in v):
            self.strings.append([v, n.start_byte])

    v_concatenated_string = v_string

    def v_call(self, n, err):
        f, args, kws = call_parts(n)
        fn = dotted(f)
        last = fn.rsplit(".", 1)[-1] if fn else None
        e = err or last in ERROR_CALLEES
        if fn:
            if self.ctx_name(fn.split(".")[0]):
                self.on_ctx_call(fn, n)
            else:
                self.calls.append([fn, e, n.start_byte])
        else:
            uf = un(f)
            obj = un(field(uf, "object")) if uf is not None and uf.type == "attribute" else None
            if obj is not None and obj.type == "call" and dotted(field(obj, "function")):  # Cls(...).method()
                self.calls.append([dotted(field(obj, "function")) + "()." + T(field(uf, "attribute")), e, n.start_byte])
            elif obj is not None:  # x[k].method(): only a method name to go by
                self.calls.append(["?." + T(field(uf, "attribute")), e, n.start_byte])
            self.visit(f, e)
        if fn:
            self.special(fn, last, n, args, kws)
        for a in args:
            self.visit(a, e)
        for _, v in kws:
            self.visit(v, e)

    def on_ctx_call(self, fn, n):
        pass

    def special(self, fn, last, n, args, kws):
        """A call's own meaning (this reader: env vars, files, argparse, a test's requests)."""
        first = args[0] if args else None
        if fn in ENV_CALLS and str_value(first) is not None:
            self.keep("env:" + str_value(first), n)
        elif fn in OPEN_CALLS and str_value(first) is not None:
            self.keep("file:" + str_value(first), n)
        elif last == "add_parser" and str_value(first) and str_value(first) not in self.subcommands:
            self.subcommands.append(str_value(first))
        elif last == "set_defaults" and un(field(n, "function")).type == "attribute" and dotted(kw(n, "func")):
            obj = un(field(un(field(n, "function")), "object"))
            name = self.parsers.get(T(obj)) if obj.type == "identifier" else parser_name(obj)
            if name:
                self.cmds.append([name, dotted(kw(n, "func"))])
        if self.test and last in TEST_VERBS and "." in fn and first is not None:
            url = str_value(first) if str_value(first) is not None else (joined(first, "{}") if is_fstring(first)
                                                                           else None)
            if url and url.startswith("/"):
                meth = (str_value(kw(n, "method")) or "GET") if last == "open" else last
                self.urls.append([meth.upper(), url.split("?")[0].split("#")[0], n.start_byte])

    def facts(self):
        d = {"calls": self.calls, "names": self.names, "data": self.data, "strings": self.strings,
             "urls": self.urls, "imports": self.imports, "types": self.types, "attrs": self.attrs,
             "locals": sorted(self.locals), "subcommands": self.subcommands, "cmds": self.cmds}
        return {k: v for k, v in d.items() if v}


def parser_name(call):
    """sub.add_parser("name", ...) -> 'name'."""
    call = un(call)
    if call is not None and call.type == "call":
        f = un(field(call, "function"))
        if f is not None and f.type == "attribute" and T(field(f, "attribute")) == "add_parser":
            a = call_parts(call)[1]
            return str_value(a[0]) if a else None
    return None


# -- a file ------------------------------------------------------------------------
def modname(rel):
    if not rel.endswith(".py"):  # a script
        return rel.replace("/", ".")
    m = rel[:-3].replace("/", ".")
    return m[:-9] if m.endswith(".__init__") else m


def is_test(rel):
    parts = rel.split("/")
    base = parts[-1]
    return "tests" in parts[:-1] or "test" in parts[:-1] or base.startswith("test_") or base.endswith("_test.py") \
        or base == "conftest.py"


def defined(n):
    """Module names a top-level def / class / plain assignment binds."""
    d, _ = definition(n)
    if d is not None and d.type in ("function_definition", "class_definition"):
        return [name_of(d)]
    if n.type == "assignment":
        return [T(t) for t in assign_parts(n)[0] if t is not None and t.type == "identifier"]
    return []


def all_names(n):
    """The names of a plain `a = b = 1` / `x: int = 1` (every target a name), else None."""
    if n.type != "assignment":
        return None
    ts = assign_parts(n)[0]
    return [T(t) for t in ts] if ts and all(t is not None and t.type == "identifier" for t in ts) else None


def todo_of(root):
    """The units of a module, as the base layer cut them: [(symbol, kind, nodes, class)], and per module the
    statements (for imports, aliases, module names)."""
    stmts = [c for c in root.named_children if c.type != "comment"]
    todo, rest = [], []
    for i, n in enumerate(stmts):
        d, _ = definition(n)
        names = all_names(n)
        if d is not None and d.type == "function_definition":
            todo.append((name_of(d), "def", n, None))
        elif d is not None and d.type == "class_definition":
            cls = name_of(d)
            todo.append((cls, "class", n, None))
            for m in body(d):
                md, _ = definition(m)
                if md is not None and md.type == "function_definition":
                    todo.append(("%s.%s" % (cls, name_of(md)), "def", m, cls))
        elif names:
            todo += [(t, "name", n, None) for t in names]
        elif n.type == "if_statement" and main_test(field(n, "condition")):
            todo.append(("__main__", "main", n, None))
        elif n.type not in IMPORTS and not (i == 0 and str_value(n) is not None):
            rest.append(n)
    if rest:
        todo.append(("<module>", "module", rest, None))
    return stmts, todo


def main_test(cond):
    stack = [cond]
    while stack:
        n = stack.pop()
        if n is None:
            continue
        if n.type == "identifier" and T(n) == "__name__" or n.type == "string" and str_value(n) == "__name__":
            return True
        stack.extend(n.children)
    return False


def file_facts(rel, root, test):
    """One Python file's facts: its imports, top-level names, classes, and per unit (the base layer's ids)
    what the code does, unresolved (names as written, with the byte offsets they are at)."""
    name = modname(rel)
    pkg = name.split(".") if rel.endswith("__init__.py") else name.split(".")[:-1]
    out = {"kind": "py", "module": name, "imports": {}, "defs": {}, "classes": {}, "framework": [], "consts": {},
           "units": {}, "at": {}, "stars": [], "pkg": pkg, "todo": []}
    stmts, todo = todo_of(root)

    def bind_imports(n, i, nested):
        for k, v in bindings(n, pkg).items():
            if k == "*":
                out["stars"] += [[b, i] for b in v]
            elif not nested or k not in out["imports"]:  # (try: import a / except: import b as a: the first)
                out["imports"][k] = v
                out["at"][k] = [i, "import"]

    for i, n in enumerate(stmts):
        for k in defined(n):
            out["at"][k] = [i, "def"]
        d, _ = definition(n)
        is_def = d is not None and d.type in ("function_definition", "class_definition")
        if not is_def and n.type not in IMPORTS:
            for x in walk_module_level(n):  # imports inside module-level try / if / with blocks
                bind_imports(x, i, True)
        names = all_names(n)
        if is_def and d.type == "function_definition":
            out["defs"][name_of(d)] = "def"
        elif is_def:
            cls = name_of(d)
            out["defs"][cls] = "class"
            meths = [definition(m)[0] for m in body(d)]
            sup = kids(field(d, "superclasses"))
            out["classes"][cls] = {
                "methods": [name_of(m) for m in meths if m is not None and m.type == "function_definition"],
                "bases": [b for b in (dotted(x) for x in sup if x.type not in ("keyword_argument", "list_splat",
                                                                              "dictionary_splat")) if b],
                "aliases": {T(t): dotted(v) for m in body(d) if m.type == "assignment" and field(m, "type") is None
                            for ts, v, _ in [assign_parts(m)] if dotted(v) for t in ts
                            if t is not None and t.type == "identifier"}}
        elif names:
            v = assign_parts(n)[1]
            for t in names:
                out["defs"][t] = "name"
                module_name(out, t, v)
        elif n.type == "if_statement" and main_test(field(n, "condition")):
            pass
        elif n.type in IMPORTS:
            bind_imports(n, i, False)
        elif n.type == "assignment" and field(n, "type") is None:
            ts, v, _ = assign_parts(n)
            t0 = un(field(n, "left"))
            if len(ts) == 1 and t0 is not None and t0.type in ("pattern_list", "tuple_pattern") and \
                    elts(v) is not None and un(v).type in ("tuple", "expression_list") and len(kids(t0)) == len(elts(v)):
                for t, x in zip(kids(t0), elts(v)):  # A, B = mod.A, mod.B: aliases
                    dx = dotted(x)
                    if t.type == "identifier" and dx and dx.split(".")[0] in out["imports"]:
                        head, _, tail = dx.partition(".")
                        out["imports"].setdefault(T(t), out["imports"][head] + ("." + tail if tail else ""))
    out["todo"] = todo
    return out


def module_name(out, name, value):
    v = un(value)
    if v is not None and v.type == "call":
        last = (dotted(field(v, "function")) or "").rsplit(".", 1)[-1]
        if last in FRAMEWORK:
            out["framework"].append(name)
    elif elts(v) and all(int_value(e) is not None for e in elts(v)):
        out["consts"][name] = [int_value(e) for e in elts(v)]


def unit_nodes(kind, node):
    return node if isinstance(node, list) else [node]


def read_unit(walker, sym, kind, node, cls, skip_top=None):
    """Walk one unit with `walker` (a Walker); -> its decorators' entry facts {command} and fixture."""
    u = walker
    f = {}
    if kind == "def":
        d, decs = definition(node)
        entry, fixture = {}, False
        for x in decs:
            call = x if x.type == "call" else None
            full = dotted(field(call, "function") if call is not None else x) or ""
            last = full.rsplit(".", 1)[-1]
            obj = full.rsplit(".", 1)[0] if "." in full else None
            first = (call_parts(call)[1] or [None])[0] if call is not None else None
            if skip_top is not None and skip_top(x, d, sym):
                continue
            if last in ("command", "group") and (obj or call is not None) and not (obj or "").endswith(".cli"):
                n = str_value(first) if first is not None else str_value(kw(call, "name"))
                entry.setdefault("command", n or sym.rsplit(".", 1)[-1].replace("_", "-"))
            elif last == "fixture":
                fixture = True
            else:
                u.deco(x, False)
        if entry:
            f["entry"] = entry
        if fixture:
            f["fixture"] = True
        u.args(d, False)
        f["params"] = [p for p, k in params(d)[0] if not k]
        u.block(body(d), False)
    elif kind == "class":
        d, decs = definition(node)
        for x in decs:
            u.deco(x, False)
        u.bases(d, False)
        u.block([m for m in body(d) if (definition(m)[0] or m).type != "function_definition"], False)
    elif kind == "name":
        v = assign_parts(node)[1]
        if v is not None:
            u.visit(v)
    else:
        for x in unit_nodes(kind, node):
            u.stmt(x, False) if kind == "module" else u.visit(x)
    f.update(u.facts())
    if cls:
        f["cls"] = cls
    return f


def merge(units, uid, f):
    """Same-named definitions are one unit: their facts too."""
    if uid in units:
        old = units[uid]
        for k, v in f.items():
            if isinstance(v, list) and isinstance(old.get(k), list):
                old[k] = old[k] + [x for x in v if x not in old[k]]
            elif isinstance(v, dict) and k == "data" and isinstance(old.get(k), dict):
                for x, offs in v.items():
                    old[k].setdefault(x, set()).update(offs)
            else:
                old.setdefault(k, v)
    else:
        units[uid] = f


# -- the project -------------------------------------------------------------------
class Project:
    """Name resolution over every file's facts (aic's ast reader's rules)."""

    def __init__(self, files, units):
        self.files, self.units = files, units
        self.mods = {rel: f for rel, f in files.items() if f.get("kind") == "py"}
        self.by_tail = collections.defaultdict(list)
        for rel in self.mods:
            if rel.endswith(".py"):  # (a script is run, not imported)
                self.by_tail[modname(rel).rsplit(".", 1)[-1]].append(rel)
        self.methods = collections.defaultdict(list)  # method name -> (file, class) (app code only)
        for rel, f in self.mods.items():
            for c, info in f["classes"].items():
                for m in info["methods"]:
                    if not units.get("%s:%s.%s" % (rel, c, m), {}).get("test"):
                        self.methods[m].append((rel, c))
        self._imported, self._attrs = {}, None
        self.guessed = set()

    def module(self, importer, dotted_name):
        """The project file a dotted module name names, seen from `importer`: its own path from the root, else
        the one under the importer's directory or an ancestor (a script's sys.path), the nearest."""
        want = dotted_name.replace(".", "/")
        best, depth = None, -1
        for rel in self.by_tail.get(dotted_name.rsplit(".", 1)[-1], ()):
            stem = rel[:-12] if rel.endswith("/__init__.py") else rel[:-3]
            if stem == want:
                return rel
            if stem.endswith("/" + want):
                base = stem[:-len(want)]
                if (_dirname(importer) + "/").startswith(base) and len(base) > depth:
                    best, depth = rel, len(base)
        return best

    def imported(self, rel):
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
        """[unit id] that `text` (a.b.c as written in a unit of rel) names (a class called: also its
        __init__)."""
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
        """obj.name() on an object of unknown class: the one app method of that name, when rel can see its
        module, never a common name."""
        cands = self.methods.get(name, [])
        if name in COMMON or name.startswith("__") or len(cands) != 1:
            return []
        r, c = cands[0]
        if r != rel and r not in self.imported(rel):
            return []
        self.guessed.add("%s:%s.%s" % (r, c, name))
        return ["%s:%s.%s" % (r, c, name)]

    def class_of(self, rel, raw, text):
        for x in self.lookup(rel, raw, text):
            r, _, c = x.partition(":")
            if c in self.mods.get(r, {}).get("classes", {}):
                return r, c
        return None

    def attr_type(self, rel, cls, attr):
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


def _dirname(p):
    return p.rsplit("/", 1)[0] if "/" in p else ""


def fixture_of(fixtures, rel, name):
    """A pytest fixture a test's parameter names: in its file, else in a conftest.py above it."""
    cands = fixtures.get(name, [])
    same = [u for u in cands if u.partition(":")[0] == rel]
    if same:
        return same[:1]
    d = _dirname(rel)
    up = [u for u in cands if u.partition(":")[0].rsplit("/", 1)[-1] == "conftest.py"
          and _under(d, _dirname(u.partition(":")[0]))]
    return sorted(up, key=lambda u: -len(u))[:1]


def _under(d, base):
    return not base or d == base or d.startswith(base + "/")


# -- the facts ---------------------------------------------------------------------
def read(files, ctx):
    """Every Python file's facts, unresolved: {rel: file facts} (a file Python would not parse: kind 'file')."""
    out = {}
    for rel in sorted(files):
        m = ctx.memo(rel)  # (a file's facts are its own: kept while it is the same)
        if "facts" in m:
            out[rel] = m["facts"]
            continue
        root = ctx.tree(rel)
        if root is None or not python_ok(root):
            out[rel] = m["facts"] = {"kind": "file"}
            continue
        test = is_test(rel)
        f = file_facts(rel, root, test)
        for sym, kind, node, cls in f["todo"]:
            locs = bound(unit_nodes(kind, node), kind != "def")
            merge(f["units"], "%s:%s" % (rel, sym), read_unit(Walker(locs, test, f["pkg"]), sym, kind, node, cls))
        out[rel] = f
        m["facts"] = dict({k: v for k, v in f.items() if k != "todo"}, units={
            uid: dict(raw, data={k: sorted(v) for k, v in raw["data"].items()}) if raw.get("data") else raw
            for uid, raw in f["units"].items()})
    return out


def python_ok(root):
    import split  # (the engine's base layer: the same rule as its Python units)
    return split.python_ok(root)


def entries_of(P, raws, units):
    """The entries this reader knows, as aic's ast reader ordered them, before (`chain`) and after (`entries`)
    argparse's set_defaults handlers: -> (chain, entries, how {uid: what made it})."""
    chain, how = {}, {}
    for uid, (rel, raw) in raws.items():
        e, sym = raw.get("entry") or {}, uid.partition(":")[2]
        script = not rel.endswith(".py")
        test = units.get(uid, {}).get("test")
        if e.get("command"):
            chain[uid], how[uid] = {"kind": "command", "label": "command " + e["command"]}, "command"
        elif test and P.kind(uid) == "def" and sym.rsplit(".", 1)[-1].startswith("test"):
            chain[uid], how[uid] = {"kind": "test", "label": "test " + sym}, "test"
        elif not test and sym == "__main__":
            chain[uid], how[uid] = {"kind": "main", "label": ("run " if script else "python ") + rel}, "main"
        elif not test and sym == "<module>" and rel.endswith("__main__.py"):
            chain[uid], how[uid] = {"kind": "main", "label": "python -m " + modname(rel).rsplit(".", 1)[0]}, "main"
        elif not test and sym == "<module>" and script and "%s:__main__" % rel not in units:
            chain[uid], how[uid] = {"kind": "main", "label": "run " + rel}, "main"
        elif raw.get("subcommands"):  # argparse: the function that declares the subcommands dispatches them
            sc = raw["subcommands"]
            chain[uid], how[uid] = {"kind": "command", "label": "commands " + ", ".join(sc[:6]) + (
                " +%d more" % (len(sc) - 6) if len(sc) > 6 else "")}, "subcommands"
    entries = dict(chain)
    for uid, (rel, raw) in raws.items():
        apply_cmds(P, entries, how, rel, raw)
    return chain, entries, how


def apply_cmds(P, entries, how, rel, raw):
    """argparse: `sub.set_defaults(func=handler)` makes the handler a command (unless it is an entry already)."""
    for name, target in raw.get("cmds", []):
        for t in P.lookup(rel, raw, target):
            if t not in entries:
                entries[t], how[t] = {"kind": "command", "label": "command " + name}, "cmds"


def facts(files, found, ctx):
    F = read(files, ctx)
    units = {}
    for rel, f in F.items():
        for uid in f.get("units", {}):
            units[uid] = {"test": is_test(rel)}
    P = Project(F, units)
    raws = {uid: (rel, raw) for rel, f in P.mods.items() for uid, raw in f["units"].items()}
    chain, entries, how = entries_of(P, raws, units)
    fixtures = {}
    for uid, (rel, raw) in raws.items():
        if raw.get("fixture"):
            fixtures.setdefault(uid.partition(":")[2], []).append(uid)
    out = []

    def add(rel, sym, kind, value, src=(), **extra):
        f = ctx.add(rel, kind, value, unit=sym, **extra)
        f["at"] = "reader.py:%d" % sys._getframe(1).f_lineno  # (the line that made it, for `aic graph --why`)
        if src:
            f["src"] = sorted(src)
        out.append(f)

    for uid, (rel, raw) in raws.items():
        sym = uid.partition(":")[2]
        main, errs, names = {}, {}, list(raw.get("names", []))
        P.guessed = set()
        for text, err, off in raw.get("calls", []):
            hit = P.lookup(rel, raw, text, call=True)
            for t in hit:
                (errs if err else main).setdefault(t, set()).add(off)
            if not hit and "." in text and "()." not in text and not text.startswith("?."):
                names.append([text.rsplit(".", 1)[0], err, off])  # NAME.match(...): a use of module name NAME
        uses, refs, data = {}, {}, {k: set(v) for k, v in raw.get("data", {}).items()}
        for text, err, off in names:
            for t in P.lookup(rel, raw, text):
                k = P.kind(t)
                if k == "name":
                    r, _, n = t.partition(":")
                    if n not in P.mods[r]["framework"]:
                        uses.setdefault(t, set()).add(off)
                        for d in P.mods[r]["units"].get(t, {}).get("data", {}):
                            if d.startswith("table:"):
                                data.setdefault(d, set()).add(off)
                elif k in ("def", "class"):
                    refs.setdefault(t, set()).add(off)
        if units.get(uid, {}).get("test"):
            for m, url, off in raw.get("urls", []):
                add(rel, sym, "link", url, [off], link="request", method=m)
            if raw.get("fixture") or (entries.get(uid) or {}).get("kind") == "test":  # (pytest passes fixtures in)
                for p in raw.get("params", []):
                    for t in fixture_of(fixtures, rel, p):
                        main.setdefault(t, set())
        guessed = P.guessed & (set(main) | set(errs))
        for t, offs in sorted(main.items()):
            add(rel, sym, "call", t, offs, to=t, **({"guessed": True} if t in guessed else {}))
        for t, offs in sorted(errs.items()):
            add(rel, sym, "call", t, offs, to=t, error=True, **({"guessed": True} if t in guessed else {}))
        for t, offs in sorted(uses.items()):
            add(rel, sym, "use", t, offs, to=t)
        for t, offs in sorted(refs.items()):
            add(rel, sym, "ref", t, offs, to=t)
        for d, offs in sorted(data.items()):
            add(rel, sym, "data", d, offs)
        for lit, off in raw.get("strings", []):
            add(rel, sym, "link", lit, [off], link="file")
    for uid, e in entries.items():
        rel, _, sym = uid.partition(":")
        add(rel, sym, "test" if e["kind"] == "test" else "entry", e["label"], entry=e)
    ctx.shared["python"] = types.SimpleNamespace(project=P, files=F, raws=raws, units=units, chain=chain,
                                                 entries=entries, how=how, **{
                                                     k: v for k, v in globals().items() if not k.startswith("_")})
    return found + out
