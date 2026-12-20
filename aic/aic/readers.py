"""Reader extensions and aic's readers engine (aic/readers/: its author guide is aic/readers/README.md).

aic stays stdlib-only: the engine (aic/readers/engine.py: tree-sitter and tree-sitter-language-pack) runs as a
subprocess with the python of its own venv, ${XDG_DATA_HOME:-~/.local/share}/aic/readers-venv, which `aic init`
creates (ensure_venv). It reads the files in the languages of aic/readers/queries/languages.json (Rust, GDScript,
Godot scenes, Java, C#, ...): their units (a base layer, the same rules for every language) and the facts of the
reader extensions active on them. Python too, by the built-in extensions python and flask (aic's own ast
reader was deleted after their parity: tests/test_golden.py). JS/TS, C, Go and shell too (extensionless scripts by
their shebang), by the analyzer in aic/readers/analyzer/ and the built-in extensions javascript, c, go, shell,
express, go-http, go-cli (tests/test_golden_foreign.py). Without the venv those files stay one unit each and
`notice` says why; compiling an index that has code in those languages then refuses (`refusal`).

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
import stat
import subprocess
import sys
import tempfile
import time

from . import graph, markup, paths, style

TOP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "readers")
BUILTIN = os.path.join(TOP, "builtin")
ENGINE = os.path.join(TOP, "engine.py")
REQUIREMENTS = os.path.join(TOP, "requirements.txt")
FORMAT = 1  # the engine.py FORMAT this reader knows
TIMEOUT = 120
FAILURE_TTL = 600  # s: a failed run is not retried before this, unless the files or the engine change
KEEP_DAYS = 30  # cache files not used for this long are removed when one is saved
# what the engine runs with: never the caller's API keys or tokens
ENV_KEEP = {"PATH", "HOME", "LANG", "TMPDIR", "TZ", "USER", "LOGNAME"}
MANIFEST = "reader.json"
PYTHON_HALF = "reader.py"
EXPECTED = "expected.json"
NAME = re.compile(r"[a-z][a-z0-9_-]{0,39}\Z")
NOT_ENGINE = {"py", "pyi", "html", "htm"}
NOT_SET_UP = "Code is read by the readers engine, which isn't set up: run `aic init` (downloads tree-sitter, once)"
# the grammars aic/readers/analyzer/ reads: a compile refuses without the engine, as for Python, and their requests
# carry the files that say how the code runs (CONTEXT_NAMES, pages)
ANALYZED = {"javascript", "typescript", "tsx", "c", "go", "bash"}
CONTEXT_NAMES = {"package.json", "go.mod"}
SHELLS = {"sh", "bash", "dash", "zsh", "ksh"}  # an extensionless file with one of these in its shebang: a script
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
# pattern -> the words a text must have for it to match at all: each group, one of its words (imports() skips a
# pattern whose words are not in the text: the same answer, without scanning the text with it)
_NEEDS = {r"^\s*from\s+([\w.]+)\s+import\b": (("from",), ("import",)), r"^\s*import\s+(?:static\s+)?([\w.]+)": (("import",),),
          r"""\bimport\s[^'"\n;]*?from\s*['"]([^'"]+)['"]""": (("import",), ("from",)),
          r"""^\s*import\s+['"]([^'"]+)['"]""": (("import",),),
          r"""\brequire(?:_relative|_once)?\s*\(?\s*['"]([^'"]+)['"]""": (("require",),),
          r"^\s*(?:pub\s+)?(?:use|extern\s+crate)\s+([\w:\\]+)": (("use", "extern"),),
          r"^\s*using\s+(?:static\s+)?([\w.]+)\s*;": (("using",),), r"""^\s*#\s*include\s*[<"]([^>"]+)[>"]""": (("include",),),
          r"^\s*(?:alias|import|use|require)\s+([A-Z][\w.]*)": (("alias", "import", "use", "require"),),
          r"""\b(?:pre)?load\(\s*["']([^"']+)["']""": (("load(",),), r"""^\s*extends\s+["']([^"']+)["']""": (("extends",),),
          GO_IMPORTS.pattern: (("import",),)}
notice = None  # why the last export() left files as one unit each, or what failed (None: nothing to say)
errors = []  # [{reader, error}] of the last export
# why the last export() could not read the project's code (no engine, or it failed), or None: then a compile must
# not touch an index (each Python, JS/TS, C, Go or shell file would be one unit: every unit id of it would change)
refusal = None
_said = set()
_last = {}  # realpath(root) -> the active extensions' fingerprint of its last export (graph.signature)
_act = {}  # realpath(root) -> (discover()'s extensions, activate()'s answer) of its last export (hints reuse them)
KNOWN = os.path.join(TOP, "known-frameworks.json")
# the project manifests whose dependencies name a framework (hints): their base names
MANIFESTS = re.compile(r"(?:requirements[^/]*\.txt|pyproject\.toml|Pipfile|setup\.cfg|package\.json|go\.mod|"
                       r"Cargo\.toml|Gemfile|composer\.json|pom\.xml|build\.gradle(?:\.kts)?|[^/]+\.csproj|"
                       r"pubspec\.yaml|mix\.exs)\Z")
# no tags query and no call-like node type the node-type rule finds (tests/test_readers.py checks it against the
# grammars); a language with a tags query reads calls when one of its .scm files captures @reference.call/send
NO_CALLS = {"godot_scene", "perl", "tcl", "firrtl", "magik", "uxntal"}
LINES = {"renpy", "asm"}  # cut line by line, calls too (aic/readers/split.py _renpy, _asm)
# extensions of code that nothing in aic reads (each file one unit): with those of the engine's languages and of
# templates, the "source-looking" ones `aic readers` lists as not read (never data, assets, documents, binaries)
UNREAD_CODE = {"groovy", "gvy", "gradle", "cob", "cbl", "cpy", "cr", "coffee", "lean", "idr", "sml", "mli", "fsi",
               "vb", "vbs", "bas", "f", "for", "f77", "pyi", "pyx", "pxd", "raku", "rakumod", "p6", "pm6",
               "hy", "zsh", "ksh", "bat", "cmd", "ahk", "applescript", "pde", "res", "resi"}
HINTS = False  # the CLI sets it for compile --doc, concepts and graph (not --json): scan() then says new hints
_hinted = set()  # roots whose hints this process said (or had nothing new for)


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
    """The user's private cache for the engine's answers: ${XDG_CACHE_HOME:-~/.cache}/aic/readers (nothing of it is
    kept in a project, so a cloned repo cannot ship any of it)."""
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


def _clash(rx, yes, no=None):
    return lambda t: yes if re.search(rx, t, re.M) and not (no and re.search(no, t, re.M)) else None


SFC_TS = r"<script\b[^>]*\blang\s*=\s*[\"']?ts\b"
# extensions two languages share, or a language and something else (languages.json lists such an extension under
# each language it may be): the file's text decides -> its grammar, or None (not read: never a wrong grammar's
# garbage units)
CLASH = {
    "m": lambda t: None if re.search(r"^:-\s*module\b", t, re.M) else (  # (Mercury)
        "objc" if re.search(r"^\s*(?:#\s*(?:import|include)\b|@(?:interface|implementation|protocol)\b)", t, re.M)
        else "matlab" if re.search(r"^\s*(?:function|classdef)\b|^\s*%", t, re.M) else None),
    "v": lambda t: "verilog" if re.search(r"\bendmodule\b", t) else None if re.search(
        r"^\s*(?:Theorem|Lemma|Proof|Qed|Require|Inductive|Fixpoint)\b", t, re.M) else (  # (Coq)
        "v" if re.search(r"^\s*(?:pub\s+)?fn\s+\w|^\s*module\s+\w+\s*$|^\s*import\s+\w", t, re.M) else None),
    "fs": lambda t: "glsl" if re.search(r"#\s*version\b|\bgl_Frag\w*|^\s*(?:uniform|varying|in|out)\s+\w+\s+\w+\s*;|"
                                        r"\bvoid\s+main\s*\(", t, re.M) else (
        "fsharp" if re.search(r"^\s*(?:let|module|namespace|open|type|member)\b", t, re.M) else None),  # (Forth)
    "cl": _clash(r"\A(?:\s|;[^\n]*\n)*\(", "commonlisp", r"\b__kernel\b|^\s*kernel\s+void\b"),  # (OpenCL)
    "pl": _clash(r"", "perl",  # (Prolog: a clause `head :- body` before any Perl)
                 r"\A(?:(?!\buse\s|\bmy\s|\bsub\s|\$\w)[\s\S])*^(?::-|\w+(?:\([^\n]*\))?\s*:-)"),
    "pp": lambda t: "pascal" if re.search(r"^\s*(?:unit|program|library)\s+\w+\s*;|^\s*begin\b", t, re.M | re.I) else (
        "puppet" if re.search(r"^\s*(?:class|define|node)\s+[\w:'\"]|=>", t, re.M) else None),
    "d": _clash(r"", "d", r"^[^\s:#]+\.o\s*:"),  # (a make dependency file)
    "scm": _clash(r"", "scheme", r"\)\s*@[\w.]+|\(#(?:eq|match|any-of|not-eq)\?"),  # (a tree-sitter query)
    "cls": _clash(r"\b(?:class|interface|enum)\s+\w+", "apex", r"\\(?:NeedsTeXFormat|ProvidesClass|LoadClass)\b|"
                                                                r"^VERSION\s+1\.0\s+CLASS"),  # (LaTeX, VBA)
    "vue": lambda t: "typescript" if re.search(SFC_TS, t) else "javascript",
    "svelte": lambda t: "typescript" if re.search(SFC_TS, t) else "javascript",
}


def grammar(rel, text=None):
    """The engine grammar of a file, by its extension (None: the engine does not read it); one CLASH names by its
    text (without the text: None)."""
    ext = _ext(rel)
    if ext in CLASH:
        return CLASH[ext](text) if text is not None else None
    return languages().get(ext)


def is_python(rel, text):
    return rel.endswith(".py") or graph.python_script(rel, text)


def shell_script(rel, text):
    """An extensionless file whose shebang names a shell (bin/deploy: `#!/usr/bin/env bash`)."""
    return "." not in rel.rsplit("/", 1)[-1] and graph.interpreter(text) in SHELLS


def analyzed(rel, text):
    """Is this a JS/TS, C, Go or shell file (read by aic/readers/analyzer/)?"""
    return grammar(rel, text) in ANALYZED or not is_python(rel, text) and shell_script(rel, text)


def engine_reads(rel, text):
    """Is this a file for the engine? (Python, a language of languages.json, or a shell script)"""
    return is_python(rel, text) or grammar(rel, text) is not None or shell_script(rel, text)


def language(rel, text):
    """A file's language, as reader.json names it: an engine grammar, or `python` (None: not code it reads)."""
    if is_python(rel, text):
        return "python"
    return grammar(rel, text) or ("bash" if shell_script(rel, text) else None)


_versions = {}  # (TOP, FORMAT, the files' stat) -> engine_version()


def _stamp(p):
    try:
        st = os.stat(p)
        return st.st_mtime_ns, st.st_size, st.st_ino, st.st_ctime_ns
    except OSError:
        return None


def engine_version():
    """FORMAT and a hash of the engine's sources, its requirements and every file under queries/ (its path,
    NUL, its bytes): any change to the base layer changes it. Hashed once per process for the same files (by
    their stat: a file changed, added or removed is hashed again)."""
    names = ("engine.py", "split.py", "requirements.txt") + tuple(
        "analyzer/" + n for n in sorted(os.listdir(os.path.join(TOP, "analyzer"))) if n.endswith(".py"))
    top = os.path.join(TOP, "queries")
    rels = sorted(os.path.relpath(os.path.join(d, n), top).replace(os.sep, "/")
                  for d, _, ns in os.walk(top) for n in ns
                  if "samples" not in os.path.relpath(d, top).split(os.sep))  # (samples are no part of it)
    key = (TOP, FORMAT, tuple((n, _stamp(os.path.join(TOP, n))) for n in names),
           tuple((r, _stamp(os.path.join(top, r))) for r in rels))
    if key in _versions:
        return _versions[key]
    h = hashlib.sha1()
    for name in names:
        try:
            with open(os.path.join(TOP, name), "rb") as f:
                h.update(f.read())
        except OSError:
            h.update(b"-")
    for rel in rels:
        with open(os.path.join(top, rel), "rb") as f:
            h.update(rel.encode("utf-8") + b"\0" + f.read())
    v = "%d-%s" % (FORMAT, h.hexdigest()[:12])
    _versions.clear()  # (only the newest is worth keeping)
    settled = time.time_ns() - 2 * 10 ** 9  # (a file changed in the last 2 s may change again with the same stat)
    if all(st is None or st[3] < settled for part in key[2:] for _, st in part):
        _versions[key] = v
    return v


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
    langs = set(languages().values()) | {"python"}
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


def _line_rx(rx):
    """A `^...` (re.M) pattern as `\n...`: what follows a newline, found by the regex engine's own literal search
    rather than tried at every position (None: not one; see _finditer)."""
    p = rx.pattern
    if not (p.startswith("^") and rx.flags & re.M) or p not in _NEEDS:  # (the known ones: no top-level |)
        return None
    return re.compile("\n" + p[1:], rx.flags)


# pattern of IMPORTS starting with \b -> (the literal a match has, where a match starts from it): _finditer finds
# the literal, then tries the pattern itself there
_ANCHORS = {r"""\bimport\s[^'"\n;]*?from\s*['"]([^'"]+)['"]""": ("import", (0,)),
            r"""\brequire(?:_relative|_once)?\s*\(?\s*['"]([^'"]+)['"]""": ("require", (0,)),
            r"""\b(?:pre)?load\(\s*["']([^"']+)["']""": ("load(", (-3, 0))}
_LINES = {}  # pattern -> _line_rx(its regex)


def _finditer(rx, text):
    """rx.finditer(text)'s matches (their group(1): the same ones, in the same order), found faster for the
    patterns of IMPORTS: a line pattern's at 0 and after each newline (_line_rx), a `\b` one's where its literal
    is (_ANCHORS). Any other pattern: rx.finditer itself."""
    p = rx.pattern
    if p not in _LINES:
        _LINES[p] = _line_rx(rx)
    nl = _LINES[p]
    if nl is not None:
        out, m = [], rx.match(text, 0)
        if m:
            out.append(m)
        for m in nl.finditer(text, m.end() if m else 0):
            if text[m.end() - 1] == "\n":  # (a match ending a line would hide one starting the next: never, for
                return list(rx.finditer(text))  # the patterns of IMPORTS; then the plain way)
            out.append(m)
        if out and text[out[0].end() - 1] == "\n":
            return list(rx.finditer(text))
        return out
    if p in _ANCHORS:
        lit, offs = _ANCHORS[p]
        out, pos, i = [], 0, text.find(lit)
        while i != -1:
            for o in offs:  # (the leftmost start first)
                if i + o >= pos and i + o >= 0:
                    m = rx.match(text, i + o)
                    if m:
                        out.append(m)
                        pos = m.end()
                        break
            i = text.find(lit, max(i + 1, pos))
        return out
    return list(rx.finditer(text))


def imports(text):
    """The modules / packages a file's import-like statements name (IMPORTS: most languages, by regex). A pattern
    is only run on a text that has its words (_NEEDS): the same answer."""
    out, has = set(), {}

    def can(rx):
        for group in _NEEDS.get(rx.pattern, ()):
            for w in group:
                if w not in has:
                    has[w] = w in text
                if has[w]:
                    break
            else:
                return False
        return True
    for rx in IMPORTS:
        if can(rx):
            out.update(m.group(1) for m in _finditer(rx, text))
    if can(GO_IMPORTS):
        for m in _finditer(GO_IMPORTS, text):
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
    inactive (detect matched nothing), off (settings), error. `rels`: every file of the project (marker files
    need not be texts); default: those of texts."""
    found = discover()[0] if found is None else found
    rels = set(texts) if rels is None else set(rels)
    sw = settings(root)
    deps = None
    lang_of = {r: language(r, t) for r, t in texts.items()}
    by_lang = {}
    for rel in lang_of:
        by_lang.setdefault(lang_of[rel], []).append(rel)
    memo = {}  # rel -> imports(texts[rel]): each file is read for its imports once, whatever asks
    out = {}
    for name, r in found.items():
        if r.get("error"):
            out[name] = {"state": "error", "files": [], "why": r["error"]}
            continue
        mine = sorted(rel for lg in set(r["languages"]) for rel in by_lang.get(lg, ()))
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
                    if rel not in memo:
                        memo[rel] = imports(texts[rel])
                    for w in _imports(det["imports"], memo[rel]):
                        by.setdefault(w, []).append(rel)
                files = sorted({x for v in by.values() for x in v})
                for w, fs in sorted(by.items()):
                    why.append("%s import%s %s" % (", ".join(fs[:3]) + (" +%d more" % (len(fs) - 3) if len(fs) > 3
                                                                        else ""), "s" if len(fs) == 1 else "", w))
                thru = _through(mine, set(files), texts, memo) if files else []
                if thru:
                    files = sorted(set(files) | set(thru))
                    why.append("%s through the project's own module%s" % (
                        ", ".join(thru[:3]) + (" +%d more" % (len(thru) - 3) if len(thru) > 3 else ""),
                        "" if len(thru) == 1 else "s"))
        if not files:
            out[name] = {"state": "inactive", "files": [], "why": "no file of its: " + _detect_text(det) if det
                         else "no %s file here" % "/".join(r["languages"])}
            continue
        out[name] = {"state": "active", "files": files, "why": "; ".join(why)}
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


def _through(mine, direct, texts, memo=None):
    """The Python files of `mine` not in `direct` that import a module of the project in `direct` (`from app.api
    import bp`, app/api/__init__.py importing flask), or one that does, and so on (re-exports through any number
    of the project's modules; a cycle ends): a framework's code reached through the project's own package, as a
    blueprint's routes are. `memo`: {rel: imports(texts[rel])} known already (it gets those read here)."""
    memo = {} if memo is None else memo
    tails = {}
    for f in mine:
        if f.endswith(".py"):
            stem = f[:-12] if f.endswith("/__init__.py") else f[:-3]
            tails.setdefault(stem.rsplit("/", 1)[-1], []).append(f)
    deps = {}
    for rel in mine:
        if rel not in direct and rel.endswith(".py"):
            if rel not in memo:
                memo[rel] = imports(texts[rel])
            deps[rel] = {_py_module(rel, m, tails) for m in memo[rel]}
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
    file hashes in this project (from its last export in this process; none yet: none)."""
    return "%s %s %s" % (engine_version(), ",".join(packages()), _last.get(os.path.realpath(root), "") if root else "")


# -- hints: what is read generically, which frameworks have no extension ------
def level(lang):
    """How well the base layer alone reads a language: a tags query (or a line rule, LINES) gives units and
    calls, unless it captures none; the node-type rule units and the calls of call-like nodes; scenes, languages
    with no call-like node (NO_CALLS) and those whose extension is off, units only."""
    d = os.path.join(TOP, "queries", lang)
    if lang in NO_CALLS or lang == "python" or lang in ANALYZED:
        return "units only: calls aren't read"
    if lang in LINES:
        return "units + calls"
    if os.path.isfile(os.path.join(d, "tags.scm")):
        scm = "".join(paths.read_text(os.path.join(d, n)) for n in sorted(os.listdir(d)) if n.endswith(".scm"))
        return "units + calls" if re.search(r"@reference\.(?:call|send)\b", scm) else "units only: calls aren't read"
    return "units + rough calls: no tags query"


def source_looking(rel):
    """Is this file's extension one of code (an engine language's, a template's, UNREAD_CODE), so that, read by
    nothing, it is worth saying (never a data file, an asset, a document or a binary)?"""
    ext = _ext(rel)
    return ext in UNREAD_CODE or ext in CLASH or ext in NOT_ENGINE or ext in languages() or bool(markup.syntax(rel))


def known():
    """[{name, language, packages}] of known-frameworks.json ([] when unreadable)."""
    try:
        with open(KNOWN, encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        return []
    return [x for x in got if isinstance(x, dict) and isinstance(x.get("name"), str) and isinstance(
        x.get("language"), str) and isinstance(x.get("packages"), list)] if isinstance(got, list) else []


def _pep508(s):
    m = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", s) if isinstance(s, str) else None
    return re.sub(r"[-_.]+", "-", m.group(1)).lower() if m else None


def _toml_names(text, py):
    """A TOML manifest's dependency names without a TOML parser (Python before 3.11): the keys of the sections
    whose header names dependencies or packages (`[dependencies]`, `[tool.poetry.group.dev.dependencies]`,
    `[dev-packages]`), the NAME of `[dependencies.NAME]`, and in Python's the names of the quoted requirement
    strings in arrays (`dependencies = ["django>=5"]`)."""
    out, sect = set(), ""
    for line in text.splitlines():
        m = re.match(r"\s*\[+\s*([^\]]+?)\s*\]+\s*(?:#.*)?$", line)
        if m:
            sect = m.group(1).lower()
            parts = sect.split(".")
            if len(parts) > 1 and parts[-2].endswith(("dependencies", "packages")):
                out.add(parts[-1].strip('"\''))
            continue
        if sect.rsplit(".", 1)[-1].endswith(("dependencies", "packages")):
            m = re.match(r"\s*[\"']?([A-Za-z0-9][\w.-]*)[\"']?\s*=", line)
            if m:
                out.add(m.group(1))
    if py:
        out.update(re.findall(r"[\[,]\s*[\"']([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]\"']*\])?\s*(?:[<>=!~;@ (]|"
                              r"[\"'])", text))  # (in an array: `name = "app"` is not one)
    return out


def _toml_deps(base, doc):
    """The dependency names of a parsed pyproject.toml / Pipfile / Cargo.toml."""
    def keys(x):
        return list(x) if isinstance(x, dict) else []

    def reqs(x):
        return [_pep508(s) for s in x] if isinstance(x, list) else []

    def get(*path):
        x = doc
        for k in path:
            x = x.get(k) if isinstance(x, dict) else None
        return x
    out = []
    if base == "pyproject.toml":
        out += reqs(get("project", "dependencies"))
        for groups in (get("project", "optional-dependencies"), get("dependency-groups")):
            for v in groups.values() if isinstance(groups, dict) else ():
                out += reqs(v)
        out += keys(get("tool", "poetry", "dependencies")) + keys(get("tool", "poetry", "dev-dependencies"))
        groups = get("tool", "poetry", "group")
        for g in groups.values() if isinstance(groups, dict) else ():
            out += keys(g.get("dependencies") if isinstance(g, dict) else None)
    elif base == "Pipfile":
        out += keys(get("packages")) + keys(get("dev-packages"))
    else:
        targets = list(get("target").values()) if isinstance(get("target"), dict) else []
        for t in [doc, get("workspace")] + targets:
            for k in ("dependencies", "dev-dependencies", "build-dependencies"):
                out += keys(t.get(k) if isinstance(t, dict) else None)
    return out


def manifest_deps(rel, text):
    """The dependency names a project manifest declares (lowercase; Python's normalized: `Django_X` ->
    `django-x`). A broken file declares what can still be read of it, or nothing."""
    base = rel.rsplit("/", 1)[-1]
    py = base.startswith("requirements") or base in ("pyproject.toml", "Pipfile", "setup.cfg")
    names = []
    try:
        if base.startswith("requirements"):
            names = [_pep508(x) for x in text.splitlines() if not x.lstrip().startswith(("-", "#"))]
        elif base == "setup.cfg":
            for block in re.findall(r"^\s*install_requires\s*=([^\n]*(?:\n[ \t]+[^\n]*)*)", text, re.M):
                names += [_pep508(x) for x in block.split("\n")]
        elif base in ("pyproject.toml", "Pipfile", "Cargo.toml"):
            try:
                import tomllib
                names = _toml_deps(base, tomllib.loads(text))
            except ImportError:  # (Python before 3.11)
                names = list(_toml_names(text, py))
        elif base in ("package.json", "composer.json"):
            doc = json.loads(text)
            for k in ("dependencies", "devDependencies") if base == "package.json" else ("require", "require-dev"):
                names += list(doc.get(k) or {}) if isinstance(doc, dict) and isinstance(doc.get(k), dict) else []
        elif base == "go.mod":
            names = re.findall(r"^\s*(?:require\s+)?([A-Za-z0-9.-]+\.[A-Za-z]{2,}/\S+)\s+v\d", text, re.M)
        elif base == "Gemfile":
            names = re.findall(r"""^\s*gem\s+['"]([^'"]+)['"]""", text, re.M)
        elif base == "pom.xml":
            for g, a in re.findall(r"<groupId>\s*([^<\s]+)\s*</groupId>\s*<artifactId>\s*([^<\s]+)\s*</artifactId>",
                                   text):
                names += [g, "%s:%s" % (g, a)]
            names += re.findall(r"<(?:groupId|artifactId)>\s*([^<\s]+)\s*<", text)
        elif base.startswith("build.gradle"):
            for g, a in re.findall(r"""['"]([\w.-]+):([\w.-]+)(?::[^'"]*)?['"]""", text):
                names += [g, a, "%s:%s" % (g, a)]
            names += re.findall(r"""\bid\s*\(?\s*['"]([\w.-]+)['"]""", text)
        elif base.endswith(".csproj"):
            names = re.findall(r"""<Project\s[^>]*\bSdk\s*=\s*["']([^"']+)["']""", text) + re.findall(
                r"""<PackageReference\s[^>]*\bInclude\s*=\s*["']([^"']+)["']""", text)
        elif base == "pubspec.yaml":
            for block in re.findall(r"^(?:dev_)?dependencies:[ \t]*\n((?:[ \t]+[^\n]*\n?|[ \t]*\n)*)", text, re.M):
                lead = re.match(r"[ \t]*", block).group(0)
                names += re.findall(r"^%s([A-Za-z_]\w*)\s*:" % re.escape(lead), block, re.M)
        elif base == "mix.exs":
            names = re.findall(r"\{\s*:(\w+)\s*,", text)
    except (ValueError, TypeError, AttributeError, RecursionError):
        pass
    return {(re.sub(r"[-_.]+", "-", n) if py else n).lower() for n in names if isinstance(n, str) and n}


def _pkg(dep, pat):
    """Does dependency `dep` name package `pat` (or a glob, or a path under it: github.com/labstack/echo/v4)?"""
    pat = pat.lower()
    return dep == pat or dep.startswith(pat + "/") or "*" in pat and fnmatch.fnmatchcase(dep, pat)


def hints(root, texts, rels=None, found=None, act=None):
    """What reading the project's code lacks, for `aic readers` and the one-time notice. -> {"generic":
    [{language, files, level}]: the languages here no active extension reads (the base layer alone), "frameworks":
    [{name, language, manifest, command}]: the known frameworks (known-frameworks.json) a manifest here depends
    on that no extension covers: none of that name, none whose detect names one of its packages (built-in or
    yours, active or not)}. Reuses the last export's extensions and activation when the caller has none."""
    if (found is None or act is None) and root:
        found, act = _act.get(os.path.realpath(root)) or (None, None)
    if found is None or act is None:
        found = discover()[0]
        act = activate(root, texts, found, rels)
    count = {}
    for rel, t in texts.items():
        lg = language(rel, t)
        if lg:
            count[lg] = count.get(lg, 0) + 1
    read = {lg for n, a in act.items() if a.get("state") == "active" for lg in found[n]["languages"]}
    generic = [{"language": lg, "files": n, "level": level(lg)} for lg, n in sorted(count.items()) if lg not in read]
    left = {}  # source-looking files nothing reads: one unit each
    for rel, t in texts.items():
        if source_looking(rel) and not markup.syntax(rel) and not engine_reads(rel, t):
            left[_ext(rel)] = left.get(_ext(rel), 0) + 1
    unread = [{"extension": e, "files": n} for e, n in sorted(left.items())]
    deps = {}
    for rel in sorted(texts):
        if MANIFESTS.match(rel.rsplit("/", 1)[-1]):
            for d in manifest_deps(rel, texts[rel]):
                deps.setdefault(d, rel)
    detects = {d.lower() for r in found.values() for k in ("imports", "package") for d in r["detect"].get(k, ())}
    bases = {lg: n for n, r in found.items() if not r.get("error") and not r["detect"] and not r["extends"]
             for lg in r["languages"]}
    frameworks = []
    for k in known():
        pats = [p for p in k["packages"] if isinstance(p, str)]
        hit = [deps[d] for d in sorted(deps) if any(_pkg(d, p) for p in pats)]
        if not hit or k["name"] in found or any(_pkg(d, p) for d in detects for p in pats):
            continue
        base = bases.get(k["language"])
        frameworks.append({"name": k["name"], "language": k["language"], "manifest": hit[0],
                           "command": "aic readers new %s --language %s%s" % (
                               k["name"], k["language"], " --extends " + base if base else "")})
    return {"generic": generic, "frameworks": frameworks, "unread": unread}


def hint_line(h, st=style.PLAIN):
    """The one-line notice of hints `h`: `note: rust read generically (units + calls); django has no extension
    yet; .cob not read (one unit per file) — see `aic readers`` (None: nothing to say)."""
    g, f, u = h["generic"], h["frameworks"], h.get("unread") or []
    parts = []
    if len(g) == 1:
        parts.append("%s read generically (%s)" % (g[0]["language"], g[0]["level"]))
    elif g:
        parts.append("%s read generically" % ", ".join("%s (%s)" % (x["language"], x["level"]) for x in g))
    if f:
        parts.append("%s %s no extension yet" % (", ".join(x["name"] for x in f), "has" if len(f) == 1 else "have"))
    if u:
        parts.append("%s not read (one unit per file)" % ", ".join("." + x["extension"] for x in u))
    if not parts:
        return None
    return "%s: %s" % (st("yellow", "note"), st("dim", "; ".join(parts) + " — see `aic readers`"))


def say_hints(root, texts, rels=None):
    """Print the hints' notice on stderr the first time a project has each of them: what was said is kept per
    project in aic's per-user state (userstate: `readers/hints.json`, the names said); a new name is said
    again, alone. Once per process and root; never raises (it is a hint)."""
    from . import userstate
    real = os.path.realpath(root)
    if real in _hinted:
        return
    _hinted.add(real)
    try:
        h = hints(root, texts, rels)
        names = {"language:" + x["language"]: x for x in h["generic"]}
        names.update({"framework:" + x["name"]: x for x in h["frameworks"]})
        names.update({"unread:" + x["extension"]: x for x in h["unread"]})
        p = userstate.path(root, "readers", "hints.json")
        old = userstate.read_json(p)
        said = set(old.get("said") or ()) if isinstance(old, dict) and isinstance(old.get("said"), list) else set()
        new = set(names) - said
        if not new:
            return
        line = hint_line({"generic": [x for x in h["generic"] if "language:" + x["language"] in new],
                          "frameworks": [x for x in h["frameworks"] if "framework:" + x["name"] in new],
                          "unread": [x for x in h["unread"] if "unread:" + x["extension"] in new]},
                         style.Style(sys.stderr))
        userstate.write_json(p, {"said": sorted(said | set(names))})
        sys.stderr.write(line + "\n")
    except (OSError, ValueError, TypeError):
        pass


# -- the private cache (JSON, the user's: never the project) ------------------
def _private(st):
    return stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o022


def read_private(path):
    """A JSON file of ours: opened without following a symlink, read only when it is a regular file owned by
    this user and writable by no one else (checked on the open file), in such a directory. Else None."""
    try:
        d = os.stat(os.path.dirname(path))
        if d.st_uid != os.getuid() or d.st_mode & 0o022:
            return None
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return None
    try:
        if not _private(os.fstat(fd)):
            return None
        with os.fdopen(fd, "rb") as f:
            fd = None
            return json.loads(f.read().decode("utf-8"))
    except (OSError, ValueError):
        return None
    finally:
        if fd is not None:
            os.close(fd)


def write_private(path, data):
    """Write JSON as 0600 in a 0700 directory (atomic), then remove the cache files nobody used for KEEP_DAYS."""
    d = os.path.dirname(path)
    os.makedirs(d, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(data))  # (dumps: C; json.dump encodes in Python, seconds on a big project)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    prune(d, keep={path})


def prune(d, keep=(), days=KEEP_DAYS):
    old = time.time() - days * 86400
    for name in os.listdir(d):
        p = os.path.join(d, name)
        if name.endswith((".json", ".split", ".memo")) and p not in keep:
            try:
                if os.lstat(p).st_mtime < old:
                    os.unlink(p)
            except OSError:
                pass


def _touch(*ps):
    for p in ps:
        try:
            os.utime(p)
        except OSError:
            pass


# -- running the engine -------------------------------------------------------
def _env():
    """The engine's environment: never the caller's API keys or tokens."""
    return {k: v for k, v in os.environ.items() if k in ENV_KEEP or k.startswith("LC_")}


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
           "langs": {r: language(r, texts[r]) for r in code if not r.endswith(".py") and (
                     is_python(r, texts[r]) or not grammar(r, texts[r]) or _ext(r) in CLASH)}}
    if any(analyzed(r, texts[r]) for r in code):  # (what tells the analyzer how JS/TS/C/Go/shell runs)
        req["context"] = {r: t for r, t in texts.items() if r.rsplit("/", 1)[-1] in CONTEXT_NAMES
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
    _act.pop(real, None)
    if not code:
        return {}
    pys = [r for r in code if is_python(r, texts[r])]
    held = [r for r in code if r in pys or analyzed(r, texts[r])]  # (left one unit each: their unit ids would change)
    fallback = " and ".join(x for x in ("%d Python files" % len(pys) if pys else "", "%d files in other languages" % (
        len(code) - len(pys)) if len(code) > len(pys) else "") if x) + " stay one unit each"
    found, refused, _ = discover()
    act = activate(root, texts, found, rels)
    _act[real] = (found, act)
    req = _request(found, act, code, texts, rels or texts)
    _last[real] = " ".join("%s=%s" % (x["name"], x["hash"]) for x in req["readers"])
    lines = ["aic: reader extension %s refused: %s" % (p, why) for p, why in refused]
    if not os.access(venv_python(), os.X_OK):
        refusal = NOT_SET_UP if held else None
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
    old = read_private(path)
    old = old if isinstance(old, dict) and old.get("key") == key else {}
    if isinstance(old.get("doc"), dict):
        doc = old["doc"]
        _touch(path, _stem(root) + ".split", _stem(root) + ".split.memo")
    elif old.get("error") and time.time() - (old.get("at") or 0) < FAILURE_TTL:
        doc, err = None, str(old["error"])
    else:
        try:
            doc = run(dict(req, root=os.path.abspath(root), cache=_stem(root) + ".split"))
            write_private(path, {"key": key, "doc": doc})
        except RuntimeError as e:
            doc, err = None, str(e)
            write_private(path, {"key": key, "error": err, "at": time.time()})
    if doc is None:
        refusal = "Code is read by the readers engine, which failed (%s): the index is left as it was" % err \
            if held else None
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
    act, h = {}, {"generic": [], "frameworks": [], "unread": []}
    if root:
        texts, rels = _project_texts(root)
        act = activate(root, texts, found, rels)
        h = hints(root, texts, rels, found, act)
    rs = []
    for name, r in found.items():
        a = act.get(name) or {"state": "error" if r.get("error") else "available", "files": [],
                              "why": r.get("error") or ""}
        rs.append({"name": name, "source": r["source"], "dir": _short(r["dir"]), "languages": r["languages"],
                   "extends": r["extends"], "state": a["state"], "why": a["why"], "files": len(a["files"]),
                   "overrides": name in overridden, "description": r["description"]})
    unknown = sorted(set(settings(root)) - set(found)) if root else []
    return {"engine": status(), "root": root, "readers": rs, "refused": [list(x) for x in refused],
            "user_dir": _short(user_dir()), "unknown_settings": unknown, "generic": h["generic"],
            "frameworks": h["frameworks"], "unread": h["unread"]}


STATE = {"active": "good", "inactive": "dim", "off": "dim", "available": "dim", "error": "error"}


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
    groups = [("active", ("active",)), ("not active", ("inactive", "off", "available")), ("broken", ("error",))]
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
    if r.get("generic"):
        lines.append(st("head", "read generically:") + " " + st.aside("(no extension: what the base layer reads, no "
                                                                       "framework facts)"))
        for x in r["generic"]:
            rough = x["level"] != "units + calls"
            lines.append("  %s %s %s" % (st.pad("bold", x["language"], 12), st.pad(
                "dim", "%d file%s" % (x["files"], "" if x["files"] == 1 else "s"), 9),
                st("yellow" if rough else "good", x["level"])))
    if r.get("frameworks"):
        lines.append(st("head", "no extension yet:") + " " + st.aside("(a manifest here depends on it)"))
        for x in r["frameworks"]:
            lines.append("  %s %s %s  %s" % (st.pad("bold", x["name"], 12), st.pad("dim", x["language"], 9),
                                             st.path(x["manifest"]), st("cyan", "`%s`" % x["command"])))
    if r.get("unread"):
        lines.append(st("head", "not read:") + " " + st.aside("(code no reader of aic reads)"))
        for x in r["unread"]:
            lines.append("  %s %s %s" % (st.pad("bold", "." + x["extension"], 12), st.pad("dim", "%d file%s" % (
                x["files"], "" if x["files"] == 1 else "s"), 9), st("yellow", "one unit per file")))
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


def base_samples():
    """{language: its directory} of the languages whose base layer has samples (queries/<language>/samples/: what
    the engine alone makes of a language no extension reads; `aic readers test` runs them as `base <language>`)."""
    top = os.path.join(TOP, "queries")
    return {d: os.path.join(top, d) for d in sorted(os.listdir(top)) if os.path.isdir(os.path.join(top, d, "samples"))}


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
    found, refused, _ = discover()
    base = base_samples()
    if name and name not in found and name not in base:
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
            out.append(_sample(n, n, s, os.path.relpath(s, r["dir"]), req, update, r["source"]))
    for lang, d in base.items():
        if name and name != lang:
            continue
        for s in sorted(x for x, _, ns in os.walk(os.path.join(d, "samples")) if EXPECTED in ns):
            texts = _read_tree(s)
            code = sorted(x for x, t in texts.items() if engine_reads(x, t))
            req = _request({}, {}, code, texts, texts)
            out.append(_sample("base " + lang, "base " + lang, s, os.path.relpath(s, d), req, update, "built-in"))
    return out


def _sample(n, by, s, rel, req, update, source):
    """One sample project `s` through the engine: its facts made by `by` against its expected.json."""
    try:
        doc = run(req)
    except RuntimeError as e:
        return {"name": n, "sample": rel, "ok": False, "facts": 0, "diff": [], "errors": [str(e)]}
    got = facts_of(doc, by)
    errs = ["%s: %s" % (e.get("reader"), e.get("error")) for e in doc.get("errors") or []]
    exp_path = os.path.join(s, EXPECTED)
    if update and not errs:
        paths.write_text(exp_path, json.dumps(got, indent=1, ensure_ascii=False) + "\n")
        os.chmod(exp_path, 0o600 if source == "user" else 0o644)
    want = paths.read_json(exp_path)
    if not (isinstance(want, list) and all(isinstance(x, str) for x in want)):
        errs.append("%s is not a list of `unit: fact` strings" % EXPECTED)
        want = []
    diff = list(difflib.unified_diff(sorted(want), got, "expected", "got", lineterm="", n=1))
    return {"name": n, "sample": rel, "ok": not diff and not errs, "facts": len(got), "diff": diff, "errors": errs}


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
    if rec:
        return rec.get("why") or []
    if graph.is_template(uid):
        return [{"fact": "*", "by": "templates", "at": "aic/aic/markup.py"}]
    return []
