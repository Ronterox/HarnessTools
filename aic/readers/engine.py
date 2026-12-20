"""aic's readers engine: the units and facts of code in the languages of queries/languages.json, then the
facts of the reader extensions active on those files. aic (aic/aic/readers.py, stdlib only) runs it as a
subprocess with the python of its own venv (tree-sitter, tree-sitter-language-pack: requirements.txt):

    <readers-venv>/bin/python -I engine.py < request.json > answer.json

request: {"files": {rel: text}         the files in the engine's languages (the only ones read here)
          "paths": [rel]               every file of the project (a Python half may look for project.godot)
          "context": {rel: text}       (optional) pages, package.json, go.mod: how the code runs (ctx.context)
          "readers": [{"name", "source": "built-in"|"user", "languages": [grammar],
                       "files": [rel]  the files it is active on (aic decided: reader.json's detect)
                       "queries": [[file name, text]]   its *.scm files (`<language>.scm`, `<language>.*.scm`)
                       "python": [file name, text] | null}]   its Python half (reader.py), else null
                      (in order: a reader comes after the one it extends)
          "cache": path | null         a JSON file for the per-file split (the user's private cache; the readers'
                                       Ctx.memo beside it, path + ".memo")
          "version": str}              aic's version of this engine (the cache is dropped when it differs)
answer:  {"format": FORMAT, "functions": [record], "unsplit": {...}, "errors": [{"reader", "error"}],
          "seconds": s}

A record is a function record (id, file, symbol, lang, pieces, calls, refs, guessed,
entry, ...: what concepts._foreign_units and graph.link read), plus what extensions add: `data`, `codes`,
`aborts`, `links` ([{kind, value}]: templates, files, url_for endpoints, form actions, assets, resolved by aic),
`facts` ([{kind, value}]: the open kinds, `@fact.<name>`), and `why` ([{fact, by, at}]: which reader and which
query file:line, or Python line, made each fact). A file the base layer leaves whole (no definition) gets a
record only when an extension finds a fact in it: `"whole": true`, no pieces (aic keeps its one unit).

Facts are dicts {file, unit (symbol, "" the file's own) | line, kind, value, [to], [entry], by, at}; kinds:
call (`"error": true`: on an error path, `error_calls`), ref, use (a module-level name used: `uses`), entry
(`"override": true` replaces an entry an earlier fact gave), test, route, data, code, abort, link (`request`:
a test's request to a url, resolved by aic to the routes it reaches), fact (README.md, "Capture vocabulary").
request may name `langs`: {rel: grammar} for files whose extension does not say (a python script).
"""
import copy
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import split  # noqa: E402

FORMAT = 1
MAX_VALUE = 120
OPEN = re.compile(r"fact\.([a-z][a-z0-9_]*)\Z")
DATA = re.compile(r"data\.([a-z][a-z0-9_]*)\Z")
LINKS = {"template", "file", "url_for", "form"}
# capture -> its parts (captures of the same match that belong to that fact)
PARTS = {"route.path": ("route.method", "route.handler"), "entry": ("entry.label",), "link.form": ("link.form.method",)}
SINGLE = {"call", "ref", "test", "error.code", "error.abort", "asset", "asset.css_var"}
BASE_ONLY = re.compile(r"(definition|reference)(\..*)?\Z|name\Z")
SCALARS = (str, int, float, bool)  # (a fact's values that are never shared: copied as they are)


def clean(text):
    """A capture's text as a fact's value: one line, spaces collapsed, surrounding quotes off, cut short."""
    s = " ".join(text.split())
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'`":
        s = s[1:-1]
    return s[:MAX_VALUE]


def _text(n):
    return n.text.decode("utf-8", "replace")


class Ctx:
    """What a Python half sees besides its files and facts (README.md, "The Python half")."""

    def __init__(self, engine, reader):
        self._e, self._reader = engine, reader
        self.texts = engine.files  # {rel: text}: every file the engine reads
        self.paths = engine.paths  # [rel]: every file of the project
        self.context = engine.context  # {rel: text}: the pages, package.json and go.mod files sent along

    def lang(self, rel):
        """The grammar of a file the engine reads (None: not one)."""
        return self._e.langs.get(rel)

    def units(self, rel):
        """{symbol: pieces} of a file ("" the file's own); a file left whole: {"": None}."""
        return self._e.units.get(rel, {"": None}) if rel in self._e.files else {}

    def unit_at(self, rel, line):
        """The symbol of the unit holding line `line` of `rel` ("" the file's own)."""
        return self._e.owner(rel, line)

    def unit_id(self, rel, symbol):
        return "%s:%s" % (rel, symbol) if symbol else rel

    def tree(self, rel):
        """The root node of a file's tree-sitter tree (parsed once per run; None: no grammar for it)."""
        return self._e.tree(rel)

    def memo(self, rel):
        """A dict this reader keeps for file `rel` between runs while the file and the readers are the same
        (what a file alone says, so an edit re-reads that file only). JSON only: put lists, dicts, strings,
        numbers in it (a value that is not is dropped). Set its keys to change it: a change made inside a value
        already there is not saved."""
        key = "%s %s %s" % (self._reader.get("name"), self._e.readers_key, rel)
        key += " " + hashlib.sha1(self._e.files.get(rel, "").encode("utf-8", "replace")).hexdigest()
        self._e.memo_used.add(key)
        m = self._e.memo.get(key)
        if m is None or isinstance(m, dict) and not isinstance(m, Memo):
            m = self._e.memo[key] = Memo(m or {})
        return m

    @property
    def shared(self):
        """A dict the readers of one run share: an extension leaves there what the ones extending it use (the
        python extension leaves its project, `shared["python"]`, for flask)."""
        return self._e.shared

    def find(self, name, lang=None):
        """The unit ids whose last name is `name` (in `lang`, a grammar, when given)."""
        return sorted(i for (lg, n), ids in self._e.names.items() if n == name and lang in (None, lg) for i in ids)

    def add(self, file, kind, value, line=None, unit=None, to=None, **extra):
        """A new fact (its provenance: this reader, the calling line of its reader.py). -> the fact (also
        appended to the facts the half returns, when it returns None)."""
        f = sys._getframe(1)
        fact = dict(extra, file=file, kind=kind, value=str(value), by=self._reader["name"],
                    at="reader.py:%d" % f.f_lineno)
        if unit is not None:
            fact["unit"] = unit
        elif line is not None:
            fact["line"] = line
        if to is not None:
            fact["to"] = to
        self._added.append(fact)
        return fact


class Memo(dict):
    """One file's Ctx.memo: `dirty` once a key of it is set or removed (then the memo is saved again)."""
    dirty = False

    def _set(self):
        self.dirty = True

    def __setitem__(self, k, v):
        self._set()
        dict.__setitem__(self, k, v)

    def __delitem__(self, k):
        self._set()
        dict.__delitem__(self, k)

    def __ior__(self, other):
        self._set()
        return dict.__ior__(self, other)

    def setdefault(self, k, default=None):
        if k not in self:
            self._set()
        return dict.setdefault(self, k, default)

    def update(self, *a, **kw):
        self._set()
        dict.update(self, *a, **kw)

    def pop(self, *a):
        self._set()
        return dict.pop(self, *a)

    def popitem(self):
        self._set()
        return dict.popitem(self)

    def clear(self):
        self._set()
        dict.clear(self)


class Engine:
    def __init__(self, req):
        self.files = {str(k): v for k, v in (req.get("files") or {}).items() if isinstance(v, str)}
        self.paths = [str(p) for p in req.get("paths") or []]
        self.context = {str(k): v for k, v in (req.get("context") or {}).items() if isinstance(v, str)}
        self.pathset = set(self.paths)
        self.readers = req.get("readers") or []
        self.errors = []
        self.shared, self._trees = {}, {}
        self.memo, self.memo_used = {}, set()  # (Ctx.memo: per reader and file, kept in the user's cache)
        self.readers_key = hashlib.sha1(json.dumps([[r.get("name"), r.get("hash")] for r in self.readers]).encode(
            )).hexdigest()[:12]
        split.OVERRIDE.clear()
        split.TREES.clear()
        split.KEEP.clear()  # (the trees split keeps: of the languages a reader reads)
        split.KEEP.update(str(g) for rd in self.readers for g in rd.get("languages") or [])
        split.OVERRIDE.update({str(k): str(v) for k, v in (req.get("langs") or {}).items() if k in self.files})

    def tree(self, rel):
        if rel not in self._trees and rel in split.TREES:  # (the base layer parsed it this run)
            self._trees[rel] = split.TREES[rel]
        if rel not in self._trees:
            p = split._parser(split.grammar(rel)) if rel in self.files and split.grammar(rel) else None
            self._trees[rel] = p.parse(self.files[rel].encode("utf-8")).root_node if p is not None else None
        return self._trees[rel]

    def owner(self, rel, line):
        o = self._owners.get(rel)
        return (o.get(str(line), "") if o else "") if rel in self.files else ""

    def run(self, cache=None):
        got = split.cut(self.files, cache)
        recs = split.records(self.files, got=got)
        self.units = {rel: g[1] for rel, g in got.items()}
        self._owners = {rel: g[5] for rel, g in got.items()}
        self.langs = {rel: split.grammar(rel) for rel in self.files}
        self.names = {}  # (lang, last name) -> {unit id}
        for rel, units in self.units.items():
            for sym in units:
                if sym:
                    self.names.setdefault((self.langs[rel], re.split(r"[./]", sym)[-1].lstrip("$")), set()).add(
                        "%s:%s" % (rel, sym))
        self.recs = {r["id"]: r for r in recs}
        facts = [f for r in recs for f in r.pop("_facts")]
        for rd in self.readers:
            facts = self.layer(rd, facts)
        self.assemble(facts)
        doc = {"format": FORMAT, "functions": [self.recs[k] for k in sorted(self.recs)], "errors": self.errors}
        left = [r for r in self.files if split.wanted(r)]
        if left:
            doc["unsplit"] = {"files": len(left), "why": split.missing()}
        return doc

    # -- one reader -----------------------------------------------------------
    def layer(self, rd, facts):
        name = str(rd.get("name"))
        mine = [r for r in rd.get("files") or [] if r in self.files]
        for lang in rd.get("languages") or []:
            src = [(n, t) for n, t in rd.get("queries") or [] if n.split(".", 1)[0] == lang]
            if not src or split.get_language is None:
                continue
            try:
                q = split.Query(split.get_language(lang), "\n".join(t for _, t in src))
            except Exception as e:
                self.errors.append({"reader": name, "error": "%s: %s" % ("+".join(n for n, _ in src), e)})
                continue
            for cap in sorted({q.capture_name(i) for i in range(q.capture_count)}):
                if not cap.startswith("_") and not self.known(cap):
                    self.errors.append({"reader": name, "error": "%s: unknown capture @%s%s" % (
                        "+".join(n for n, _ in src), cap,
                        " (units come from the base layer)" if BASE_ONLY.match(cap) else "")})
            at = {}  # pattern -> its file:line
            for rel in mine:
                root = self.tree(rel) if self.langs.get(rel) == lang else None  # (the base layer's, or parsed once)
                if root is None:
                    continue
                for pi, caps in split.QueryCursor(q).matches(root):
                    if pi not in at:
                        at[pi] = split.where(src, q, pi)
                    facts += self.match(name, rel, caps, at[pi])
        if rd.get("python"):
            facts = self.python(rd, name, mine, facts)
        return facts

    @staticmethod
    def known(cap):
        return cap in SINGLE or cap in PARTS or any(cap in ps for ps in PARTS.values()) or \
            OPEN.match(cap) or DATA.match(cap) or cap.startswith("link.") and cap[5:] in LINKS

    def match(self, name, rel, caps, at):
        """One query match's facts."""
        out = []

        def fact(kind, nodes, value, **kw):
            n = min(nodes, key=lambda x: x.start_byte)
            out.append(dict(kw, file=rel, line=n.start_point[0] + 1, kind=kind, value=value, by=name, at=at))

        def texts(cap):
            return [clean(_text(n)) for n in sorted(caps.get(cap) or [], key=lambda x: x.start_byte)]
        for cap, nodes in caps.items():
            if cap.startswith("_") or not nodes:
                continue
            m = OPEN.match(cap)
            if m:
                fact("fact", nodes, " → ".join(texts(cap)), name=m.group(1))
            elif DATA.match(cap):
                for n in nodes:
                    fact("data", [n], "%s:%s" % (DATA.match(cap).group(1), clean(_text(n))))
            elif cap == "route.path":
                ms = [x.upper() for x in texts("route.method")] or ["GET"]
                for n in nodes:
                    path = clean(_text(n))
                    lab = "%s %s" % (",".join(ms), path)
                    fact("route", [n], lab, entry={"kind": "route", "label": lab, "routes": [[ms, path]]},
                         **({"handler": texts("route.handler")[0]} if caps.get("route.handler") else {}))
            elif cap == "entry":
                lab = (texts("entry.label") or [None])[0]
                fact("entry", nodes, lab or "", entry={"kind": "main", "label": lab} if lab else {"kind": "main"})
            elif cap == "test":
                fact("test", nodes, "", entry={"kind": "test"})
            elif cap in ("call", "ref"):
                for n in nodes:
                    fact(cap, [n], clean(_text(n)))
            elif cap in ("error.code", "error.abort"):
                for n in nodes:
                    v = clean(_text(n))
                    if v.isdigit():
                        fact("abort" if cap == "error.abort" else "code", [n], v)
            elif cap == "link.form":
                ms = [x.upper() for x in texts("link.form.method")] or ["POST"]
                for n in nodes:
                    fact("link", [n], clean(_text(n)), link="form", method=ms[0])
            elif cap.startswith("link.") and cap[5:] in LINKS:
                for n in nodes:
                    fact("link", [n], clean(_text(n)), link=cap[5:])
            elif cap in ("asset", "asset.css_var"):
                for n in nodes:
                    v = clean(_text(n))
                    if cap == "asset":
                        fact("link", [n], v, link="asset")
                    else:
                        fact("data", [n], "css:" + v)
        return out

    def python(self, rd, name, mine, facts):
        """Run the reader's Python half: facts(files, found, ctx) on the facts so far of its files."""
        fname, src = rd["python"]
        sel = set(mine)
        found = [f for f in facts if f.get("file") in sel]
        rest = [f for f in facts if f.get("file") not in sel]
        ctx = Ctx(self, rd)
        ctx._added = []
        try:
            mod = {"__name__": "aic_reader_" + re.sub(r"\W", "_", name), "__file__": fname}
            exec(compile(src, fname, "exec"), mod)
            fn = mod.get("facts")
            if not callable(fn):
                raise RuntimeError("reader.py has no facts(files, found, ctx)")
            work = [{k: v if v is None or isinstance(v, SCALARS) else copy.deepcopy(v) for k, v in f.items()}
                    if isinstance(f, dict) else copy.deepcopy(f) for f in found]  # (its own: a failed half changes none)
            got = fn({r: self.files[r] for r in mine}, work, ctx)
            got = work if got is None else got
            if not isinstance(got, list):
                raise RuntimeError("facts() returned %s, not a list" % type(got).__name__)
            seen = {id(g) for g in got}
            got = got + [f for f in ctx._added if id(f) not in seen]
        except Exception as e:
            tb = [x for x in traceback.extract_tb(e.__traceback__) if x.filename == fname]
            self.errors.append({"reader": name, "error": "%s%s: %s" % (
                fname, ":%d" % tb[-1].lineno if tb else "", "%s: %s" % (type(e).__name__, e))})
            return facts
        ok = []
        for f in got:
            if isinstance(f, dict) and f.get("file") in self.files and isinstance(f.get("kind"), str):
                f.setdefault("by", name)
                f.setdefault("at", fname)
                f["value"] = str(f.get("value", ""))
                ok.append(f)
            else:
                self.errors.append({"reader": name, "error": "%s: a fact left out (no known file or kind): %r" % (
                    fname, f)[:300]})
        return rest + ok

    # -- facts -> records -----------------------------------------------------
    def target(self, f, sym):
        """The unit id a call / ref fact names (`to`: a unit, or a ref's project file; else its value by name: a
        unit of that name in its file, else the one unit of the language with it) and whether it was found by name
        only."""
        rel = f["file"]
        if f.get("to"):
            t = f["to"]
            ok = t in self.recs or t in self.files or f["kind"] == "ref" and t in self.pathset
            return (t, f.get("guessed", False)) if ok else (None, False)
        m = split.LAST.search(f["value"][-200:])
        if not m:
            return None, False
        hits = self.names.get((self.langs.get(rel), m.group(1))) or set()
        here = [i for i in hits if i.startswith(rel + ":")]
        if len(here) == 1:
            return here[0], False
        if len(hits) == 1:
            return next(iter(hits)), True
        return None, False

    def assemble(self, facts):
        per = {}
        for f in facts:
            rel = f["file"]
            sym = f["unit"] if isinstance(f.get("unit"), str) else self.owner(rel, int(f.get("line") or 0))
            if f["kind"] == "route" and f.get("handler"):
                h = self.names.get((self.langs.get(rel), f["handler"])) or set()
                h = [i for i in h if i.startswith(rel + ":")]
                if len(h) == 1:
                    sym = h[0][len(rel) + 1:]
            uid = "%s:%s" % (rel, sym) if sym else rel
            if uid not in self.recs:
                if sym and rel in self.units:
                    continue  # (a symbol the file has no unit for)
                uid = rel
                self.recs.setdefault(rel, {"id": rel, "file": rel, "symbol": "", "qual": "", "lang": self.langs[rel],
                                           "pieces": [], "whole": True, "calls": [], "error_calls": [],
                                           "deferred": [], "data": [], "refs": [], "errors": 0})
            per.setdefault(uid, []).append(f)
        for uid, rec in self.recs.items():
            fs = per.get(uid, [])
            calls, refs, guessed, data, codes, aborts, links, opn, why = set(), set(), set(), set(), set(), set(), \
                [], [], []
            errs, uses, seen = set(), set(), set()  # (seen: the links, facts and whys so far)
            entry = None
            for f in fs:
                k, v = f["kind"], f["value"]
                shown = None
                if k in ("call", "ref", "use"):
                    t, g = self.target(f, rec["symbol"])
                    if t is None or t == uid:
                        continue
                    (uses if k == "use" else refs if k == "ref" else errs if f.get("error") else calls).add(t)
                    if g and k == "call":
                        guessed.add(t)
                    shown = "%s %s" % ("on error calls" if k == "call" and f.get("error") else k + "s", t)
                elif k in ("entry", "test", "route"):
                    e = dict(f.get("entry") or {"kind": "main" if k == "entry" else k})
                    if not e.get("label"):
                        e["label"] = ("test " if k == "test" else "main ") + (rec["symbol"] or rec["file"])
                    if entry is None or f.get("override"):  # (a later reader may replace an entry: override)
                        entry = e
                    shown = "entry [%s]" % e["label"]
                elif k == "data":
                    data.add(v)
                    shown = "data " + v
                elif k in ("code", "abort") and str(v).isdigit():
                    codes.add(int(v))
                    if k == "abort":
                        aborts.add(int(v))
                    shown = "codes %s%s" % (v, " (abort)" if k == "abort" else "")
                elif k == "link":
                    x = {"kind": str(f.get("link") or "file"), "value": v}
                    if f.get("method"):
                        x["method"] = str(f["method"]).upper()
                    if ("link", x["kind"], v, x.get("method")) not in seen:
                        seen.add(("link", x["kind"], v, x.get("method")))
                        links.append(x)
                    shown = "link %s %s" % (x["kind"], v)
                elif k == "fact":
                    x = {"kind": str(f.get("name") or "fact"), "value": v}
                    if ("fact", x["kind"], v) not in seen:
                        seen.add(("fact", x["kind"], v))
                        opn.append(x)
                    shown = "%s: %s" % (x["kind"], v)
                if shown:
                    w = {"fact": shown, "by": f.get("by"), "at": f.get("at")}
                    try:
                        new = ("why", shown, w["by"], w["at"]) not in seen
                        seen.add(("why", shown, w["by"], w["at"]))
                    except TypeError:  # (a by / at a Python half gave that is no string)
                        new = w not in why
                    if new:
                        why.append(w)
            rec["calls"], rec["refs"] = sorted(calls), sorted(refs)
            if errs:
                rec["error_calls"] = sorted(errs)
            if uses:
                rec["uses"] = sorted(uses)
            if guessed:
                rec["guessed"] = sorted(guessed)
            else:
                rec.pop("guessed", None)
            rec["data"] = sorted(data)
            if entry:
                rec["entry"] = entry
            else:
                rec.pop("entry", None)
            for k, v in (("codes", sorted(codes)), ("aborts", sorted(aborts)), ("links", links), ("facts", opn),
                         ("why", why)):
                if v:
                    rec[k] = v
                else:
                    rec.pop(k, None)


# -- the cache (JSON: never code; the user's private cache, never the project) --------------------------
def _inside(path, root):
    real, top = os.path.realpath(path), os.path.realpath(root)
    return real == top or real.startswith(top.rstrip(os.sep) + os.sep)


def load_cache(path, version, root=None):
    """{key: split} a run saved, or {}: a regular file of this user's, writable by no one else, in such a
    directory, never inside the project (checked on the open file: no symlink is followed)."""
    if not path or root and _inside(path, root):
        return {}
    try:
        d = os.stat(os.path.dirname(os.path.abspath(path)))
        if d.st_uid != os.getuid() or d.st_mode & 0o022:
            return {}
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return {}
    try:
        st = os.fstat(fd)
        if not (stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o022):
            return {}
        with os.fdopen(fd, "rb") as f:
            fd = None
            got = json.loads(f.read().decode("utf-8"))
        return got["files"] if isinstance(got, dict) and got.get("version") == version and \
            isinstance(got.get("files"), dict) else {}
    except (OSError, ValueError, KeyError):
        return {}
    finally:
        if fd is not None:
            os.close(fd)


def _json(v):
    try:
        json.dumps(v)
        return True
    except (TypeError, ValueError):
        return False


def _touch(path):
    """A cache kept as it is still counts as used (aic prunes the ones untouched for days)."""
    try:
        if os.utime in os.supports_follow_symlinks:
            os.utime(path, follow_symlinks=False)
        else:
            os.utime(path)
    except OSError:
        pass


def split_keys(files):
    """The split cache's keys of `files` ({rel: text}): what save_cache keeps of it."""
    return {"%s %s %s" % (split.CACHE_TAG, rel, hashlib.sha1(t.encode("utf-8", "replace")).hexdigest())
            for rel, t in files.items()}


def save_cache(path, version, cache, files):
    """Save `cache` (a split cache: only the keys of `files`; files None: every key, a memo; a value that is not
    JSON is left out)."""
    keep = split_keys(files) if files is not None else set(cache)
    got = {k: v for k, v in cache.items() if k in keep}
    try:
        text = json.dumps({"version": version, "files": got})
        # (dumps, not dump: json.dump encodes in Python, dumps in C; seconds on a big project's memo)
    except (TypeError, ValueError):  # (once, then key by key: a reader's memo may hold what JSON cannot)
        text = json.dumps({"version": version, "files": {k: v for k, v in got.items() if _json(v)}})
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-readers-")  # (0600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def main():
    t0 = time.time()
    req = json.load(sys.stdin)
    root = req.get("root")
    path = req.get("cache")
    cache = load_cache(path, req.get("version"), root) if path else {}
    had = set(cache)
    eng = Engine(req)
    eng.memo = load_cache(path + ".memo", req.get("version"), root) if path else {}
    had_memo = set(eng.memo)
    doc = eng.run(cache)
    if path and not (root and _inside(path, root)):
        try:  # (only what changed is written again: a new split, a file gone, a memo set)
            keep = split_keys(eng.files)
            if {k for k in cache if k in keep} != had:
                save_cache(path, req.get("version"), cache, eng.files)
            else:
                _touch(path)
            memo = {k: v for k, v in eng.memo.items() if k in eng.memo_used and v}
            if set(memo) != had_memo or any(getattr(v, "dirty", False) for v in memo.values()):
                save_cache(path + ".memo", req.get("version"), memo, None)
            else:
                _touch(path + ".memo")
        except OSError:
            pass
    doc["seconds"] = round(time.time() - t0, 2)
    sys.stdout.write(json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False))  # (C, as above)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
