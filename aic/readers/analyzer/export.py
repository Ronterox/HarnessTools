"""aiblob's export for aic, inside the readers engine: the units (split.py) and facts (the built-in extensions
javascript, c, go, shell and their frameworks express, go-http, go-cli) of JS/TS, C, Go and shell code.

Moved from aiblob/export_graph.py (VERSION 2) with the analyzer it reads (analyze.py, lang_*.py), so the ids,
pieces and facts are what aiblob gave aic (aic/tests/test_golden_foreign.py). Per function: a record as
export_graph wrote it, {id, file, symbol, qual, lang, pieces, calls, error_calls, deferred, data, refs, errors,
[entry], [also], [ambiguous]}. A line belongs to one function only: the first that starts there (two C functions
on one line are one unit, the other listed in `also`; calls to it go to it). analyze() keeps one module per name,
so files sharing a module name (a.js and a.ts, main.c and main.go) get no calls, data or refs, and calls into
them are dropped. A file's `<module>` is every line no function holds (blank ends cut).

units(rel, text) is what the base layer cuts (one file alone); facts(files, found, ctx, reader) the facts of the
whole project, analysed once per engine run (ctx.shared) with the Python files and the pages, package.json and
go.mod that say how the code runs (ctx.context), as aiblob was sent them. Entries a framework gives (routes,
middleware, error handlers, commands) are its extension's, on the files it is active on: those defining or
registering the function.
"""
import hashlib
import re

from . import analyze

TEST_NAME = re.compile(r"<test\b|(?:test|Test)[A-Z_0-9]|test$")
ROOT_KINDS = {"route", "entry", "hook", "error-handler", "command"}
LANGS = ("javascript", "typescript", "tsx", "c", "go", "bash")  # the grammars read here (split.py)
BASE = {"js": "javascript", "c": "c", "go": "go", "sh": "shell"}  # aiblob's language -> its extension
AT = {"js": "analyzer/lang_js.py", "c": "analyzer/lang_c.py", "go": "analyzer/lang_go.py",
      "sh": "analyzer/lang_sh.py"}
PARSED = {}  # {(rel, sha1 of text): module info} of this run (the engine is one process per run)


def framework(lang, entry):
    """The extension an entry belongs to: a framework's (routes, middleware, error handlers, commands), else
    None (the language's own: mains, scripts, tests, C table callbacks, Go's init)."""
    kind = entry["kind"]
    if lang == "js" and kind in ("route", "hook", "error-handler"):
        return "express"
    if lang == "go" and (kind in ("route", "error-handler") or kind == "hook" and entry["label"] != "init"):
        return "go-http"
    if lang == "go" and kind == "command":
        return "go-cli"
    return None


def lang_for(rel, text):
    return analyze.lang_for(rel, text)


def module(rel, text, lang):
    return analyze.load_module(rel, text, PARSED, lang)


def _display(f):
    return "%s.%s" % (f.cls, f.name) if f.cls else f.name


def _pieces(start, end, inner, lines):
    """[start, end] minus the (start, end) ranges in `inner`, each piece's blank first / last lines cut."""
    out, pos = [], start
    for s, e in sorted(inner):
        if e < pos or s > end:
            continue
        if s > pos:
            out.append([pos, s - 1])
        pos = max(pos, e + 1)
    if pos <= end:
        out.append([pos, end])
    cut = []
    for s, e in out:
        while s <= e and not lines[s - 1].strip() if s - 1 < len(lines) else False:
            s += 1
        while e >= s and not lines[e - 1].strip() if e - 1 < len(lines) else False:
            e -= 1
        if s <= e:
            cut.append([s, e])
    return cut


def _runs(lines):
    """Sorted line numbers -> [[first, last]] of each run of consecutive ones."""
    out = []
    for i in lines:
        if out and out[-1][1] == i - 1:
            out[-1][1] = i
        else:
            out.append([i, i])
    return out


def _file(rel, text, lang, info, alias, funcs, facts_of):
    """One file's records into `funcs` (export_graph's loop): facts_of(f, fid, pieces) -> the record's facts."""
    lines = text.split("\n")
    allf = info["funcs"] + ([info["top"]] if info.get("top") else [])
    spans = [(f.start, f.end, f.qual) for f in allf if f.name != "<module>"]
    owner = {}  # line -> the id that has it: two functions on one line never share it
    for f in sorted(allf, key=lambda f: (f.name == "<module>", f.start, -f.end, f.qual)):
        fid = "%s:%s" % (rel, _display(f))
        if f.name == "<module>":
            start, end, inner = 1, max(1, len(lines) - (lines[-1] == "")), [(s, e) for s, e, _ in spans]
        else:
            start, end = f.start, f.end
            inner = [(s, e) for s, e, q in spans if q != f.qual and start <= s and e <= end
                     and (s, e) != (start, end)]
        pieces = []
        for a, b in _pieces(start, end, inner, lines):
            free = [i for i in range(a, b + 1) if owner.get(i, fid) == fid]
            pieces += _runs(free)
        if not pieces:  # every line it has is another function's (`int a() {} int b() {}`): one unit
            first = owner.get(start)
            if first and first != fid and f.name != "<module>":
                alias[fid] = first
                pieces = None
            else:
                continue
        for a, b in pieces or ():
            for i in range(a, b + 1):
                owner[i] = fid
        rec = {"id": fid, "file": rel, "symbol": _display(f), "qual": f.qual, "lang": lang.name,
               "pieces": pieces or []}
        rec.update(facts_of(f, fid))
        key = alias.get(fid, fid)
        if key in funcs:  # same-named definitions, or functions sharing their lines: one unit, as in aic
            old = funcs[key]
            old["pieces"] = sorted(old["pieces"] + rec["pieces"])
            for k in ("calls", "error_calls", "deferred", "data", "refs"):
                if k in old:
                    old[k] = sorted(set(old[k]) | set(rec[k]))
            if "errors" in old:
                old["errors"] += rec["errors"]
            if rec.get("entry") and not old.get("entry"):
                old["entry"] = rec["entry"]
            if key != fid:
                old["also"] = sorted(set(old.get("also", [])) | {fid})
        else:
            funcs[fid] = rec


def units(rel, text):
    """A file's units as aiblob cut them: ({symbol: pieces}, {line: symbol}), or None (not a file of these
    languages, or nothing in it)."""
    lang = lang_for(rel, text)
    if lang is None or lang.name == "py":
        return None
    funcs = {}
    _file(rel, text, lang, module(rel, text, lang), {}, funcs, lambda f, fid: {})
    out, owner = {}, {}
    for rec in funcs.values():
        if rec["pieces"]:
            out[rec["symbol"]] = rec["pieces"]
            for a, b in rec["pieces"]:
                for i in range(a, b + 1):
                    owner.setdefault(str(i), rec["symbol"])
    return (out, owner) if out else None


def export(files):
    """{rel: text} -> {"functions": [record], "ambiguous": {module: [files]}, "stats"} (export_graph.export; each
    entry has `from`: the files that define or register its function)."""
    res = analyze.analyze(files, PARSED)
    infos = {}
    for rel, text in files.items():
        lang = analyze.lang_for(rel, text)
        if lang is not None:
            infos[rel] = (lang, module(rel, text, lang))
    mod_file, claims = {}, {}
    for rel, (lang, info) in sorted(infos.items()):
        mod_file.setdefault(info["name"], rel)
        claims.setdefault(info["name"], []).append(rel)
    ambiguous = {m: rels for m, rels in claims.items() if len(rels) > 1}
    qual_id, qual_mod = {}, {}
    for rel, (lang, info) in sorted(infos.items()):
        for f in info["funcs"] + ([info["top"]] if info.get("top") else []):
            qual_id.setdefault(f.qual, "%s:%s" % (rel, _display(f)))
            qual_mod.setdefault(f.qual, f.module)
    shown = {fd["qual"]: (fd, b) for b in res["blobs"] for fd in b["funcs"]}
    roots = {b["id"]: b for b in res["blobs"] if b["kind"] in ROOT_KINDS}
    registered = res.get("registered") or {}

    def ids(xs):
        return sorted({qual_id[q] for q in xs if q in qual_id and qual_mod.get(q) not in ambiguous})

    def data(ds):
        out = set()
        for d in ds:
            mod, _, name = d[7:].rpartition(".")
            if d.startswith("global:") and mod in mod_file and mod not in ambiguous:
                d = "global:%s:%s" % (mod_file[mod], name)
            out.add(d)
        return sorted(out)

    funcs, alias = {}, {}
    for rel, (lang, info) in sorted(infos.items()):
        if lang.name == "py":
            continue

        def facts_of(f, fid, lang=lang, info=info):
            fd, blob = shown.get(f.qual, (None, None))
            calls = fd["calls"] if fd else []
            rec = {"calls": ids(c["to"] for c in calls if not c.get("error") and not c.get("deferred")),
                   "error_calls": ids(c["to"] for c in calls if c.get("error") and not c.get("deferred")),
                   "deferred": ids(c["to"] for c in calls if c.get("deferred")),
                   "data": data(fd["data"] if fd else f.data), "refs": sorted(fd.get("refs", []) if fd else []),
                   "errors": f.errors}
            if info["name"] in ambiguous:
                rec.update(calls=[], error_calls=[], deferred=[], data=[], refs=[],
                           ambiguous="module %s is also %s" % (info["name"], ", ".join(
                               r for r in ambiguous[info["name"]] if r != rel)))
            entry = _entry(f, lang, roots, blob, info)
            if entry:
                entry["from"] = sorted({rel} | set(registered.get(f.qual, ())))
                rec["entry"] = entry
            return rec
        _file(rel, files[rel], lang, info, alias, funcs, facts_of)
    for rec in funcs.values():  # calls to a function merged into another: to that one
        for k in ("calls", "error_calls", "deferred"):
            rec[k] = sorted({alias.get(t, t) for t in rec[k]} - {rec["id"]})
    return {"functions": [funcs[k] for k in sorted(funcs)],
            "ambiguous": {m: rels for m, rels in sorted(ambiguous.items())},
            "stats": {"calls": res["stats"]["calls"], "unresolved": res["stats"]["unresolved"]}}


def _entry(f, lang, roots, blob, info):
    b = roots.get(f.qual)
    if b is not None and not (b["kind"] == "command" and lang.name == "c"):  # (C: main's callees, for the map)
        return {"kind": b["kind"], "label": b["name"]}
    tests = blob is not None and blob["kind"] == "tests"
    if lang.name == "c" and f.name == "main" and not f.cls:  # (a C test is a program: its main runs it)
        return {"kind": "test", "label": "test " + info["file"]} if tests else {"kind": "entry", "label": "main"}
    if tests and f.name != "<module>" and TEST_NAME.match(f.name):
        return {"kind": "test", "label": "test " + _display(f)}
    return None


# -- facts for the engine (the built-in extensions' reader.py) ----------------
def _split_id(uid, files):
    """(file, symbol) of a unit id, the file being one of `files` (a symbol may hold ':'), else at the first ':'."""
    for i, ch in enumerate(uid):
        if ch == ":" and uid[:i] in files:
            return uid[:i], uid[i + 1:]
    f, _, sym = uid.partition(":")
    return f, sym


def _is_unit(uid, ctx):
    f, sym = _split_id(uid, ctx.texts)
    us = ctx.units(f)
    return bool(us) and (sym in us if sym else "" in us)


def _unit(t, ctx):
    """An aiblob call target as the id of one of aic's units (graph.py's _foreign_id: the file-level code of a
    Python file is aic's `__main__` block, or the file when it has no units), else None."""
    if _is_unit(t, ctx):
        return t
    f, sym = _split_id(t, ctx.texts)
    if sym == "<module>":
        return next((x for x in (f + ":__main__", f) if _is_unit(x, ctx)), None)
    return None


def pack(o):
    """A parsed module (analyze.load_module: dicts, lists, tuples, sets, Funcs; never changed once parsed) as JSON,
    for ctx.memo; unpack() gives it back. A Func, or a container met more than once (Go's types share their parts),
    is kept once and named by its number (else a shared tree would be written out once per path to it: Go's grow
    exponentially). A Func is kept without its `body` (its source text: only aiblob's map reads it, for snippets).
    Raises TypeError (a value of another type, or a cycle of containers): then the module is not kept."""
    seen, stack = {}, [o]
    while stack:  # how often each container / Func is met (its parts walked once)
        x = stack.pop()
        if isinstance(x, (list, tuple, set, frozenset, dict, analyze.Func)):
            seen[id(x)] = seen.get(id(x), 0) + 1
            if seen[id(x)] == 1:  # (keys and values themselves: a temporary (k, v) pair's id is reused)
                stack.extend([y for kv in x.items() for y in kv] if isinstance(x, dict) else
                             [v for k, v in x.__dict__.items() if k != "body"] if isinstance(x, analyze.Func) else x)
    refs, table, busy = {}, [], set()

    def p(x):
        if x is None or isinstance(x, (bool, int, float, str)):
            return x
        if id(x) in refs:
            if id(x) in busy and not isinstance(x, analyze.Func):
                raise TypeError("a cycle of containers")
            return {"R": refs[id(x)]}
        shared = isinstance(x, analyze.Func) or seen.get(id(x), 0) > 1
        if shared:
            refs[id(x)] = len(table)
            table.append(None)
            busy.add(id(x))
        if isinstance(x, list):
            out = [p(y) for y in x]
        elif isinstance(x, tuple):
            out = {"t": [p(y) for y in x]}
        elif isinstance(x, (set, frozenset)):
            out = {"f" if isinstance(x, frozenset) else "s": [p(y) for y in x]}
        elif isinstance(x, dict):
            out = {"d": [[p(k), p(v)] for k, v in x.items()]}
        elif isinstance(x, analyze.Func):
            out = {"F": p({k: v for k, v in x.__dict__.items() if k != "body"})}
        else:
            raise TypeError("cannot keep a %s" % type(x).__name__)
        if shared:
            table[refs[id(x)]] = out
            busy.discard(id(x))
            return {"R": refs[id(x)]}
        return out
    return {"v": p(o), "table": table}


def unpack(doc):
    table, done = doc["table"], {}

    def ref(i):
        if i not in done:
            x = table[i]
            if isinstance(x, dict) and set(x) == {"F"}:  # (a Func exists before its parts: they may name it)
                f = done[i] = analyze.Func.__new__(analyze.Func)
                f.body = ""
                f.__dict__.update(un(x["F"]))
            else:
                done[i] = un(x)
        return done[i]

    def un(o):
        if not isinstance(o, (list, dict)):
            return o
        if isinstance(o, list):
            return [un(x) for x in o]
        (k, v), = o.items()
        if k == "R":
            return ref(v)
        if k == "t":
            return tuple(un(x) for x in v)
        if k in ("s", "f"):
            return (frozenset if k == "f" else set)(un(x) for x in v)
        if k == "d":
            return {un(a): un(b) for a, b in v}
        raise ValueError(k)
    return un(doc["v"])


def _project(ctx):
    """The project's export, once per engine run: the files aiblob was sent (these languages, Python, and the
    files that say how they run). A file's parse is kept between runs (ctx.memo: JSON, pack), so an edit parses
    that file only."""
    got = ctx.shared.get("analyzer")
    if got is None:
        files = {r: t for r, t in ctx.texts.items() if ctx.lang(r) in LANGS + ("python",)}
        memos = {}
        for rel, text in files.items():
            lang = lang_for(rel, text)
            if lang is None:
                continue
            key, memos[rel] = (rel, hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()), ctx.memo(rel)
            if key not in PARSED and isinstance(memos[rel].get("module"), dict):
                try:
                    PARSED[key] = unpack(memos[rel]["module"])
                except (KeyError, TypeError, ValueError, IndexError, AttributeError):
                    pass
        files.update(ctx.context)
        doc = export(dict(sorted(files.items())))
        for rel, m in memos.items():
            key = (rel, hashlib.sha1(files[rel].encode("utf-8", "replace")).hexdigest())
            if "module" not in m and key in PARSED:
                try:
                    m["module"] = pack(PARSED[key])
                except TypeError:
                    pass
        got = ctx.shared["analyzer"] = {r["id"]: r for r in doc["functions"]}
    return got


def facts(files, found, ctx, reader):
    """The facts of extension `reader` (a language's: javascript, c, go, shell; or a framework's: its entries) on
    `files`, the files it is active on, added to `found`."""
    recs = _project(ctx)
    mine = set(files)
    out = list(found)
    for _, r in sorted(recs.items()):
        if not r["pieces"] or r["file"] not in ctx.texts:
            continue
        e = r.get("entry")
        own = framework(r["lang"], e) if e else None
        at = AT.get(r["lang"], "analyzer")

        def add(kind, value, **kw):
            out.append(dict(kw, file=r["file"], unit=r["symbol"], kind=kind, value=value, by=reader, at=at))
        if e and own == reader and set(e["from"]) & mine:
            add("entry", e["label"], entry={"kind": e["kind"], "label": e["label"]})
        if BASE.get(r["lang"]) != reader or r["file"] not in mine:
            continue
        if e and own is None:
            add("entry", e["label"], entry={"kind": e["kind"], "label": e["label"]})
        for k, kind, err in (("calls", "call", False), ("error_calls", "call", True), ("deferred", "ref", False)):
            for t in r[k]:
                u = _unit(t, ctx)
                if u:
                    add(kind, t, to=u, **({"error": True} if err else {}))
        for p in r["refs"]:
            add("ref", p, to=p)
        for d in r["data"]:
            add("data", d)
    return out
