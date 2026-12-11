"""Docs: the human's files, `.aic/docs/<name>.md`, shared by every worker session.
`.aic/docs/<name>.aic` is a concept doc (concepts.py): the extension is what
makes it one. A name is one doc: `<name>.md` and `<name>.aic` both there is an
error wherever the name is resolved.

Per worker session (flat files, so the editor's session-dir watcher sees them):
  sent.<doc>.md           what this worker last received of the doc as work
  diagnostics.<doc>.json  last compile of the doc

A doc may start with a marker line, e.g. `<!-- aic: compile prompt=spec -->`:
`compile` = saving it compiles (`compile=NAME`: with compiler template NAME);
`prompt=` = the submit template offered first. A concept doc has no marker:
it always compiles on save.
"""
import os
import re

from . import paths

DEFAULT = "spec"
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*\Z")
MARKER = re.compile(r"\s*<!--\s*aic:(.*?)-->\s*\Z")
EXTS = (".md", ".aic")  # .aic: a concept doc
OLD_CONCEPTS = "doc %s is marked as a concept doc: concept docs are now %s.aic: rename it (and drop the marker line)"


class DocError(Exception):
    pass


def check_name(name):
    if not isinstance(name, str) or not NAME.match(name) or ".." in name:
        raise DocError("bad doc name %r: use letters, digits, _ . - (no /, no ..)" % (name,))
    return name


def docs_dir(root):
    return os.path.join(paths.aic_dir(root), "docs")


def path(root, name, new=".md"):
    """Doc `name`'s file: whichever of `<name>.md` and `<name>.aic` exists, else
    `<name><new>` (where a new one goes). Both existing is a DocError."""
    base = os.path.join(docs_dir(root), check_name(name))
    found = [base + e for e in EXTS if os.path.isfile(base + e)]
    if len(found) > 1:
        raise DocError("doc %r is both %s and %s: rename or delete one" % (
            name, os.path.relpath(found[0], root), os.path.relpath(found[1], root)))
    return found[0] if found else base + new


def is_concept(root, name):
    return path(root, name).endswith(".aic")


def diag_dir(root, sdir, name):
    """Where doc `name`'s compile diagnostics live: a concept doc's are the
    project's (.aic/concepts/), any other doc's the worker session's `sdir`."""
    return os.path.join(paths.aic_dir(root), "concepts") if is_concept(root, name) else sdir


def check_not_old_concepts(name, text):
    """A .md doc still marked `concepts` (concept docs are .aic now): DocError,
    so it is never compiled as a spec."""
    if marker(text).get("old_concepts"):
        raise DocError(OLD_CONCEPTS % (name, name))


def sent_path(sdir, name):
    return os.path.join(sdir, "sent.%s.md" % check_name(name))


def diag_path(sdir, name):
    return os.path.join(sdir, "diagnostics.%s.json" % check_name(name))


def marker(text):
    """Settings from the doc's first line: {"compile": bool, "prompt": str|None}
    (+ "compile_template" for `compile=NAME`, "old_concepts" for the old concept
    doc marker)."""
    first = (text or "").split("\n", 1)[0]
    m = MARKER.match(first)
    out = {"compile": False, "prompt": None}
    if m:
        for tok in m.group(1).split():
            k, _, v = tok.partition("=")
            if k == "compile":
                out["compile"] = True
                if v:
                    out["compile_template"] = v
            elif k == "prompt" and v:
                out["prompt"] = v
            elif k == "concepts":
                out["old_concepts"] = True
    return out


def strip_marker(text):
    """The doc without its marker line (what the worker is sent)."""
    first, _, rest = (text or "").partition("\n")
    return rest if MARKER.match(first) else (text or "")


def read(root, name):
    return paths.read_text(path(root, name))


def listing(root):
    """[{name, path, mtime, compile, compile_template, prompt, concepts, old_concepts}],
    most recently modified first. A name taken by both a .md and a .aic is listed twice."""
    d = docs_dir(root)
    out = []
    for f in os.listdir(d) if os.path.isdir(d) else []:
        name, ext = os.path.splitext(f)
        if ext not in EXTS or not NAME.match(name):
            continue
        p = os.path.join(d, f)
        concept = ext == ".aic"
        m = {"compile": True, "prompt": None} if concept else marker(paths.read_text(p))
        out.append({"name": name, "path": os.path.relpath(p, root), "mtime": os.path.getmtime(p),
                    "compile": m["compile"], "compile_template": m.get("compile_template"),
                    "prompt": m["prompt"], "concepts": concept, "old_concepts": m.get("old_concepts", False)})
    out.sort(key=lambda x: -x["mtime"])
    return out


def resolve(root, name):
    """Check `name`; -> the doc's absolute path. A doc that does not exist is
    an error (compile/ask/submit need its text)."""
    p = path(root, name)
    if not os.path.isfile(p):
        raise DocError("no doc %r (%s)" % (name, os.path.relpath(p, root)))
    return p
