"""Code in other languages than Python, through aiblob's analyzer.

aic stays stdlib-only: aiblob (tree-sitter, its own .venv) runs as a subprocess,
`aiblob/export_graph.py`, and prints each function's spans and facts as JSON.
concepts.scan splits those files into units by the spans; graph.link turns the
facts into the graph's per-unit fields. Python never goes through here (ast).
This is temporary: aic's own readers engine (readers.py, aic/readers/) reads the other
languages (Rust, GDScript, Godot scenes, ...) and reads these too when the switch says
so (choose: env AIC_FOREIGN_READER, else .aic/settings.json "foreign_reader": "aiblob"
| "engine"; default aiblob until the engine's parity is accepted): aiblob's analyzer
moved into it (aic/readers/analyzer/), with the same units and facts.

Where aiblob is: env AIC_AIBLOB (its directory; its python: AIC_AIBLOB_PYTHON,
else <dir>/.venv/bin/python), else HarnessTools/aiblob beside aic. Absent or
failing: those files stay one unit each, as before, and `notice` says why
(each command that reads the code prints it once). The files go to aiblob on
stdin, with the Python files, pages, package.json and go.mod that tell it how
they run (Python is never split by aiblob). Nothing of this is kept in the
project: the export (JSON, keyed by every file sent, aiblob's version and its
tree-sitter packages) and aiblob's parsed modules (a pickle) live in the
user's private cache, ${XDG_CACHE_HOME:-~/.cache}/aic/aiblob/ (cache_dir).
See PROTOCOL.md "Concepts".
"""
import ast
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

from . import graph, paths, style

EXTS = {"js", "mjs", "cjs", "jsx", "ts", "mts", "cts", "tsx", "c", "h", "go", "sh", "bash"}
SHELLS = {"sh", "bash", "dash", "zsh", "ksh"}
# sent along, never split: what tells aiblob how the code runs (a page's <script src> makes a script an entry,
# package.json names a JS entry, go.mod resolves Go imports, a Python file is what `python3 x.py` runs)
CONTEXT = {"html", "htm", "py"}
CONTEXT_NAMES = {"package.json", "go.mod"}
EXPORT_VERSION = 2  # the export_graph.py VERSION this reader knows
TIMEOUT = 120
FAILURE_TTL = 600  # s: a failed export is not retried before this, unless the files or aiblob change
KEEP_DAYS = 30  # cache files not used for this long are removed when one is saved
# what the exporter runs with: never the caller's API keys or tokens
ENV_KEEP = {"PATH", "HOME", "LANG", "TMPDIR", "TZ", "USER", "LOGNAME"}
READERS = ("aiblob", "engine")
READER = "aiblob"  # what reads these languages in the project of the last choose(): aiblob or the readers engine
notice = None  # why the last export() left files as one unit each (None: nothing to say)
_said = set()


def say():
    """Print `notice` on stderr, once per command (process)."""
    if notice and notice not in _said:
        _said.add(notice)
        st = style.Style(sys.stderr)
        head, sep, rest = notice.partition(": ")
        sys.stderr.write(st("warning", head) + sep + st.auto(style.printable(rest)) + "\n")


def choose(root):
    """Who reads these languages in project `root`: env AIC_FOREIGN_READER, else .aic/settings.json's
    "foreign_reader", else aiblob. -> "aiblob" | "engine" (also READER, which readers.py reads)."""
    global READER
    v = os.environ.get("AIC_FOREIGN_READER")
    if v not in READERS:
        s = paths.read_json(os.path.join(paths.aic_dir(root), "settings.json"), {}) if root else {}
        v = s.get("foreign_reader") if isinstance(s, dict) else None
    READER = v if v in READERS else "aiblob"
    return READER


def wanted(rel, text):
    """Is this a file aiblob's languages may read? (an extension it knows, or a shell's shebang)"""
    base = rel.rsplit("/", 1)[-1]
    if "." in base:
        return base.rsplit(".", 1)[-1].lower() in EXTS
    return graph.interpreter(text) in SHELLS


def locate():
    """(aiblob dir, its python) or (None, why)."""
    d = os.environ.get("AIC_AIBLOB")
    if d is None:
        d = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "aiblob")
        if not os.path.isfile(os.path.join(d, "export_graph.py")):
            return None, "aiblob not found (set AIC_AIBLOB to aiblob's directory)"
    py = os.environ.get("AIC_AIBLOB_PYTHON") or os.path.join(d, ".venv", "bin", "python")
    if not os.path.isfile(os.path.join(d, "export_graph.py")):
        return None, "no export_graph.py in AIC_AIBLOB=%s" % d
    if not os.access(py, os.X_OK):
        return None, "no python at %s (aiblob's .venv; or set AIC_AIBLOB_PYTHON)" % py
    return d, py


def expected_version(d):
    """The version export_graph.py will print, computed as it does (its VERSION and the sources it names in
    SOURCES, read with ast: nothing of aiblob's is imported here). None: unreadable."""
    try:
        with open(os.path.join(d, "export_graph.py"), encoding="utf-8") as f:
            tree = ast.parse(f.read())
        consts = {t.id: ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                  for t in n.targets if isinstance(t, ast.Name) and t.id in ("VERSION", "SOURCES")}
        h = hashlib.sha1()
        for name in consts["SOURCES"]:
            try:
                with open(os.path.join(d, name), "rb") as f:
                    h.update(f.read())
            except OSError:
                h.update(b"-")
        return "%d-%s" % (consts["VERSION"], h.hexdigest()[:12])
    except (OSError, SyntaxError, ValueError, KeyError, TypeError):
        return None


def _grammars(py):
    """The tree-sitter packages beside aiblob's python (their dist-info names carry their versions)."""
    # (the venv's bin/python is a symlink to the base interpreter: the venv is where it is, not where it points)
    venv = os.path.realpath(os.path.dirname(os.path.dirname(os.path.abspath(py))))
    return sorted(os.path.basename(p) for p in glob.glob(os.path.join(venv, "lib", "python*", "site-packages",
                                                                      "tree_sitter*.dist-info")))


def cache_dir():
    """The user's private cache for aiblob's exports: ${XDG_CACHE_HOME:-~/.cache}/aic/aiblob (a relative
    XDG_CACHE_HOME is ignored, as the XDG spec says). Nothing aiblob-related is kept in a project, so a cloned
    repo cannot ship any of it."""
    base = os.environ.get("XDG_CACHE_HOME") or ""
    if not os.path.isabs(base):
        base = os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "aic", "aiblob")


def _stem(root):
    return os.path.join(cache_dir(), hashlib.sha256(os.path.realpath(root).encode("utf-8")).hexdigest())


def parse_cache(root):
    """Where aiblob keeps its parsed modules (a pickle) for this project."""
    return _stem(root) + ".parse"


def export_cache(root):
    """Where the last export of this project is kept (JSON)."""
    return _stem(root) + ".json"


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
        if name.endswith((".json", ".parse")) and p not in keep:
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


def _env():
    return {k: v for k, v in os.environ.items() if k in ENV_KEEP or k.startswith("LC_")}


def run(d, py, root, files, cache, want=None):
    """aiblob's export of `files` ({rel: text}, sent on stdin) -> its JSON document. Raises RuntimeError.
    `want`: the version it must print."""
    try:
        p = subprocess.run([py, os.path.join(d, "export_graph.py"), os.path.abspath(root), "--files-json", "-",
                            "--cache", os.path.abspath(cache)],
                           input=json.dumps(files), capture_output=True, text=True, cwd=d, timeout=TIMEOUT,
                           env=_env())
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
    v = str(doc.get("version"))
    m = re.fullmatch(r"(\d+)-[0-9a-f]{12}", v)
    if not m or int(m.group(1)) != EXPORT_VERSION or (want and v != want):
        raise RuntimeError("export version %s, aic reads %s" % (v, want or "%d-…" % EXPORT_VERSION))
    return doc


def export(root, texts):
    """{rel: [function record]} for the files of `texts` ({rel: text}) in aiblob's
    languages, from the cache or a run; {} when there are none, or aiblob is
    absent or failed (then `notice` says why; a failure is remembered for the
    same files and aiblob, so a hanging export does not hold every command)."""
    global notice
    notice = None
    if READER == "engine":  # (readers.export reads them)
        return {}
    code = sorted(r for r, t in texts.items() if not r.endswith(".py") and not graph.python_script(r, t)
                  and wanted(r, t))
    if not code:
        return {}
    sent = {r: texts[r] for r in sorted(set(code) | {r for r, t in texts.items()
                                                      if r.rsplit("/", 1)[-1] in CONTEXT_NAMES
                                                      or r.rsplit(".", 1)[-1].lower() in CONTEXT
                                                      or graph.python_script(r, t)})}
    d, py = locate()
    if d is None:
        notice = "aic: %d files in other languages stay one unit each: %s" % (len(code), py)
        return {}
    want = expected_version(d)
    h = hashlib.sha1(("%s %s\n" % (want, " ".join(_grammars(py)))).encode())
    for r, t in sent.items():
        h.update(("%s\0%s\n" % (r, hashlib.sha1(t.encode("utf-8")).hexdigest())).encode())
    key = h.hexdigest()
    path = export_cache(root)
    old = read_private(path)
    old = old if isinstance(old, dict) and old.get("key") == key else {}
    fresh_error = old.get("error") and time.time() - (old.get("at") or 0) < FAILURE_TTL
    if isinstance(old.get("doc"), dict):
        doc = old["doc"]
        _touch(path, parse_cache(root))  # (in use: not pruned)
    elif fresh_error:
        doc = None
        err = str(old["error"])
    else:
        try:
            doc = run(d, py, root, sent, parse_cache(root), want)
            write_private(path, {"key": key, "doc": doc})
        except RuntimeError as e:
            doc, err = None, str(e)
            write_private(path, {"key": key, "error": err, "at": time.time()})
    if doc is None:
        notice = "aic: %d files in other languages stay one unit each: aiblob's export failed (%s)" % (len(code), err)
        return {}
    out = {}
    split = set(code)
    for rec in doc.get("functions") or []:
        if isinstance(rec, dict) and rec.get("file") in split and isinstance(rec.get("pieces"), list):
            out.setdefault(rec["file"], []).append(rec)
    return out
