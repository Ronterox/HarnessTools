"""The base layer of aic's readers engine (engine.py): units and facts of code in the languages of
queries/languages.json, the same for every language, before any extension (moved here from aiblob's
generic_split.py; unit ids are unchanged by the move).

Which files: queries/languages.json maps a grammar of tree-sitter-language-pack (its grammars are bundled in the
wheel: nothing is downloaded) to file extensions. What they hold: queries/<grammar>/tags.scm, the language's
standard tags query (the one GitHub's code navigation runs: `@definition.function|method|class|interface|module…`
with `@name`, `@reference.call|send|class…`), vendored from the grammar's repository (queries/README.md: source and
licence of each). A language with no tags query falls back to a rule on node types: a named node whose type is a
KIND word, after an optional prefix and before an optional suffix (`function_definition`, `impl_item`,
`class_specifier`, Ruby's bare `method`), that has a name; its calls are the call-like nodes' callees.

One engine for both. A function keeps what is inside it; a container (class, struct, trait, module, impl, ...)
gives its members their own units, named `Container.member` (enclosing containers, whether a query names them or
the node-type rule finds them: Rust's `impl Point` makes `Point.area`). A definition starting on its container's
first line stays in it (`class A { def f = 1 }`); same-named ones are one unit (overloads, clauses, `struct P` +
`impl P`); attributes / annotations / decorators just above a definition are its lines. What no definition holds
is the file's own unit (id: the file, as when it was one unit); when nothing is left, its first non-blank line. A
file with no definition gets no record (it stays one unit, as before), as does one over MAX_CHARS or with more
than MAX_UNITS definitions.

Facts: calls by name (a reference whose name is that of exactly one unit of the language in the project, not
the caller itself, and whose argument count can fit that function's parameters: `$Timer.start()` is not
`func start(pos)`; `guessed` too unless the call is bare in the target's file or its receiver is the target's
container, `Point::new()`; class / type references the same way, as `refs`), tests (a definition whose annotation /
attribute is a test one, `@Test`, `#[test]`, `[Fact]`; in a test file by its path, one named `test…`; a test file
with none: its own unit) and mains (a top-level `main`; a file starting with `#!`: its own unit runs). No
framework semantics. Godot scenes (grammar `godot_scene`) are cut line by line into their `[node]` sections,
named by node path (`Main`, `HUD/ScoreLabel`); Ren'Py scripts (`renpy`, no grammar) into their top-level blocks
(`label start`, `screen say`, `init python` and its functions: _renpy); assembly (`asm`) at its labels, macros and
procedures (_asm), with the calls they name. The root node is the file, never a container (a root `module`).

A language is added by its extensions in queries/languages.json and, for better units and facts than the
node-type rule gives, a queries/<grammar>/tags.scm (see queries/README.md).

Every fact here carries where it came from (`at`: the tags query's file:line whose pattern matched, or the
engine rule), for `aic graph --why`.
"""
import hashlib
import json
import os
import re

try:
    from tree_sitter import Parser, Query, QueryCursor
    from tree_sitter_language_pack import get_language
except ImportError:  # (the pack absent: grammar files stay one unit; scenes still split)
    get_language = None

HERE = os.path.dirname(os.path.abspath(__file__))
QUERIES = os.path.join(HERE, "queries")
PACK = "tree-sitter-language-pack"
SCENE = "godot_scene"
PYTHON = "python"
ANALYZER = ("javascript", "typescript", "tsx", "c", "go", "bash")  # cut by the analyzer: analyzer/export.py
PY2 = {"print_statement", "exec_statement"}  # (Python 2: Python's parser refuses them)
PY_IMPORTS = {"import_statement", "import_from_statement", "future_import_statement"}
MAX_CHARS = 1_000_000
MAX_UNITS = 500
CACHE_TAG = "generic-5"
RULE_CALL = "engine rule: call-like node (no tags query)"
RULE_TEST = "engine rule: test (annotation, or test… in a test path)"
RULE_MAIN = "engine rule: main"

FUNC_KINDS = {"function", "method", "macro", "constructor"}
CONTAINER_KINDS = {"class", "interface", "module", "enum", "object", "extension", "mixin", "union", "trait",
                   "impl", "namespace", "struct"}
FUNCS = "function|method|constructor|init|subroutine|proc|procedure|macro"
CONTAINERS = "class|struct|impl|trait|interface|enum|module|mod|namespace|object|protocol|record|union|extension"
DEF = re.compile(r"(?:\w+_)?(%s|%s)(?:_(?:definition|declaration|item|specifier|declaration_statement))?\Z"
                 % (FUNCS, CONTAINERS))
FUNC = re.compile(r"(?:\w+_)?(?:%s)(?:_\w+)?\Z" % FUNCS)
ONE_LINE_SKIP = {"namespace", "module", "mod"}  # `namespace App;`, `module Main where`: a header, no unit
CALL = re.compile(r"(?:\w+_)?(?:call|invocation)(?:_expression)?\Z")
IDENT = re.compile(r"(?:\w+_)?(?:identifier|name|constant|word)\Z")
LEADING = re.compile(r"attribute|annotation|decorator")
WORD = r"-?[A-Za-z_$][\w$]*(?:-+[\w$]+)*"  # (Lisp's names hold hyphens: `step-grid`, `-main`)
NAME = re.compile(r"~?%s(?:\.~?%s)*[!?]?\Z" % (WORD, WORD))
LAST = re.compile(r"(-?[A-Za-z_]\w*(?:-+\w+)*)[!?]?\W*\Z")
TEST_PATH = re.compile(r"(?:^|/)(?:tests?|specs?|__tests__)/|(?:^|/)test_[^/]*\Z|_(?:test|spec)\.[^/.]+\Z|"
                       r"[^/]Tests?\.[^/.]+\Z|\.(?:test|spec)\.[^/]+\Z")
TEST_NAME = re.compile(r"(?:test|Test)(?:[A-Z_0-9]|\Z)")
TEST_MARK = re.compile(r"(?:@|#\[|\[)\s*(?:[\w:.]+(?:::|\.))?(?:Test|test|Fact|Theory|TestMethod|TestCase)\b")
OPTIONAL = re.compile(r"default|optional")
VARIADIC = re.compile(r"variadic|splat|spread|rest|vararg|block_param")
RECEIVER = re.compile(r"(?:([$@]?[A-Za-z_][\w]*)|[\)\]\}\"'>])\s*(?:\.|::|->|\?\.)\s*\Z")
SELF = {"self", "this", "super", "Self", "base", ""}
SECTION = re.compile(r"\[(\w+)(?:\s.*)?\]\s*\Z")  # (values may hold `]`: `groups=["mobs"]`)
ATTR = re.compile(r'(\w+)="([^"]*)"')
RENPY = "renpy"  # Ren'Py scripts: no grammar of their own, cut line by line (_renpy); `init python:` by Python's
ASM = "asm"  # assembly of any dialect (NASM, GAS, MASM): cut line by line at its labels (_asm), not by the grammar
NO_GRAMMAR = {SCENE, RENPY}  # cut without a grammar of the pack
RULE_LINES = "engine rule: %s lines"
# Ren'Py: a top-level block header (`label start:`, `screen say(who, what):`, `init -1 python:`) -> its unit
RPY_HEAD = re.compile(r"(label|screen|transform|image|layeredimage|style|init|python)\b\s*([^:]*?)\s*:\s*(?:#.*)?\Z")
RPY_JUMP = re.compile(r"(?:^|:)\s*(?:jump|call)\s+(?!screen\b|expression\b|in\b)([A-Za-z_]\w*(?:\.\w+)?)")
RPY_SHOW = re.compile(r"(?:^|:)\s*(?:call|show|hide)\s+screen\s+([A-Za-z_]\w*)|^\s*use\s+([A-Za-z_]\w*)")
RPY_LABEL = re.compile(r"\b(?:renpy\.(?:jump|call|call_in_new_context)|Jump|Call)\(\s*[\"']([A-Za-z_][\w.]*)[\"']")
RPY_SCREEN = re.compile(r"\b(?:renpy\.(?:call_screen|show_screen)|Show|ShowMenu|ToggleScreen)\(\s*"
                        r"[\"']([A-Za-z_]\w*)[\"']")
RPY_AT = re.compile(r"\bat\s+([A-Za-z_]\w*)\s*(?:#.*)?\Z")
PY_CALL = re.compile(r"(?<![\w.])([A-Za-z_]\w*)\s*\(")
STRINGS = re.compile(r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'')
# assembly: a label (`print_char:`; not a local `.loop:` or `1:`), a macro (`%macro m 1`, `.macro m`, `m MACRO`), a
# MASM procedure (`draw PROC` ... `draw ENDP`); a section directive ends a unit; `call` / `bl` / `jal` ... name calls
ASM_LABEL = re.compile(r"([A-Za-z_$?@][\w$?@.]*)[ \t]*:(?!:)")
ASM_MACRO = re.compile(r"\s*(?:%(?:i?macro)|\.macro)\s+([A-Za-z_$?@][\w$?@.]*)|"
                       r"([A-Za-z_$?@][\w$?@]*)\s+(?i:macro|proc)\b")
ASM_END = re.compile(r"\s*(?:%endmacro|\.endm(?:acro)?)\b|\s*[A-Za-z_$?@][\w$?@]*\s+(?i:endp)\b|\s*(?i:endm)\s*\Z")
ASM_SECTION = re.compile(r"\s*(?:(?i:section|segment)\b|\.(?:section|text|data|bss|rodata)\b)")
ASM_CALL = re.compile(r"(?i:call[lqw]?|bl|blx|jal|jsr|bsr)\s+([A-Za-z_$?@][\w$?@.]*)\s*(?:\Z|[;#,])")
ASM_COMMENT = re.compile(r"\s*(?:;|#|//).*\Z")
_parsers, _queries, _langs, _sources, _wheres = {}, {}, [], {}, {}
OVERRIDE = {}  # {rel: grammar} of files whose extension does not say (a script with a python shebang)
TREES = {}  # {rel: root node} of the files split parsed in this run (the engine's extensions read them too)
KEEP = set()  # the grammars whose trees TREES keeps besides Python's (those a reader reads: engine.py)


def languages():
    """{extension: grammar} from queries/languages.json ({} when it is unreadable)."""
    if not _langs:
        try:
            with open(os.path.join(QUERIES, "languages.json"), encoding="utf-8") as f:
                got = json.load(f)
            _langs.append({e.lower(): g for g, exts in got.items() for e in exts})
        except (OSError, ValueError, AttributeError, TypeError):
            _langs.append({})
    return _langs[0]


def grammar(rel):
    """The grammar of a file, by its extension (None: not one of ours), or as the request says (OVERRIDE)."""
    if rel in OVERRIDE:
        return OVERRIDE[rel]
    base = rel.rsplit("/", 1)[-1]
    return languages().get(base.rsplit(".", 1)[-1].lower()) if "." in base else None


def _parser(lang):
    if lang not in _parsers:
        try:
            _parsers[lang] = Parser(get_language(lang)) if get_language else None
        except Exception:  # (a grammar the pack lacks)
            _parsers[lang] = None
    return _parsers[lang]


def _query(lang):
    """The language's query: its tags.scm, then its other .scm files (extra patterns with the same captures),
    as one query. None: it has none, or they do not compile against the bundled grammar."""
    if lang not in _queries:
        _queries[lang] = None
        d = os.path.join(QUERIES, lang)
        try:
            names = sorted(os.listdir(d), key=lambda x: (x != "tags.scm", x))
            src = []
            for name in names:
                if name.endswith(".scm"):
                    with open(os.path.join(d, name), encoding="utf-8") as f:
                        src.append(("queries/%s/%s" % (lang, name), f.read()))
            q = Query(get_language(lang), "\n".join(s for _, s in src)) if src else None
            _queries[lang] = q
            _sources[lang] = src
        except Exception:
            pass
    return _queries[lang]


def where(sources, q, pattern):
    """`file:line` of pattern number `pattern` of query `q`, made of `sources` ([(name, text)] joined by
    newlines, in order)."""
    at = len("\n".join(s for _, s in sources).encode("utf-8")[:q.start_byte_for_pattern(pattern)].decode(
        "utf-8", "replace"))
    for name, text in sources:
        if at <= len(text):
            return "%s:%d" % (name, text.count("\n", 0, at) + 1)
        at -= len(text) + 1
    return sources[-1][0] if sources else "?"


def _where(lang, pattern):
    """where() of a pattern of the language's own query, worked out once."""
    w = _wheres.setdefault(lang, {})
    if pattern not in w:
        w[pattern] = where(_sources[lang], _queries[lang], pattern)
    return w[pattern]


def _text(n):
    return n.text.decode("utf-8", "replace")


def _clean(s):
    for _ in range(3):
        s = re.sub(r"<[^<>]*>", "", s)  # generics: `Foo<T>` is Foo
    s = re.sub(r"\s+", "", s).replace("::", ".").replace("->", ".").replace(":", ".").replace("#", ".")  # (Vim's `a#b`)
    return s if len(s) <= 64 and NAME.match(s) else None


def _name(n):
    """A node's own name by the node-type rule (raw text), or None."""
    f = n.child_by_field_name("name")
    if f is not None:
        return _text(f) if f.is_named else None
    d, seen = n.child_by_field_name("declarator"), 0
    while d is not None and seen < 8:  # C++: function_declarator -> declarator -> identifier
        nxt = d.child_by_field_name("declarator")
        if nxt is None:
            return _text(d)
        d, seen = nxt, seen + 1
    t = n.child_by_field_name("type")  # Rust: `impl Trait for Foo` is Foo's
    if t is not None:
        return _text(t)
    for c in n.named_children:
        if IDENT.match(c.type):
            return _text(c)
    head = n.named_children[0] if n.named_children else None
    for _ in range(2):  # Julia: signature -> call_expression -> identifier
        if head is None or not head.named_children or head.start_point[0] != n.start_point[0] \
                or re.search("param|argument", head.type):
            break
        head = head.named_children[0]
        if IDENT.match(head.type):
            return _text(head)
    return None


def _key(n):
    return (n.start_byte, n.end_byte, n.type)


def _from_tags(q, root):
    """-> ({key: (node, name, is_func, name node)}, [(name node, 'call'|'ref', pattern number)]) from the tags
    query."""
    found, refs, names = {}, [], set()
    for pi, caps in QueryCursor(q).matches(root):
        nm = (caps.get("name") or [None])[0]
        if nm is None:
            continue
        for cap, nodes in caps.items():
            kind = cap.partition(".")[2]
            if cap.startswith("definition.") and (kind in FUNC_KINDS or kind in CONTAINER_KINDS):
                d = nodes[0]
                c = nm
                while c is not None and not (c.is_named and DEF.match(c.type)):
                    c = c.parent
                # the definition node: the one around its name (Swift tags a class for its methods), or around
                # the tagged one on its line (C++ tags a function's declarator), else the tagged one
                if c is not None and (d.start_byte <= c.start_byte and c.end_byte <= d.end_byte
                                      or c.start_point[0] == d.start_point[0]) and not (
                        c.start_point[0] == d.start_point[0] and c.end_byte < d.end_byte and FUNC.match(d.type)):
                    d = c  # (but not a function's own header: Vim's function_declaration in its function_definition)
                func = bool(FUNC.match(d.type)) if DEF.match(d.type) else kind in FUNC_KINDS
                name = _clean(_text(nm))
                full = _clean(_name(d) or "") if DEF.match(d.type) else None
                if full and name and (full == name or full.endswith("." + name)):
                    name = full
                if name and not (kind in ("module", "namespace") and d.start_point[0] == d.end_point[0]):
                    found.setdefault(_key(d), (d, name, func, nm))
                    names.add(_key(nm))
            elif cap.startswith("reference."):
                refs.append((nm, "call" if kind in ("call", "send") else "ref", pi))
    return found, [r for r in refs if _key(r[0]) not in names]


def _from_types(root):
    """The same from the node-type rule (no tags query for the language)."""
    found, refs = {}, []
    stack = [root]
    while stack:
        n = stack.pop()
        if CALL.match(n.type):
            f = n.child_by_field_name("function") or n.child_by_field_name("method") or \
                n.child_by_field_name("name") or (n.named_children[0] if n.named_children else None)
            while f is not None and f.named_children:  # its last identifier: `$Timer.start` -> start
                f = f.named_children[-1]
            if f is not None and IDENT.match(f.type):
                refs.append((f, "call", None))
        m = DEF.match(n.type) if n.is_named and n.parent is not None else None  # (a root `module` is the file)
        if m:
            raw = _name(n)
            name = _clean(raw) if raw else None
            if name and not (n.start_point[0] == n.end_point[0] and m.group(1) in ONE_LINE_SKIP):
                found[_key(n)] = (n, name, bool(FUNC.match(n.type)), None)
        stack.extend(n.children)
    return found, refs


def _definitions(found):
    """-> [(start, end, symbol, is_func, node)]: nested in a function or on its container's first line:
    left in it; named by the containers around it (found ones, or any the node-type rule names)."""
    out = []
    for key, (n, name, func, _) in found.items():
        prefix, keep, a = [], True, n.parent
        while a is not None and a.parent is not None:  # (the root is the file, never a container: `module`)
            hit = found.get(_key(a))
            if hit is not None and (hit[2] or a.start_point[0] == n.start_point[0]):
                keep = False
                break
            if hit is not None:
                prefix.append(hit[1])
            elif a.is_named and DEF.match(a.type) and not FUNC.match(a.type):
                nm = _clean(_name(a) or "")
                if nm:
                    prefix.append(nm)
            a = a.parent
        if not keep:
            continue
        start = n.start_point[0]
        p = n.prev_named_sibling
        while p is not None and LEADING.search(p.type) and p.end_point[0] >= start - 1:
            start = p.start_point[0]
            p = p.prev_named_sibling
        end = n.end_point[0] - (n.end_point[1] == 0 and n.end_point[0] > n.start_point[0])
        out.append((start + 1, end + 1, ".".join(list(reversed(prefix)) + [name]), func, n))
    return out


def _arity(n):
    """(required, most) arguments of a function node (most None: any), or None when its parameters are not
    one child (Swift's)."""
    p = n.child_by_field_name("parameters") or next((c for c in n.named_children if "parameter" in c.type), None)
    if p is None:
        return None
    req, most = 0, 0
    for c in p.named_children:
        t = _text(c)
        if "comment" in c.type or "self" in c.type or t.strip("&* ") in ("self", "mut self", "this"):
            continue
        if VARIADIC.search(c.type) or t.startswith(("*", "...")) or "..." in t:
            most = None
            continue
        most = None if most is None else most + 1
        if not OPTIONAL.search(c.type) and "=" not in t:
            req += 1
    return req, most


def _call_shape(src, nm):
    """(receiver, number of arguments) of a call at its name node: receiver None for a bare call or one on
    self / this / super, else the name before the `.` / `::` / `->` (`HUD` in `$HUD.show(x)`, `?` when it is
    no name); arguments None when they are not in parentheses right after the name."""
    before = src[max(0, nm.start_byte - 120):nm.start_byte].decode("utf-8", "replace")
    m = RECEIVER.search(before)
    recv = None
    if m:
        recv = m.group(1) or "?"
        if recv.lstrip("@$") in SELF:
            recv = None
    rest = src[nm.end_byte:nm.end_byte + 2000].decode("utf-8", "replace")
    rest = re.sub(r"\A\s*(?:::)?<[^()]*?>", "", rest).lstrip()  # (a type argument list first: `f::<T>(x)`)
    if not rest.startswith("("):
        return recv, None
    depth, n, quote = 0, 0, None
    for i, ch in enumerate(rest):
        if quote:
            if ch == quote and rest[i - 1] != "\\":
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
            if depth == 0:
                return recv, (n + 1 if rest[1:i].strip() else 0)
        elif ch == "," and depth == 1:
            n += 1
    return recv, None


def _scene(lines):
    """A Godot scene's `[node]` sections -> [(start, end, node path, False, None)]; a node that sets nothing
    (its header alone) stays in the scene's own unit."""
    heads = [i for i, l in enumerate(lines) if l.startswith("[") and SECTION.match(l.strip())]
    out = []
    for k, i in enumerate(heads):
        if SECTION.match(lines[i].strip()).group(1) != "node":
            continue
        a = dict(ATTR.findall(lines[i]))
        name, parent = a.get("name"), a.get("parent")
        sym = name if parent in (None, ".") else "%s/%s" % (parent, name)
        end = heads[k + 1] if k + 1 < len(heads) else len(lines)
        if name and re.fullmatch(r"[\w./@ -]{1,96}", sym) and sum(1 for l in lines[i:end] if l.strip()) > 1:
            out.append((i + 1, end, sym, False, None))
    return out


def _renpy(lines):
    """A Ren'Py script's top-level blocks -> ([(start, end, symbol, is_func, None)], [(line, name, how)]):
    `label start`, `screen say`, `transform left`, `image eileen happy`, `style button`, `init` and `init python`
    (`init -1 python:`, `python early:`), each to the line before the next top-level statement; the top-level
    functions and classes of an `init python:` block (parsed by Python's grammar) are their own units. Calls:
    `jump` / `call` and Jump() / Call() to a label, `call screen` / `show screen` / `use` / Show() to a screen, `at t`
    to a transform, and `f(...)` on a line that is not dialogue to a function of the scripts' Python."""
    heads, defs, calls = [], [], []
    lines = [lines[0].lstrip("\ufeff")] + lines[1:] if lines else lines
    for i, l in enumerate(lines):
        if l[:1].strip() and not l.startswith("#"):
            heads.append(i)
    for k, i in enumerate(heads):
        m = RPY_HEAD.match(lines[i])
        if not m:
            continue
        end = heads[k + 1] if k + 1 < len(heads) else len(lines)
        while end - 1 > i and not lines[end - 1].strip():
            end -= 1
        word, rest = m.group(1), m.group(2)
        if word in ("init", "python"):
            sym = "init python" if word == "python" or re.search(r"\bpython\b", rest) else "init"
        else:
            name = re.match(r"[\w. ]*\w", rest)
            sym = "%s %s" % (word, " ".join(name.group(0).split())) if name else None
        if not sym or not re.fullmatch(r"[\w. ]{1,96}", sym):
            continue
        defs.append((i + 1, end, sym, word != "init", None))
        if sym == "init python" and get_language is not None and end > i + 1:
            body = lines[i + 1:end]
            pad = min((len(x) - len(x.lstrip()) for x in body if x.strip()), default=0)
            root = _parser(PYTHON).parse("\n".join(x[pad:] for x in body).encode("utf-8")).root_node
            for n in root.named_children:
                d = n.child_by_field_name("definition") if n.type == "decorated_definition" else n
                nm = d.child_by_field_name("name") if d is not None and d.type in (
                    "function_definition", "class_definition") else None
                if nm is not None and not n.has_error and NAME.match(_text(nm)):
                    defs.append((i + 2 + n.start_point[0], i + 2 + py_end(n), _text(nm),
                                 d.type == "function_definition", None))
    for i, l in enumerate(lines):
        code = STRINGS.sub('""', l)
        for rx, what in ((RPY_JUMP, "label "), (RPY_SHOW, "screen ")):
            for m in rx.finditer(code):
                calls.append((i + 1, what + (m.group(1) or m.group(2)), "call"))
        for rx, what in ((RPY_LABEL, "label "), (RPY_SCREEN, "screen ")):
            for m in rx.finditer(l):
                calls.append((i + 1, what + m.group(1), "call"))
        m = RPY_AT.search(code)
        if m:
            calls.append((i + 1, "transform " + m.group(1), "ref"))
        if not code.lstrip().startswith('"') and not re.match(r"\s*(?:[A-Za-z_]\w*\s+\"|(?:def|class|label|screen|"
                                                             r"transform)\s)", code):  # (not dialogue, no header)
            for m in PY_CALL.finditer(code):
                calls.append((i + 1, m.group(1), "call"))
    return defs, calls


def _asm(lines):
    """An assembly file's labels, macros and procedures -> ([(start, end, symbol, True, None)], [(line, name,
    'call')]): a label's unit runs to the next one, a section directive, or the end; a local label (`.loop:`, `1:`)
    stays in it."""
    defs, calls, cur = [], [], None

    def close(end):
        if cur is not None and NAME.match(cur[1]):
            defs.append((cur[0], max(cur[0], end), cur[1], True, None))
    for i, l in enumerate(lines):
        code = ASM_COMMENT.sub("", STRINGS.sub('""', l))
        if cur is not None and cur[2] and ASM_END.match(code):
            close(i + 1)
            cur = None
            continue
        m = ASM_MACRO.match(code)
        lab = ASM_LABEL.match(code) if not l[:1].isspace() else None
        if m or lab:
            close(i)
            cur = (i + 1, (m.group(1) or m.group(2)) if m else lab.group(1), bool(m))
            code = code[lab.end():] if lab and not m else code
        elif cur is not None and not cur[2] and ASM_SECTION.match(code):
            close(i)
            cur = None
        m = ASM_CALL.search(code)
        if m and re.match(r"\s*(?:[A-Za-z_$?@][\w$?@.]*:\s*)?\Z", code[:m.start()]):
            calls.append((i + 1, m.group(1).split("@")[0], "call"))
    n = len(lines)
    while n > 0 and not lines[n - 1].strip():
        n -= 1
    close(n)
    return defs, calls


def _units(defs, lines):
    """Definitions -> ({symbol: [[a, b]]} with "" for the file's own lines, {line: symbol}). Innermost first:
    a container keeps what its members leave; of two on one line, the first keeps it."""
    spans = [(d[0], d[1]) for d in defs]

    def depth(d):
        return -sum(1 for s in spans if s[0] <= d[0] and d[1] <= s[1] and s != (d[0], d[1]))
    owner = {}
    for a, b, sym, _, _ in sorted(defs, key=lambda d: (depth(d), d[0], -d[1])):
        for i in range(a, b + 1):
            owner.setdefault(i, sym)
    n = len(lines) - (len(lines) > 1 and lines[-1] == "")
    out = {}
    for i in range(1, n + 1):
        runs = out.setdefault(owner.setdefault(i, ""), [])
        if runs and runs[-1][1] == i - 1:
            runs[-1][1] = i
        else:
            runs.append([i, i])
    for sym in list(out):  # blank ends cut
        cut = []
        for a, b in out[sym]:
            while a <= b and not lines[a - 1].strip():
                a += 1
            while b >= a and not lines[b - 1].strip():
                b -= 1
            if a <= b:
                cut.append([a, b])
        if cut:
            out[sym] = cut
        else:
            del out[sym]
    if "" not in out:  # nothing left to the file: its first non-blank line, shared with the unit there
        first = next((i + 1 for i, l in enumerate(lines) if l.strip()), 1)
        out[""] = [[first, first]]
    return out, owner


def python_ok(root):
    """Would Python's own parser take this tree? (tree-sitter also accepts errors, missing tokens included, and
    Python 2's statements)"""
    if root.has_error:
        return False
    if "python:ok" not in _queries:
        _queries["python:ok"] = Query(get_language(PYTHON), " ".join("(%s) @x" % t for t in sorted(PY2) + ["block"]))
    lines = None
    for _, caps in QueryCursor(_queries["python:ok"]).matches(root):
        n = caps["x"][0]
        if n.type != "block":
            return False  # (Python 2's statement)
        if not any(c.type != "comment" for c in n.named_children):  # (`if x:` and nothing in it)
            lines = root.text.decode("utf-8", "replace").split("\n") if lines is None else lines
            if not _tab_body(lines, n.start_point[0]):
                return False
    return True


def _tab_body(lines, row):
    """Is the empty block of the header on line `row` (0-based) one tree-sitter missed because tabs and spaces
    mix (Python counts a tab to the next multiple of 8): the next code line is indented deeper?"""
    def depth(line):
        return len(line.expandtabs(8)) - len(line.expandtabs(8).lstrip())
    for line in lines[row + 1:]:
        if line.strip() and not line.strip().startswith("#"):
            return depth(line) > depth(lines[row])
    return False


def py_end(n):
    """The last line (0-based) of a Python statement as Python counts it: its last token that is not a comment
    (tree-sitter keeps a block's trailing comments in the block)."""
    while True:
        kids = [c for c in n.children if c.type not in ("comment", "line_continuation")]
        if not kids:
            return n.end_point[0]
        n = kids[-1]


def py_docstring(n):
    """Is statement n a plain string literal (not bytes, not an f-string)?"""
    while n.type == "parenthesized_expression" and len([c for c in n.named_children if c.type != "comment"]) == 1:
        n = [c for c in n.named_children if c.type != "comment"][0]
    parts = [n] if n.type == "string" else n.named_children if n.type == "concatenated_string" else []
    for p in parts:
        if p.type != "string" or not p.children or set(_text(p.children[0]).lower()) & set("bf"):
            return False
    return bool(parts)


def py_main_test(cond):
    """Does an `if`'s condition name `__name__` (a name, an attribute or the string)?"""
    stack = [cond]
    while stack:
        n = stack.pop()
        if n.type == "identifier" and _text(n) == "__name__" or n.type == "string" and \
                [_text(c) for c in n.children if c.type == "string_content"] == ["__name__"]:
            return True
        stack.extend(n.children)
    return False


def py_targets(n):
    """The names an assignment binds, if all its targets are plain names (`a = b = 1`: a, b), else None;
    and its value (the innermost right side, None for `x: int`)."""
    names = []
    while n is not None and n.type == "assignment":
        left = n.child_by_field_name("left")
        while left is not None and left.type in ("parenthesized_expression", "tuple_pattern") and \
                left.named_child_count == 1 and not any(c.type == "," for c in left.children):
            left = left.named_children[0]  # (`(x): int = 1` is x)
        if left is None or left.type != "identifier":
            return None, None
        names.append(_text(left))
        n = n.child_by_field_name("right")
    return names, n


def _python(rel, root, lines):
    """Python's units, as aic's old ast reader cut them (deleted after parity; tests/test_golden.py): top-level
    functions, classes and their methods (`Class.method`), module-level names (`a = b = 1`: a and b), the `if __name__ ...` block
    (`__main__`), each with its decorators; every other top-level statement but imports and the docstring is a
    piece of `<module>`. Same-named ones are one unit, pieces in source order. -> ({symbol: pieces}, {symbol:
    kind}) ({}: nothing but imports)."""
    units, kinds = {}, {}

    def add(outer, sym, kind):
        units.setdefault(sym, []).append([outer.start_point[0] + 1, py_end(outer) + 1])
        kinds.setdefault(sym, kind)

    stmts = [c for c in root.named_children if c.type != "comment"]
    rest = []
    for i, n in enumerate(stmts):
        d = n.child_by_field_name("definition") if n.type == "decorated_definition" else n
        names = py_targets(n)[0] if n.type == "assignment" else None
        if d is not None and d.type == "function_definition":
            add(n, _text(d.child_by_field_name("name")), "def")
        elif d is not None and d.type == "class_definition":
            cls = _text(d.child_by_field_name("name"))
            add(n, cls, "class")
            body = d.child_by_field_name("body")
            for m in body.named_children if body is not None else ():
                md = m.child_by_field_name("definition") if m.type == "decorated_definition" else m
                if md is not None and md.type == "function_definition":
                    add(m, "%s.%s" % (cls, _text(md.child_by_field_name("name"))), "def")
        elif names:
            for t in names:
                add(n, t, "name")
        elif n.type == "if_statement" and py_main_test(n.child_by_field_name("condition")):
            add(n, "__main__", "main")
        elif n.type not in PY_IMPORTS and not (i == 0 and py_docstring(n)):
            rest.append(n)
    for n in rest:
        add(n, "<module>", "module")
    return units, kinds


def split(rel, text):
    """(lang, {symbol: pieces} ("" the file's own), [(caller, name, 'call'|'ref', receiver, arguments, at)],
    {symbol: entry}, {symbol: [(required, most)]}, {"line": symbol}, {symbol: kind}), or None: not split (not a
    file of ours, no grammar, nothing found, too big or too many definitions). JSON as it is (the engine caches
    it). Python is cut by its own rule (_python: aic's units of Python, no file's own unit, kinds), its facts
    left to the python reader extension."""
    lang = grammar(rel)
    if lang in ANALYZER:
        return _analyzer(rel, text, lang)
    if lang is None or len(text) > MAX_CHARS:
        return None
    lines = text.split("\n")
    refs = []
    if lang == PYTHON:
        p = _parser(lang)
        root = p.parse(text.encode("utf-8")).root_node if p is not None else None
        if root is not None:
            TREES[rel] = root
        if root is None or not python_ok(root):
            return None
        units, kinds = _python(rel, root, lines)
        if not units:
            return None
        owner = {}  # (a method's lines are its own, not its class's: the narrowest unit first)
        for sym, pieces in sorted(units.items(), key=lambda x: min(b - a for a, b in x[1])):
            for a, b in pieces:
                for i in range(a, b + 1):
                    owner.setdefault(str(i), sym)
        return lang, units, [], {}, {}, owner, kinds
    lined = None  # (the calls of a language cut line by line: [(line, name, how)])
    if lang == SCENE:
        defs = _scene(lines)
    elif lang == RENPY:
        defs, lined = _renpy(lines)
    elif lang == ASM:
        defs, lined = _asm(lines)
    else:
        p = _parser(lang)
        if p is None:
            return None
        root = p.parse(text.encode("utf-8")).root_node
        if lang in KEEP:
            TREES[rel] = root
        q = _query(lang)
        found, refs = _from_tags(q, root) if q is not None else _from_types(root)
        defs = _definitions(found)
    if not defs or len(defs) > MAX_UNITS:
        return None
    units, owner = _units(defs, lines)
    if len(units) < 2:
        return None
    entries, test_file = {}, bool(TEST_PATH.search(rel))
    for a, b, sym, func, n in defs:
        if not func or sym not in units:
            continue
        last = sym.rsplit(".", 1)[-1]
        head = "\n".join(lines[a - 1:(n.start_point[0] + 1) if n is not None else a])
        if TEST_MARK.search(head) or test_file and TEST_NAME.match(last):
            entries[sym] = {"kind": "test", "label": "test " + sym, "at": RULE_TEST}
        elif last == "main":  # (Java's, Scala's: a class's)
            entries[sym] = {"kind": "entry", "label": "main", "at": RULE_MAIN}
    if test_file and not any(e["kind"] == "test" for e in entries.values()):
        entries[""] = {"kind": "test", "label": "test " + rel, "at": RULE_TEST}
    elif text.startswith("#!"):
        entries.setdefault("", {"kind": "entry", "label": "run", "at": RULE_MAIN + " (#! line)"})
    arity = {}
    for a, b, sym, func, n in defs:
        got = _arity(n) if func and n is not None else None
        if got is not None:
            arity.setdefault(sym, []).append(got)
    src = text.encode("utf-8")
    calls = [(owner.get(i, ""), name, how, None, None, RULE_LINES % lang) for i, name, how in lined or ()]
    for nm, how, pi in refs:
        m = LAST.search(_text(nm)[-200:])
        if m:
            recv, nargs = _call_shape(src, nm) if how == "call" else (None, None)
            at = _where(lang, pi) if pi is not None else RULE_CALL
            calls.append((owner.get(nm.start_point[0] + 1, ""), m.group(1), how, recv, nargs, at))
    return lang, units, calls, entries, arity, {str(k): v for k, v in owner.items()}, {}


def _analyzer(rel, text, lang):
    """JS/TS, C, Go and shell, cut by the analyzer (analyzer/export.py units, as aiblob cut them: functions,
    methods, carved handlers `<GET /p>` / `<test name>`, the rest `<module>`; no size limit), their facts left to
    the javascript, c, go and shell reader extensions."""
    if get_language is None:
        return None
    from analyzer import export
    got = export.units(rel, text)
    return (lang, got[0], [], {}, {}, got[1], {}) if got else None


def missing():
    """Why grammar files cannot be split here (None: they can)."""
    return None if get_language else "%s is not installed in the readers venv" % PACK


def wanted(rel):
    """Will the grammar files' split need the pack (and it is absent)?"""
    g = grammar(rel)
    return g is not None and g not in NO_GRAMMAR and get_language is None


def cut(files, cache=None):
    """{rel: split()} of the files of `files` ({rel: text}) cut here. `cache`: a dict the engine keeps between
    runs (JSON: keyed by CACHE_TAG, the file and a hash of its text)."""
    got = {}
    for rel in sorted(files):
        if grammar(rel) is None:
            continue
        text = files[rel]
        key = "%s %s %s" % (CACHE_TAG, rel, hashlib.sha1(text.encode("utf-8", "replace")).hexdigest())
        hit = cache.get(key) if cache is not None else None
        if not (isinstance(hit, list) and len(hit) == 1):
            hit = [split(rel, text)]  # (JSON as it is: string keys; the engine saves it as it is)
            if cache is not None:
                cache[key] = hit
        if hit[0] is not None:
            got[rel] = hit[0]
    return got


def records(files, cache=None, got=None):
    """aic's function records for the files of `files` ({rel: text}) cut here (`got`: their cut() when the
    caller has it). Each has `_facts` too: its facts with where they came from (engine.py's fact dicts)."""
    got = cut(files, cache) if got is None else got
    names = {}  # (lang, last name) -> (file, symbol) of the units that have it
    for rel, g in got.items():
        lang, units = g[0], g[1]
        for sym in units:
            if sym:
                names.setdefault((lang, re.split(r"[./]", sym)[-1].lstrip("$")), set()).add((rel, sym))
    out = []
    for rel, g in got.items():
        lang, units, calls, entries = g[:4]
        kinds = g[6] if len(g) > 6 else {}
        found, at = {}, {}
        for caller, name, how, recv, nargs, where_ in calls:
            hit = names.get((lang, name))
            if not hit or len(hit) != 1:
                continue
            (trel, tsym), = hit
            if (trel, tsym) == (rel, caller):
                continue
            shapes = got[trel][4].get(tsym)
            if nargs is not None and shapes and not any(nargs >= r and (m is None or nargs <= m) for r, m in shapes):
                continue  # (`$Timer.start()` is not `func start(pos)`)
            tid = "%s:%s" % (trel, tsym)
            found.setdefault((caller, how), set()).add(tid)
            at.setdefault((caller, how, tid), set()).add(where_)
            # by name only: a bare call into another file, or one on a receiver that is not the target's container
            owner = tsym.rsplit(".", 1)[0] if "." in tsym else None
            if how == "call" and (recv is None and trel != rel or recv is not None and recv.lstrip("$@") != owner):
                found.setdefault((caller, "guessed"), set()).add(tid)
        by = "base " + lang
        for sym, pieces in sorted(units.items()):
            rec = {"id": "%s:%s" % (rel, sym) if sym else rel, "file": rel, "symbol": sym, "qual": sym,
                   "lang": lang, "pieces": pieces, "calls": sorted(found.get((sym, "call"), ())),
                   "error_calls": [], "deferred": [], "data": [], "refs": sorted(found.get((sym, "ref"), ())),
                   "errors": 0}
            if kinds.get(sym):
                rec["kind"] = kinds[sym]  # (Python's: def, class, name, main, module)
            guessed = found.get((sym, "guessed")) or set()
            if guessed:
                rec["guessed"] = sorted(guessed)
            facts = [{"file": rel, "unit": sym, "kind": how, "value": tid, "to": tid, "by": by,
                      "at": ", ".join(sorted(at[(sym, how, tid)])), **({"guessed": True} if tid in guessed else {})}
                     for how in ("call", "ref") for tid in rec[how + "s"]]
            if sym in entries:
                e = entries[sym]
                rec["entry"] = {"kind": e["kind"], "label": e["label"]}
                facts.append({"file": rel, "unit": sym, "kind": "test" if e["kind"] == "test" else "entry",
                              "value": e["label"], "entry": rec["entry"], "by": by, "at": e["at"]})
            rec["_facts"] = facts
            out.append(rec)
    return out
