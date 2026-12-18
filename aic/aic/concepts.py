"""Concept programming: one doc holds the whole app as a tree of concepts, and
aic keeps an index from every concept to the code that implements it.

The doc is the human's: `.aic/docs/<name>.aic` (the extension makes it a
concept doc; docs.py). The index is aic's:
`.aic/concepts/<name>.index.json`, rebuilt from the whole codebase on every
compile of the doc. See DESIGN.md "Concept programming" and PROTOCOL.md
"Concepts".
"""
import ast
import contextlib
import hashlib
import os
import re
import subprocess
import tempfile
import time

from . import anchors, compiler, compiler_prompts, docs, fixes, foreign, graph, paths, prompts, style

DEFAULT_DOC = "app"
SKIP_DIRS = {"__pycache__", "node_modules", "venv", "env", "instance", "build", "dist"}
MAX_FILE_BYTES = 200000
MAX_CODE_CHARS = 150000
TIMEOUT = 1200
MAX_TRIES = 2  # asks for a concept or unit the model leaves unanswered
NAME = re.compile(r"[-*+#>\s]*(\{.*\}|[^\s/]+)")

CONCEPTS_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "concepts": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "line": {"type": "integer"},
                "code": {"type": "array", "items": {"type": "string"}},
                "status": {"type": "string", "enum": ["ok", "mismatch", "to-build", "incoherent"]},
                "message": {"type": "string"},
            },
            "required": ["line", "code", "status"],
        }},
        "symbols": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "id": {"type": "string"},
                "what": {"type": "string"},
                "concepts": {"type": "array", "items": {"type": "integer"}},
            },
            "required": ["id", "what", "concepts"],
        }},
    },
    "required": ["summary", "concepts", "symbols"],
}
FIND_SCHEMA = {
    "type": "object",
    "properties": {"matches": {"type": "array", "items": {
        "type": "object",
        "properties": {"line": {"type": "integer"}, "why": {"type": "string"}},
        "required": ["line", "why"],
    }}},
    "required": ["matches"],
}
EXPAND_SCHEMA = {
    "type": "object",
    "properties": {
        "why": {"type": "string"},
        "children": {"type": "array", "items": {
            "type": "object",
            "properties": {"text": {"type": "string"}, "more": {"type": "boolean"}},
            "required": ["text", "more"],
        }},
    },
    "required": ["children"],
}
OUTLINE_SCHEMA = {"type": "object", "properties": {"tree": {"type": "string"}}, "required": ["tree"]}


def _hash(s):
    return hashlib.sha1(s.encode("utf-8")).hexdigest()


def cdir(root):
    return os.path.join(paths.aic_dir(root), "concepts")


def index_path(root, doc):
    return os.path.join(cdir(root), "%s.index.json" % docs.check_name(doc))


def default_doc(root):
    names = [d["name"] for d in docs.listing(root) if d.get("concepts")]
    if len(names) == 1:
        return names[0]
    if not names:
        raise docs.DocError("no concept doc (.aic/docs/<name>.aic); "
                            "`aic concepts` writes the first one from the code")
    raise docs.DocError("several concept docs (%s): pick one with --doc" % ", ".join(sorted(names)))


# -- the concept tree ---------------------------------------------------------
def tree(text):
    """The doc's concepts in order: [{line, depth, indent, text, note, name,
    parent, parent_key, path, key, hash, children}]. Indentation is the only
    grammar: a line's parent is the nearest line above it that is less
    indented. A line starting with `//` is a note of that parent, not a
    concept. Blank lines are skipped. `hash` covers the line,
    its note and its ancestors' (a parent's change re-asks its children)."""
    nodes, stack = [], []  # stack: (indent, node)
    for i, raw in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
        s = raw.strip()
        if not s:
            continue
        indent = _indent(raw)
        if s.startswith("//"):
            owner = next((n for d, n in reversed(stack) if d < indent), None)
            if owner:
                owner["note"] = (owner["note"] + " " + s[2:].strip()).strip()
            continue
        while stack and stack[-1][0] >= indent:
            stack.pop()
        parent = stack[-1][1] if stack else None
        m = NAME.match(s)
        name = m.group(1) if m else s
        name = name if name.startswith("{") else (name.rstrip(":,;.") or name)
        node = {"line": i, "depth": len(stack), "indent": indent, "text": s, "note": "", "name": name,
                "parent": parent["line"] if parent else None, "path": (parent["path"] if parent else []) + [name]}
        nodes.append(node)
        stack.append((indent, node))
    seen, by_line = {}, {n["line"]: n for n in nodes}
    for n in nodes:  # (a parent comes before its children)
        k = "/".join(n["path"])
        seen[k] = seen.get(k, 0) + 1
        n["key"] = k if seen[k] == 1 else "%s#%d" % (k, seen[k])
        p = by_line.get(n["parent"])
        n["parent_key"] = p["key"] if p else None
        n["context"] = (p["context"] + "\n" if p else "") + n["text"] + " // " + n["note"]
        n["hash"] = _hash(n["context"])
    for n in nodes:
        n["children"] = [c["key"] for c in nodes if c["parent"] == n["line"]]
    return nodes


def _indent(raw):
    return len(raw.expandtabs(4)) - len(raw.expandtabs(4).lstrip())


def _norm(text):
    return " ".join(str(text or "").split())


def match(nodes, entries):
    """{node key: its entry in the last index}. A concept is the same one as
    before when its parent is and its line reads the same (spacing aside);
    else when its key is the same, its old line is gone from the doc (an
    edited line, not a moved one) and as many concepts share its path as
    before (a `#n` key then still names the same sibling). Each entry matches
    once."""
    by_key = {e["key"]: e for e in entries if isinstance(e, dict) and isinstance(e.get("key"), str)}
    by_text, was = {}, {}
    for e in by_key.values():
        by_text.setdefault((e.get("parent_key"), _norm(e.get("text"))), []).append(e)
        was[_base(e["key"])] = was.get(_base(e["key"]), 0) + 1
    now = {_norm(n["text"]) for n in nodes}
    count = {}
    for n in nodes:
        count[_base(n["key"])] = count.get(_base(n["key"]), 0) + 1
    out, used = {}, set()
    for n in nodes:
        cands = []
        if n["parent"] is None:
            cands = by_text.get((None, _norm(n["text"]))) or []
        elif n["parent_key"] in out:
            cands = by_text.get((out[n["parent_key"]]["key"], _norm(n["text"]))) or []
        e = next((x for x in cands if x["key"] not in used), None)
        if e is None:
            x = by_key.get(n["key"])
            e = x if x and x["key"] not in used and _norm(x.get("text")) not in now \
                and was.get(_base(n["key"])) == count[_base(n["key"])] else None
        if e:
            out[n["key"]] = e
            used.add(e["key"])
    return out


def _base(key):
    """A key without its `#n`."""
    return re.sub(r"#\d+\Z", "", key)


def find_node(nodes, query):
    """The concept a query names: a doc line (an int, or `L12`: the concept on
    or above it), a key (`notes/share`), a key's ending, or a name; all-digit
    text is a name first, a line only when no concept has that name. Raises
    DocError."""
    q = str(query).strip()
    line = query if isinstance(query, int) else (int(q[1:]) if re.fullmatch(r"[Ll]\d+", q) else None)
    if line is None:
        for test in (lambda n: n["key"] == q, lambda n: n["key"].endswith("/" + q), lambda n: n["name"] == q):
            hits = [n for n in nodes if test(n)]
            if len(hits) == 1:
                return hits[0]
            if hits:
                raise docs.DocError("%r names %d concepts: %s (give a line like L12, or a longer path)" % (
                    q, len(hits), ", ".join("%s (line %d)" % (n["key"], n["line"]) for n in hits)))
        if not q.isdigit():
            raise docs.DocError("no concept %r in the doc" % q)
        line = int(q)
    hits = [n for n in nodes if n["line"] <= line]
    if hits:
        return hits[-1]
    raise docs.DocError("no concept on or above line %d" % line)


def subtree(nodes, node):
    """node and its descendants."""
    out, lines = [], {node["line"]}
    for n in nodes:
        if n["line"] == node["line"] or n["parent"] in lines:
            out.append(n)
            lines.add(n["line"])
    return out


def ancestors(nodes, node):
    by_line = {n["line"]: n for n in nodes}
    out, p = [], node["parent"]
    while p:
        out.insert(0, by_line[p])
        p = by_line[p]["parent"]
    return out


def last_line(text, nodes, node):
    """The last doc line of a concept's branch: its last descendant, and the
    `//` note lines that follow it."""
    lines = text.replace("\r\n", "\n").split("\n")
    end = max(n["line"] for n in subtree(nodes, node))
    for i in range(end, len(lines)):  # (lines[i] is doc line i + 1)
        s = lines[i].strip()
        if s.startswith("//") and _indent(lines[i]) > node["indent"]:
            end = i + 1
        elif s:
            break
    return end


# -- the code -----------------------------------------------------------------
def _is_test(rel):
    parts = rel.split(os.sep)
    base = parts[-1]
    return "tests" in parts[:-1] or "test" in parts[:-1] or base.startswith("test_") or base.endswith("_test.py") \
        or base == "conftest.py"


def _text(p):
    """A text file's content, or None: too big, binary, credential-like, unreadable."""
    try:
        if os.path.getsize(p) > MAX_FILE_BYTES or anchors.sensitive(p):
            return None
        with open(p, "rb") as f:
            raw = f.read()
        if b"\0" in raw[:8192]:
            return None
        return raw.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _unit(rel, name, kind, start, end, src):
    return {"id": "%s:%s" % (rel, name) if name else rel, "file": rel, "symbol": name, "kind": kind,
            "start": start, "end": end, "hash": _hash(src), "src": src, "pieces": [(start, end, src)]}


def _files(root):
    """The project's files, relative: git's view (tracked and untracked, not
    ignored) in a git repo, else a walk. Hidden and generated dirs are left out."""
    try:
        p = subprocess.run(["git", "-c", "core.fsmonitor=", "-C", root, "ls-files", "-co", "--exclude-standard", "-z"],
                           capture_output=True, timeout=30)
        rels = [x.decode("utf-8", "replace") for x in p.stdout.split(b"\0") if x] if p.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        rels = None
    if rels is None:
        rels = []
        for d, dirs, files in os.walk(root):
            dirs[:] = [x for x in dirs if not x.startswith(".") and x not in SKIP_DIRS]
            rels += [os.path.relpath(os.path.join(d, f), root) for f in files]
    return sorted({r for r in rels if not any(x.startswith(".") or x in SKIP_DIRS for x in r.split("/"))})


def _py_units(rel, text):
    """Top-level functions, classes and their methods, module-level names and
    the `__main__` block, with their decorators; the rest of the module's code
    (calls, try/with/for/if blocks, tuple assignments) as one `<module>` unit.
    Same-named definitions (overloads, redefinitions) are one unit. None: not
    parseable, or nothing but imports."""
    try:
        mod = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    lines = text.split("\n")
    out, rest = {}, []

    def add(n, name, kind):
        start = min([d.lineno for d in getattr(n, "decorator_list", [])] + [n.lineno])
        u = _unit(rel, name, kind, start, n.end_lineno, "\n".join(lines[start - 1:n.end_lineno]))
        if u["id"] in out:
            _join(out[u["id"]], u["pieces"])
        else:
            out[u["id"]] = u

    for i, n in enumerate(mod.body):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            add(n, n.name, "def")
        elif isinstance(n, ast.ClassDef):
            add(n, n.name, "class")
            for m in n.body:
                if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    add(m, "%s.%s" % (n.name, m.name), "def")
        elif isinstance(n, (ast.Assign, ast.AnnAssign)) and all(
                isinstance(t, ast.Name) for t in (n.targets if isinstance(n, ast.Assign) else [n.target])):
            for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                add(n, t.id, "name")
        elif isinstance(n, ast.If) and "'__name__'" in ast.dump(n.test):
            add(n, "__main__", "main")
        elif not isinstance(n, (ast.Import, ast.ImportFrom)) and not (
                i == 0 and isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
                and isinstance(n.value.value, str)):  # (not the docstring)
            rest.append(n)
    if rest:
        m = _unit(rel, "<module>", "module", rest[0].lineno, rest[0].end_lineno,
                  "\n".join(lines[rest[0].lineno - 1:rest[0].end_lineno]))
        for n in rest[1:]:
            _join(m, [(n.lineno, n.end_lineno, "\n".join(lines[n.lineno - 1:n.end_lineno]))])
        out[rel + ":<module>"] = m
    return list(out.values()) or None


def _join(u, pieces):
    """Add pieces to a unit: each keeps its own lines; `start`-`end` stay the
    first piece's (what `gd` and touch show), `pieces` lists them all."""
    u["pieces"] += pieces
    u["src"] = "\n…\n".join(p[2] for p in u["pieces"])
    u["hash"] = _hash(u["src"])


def run_file(rel, text):
    """The project's `start` file (`aic run`): how the human runs the app, not part of it. Only a
    root-level `start` that is a shell or plain script (an argc one is a bash script)."""
    return rel == "start" and graph.interpreter(text) in ("", "sh", "bash", "zsh", "dash", "ksh")


def scan(root):
    """Every unit of code in the project, read fresh: Python files (and
    extensionless scripts with a python shebang) by `ast` (see _py_units);
    files in aiblob's languages (C, JS/TS, Go, shell) by aiblob's spans, when
    aiblob is there (foreign.export, _foreign_units); every other text file as
    one unit. Binaries, credential-like files and the root `start` file
    (run_file) are skipped (see _files for which files). -> {id: {id, file, symbol, kind, start, end, hash, src, test}}
    (a unit from aiblob also has `foreign`: its facts, for graph.link)"""
    texts = {}
    for rel in _files(root):
        text = _text(os.path.join(root, rel))
        if text is not None and not run_file(rel, text):
            texts[rel] = text
    other = foreign.export(root, texts)
    units = {}
    for rel, text in texts.items():
        py = rel.endswith(".py") or graph.python_script(rel, text)
        got = (_py_units(rel, text) if py else _foreign_units(rel, text, other.get(rel))) or \
            [_unit(rel, None, "file", 1, max(1, text.count("\n") + (not text.endswith("\n"))), text)]
        test = _is_test(rel) or any((r.get("entry") or {}).get("kind") == "test" for r in other.get(rel) or ())
        for u in got:
            u["test"] = test
            units[u["id"]] = u
    return units


def _foreign_units(rel, text, recs):
    """A file's units from aiblob's function records: one per symbol, its
    pieces with their real lines (file-level code: `<module>`). None: no records."""
    if not recs:
        return None
    lines = text.split("\n")
    out = {}
    for r in sorted(recs, key=lambda r: (r["pieces"] or [[0]])[0]):
        ps = [p for p in r["pieces"] if isinstance(p, list) and len(p) == 2 and 1 <= p[0] <= p[1] <= len(lines)]
        if not ps or not r.get("symbol"):
            continue
        sym = r["symbol"]
        pieces = [(a, b, "\n".join(lines[a - 1:b])) for a, b in ps]
        u = _unit(rel, sym, "module" if sym == "<module>" else "def", pieces[0][0], pieces[0][1], pieces[0][2])
        if len(pieces) > 1:
            u["pieces"] = []
            _join(u, pieces)
        u["foreign"] = r
        out[u["id"]] = u
    return list(out.values()) or None


def _source(u, g=None, hide=(), shown=()):
    """A unit's code with its real line numbers; a unit in pieces has `…` between them. With the
    code graph `g`: its graph facts on a `graph:` line first (graph.facts_line: `hide`, `shown`)."""
    pieces = u["pieces"]
    facts = graph.facts_line(g, u["id"], hide=hide, shown=shown) if g else ""
    return "### %s (%s:%s)%s\n```\n%s\n```" % (u["id"], u["file"], ", ".join("%d-%d" % p[:2] for p in pieces),
                                              ("\ngraph: " + facts) if facts else "",
                                              "\n    …\n".join("\n".join("%5d| %s" % (a + i, l) for i, l in enumerate(
                                                  src.split("\n"))) for a, _, src in pieces))


def _sources(units, budget=MAX_CODE_CHARS, g=None, hide=()):
    out, size, left = [], 0, []
    shown = {u["id"] for u in units}
    for u in units:
        s = _source(u, g, hide, shown)
        if size + len(s) > budget:
            left.append(u["id"])
            continue
        out.append(s)
        size += len(s)
    if left:
        out.append("(over the size limit, Read these yourself: %s)" % ", ".join(left))
    return "\n\n".join(out)


def span(u):
    """Where a unit is: its first piece (`pieces`: all of them, when it has several)."""
    out = {"id": u["id"], "file": u["file"], "symbol": u["symbol"], "start": u["start"], "end": u["end"]}
    if len(u.get("pieces") or ()) > 1:
        out["pieces"] = [list(p[:2]) for p in u["pieces"]]
    return out


# -- the index ----------------------------------------------------------------
def load_index(root, doc):
    idx = paths.read_json(index_path(root, doc))
    if not isinstance(idx, dict):
        raise docs.DocError("%s has no index yet: compile it first (aic compile --doc %s)" % (doc, doc))
    return idx


def _template(root, name):
    return compiler._template(root, name, name)


def _run(root, t, prompt, schema, what, doc, usage_extra=None):
    """One model call in a fresh session (the index is the memory, not the
    session), serialized only with calls of the same kind for the same doc.
    usage_extra: what the call covers, for its usage record."""
    out = compiler.run_claude(root, cdir(root), "%s.%s" % (t["name"], doc),
                              compiler_prompts.model(t, compiler.COMPILE_MODEL), prompt, schema=schema,
                              timeout=TIMEOUT, note=t["name"] + compiler_prompts.tag(t, t["name"]), fresh=True,
                              usage_extra=usage_extra)
    res = compiler.structured(out)
    if res is None:
        raise compiler.CompilerError("the model returned no " + what)
    return res, out


def _code_list(units, symbols, assigned, g=None):
    """The code index as the model sees it: one line per unit (an entry point's
    route or kind in brackets, from the code graph `g`)."""
    out = []
    for i in sorted(i for i in units if not units[i]["test"]):  # (tests: from the code graph, never mapped)
        u = units[i]
        what = (symbols.get(i) or {}).get("what") or "(new or changed: see below)"
        to = assigned.get(i)
        e = _entry_label(g, i)
        out.append("%s  %s:%d-%d  %s%s  -> %s" % (
            i, u["file"], u["start"], u["end"], "[%s] " % e if e else "", what,
            ", ".join("L%d" % n for n in sorted(to)) if to else "none"))
    return "\n".join(out)


def _entry_label(g, i):
    return graph.label(g, i) if g else ""


def _plan(root, doc):
    """What a compile of `doc` would ask: -> dict(text, nodes, units, old, ps,
    ask_nodes, ask_units, gone, prompt|None, t)."""
    text = docs.read(root, doc)
    nodes = tree(text)
    units = scan(root)
    g = graph.build(root, units)
    gh = {i: graph.own_hash(g, i) for i in units}
    prev = paths.read_json(index_path(root, doc), {}) or {}
    old = match(nodes, prev.get("concepts") or [])
    ps = {s["id"]: s for s in prev.get("symbols") or [] if isinstance(s, dict) and s.get("id")}
    changed = {i for i, u in units.items() if (ps.get(i) or {}).get("hash") != u["hash"]}
    app = {i for i in changed if not units[i]["test"]}  # (tests are not asked: the code graph finds them)
    # same code, other graph facts (a call now resolves elsewhere, a blueprint's url prefix moved): its
    # concepts are asked again, the unit's own summary is not. Graph hashes made by another version of the
    # graph reader (or none yet: an index from before the graph) are not compared: they become the baseline
    same_reader = prev.get("graph_version") == graph.signature()
    regraphed = {i for i in units if same_reader and i not in changed
                 and (ps.get(i) or {}).get("graph") not in (None, gh[i])}
    stale = changed | regraphed | (set(ps) - set(units))

    def dirty(n):
        o = old.get(n["key"])
        return not o or o.get("hash") != n["hash"] or set(o.get("code") or []) & stale \
            or [(old.get(c) or {}).get("key") for c in n["children"]] != o.get("children") \
            or (app and o.get("status") == "to-build")  # (new code may be what it waits for)

    ask_nodes = [n for n in nodes if dirty(n)]
    ask_units = [units[i] for i in sorted(app)]
    plan = {"text": text, "nodes": nodes, "units": units, "old": old, "ps": ps, "ask_nodes": ask_nodes,
            "ask_units": ask_units, "gone": set(ps) - set(units), "prompt": None,
            "t": _template(root, "concepts"), "graph": g, "ghash": gh, "graph_version": graph.signature()}
    if not ask_nodes and not ask_units:
        return plan
    assigned = {}
    for n in nodes:
        o = old.get(n["key"]) or {}
        for i in o.get("code") or []:
            if i in units:
                assigned.setdefault(i, set()).add(n["line"])
    t = plan["t"]
    values = {
        "doc.name": doc,
        "doc": "== CONCEPT DOC `%s` (.aic/docs/%s.aic, with line numbers) ==\n%s" % (doc, doc, compiler.numbered(text)),
        "known": "== CODE INDEX (every unit of app code in the project, tests left out; `-> Ln` = the concept "
                 "lines that cover it now) ==\n" + _code_list(units, {i: x for i, x in ps.items() if i not in changed},
                                                             assigned, g),
        "changed": "== MAP NOW ==\nConcepts (doc lines): %s\n\nCode that is new or changed since the last index "
                   "(%d units):\n\n%s" % (
                       " ".join("L%d" % n["line"] for n in ask_nodes) or "(none)", len(ask_units),
                       _sources(ask_units, g=g) or "(none)"),
    }
    # a concept asked for its own sake (its line changed) is checked against the code it maps to now
    mapped = sorted({i for n in ask_nodes for i in (old.get(n["key"]) or {}).get("code") or []
                     if i in units and i not in changed})
    if mapped:
        values["changed"] += "\n\nUnchanged code the concepts above map to now (%d units; check them against it):" \
                             "\n\n%s" % (len(mapped), _sources([units[i] for i in mapped],
                                                                MAX_CODE_CHARS - len(values["changed"]), g))
    plan["prompt"] = compiler_prompts.render(t, values)
    return plan


def compile_prompt(root, doc):
    """-> dict(prompt, model) for `aic compile --doc D --print` (prompt None: nothing to ask)."""
    p = _plan(root, doc)
    return {"prompt": p["prompt"], "model": compiler_prompts.model(p["t"], compiler.COMPILE_MODEL) if p["prompt"]
            else None}


def compile(root, doc):
    """Re-index the codebase against concept doc `doc` and report how they
    match, as the doc's diagnostics. A compile of the same doc that is already
    running gets one more pass queued (again.<doc>) instead of a wait; then
    this returns None. -> the diagnostics."""
    d = cdir(root)
    again = os.path.join(d, "again." + docs.check_name(doc))
    marker = os.path.join(d, "compiling.%s.pid" % doc)  # (.pid: never another doc's .lock)
    last, queued = None, False
    while True:
        fd = compiler._try_lock(d, "compiling.%s.lock" % doc)
        if fd is None:
            if last is not None:
                return last  # the running one takes the pass we queued
            if queued:
                return None
            paths.write_text(again, "")
            queued = True
            continue  # (it may have finished meanwhile: then run it here)
        try:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(again)
            paths.write_text(marker, str(os.getpid()))
            last = _compile_once(root, doc)
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(marker)
            os.close(fd)
        if not os.path.exists(again):
            return last


def compiling(root):
    """Is a compile of some concept doc running?"""
    d = cdir(root)
    for f in os.listdir(d) if os.path.isdir(d) else []:
        if f.startswith("compiling.") and f.endswith(".lock"):
            fd = compiler._try_lock(d, f)
            if fd is None:
                return True
            os.close(fd)
    return False


def _say_foreign():
    """One line on stderr, once per command, when files in other languages stayed one unit each."""
    foreign.say()


def _compile_once(root, doc):
    t0 = time.time()
    p = _plan(root, doc)
    _say_foreign()
    files = {}
    for u in p["ask_units"]:
        files[u["file"]] = files.get(u["file"], 0) + 1
    res, out = ({}, {}) if p["prompt"] is None else _run(
        root, p["t"], p["prompt"], CONCEPTS_SCHEMA, "concept map", doc,
        usage_extra={"concepts": len(p["ask_nodes"]), "units": len(p["ask_units"]), "files": files})
    idx = _merge(p, res)
    idx.update(doc=doc, built_at=paths.now(), calls=0 if p["prompt"] is None else 1,
               seconds=round(time.time() - t0, 1), cost_usd=out.get("total_cost_usd"),
               asked={"concepts": [n["key"] for n in p["ask_nodes"]], "code": [u["id"] for u in p["ask_units"]]})
    if p["prompt"] is None:
        idx["summary"] = (paths.read_json(index_path(root, doc), {}) or {}).get("summary", "")
    paths.write_json(index_path(root, doc), idx)
    sid = paths.attached(root)
    diag = {"doc": doc, "compiled_at": idx["built_at"],
            "upto_seq": paths.last_seq(paths.session_dir(root, sid)) if sid else 0, "summary": idx["summary"],
            "items": items(idx), "template": {"name": "concepts", "source": p["t"]["source"]},
            "cost_usd": idx["cost_usd"], "index": {k: idx[k] for k in ("calls", "seconds", "asked")}}
    paths.write_json(docs.diag_path(cdir(root), doc), diag)
    return diag


def _merge(p, res):
    """The new index: what the model answered for what was asked, the last
    index for the rest. A concept or unit that was asked but not answered, or
    a concept whose code changed without its being answered, gets no hash, so
    the next compile asks again: up to MAX_TRIES times for one that is never
    answered, then it keeps its last state until it changes. A concept's tests
    are the ones the code graph finds reaching its code, nearest first."""
    nodes, units, old_of, ps = p["nodes"], p["units"], p["old"], p["ps"]
    by_line = {n["line"]: n for n in nodes}
    got_c = {}
    for c in res.get("concepts") or []:
        if isinstance(c, dict) and by_line.get(c.get("line")):
            got_c[by_line[c["line"]]["key"]] = c
    got_s = {s["id"]: s for s in res.get("symbols") or [] if isinstance(s, dict) and s.get("id") in units
             and not units[s["id"]]["test"]}
    g = p.get("graph") or {"units": {}}
    asked_c = {n["key"] for n in p["ask_nodes"]}
    asked_s = {u["id"] for u in p["ask_units"]}
    drop = p["gone"] | set(got_s)
    concepts = []
    for n in nodes:
        c, old = got_c.get(n["key"]), old_of.get(n["key"]) or {}
        tries = 0
        if c is not None:
            code = c.get("code") or []
            status, message, h = c.get("status") or "ok", (c.get("message") or "").strip(), n["hash"]
        else:
            code = [i for i in old.get("code") or [] if i not in drop]
            status, message, h = old.get("status") or "ok", old.get("message") or "", n["hash"]
        for i, s in got_s.items():
            if n["line"] in (s.get("concepts") or []):
                code.append(i)
        code = _uniq(i for i in code if i in units and not units[i]["test"])
        near = graph.tests_reaching(g, code)
        tests = sorted(near, key=lambda t: (near[t], t))
        if c is None and n["key"] in asked_c:
            tries = (old.get("tries") or 0) + 1
            h = n["hash"] if tries >= MAX_TRIES else None
        elif c is None and set(code) != set(old.get("code") or []):
            h = None
        concepts.append({"key": n["key"], "parent_key": n["parent_key"], "line": n["line"], "depth": n["depth"],
                         "text": n["text"], "note": n["note"], "parent": n["parent"],
                         "children": n["children"], "hash": h, "tries": tries, "code": code, "tests": tests,
                         "status": status, "message": message, "spans": [span(units[i]) for i in code]})
    symbols = []
    for i in sorted(units):
        u, s, old = units[i], got_s.get(i), ps.get(i) or {}
        e = span(u)
        tries = (old.get("tries") or 0) + 1 if i in asked_s and not s else 0
        e.update(kind=u["kind"], test=u["test"], what=_oneline((s or old).get("what")), tries=tries,
                 hash=None if 0 < tries < MAX_TRIES else u["hash"], graph=(p.get("ghash") or {}).get(i))
        symbols.append(e)
    return {"summary": _oneline(res.get("summary")), "concepts": concepts, "symbols": symbols,
            "graph_version": p.get("graph_version")}


def _uniq(xs):
    out = []
    for x in xs:
        if x not in out:
            out.append(x)
    return out


def _oneline(s):
    return " ".join(str(s or "").split())


def items(idx):
    """Diagnostics from an index (existing kinds): mismatch, incoherent, to
    build (kind mismatch, severity info: the spec says X, the code has not done
    it yet), and unspecified for app code no concept covers."""
    out = []
    for c in idx["concepts"]:
        st, msg = c["status"], c["message"] or c["text"]
        if st == "mismatch":
            out.append(_item("mismatch", "error", c, msg))
        elif st == "incoherent":
            out.append(_item("incoherent", "warning", c, msg))
        elif st == "to-build":
            out.append(_item("mismatch", "info", c, "to build: " + msg))
    covered = {i for c in idx["concepts"] for i in c["code"]}
    for s in idx["symbols"]:
        if not s["test"] and s["id"] not in covered:
            out.append({"kind": "unspecified", "severity": "warning", "file": s["file"], "line": s["start"],
                        "spec_line": None, "message": "no concept covers %s: %s" % (s["id"], s["what"] or "?")})
    return out


def _item(kind, sev, c, msg):
    return {"kind": kind, "severity": sev, "file": "doc", "line": c["line"], "spec_line": c["line"], "message": msg}


# -- reading the index against the doc as it is now ----------------------------
def _current(root, doc):
    """(nodes, index entries by current key, units by id, index) for the doc as saved now."""
    idx = load_index(root, doc)
    nodes = tree(docs.read(root, doc))
    return nodes, match(nodes, idx["concepts"]), {s["id"]: s for s in idx["symbols"]}, idx


def _spans_text(ids, syms):
    return ", ".join("%s:%s-%s" % (syms[i]["file"], syms[i]["start"], syms[i]["end"]) + (
        " (%s)" % syms[i]["symbol"] if syms[i]["symbol"] else "") for i in ids if i in syms) or "(no code)"


def _reach(g, units, nodes, by_key, code, skip):
    """What the code graph adds to touch, for the concept whose code is `code`
    (`skip`: its branch, never "other" concepts; its ancestors are, here: a
    parent's code calling it or sharing its table is worth seeing): callers outside
    it, the entry points reaching it, status codes and error paths, data it
    shares with other concepts' code, and templates it renders."""
    U = g["units"]
    mine = [i for i in code if i in U]
    owners = {}
    for n in nodes:
        if n["key"] not in skip:
            for i in (by_key.get(n["key"]) or {}).get("code") or []:
                owners.setdefault(i, []).append({"line": n["line"], "key": n["key"]})

    def test(i):
        return (units.get(i) or {}).get("test", False)

    callers = {}
    for i in mine:
        for c in U[i].get("called_by", []):
            if c not in mine and not test(c):
                callers.setdefault(c, []).append(i)
    entries = {}
    for i in mine:
        for e, d in (U[i].get("reached_from") or {}).items():
            entries[e] = min(d, entries.get(e, d))

    def data_of(i):
        x = U.get(i) or {}
        return set(x.get("data", []) + x.get("uses", [])) | ({i} if (units.get(i) or {}).get("kind") == "name" else set())

    by_sym = {}
    for j in U:
        if j not in mine and j in owners:
            for d in data_of(j):
                by_sym.setdefault(d, []).append(j)
    data = []
    for d in sorted({d for i in mine for d in data_of(i)}):
        shared = {}
        for j in by_sym.get(d, []):
            for o in owners[j]:
                shared.setdefault((o["line"], o["key"]), []).append(j)
        data.append({"symbol": d, "units": [i for i in mine if d in data_of(i)],
                     "shared": [{"line": k[0], "key": k[1], "units": v} for k, v in sorted(shared.items())]})
    templates, todo = [], [(t, i) for i in mine for t in U[i].get("refs", []) if ":" not in t]
    while todo:
        t, by = todo.pop(0)
        if t in U and all(x["id"] != t for x in templates):
            templates.append({"id": t, "by": by})
            todo += [(x, t) for x in U[t].get("refs", []) if ":" not in x]
    return {
        "callers": [{"id": c, "calls": v, "concepts": owners.get(c, []),
                     "guessed": [i for i in v if i in U[c].get("guessed", [])]} for c, v in sorted(callers.items())],
        "entries": [{"id": e, "kind": U[e]["entry"]["kind"], "label": U[e]["entry"]["label"], "hops": d}
                    for e, d in sorted(entries.items(), key=lambda x: (x[1], x[0]))],
        "codes": [{"code": c, "unit": i, "abort": c in U[i].get("aborts", []),
                   "handled_by": U[i].get("handled_by", []) if c in U[i].get("aborts", []) else []}
                  for i in mine for c in U[i].get("codes", [])],
        "error_calls": [{"from": i, "to": t} for i in mine for t in U[i].get("error_calls", [])],
        "data": data, "templates": templates}


def touch(root, doc, query, units=None, g=None):
    """What changing one concept touches: its code (with its children's), the
    other concepts that share that code, and the tests that reach it (from the
    code graph, nearest first, each with its `hops`); then, from the code graph
    (_reach), who calls it, what reaches it and what it shares as data.
    units, g: scan() and its graph, when the caller has them already."""
    nodes, by_key, syms, _ = _current(root, doc)
    node = find_node(nodes, query)
    sub = subtree(nodes, node)
    keys = {n["key"] for n in sub}
    code = _uniq(i for n in sub for i in (by_key.get(n["key"]) or {}).get("code") or [] if i in syms)
    up = {n["key"] for n in ancestors(nodes, node)}
    shared = []
    for n in nodes:
        c = by_key.get(n["key"])
        if n["key"] in keys or n["key"] in up or not c:
            continue
        both = [i for i in c["code"] if i in code]
        if both:
            shared.append({"line": n["line"], "key": n["key"], "text": n["text"], "code": both})
    if units is None:
        units = scan(root)
        _say_foreign()
    g = g or graph.build(root, units)
    near = graph.tests_reaching(g, code)
    tests = [dict(syms[t] if t in syms else span(units[t]), hops=near[t])
             for t in sorted(near, key=lambda t: (near[t], t)) if t in syms or t in units]
    r = {"doc": doc, "concept": {"line": node["line"], "key": node["key"], "text": node["text"], "note": node["note"],
                                 "status": (by_key.get(node["key"]) or {}).get("status", "not indexed")},
         "code": [dict(syms[i]) for i in code], "shared": shared, "tests": tests}
    r.update(_reach(g, units, nodes, by_key, code, keys))
    return r


# -- what a command acts on: a concept, or code ------------------------------
LOCATION = re.compile(r"(.+):(\d+)\Z")


class Choose(docs.DocError):
    """Code that several concepts cover: `choices` lists them ({doc, line, key, text})."""

    def __init__(self, msg, choices):
        super().__init__(msg)
        self.choices = choices


def project_file(root, f):
    """A file argument as a path relative to the project: given relative to its root, to the cwd, or
    absolute. None: no such file in the project."""
    top = os.path.realpath(root)
    for p in [f] if os.path.isabs(f) else [os.path.join(top, f), os.path.abspath(f)]:
        p = os.path.realpath(p)
        if os.path.isfile(p) and p.startswith(top + os.sep):
            return os.path.relpath(p, top)
    return None


def unit_at(units, rel, line):
    """The unit whose code holds line `line` of file `rel`: the innermost (a method, not its class; a
    nested function is its enclosing unit's; decorators are their unit's). None: no unit there."""
    best = None
    for u in units.values():
        if u["file"] == rel:
            for a, b, _ in u["pieces"]:
                if a <= line <= b and (best is None or b - a < best[0]):
                    best = (b - a, u["id"])
    return best and best[1]


def code_target(root, units, q):
    """The units a code target names: a unit id, `file:line` (the unit at that line), a file (all its
    units, in order), or a symbol / file:symbol ending (graph.find_unit). -> [ids]; raises DocError."""
    if q in units:
        return [q]
    m = LOCATION.match(q)
    rel = m and project_file(root, m.group(1))
    if rel:
        uid = unit_at(units, rel, int(m.group(2)))
        if not uid:
            raise docs.DocError("no unit of code at %s:%s (imports, blank lines or comments between definitions?)"
                                % (rel, m.group(2)))
        return [uid]
    rel = project_file(root, q)
    if rel:
        ids = sorted((u for u in units.values() if u["file"] == rel), key=lambda u: u["start"])
        if not ids:
            raise docs.DocError("aic's scan has no code in %s (a binary, credential-like or too big file?)" % rel)
        return [u["id"] for u in ids]
    try:
        return [graph.find_unit({"units": units}, q)]
    except KeyError as e:
        raise docs.DocError(e.args[0])


def _concept(root, doc, q):
    """The concept q names in doc: (doc, nodes, by_key, node). The default doc when doc is None."""
    doc = doc or default_doc(root)
    docs.resolve(root, doc)
    nodes, by_key, _, _ = _current(root, doc)
    return doc, nodes, by_key, find_node(nodes, q)


def target(root, doc, q, units, concept=True, code=True):
    """What a TARGET names: a concept first (of `doc`, default the only concept doc), else code
    (code_target). -> {kind: concept, doc, concept: {line, key, text}, ids: its code and its children's}
    or {kind: code, ids, label}; `note` says which was chosen when it names both. Raises DocError."""
    q = str(q).strip()
    hit, why = None, None
    if concept:
        try:
            d, nodes, by_key, node = _concept(root, doc, q)
            ids = _uniq(i for n in subtree(nodes, node) for i in (by_key.get(n["key"]) or {}).get("code") or [])
            hit = {"kind": "concept", "doc": d, "concept": {k: node[k] for k in ("line", "key", "text")}, "ids": ids}
        except docs.DocError as e:
            why = e
    if code:
        try:
            ids = code_target(root, units, q)
        except docs.DocError as e:
            if hit:
                return hit
            if why and ":" not in q and not project_file(root, q):  # (a name: the concept's error, plus
                raise why if "names no unit" in str(e) else docs.DocError("%s; %s" % (why, e))  # units it names)
            raise e
        label = ids[0] if len(ids) == 1 else units[ids[0]]["file"]
        if hit:
            hit["note"] = "%s names a concept and code (%s): showing the concept" % (q, label)
            return hit
        return {"kind": "code", "ids": ids, "label": label}
    if hit:
        return hit
    raise why


def concept_docs(root):
    return sorted(d["name"] for d in docs.listing(root) if d.get("concepts"))


def covering(root, names, ids):
    """The concepts (of the docs `names` that have an index) whose own code holds one of `ids`:
    [{doc, line, key, text}], in doc order."""
    out = []
    for d in names:
        if not os.path.isfile(index_path(root, d)):
            continue
        nodes, by_key, _, _ = _current(root, d)
        out += [{"doc": d, "line": n["line"], "key": n["key"], "text": n["text"]} for n in nodes
                if set((by_key.get(n["key"]) or {}).get("code") or []) & set(ids)]
    return out


def touch_any(root, doc, query):
    """touch() of the concept `query` names; else of the concept whose code holds the code it names
    (`auth.py:142`, `auth.py:login`, a file): in `doc`, or in the concept docs that have an index.
    Several: Choose (they are its choices); none: DocError naming the unit."""
    q = str(query).strip()
    names = [doc] if doc else concept_docs(root)
    if not names:
        default_doc(root)  # (raises: no concept doc)
    if len(names) == 1:
        docs.resolve(root, names[0])
    units = scan(root)
    _say_foreign()
    try:
        t = target(root, names[0] if len(names) == 1 else None, q, units, concept=len(names) == 1)
    except docs.DocError:
        if len(names) > 1 and ":" not in q:
            default_doc(root)  # (raises: several concept docs, pick one)
        raise
    g = graph.build(root, units)
    if t["kind"] == "concept":
        return touch(root, t["doc"], t["concept"]["key"], units, g)
    cs = covering(root, names, t["ids"])
    if len(cs) == 1:
        return touch(root, cs[0]["doc"], cs[0]["key"], units, g)
    where = t["label"] if t["label"] == q else "%s (%s)" % (q, t["label"])
    if not cs:
        raise docs.DocError("no concept covers %s" % where)
    raise Choose("%s: %d concepts cover it; pick one:\n%s" % (where, len(cs), "\n".join(
        "  %sL%d %s" % ("" if len(names) == 1 else c["doc"] + " ", c["line"], c["key"]) for c in cs)), cs)


def graph_view(root, unit=None, concept=None, doc=None, what=None):
    """`aic graph`: the project's code graph (no model), or one unit's facts (`unit`: a code target,
    code_target), or the facts of a concept's code (its own and its children's), or `what`: either,
    the concept first (target). -> {entries, units: {id: facts}} [+ concept: {line, key, text}, doc]
    [+ note]"""
    units = scan(root)
    g = graph.build(root, units)
    _say_foreign()
    q = what or unit or concept
    if not q:
        return dict(g, graph=g)
    t = target(root, doc, q, units, concept=not unit, code=not concept)
    r = {"entries": g["entries"], "units": {i: g["units"][i] for i in t["ids"] if i in g["units"]}, "graph": g}
    if t["kind"] == "concept":
        r.update(concept=t["concept"], doc=t["doc"])
    if t.get("note"):
        r["note"] = t["note"]
    return r


def _hops(n):
    return "(%d hop%s)" % (n, "" if n == 1 else "s")


def tests_of(root, doc, query):
    """`aic tests`: the tests that reach what `query` names (target), nearest first; when it names
    tests, the app code they reach instead. -> {label, [concept, doc,] tests | reaches: [span + hops]}"""
    units = scan(root)
    _say_foreign()
    g = graph.build(root, units)
    t = target(root, doc, query, units)
    ids = [i for i in t["ids"] if i in g["units"]]
    r = {"label": t["concept"]["key"] if t["kind"] == "concept" else t["label"]}
    if t["kind"] == "concept":
        r.update(concept=t["concept"], doc=t["doc"])
    if t.get("note"):
        r["note"] = t["note"]
    if ids and all(units[i]["test"] for i in ids):
        near = {}
        for i in ids:
            for u, d in graph.reach(g, i).items():
                if u in units and not units[u]["test"]:
                    near[u] = min(d, near.get(u, d))
        r["reaches"] = [dict(span(units[u]), hops=near[u]) for u in sorted(near, key=lambda u: (near[u], u))]
        return r
    near = graph.tests_reaching(g, ids)
    r["tests"] = [dict(span(units[x]), hops=near[x]) for x in sorted(near, key=lambda x: (near[x], x)) if x in units]
    return r


def tests_text(r, st=style.PLAIN):
    what = _ref(r["concept"]["line"], r["concept"]["key"], st) if "concept" in r else st.auto(r["label"])
    rows = r.get("reaches", r.get("tests"))
    if not rows:
        return ("%s %s" % (what, st("dim", "reaches no app code"))) if "reaches" in r else \
            "%s %s" % (st("dim", "no test reaches"), what)
    head = "%s %s" % (what, st("head", "reaches:")) if "reaches" in r else "%s %s" % (st("head", "tests reaching"), what)
    return "\n".join([head] + ["%s  %s" % (_span(s, st).rstrip(), st.aside(_hops(s["hops"]))) for s in rows])


def hover(root, doc, query):
    """`aic hover`: a concept at a glance: itself (status, note, its diagnostics' messages), then
    touch and the graph of its code (r_touch, r_graph: for touch_text and graph.view_text; none
    when it has no code yet)."""
    units = scan(root)
    _say_foreign()
    g = graph.build(root, units)
    doc = doc or default_doc(root)
    r = touch(root, doc, query, units, g)
    nodes, by_key, _, _ = _current(root, doc)
    e = by_key.get(r["concept"]["key"])
    d = paths.read_json(docs.diag_path(cdir(root), doc)) or {}
    msgs = [it["message"] for it in d.get("items") or [] if isinstance(it, dict) and e and it.get("file") == "doc"
            and it.get("line") == e.get("line") and it.get("message")]
    c = r["concept"]
    comment = " ".join(x for x in (c["text"].partition("//")[2].strip(), c["note"]) if x)
    out = {"doc": doc, "concept": dict(c, comment=comment, messages=msgs), "touch": None, "graph": None}
    if r["code"]:
        out["touch"] = r
        out["graph"] = {"concept": r["concept"], "doc": doc, "entries": g["entries"], "graph": g,
                        "units": {s["id"]: g["units"][s["id"]] for s in r["code"] if s["id"] in g["units"]}}
    return out


def hover_parts(h, st=style.PLAIN):
    """hover()'s touch and graph as text, each without its first line (the concept again); None: no code."""
    return tuple(x.split("\n", 1)[1] if "\n" in x else "" for x in (
        touch_text(h["touch"], st), graph.view_text(h["graph"], st))) if h["touch"] else (None, None)


def hover_text(h, st=style.PLAIN):
    """hover() as text: the concept (its line, status, note, diagnostics), then hover_parts."""
    c = h["concept"]
    out = ["%s %s" % (_ref(c["line"], c["key"], st), st.state(c["status"]))]
    out += [l for l in (c["comment"], *c["messages"]) if l]
    for part in hover_parts(h, st):
        if part:
            out += ["", part]
    return "\n".join(out)


def _span(s, st):
    """`file:start-end  symbol`: the lines cyan, the symbol bold."""
    return ("  %s%s  %s" % (s["file"], st("cyan", ":%d-%d" % (s["start"], s["end"])), st("bold", s["symbol"] or "")))


def _ref(line, key, st):
    """`L12 app/notes/share`: the line cyan, the path to it dim, the name bold."""
    return "%s %s" % (st.line(line), st.key(key))


def _ids(ids, st):
    return ", ".join(st.auto(i) for i in ids)


def touch_text(r, st=style.PLAIN):
    c = r["concept"]
    lines = ["%s %s%s" % (st.key(c["key"]), st("cyan", "(line %d)" % c["line"]), "" if c["status"] == "ok" else
                          " " + st("dim", "[") + st.state(c["status"]) + st("dim", "]")),
             st("head", "code:")]
    lines += [_span(s, st) for s in r["code"]] or ["  " + st.aside("(none)")]
    lines.append(st("head", "shares code with:"))
    lines += ["  %s  %s %s" % (_ref(s["line"], s["key"], st), st("dim", "via"), _ids(s["code"], st))
              for s in r["shared"]] or ["  " + st.aside("(nothing)")]
    lines.append(st("head", "tests:"))
    lines += [_span(s, st) for s in r["tests"]] or ["  " + st.aside("(none)")]
    lines += _reach_lines(r, st)
    return "\n".join(l.rstrip() for l in lines)


def _tops(shared, st=style.PLAIN):
    """`Ln key` of each concept whose ancestors are not in the list too, with how many of its descendants are."""
    keys = [s["key"] for s in shared]
    return ["%s%s" % (_ref(s["line"], s["key"], st), "".join(st.aside(" (+%d under it)" % n) for n in [
        sum(k.startswith(s["key"] + "/") for k in keys)] if n)) for s in shared
            if not any(s["key"].startswith(k + "/") for k in keys)]


def _reach_lines(r, st=style.PLAIN):
    """touch_text's lines for the code graph's part (_reach); sections with nothing are left out."""
    out = []
    if r.get("entries"):
        out.append(st("head", "reached from:"))
        out += ["  %s  %s %s" % (st.entry(e["label"]), st.unit(e["id"]), st.aside("(%s)" % (
            "its code" if not e["hops"] else "%d hop%s" % (e["hops"], "" if e["hops"] == 1 else "s"))))
            for e in r["entries"]]
    if r.get("callers"):
        out.append(st("head", "called from outside it:"))
        out += ["  %s %s %s%s" % (st.unit(c["id"]), st("cyan", "->"), ", ".join(
            st.unit(i) + (st.aside(" (guessed)") if i in c.get("guessed", []) else "") for i in c["calls"]),
            ("  " + st("dim", "(") + ", ".join(_ref(o["line"], o["key"], st) for o in c["concepts"]) + st("dim", ")"))
            if c["concepts"] else "  " + st.aside("(no concept)"))
            for c in r["callers"]]
    if r.get("codes"):
        out.append(st("head", "status codes:"))
        out += ["  %s  %s%s%s" % (st.code(c["code"]), st("dim", "abort in ") if c["abort"] else "", st.unit(c["unit"]),
                                  (st("dim", ", handled by ") + ", ".join(st.unit(h) for h in c["handled_by"]))
                                  if c["handled_by"] else "") for c in r["codes"]]
    if r.get("error_calls"):
        out.append(st("head", "on error paths:"))
        out += ["  %s %s %s" % (st.unit(e["from"]), st("cyan", "->"), st.unit(e["to"])) for e in r["error_calls"]]
    shared = [d for d in r.get("data", []) if d["shared"]]
    if shared:
        out.append(st("head", "data shared with other concepts:"))
        out += ["  %s  %s" % (st.auto(d["symbol"]), ", ".join(_tops(d["shared"], st))) for d in shared]
    rest = [d["symbol"] for d in r.get("data", []) if not d["shared"]]
    if rest:
        out.append(st("head", "other data:") + " " + _ids(rest, st))
    if r.get("templates"):
        out.append(st("head", "templates:"))
        out += ["  %s  %s" % (st.auto(t["id"]), st.aside("(%s)" % t["by"])) for t in r["templates"]]
    return out


def index_text(nodes, by_key, syms, g=None):
    """The concept tree with each concept's code, then what each unit does
    (an entry point's route or kind in brackets, from the code graph `g`)."""
    out = []
    for n in nodes:
        c = by_key.get(n["key"]) or {}
        out.append("L%-4d%s%s%s  [code: %s]%s" % (
            n["line"], "  " * n["depth"], n["text"], ("  // " + n["note"]) if n["note"] and n["note"] not in n["text"]
            else "", ", ".join(c.get("code") or []) or "none",
            "" if c.get("status", "ok") == "ok" else " [%s]" % c["status"]))
    out.append("\nWhat each unit of code does:")
    out += ["%s%s: %s" % (i, " [%s]" % _entry_label(g, i) if _entry_label(g, i) else "", s["what"])
            for i, s in sorted(syms.items()) if not s["test"]]
    return "\n".join(out)


def find(root, doc, question, dry=False):
    """Concepts that answer a plain-language question, best first, with their code."""
    nodes, by_key, syms, _ = _current(root, doc)
    t = _template(root, "find")
    g = graph.build(root, scan(root))
    _say_foreign()
    values = {"doc.name": doc, "index": "== THE APP'S CONCEPTS AND THEIR CODE (`Ln` = concept doc line) ==\n"
                                         + index_text(nodes, by_key, syms, g), "question": question}
    if dry:
        return {"prompt": compiler_prompts.render(t, values), "model": compiler_prompts.model(t, compiler.COMPILE_MODEL)}
    res, out = _run(root, t, compiler_prompts.render(t, values), FIND_SCHEMA, "matches", doc)
    by_line = {n["line"]: n for n in nodes}
    matches = []
    for m in res.get("matches") or []:
        n = by_line.get(m.get("line")) if isinstance(m, dict) else None
        if n and all(x["line"] != n["line"] for x in matches):
            c = by_key.get(n["key"]) or {}
            matches.append({"line": n["line"], "key": n["key"], "text": n["text"], "why": _oneline(m.get("why")),
                            "code": [syms[i] for i in c.get("code") or [] if i in syms]})
    return {"question": question, "matches": matches, "cost_usd": out.get("total_cost_usd")}


def find_text(r, st=style.PLAIN):
    lines = []
    for k, m in enumerate(r["matches"], 1):
        lines.append("%s %s — %s" % (st("head", "%d." % k), _ref(m["line"], m["key"], st), m["why"]))
        lines.append(("     " + (", ".join(_span(s, st)[2:].replace("  ", " ").rstrip() for s in m["code"])
                                 or st.aside("(no code yet)"))).rstrip())
    return "\n".join(lines) or st("dim", "no matching concept")


def _indent_unit(nodes):
    steps = [c["indent"] - p["indent"] for p in nodes for c in nodes if c["parent"] == p["line"]]
    return min([s for s in steps if s > 0] or [4])


def expand(root, doc, query, dry=False):
    """Propose a concept's children, one level down, from its code. A proposal
    in the shape of `aic fix --doc` (fixes.<doc>.json): the human applies it."""
    text = docs.read(root, doc)
    nodes = tree(text)
    node = find_node(nodes, query)
    idx = load_index(root, doc)
    c = match(nodes, idx["concepts"]).get(node["key"])
    units = scan(root)
    _say_foreign()
    code = [units[i] for i in (c or {}).get("code") or [] if i in units]
    if not code:
        raise docs.DocError("%s has no code to expand from (%s)" % (
            node["key"], "compile the doc first" if c is None else "it is to build: write its children yourself"))
    kids = [n for n in nodes if n["parent"] == node["line"]]
    t = _template(root, "expand")
    values = {"doc.name": doc,
              "doc": "== CONCEPT DOC `%s` (with line numbers) ==\n%s" % (doc, compiler.numbered(text)),
              "concept": "== EXPAND THIS CONCEPT: line %d, `%s` ==\nIts children now: %s\n\nIts code:\n\n%s" % (
                  node["line"], node["text"], ", ".join(n["text"] for n in kids) or "(none)",
                  _sources(code, g=graph.build(root, units)))}
    if dry:
        return {"prompt": compiler_prompts.render(t, values), "model": compiler_prompts.model(t, compiler.COMPILE_MODEL)}
    res, out = _run(root, t, compiler_prompts.render(t, values), EXPAND_SCHEMA, "children", doc)
    lines = text.replace("\r\n", "\n").split("\n")
    last = last_line(text, nodes, node)
    # the branch's last line, with as many lines above it as make it unique in the doc
    first = last
    while fixes._count(text, "\n".join(lines[first - 1:last])) > 1 and first > 1:
        first -= 1
    old = "\n".join(lines[first - 1:last])
    pad = " " * ((kids[0]["indent"] if kids else node["indent"] + _indent_unit(nodes)))
    new_lines = []
    for ch in res.get("children") or []:
        if isinstance(ch, dict) and _oneline(ch.get("text")):
            s = _oneline(ch["text"])
            new_lines.append(pad + s + (" >" if ch.get("more") and not s.endswith(">") else ""))
    proposed = [{"item": None, "title": "Expand %s" % node["name"], "why": res.get("why") or "",
                 "edits": [{"old": old, "new": old + "\n" + "\n".join(new_lines)}]}] if new_lines else []
    fs, rejected = fixes.check(text, proposed)
    return {"doc": doc, "created_at": paths.now(), "compiled_at": idx.get("built_at"),
            "base_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(), "fixes": fs, "rejected": rejected,
            "skipped": [], "cost_usd": out.get("total_cost_usd")}


def brief(root, doc, line):
    """The `{{concept}}` of a build prompt: the concept on (or above) doc line
    `line`, where it sits in the tree, and what building it will touch."""
    text = docs.read(root, doc)
    nodes = tree(text)
    node = find_node(nodes, line)
    try:
        idx = load_index(root, doc)
    except docs.DocError:
        idx = {"concepts": [], "symbols": []}
    by_key = match(nodes, idx["concepts"])
    syms = {s["id"]: s for s in idx["symbols"]}
    up = ancestors(nodes, node)
    raw = text.replace("\r\n", "\n").split("\n")
    block = [l[node["indent"]:] if l[:node["indent"]].strip() == "" else l.strip()
             for l in raw[node["line"] - 1:last_line(text, nodes, node)] if l.strip()]
    c = by_key.get(node["key"]) or {}
    out = ["Concept: %s   (concept doc `%s`, line %d)" % (" > ".join(n["name"] for n in up + [node]), doc, node["line"])]
    if node["note"]:
        out.append("Note: " + node["note"])
    out += ["", "As I wrote it, with its children:", "", "    " + "\n    ".join(block), ""]
    if c.get("status") and c["status"] != "ok":
        out.append("Last compile: %s%s" % (c["status"], (" — " + c["message"]) if c.get("message") else ""))
    if not idx["concepts"]:
        out.append("(the concept doc has no index yet: compile it to see where this fits in the code)")
        return "\n".join(out)
    out += ["", "Where it fits (code from aic's index):"]
    if up:
        p = up[-1]
        out.append("- parent %s (line %d): %s" % (p["text"], p["line"], _spans_text(
            (by_key.get(p["key"]) or {}).get("code") or [], syms)))
        for s in [n for n in nodes if n["parent"] == p["line"] and n["key"] != node["key"]]:
            out.append("- sibling %s (line %d): %s" % (s["text"], s["line"], _spans_text(
                (by_key.get(s["key"]) or {}).get("code") or [], syms)))
    target = node if c.get("code") else (up[-1] if up else None)
    if target:
        r = touch(root, doc, target["line"])
        out += ["", "What it will touch (%s):" % ("its own code" if target is node else
                                                   "it has no code yet, so its parent's")]
        files = {}
        for s in r["code"]:
            files.setdefault(s["file"], []).append((s["start"], s["end"]))
        out += ["- %s: %s" % (f, ", ".join("%d-%d" % x for x in sorted(spans))) for f, spans in files.items()] \
            or ["- code: (none)"]
        if r["shared"]:
            out.append("- shared with: " + ", ".join("%s (line %d)" % (s["key"], s["line"]) for s in r["shared"]))
        names = [s["symbol"] or s["file"] for s in r["tests"]]
        out.append("- tests: " + (", ".join(names[:8]) + (" +%d more" % (len(names) - 8)
                                                                      if len(names) > 8 else "") or "(none)"))
    return "\n".join(out)


def new_doc(root, doc, dry=False):
    """The first concept doc, written by aic from the code; from then on the
    human owns it. Never replaces a doc, also one made during the model call."""
    p = docs.path(root, doc, ".aic")
    if os.path.exists(p):
        raise docs.DocError("%s exists: it is yours now (compile it, or delete it to start over)"
                            % os.path.relpath(p, root))
    every = scan(root)
    _say_foreign()
    units = [u for u in every.values() if not u["test"]]
    t = _template(root, "outline")
    values = {"doc.name": doc, "code": "== THE APP'S CODE (%d units; tests left out) ==\n\n%s" % (
        len(units), _sources(units, g=graph.build(root, every), hide={i for i, u in every.items() if u["test"]}))}
    if dry:
        return {"prompt": compiler_prompts.render(t, values), "model": compiler_prompts.model(t, compiler.COMPILE_MODEL)}
    res, _ = _run(root, t, compiler_prompts.render(t, values), OUTLINE_SCHEMA, "concept tree", doc)
    body = (res.get("tree") or "").replace("\r\n", "\n").strip("\n")
    if not body.strip():
        raise compiler.CompilerError("the model returned an empty concept tree")
    bad = prompts.hidden(body)
    if bad:
        raise compiler.CompilerError("the concept tree has invisible characters (%s); not written" % " ".join(bad))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    # written in full to a temp file first, then linked into place (fails if it exists): a failed
    # write never leaves an empty doc behind
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(p), prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(body + "\n")
        os.chmod(tmp, 0o644)
        if docs.path(root, doc, ".aic") != p:
            raise FileExistsError  # a <doc>.md, made meanwhile, has the name
        os.link(tmp, p)
    except FileExistsError:
        raise docs.DocError("doc %s was created while the model worked: it is yours, so it was left as it is"
                            % doc)
    finally:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
    return p


