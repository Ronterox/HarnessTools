"""Concept programming: one doc holds the whole app as a tree of concepts, and
aic keeps an index from every concept to the code that implements it.

The doc is the human's: `.aic/docs/<name>.aic` (the extension makes it a
concept doc; docs.py). The index is aic's:
`.aic/concepts/<name>.index.json`, rebuilt from the whole codebase on every
compile of the doc. See DESIGN.md "Concept programming" and PROTOCOL.md
"Concepts".
"""
import contextlib
import difflib
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time

from . import anchors, compiler, compiler_prompts, docs, fixes, graph, markup, paths, prompts, readers, style, \
    userstate

DEFAULT_DOC = "app"
SKIP_DIRS = {"__pycache__", "node_modules", "venv", "env", "instance", "build", "dist"}
MAX_FILE_BYTES = 200000
MAX_CODE_CHARS = 150000
TIMEOUT = 1200
JUDGED_FORMAT = 2  # (an index whose ok_hash/judged are trusted as written: see _merge)
MAX_GONE = 200  # deleted units an index remembers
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
    parent, parent_key, path, key, hash, children, note_lines}]. Indentation is the only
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
                owner["note_lines"].append(i)
            continue
        while stack and stack[-1][0] >= indent:
            stack.pop()
        parent = stack[-1][1] if stack else None
        m = NAME.match(s)
        name = m.group(1) if m else s
        name = name if name.startswith("{") else (name.rstrip(":,;.") or name)
        node = {"line": i, "depth": len(stack), "indent": indent, "text": s, "note": "", "note_lines": [], "name": name,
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
    kids = {}
    for c in nodes:
        kids.setdefault(c["parent"], []).append(c["key"])
    for n in nodes:
        n["children"] = list(kids.get(n["line"], ()))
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


def ancestors(nodes, node, by_line=None):
    """node's ancestors, the root first. `by_line`: {line: node} of `nodes`, when the caller has it (a loop)."""
    by_line = {n["line"]: n for n in nodes} if by_line is None else by_line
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


def fields(nodes, node):
    """node's `{ fields }` children, and theirs: the shape that is part of its text, not concepts of their own."""
    out, lines = [], {node["line"]}
    for n in nodes:
        if n["parent"] in lines and n["name"].startswith("{"):
            out.append(n)
            lines.add(n["line"])
    return out


def _all_fields(nodes, by_line=None):
    """{line: fields(nodes, that node)} of every node at once (one pass, instead of one pass per node)."""
    by_line = {n["line"]: n for n in nodes} if by_line is None else by_line
    out = {n["line"]: [] for n in nodes}
    for n in nodes:  # (in order: each list is in the order fields() gives)
        if n["name"].startswith("{"):
            p = n["parent"]
            while p in out:  # (a field of its parent, and of the owners of a parent that is a field itself)
                out[p].append(n)
                if not by_line[p]["name"].startswith("{"):
                    break
                p = by_line[p]["parent"]
    return out


_RAW = [(None, None)]  # (the text own_block last split, its lines): a doc is split once, not once per concept


def _raw_lines(text):
    t, lines = _RAW[0]
    if t is not text:
        lines = text.replace("\r\n", "\n").split("\n")
        _RAW[0] = (text, lines)  # (one assignment: a thread never sees one text's lines with another)
    return lines


def own_block(text, nodes, node, flds=None):
    """A concept's own text as written, indented from its line: its line, its `//` lines and its
    `{ fields }` children (fields()), not its other children (concepts of their own). `flds`: fields(nodes,
    node), when the caller has it (_all_fields)."""
    raw = _raw_lines(text)
    nums = sorted(sum(([n["line"]] + n["note_lines"] for n in [node] + (fields(nodes, node) if flds is None
                                                                         else flds)), []))
    return [raw[i - 1][node["indent"]:] if raw[i - 1][:node["indent"]].strip() == "" else raw[i - 1].strip()
            for i in nums]


def _own_hash(text, nodes, node, flds=None):
    """A hash of the concept's own text (own_block), spacing aside: what a judgement of it was about."""
    return _hash("\n".join(_norm(x) for x in own_block(text, nodes, node, flds)))


def _same(a, b):
    """Two blocks (lists of lines, or text) read the same, spacing aside."""
    lines = (lambda x: x.split("\n") if isinstance(x, str) else x)
    return [_norm(x) for x in lines(a)] == [_norm(x) for x in lines(b)]


# -- the code -----------------------------------------------------------------
def _is_test(rel):
    parts = rel.split(os.sep)
    base = parts[-1]
    return "tests" in parts[:-1] or "test" in parts[:-1] or base.startswith("test_") or base.endswith("_test.py") \
        or base == "conftest.py"


def _text(p, dirs=None):
    """A text file's content, or None: too big, binary, credential-like, unreadable. `dirs`: for
    anchors.sensitive, when many files are read at once."""
    try:
        if os.path.getsize(p) > MAX_FILE_BYTES or anchors.sensitive(p, dirs):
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


class Units(dict):
    """scan()'s answer, a dict, with `texts`: {rel: text} of the files it read (graph.build uses them instead of
    reading every file again)."""
    texts = None


def scan(root):
    """Every unit of code in the project, read fresh: files in the readers
    engine's languages (Python and extensionless scripts with a python or shell
    shebang, JS/TS, C, Go, shell, Rust, GDScript, Godot scenes, Java, C#, ...:
    readers.export) by their spans (_foreign_units), when the engine's venv is
    there (without it: one unit per file, and readers.notice says why); templates into their pieces (markup.split,
    _markup_units); every other text file as one unit. Binaries, credential-like files and the root `start` file
    (run_file) are skipped (see _files for which files). -> {id: {id, file, symbol, kind, start, end, hash, src, test}}
    (a unit from the engine also has `foreign`: its facts, for graph.link). The dict is a Units: `texts` too."""
    texts, rels, dirs = {}, _files(root), {}
    for rel in rels:
        text = _text(os.path.join(root, rel), dirs)
        if text is not None and not run_file(rel, text):
            texts[rel] = text
    other = readers.export(root, texts, rels)
    if readers.HINTS:  # (compile --doc, concepts, graph: once a project has a generic language or framework)
        readers.say_hints(root, texts, rels)
    units = Units()
    units.texts = texts
    for rel, text in texts.items():
        got = (_foreign_units(rel, text, other.get(rel)) or _markup_units(rel, text)) or \
            [_unit(rel, None, "file", 1, max(1, text.count("\n") + (not text.endswith("\n"))), text)]
        test = _is_test(rel) or any((r.get("entry") or {}).get("kind") == "test" for r in other.get(rel) or ())
        for u in got:
            u["test"] = test
            units[u["id"]] = u
        whole = [r for r in other.get(rel) or () if r.get("whole") and r.get("id") == rel]
        if whole and units.get(rel, {}).get("kind") == "file" and "foreign" not in units[rel]:
            units[rel]["foreign"] = whole[0]  # (a file the engine leaves whole, with an extension's facts)
    return units


def _markup_units(rel, text):
    """A template's units (markup.split): its pieces (`templates/x.html:nav`) and the rest as the file's own
    unit (`templates/x.html`), each with its pieces' real lines. None: not a template, or no piece in it."""
    parts = markup.split(rel, text)
    if not parts:
        return None
    lines = text.split("\n")
    out = []
    for p in parts:
        pieces = [(a, b, "\n".join(lines[a - 1:b])) for a, b in p["pieces"]]
        u = _unit(rel, p["symbol"], p["kind"], *pieces[0])
        if len(pieces) > 1:
            u["pieces"] = []
            _join(u, pieces)
        out.append(u)
    return out


def _foreign_units(rel, text, recs):
    """A file's units from the readers engine's function records:
    one per symbol, its pieces with their real lines (file-level code:
    `<module>`; in a language of the readers engine, symbol "": the file's own
    unit, id `file`, as a template's rest; a `whole` record has no pieces: the
    file stays one unit). None: no records."""
    if not recs:
        return None
    lines = text.split("\n")
    out = {}
    for r in sorted(recs, key=lambda r: (r["pieces"] or [[0]])[0]):
        ps = [p for p in r["pieces"] if isinstance(p, list) and len(p) == 2 and 1 <= p[0] <= p[1] <= len(lines)]
        sym = r.get("symbol")
        own = sym == "" and r.get("id") == rel
        if not ps or not (sym or own):
            continue
        pieces = [(a, b, "\n".join(lines[a - 1:b])) for a, b in ps]
        u = _unit(rel, sym or None, "file" if own else r.get("kind") or ("module" if sym == "<module>" else "def"),
                  pieces[0][0], pieces[0][1], pieces[0][2])  # (kind: Python's def, class, name, main, module)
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
    if readers.refusal:  # (Python left one unit per file would re-ask, and re-map, every Python unit)
        raise compiler.CompilerError(readers.refusal)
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
    same_reader = prev.get("graph_version") == graph.signature(root)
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
            "ask_units": ask_units, "gone": set(ps) - set(units), "prompt": None, "prev": prev,
            "t": _template(root, "concepts"), "graph": g, "ghash": gh, "graph_version": graph.signature(root)}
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
            paths.write_text(marker, "%d %s" % (os.getpid(), _started(os.getpid())))
            last = _compile_once(root, doc)
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(marker)
            os.close(fd)
        if not os.path.exists(again):
            return last


def turn_path(root, doc):
    """`.aic/concepts/turn.<doc>.json`: a worker's turn ended and `doc` is to compile for it (after_turn); the
    compile pass that runs next takes it."""
    return os.path.join(cdir(root), "turn.%s.json" % docs.check_name(doc))


def indexed_docs(root):
    """The concept docs that have an index (compiled at least once): the ones a turn end recompiles."""
    return [d["name"] for d in docs.listing(root) if d.get("concepts") and os.path.isfile(index_path(root, d["name"]))]


def _pending_keys(text, nodes, idx):
    """The concepts of `text` still to build against index `idx`: pending ones (_pending) and new ones."""
    by_key = match(nodes, (idx or {}).get("concepts") or [])
    by_line = {n["line"]: n for n in nodes}
    return [n["key"] for n in nodes if _shape(nodes, n, by_line) is n
            and (n["key"] not in by_key or _pending(text, nodes, by_key, n))]


def after_turn(root, doc, sid=None):
    """Compile `doc` because a worker's turn ended with files changed (watch.py). What was pending before goes
    along (turn_path), so the pass that runs next can say in its diagnostics' `turn` what the turn built, from
    the index, with no second call. Queued like any compile while one runs. -> compile()'s result."""
    text = docs.read(root, doc)
    nodes = tree(text)
    paths.write_json(turn_path(root, doc), {"session_id": sid, "at": paths.now(),
                                            "pending": _pending_keys(text, nodes, paths.read_json(index_path(root, doc)))})
    return compile(root, doc)


def _take_turn(root, doc):
    p = turn_path(root, doc)
    t = paths.read_json(p)
    with contextlib.suppress(FileNotFoundError):
        os.unlink(p)
    return t if isinstance(t, dict) and isinstance(t.get("pending"), list) else None


def _started(pid):
    """A process's start time (/proc stat field 22), so a pid reused by another process is not taken for it."""
    st = paths.proc_stat(pid)
    return st[19] if st and len(st) > 19 else ""


def marker_alive(path):
    """Does compile marker `path` ("PID STARTTIME") name a live compile? Never takes the compile lock (a probe
    holding it for a moment could make a compile starting then leave its queued pass to nobody)."""
    parts = paths.read_text(path).split()
    if not parts or not paths.pid_alive(parts[0]):
        return False
    return len(parts) < 2 or not parts[1] or _started(int(parts[0])) == parts[1]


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


def _say_readers():
    """One line on stderr, once per command, when code files stayed one unit each (or a reader extension
    failed)."""
    readers.say()


def _compile_once(root, doc):
    t0 = time.time()
    turn = _take_turn(root, doc)
    p = _plan(root, doc)
    _say_readers()
    files = {}
    for u in p["ask_units"]:
        files[u["file"]] = files.get(u["file"], 0) + 1
    res, out = ({}, {}) if p["prompt"] is None else _run(
        root, p["t"], p["prompt"], CONCEPTS_SCHEMA, "concept map", doc,
        usage_extra={"concepts": len(p["ask_nodes"]), "units": len(p["ask_units"]), "files": files})
    idx = _merge(p, res)
    idx.update(doc=doc, doc_sha=_hash(p["text"]), built_at=paths.now(), calls=0 if p["prompt"] is None else 1,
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
    if turn:  # (after a worker's turn: what it built, pending before vs now)
        now = set(_pending_keys(p["text"], p["nodes"], idx))
        keys = {n["key"] for n in p["nodes"]}
        diag["turn"] = {"session_id": turn.get("session_id"), "at": turn.get("at"), "pending": len(now),
                        "built": len([k for k in turn["pending"] if k in keys and k not in now])}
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
    # {concept line: the answered symbols that name it, in their order} (a symbol's `concepts` not a list: looked
    # for in it per concept, as `in` does)
    by_concept = {} if all(isinstance(s.get("concepts") or [], list) for s in got_s.values()) else None
    for i, s in got_s.items() if by_concept is not None else ():
        for x in s.get("concepts") or []:
            try:
                hit = by_concept.setdefault(x, [])
            except TypeError:  # (not hashable: never a line)
                continue
            if not hit or hit[-1] != i:
                hit.append(i)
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
        if by_concept is not None:
            for i in by_concept.get(n["line"], ()):  # (append: `code` is the model's, a list or not)
                code.append(i)
        else:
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
    # what the code matched: a concept judged ok now (answered), or not asked and last judged ok with the own
    # text it has now (`ok_hash`), its `{ fields }` too, remembers its text; else it keeps the text it last
    # compiled ok with. A hash given back after MAX_TRIES unanswered asks is no judgement. An index from before
    # `ok_hash`: with `ok_text`, judged at that text; without (the committed format), an ok entry with no
    # unanswered asks whose concept is unchanged since (its hash is the one computed now) was judged as it is.
    # An index written by the version that had no JUDGED_FORMAT stamp lost exactly those (ok_hash None, no
    # ok_text): they are healed by the same rule, with no call. A concept the committed format had given up on
    # (asked MAX_TRIES times unanswered: it kept its hash, tries back to 0) can't be told from a judged one there,
    # so after the upgrade it counts as checked too.
    stamped = (p.get("prev") or {}).get("judged_format") == JUDGED_FORMAT

    def head_judged(old, n):
        return old.get("status", "ok") == "ok" and not old.get("tries") and old.get("hash") is not None \
            and old.get("hash") == n["hash"]
    flds = _all_fields(nodes, by_line)
    for n, c in zip(nodes, concepts):
        old, own = old_of.get(n["key"]) or {}, _own_hash(p["text"], nodes, n, flds[n["line"]])
        if n["key"] in got_c:
            c["ok_hash"] = own if c["status"] == "ok" else None
        elif "ok_hash" in old and not (not stamped and old["ok_hash"] is None and old.get("ok_text") is None
                                       and head_judged(old, n)):
            c["ok_hash"] = old["ok_hash"]
        elif isinstance(old.get("ok_text"), str) and old.get("hash") and old.get("status", "ok") == "ok" \
                and not old.get("tries"):  # (an index from before ok_hash: what its ok_text says was judged)
            c["ok_hash"] = _hash("\n".join(_norm(x) for x in old["ok_text"].split("\n")))
        elif old.get("ok_text") is None and head_judged(old, n):  # (the committed format, or the repair above)
            c["ok_hash"] = own
        else:
            c["ok_hash"] = None
        c["judged"] = c["ok_hash"] is not None and c["ok_hash"] == own
    sure = {c["key"] for n, c in zip(nodes, concepts) if c["status"] == "ok" and c["hash"] is not None
            and (n["key"] in got_c or (n["key"] not in asked_c and c["judged"]))}
    for n, c in zip(nodes, concepts):
        ok = all(x["key"] in sure for x in [n] + flds[n["line"]])
        c["ok_text"] = "\n".join(own_block(p["text"], nodes, n, flds[n["line"]])) if ok else \
            (old_of.get(n["key"]) or {}).get("ok_text")
    symbols = []
    for i in sorted(units):
        u, s, old = units[i], got_s.get(i), ps.get(i) or {}
        e = span(u)
        tries = (old.get("tries") or 0) + 1 if i in asked_s and not s else 0
        e.update(kind=u["kind"], test=u["test"], what=_oneline((s or old).get("what")), tries=tries,
                 hash=None if 0 < tries < MAX_TRIES else u["hash"], graph=(p.get("ghash") or {}).get(i))
        symbols.append(e)
    # units that are gone, with the concepts that had them: a review of the turn that deleted them asks (review.py)
    gone = {i: ks for i, ks in ((p.get("prev") or {}).get("gone") or {}).items() if i not in units}
    for i in sorted(p["gone"]):
        gone[i] = [n["key"] for n in nodes if i in ((old_of.get(n["key"]) or {}).get("code") or [])]
    return {"summary": _oneline(res.get("summary")), "concepts": concepts, "symbols": symbols,
            "removed": _removed(p, concepts), "gone": dict(list(gone.items())[-MAX_GONE:]), "graph_version": p.get("graph_version"),
            "judged_format": JUDGED_FORMAT}


def _removed(p, concepts):
    """Concepts the human deleted from the doc whose code is still there: in the last index with code,
    matched by no concept now (a rename or a move too), and code no concept covers now. Kept from compile
    to compile until their code is gone or covered again, or they are back in the doc."""
    units, prev = p["units"], p.get("prev") or {}
    covered = {i for c in concepts for i in c["code"]}
    matched = {e["key"] for e in p["old"].values()}
    was = [e for e in prev.get("removed") or [] if isinstance(e, dict) and isinstance(e.get("key"), str)]
    # back in the doc: a concept now has its key, or its parent and text
    keys, texts = {n["key"] for n in p["nodes"]}, {(n["parent_key"], _norm(n["text"])) for n in p["nodes"]}
    back = {e["key"] for e in was if e["key"] in keys or (e.get("parent_key"), _norm(e.get("text"))) in texts}
    gone = [e for e in prev.get("concepts") or [] if isinstance(e, dict) and isinstance(e.get("key"), str)
            and e["key"] not in matched]
    out = {}
    for e in [e for e in was if e["key"] not in back] + gone:
        code = [i for i in e.get("code") or [] if i in units and not units[i]["test"] and i not in covered]
        if code:
            out[e["key"]] = {k: e.get(k) for k in ("key", "parent_key", "text", "note", "line")}
            out[e["key"]]["code"] = code
    return list(out.values())


def _uniq(xs):
    """xs without repeats, in order."""
    out, seen = [], set()
    for x in xs:
        try:
            if x in seen:
                continue
            seen.add(x)
        except TypeError:  # (not hashable: looked for in the list)
            if x in out:
                continue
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
        elif not judged(c):
            out.append(_item("mismatch", "info", c, "not checked: the model has not judged this line as it is "
                                                    "(asked again when it or its code changes)"))
    covered = {i for c in idx["concepts"] for i in c["code"]}
    for s in idx["symbols"]:
        if not s["test"] and s["id"] not in covered:
            out.append({"kind": "unspecified", "severity": "warning", "file": s["file"], "line": s["start"],
                        "spec_line": None, "message": "no concept covers %s: %s" % (s["id"], s["what"] or "?")})
    return out


def judged(c):
    """Was index entry `c` (status ok) judged ok as it is? Not when the model never answered for its text and
    place (`judged`: its `ok_hash` is its hash; an entry from before them counts as judged)."""
    return c.get("judged", True) is not False


def _item(kind, sev, c, msg):
    return {"kind": kind, "severity": sev, "file": "doc", "line": c["line"], "spec_line": c["line"], "message": msg}


# -- reading the index against the doc as it is now ----------------------------
def _current(root, doc, text=None):
    """(nodes, index entries by current key, units by id, index) for the doc as saved now (`text`: a list to
    which the doc's text is added, for a caller that needs it too)."""
    idx = load_index(root, doc)
    t = docs.read(root, doc)
    if text is not None:
        text.append(t)
    nodes = tree(t)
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
        return set(x.get("data", []) + [d for d in x.get("uses", []) if not graph.is_template(d)]) | (
            {i} if (units.get(i) or {}).get("kind") == "name" else set())  # (a layout used: under templates)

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
    templates, todo = [], [(t, i) for i in mine for t in U[i].get("refs", []) + U[i].get("uses", []) if ":" not in t]
    while todo:  # (files referred to, and the layouts templates use; never their pieces)
        t, by = todo.pop(0)
        if t in U and all(x["id"] != t for x in templates):
            templates.append({"id": t, "by": by})
            todo += [(x, t) for x in U[t].get("refs", []) + U[t].get("uses", []) if ":" not in x]
    return {
        "callers": [{"id": c, "calls": v, "concepts": owners.get(c, []),
                     "guessed": [i for i in v if i in U[c].get("guessed", [])]} for c, v in sorted(callers.items())],
        "entries": [{"id": e, "kind": U[e]["entry"]["kind"], "label": U[e]["entry"]["label"], "hops": d}
                    for e, d in sorted(entries.items(), key=lambda x: (x[1], x[0]))],
        "codes": [{"code": c, "unit": i, "abort": c in U[i].get("aborts", []),
                   "handled_by": U[i].get("handled_by", []) if c in U[i].get("aborts", []) else []}
                  for i in mine for c in U[i].get("codes", [])],
        "error_calls": [{"from": i, "to": t} for i in mine for t in U[i].get("error_calls", [])],
        "data": data, "templates": templates,
        # (a reader extension's own kinds, `@fact.<name>`: shown as they are)
        "facts": [{"unit": i, "kind": k, "values": vs} for i in mine for k, vs in sorted(U[i].get("facts", {}).items())]}


def touch(root, doc, query, units=None, g=None, current=None):
    """What changing one concept touches: its code (with its children's), the
    other concepts that share that code, and the tests that reach it (from the
    code graph, nearest first, each with its `hops`); then, from the code graph
    (_reach), who calls it, what reaches it and what it shares as data.
    units, g: scan() and its graph, when the caller has them already; current: _current()'s, likewise."""
    nodes, by_key, syms, _ = current or _current(root, doc)
    node = find_node(nodes, query)
    sub = subtree(nodes, node)
    keys = {n["key"] for n in sub}
    code = _uniq(i for n in sub for i in (by_key.get(n["key"]) or {}).get("code") or [] if i in syms)
    up = {n["key"] for n in ancestors(nodes, node)}
    shared, code_set = [], set(code)
    for n in nodes:
        c = by_key.get(n["key"])
        if n["key"] in keys or n["key"] in up or not c:
            continue
        both = [i for i in c["code"] if i in code_set]
        if both:
            shared.append({"line": n["line"], "key": n["key"], "text": n["text"], "code": both})
    if units is None:
        units = scan(root)
        _say_readers()
    g = g or graph.build(root, units)
    near = graph.tests_reaching(g, code)
    tests = [dict(syms[t] if t in syms else span(units[t]), hops=near[t])
             for t in sorted(near, key=lambda t: (near[t], t)) if t in syms or t in units]
    r = {"doc": doc, "concept": {"line": node["line"], "key": node["key"], "text": node["text"], "note": node["note"],
                                 "status": (by_key.get(node["key"]) or {}).get("status", "not indexed")},
         "code": [dict(syms[i]) for i in code], "shared": shared, "tests": tests}
    r.update(_through(g, units, code, near))
    r.update(_reach(g, units, nodes, by_key, code, keys))
    return r


def _through(g, units, ids, near=None):
    """{layout_tests: [span + hops], nearest first, through: [[verb, template]]}: the tests that reach `ids`
    only through a page that extends or imports their template (graph.tests_through_layouts). Shown as one
    line (_through_line) in touch, hover and build, listed by `aic tests`. `near`: graph.tests_reaching(g, ids),
    when the caller has it."""
    near, via = graph.tests_through_layouts(g, ids, near)
    return {"layout_tests": [dict(span(units[t]), hops=near[t]) for t in sorted(near, key=lambda t: (near[t], t))
                             if t in units], "through": [list(v) for v in via]}


def _through_line(r, own=True):
    """`none of its own; 18 reach it through pages that extend templates/base.html` ('' when none do).
    own: whether it has tests of its own (then `+18 reach it …`)."""
    n = len(r.get("layout_tests") or ())
    if not n:
        return ""
    return "%s%d reach%s it through pages that %s" % ("+" if own else "none of its own; ", n, "es" if n == 1 else "",
                                                       _through_how(r))


def _through_how(r):
    """`extend templates/base.html` (or `… or import templates/macros.html`)."""
    verbs = {}
    for verb, f in r.get("through") or ():
        verbs.setdefault(verb, []).append(f)
    return " or ".join("%s %s" % (v, ", ".join(fs)) for v, fs in sorted(verbs.items()))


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
    nested function is its enclosing unit's; decorators are their unit's; a template's piece, not the file's own
    unit, on the one line they share when no line is left to the file, markup.py). None: no unit there."""
    best = None
    for u in units.values():
        if u["file"] == rel:
            for a, b, _ in u["pieces"]:
                k = (u.get("symbol") is None and u.get("kind") == "file", b - a)
                if a <= line <= b and (best is None or k < best[0]):
                    best = (k, u["id"])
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
    _say_readers()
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


def graph_view(root, unit=None, concept=None, doc=None, what=None, why=False):
    """`aic graph`: the project's code graph (no model), or one unit's facts (`unit`: a code target,
    code_target), or the facts of a concept's code (its own and its children's), or `what`: either,
    the concept first (target). -> {entries, units: {id: facts}} [+ concept: {line, key, text}, doc]
    [+ note] [+ why: {id: [{fact, by, at}]}, with `why`: which reader made each fact (readers.why); a file
    named whole is all its units]"""
    units = scan(root)
    g = graph.build(root, units)
    _say_readers()
    q = what or unit or concept
    if not q:
        r = dict(g, graph=g)
        if why:
            r["why"] = {i: readers.why(units, i) for i in g["units"]}
        return r
    t = target(root, doc, q, units, concept=not unit, code=not concept)
    rel = project_file(root, q) if why and t["kind"] == "code" and t["ids"] == [q] else None
    if rel:  # (a split file's own unit has the file's name: --why is about the file)
        t["ids"] = [u["id"] for u in sorted((u for u in units.values() if u["file"] == rel), key=lambda u: u["start"])]
    r = {"entries": g["entries"], "units": {i: g["units"][i] for i in t["ids"] if i in g["units"]}, "graph": g}
    if why:
        r["why"] = {i: readers.why(units, i) for i in r["units"]}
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
    _say_readers()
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
    r.update(_through(g, units, ids, near))
    return r


def tests_text(r, st=style.PLAIN):
    """The tests reaching it, nearest first; then, under their own heading, those that reach it only through
    pages that extend or import its template (_through)."""
    what = _ref(r["concept"]["line"], r["concept"]["key"], st) if "concept" in r else st.auto(r["label"])
    rows, lay = r.get("reaches", r.get("tests")) or [], r.get("layout_tests") or []

    def row(s):
        return "%s  %s" % (_span(s, st).rstrip(), st.aside(_hops(s["hops"])))
    if not rows and not lay:
        return ("%s %s" % (what, st("dim", "reaches no app code"))) if "reaches" in r else \
            "%s %s" % (st("dim", "no test reaches"), what)
    if "reaches" in r:
        return "\n".join(["%s %s" % (what, st("head", "reaches:"))] + [row(s) for s in rows])
    out = ["%s %s" % (st("head", "tests reaching"), what)] + [row(s) for s in rows] if rows else \
        ["%s %s" % (st("dim", "no test of its own reaches"), what)]
    if lay:
        out.append(st("head", "%d through pages that %s:" % (len(lay), _through_how(r))))
        out += [row(s) for s in lay]
    return "\n".join(out)


def hover(root, doc, query):
    """`aic hover`: a concept at a glance: itself (status, note, its diagnostics' messages), then
    touch and the graph of its code (r_touch, r_graph: for touch_text and graph.view_text; none
    when it has no code yet)."""
    units = scan(root)
    _say_readers()
    g = graph.build(root, units)
    doc = doc or default_doc(root)
    read = []
    current = _current(root, doc, read)  # (read once: touch's, and this one's)
    r = touch(root, doc, query, units, g, current)
    nodes, by_key, _, _ = current
    e = by_key.get(r["concept"]["key"])
    d = paths.read_json(docs.diag_path(cdir(root), doc)) or {}
    msgs = [it["message"] for it in d.get("items") or [] if isinstance(it, dict) and e and it.get("file") == "doc"
            and it.get("line") == e.get("line") and it.get("message")]
    c = r["concept"]
    comment = " ".join(x for x in (c["text"].partition("//")[2].strip(), c["note"]) if x)
    # pending build (and when a build sent it as it is now): its own, or its owner's for a `{ fields }` line
    text = read[0]
    n = _shape(nodes, find_node(nodes, c["key"]))
    pending = ""
    if _pending(text, nodes, by_key, n):
        at = _sent_at(_sent(root, doc), n["key"], own_block(text, nodes, n))
        pending = "pending build" + (", sent %s" % _clock(at) if at else "")
    if e and c.get("status") == "ok" and not judged(e):
        c = dict(c, status="not checked")
    out = {"doc": doc, "concept": dict(c, comment=comment, messages=msgs, pending=pending), "touch": None,
           "graph": None}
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
    out += [l for l in (c.get("pending") and st("warning", c["pending"]), st.prose(c["comment"]),
                        *(st.prose(m) for m in c["messages"])) if l]
    for part in hover_parts(h, st):
        if part:
            out += ["", part]
    return "\n".join(out)


def _span(s, st):
    """`file:start-end  symbol`: the file orange, the lines cyan, the symbol bold."""
    return ("  %s%s  %s" % (st.path(s["file"]), st("cyan", ":%d-%d" % (s["start"], s["end"])), st("bold", s["symbol"] or "")))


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
    lay = _through_line(r, bool(r["tests"]))
    lines += [_span(s, st) for s in r["tests"]] + (["  " + st.aside(lay)] if lay else []) or \
        ["  " + st.aside("(none)")]
    lines += _reach_lines(r, st)
    return "\n".join(l.rstrip() for l in lines)


def _tops(shared, st=style.PLAIN):
    """`Ln key` of each concept whose ancestors are not in the list too, with how many of its descendants are."""
    keys = [s["key"] for s in shared]
    have, under = set(keys), {}  # under: {key: how many of keys start with key + "/"}
    for k in keys:
        for i, ch in enumerate(k):
            if ch == "/":
                under[k[:i]] = under.get(k[:i], 0) + 1
    return ["%s%s" % (_ref(s["line"], s["key"], st), "".join(st.aside(" (+%d under it)" % n) for n in [
        under.get(s["key"], 0)] if n)) for s in shared
            if not any(ch == "/" and s["key"][:i] in have for i, ch in enumerate(s["key"]))]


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
    if r.get("facts"):
        out.append(st("head", "facts:"))
        out += ["  %s %s  %s" % (st("cyan", f["kind"] + ":"), st.unit(f["unit"]), ", ".join(st.auto(v) for v in f["values"]))
                for f in r["facts"]]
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
    _say_readers()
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
        lines.append("%s %s — %s" % (st("head", "%d." % k), _ref(m["line"], m["key"], st), st.prose(m["why"])))
        lines.append(("     " + (", ".join(_span(s, st)[2:].replace("  ", " ").rstrip() for s in m["code"])
                                 or st.aside("(no code yet)"))).rstrip())
    return "\n".join(lines) or st("dim", "no matching concept")


def _indent_unit(nodes):
    by_line = {n["line"]: n for n in nodes}
    steps = [c["indent"] - by_line[c["parent"]]["indent"] for c in nodes if c["parent"] in by_line]
    return min([s for s in steps if s > 0] or [4])


def expand_cache_path(root, doc):
    """The last expand proposal per concept, with the key it holds for: in the user's state dir, outside the
    project (userstate: expand/<doc>.json), so a file written in the project cannot feed a proposal."""
    return userstate.path(root, "expand", "%s.json" % docs.check_name(doc))


def _cached(cache, key, k):
    """A cache entry for concept `key` that holds for expand key `k` and has the shape of an answer, else None."""
    hit = cache.get(key) if isinstance(cache, dict) else None
    if not (isinstance(hit, dict) and hit.get("key") == k and isinstance(hit.get("res"), dict)):
        return None
    kids = hit["res"].get("children")
    if not (isinstance(kids, list) and all(isinstance(x, dict) and isinstance(x.get("text"), str) for x in kids)):
        return None
    return hit


def expand_key(node, kids, code, t):
    """What an expand proposal depends on: the concept's line, note and ancestors (the tree's hash), its children
    now, the content hashes of the code it maps to (as scan() has them now), and the template. Lines elsewhere
    in the doc do not count."""
    return _hash(json.dumps([node["hash"], [k["text"] for k in kids], sorted((u["id"], u["hash"]) for u in code),
                             t["source"], _hash(t["body"])]))


def expand(root, doc, query, dry=False, fresh=False):
    """Propose a concept's children, one level down, from its code. A proposal
    in the shape of `aic fix --doc` (fixes.<doc>.json): the human applies it.
    The model's answer is kept per concept (expand_cache_path) and reused, with
    no call, while expand_key() is the same; fresh: ask again anyway. The
    proposal's edit is made from the doc as it is now either way."""
    text = docs.read(root, doc)
    nodes = tree(text)
    node = find_node(nodes, query)
    idx = paths.read_json(index_path(root, doc))
    c = match(nodes, idx["concepts"]).get(node["key"]) if isinstance(idx, dict) else None
    if c is None:
        raise docs.DocError("%s is not in the index yet: save the doc (it compiles), then expand" % node["key"])
    if _norm(c.get("text")) != _norm(node["text"]) or _norm(c.get("note")) != _norm(node["note"]):
        raise docs.DocError("%s changed since the last compile: save the doc (it compiles), then expand" % node["key"])
    units = scan(root)
    _say_readers()
    code = [units[i] for i in c.get("code") or [] if i in units]
    if not code:
        raise docs.DocError("nothing to expand: %s has no code; build it first" % node["key"])
    kids = [n for n in nodes if n["parent"] == node["line"]]
    t = _template(root, "expand")
    key = expand_key(node, kids, code, t)
    hit = None if fresh or dry else _cached(userstate.read_json(expand_cache_path(root, doc)), node["key"], key)
    if hit:  # (the same checks as a fresh answer: _proposal)
        at = hit.get("at")
        return _proposal(doc, text, nodes, node, kids, hit["res"], idx, None,
                         at if isinstance(at, (int, float)) and 1e9 < at < 1e11 else paths.now())
    values = {"doc.name": doc,
              "doc": "== CONCEPT DOC `%s` (with line numbers) ==\n%s" % (doc, compiler.numbered(text)),
              "concept": "== EXPAND THIS CONCEPT: line %d, `%s` ==\nIts children now: %s\n\nIts code:\n\n%s" % (
                  node["line"], node["text"], ", ".join(n["text"] for n in kids) or "(none)",
                  _sources(code, g=graph.build(root, units)))}
    if dry:
        return {"prompt": compiler_prompts.render(t, values), "model": compiler_prompts.model(t, compiler.COMPILE_MODEL)}
    res, out = _run(root, t, compiler_prompts.render(t, values), EXPAND_SCHEMA, "children", doc)
    p = expand_cache_path(root, doc)
    try:
        cache = userstate.read_json(p)
        cache = cache if isinstance(cache, dict) else {}
        cache[node["key"]] = {"key": key, "at": paths.now(), "res": res}
        userstate.write_json(p, cache)
    except (OSError, ValueError) as e:  # (a cache: the proposal stands without it)
        se = style.Style(sys.stderr)
        sys.stderr.write("%s: expand cache not written: %s\n" % (se("warning", "aic"), se.auto(style.printable(str(e)))))
    return _proposal(doc, text, nodes, node, kids, res, idx, out.get("total_cost_usd"), None)


def _lead(raw):
    return raw[:len(raw) - len(raw.lstrip(" \t"))]


def _child_lead(text, nodes, node, kids):
    """The leading whitespace of a new child line, in the doc's own characters: its first child's, else the
    concept's plus the doc's own step (what a child line adds to its parent's, tabs or spaces), else 4 spaces."""
    raw = text.replace("\r\n", "\n").split("\n")
    if kids:
        return _lead(raw[kids[0]["line"] - 1])
    by_line = {n["line"]: n for n in nodes}
    step = None
    for n in nodes:
        p = by_line.get(n["parent"])
        if p:
            a, b = _lead(raw[p["line"] - 1]), _lead(raw[n["line"] - 1])
            if b.startswith(a) and len(b) > len(a):
                step = b[len(a):]
                break
    return _lead(raw[node["line"] - 1]) + (step or " " * _indent_unit(nodes))


def _proposal(doc, text, nodes, node, kids, res, idx, cost, cached_at):
    """An expand answer (`res`: {why, children}) as a fix proposal on `text`: one edit inserting the children
    after the concept's branch, whole lines only, as unique as it takes (lines above, else below). Children that
    would not read as children are dropped into `rejected`: a `//` line (a note of the concept), a `{ }` line
    (a field of it), a name it already has as a child or that is its own, a name given twice.
    cached_at: when the answer was given, when it comes from the cache."""
    lines = text.replace("\r\n", "\n").split("\n")
    last = last_line(text, nodes, node)

    def whole(a, b):  # lines a..b with their line breaks around them: only whole lines match, never part of one
        return ("\n" if a > 1 else "") + "\n".join(lines[a - 1:b]) + ("\n" if b < len(lines) else "")
    # the branch's last line, with as many lines above it (else below it) as make it unique in the doc
    first, end = last, last
    while fixes._count(text, whole(first, end)) > 1 and first > 1:
        first -= 1
    while fixes._count(text, whole(first, end)) > 1 and end < len(lines):
        end += 1
    old = whole(first, end)
    pad = _child_lead(text, nodes, node, kids)
    new_lines, rejected, names = [], [], {node["name"]} | {k["name"] for k in kids}
    for ch in res.get("children") or []:
        s = _oneline(ch.get("text")) if isinstance(ch, dict) and isinstance(ch.get("text"), str) else ""
        if not s:
            continue
        name = tree(s)[0]["name"] if tree(s) else s
        why = "it would be a note of the concept, not a child" if s.startswith("//") else \
            "it would be a field of the concept, not a child" if name.startswith("{") else \
            "the concept already has %s" % name if name in names else None
        if why:
            rejected.append({"title": s, "item": None, "reason": why})
            continue
        names.add(name)
        new_lines.append(pad + s + (" >" if ch.get("more") and not s.endswith(">") else ""))
    pre = "\n" if first > 1 else ""
    new = pre + "\n".join(lines[first - 1:last] + new_lines + lines[last:end]) + ("\n" if end < len(lines) else "")
    proposed = [{"item": None, "title": "Expand %s" % node["name"], "why": res.get("why") or "",
                 "edits": [{"old": old, "new": new}]}] if new_lines else []
    fs, bad = fixes.check(text, proposed)
    for e in (e for f in fs for e in f["edits"] if e["old"].startswith("\n")):  # (its lines start after that break)
        e["line"] += 1
    return {"doc": doc, "created_at": paths.now(), "compiled_at": idx.get("built_at"),
            "base_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(), "fixes": fs, "rejected": rejected + bad,
            "skipped": [], "cost_usd": cost, "concept": node["key"], "cached_at": cached_at}


# -- build: what the doc says and the code does not do yet ----------------------
# said once, in every build-type prompt ({{concept}}): what a change people can see needs
SCREENSHOTS = ("If a change alters what a page, screen or game scene looks like (templates, styles, front-end code, "
               "layouts, scenes, assets), run the app the way my `start` file does and take a screenshot of each "
               "changed one before and after; save "
               "them outside the tracked source and tell me where they are. If you can't (no browser tool, the app "
               "won't start), say so instead of skipping it. Leave no server running afterwards, and take no "
               "screenshots for changes with nothing to see.")


def sent_path(root, doc):
    """`.aic/concepts/<doc>.sent.json`: which concept texts a build sent, and when (the project's, not a worker's)."""
    return os.path.join(cdir(root), "%s.sent.json" % docs.check_name(doc))


def record_sent(root, doc, built):
    """A build was really sent: remember each concept's text ({key, text}) with the time."""
    p = sent_path(root, doc)
    with paths.locked(p):
        cs = _sent(root, doc)
        for b in built:
            cs[b["key"]] = {"text": b["text"], "at": paths.now()}
        paths.write_json(p, {"concepts": cs})


def _sent(root, doc):
    d = paths.read_json(sent_path(root, doc), {})
    cs = d.get("concepts") if isinstance(d, dict) else None
    return cs if isinstance(cs, dict) else {}


def _sent_at(sent, key, block):
    """When `block` (the concept's text now) was sent by a build; None: never this text."""
    e = sent.get(key)
    ok = isinstance(e, dict) and isinstance(e.get("text"), str) and isinstance(e.get("at"), (int, float)) \
        and 1e9 < e["at"] < 1e11  # (a finite time this century: a hostile file never breaks a render)
    return e["at"] if ok and _same(e["text"], block) else None


def _clock(at):
    """HH:MM, with the day when it is not today."""
    t = time.localtime(at)
    return time.strftime("%H:%M" if t[:3] == time.localtime()[:3] else "%b %d %H:%M", t)


STALE = "my concept doc changed since aic last compiled it, so where things are in the code may be out of date"


def ready(root, doc, text, ranged=False):
    """Refuse (PromptError) to build from an index that is not the doc's as saved (`text`): a compile of it is
    running, or the doc was saved after its last compile; ranged: a stale index is used, and said. -> (the
    index or None when there is none yet, stale)."""
    if marker_alive(os.path.join(cdir(root), "compiling.%s.pid" % doc)):
        raise prompts.PromptError("%s is compiling: wait for it to finish, then build" % doc)
    idx = paths.read_json(index_path(root, doc))
    if not isinstance(idx, dict):
        return None, False
    stale = idx.get("doc_sha") != _hash(text) if "doc_sha" in idx else \
        os.path.getmtime(docs.path(root, doc)) > (idx.get("built_at") or 0)  # (an index from before doc_sha)
    if stale and not ranged:
        raise prompts.PromptError("%s changed since its last compile: save it (or `aic compile --doc %s`) and "
                                  "build when that is done (or select the concepts to build)" % (doc, doc))
    return idx, stale


def _pending(text, nodes, by_key, node):
    """Is the concept still to build? Its line, `//` lines and `{ fields }` (own_block) are not what the code
    implements: to-build or mismatch (it or its fields), or _unchecked."""
    c = by_key.get(node["key"])
    if c is None:
        return False
    if any((by_key.get(x["key"]) or {}).get("status") in ("to-build", "mismatch")
           for x in [node] + fields(nodes, node)):
        return True
    return _unchecked(text, nodes, c, node)


def _unchecked(text, nodes, c, node):
    """Its text is not the one it last compiled ok with, or it never compiled ok and the compile asked about it
    without an answer (its `ok` is only the default then)."""
    if c.get("ok_text") is not None and not _same(c["ok_text"], own_block(text, nodes, node)):
        return True
    if "ok_hash" in c:  # (never judged ok as it is: a new line, or asks the model left unanswered)
        return c.get("status") == "ok" and c["ok_hash"] != _own_hash(text, nodes, node)
    return c.get("ok_text") is None and c.get("status") == "ok" and bool(c.get("tries"))


def _shape(nodes, node, by_line=None):
    """A `{ fields }` concept's owner (the concept whose text it is part of); else the concept itself.
    `by_line`: {line: node} of `nodes`, when the caller has it (a loop)."""
    by_line = {n["line"]: n for n in nodes} if by_line is None else by_line
    while node["name"].startswith("{") and node["parent"]:
        node = by_line[node["parent"]]
    return node


def _changed(c, block):
    """The concept's text from when the code last matched it to now, as -/+ lines; [] when the same."""
    if c.get("ok_text") is None or _same(c["ok_text"], block):
        return []
    return ["    %s %s" % (l[0], l[1:]) for l in difflib.unified_diff(c["ok_text"].split("\n"), block, lineterm="", n=0)
            if l[:1] in "-+" and not l.startswith(("---", "+++"))]


def _last(text, nodes, by_key, node):
    """`Last compile:` lines of a concept (none when ok), and of its `{ fields }` when they say more."""
    c = by_key.get(node["key"]) or {}
    out = []
    if c.get("status") and c["status"] != "ok":
        out.append("Last compile: %s%s" % (c["status"], (" — " + _oneline(c["message"])) if c.get("message") else ""))
    elif c.get("status") == "ok" and _unchecked(text, nodes, c, node):
        out.append("Last compile: not checked against this text yet")
    for f in fields(nodes, node):
        e = by_key.get(f["key"]) or {}
        if e.get("status") not in (None, "ok", c.get("status")):
            out.append("Last compile of %s: %s%s" % (f["text"], e["status"], (" — " + _oneline(e["message"]))
                                                       if e.get("message") else ""))
    return out


def _fit(nodes, by_key, syms, parent, skip):
    """Where concepts fit: their parent and its other children (not the keys in `skip`), with their code."""
    def code(n):
        return _spans_text((by_key.get(n["key"]) or {}).get("code") or [], syms)
    return ["- parent %s (line %d): %s" % (parent["text"], parent["line"], code(parent))] + [
        "- sibling %s (line %d): %s" % (s["text"], s["line"], code(s))
        for s in nodes if s["parent"] == parent["line"] and s["key"] not in skip]


def _touch(ctx, target):
    """touch() of a concept, once per build."""
    if ctx.get("units") is None:
        ctx["units"] = scan(ctx["root"])
        _say_readers()
        ctx["g"] = graph.build(ctx["root"], ctx["units"])
    done = ctx.setdefault("touched", {})
    if target["line"] not in done:
        done[target["line"]] = touch(ctx["root"], ctx["doc"], target["line"], ctx["units"], ctx["g"],
                                     (ctx["nodes"], ctx["by_key"], ctx["syms"], ctx["idx"]))
    return done[target["line"]]


def _scope(ctx, picked):
    """What a build of `picked` is about, as unit ids: `own` (their branches' code; for a concept with none yet,
    the code of its nearest ancestor that has some), `tests` (reaching it), `near` (what touch lists around it:
    callers, shared code and data, templates, other tests) and `files`: {file of those: every unit it has now},
    so a unit made later is known to be new. None: no code to go by. review.py judges a turn's edits by it."""
    if not ctx["idx"]["concepts"]:
        return None
    own, near = [], []
    for n in picked:
        r = _touch(ctx, n)
        mine = [s["id"] for s in r["code"]]
        if not mine:
            up = next((a for a in reversed(ancestors(ctx["nodes"], n))
                       if (ctx["by_key"].get(a["key"]) or {}).get("code")), None)
            if not up:
                continue
            r = _touch(ctx, up)
            mine = [i for i in ctx["by_key"][up["key"]]["code"] if i in ctx["syms"]]
        own += mine
        near += [s["id"] for k in ("code", "tests", "layout_tests") for s in r[k]] + [c["id"] for c in r["callers"]] \
            + [t["id"] for t in r["templates"]] + [i for d in r["data"] for i in [d["symbol"]] + [
                j for s in d["shared"] for j in s["units"]] if i in ctx["units"]]
    if not own:
        return None
    own = _uniq(own)
    tests = sorted(graph.tests_reaching(ctx["g"], own))
    near = [i for i in _uniq(near) if i not in set(own + tests)]
    files = {(ctx["units"].get(i) or ctx["syms"].get(i) or {}).get("file"): [] for i in own + tests + near}
    files.pop(None, None)
    for i, u in ctx["units"].items():
        if u["file"] in files:
            files[u["file"]].append(i)
    return {"keys": [n["key"] for n in picked], "own": own, "tests": tests, "near": near, "files": files}


def scope_line(ctx, scope, most=30):
    """{{scope}}: the scope by file and symbol, in one line; '' without one."""
    if not scope:
        return ""
    files = {}
    for i in scope["own"][:most]:
        u = ctx["syms"][i]
        files.setdefault(u["file"], []).append(u["symbol"])
    left = len(scope["own"]) - most
    return ("The scope of this: %s%s, their tests, and new code in those files. If the change needs something "
            "outside it, make it and say why in one line." % ("; ".join(
                f + (" (%s)" % ", ".join(x for x in ss if x) if any(ss) else "") for f, ss in files.items()),
                "; and %d more" % left if left > 0 else ""))


def _touches(ctx, target, skip=()):
    """What building on `target`'s code touches: that code (its own and its children's) by file, the
    concepts sharing it (but those in `skip`: built in the same message), and the tests reaching it."""
    r = _touch(ctx, target)
    files = {}
    for s in r["code"]:
        files.setdefault(s["file"], []).append((s["start"], s["end"]))
    out = ["- %s: %s" % (f, ", ".join("%d-%d" % x for x in sorted(spans))) for f, spans in files.items()] \
        or ["- code: (none)"]
    shared = [s for s in r["shared"] if s["key"] not in skip]
    if shared:
        out.append("- shared with: " + ", ".join("%s (line %d)" % (s["key"], s["line"]) for s in shared))
    names = [s["symbol"] or s["file"] for s in r["tests"]]
    lay = _through_line(r, bool(names))
    out.append("- tests: " + ((", ".join(names[:8]) + (" +%d more" % (len(names) - 8) if len(names) > 8 else "")
                               + ("; " + lay if names and lay else "")) or lay or "(none)"))
    return out


def _context(root, doc, idx, text, keep=False):
    """keep: the change must keep behaviour (optimize): differences between doc and code are not to be fixed."""
    nodes = tree(text)
    idx = idx or {"concepts": [], "symbols": []}
    return {"root": root, "doc": doc, "text": text, "nodes": nodes, "idx": idx, "sent": _sent(root, doc), "keep": keep,
            "by_key": match(nodes, idx.get("concepts") or []), "syms": {s["id"]: s for s in idx.get("symbols") or []}}


def _retry(ctx, node):
    """`(sent before, at HH:MM, still not built)` for a pending concept a build already sent as it is now."""
    at = _sent_at(ctx["sent"], node["key"], own_block(ctx["text"], ctx["nodes"], node)) \
        if _pending(ctx["text"], ctx["nodes"], ctx["by_key"], node) else None
    return "(sent before, at %s, still not built)" % _clock(at) if at else ""


KEEP = ("My doc and the code differ here (last compile: %s); this change must not fix that: keep its behaviour "
        "exactly as it is.")


def _judged(ctx, node, block):
    """A concept's -/+ lines since the code last matched it and its `Last compile:` lines; for a change that
    must keep behaviour (ctx keep: optimize), one line saying the difference stays instead."""
    c = ctx["by_key"].get(node["key"]) or {}
    if ctx["keep"]:
        if not _pending(ctx["text"], ctx["nodes"], ctx["by_key"], node):
            return []
        return [KEEP % (c.get("status") if c.get("status") not in (None, "ok") else "not checked against this text")]
    diff = _changed(c, block)
    return (["Changed since the code last matched it:"] + diff if diff else []) + \
        _last(ctx["text"], ctx["nodes"], ctx["by_key"], node)


def _with_children(text, nodes, node):
    """The concept's lines as written, with all its children, indented from its line."""
    raw = text.replace("\r\n", "\n").split("\n")
    return [l[node["indent"]:] if l[:node["indent"]].strip() == "" else l.strip()
            for l in raw[node["line"] - 1:last_line(text, nodes, node)] if l.strip()]


def _one(ctx, node):
    """One concept to build: where it sits in the tree, as written with all its children, and what building
    it will touch."""
    text, nodes, by_key = ctx["text"], ctx["nodes"], ctx["by_key"]
    up = ancestors(nodes, node)
    block = _with_children(text, nodes, node)
    c = by_key.get(node["key"]) or {}
    out = ["Concept: %s   (concept doc `%s`, line %d)" % (" > ".join(n["name"] for n in up + [node]), ctx["doc"],
                                                         node["line"])]
    out += [x for x in [_retry(ctx, node)] if x]
    if node["note"]:
        out.append("Note: " + node["note"])
    out += ["", "As I wrote it, with its children:", "", "    " + "\n    ".join(block), ""]
    out += _judged(ctx, node, own_block(text, nodes, node))
    if not ctx["idx"]["concepts"]:
        out.append("(the concept doc has no index yet: compile it to see where this fits in the code)")
        return "\n".join(out)
    out += ["", "Where it fits (code from aic's index):"]
    if up:
        out += _fit(nodes, by_key, ctx["syms"], up[-1], {node["key"]})
    target = node if c.get("code") else (up[-1] if up else None)
    if target:
        out += ["", "What it will touch (%s):" % ("its own code" if target is node else
                                                   "it has no code yet, so its parent's")]
        out += _touches(ctx, target)
    return "\n".join(out)


def _several(ctx, picked):
    """Several concepts to build, in order, grouped under their parent: what a group shares (where it fits,
    what its concepts with no code yet touch) is said once."""
    nodes, by_key = ctx["nodes"], ctx["by_key"]
    by_line = {n["line"]: n for n in nodes}
    groups = {}
    for n in picked:
        groups.setdefault(n["parent"], []).append(n)
    out = ["%d concepts, in this order (concept doc `%s`). Each is a separate change: make it where it fits, "
           "following the code around it, and finish it before the next one." % (len(picked), ctx["doc"])]
    if not ctx["idx"]["concepts"]:
        out.append("(the concept doc has no index yet: compile it to see where these fit in the code)")
    k = 0
    for parent, members in groups.items():
        said = {}  # a touch block -> the concept it was first said for (each said once per group)
        p = by_line.get(parent)
        out += ["", "== Under %s (line %d) ==" % (" > ".join(n["name"] for n in ancestors(nodes, p) + [p]), p["line"])
                if p else "== At the top of the doc =="]
        if p and ctx["idx"]["concepts"]:
            out += ["Where they fit (code from aic's index):"] + _fit(nodes, by_key, ctx["syms"], p,
                                                                      {n["key"] for n in members})
            if any(not (by_key.get(n["key"]) or {}).get("code") for n in members):
                out += ["What the ones with no code yet will touch (their parent's code):"] + _touches(ctx, p)
        for n in members:
            k += 1
            c = by_key.get(n["key"]) or {}
            retry = _retry(ctx, n)
            out += ["", "%d. %s (line %d)%s" % (k, n["name"], n["line"], (" " + retry) if retry else ""),
                    "    " + "\n    ".join(_with_children(ctx["text"], nodes, n))]
            out += _judged(ctx, n, own_block(ctx["text"], nodes, n))
            if c.get("code") and ctx["idx"]["concepts"]:
                t = tuple(_touches(ctx, n, {x["key"] for x in picked}))
                if t in said:
                    out.append("What it will touch (its own code): the same as %d. above" % said[t])
                else:
                    said[t] = k
                    out += ["What it will touch (its own code):"] + list(t)
    return out


def _removed_lines(ctx):
    rs = [r for r in ctx["idx"].get("removed") or [] if isinstance(r, dict) and r.get("code")]
    if not rs:
        return []
    out = ["", "Removed from my doc, their code still there:"]
    for r in rs:
        what = _oneline(r.get("text")) + ((" // " + _oneline(r["note"])) if r.get("note") and _oneline(r["note"])
                                          not in _oneline(r.get("text")) else "")
        out.append("- %s (was line %s: %s): %s" % (r.get("key"), r.get("line"), what,
                                                   _spans_text(r["code"], ctx["syms"])))
    return out + ["I deleted these lines from the doc. Do NOT delete their code unless I say so in this message. If "
                  "one of the new concepts above is one of these renamed or moved, treat it as that: build it on "
                  "this code."]


def build(root, doc, line_from=None, line_to=None, keep=False):
    """The `{{concept}}` of a build prompt. No lines: every pending concept (_pending) in doc order, then the
    concepts removed from the doc whose code is still there. Lines: the concepts they belong to (a `{ fields }`
    line or a `//` line: its concept; blank lines: none), pending or not. One concept: _one(); several:
    grouped (_several). Never from a stale index (ready()), except for lines, which says so. keep: the change
    must keep behaviour (optimize). -> {text, built: [{key, text}] (what a send records), several: "yes"|"",
    stale: bool, scope: _scope's (a send records it too), scope_line}; PromptError when nothing is pending or the lines hold no concept."""
    text0 = docs.read(root, doc)
    idx, stale = ready(root, doc, text0, ranged=line_from is not None)
    if idx is None and line_from is None:
        raise prompts.PromptError("%s has no index yet: save it (or `aic compile --doc %s`), then build" % (doc, doc))
    ctx = _context(root, doc, idx, text0, keep)
    nodes = ctx["nodes"]
    if line_from is None:
        by_line = {n["line"]: n for n in nodes}
        picked = [n for n in nodes if _shape(nodes, n, by_line) is n
                  and _pending(ctx["text"], nodes, ctx["by_key"], n)]
        if not picked:
            raise prompts.PromptError("nothing to build: the doc and the code match")
    else:
        a, b = line_from, line_to or line_from
        picked, by_line = [], {n["line"]: n for n in nodes}
        for n in nodes:
            if a <= n["line"] <= b or any(a <= x <= b for x in n["note_lines"]):
                owner = _shape(nodes, n, by_line)
                if owner not in picked:
                    picked.append(owner)
        if not picked:
            raise prompts.PromptError("nothing to build on lines %d-%d: no concept there" % (a, b))
    built = [{"key": n["key"], "text": "\n".join(own_block(ctx["text"], nodes, n))} for n in picked]
    if len(picked) == 1:
        text = _one(ctx, picked[0])
    else:
        text = "\n".join(_several(ctx, picked))
    gone = _removed_lines(ctx) if line_from is None else []
    if gone:
        text += "\n" + "\n".join(gone)
    if stale:
        text = "(Note: %s.)\n\n%s" % (STALE[0].upper() + STALE[1:], text)
    text += "\n\n" + SCREENSHOTS
    scope = _scope(ctx, picked)
    return {"text": text, "built": built, "several": "yes" if len(picked) > 1 else "", "stale": stale,
            "scope": scope, "scope_line": scope_line(ctx, scope)}


def new_doc(root, doc, dry=False):
    """The first concept doc, written by aic from the code; from then on the
    human owns it. Never replaces a doc, also one made during the model call."""
    p = docs.path(root, doc, ".aic")
    if os.path.exists(p):
        raise docs.DocError("%s exists: it is yours now (compile it, or delete it to start over)"
                            % os.path.relpath(p, root))
    every = scan(root)
    _say_readers()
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


