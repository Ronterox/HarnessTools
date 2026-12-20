"""Static analysis of a snapshot: each function's resolved calls, data symbols and file references, and the
entry roots (route handler, error handler, hook, command, program entry, test module) they belong to.

analyze(files: {relpath: text}, cache=None) -> {'blobs': [...], 'registered': {...}} (what export.py reads)
cache: a dict reused across calls; modules whose (path, text) did not change are not re-parsed.

Languages: a file's extension picks its Lang (lang_js.JSLang for .js/.mjs/.cjs/.ts, lang_c.CLang, lang_go.GoLang,
lang_sh.ShLang for .sh/.bash and extensionless files with a sh shebang, PyLang for .py); a snapshot may mix them.
Calls and imports only resolve within one language, except a shell script running another language's module
(python foo.py): an entry call. Python is read only that far (PyLang): aic reads Python itself.

A blob is an entry point plus every function only it reaches; functions reached from several entries are a
module's hub, unreached ones its orphans (export.py reads the roots and which blob holds each function).
"""
import re, hashlib, collections, posixpath, urllib.parse

from . import lang_c, lang_go, lang_js, lang_sh, parser, text as _text

# a string is SQL only when it reads like a statement (sql_tables): a verb first (after blanks, -- / /* */ comments and
# BEGIN [TRANSACTION];), all upper or all lower case ("Select the rows" is prose), then that verb's own shape. Every
# repeat here is linear: a comment's body cannot end early or overlap the next one
SQL_STMT = re.compile(r'''\s*(?:(?:--[^\n]*(?:\n|$)|/\*(?:[^*]|\*(?!/))*\*/
                          |begin(?:\s+(?:deferred|immediate|exclusive))?(?:\s+transaction)?\s*;)\s*)*(?P<stmt>
    select\b
  | with(?:\s+recursive)?\s+\w+(?:\s*\([^()]*\))?\s+as\s*\(
  | (?:insert|replace)(?:\s+or\s+\w+)?\s+into\s
  | update(?:\s+or\s+\w+)?\s+[\w"`\[\].]+\s+set\s
  | delete\s+from\s
  | (?:create|drop|alter)\s+(?:(?:temp|temporary|unique|virtual|or\s+replace)\s+)*(?:table|index|view|trigger)\s
  | truncate\s+(?:table\s+)?[\w"`\[]
  | explain(?:\s+query\s+plan)?(?:\s+analyze)?\s+(?:select|insert|update|delete|replace|with)\b
  | pragma\s+\w)''', re.I | re.S | re.X)
_SQL_ID = r'''(?:"\w+"|`\w+`|\[\w+\]|[A-Za-z_][A-Za-z_0-9]*)'''     # plain or quoted; `schema.` before it is skipped
SQL_TABLE = re.compile(r'''\b(?:FROM|JOIN|INTO|UPDATE(?:\s+OR\s+\w+)?|TRUNCATE(?:\s+TABLE)?|TABLE(?:\s+IF(?:\s+NOT)?\s+EXISTS)?)
    \s+(?:%s\.)?(%s)''' % (_SQL_ID, _SQL_ID), re.I | re.X)
# never a table name: SQL keywords that can follow FROM / INTO / ..., and English words, so a comment inside a
# statement ("-- copy from the old one") names nothing
SQL_NOT_TABLE = frozenset('''select from where set values on as using natural inner outer left right cross full join
lateral only if not exists or and ignore replace abort fail rollback default the a an this that these those its it
their them our your my his her each every all any some one no none which what whose where there here then now'''.split())
# (tree-sitter-python as the language pack bundles it has no `expression_statement` around an expression statement:
# an assignment, call or string statement is the block's child itself, several of them a `tuple_expression`)
EXPR_STMT = ('expression_statement', 'tuple_expression')
PY_DEFS = ('function_definition', 'decorated_definition', 'class_definition')
PY_IMPORTS = ('import_statement', 'import_from_statement')
APP_OBJECT = re.compile(r'(?:\w+\.)*(?:Flask|Quart|FastAPI|Starlette|Sanic|Typer|Celery)\(')
ENTRY_NAMES = {'app', 'main', '__main__', 'wsgi', 'asgi', 'manage', 'run', 'server', 'cli'}
STATIC_DIRS = frozenset({'static', 'public', 'assets', 'dist'})
# pages whose <script src> (or url_for('static', ...) in one) names a JS module make its <module> code run. No
# parsing: tolerant regexes, every repeat bounded and followed by a character it cannot take, so a match attempt costs
# at most a few KB of text whatever the file holds; files over LINK_MAX are not read for links.
LINK_MAX = 2_000_000
PAGE_EXTS = frozenset('html htm xhtml jinja jinja2 j2 hbs handlebars njk mustache md markdown'.split())
_Q = r'''(?:"([^"\n]{0,1024})"|'([^'\n]{0,1024})')'''
_S = r'\s{0,64}'
HTML_ATTR = re.compile(r'''\b(href|src|poster|data-src)''' + _S + '=' + _S +
                       r'''(?:"([^"\n]{0,2048})"|'([^'\n]{0,2048})'|([^\s"'<>`]{1,2048}))''', re.I)
URL_FOR_STATIC = re.compile(r'''url_for\(''' + _S + r'''['"]static['"]''' + _S + ',' + _S + 'filename' + _S + '=' + _S + _Q)


def sql_tables(s):
    """{'table:users', ...}: the tables a SQL statement names; nothing when s does not read like one (SQL_STMT).
    A table follows FROM / JOIN / INTO / UPDATE / TRUNCATE / TABLE, plain or quoted, the last part of `schema.table`,
    and is no keyword or English word."""
    m = SQL_STMT.match(s)
    verb = re.match(r'[A-Za-z]+', m['stmt']).group() if m else ''
    if not (verb.isupper() or verb.islower()):
        return set()
    return {'table:' + t for t in (x.strip('"`[]').lower() for x in SQL_TABLE.findall(s)) if t not in SQL_NOT_TABLE}


class Func:
    def __init__(self, module, name, node, cls=None):
        self.module, self.name, self.cls = module, name, cls
        self.qual = f'{module}.{cls + "." if cls else ""}{name}'
        self.start, self.end = node.start_point[0] + 1, node.end_point[0] + 1
        self.lines = self.end - self.start + 1   # (a `<module>`: its own code's; 0 when it has none)
        self.calls = []          # (callee text, is_error, 'call' | 'deferred' (passed as a value))
        self.nested = set()      # names of functions / classes defined inside this one
        self.origins = {}        # local name -> callee text of the first call it was bound from (x = f(), with f() as x)
        self.imports = {}        # imports made inside this function: bound name -> target
        self.deps = []           # modules those imports depend on
        self.self_types = {}     # self.attr -> callee text of the first call assigned to it
        self.cmd_targets = []    # (subcommand, function text) that runs it
        self.direct = []         # (qual, deferred) links that are not calls
        self.cmd = None          # the subcommand a carved function runs
        self.strings = []        # string literals that may name a file ('index.html', 'static/app.css')
        self.data = set()
        self.file = None
        self.registers = []      # (decorator equivalent, args text, target text) from app.register_*(…, fn)
        self.names = set()       # identifiers read (global candidates)
        self.locals = set()      # identifiers bound locally
        self.declared_global = set()
        self.attr_refs = set()   # (identifier, attr) for module.GLOBAL access
        self.route = None        # set by a Lang for a synthetic handler (JS inline route / middleware / test case)

# ---------------------------------------------------------------- Python, as far as the other languages need it

def _modname(rel):
    m = rel[:-3].replace('/', '.')
    return m[:-9] if m.endswith('.__init__') else m

def _is_test(mod):
    last = mod.split('.')[-1]
    return last.startswith('test_') or last.endswith('_test') or bool({'tests', 'test'} & set(mod.split('.')))

def _stmt_expr(n):
    """The first expression of an expression statement (as any tree-sitter-python writes it), else None."""
    if n.type in EXPR_STMT:
        return n.named_children[0] if n.named_children else None
    return n if n.type in ('assignment', 'augmented_assignment', 'call', 'string', 'concatenated_string', 'yield',
                           'await', 'conditional_expression') and n.parent is not None and \
        n.parent.type in ('module', 'block') else None

def _import_deps(n, src, pkg):
    """An import / from-import statement -> the modules it depends on."""
    if n.type == 'import_statement':
        return [_text(c if c.type == 'dotted_name' else c.child_by_field_name('name'), src)
                for c in n.named_children if c.type in ('dotted_name', 'aliased_import')]
    mn = n.child_by_field_name('module_name')
    base = _text(mn, src) if mn else ''
    if base.startswith('.'):                 # from . / .x / ..x relative to this module's package
        dots = len(base) - len(base.lstrip('.'))
        up = pkg[:len(pkg) - (dots - 1)] if dots - 1 <= len(pkg) else []
        base = '.'.join(up + ([base.lstrip('.')] if base.lstrip('.') else []))
    return [base] + [base + '.' + _text(c if c.type == 'dotted_name' else c.child_by_field_name('name'), src)
                     for c in n.named_children[1:] if c.type in ('dotted_name', 'aliased_import')]

class PyLang:
    """A Python module as the other languages see it: its name, its `<module>` (what a shell script's `python foo.py`
    runs; `lines` 0 when it has nothing but definitions) and whether it is a program (a main guard, an app object,
    main / create_app; its imports: the biggest closure wins), for analyze()'s static-JS rule. No functions: aic
    reads Python itself."""
    name, ctor, module_types = 'py', '__init__', False
    tree = None              # rel -> the file's tree when the caller has it (the engine's ctx.tree), else parsed here

    def handles(self, rel):
        return rel.endswith('.py')

    def modname(self, rel):
        return _modname(rel)

    def parse_module(self, rel, text):
        src = text.encode('utf-8')
        root = self.tree(rel) if self.tree is not None else None
        root = root if root is not None else parser('python').parse(src).root_node
        mod = _modname(rel)
        pkg = mod.split('.') if rel.endswith('__init__.py') else mod.split('.')[:-1]
        info = {'name': mod, 'file': rel, 'imports': {}, 'funcs': [], 'globals': set(), 'classes': set(),
                'framework': set(), 'entry_like': mod.split('.')[-1] in ENTRY_NAMES, 'deps': [], 'global_tables': {},
                'main_guard': mod.split('.')[-1] == '__main__'}
        top = info['top'] = Func(mod, '<module>', root)
        top.file, top.lines = rel, 0
        walk = []                            # code whose imports (at any depth) count: module code, function bodies
        for n in root.children:
            if n.type in PY_DEFS:
                fn = n.named_children[-1] if n.type == 'decorated_definition' else n
                if fn.type == 'class_definition':      # its methods' bodies (not the class body's own statements)
                    body = fn.child_by_field_name('body')
                    for m in body.named_children if body else []:
                        mf = m if m.type == 'function_definition' else (
                            m.named_children[-1] if m.type == 'decorated_definition' else None)
                        if mf is not None and mf.type == 'function_definition':
                            walk.append(mf.child_by_field_name('body'))
                elif fn.type == 'function_definition':
                    if _text(fn.child_by_field_name('name'), src) in ('main', 'create_app'):
                        info['entry_like'] = True
                    walk.append(fn.child_by_field_name('body'))
                continue
            top.lines += 1
            e = _stmt_expr(n)
            if n.type in PY_IMPORTS:
                info['deps'] += _import_deps(n, src, pkg)
                continue
            if e is not None and e.type == 'assignment':
                lhs, rhs = e.child_by_field_name('left'), e.child_by_field_name('right')
                if lhs is not None and lhs.type == 'identifier' and rhs is not None and APP_OBJECT.match(_text(rhs, src)):
                    info['entry_like'] = True
            elif n.type == 'if_statement' and re.search(r'__name__\s*==\s*[\'"]__main__',
                                                        _text(n.child_by_field_name('condition'), src)):
                info['entry_like'] = info['main_guard'] = True
            walk.append(n)
        stack = [n for n in walk if n is not None]
        while stack:
            n = stack.pop()
            if n.type in PY_IMPORTS:
                info['deps'] += _import_deps(n, src, pkg)
            stack.extend(n.children)
        return info

    def is_test(self, mod, rel):
        return _is_test(mod)

    def link(self, mods, funcs, class_keys):
        """Per-analysis context for the other hooks; 'alias': import target -> the qual it names."""
        return {}

    def entry(self, ms, mods, imported, closure, is_test, files):
        """The app a runner starts (`flask run`, gunicorn, a console script), besides the mains: a module nobody
        imports that looks like one (app object, create_app / main, entry-style name), the biggest import closure.
        A half-built app has no entry yet: with itself, it must cover at least half of the app's modules."""
        cands = [m for m in ms if m not in imported and not is_test(m) and mods[m]['entry_like']
                 and not mods[m].get('main_guard')]
        e = max(cands, key=lambda m: (len(closure(m)), m in ('app', 'main', '__main__')), default=None)
        if e is not None and len(closure(e) | {e}) < sum(not is_test(m) for m in ms) / 2:
            e = None
        return e

    def mains(self, ms, mods, is_test):
        """Every non-test module with a top-level `if __name__ == '__main__':` (and every `__main__.py`): a program
        of its own, so an entry whatever the others are."""
        return sorted(m for m in ms if mods[m].get('main_guard') and not is_test(m))

    def route_of(self, f, extra, ctx):
        return None

    def extra_refs(self, f, others, ctx):
        return ()

# ---------------------------------------------------------------- resolution

def load_module(rel, text, cache=None, lang=None):
    """lang.parse_module (Python by default), memoised in `cache` by (path, content hash). Parsed modules are never mutated."""
    lang = lang or PY
    key = (rel, hashlib.sha1(text.encode('utf-8', 'replace')).hexdigest())
    if cache is not None and key in cache:
        return cache[key]
    try:
        info = lang.parse_module(rel, text)
    except Exception as e:  # keep going on a half-written file
        info = {'name': lang.modname(rel), 'file': rel, 'imports': {}, 'funcs': [], 'globals': set(), 'classes': set(),
                'framework': set(), 'top': None, 'entry_like': False, 'deps': [], 'global_tables': {}, 'error': str(e)}
    if cache is not None:
        cache[key] = info
    return info

def analyze(files, cache=None):
    """{'blobs': [{id, name, kind, funcs: [{qual, calls: [(qual, is_error, deferred)], data, refs}]}] (roots first,
    then hub / orphan / tests blobs; none empty), 'registered': {qual: files registering it}}."""
    mods, lang_of, others = {}, {}, []      # module -> info, module -> its Lang; files no language reads
    for rel, text in files.items():
        L = lang_for(rel, text)
        if L is None:
            others.append(rel)
            continue
        info = load_module(rel, text, cache, L)
        mods[info['name']] = info
        lang_of[info['name']] = L
    # JS under static/ public/ assets/ dist/ is a served asset, not code, when another language has the entry
    static = [m for m in mods if lang_of[m].name == 'js' and STATIC_DIRS & set(mods[m]['file'].split('/')[:-1])]
    if static:
        rest = {m: v for m, v in mods.items() if lang_of[m].name != 'js'}
        if _entries(rest, lang_of, _import_graph(rest, lang_of), lambda m: lang_of[m].is_test(m, mods[m]['file']), files):
            others += [mods[m]['file'] for m in static]
            for m in static:
                del mods[m], lang_of[m]
    others.sort()
    test_of = {m: lang_of[m].is_test(m, v['file']) for m, v in mods.items()}
    _is_test = test_of.__getitem__
    funcs = {}
    for m in mods.values():
        for f in m['funcs']:
            funcs[f.qual] = f
        if m['top']:
            funcs[m['top'].qual] = m['top']
    # name lookups never cross languages
    by_lang = collections.defaultdict(lambda: collections.defaultdict(list))
    for q, f in funcs.items():
        by_lang[lang_of[f.module]][f.name].append(q)
    classes_of = collections.defaultdict(dict)
    for m in mods.values():
        for c in m['classes']:
            classes_of[lang_of[m['name']]][c] = m['name']
    class_keys = {f"{m['name']}.{c}" for m in mods.values() for c in m['classes']}
    ctxs = {L: L.link({m: v for m, v in mods.items() if lang_of[m] is L}, funcs, class_keys)
            for L in dict.fromkeys(lang_of.values())}
    alias = {k: v for c in ctxs.values() for k, v in c.get('alias', {}).items()}   # import target -> what it names
    A = lambda t: alias.get(t, t)
    import_graph = _import_graph(mods, lang_of)
    scope_cache = {}

    def scope_imports(mod, f=None):
        """Imports visible in f: its module's plus its own (imports inside a function shadow the module's)."""
        if f is None or not f.imports:
            return mods[mod]['imports']
        if f.qual not in scope_cache:
            scope_cache[f.qual] = {**mods[mod]['imports'], **f.imports}
        return scope_cache[f.qual]

    def class_of(mod, text, f=None):
        """'Cls' / 'alias.Cls' / 'pkg.mod.Cls' as seen from mod (and f) -> 'module.Cls' of an app class, else None."""
        parts = text.split('.')
        imp = scope_imports(mod, f)
        classes = classes_of[lang_of[mod]]
        if len(parts) == 1:
            n = parts[0]
            if f'{mod}.{n}' in class_keys:
                return f'{mod}.{n}'
            if n in imp and A(imp[n]) in class_keys:
                return A(imp[n])
            if '*' in imp and f"{imp['*']}.{n}" in class_keys:
                return f"{imp['*']}.{n}"
            return f'{classes[n]}.{n}' if n in classes else None
        if parts[0] in imp:
            cand = A(imp[parts[0]] + '.' + '.'.join(parts[1:]))
            return cand if cand in class_keys else None
        return None

    # this.attr = new Cls() in any method, or attr = new Cls() in the class body: this.attr.m() is Cls.m
    attr_types = collections.defaultdict(dict)
    for f in funcs.values():
        for attr, text in f.self_types.items() if f.cls else ():
            ck = class_of(f.module, text, f)
            if ck:
                attr_types[(f.module, f.cls)].setdefault(attr, ck)
    for m in mods.values():
        for cname, attrs in m.get('class_attrs', {}).items():
            for attr, text in attrs.items():
                ck = class_of(m['name'], text)
                if ck:
                    attr_types[(m['name'], cname)].setdefault(attr, ck)
    types_cache = {}

    def local_types(f):
        """Locals bound from an app class constructor (x = Cls(...), with Cls() as x) -> 'module.Cls'."""
        if f.qual not in types_cache:
            origins, top = f.origins, mods[f.module]['top'] if lang_of[f.module].module_types else None
            if top is not None and top is not f:      # JS: a module-level `const s = new Store()` types s everywhere
                origins = {**{n: t for n, t in top.origins.items() if n not in f.locals}, **f.origins}
            types_cache[f.qual] = {n: ck for n, text in origins.items() for ck in [class_of(f.module, text, f)] if ck}
        return types_cache[f.qual]

    def method(ck, name):
        return f'{ck}.{name}' if ck and f'{ck}.{name}' in funcs else None

    def resolve(mod, callee, f=None, strict=False, ctor=True):
        """callee text as written in f (of module mod) -> qual, or None. strict: no guess by unique method
        name (for values passed around and dunders). ctor: a class name means its __init__ (a call), not
        nothing (a class passed as a value)."""
        parts = callee.split('.')
        imp = scope_imports(mod, f)
        head, tail = parts[0], parts[-1]
        init, by_name, classes = lang_of[mod].ctor, by_lang[lang_of[mod]], classes_of[lang_of[mod]]
        types = local_types(f) if f is not None else {}
        local = f is not None and head in f.locals and head not in f.declared_global and head not in f.imports
        if len(parts) == 1:
            if head in types:                       # st = Style(...); st(...) -> Style.__call__
                return method(types[head], '__call__')
            if head == 'cls' and f is not None and f.cls:
                return method(f'{mod}.{f.cls}', init) if ctor else None
            if local:
                return None
            if f'{mod}.{head}' in funcs:
                return f'{mod}.{head}'
            if head in imp and A(imp[head]) in funcs:
                return A(imp[head])
            ck = class_of(mod, head, f)
            if ck:
                return method(ck, init) if ctor else None
            if '*' in imp and f"{imp['*']}.{head}" in funcs:
                return f"{imp['*']}.{head}"
            return None
        if not local and head in imp:
            cand = A(imp[head] + '.' + '.'.join(parts[1:]))
            if cand in funcs:
                return cand
            ck = class_of(mod, callee, f)       # sources.Progress(...) -> Progress.__init__
            if ck:
                return method(ck, init) if ctor else None
        if not local:                            # Cls.m / mod.Cls.m / Cls.__enter__
            ck = class_of(mod, '.'.join(parts[:-1]), f)
            if ck and method(ck, tail):
                return method(ck, tail)
        if head == 'self' and f is not None and f.cls:
            if len(parts) == 2 and method(f'{mod}.{f.cls}', tail):
                return method(f'{mod}.{f.cls}', tail)
            ck = attr_types.get((mod, f.cls), {}).get(parts[1])
            if ck and len(parts) <= 3:          # self.x(...) -> X.__call__, self.x.m() -> X.m
                return method(ck, '__call__' if len(parts) == 2 else tail)
        if len(parts) == 2 and head in types:
            return method(types[head], tail)
        if head == 'self' or head in classes:
            cls = classes.get(head)
            for q in by_name.get(tail, []):
                if funcs[q].cls and (head == 'self' and funcs[q].module == mod or funcs[q].cls == head and funcs[q].module == cls):
                    return q
        if strict:
            return None
        # method on an object whose class we know by name (User.load, note.save)
        for q in by_name.get(tail, []):
            fm = funcs[q].module
            if funcs[q].cls and len(by_name[tail]) == 1 and not _is_test(fm) and (fm == mod or fm in import_graph.get(mod, ())):
                return q
        return None

    callgraph = collections.defaultdict(list)   # qual -> [(qual, is_error, deferred)]
    extra_decos = collections.defaultdict(list) # qual -> decorators implied by app.register_*(…, fn)
    reg_from = collections.defaultdict(list)    # qual -> files that register it (a route, a command): aic's frameworks
    cmd_names = collections.defaultdict(list)   # qual -> subcommands it runs
    for q, f in funcs.items():
        calls = callgraph[q]
        for callee, err, how in f.calls:
            r = resolve(f.module, callee, f, strict=how != 'call', ctor=how != 'deferred')
            if r and r != q:
                calls.append((r, err, how == 'deferred'))
        calls += [(r, False, deferred) for r, deferred in f.direct if r in funcs]
        for deco, args, target in f.registers:
            r = resolve(f.module, target, f, strict=True, ctor=False)
            if r:
                extra_decos[r].append((deco, args))
                reg_from[r].append(f.file)
        if f.cmd is not None:
            cmd_names[q].append(f.cmd)
        for name, target in f.cmd_targets:
            r = resolve(f.module, target, f, strict=True, ctor=False)
            if r:
                reg_from[r].append(f.file)
                if name not in cmd_names[r]:
                    cmd_names[r].append(name)

    entry_mods = _entries(mods, lang_of, import_graph, _is_test, files)
    entry_set = set(entry_mods)
    # modules whose <module> code runs: the entry modules, plus the `tops` a language's link() names (shell: every
    # script, and the modules of other languages a script runs), plus the JS modules a page's <script src> names
    tops = entry_set | {m for c in ctxs.values() for m in c.get('tops', ()) if m in mods}
    code_file = {v['file']: m for m, v in mods.items()}
    lindex = []
    for p in sorted(files):
        base = p.rsplit('/', 1)[-1]
        if '.' not in base or base.rsplit('.', 1)[-1].lower() not in PAGE_EXTS or p in code_file or '\x00' in files[p]:
            continue
        for lit, how in _page_scripts(files[p]):
            t = _resolve_link(p, lit, how, files, lindex)
            if t and t != p and t in code_file and lang_of[code_file[t]].name == 'js':
                tops.add(code_file[t])

    roots = []   # (blob_id, name, kind, [quals])
    test_mods = collections.defaultdict(list)
    cmd_quals = collections.defaultdict(list)   # subcommand -> every function that runs it
    for q, names in cmd_names.items():
        for name in names:
            cmd_quals[name].append(q)
    for q, f in funcs.items():
        if _is_test(f.module):
            if f.name != '<module>':
                test_mods[f.module].append(q)
            continue
        route = lang_of[f.module].route_of(f, extra_decos.get(q, ()), ctxs[lang_of[f.module]])
        if route:
            roots.append((q, route[0], route[1], [q]))
        elif q in cmd_names:      # one root per subcommand, id = the first place that runs it
            roots.extend((q, name, 'command', cmd_quals[name]) for name in cmd_names[q] if cmd_quals[name][0] == q)
        elif f.name == '<module>' and f.module in tops:
            roots.append((q, f.module, 'entry', [q]))
        elif f.name in ('main', 'create_app') and f.module in entry_set:
            roots.append((q, f.name, 'entry', [q]))
    for m, qs in test_mods.items():
        roots.append((m, m.split('.')[-1], 'tests', qs))
    # the entry module's <module> code that calls create_app()/main() is one entry with them
    for em in entry_mods:
        top_id = f'{em}.<module>'
        top_root = next((r for r in roots if r[0] == top_id), None)
        if top_root:
            seen, stack = {top_id}, [top_id]
            while stack:
                for r, *_ in callgraph.get(stack.pop(), []):
                    if r not in seen:
                        seen.add(r); stack.append(r)
            merged = [r for r in roots if r[2] == 'entry' and r[0] != top_id and r[0] in seen]
            roots = [r for r in roots if r not in merged]
            top_root[3].extend(q for r in merged for q in r[3])
    n_roots = collections.Counter(q for _, _, kind, starts in roots if kind != 'tests' for q in starts)
    own = {q: bid for bid, _, kind, starts in roots if kind != 'tests' for q in starts if n_roots[q] == 1}

    # reachability: which roots reach each function. Another root's own function is where a walk stops: main()
    # handing a handler to set_defaults or create_app() registering an error handler does not make it shared.
    reach = collections.defaultdict(set)
    for bid, _, kind, starts in roots:
        if kind == 'tests':
            continue
        stack = list(starts); seen = set(starts)
        while stack:
            q = stack.pop()
            reach[q].add(bid)
            for r, *_ in callgraph.get(q, []):
                if r not in seen and own.get(r, bid) == bid:
                    seen.add(r); stack.append(r)
    blob_of = {}
    for q, f in funcs.items():
        if _is_test(f.module):
            blob_of[q] = f.module
        elif f.name == '<module>' and f.module not in tops:
            continue
        elif q in own:          # a root's own function never leaves its blob
            blob_of[q] = own[q]
        else:
            rs = reach.get(q, ())
            blob_of[q] = next(iter(rs)) if len(rs) == 1 else ('hub:' if rs else 'orphan:') + f.module
    blobs = collections.OrderedDict()
    for bid, name, kind, _ in roots:
        blobs[bid] = {'id': bid, 'name': name, 'kind': kind, 'funcs': []}
    for q, bid in blob_of.items():
        if bid not in blobs:
            kind, mod = bid.split(':', 1) if ':' in bid else ('tests', bid)   # test module with no tests yet
            blobs[bid] = {'id': bid, 'name': mod.split('.')[-1], 'kind': kind, 'funcs': []}
        f = funcs[q]
        if f.name == '<module>' and (f.lines == 0 or f.module not in tops):
            continue
        blobs[bid]['funcs'].append({'qual': q, 'calls': callgraph[q], 'data': sorted(f.data | _globals_used(f, mods))})
    blobs = collections.OrderedDict((k, v) for k, v in blobs.items() if v['funcs'])

    # files a function's literals name (non-code files only)
    frefs = collections.defaultdict(list)         # qual -> paths its own literals name
    if others:
        index = _path_index(others)
        for q, f in funcs.items():
            if blob_of.get(q) not in blobs:
                continue
            L = lang_of[f.module]
            for lit, p in [(lit, _match_path(lit, index)) for lit in f.strings] + list(L.extra_refs(f, others, ctxs[L])):
                if p and p not in frefs[q]:
                    frefs[q].append(p)
    for b in blobs.values():
        for fd in b['funcs']:
            fd['refs'] = sorted(frefs.get(fd['qual'], ()))
    return {'blobs': list(blobs.values()), 'registered': {q: sorted(set(fs)) for q, fs in reg_from.items()}}

def _import_graph(mods, lang_of):
    """module -> modules it imports (same language only)."""
    graph = {m: set() for m in mods}
    for m in mods.values():
        for tgt in m['deps']:
            parts = tgt.split('.')   # longest prefix that is a module (of the same language): aic.anchors, not the aic package
            t = next(('.'.join(parts[:i]) for i in range(len(parts), 0, -1)
                      if '.'.join(parts[:i]) in mods and lang_of['.'.join(parts[:i])] is lang_of[m['name']]), None)
            if t and t != m['name']:
                graph[m['name']].add(t)
    return graph

def _entries(mods, lang_of, graph, is_test, files):
    """Per language, in order of its first module: its one main entry (Lang.entry), then the other modules that
    run as programs (Lang.mains, sorted: Python's `__main__` guards)."""
    imported = {t for m, s in graph.items() if not is_test(m) for t in s}
    def closure(m, seen=None):
        seen = seen or set()
        for t in graph[m]:
            if t not in seen:
                seen.add(t); closure(t, seen)
        return seen
    out = []
    for L in dict.fromkeys(lang_of[m] for m in mods):
        ms = [m for m in mods if lang_of[m] is L]
        e = L.entry(ms, mods, imported, closure, is_test, files)
        out += [e] if e is not None else []
        out += [m for m in (L.mains(ms, mods, is_test) if hasattr(L, 'mains') else ()) if m != e]
    return out

def _globals_used(f, mods):
    """Module globals a function reads or writes: own globals by name, imported ones by name or module.NAME."""
    m = mods.get(f.module)
    if not m:
        return set()
    local = f.locals - f.declared_global
    imp = m['imports']
    out = set()
    def add(mod, name):
        mm = mods.get(mod)
        if mm and name in mm['globals'] and name not in mm['framework'] and not name.startswith('__'):
            out.add(f'global:{mod}.{name}')
            out.update(mm['global_tables'].get(name, ()))   # init_db runs db.SCHEMA
    for name in f.names - local:
        if name in m['globals']:
            add(f.module, name)
        elif name in imp and '.' in imp[name]:
            add(*imp[name].rsplit('.', 1))
    for obj, attr in f.attr_refs:
        if obj not in local and obj in imp:
            add(imp[obj], attr)
    return out

def _link_lit(s):
    """A link as written -> the path it names (query, fragment and %-escapes gone), or None: a URL with a scheme
    (http:, data:, mailto:), //host, an #anchor, a template expression."""
    s = (s or '').strip()
    if not s or s[0] == '#' or s.startswith('//') or re.match(r'[A-Za-z][\w+.-]*:', s) or \
            any(t in s for t in ('{{', '{%', '${', '<', '\\')):
        return None
    s = urllib.parse.unquote(s.split('#', 1)[0].split('?', 1)[0])
    return s or None

def _tag_before(text, i):
    """The name of the tag an attribute at text[i] sits in (lowercased; '' when no `<` within 512 characters)."""
    j = text.rfind('<', max(0, i - 512), i)
    name = text[j + 1:i].split(None, 1) if j >= 0 else []
    return name[0].lower() if name else ''

def _page_scripts(text):
    """[(path literal, how)] of a page's scripts; how: 'script' (<script src>: relative to the page, `/` from the
    root), 'static-script' (url_for('static', filename=...) in a <script src>)."""
    out = []
    if len(text) > LINK_MAX:
        return out
    def add(groups, how):
        lit = _link_lit(next((g for g in groups if g is not None), None))
        if lit:
            out.append((lit, how))
    for m in HTML_ATTR.finditer(text):
        if m.group(1).lower() == 'src' and _tag_before(text, m.start()) == 'script':
            add(m.groups()[1:], 'script')
    for m in URL_FOR_STATIC.finditer(text):
        if _tag_before(text, m.start()) == 'script':
            add(m.groups(), 'static-script')
    return out

def _resolve_link(rel, lit, how, files, lindex):
    """The snapshot file a page's script link names, or None. 'script': relative to rel's directory, `/...` from
    rel's nearest ancestor that has it (the root last: an app in a subdirectory serves its own static/);
    'static-script': `static/` beside the nearest `templates` directory above rel (else rel's own), then the one file
    below a static/ directory with that tail (_path_index; lindex holds it, built once per call)."""
    parts = rel.split('/')
    d = '/'.join(parts[:-1])
    if how == 'static-script':
        tpl = next(('/'.join(parts[:i + 1]) for i in range(len(parts) - 2, -1, -1) if parts[i] == 'templates'), None)
        cands = [posixpath.join(posixpath.dirname(tpl) if tpl else d, 'static', lit)]
    elif lit.startswith('/'):
        cands, anc = [], d
        while True:
            cands.append(posixpath.join(anc, lit.lstrip('/')))
            if not anc:
                break
            anc = posixpath.dirname(anc)
    else:
        cands = [posixpath.join(d, lit)]
    for c in cands:
        c = posixpath.normpath(c)
        if c in files and not c.startswith('../'):
            return c
    if how == 'static-script':
        if not lindex:
            lindex.append(_path_index(files))
        tail = 'static/' + lit.lstrip('/')
        hits = [p for p in lindex[0][1].get(lit.lstrip('/'), ()) if ('/' + p).endswith('/' + tail)]
        return hits[0] if len(hits) == 1 else None
    return None

def _path_index(paths):
    """(set of paths, path with a templates/ or static/ prefix removed -> [paths], basename -> [paths])"""
    stripped, base = collections.defaultdict(list), collections.defaultdict(list)
    for p in paths:
        parts = p.split('/')
        base[parts[-1]].append(p)
        for i, part in enumerate(parts[:-1]):
            if part in ('templates', 'static'):
                stripped['/'.join(parts[i + 1:])].append(p)
    return set(paths), stripped, base

def _match_path(lit, index):
    """A literal -> the snapshot file it names: the path itself, the path below templates/ or static/,
    or a basename (with an extension) that only one file has; a literal with directories must then
    also be a tail of that file's path ('notes/form.html', not '.aic/docs/form.html')."""
    paths, stripped, base = index
    lit = lit[2:] if lit.startswith('./') else lit.lstrip('/')
    if not lit or not re.fullmatch(r'[\w.@+~-]+(?:/[\w.@+~-]+)*', lit):
        return None
    if lit in paths:
        return lit
    if len(stripped.get(lit, ())) == 1:
        return stripped[lit][0]
    b = lit.rsplit('/', 1)[-1]
    if '.' in b.strip('.') and len(base.get(b, ())) == 1 and ('/' not in lit or base[b][0].endswith('/' + lit)):
        return base[b][0]
    return None

# ---------------------------------------------------------------- languages

PY = PyLang()
LANGS = [PY, lang_js.JSLang(Func, sql_tables), lang_c.CLang(Func), lang_go.GoLang(Func),
         lang_sh.ShLang(Func, lambda rel: lang_for(rel), _path_index, _match_path)]

def lang_for(rel, text=None):
    """The Lang of a file by its extension; with its text, also one that claims an extensionless file by its
    content (lang_sh: a sh / bash shebang)."""
    L = next((L for L in LANGS if L.handles(rel)), None)
    if L is None and text is not None:
        L = next((L for L in LANGS if hasattr(L, 'claims') and L.claims(rel, text)), None)
    return L
