"""Reader extensions and aic's readers engine (aic/readers/: its author guide is aic/readers/README.md).

aic stays stdlib-only: the engine (aic/readers/engine.py: tree-sitter and tree-sitter-language-pack) runs as a
subprocess with the python of its own venv, ${XDG_DATA_HOME:-~/.local/share}/aic/readers-venv, which `aic init`
creates (ensure_venv). It reads the files in the languages of aic/readers/queries/languages.json (Rust, GDScript,
Godot scenes, Java, C#, ...): their units (a base layer, the same rules for every language) and the facts of the
reader extensions active on them. Python too, by the built-in extensions python and flask (aic's own ast
reader was deleted after their parity: tests/test_golden.py). Without the venv those files stay one unit each
and `notice` says why; compiling an index that has Python then refuses (python_missing). JS/TS/C/Go/shell are
read by aiblob's analyzer (foreign.py), for now, or by the engine (aiblob's analyzer moved into it: built-in
extensions javascript, c, go, shell, express, go-http, go-cli) when foreign.choose says so (the parity switch).

An extension is a directory: reader.json (its language, what it extends, when it is active), query files whose
capture names are the facts, an optional reader.py (facts(files, found, ctx)) and samples/. Built-in ones are in
aic/readers/builtin/, the user's in ${XDG_CONFIG_HOME:-~/.config}/aic/readers/ (a user one overrides a
built-in of the same name); never in a project. User directories and files must be the user's own and not
writable by anyone, else they are refused (they are code aic runs). `.aic/settings.json` may switch one on or
off: {"readers": {"godot": false}}.

Nothing of this is kept in the project: the engine's answer (JSON, keyed by the engine, its packages, the active
extensions' files and every file sent) and its per-file split cache (JSON) are in the user's private cache,
${XDG_CACHE_HOME:-~/.cache}/aic/readers/. See PROTOCOL.md "Concepts".
"""
import difflib
import fnmatch
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import time

from . import foreign, graph, paths, style

TOP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "readers")
BUILTIN = os.path.join(TOP, "builtin")
ENGINE = os.path.join(TOP, "engine.py")
REQUIREMENTS = os.path.join(TOP, "requirements.txt")
FORMAT = 1  # the engine.py FORMAT this reader knows
TIMEOUT = foreign.TIMEOUT
FAILURE_TTL = foreign.FAILURE_TTL
MANIFEST = "reader.json"
PYTHON_HALF = "reader.py"
EXPECTED = "expected.json"
NAME = re.compile(r"[a-z][a-z0-9_-]{0,39}\Z")
NOT_ENGINE = {"py", "pyi", "html", "htm"}
NOT_SET_UP = "Python is read by the readers engine, which isn't set up: run `aic init` (downloads tree-sitter, once)"
# what reads these languages while foreign.READER is aiblob (`aic readers`, `aic graph --why`); with "engine": the
# engine (aic/readers/analyzer/)
ELSEWHERE = {"javascript": "aiblob (temporary)", "typescript": "aiblob (temporary)", "tsx": "aiblob (temporary)",
             "c": "aiblob (temporary)", "go": "aiblob (temporary)", "bash": "aiblob (temporary)"}
OTHER_LANGS = {"py": "python", "js": "javascript", "mjs": "javascript", "cjs": "javascript", "jsx": "javascript",
               "ts": "typescript", "mts": "typescript", "cts": "typescript", "tsx": "tsx", "c": "c", "h": "c",
               "go": "go", "sh": "bash", "bash": "bash"}
# import-like statements of the common languages: the module or package each names (detect.imports)
IMPORTS = [re.compile(p, re.M) for p in (
    r"^\s*from\s+([\w.]+)\s+import\b", r"^\s*import\s+(?:static\s+)?([\w.]+)",  # Python; Java, Kotlin, Scala, Swift
    r"""\bimport\s[^'"\n;]*?from\s*['"]([^'"]+)['"]""", r"""^\s*import\s+['"]([^'"]+)['"]""",  # JS/TS, Dart, Go
    r"""\brequire(?:_relative|_once)?\s*\(?\s*['"]([^'"]+)['"]""",  # Ruby, Lua, Node, PHP
    r"^\s*(?:pub\s+)?(?:use|extern\s+crate)\s+([\w:\\]+)",  # Rust, PHP
    r"^\s*using\s+(?:static\s+)?([\w.]+)\s*;",  # C#
    r"""^\s*#\s*include\s*[<"]([^>"]+)[>"]""",  # C, C++
    r"^\s*(?:alias|import|use|require)\s+([A-Z][\w.]*)",  # Elixir
    r"""\b(?:pre)?load\(\s*["']([^"']+)["']""", r"""^\s*extends\s+["']([^"']+)["']""")]  # GDScript
GO_IMPORTS = re.compile(r"^\s*import\s*\(([^)]*)\)", re.M)  # Go's `import ( "net/http" \n chi "github.com/..." )`
notice = None  # why the last export() left files as one unit each, or what failed (None: nothing to say)
errors = []  # [{reader, error}] of the last export
# why the last export() could not read the project's Python (no engine, or it failed), or None: then a compile
# must not touch an index (each Python file would be one unit: every Python unit id of the index would change)
refusal = None
_said = set()
_last = {}  # realpath(root) -> the active extensions' fingerprint of its last export (graph.signature)


def say():
    """Print `notice` on stderr, once per command (process)."""
    if notice and notice not in _said:
        _said.add(notice)
        st = style.Style(sys.stderr)
        for line in notice.split("\n"):
            head, sep, rest = line.partition(": ")
            sys.stderr.write(st("warning", head) + sep + st.auto(style.printable(rest)) + "\n")


# -- where things are ---------------------------------------------------------
def _xdg(var, default):
    base = os.environ.get(var) or ""
    return base if os.path.isabs(base) else os.path.join(os.path.expanduser("~"), default)


def user_dir():
    """The user's extensions: ${XDG_CONFIG_HOME:-~/.config}/aic/readers (a relative XDG_* is ignored)."""
    return os.path.join(_xdg("XDG_CONFIG_HOME", ".config"), "aic", "readers")


def venv_dir():
    return os.path.join(_xdg("XDG_DATA_HOME", os.path.join(".local", "share")), "aic", "readers-venv")


def venv_python():
    return os.path.join(venv_dir(), "bin", "python")


def cache_dir():
    return os.path.join(_xdg("XDG_CACHE_HOME", ".cache"), "aic", "readers")


def _stem(root):
    return os.path.join(cache_dir(), hashlib.sha256(os.path.realpath(root).encode("utf-8")).hexdigest())


def _short(p):
    """A path as `aic readers` shows it: ~ for the home directory, `aic/readers/...` for a built-in."""
    top = os.path.dirname(os.path.dirname(TOP))
    if p.startswith(TOP + os.sep):
        return os.path.relpath(p, top)
    home = os.path.expanduser("~")
    return "~" + p[len(home):] if p == home or p.startswith(home + os.sep) else p


# -- languages ----------------------------------------------------------------
_langs = []


def languages():
    """{extension: grammar} of the engine's languages (queries/languages.json; {} when unreadable)."""
    if not _langs:
        try:
            with open(os.path.join(TOP, "queries", "languages.json"), encoding="utf-8") as f:
                got = json.load(f)
            _langs.append({str(e).lower(): g for g, exts in got.items() for e in exts
                           if str(e).lower() not in NOT_ENGINE})
        except (OSError, ValueError, AttributeError, TypeError):
            _langs.append({})
    return _langs[0]


def _ext(rel):
    base = rel.rsplit("/", 1)[-1]
    return base.rsplit(".", 1)[-1].lower() if "." in base else ""


def grammar(rel):
    """The engine grammar of a file, by its extension (None: the engine does not read it; JS/TS/C/Go/shell only
    when foreign.READER is "engine")."""
    g = languages().get(_ext(rel))
    return None if g in ELSEWHERE and foreign.READER != "engine" else g


def is_python(rel, text):
    return rel.endswith(".py") or graph.python_script(rel, text)


def engine_reads(rel, text):
    """Is this a file for the engine? (Python, or a language of its that aiblob does not read)"""
    if is_python(rel, text):
        return True
    if foreign.READER == "engine":  # (an extensionless shell script too)
        return grammar(rel) is not None or foreign.wanted(rel, text)
    return grammar(rel) is not None and not foreign.wanted(rel, text)


def language(rel, text):
    """A file's language, as reader.json names it: an engine grammar, `python`, or aiblob's languages."""
    if rel.endswith(".py") or graph.python_script(rel, text):
        return "python"
    if engine_reads(rel, text):
        return grammar(rel) or "bash"  # (no extension: a shell script, foreign.wanted)
    if foreign.wanted(rel, text):
        return OTHER_LANGS.get(_ext(rel), "bash")
    return None


def engine_version():
    """FORMAT and a hash of the engine's sources, its requirements and every file under queries/ (its path,
    NUL, its bytes): any change to the base layer changes it."""
    h = hashlib.sha1()
    for name in ("engine.py", "split.py", "requirements.txt") + tuple(
            "analyzer/" + n for n in sorted(os.listdir(os.path.join(TOP, "analyzer"))) if n.endswith(".py")):
        try:
            with open(os.path.join(TOP, name), "rb") as f:
                h.update(f.read())
        except OSError:
            h.update(b"-")
    top = os.path.join(TOP, "queries")
    for rel in sorted(os.path.relpath(os.path.join(d, n), top).replace(os.sep, "/")
                      for d, _, ns in os.walk(top) for n in ns):
        with open(os.path.join(top, rel), "rb") as f:
            h.update(rel.encode("utf-8") + b"\0" + f.read())
    return "%d-%s" % (FORMAT, h.hexdigest()[:12])


def packages():
    """The tree-sitter packages in the venv, as `name version` ([] when there is no venv)."""
    out = []
    for p in sorted(glob.glob(os.path.join(venv_dir(), "lib", "python*", "site-packages", "tree_sitter*.dist-info"))):
        name, _, ver = os.path.basename(p)[:-len(".dist-info")].partition("-")
        out.append("%s %s" % (name.replace("_", "-"), ver))
    return out


def pins():
    """[(package, version)] of requirements.txt."""
    out = []
    for line in paths.read_text(REQUIREMENTS).splitlines():
        m = re.match(r"\s*([\w.-]+)==([\w.]+)", line)
        if m:
            out.append((m.group(1), m.group(2)))
    return out


def status():
    """The engine: {venv, python (is it there), packages, missing pins, version}."""
    have = set(packages())
    return {"venv": venv_dir(), "python": os.access(venv_python(), os.X_OK), "packages": sorted(have),
            "missing": ["%s %s" % p for p in pins() if "%s %s" % p not in have], "version": engine_version()}


# -- extensions ---------------------------------------------------------------
def unsafe(p):
    """Why aic won't load `p` (a user extension's directory or file), or None: it must be the user's own and
    not writable by anyone (they are code aic runs, as `aic run` checks the start file)."""
    try:
        st = os.stat(p)
    except OSError as e:
        return str(e)
    if st.st_uid != os.getuid():
        return "belongs to another user (uid %d)" % st.st_uid
    if st.st_mode & 0o002:
        return "can be written by anyone (`chmod o-w %s` if you trust it)" % _short(p)
    return None


def _manifest(d, files):
    """reader.json's fields, checked: -> (languages, extends, detect) or raises ValueError."""
    try:
        m = json.loads(files[MANIFEST])
    except KeyError:
        raise ValueError("no %s" % MANIFEST)
    except ValueError as e:
        raise ValueError("%s: %s" % (MANIFEST, e))
    if not isinstance(m, dict):
        raise ValueError("%s is not an object" % MANIFEST)
    langs = m.get("language")
    langs = [langs] if isinstance(langs, str) else langs
    if langs is not None and not (isinstance(langs, list) and all(isinstance(x, str) and x for x in langs)):
        raise ValueError('"language" is a name or a list of names')
    ext = m.get("extends")
    if ext is not None and not (isinstance(ext, str) and ext):
        raise ValueError('"extends" is a name')
    det = m.get("detect") or {}
    if not isinstance(det, dict) or any(k not in ("imports", "files", "package") or not isinstance(v, list) or not all(
            isinstance(x, str) for x in v) for k, v in det.items()):
        raise ValueError('"detect" is {"imports": [...], "files": [...], "package": [...]}')
    unknown = sorted(set(m) - {"language", "extends", "detect", "description"})
    if unknown:
        raise ValueError("%s: unknown field %s" % (MANIFEST, ", ".join(unknown)))
    return langs, ext, {k: v for k, v in det.items() if v}


def _load(name, d, source):
    """One extension directory -> its record (with "error" when it can't be used)."""
    r = {"name": name, "dir": d, "source": source, "languages": [], "extends": None, "detect": {}, "files": {},
         "hash": None, "description": ""}
    try:
        for f in sorted(os.listdir(d)):
            p = os.path.join(d, f)
            if f == MANIFEST or f == PYTHON_HALF or f.endswith(".scm"):
                why = unsafe(p) if source == "user" else None
                if why:
                    raise ValueError("%s %s" % (_short(p), why))
                with open(p, encoding="utf-8") as fh:
                    r["files"][f] = fh.read()
        h = hashlib.sha1()
        for f in sorted(r["files"]):
            h.update(f.encode() + b"\0" + r["files"][f].encode("utf-8") + b"\0")
        r["hash"] = h.hexdigest()[:12]
        r["languages"], r["extends"], r["detect"] = _manifest(d, r["files"])
        r["description"] = str((json.loads(r["files"][MANIFEST]) or {}).get("description") or "")
    except (OSError, UnicodeDecodeError, ValueError) as e:
        r["error"] = str(e)
    return r


def discover():
    """Every extension: -> ({name: record} in order (one after what it extends), refused [(path, why)],
    overridden [name]: built-ins a user extension of the same name replaces)."""
    found, refused, overridden = {}, [], []
    for source, base in (("built-in", BUILTIN), ("user", user_dir())):
        if not os.path.isdir(base):
            continue
        if source == "user":
            why = unsafe(base)
            if why:
                refused.append((_short(base), why))
                continue
        for name in sorted(os.listdir(base)):
            d = os.path.join(base, name)
            if not os.path.isdir(d) or name.startswith("."):
                continue
            if not NAME.match(name):
                refused.append((_short(d), "is not a reader name (a-z, 0-9, - and _, starting with a letter)"))
                continue
            why = unsafe(d) if source == "user" else None
            if why:
                refused.append((_short(d), why))
                continue
            if name in found:
                overridden.append(name)
            found[name] = _load(name, d, source)
    return _order(found), refused, overridden


def _order(found):
    """Parents first; an unknown `extends` (no extension, no engine language) or a cycle is an error.
    An extension that extends another and names no language has its languages."""
    langs = set(languages().values()) | set(ELSEWHERE) | {"python"}
    out, state = {}, {}

    def visit(n, chain):
        r = found[n]
        if n in out or state.get(n) == "seen":
            return
        state[n] = "seen"
        p = r.get("extends")
        if not r.get("error") and p and p not in found and p not in langs:
            r["error"] = 'extends "%s": no such reader or language' % p
        elif not r.get("error") and p in found:
            if p in chain:
                r["error"] = "extends itself (through %s)" % " -> ".join(chain + [n])
            else:
                visit(p, chain + [n])
                if found[p].get("error"):
                    r["error"] = 'extends "%s", which has an error' % p
                elif not r["languages"]:
                    r["languages"] = list(found[p]["languages"])
        if not r.get("error") and not r["languages"]:
            r["languages"] = [p] if p in langs else []
            if not r["languages"]:
                r["error"] = 'no "language" in %s' % MANIFEST
        out[n] = r
    for n in found:
        visit(n, [])
    return out


def imports(text):
    """The modules / packages a file's import-like statements name (IMPORTS: most languages, by regex)."""
    out = set()
    for rx in IMPORTS:
        out.update(m.group(1) for m in rx.finditer(text))
    for m in GO_IMPORTS.finditer(text):
        out.update(re.findall(r'"([^"\n]+)"', m.group(1)))
    return out


def _imports(want, mods):
    """The entries of `want` that one of `mods` is (or is inside: flask.views, flask/x, flask::x)."""
    return sorted(w for w in want for m in mods if m == w or m.startswith(w) and m[len(w)] in "./:\\")


def settings(root):
    """.aic/settings.json's "readers": {name: True|False} (a switch only; anything else is ignored)."""
    s = paths.read_json(os.path.join(paths.aic_dir(root), "settings.json"), {}) if root else {}
    r = s.get("readers") if isinstance(s, dict) else None
    return {str(k): v for k, v in r.items() if isinstance(v, bool)} if isinstance(r, dict) else {}


def _deps(root, texts):
    """{dependency name: [package.json files naming it]} (dependencies, dev, peer, optional)."""
    out = {}
    for rel, t in texts.items():
        if rel.rsplit("/", 1)[-1] != "package.json":
            continue
        try:
            doc = json.loads(t)
        except ValueError:
            continue
        for k in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
            for name in (doc.get(k) or {}) if isinstance(doc, dict) and isinstance(doc.get(k), dict) else ():
                out.setdefault(name, []).append(rel)
    return out


def activate(root, texts, found=None, rels=None):
    """Which extensions are active on which files, and why: {name: {state, files, why}}. state: active,
    inactive (detect matched nothing), off (settings), waiting (its language is not read by the engine yet),
    error. `rels`: every file of the project (marker files need not be texts); default: those of texts."""
    found = discover()[0] if found is None else found
    rels = set(texts) if rels is None else set(rels)
    sw = settings(root)
    deps = None
    lang_of = {r: language(r, t) for r, t in texts.items()}
    out = {}
    for name, r in found.items():
        if r.get("error"):
            out[name] = {"state": "error", "files": [], "why": r["error"]}
            continue
        mine = sorted(rel for rel, lg in lang_of.items() if lg in r["languages"])
        p = r["extends"] if r["extends"] in found else None
        why, files = [], []
        if sw.get(name) is False:
            out[name] = {"state": "off", "files": [], "why": "off in .aic/settings.json"}
            continue
        if p and out[p]["state"] != "active":
            out[name] = {"state": "inactive", "files": [], "why": "extends %s, which is not active" % p}
            continue
        if p:
            mine = [x for x in mine if x in set(out[p]["files"])]
        det = r["detect"]
        if sw.get(name) is True:
            files, why = mine, ["on in .aic/settings.json"]
        elif not det:
            files, why = mine, ["extends %s" % p if p else "every %s file (no detect)" % "/".join(r["languages"])]
        else:
            marks = sorted({x for pat in det.get("files", []) for x in rels
                            if fnmatch.fnmatch(x, pat) or x.rsplit("/", 1)[-1] == pat})
            if marks:
                files = mine
                why.append(", ".join(marks[:3]) + (" +%d more" % (len(marks) - 3) if len(marks) > 3 else ""))
            if det.get("package"):
                deps = _deps(root, texts) if deps is None else deps
                hit = [d for d in det["package"] if d in deps]
                if hit:
                    files = mine
                    why.append("%s: %s" % (deps[hit[0]][0], ", ".join(hit)))
            if det.get("imports") and not files:
                by = {}
                for rel in mine:
                    for w in _imports(det["imports"], imports(texts[rel])):
                        by.setdefault(w, []).append(rel)
                files = sorted({x for v in by.values() for x in v})
                for w, fs in sorted(by.items()):
                    why.append("%s import%s %s" % (", ".join(fs[:3]) + (" +%d more" % (len(fs) - 3) if len(fs) > 3
                                                                        else ""), "s" if len(fs) == 1 else "", w))
                thru = _through(mine, set(files), texts) if files else []
                if thru:
                    files = sorted(set(files) | set(thru))
                    why.append("%s through the project's own module%s" % (
                        ", ".join(thru[:3]) + (" +%d more" % (len(thru) - 3) if len(thru) > 3 else ""),
                        "" if len(thru) == 1 else "s"))
        if not files:
            out[name] = {"state": "inactive", "files": [], "why": "no file of its: " + _detect_text(det) if det
                         else "no %s file here" % "/".join(r["languages"])}
            continue
        engine = [x for x in files if engine_reads(x, texts[x])]
        state = "active" if engine else "waiting"
        out[name] = {"state": state, "files": files, "why": "; ".join(why) + ("" if engine else " (%s files: read by "
                     "%s, not the engine yet)" % ("/".join(r["languages"]), ELSEWHERE.get(r["languages"][0], "?")))}
    return out


def _py_module(rel, mod, tails):
    """The project file a Python import of `rel` names (`app.api` -> app/api/__init__.py, `.models`), the
    nearest one under an ancestor of rel's directory (a script's sys.path); None when it is not the project's."""
    if mod.startswith("."):
        level = len(mod) - len(mod.lstrip("."))
        pkg = rel.split("/")[:-1]
        if level - 1 > len(pkg):
            return None
        parts = pkg[:len(pkg) - (level - 1)] + [x for x in mod.lstrip(".").split(".") if x]
        mod = ".".join(parts)
        if not mod:
            return None
        here = ""
    else:
        here = rel.rsplit("/", 1)[0] + "/" if "/" in rel else ""
    want = mod.replace(".", "/")
    best, depth = None, -1
    for f in tails.get(want.rsplit("/", 1)[-1], ()):
        stem = f[:-12] if f.endswith("/__init__.py") else f[:-3]
        if stem == want:
            return f
        if stem.endswith("/" + want):
            base = stem[:-len(want)]
            if here.startswith(base) and len(base) > depth:
                best, depth = f, len(base)
    return best


def _through(mine, direct, texts):
    """The Python files of `mine` not in `direct` that import a module of the project in `direct` (`from app.api
    import bp`, app/api/__init__.py importing flask), or one that does, and so on (re-exports through any number
    of the project's modules; a cycle ends): a framework's code reached through the project's own package, as a
    blueprint's routes are."""
    tails = {}
    for f in mine:
        if f.endswith(".py"):
            stem = f[:-12] if f.endswith("/__init__.py") else f[:-3]
            tails.setdefault(stem.rsplit("/", 1)[-1], []).append(f)
    deps = {rel: {_py_module(rel, m, tails) for m in imports(texts[rel])} for rel in mine
            if rel not in direct and rel.endswith(".py")}
    got, more = set(direct), True
    while more:  # (each pass adds the importers of what it has: at most one pass per file)
        new = {rel for rel, ds in deps.items() if rel not in got and ds & got}
        got |= new
        more = bool(new)
    return sorted(got - set(direct))


def _detect_text(det):
    return "; ".join("%s %s" % (k, ", ".join(v)) for k, v in sorted(det.items()))


def fingerprint(root=None):
    """What graph.signature adds for the readers: the engine's version, its packages and the active extensions'
    file hashes in this project (from its last export in this process; none yet: none), and what reads
    JS/TS/C/Go/shell (foreign.READER)."""
    last = _last.get(os.path.realpath(root), "") if root else ""
    return "%s %s %s %s" % (engine_version(), ",".join(packages()), last, foreign.READER)


# -- running the engine -------------------------------------------------------
def _env():
    return foreign._env()  # (never the caller's API keys or tokens)


def run(req):
    """The engine's answer to `req` (engine.py's request). Raises RuntimeError."""
    try:
        p = subprocess.run([venv_python(), "-I", ENGINE], input=json.dumps(req), capture_output=True, text=True,
                           cwd=TOP, timeout=TIMEOUT, env=_env())
    except subprocess.TimeoutExpired:
        raise RuntimeError("no answer in %d s" % TIMEOUT)
    except (OSError, subprocess.SubprocessError) as e:
        raise RuntimeError(str(e))
    if p.returncode != 0:
        last = [l for l in p.stderr.strip().split("\n") if l.strip()]
        raise RuntimeError("exit %d: %s" % (p.returncode, last[-1] if last else "no message"))
    try:
        doc = json.loads(p.stdout)
    except ValueError:
        raise RuntimeError("its output is not JSON")
    if not isinstance(doc, dict) or not isinstance(doc.get("functions"), list):
        raise RuntimeError("its output has no functions")
    if doc.get("format") != FORMAT:
        raise RuntimeError("engine format %s, aic reads %d" % (doc.get("format"), FORMAT))
    return doc


def _request(found, act, code, texts, rels):
    rs = []
    for name, r in found.items():
        a = act.get(name) or {}
        if a.get("state") != "active":
            continue
        rs.append({"name": name, "source": r["source"], "hash": r["hash"], "languages": r["languages"],
                   "files": [x for x in a["files"] if x in code],
                   "queries": [[f, t] for f, t in sorted(r["files"].items()) if f.endswith(".scm")],
                   "python": [PYTHON_HALF, r["files"][PYTHON_HALF]] if PYTHON_HALF in r["files"] else None})
    req = {"files": {r: texts[r] for r in code}, "paths": sorted(rels), "readers": rs, "version": engine_version(),
           "langs": {r: "python" if is_python(r, texts[r]) else "bash" for r in code if not r.endswith(".py") and (
                     is_python(r, texts[r]) or not grammar(r))}}
    if any(grammar(r) in ELSEWHERE or not grammar(r) and not is_python(r, texts[r]) for r in code):
        # what tells aiblob's analyzer how JS/TS/C/Go/shell runs (foreign.py sent aiblob the same)
        req["context"] = {r: t for r, t in texts.items() if r.rsplit("/", 1)[-1] in foreign.CONTEXT_NAMES
                          or _ext(r) in ("html", "htm")}
    return req


def export(root, texts, rels=None):
    """{rel: [function record]} for the files of `texts` ({rel: text}) the engine reads, from the cache or a
    run; {} when there are none, the venv is absent or the engine failed (then `notice` says why; a failure is
    remembered for the same files and engine, so a hanging run does not hold every command). `rels`: every
    file of the project (for marker files), default those of texts."""
    global notice, errors, refusal
    notice, errors, refusal = None, [], None
    code = sorted(r for r, t in texts.items() if engine_reads(r, t))
    real = os.path.realpath(root)
    _last[real] = ""
    if not code:
        return {}
    pys = [r for r in code if is_python(r, texts[r])]
    fallback = " and ".join(x for x in ("%d Python files" % len(pys) if pys else "", "%d files in other languages" % (
        len(code) - len(pys)) if len(code) > len(pys) else "") if x) + " stay one unit each"
    found, refused, _ = discover()
    act = activate(root, texts, found, rels)
    req = _request(found, act, code, texts, rels or texts)
    _last[real] = " ".join("%s=%s" % (x["name"], x["hash"]) for x in req["readers"])
    lines = ["aic: reader extension %s refused: %s" % (p, why) for p, why in refused]
    if not os.access(venv_python(), os.X_OK):
        refusal = NOT_SET_UP if pys else None
        notice = "\n".join(lines + ["aic: %s: the readers engine is not set up (`aic init` sets it up; it "
                                    "downloads tree-sitter from PyPI)" % fallback])
        return {}
    h = hashlib.sha1(("%s %s\n" % (req["version"], ",".join(packages()))).encode())
    h.update(json.dumps([[x["name"], x["hash"], x["files"]] for x in req["readers"]]).encode())
    h.update(json.dumps(req["langs"], sort_keys=True).encode())
    for r in code + sorted(req.get("context") or ()):
        h.update(("%s\0%s\n" % (r, hashlib.sha1(texts[r].encode("utf-8")).hexdigest())).encode())
    key = h.hexdigest()
    path = _stem(root) + ".json"
    old = foreign.read_private(path)
    old = old if isinstance(old, dict) and old.get("key") == key else {}
    if isinstance(old.get("doc"), dict):
        doc = old["doc"]
        foreign._touch(path, _stem(root) + ".split")
    elif old.get("error") and time.time() - (old.get("at") or 0) < FAILURE_TTL:
        doc, err = None, str(old["error"])
    else:
        try:
            doc = run(dict(req, root=os.path.abspath(root), cache=_stem(root) + ".split"))
            foreign.write_private(path, {"key": key, "doc": doc})
        except RuntimeError as e:
            doc, err = None, str(e)
            foreign.write_private(path, {"key": key, "error": err, "at": time.time()})
    if doc is None:
        refusal = "Python is read by the readers engine, which failed (%s): the index is left as it was" % err \
            if pys else None
        notice = "\n".join(lines + ["aic: %s: the readers engine failed (%s)" % (fallback, err)])
        return {}
    errors = [e for e in doc.get("errors") or [] if isinstance(e, dict)]
    lines += ["aic: reader %s: %s" % (e.get("reader"), e.get("error")) for e in errors]
    left = doc.get("unsplit")
    if isinstance(left, dict) and left.get("files"):
        lines.append("aic: %s files in other languages stay one unit each: %s" % (left["files"], left.get("why")))
    notice = "\n".join(lines) or None
    out, sent = {}, set(code)
    for rec in doc.get("functions") or []:
        if isinstance(rec, dict) and rec.get("file") in sent and isinstance(rec.get("pieces"), list):
            out.setdefault(rec["file"], []).append(rec)
    return out


# -- aic init -----------------------------------------------------------------
def ensure_venv(out=print):
    """Create the engine's venv and install its pinned packages, unless they are there (idempotent). `out`
    gets what is happening (it downloads from PyPI). -> True when the engine is ready."""
    s = status()
    if s["python"] and not s["missing"]:
        out("readers engine: ready (%s: %s)" % (_short(s["venv"]), ", ".join(s["packages"])))
        return True
    want = ", ".join("%s %s" % p for p in pins()[:2])
    out("readers engine: setting up %s (downloads %s and its grammars from PyPI, ~200 MB installed; once)"
        % (_short(venv_dir()), want))
    env = {k: v for k, v in os.environ.items() if not re.search(r"KEY|TOKEN|SECRET|PASSWORD|ANTHROPIC", k, re.I)}
    try:
        if not s["python"]:
            subprocess.run([sys.executable, "-m", "venv", venv_dir()], check=True, capture_output=True, text=True,
                           env=env, timeout=300)
        subprocess.run([venv_python(), "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r",
                        REQUIREMENTS], check=True, capture_output=True, text=True, env=env, timeout=1800)
    except subprocess.CalledProcessError as e:
        last = [l for l in (e.stderr or e.stdout or "").strip().split("\n") if l.strip()]
        out("readers engine: not set up (%s); code files (Python too) stay one unit each and an index with "
            "Python will not compile until `aic init` runs again" % (last[-1] if last else "exit %d" % e.returncode))
        return False
    except (OSError, subprocess.SubprocessError) as e:
        out("readers engine: not set up (%s); code files (Python too) stay one unit each and an index with "
            "Python will not compile until `aic init` runs again" % e)
        return False
    out("readers engine: ready (%s: %s)" % (_short(venv_dir()), ", ".join(status()["packages"])))
    return True


# -- aic readers --------------------------------------------------------------
def _project_texts(root):
    from . import concepts  # (it imports this module)
    texts, rels = {}, []
    for rel in concepts._files(root):
        rels.append(rel)
        t = concepts._text(os.path.join(root, rel))
        if t is not None:
            texts[rel] = t
    return texts, rels


def listing(root):
    """`aic readers`: the engine's status; each extension, active here or not and why; refused directories."""
    found, refused, overridden = discover()
    act = {}
    if root:
        foreign.choose(root)
        texts, rels = _project_texts(root)
        act = activate(root, texts, found, rels)
    rs = []
    for name, r in found.items():
        a = act.get(name) or {"state": "error" if r.get("error") else "available", "files": [],
                              "why": r.get("error") or ""}
        rs.append({"name": name, "source": r["source"], "dir": _short(r["dir"]), "languages": r["languages"],
                   "extends": r["extends"], "state": a["state"], "why": a["why"], "files": len(a["files"]),
                   "overrides": name in overridden, "description": r["description"]})
    unknown = sorted(set(settings(root)) - set(found)) if root else []
    return {"engine": status(), "root": root, "readers": rs, "refused": [list(x) for x in refused],
            "user_dir": _short(user_dir()), "unknown_settings": unknown}


STATE = {"active": "good", "waiting": "yellow", "inactive": "dim", "off": "dim", "available": "dim", "error": "error"}


def listing_text(r, st=style.PLAIN):
    e = r["engine"]
    lines = []
    if e["python"] and not e["missing"]:
        lines.append("%s %s  %s" % (st.pad("head", "engine:", 10), st("good", "ready"), st.aside(
            "%s (%s); version %s" % (_short(e["venv"]), ", ".join(e["packages"]), e["version"]))))
    else:
        lines.append("%s %s  %s" % (st.pad("head", "engine:", 10), st("warning", "not set up"), st.aside(
            "%s %s: `aic init` sets it up (it downloads tree-sitter from PyPI); until then code files (Python "
            "too) stay one unit each and an index with Python will not compile" % (
                _short(e["venv"]), "has no python" if not e["python"] else "lacks " + ", ".join(e["missing"])))))
    groups = [("active", ("active", "waiting")), ("not active", ("inactive", "off", "available")), ("broken", ("error",))]
    for title, states in groups:
        rs = [x for x in r["readers"] if x["state"] in states]
        if not rs:
            continue
        lines.append(st("head", title + ":"))
        for x in rs:
            src = x["source"] + (", overrides the built-in" if x["overrides"] else "")
            lines.append("  %s %s %s  %s" % (st.pad("bold", x["name"], 12), st.pad(STATE.get(x["state"], "dim"),
                                                                                    x["state"], 9),
                                             st.aside("%s%s [%s]" % ("/".join(x["languages"]) or "?",
                                                                     " extends " + x["extends"] if x["extends"] else "",
                                                                     src)),
                                             st.auto(x["why"]) if x["why"] else ""))
    if not r["readers"]:
        lines.append(st.aside("no reader extension (built-in: aic/readers/builtin; yours: %s)" % r["user_dir"]))
    for p, why in r["refused"]:
        lines.append("%s %s %s" % (st("error", "refused:"), st.path(p), why))
    for n in r["unknown_settings"]:
        lines.append("%s .aic/settings.json names reader %s: there is none" % (st("warning", "warning:"), st("bold", n)))
    if not r["root"]:
        lines.append(st.aside("(no .aic/ here or above: which are active is per project)"))
    lines.append(st.aside("yours: %s · `aic readers new NAME --language L` · `aic readers test`" % r["user_dir"]))
    return "\n".join(lines)


# -- aic readers new ----------------------------------------------------------
VOCABULARY = """\
; Query file of reader extension {name} ({language}): tree-sitter query patterns whose CAPTURE NAMES are facts.
; Each match's facts belong to the unit holding its first capture's line. Captures starting with _ are helpers.
;
;   @route.path [@route.method] [@route.handler]  a route: its path, methods (default GET), handler by name
;   @entry [@entry.label]                         an entry point (a main)
;   @test                                         a test
;   @call                                         a call, by name, to a unit of the language
;   @ref                                          a reference by name (a callback passed, a type used)
;   @data.<kind>                                  data it reads or writes: @data.table, @data.session, @data.config,
;                                                 @data.env, @data.file, ... (shown as kind:value)
;   @error.code / @error.abort                    a status code it can answer / abort with (digits)
;   @link.template / @link.file                   a template / project file it names (resolved by path)
;   @link.url_for                                 an endpoint it links to (url_for)
;   @link.form [@link.form.method]                a form action (resolved to the route)
;   @asset / @asset.css_var                       an asset url / a CSS variable
;   @fact.<name>                                  any other fact, shown as `<name>: value` in touch, hover, graph
;                                                 and the compile prompt (several in one match: joined with →)
;
; Example:  (call function: (identifier) @_f (#eq? @_f "emit") arguments: (arguments (string) @fact.emits))
"""


def scaffold(name, lang, extends=None):
    """`aic readers new`: a new extension in the user's directory. -> its directory. Raises ValueError."""
    if not NAME.match(name or ""):
        raise ValueError("%r is not a reader name (a-z, 0-9, - and _, starting with a letter)" % name)
    grammars = sorted(set(languages().values()) | {"python"})
    if lang not in grammars:
        raise ValueError("%r is not a language of the engine (%s)" % (lang, ", ".join(grammars)))
    base = user_dir()
    d = os.path.join(base, name)
    if os.path.exists(d):
        raise ValueError("%s exists already" % _short(d))
    os.makedirs(base, mode=0o700, exist_ok=True)
    why = unsafe(base)
    if why:
        raise ValueError("%s %s" % (_short(base), why))
    os.mkdir(d, 0o700)
    os.mkdir(os.path.join(d, "samples"), 0o700)
    ext = "py" if lang == "python" else sorted(e for e, g in languages().items() if g == lang)[0]
    man = {"language": lang, "detect": {"imports": [], "files": [], "package": []}}
    if extends:
        man["extends"] = extends
    files = {MANIFEST: json.dumps(man, indent=2) + "\n", "%s.scm" % lang: VOCABULARY.format(name=name, language=lang),
             os.path.join("samples", "sample." + ext): "", os.path.join("samples", EXPECTED): "[]\n"}
    for rel, text in files.items():
        p = os.path.join(d, rel)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
    return d


# -- aic readers test ---------------------------------------------------------
def _samples(r):
    """The sample projects of an extension: samples/ and each directory under it that has expected.json."""
    top = os.path.join(r["dir"], "samples")
    return sorted(d for d, _, ns in os.walk(top) if EXPECTED in ns)


def _read_tree(d):
    out = {}
    for p, _, ns in os.walk(d):
        for n in ns:
            rel = os.path.relpath(os.path.join(p, n), d).replace(os.sep, "/")
            if n != EXPECTED and not any(x.startswith(".") for x in rel.split("/")):
                out[rel] = paths.read_text(os.path.join(p, n))
    return out


def facts_of(doc, name):
    """The facts reader `name` made, as `unit: fact` lines (sorted): what a sample's expected.json holds."""
    return sorted({"%s: %s" % (rec["id"], w["fact"]) for rec in doc.get("functions") or []
                   for w in rec.get("why") or [] if w.get("by") == name})


def test(name=None, update=False):
    """Run each sample of the extension `name` (default: all) through the engine and compare its facts with
    its expected.json (update: write them instead). -> [{name, sample, ok, facts, diff, errors}]."""
    if not os.access(venv_python(), os.X_OK):
        raise ValueError("the readers engine is not set up: `aic init` sets it up (it downloads tree-sitter)")
    was, foreign.READER = foreign.READER, "engine"  # (samples are read by the engine, JS/TS/C/Go/shell too)
    try:
        return _test(name, update)
    finally:
        foreign.READER = was


def _test(name, update):
    found, refused, _ = discover()
    if name and name not in found:
        why = [w for p, w in refused if p.rstrip("/").endswith("/" + name)]
        raise ValueError("no reader extension %r%s" % (name, " (refused: %s)" % why[0] if why else ""))
    out = []
    for n, r in found.items():
        if name and n != name:
            continue
        if r.get("error"):
            out.append({"name": n, "sample": "", "ok": False, "facts": 0, "diff": [], "errors": [r["error"]]})
            continue
        chain, p = [r], r["extends"]
        while p in found:
            chain.insert(0, found[p])
            p = found[p]["extends"]
        samples = _samples(r)
        if not samples:
            out.append({"name": n, "sample": "", "ok": False, "facts": 0, "diff": [],
                        "errors": ["no samples/ with an %s" % EXPECTED]})
            continue
        for s in samples:
            texts = _read_tree(s)
            code = sorted(x for x, t in texts.items() if engine_reads(x, t))
            act = {x["name"]: {"state": "active", "files": [f for f in code if language(f, texts[f]) in x["languages"]]}
                   for x in chain}
            req = _request({x["name"]: x for x in chain}, act, code, texts, texts)
            rel = os.path.relpath(s, r["dir"])
            try:
                doc = run(req)
            except RuntimeError as e:
                out.append({"name": n, "sample": rel, "ok": False, "facts": 0, "diff": [], "errors": [str(e)]})
                continue
            got = facts_of(doc, n)
            errs = ["%s: %s" % (e.get("reader"), e.get("error")) for e in doc.get("errors") or []]
            exp_path = os.path.join(s, EXPECTED)
            if update and not errs:
                paths.write_text(exp_path, json.dumps(got, indent=1, ensure_ascii=False) + "\n")
                os.chmod(exp_path, 0o600 if r["source"] == "user" else 0o644)
            want = paths.read_json(exp_path)
            if not (isinstance(want, list) and all(isinstance(x, str) for x in want)):
                errs.append("%s is not a list of `unit: fact` strings" % EXPECTED)
                want = []
            diff = list(difflib.unified_diff(sorted(want), got, "expected", "got", lineterm="", n=1))
            out.append({"name": n, "sample": rel, "ok": not diff and not errs, "facts": len(got), "diff": diff,
                        "errors": errs})
    return out


def test_text(res, st=style.PLAIN):
    lines = []
    for x in res:
        head = "%s %s%s" % (st("good", "ok") if x["ok"] else st("error", "FAIL"), st("bold", x["name"]),
                            " " + st.path(x["sample"]) if x["sample"] else "")
        lines.append(head + "  " + st.aside("(%d facts)" % x["facts"]))
        for e in x["errors"]:
            lines.append("  %s %s" % (st("error", "error:"), st.auto(style.printable(e))))
        for d in x["diff"]:
            name = "dim" if d.startswith(("---", "+++", "@@")) else "good" if d.startswith("+") else \
                "error" if d.startswith("-") else None
            lines.append("  " + (st(name, style.printable(d)) if name else style.printable(d)))
    n = sum(1 for x in res if not x["ok"])
    lines.append(st("error", "%d of %d samples failed" % (n, len(res))) if n else
                 st("good", "%d sample%s ok" % (len(res), "" if len(res) == 1 else "s")))
    return "\n".join(lines)


# -- aic graph --why ----------------------------------------------------------
def why(units, uid):
    """[{fact, by, at}] of what made unit uid's facts: the engine's records carry it per fact; other units
    name their reader."""
    u = units.get(uid) or {}
    rec = u.get("foreign")
    if rec and (grammar(u["file"]) or rec.get("lang") in ("python", "bash")):  # (the engine's; aiblob's are js, sh)
        return rec.get("why") or []
    if rec:
        return [{"fact": "*", "by": "aiblob", "at": "aiblob/export_graph.py (until the engine reads %s)"
                 % OTHER_LANGS.get(_ext(u["file"]), "it")}]
    if graph.is_template(uid):
        return [{"fact": "*", "by": "templates", "at": "aic/aic/markup.py"}]
    return []
