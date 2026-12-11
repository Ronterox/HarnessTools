"""Per-function facts of a project for aic's code graph (aic/aic/graph.py), from aiblob's analyzer.

    .venv/bin/python export_graph.py ROOT [--files-from FILE|- | --files-json -] [--cache FILE] [--all-langs]

Reads analyze.py and the lang_* plug-ins only (nothing here changes them). Every file given (default: git's
list under ROOT, else a walk) is analyzed together, so calls across languages resolve (a script running
`python x.py`); the functions of Python files are left out unless --all-langs (aic reads Python with ast).
--files-json -: the files themselves as JSON {path: text} on stdin, so what is analyzed is what the caller
read. --cache: a file for the parsed modules (pickled after a first line holding version(), checked before
unpickling), so a rerun parses only changed files. It must lie outside ROOT (a cloned project could plant
one, and unpickling runs code), be a regular file owned by this user, and not be writable by others; else
it is neither read nor written. One JSON document on stdout, sorted and stable:

  {"version": "<VERSION>-<hash of the analyzer's source>",
   "languages": {"c": 72, "js": 2, ...},                   files per language (all given, Python included)
   "files": {"src/render.c": {"lang": "c", "module": "src.render"}},          the exported languages' files
   "functions": [{"id": "src/render.c:draw", "file": "src/render.c", "symbol": "draw", "qual": "src.render.draw",
                  "lang": "c", "pieces": [[12, 40]],   own lines: its span minus the functions inside it; a file's
                                                       `<module>` is every line no function holds (blank ends cut)
                  "entry": {"kind": "route|entry|hook|error-handler|command|test", "label": "GET /p"},  (optional)
                  "calls": [id], "error_calls": [id],  resolved by analyze(), on the normal / an error path
                  "deferred": [id],                    functions passed as values (callbacks, tables)
                  "data": ["env:HOME", "file:out.json", "table:notes", "global:src/render.c:g_font", ...],
                  "refs": ["templates/x.html"],        project files its literals name
                  "errors": 2,                         exits on error paths (exit 1, return -1, throw ...)
                  "also": [id],                        (optional) functions on its lines merged into it
                  "ambiguous": "module m is also x.go"}], (optional) its facts left out: see below
   "ambiguous": {"main": ["main.c", "main.go"]},   module names several files share
   "stats": {"calls": n, "unresolved": n, "seconds": s}}

An id is `file:symbol`, as aic's units are (`Cls.method` for a method, `<module>` for file-level code,
aiblob's synthetic names for carved handlers: `<GET /p>`, `<test name>`). Ids of calls into Python code use the
same scheme (`app.py:main`). A function not in analyze()'s output (the file-level code of a module that is no
entry point) keeps its spans and its own data, with no resolved calls. C's `command` roots (main's callees,
split out for the map) are not entries here; a C `main` is. A line belongs to one function only: the first
that starts there (two C functions on one line are one unit, the other listed in `also`; calls to it go to
it). analyze() keeps one module per name, so files sharing a module name (a.js and a.ts, main.c and
main.go) get no calls, data or refs, and calls into them are dropped.
"""
import argparse
import hashlib
import json
import os
import pickle
import re
import stat
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import analyze  # noqa: E402

VERSION = 2
SOURCES = ("analyze.py", "lang_c.py", "lang_go.py", "lang_js.py", "lang_sh.py", "resource_facts.py",
           "export_graph.py")
TEST_NAME = re.compile(r"<test\b|(?:test|Test)[A-Z_0-9]|test$")
ROOT_KINDS = {"route", "entry", "hook", "error-handler", "command"}


def version():
    h = hashlib.sha1()
    for name in SOURCES:
        try:
            with open(os.path.join(HERE, name), "rb") as f:
                h.update(f.read())
        except OSError:
            h.update(b"-")
    return "%d-%s" % (VERSION, h.hexdigest()[:12])


def project_files(root):
    try:
        p = subprocess.run(["git", "-C", root, "ls-files", "-co", "--exclude-standard", "-z"], capture_output=True,
                           timeout=30)
        if p.returncode == 0:
            return sorted(x.decode("utf-8", "replace") for x in p.stdout.split(b"\0") if x)
    except (OSError, subprocess.SubprocessError):
        pass
    out = []
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if not x.startswith(".") and x not in ("node_modules", "__pycache__")]
        out += [os.path.relpath(os.path.join(d, f), root) for f in files]
    return sorted(out)


def read_files(root, rels, limit=2_000_000):
    files = {}
    for rel in rels:
        p = os.path.join(root, rel)
        try:
            if os.path.isfile(p) and os.path.getsize(p) <= limit:
                with open(p, "rb") as f:
                    files[rel] = f.read().decode("utf-8", "replace")
        except OSError:
            pass
    return files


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


def export(files, cache=None, all_langs=False):
    """{rel: text} -> the document described above (without its timing)."""
    res = analyze.analyze(files, cache)
    infos = {}
    for rel, text in files.items():
        lang = analyze.lang_for(rel, text)
        if lang is not None:
            infos[rel] = (lang, analyze.load_module(rel, text, cache, lang))
    languages, mod_file, claims = {}, {}, {}
    for rel, (lang, info) in sorted(infos.items()):
        languages[lang.name] = languages.get(lang.name, 0) + 1
        mod_file.setdefault(info["name"], rel)
        claims.setdefault(info["name"], []).append(rel)
    # analyze() keeps one module per name (a.js and a.ts, main.c and main.go): which one it read is not known,
    # so the facts of every file that shares a module name, and calls into them, are left out
    ambiguous = {m: rels for m, rels in claims.items() if len(rels) > 1}
    qual_id, qual_mod = {}, {}
    for rel, (lang, info) in sorted(infos.items()):
        for f in info["funcs"] + ([info["top"]] if info.get("top") else []):
            qual_id.setdefault(f.qual, "%s:%s" % (rel, _display(f)))
            qual_mod.setdefault(f.qual, f.module)
    shown = {fd["qual"]: (fd, b) for b in res["blobs"] for fd in b["funcs"]}
    roots = {b["id"]: b for b in res["blobs"] if b["kind"] in ROOT_KINDS}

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

    funcs, out_files, alias = {}, {}, {}
    for rel, (lang, info) in sorted(infos.items()):
        if lang.name == "py" and not all_langs:
            continue
        out_files[rel] = {"lang": lang.name, "module": info["name"]}
        lines = files[rel].split("\n")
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
            fd, blob = shown.get(f.qual, (None, None))
            calls = fd["calls"] if fd else []
            rec = {"id": fid, "file": rel, "symbol": _display(f), "qual": f.qual, "lang": lang.name,
                   "pieces": pieces or [],
                   "calls": ids(c["to"] for c in calls if not c.get("error") and not c.get("deferred")),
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
                rec["entry"] = entry
            key = alias.get(fid, fid)
            if key in funcs:  # same-named definitions, or functions sharing their lines: one unit, as in aic
                old = funcs[key]
                old["pieces"] = sorted(old["pieces"] + rec["pieces"])
                for k in ("calls", "error_calls", "deferred", "data", "refs"):
                    old[k] = sorted(set(old[k]) | set(rec[k]))
                old["errors"] += rec["errors"]
                if rec.get("entry") and not old.get("entry"):
                    old["entry"] = rec["entry"]
                if key != fid:
                    old["also"] = sorted(set(old.get("also", [])) | {fid})
            else:
                funcs[fid] = rec
    for rec in funcs.values():  # calls to a function merged into another: to that one
        for k in ("calls", "error_calls", "deferred"):
            rec[k] = sorted({alias.get(t, t) for t in rec[k]} - {rec["id"]})
    return {"version": version(), "languages": dict(sorted(languages.items())), "files": out_files,
            "functions": [funcs[k] for k in sorted(funcs)],
            "ambiguous": {m: rels for m, rels in sorted(ambiguous.items())},
            "stats": {"calls": res["stats"]["calls"], "unresolved": res["stats"]["unresolved"]}}


def _runs(lines):
    """Sorted line numbers -> [[first, last]] of each run of consecutive ones."""
    out = []
    for i in lines:
        if out and out[-1][1] == i - 1:
            out[-1][1] = i
        else:
            out.append([i, i])
    return out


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


def safe_cache(path, root=None):
    """May the pickle at `path` be read? Never one inside the analyzed project (a cloned repo could plant
    one: unpickling runs code), a symlink, or a file not owned by this user or writable by others."""
    real = os.path.realpath(path)
    if root is not None and _inside(path, root):
        return False
    try:
        st = os.lstat(path)
        dst = os.stat(os.path.dirname(real))
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o022 \
        and dst.st_uid == os.getuid() and not dst.st_mode & 0o022


def _inside(path, root):
    real, top = os.path.realpath(path), os.path.realpath(root)
    return real == top or real.startswith(top.rstrip(os.sep) + os.sep)


def load_cache(path, root=None):
    """The parsed modules a run saved, or {}: the file must pass safe_cache, and again once open (opened
    without following a symlink, its owner and mode checked on the open file, so a swap in between is
    caught); its first line is the version, checked before anything is unpickled."""
    if not safe_cache(path, root):
        return {}
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return {}
    try:
        st = os.fstat(fd)
        if not (stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o022):
            os.close(fd)
            return {}
        with os.fdopen(fd, "rb") as f:
            if f.readline().decode("ascii", "replace").strip() != version():
                return {}
            got = pickle.load(f)
        return got if isinstance(got, dict) else {}
    except Exception:  # (a partial or foreign file: parse again)
        return {}


def save_cache(path, cache, files):
    """Only the entries of the files analyzed now (by content), so the file never grows with old versions."""
    keep = {(rel, hashlib.sha1(t.encode("utf-8", "replace")).hexdigest()) for rel, t in files.items()}
    data = {k: v for k, v in cache.items() if k in keep}
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-export-")  # (0600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write((version() + "\n").encode("ascii"))
            pickle.dump(data, f, protocol=4)
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("root")
    ap.add_argument("--files-from", help="a file listing the files to analyze, one per line, relative to ROOT "
                                         "(`-`: stdin)")
    ap.add_argument("--files-json", help="`-`: the files themselves, as JSON {path: text} on stdin (what the "
                                         "caller hashed is what is analyzed)")
    ap.add_argument("--cache", help="a file for the parsed modules, outside ROOT (one inside is never read)")
    ap.add_argument("--all-langs", action="store_true", help="also export Python functions")
    a = ap.parse_args(argv)
    t0 = time.time()
    if a.files_json:
        got = json.load(sys.stdin)
        files = {str(k): v for k, v in sorted(got.items()) if isinstance(v, str)} if isinstance(got, dict) else {}
    else:
        if a.files_from:
            src = sys.stdin if a.files_from == "-" else open(a.files_from, encoding="utf-8")
            with src:
                rels = sorted({line.rstrip("\n") for line in src if line.strip()})
        else:
            rels = project_files(a.root)
        files = read_files(a.root, rels)
    cache = load_cache(a.cache, a.root) if a.cache else {}
    doc = export(files, cache, a.all_langs)
    if a.cache and not _inside(a.cache, a.root):
        save_cache(a.cache, cache, files)
    doc["stats"]["seconds"] = round(time.time() - t0, 2)
    json.dump(doc, sys.stdout, sort_keys=True, separators=(",", ":"))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
