"""The code graph of a project, built without a model: entry points (routes,
error handlers, hooks, mains, commands, app factories, tests), calls resolved
inside the project, calls on error paths and the status codes a unit can
produce, data (module names, SQL tables, env vars, session/g/config keys,
opened files) and references to project files (templates, template ->
template, url_for endpoints). Then, for each unit, who calls it and which
entry points reach it.

The facts of code come with its units (concepts.scan: each unit's `foreign`):
the readers engine's reader extensions (readers.py; Python: the built-in
extensions python and flask; JS/TS, C, Go, shell: javascript, c, go, shell and
their frameworks'). Templates'
pieces and their references are read here by markup.py (_template_edges);
other files are leaves. This links them: names resolved to unit ids, routes,
endpoints, error handlers, file literals, then the reverse edges and reach.
Keyed by the unit ids of concepts.scan(); one graph per project, templates'
per-file facts cached by content hash in `.aic/concepts/graph.json`. See
DESIGN.md "Concept programming" and PROTOCOL.md "Concepts".
"""
import collections
import hashlib
import json
import os
import posixpath
import re

from . import markup, paths, style

VERSION = 3
KIND_ORDER = ["route", "error-handler", "hook", "command", "main", "factory", "test"]

PATH_LIT = re.compile(r"[\w.@+~-]+(?:/[\w.@+~-]+)*/?")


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


def facts(rel, text):
    """A template's references, per unit of it (markup.facts: {symbol, '' for the file's own: facts}); any
    other file has none here (its facts come with its units)."""
    if not markup.syntax(rel):
        return {"kind": "file"}
    return {"kind": "file", "parts": markup.facts(rel, text)}


# -- the project's graph ------------------------------------------------------
_SIGNATURE = []


def signature(root=None):
    """VERSION and a hash of this file's source, markup.py's (which reads
    templates) and readers.py's, the version of the readers engine with its
    packages, and the reader extensions
    active in project `root` (their files' hashes: readers.fingerprint; which
    read other languages): what makes cached facts and the index's graph hashes
    comparable (any change to a reader, an extension included, changes it)."""
    from . import readers  # (it imports this module)
    if not _SIGNATURE:
        h = hashlib.sha1()
        for src in (__file__, markup.__file__, readers.__file__):
            try:
                with open(src, "rb") as f:
                    h.update(f.read())
            except OSError:
                h.update(b"?")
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


def _as_read(text):
    """A text as _read reads it (text mode: \r\n and \r are \n) from one read as bytes and decoded (concepts._text)."""
    return text.replace("\r\n", "\n").replace("\r", "\n") if "\r" in text else text


def build(root, units, cache=True, texts=None):
    """The graph of the project whose units concepts.scan() found:
    -> {version, entries: [id], units: {id: {entry, calls, error_calls, refs,
    uses, data, codes, aborts, handled_by, called_by, used_by, refd_by,
    reached_from: {entry id: hops}}}} (empty fields left out). Each file's
    facts are reused from the cache while its content hash is the same.
    `texts`: {rel: text} the scan read (default: those it kept with `units`, else each file is read again)."""
    texts = getattr(units, "texts", None) if texts is None else texts
    old = paths.read_json(cache_path(root), {}) if cache else {}
    old = old.get("files") if isinstance(old, dict) and old.get("version") == signature(root) else {}
    old = old if isinstance(old, dict) else {}
    new, changed = {}, False
    for rel in sorted({u["file"] for u in units.values()}):
        text = _as_read(texts[rel]) if texts is not None and isinstance(texts.get(rel), str) else _read(root, rel)
        if text is None:
            continue
        h = hashlib.sha1(text.encode("utf-8")).hexdigest()
        hit = old.get(rel)
        if not (isinstance(hit, dict) and hit.get("hash") == h and isinstance(hit.get("facts"), dict)):
            hit, changed = {"hash": h, "facts": facts(rel, text)}, True
        new[rel] = hit
    if cache and (changed or set(new) != set(old)):
        paths.write_json(cache_path(root), {"version": signature(root), "files": new})
    return link({rel: x["facts"] for rel, x in new.items()}, units)


def link(files, units):
    """The graph from every unit's facts (its `foreign`: the readers engine's) and the templates'
    (`files`: build's per-file facts) (see build)."""
    out = {i: {} for i in units}
    seen = {}  # (uid, field) -> the set of what out[uid][field] has (a list: in the order added)

    def add(uid, field, x):
        if uid in out and x is not None and x != uid:
            xs = out[uid].setdefault(field, [])
            try:
                have = seen[(uid, field)]
            except KeyError:
                have = seen[(uid, field)] = set(xs)
            try:
                if x in have:
                    return
                have.add(x)
            except TypeError:  # (not hashable: looked for in the list, as it was)
                if x in xs:
                    return
            xs.append(x)

    entries = {}
    for uid, u in units.items():  # the readers engine's entries (readers.py)
        e = (u.get("foreign") or {}).get("entry")
        if isinstance(e, dict) and e.get("kind"):
            entries.setdefault(uid, _foreign_entry(u, e))
    for uid, e in entries.items():
        if uid in out:
            out[uid]["entry"] = e
    routes = [(uid, e) for uid, e in entries.items() if e.get("routes")]
    endpoints = {ep: uid for uid, e in routes for ep in e.get("endpoints", [])}
    handlers = [(uid, e["codes"]) for uid, e in entries.items() if e["kind"] == "error-handler"]
    index = _path_index([i for i, u in units.items() if u.get("kind") == "file" and not i.endswith(".py")])
    known = {u["file"] for u in units.values()}
    for uid, u in units.items():  # the readers engine's facts, by aic unit id
        r = u.get("foreign")
        if not isinstance(r, dict):
            continue
        for k, field in (("calls", "calls"), ("error_calls", "error_calls"), ("deferred", "refs"),
                         ("guessed", "guessed"), ("uses", "uses")):  # (guessed: the engine's calls found by name
            # only; uses: module-level names a Python unit uses)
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
    """The readers engine's entry kinds as aic's: an analyzer `entry` (a program's main or file-level
    code) is a main; a route keeps its routes (a reader extension's @route.path)."""
    kind, lab = e["kind"], str(e.get("label") or "")
    if (u.get("foreign") or {}).get("lang") == "python":  # (the python and flask extensions give aic's own)
        return dict(e)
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
    """A call target as an aic unit id (the file-level code `<module>` of a Python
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
    ids = set(ids)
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


def tests_through_layouts(g, ids, direct=None):
    """The tests that reach `ids` only through a template a page uses (the layout it extends, a block it
    overrides, a macro file it imports): tests_reaching's walk, also taking a template's `used_by` where it
    is not one of `ids`. -> ({test id: hops} not in tests_reaching(g, ids), [(verb, template file)] crossed,
    verb `extend` or `import`). Kept apart so a layout's nav is not listed with every test of the app.
    `direct`: tests_reaching(g, ids), when the caller has it already."""
    U = g["units"]
    ids = [i for i in ids if i in U]
    direct = tests_reaching(g, ids) if direct is None else direct
    good, todo, via = {i: 0 for i in ids}, collections.deque(ids), set()
    ids = set(ids)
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
