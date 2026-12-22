"""Prompt templates: what a submit sends to the worker.

A template is markdown with a small front matter:

    ---
    description: one line for the picker
    header: "Typed as your own words: asks the worker to act on the body"
    requires: [changed]      # refuse to render while these are empty
    marks_sent: true         # the doc counts as sent (diff base for the next submit)
    writes_doc: true         # the worker may write the doc: a send grants that concept doc for its turn (hook.py)
    input: Message           # {{input}} is asked for with this prompt
    ---
    body: pasted under the header

The header is typed into the worker as the human, the body pasted (Claude Code
treats pasted text as data unless typed words ask for it). Syntax, in header
and body: {{var}}, {{#var}}..{{/var}} (kept if non-empty), {{^var}}..{{/var}}
(kept if empty), \\{{ for a literal {{. Whitespace-only counts as empty. A line
holding only a section tag disappears with its newline. Values are inserted
once and never re-scanned.

Lookup, first match wins: project .aic/prompts/, user
$XDG_CONFIG_HOME/aic/prompts/, built-in aic/prompts/.
"""
import difflib
import hashlib
import os
import re
import unicodedata

from . import anchors, docs, paths

BUILTIN_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "prompts")
KEYS = {"description", "header", "requires", "marks_sent", "writes_doc", "input"}
VARS = ["doc", "doc.name", "selection", "selection.lines", "content", "previous", "changed", "diff",
        "anchors", "hand_edits", "diagnostics", "input", "concept", "several", "scope", "change", "tests",
        "start_rules"]
DOC_VARS = {"doc", "selection", "content", "previous", "changed", "diff", "diagnostics", "concept", "several",
            "scope"}
# {{tests}}: whether the worker adds tests (`--tests`/`--no-tests`; the last choice is the project's, in
# .aic/settings.json; default: add them)
TESTS = {True: "Add tests for each change.", False: "No tests, unless absolutely necessary."}
# {{start_rules}}: how the human's `start` file is written (`aic run` lists it; build and start send it)
START_RULES = """How my `start` file works (`start NAME` in my shell runs a command, a bare `start` runs main):
- It is an executable bash file named `start` at the project root, read by argc (https://github.com/sigoden/argc).
- One function per command, with `# @cmd <what it does>` above it, `# @arg` / `# @option` / `# @flag` for its
  arguments, and `# @meta require-tools x,y` for the tools it needs.
- An untagged `main()` is what a bare `start` does: it opens the long-running services with `send NAME` (one tmux
  window each, running `./start NAME`).
- Commands run in the foreground and never daemonise.
- The last two lines are:
  eval "$(start-tool extend)"
  eval "$(argc --argc-eval "$0" "$@")"
- Keep my existing commands, their names and my style. A `start` that is a plain shell script stays plain: don't
  convert it to argc.
- A new command's name must not occur in `start-tool --help` (build, install, create, run...): my `start NAME`
  would run start-tool's command as well. Never rename an existing command for this.
- Never put secrets in it: read them from the environment.
- Check it with `argc --argc-export start` (it parses the file and runs nothing). Run only commands that are
  clearly safe and end by themselves (the tests, a listing). Never run one that deploys, publishes, deletes or
  changes data, or reaches another machine, and don't leave a server running. Tell me which ones you didn't try."""
TAG = re.compile(r"\\\{\{|\{\{([#^/]?)\s*([\w.]+)\s*\}\}")
STANDALONE = re.compile(r"[ \t]*\{\{[#^/]\s*[\w.]+\s*\}\}[ \t]*\n?\Z")
# Typed as the human: no digits (a dialog could take them as menu choices),
# no @ (opens Claude Code's file picker, Enter accepts), no \, and nothing
# invisible: control/format/private/unassigned characters (zero-width, bidi,
# Unicode tags) would type words the human never saw in the preview.
HEADER_ASCII_BAD = set("@\\")
# shown as nothing (or as a plain space) in a preview or a diff, yet text
HIDDEN = {"Cc", "Cf", "Cs", "Zl", "Zp", "Zs"}  # (Zs: every space but " ")
HIDDEN_EXTRA = {"\u034f", "\u115f", "\u1160", "\u3164", "\uffa0"}  # blank-looking letters
MAX_HEADER = 300
# in the pasted body: hidden text (Unicode tags) and bidi overrides
# (and C0 controls but tab and newline: ESC could end tmux's bracketed paste early, a CR acts as Enter)
BODY_BAD = re.compile("[\U000E0000-\U000E007F\u202A-\u202E\u2066-\u2069\x00-\x08\x0b-\x1f\x7f]")
PREFIX = "[aic] "
ANCHOR_INTRO = "\n\nReferenced context (resolved from my @anchors):\n\n"
EDITS_INTRO = "\n\nMy hand edits since my last message: "


class PromptError(Exception):
    pass


# -- loading ------------------------------------------------------------------
def dirs(root):
    """[(source, dir)] in lookup order."""
    cfg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return [("project", os.path.join(paths.aic_dir(root), "prompts")),
            ("user", os.path.join(cfg, "aic", "prompts")),
            ("built-in", BUILTIN_DIR)]


QUOTED = re.compile(r'"((?:[^"\\]|\\.)*)"\s*(#.*)?\Z|\'([^\']*)\'\s*(#.*)?\Z')


def _value(raw):
    """A front-matter value: "quoted" (\\" inside) or 'quoted', then an
    optional # comment; unquoted: a ` #` starts a comment (quote values with #)."""
    raw = raw.strip()
    m = QUOTED.match(raw)
    if m:
        return m.group(1).replace('\\"', '"') if m.group(1) is not None else m.group(3)
    if raw[:1] in ('"', "'"):
        raise PromptError("unclosed quote or text after the closing quote: %s" % raw)
    raw = re.sub(r"\s+#.*$", "", raw)  # trailing comment
    if raw.startswith("[") and raw.endswith("]"):
        return [x.strip().strip("\"'") for x in raw[1:-1].split(",") if x.strip()]
    if raw in ("true", "false"):
        return raw == "true"
    return raw


def front_matter(text, name, keys):
    """-> (meta dict, body). Front matter: `key: value` lines between `---`
    lines, every key one of `keys`."""
    text = text.replace("\r\n", "\n")
    meta, body = {}, text
    if text.startswith("---\n"):
        end = text.find("\n---", 3)
        if end < 0:
            raise PromptError("template %s: front matter is not closed with ---" % name)
        for i, line in enumerate(text[4:end].split("\n")):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            k, sep, v = line.partition(":")
            k = k.strip()
            if not sep or k not in keys:
                raise PromptError("template %s: front matter line %d: unknown key %r (known: %s)"
                                  % (name, i + 2, k, ", ".join(sorted(keys))))
            try:
                meta[k] = _value(v)
            except PromptError as e:
                raise PromptError("template %s: front matter line %d: %s" % (name, i + 2, e))
        body = text[end + 4:]
        body = body[1:] if body.startswith("\n") else body
    return meta, body


def parse(text, name="?"):
    """-> (meta dict, body)."""
    meta, body = front_matter(text, name, KEYS)
    if not isinstance(meta.get("header"), str) or not meta["header"].strip():
        raise PromptError("template %s: needs a `header:` (your typed request to the worker)" % name)
    req = meta.get("requires") or []
    meta["requires"] = req if isinstance(req, list) else [req]
    for r in meta["requires"]:
        if r not in VARS:
            raise PromptError("template %s: requires unknown %r (known: %s)" % (name, r, ", ".join(VARS)))
    meta["marks_sent"] = meta.get("marks_sent") is True
    meta["writes_doc"] = meta.get("writes_doc") is True
    _tree(meta["header"], name)  # syntax errors surface at load time
    _tree(body, name)
    return meta, body


def _check_name(name):
    try:
        return docs.check_name(name)
    except docs.DocError:
        raise PromptError("bad template name %r: use letters, digits, _ . - (no /, no ..)" % (name,))


def locate(dirs, name):
    """[(source, path)] of template `name` in `dirs`, in lookup order (the first wins)."""
    _check_name(name)
    return [(source, os.path.join(d, name + ".md")) for source, d in dirs
            if os.path.isfile(os.path.join(d, name + ".md"))]


def templates(dirs):
    """[{name, source, path, overrides}]: every template name in `dirs` once
    (the one that wins; `overrides` = the sources it shadows), sorted."""
    seen, out = {}, []
    for source, d in dirs:
        try:
            files = sorted(os.listdir(d)) if os.path.isdir(d) else []
        except OSError:
            continue
        for f in files:
            name, ext = os.path.splitext(f)
            if ext != ".md" or not docs.NAME.match(name) or ".." in name:
                continue
            if name in seen:
                seen[name]["overrides"].append(source)
                continue
            seen[name] = {"name": name, "source": source, "path": os.path.join(d, f), "overrides": []}
            out.append(seen[name])
    out.sort(key=lambda x: x["name"])
    return out


def find(root, name, builtin_only=False):
    """-> dict(name, source, path, meta, body) for template `name`."""
    found = [f for f in locate(dirs(root), name) if not builtin_only or f[0] == "built-in"]
    if not found:
        raise PromptError("no prompt template %r (looked in %s)" % (
            name, ", ".join(d for _, d in dirs(root))))
    source, p = found[0]
    meta, body = parse(paths.read_text(p), name)
    return {"name": name, "source": source, "path": p, "meta": meta, "body": body,
            "shadows": [s for s, _ in found[1:]]}


def needs_doc(root, name):
    """Does template `name` use the doc's text (else it renders without one)?"""
    t = find(root, name)
    return any(_uses(t["meta"]["header"] + t["body"], v) for v in DOC_VARS)


def listing(root):
    """Every template once (see templates()); broken ones carry `error`."""
    out = templates(dirs(root))
    for item in out:
        try:
            meta, body = parse(paths.read_text(item["path"]), item["name"])
            item.update(description=meta.get("description") or "", header=meta["header"],
                        requires=meta["requires"], input=meta.get("input"),
                        marks_sent=meta["marks_sent"], writes_doc=meta["writes_doc"],
                        uses_input=_uses(meta["header"] + body, "input"),
                        uses_concept=_uses(meta["header"] + body, "concept"))
        except PromptError as e:
            item["error"] = str(e)
    return out


# -- the template language ----------------------------------------------------
def _standalone(text):
    """Drop the line around a tag that is alone on its line (keep the tag)."""
    out = []
    for line in text.splitlines(True):
        out.append(line.strip() if STANDALONE.match(line) else line)
    return "".join(out)


def _tree(text, name="?", known=None):
    """-> nested list of str | ("var", name) | ("sec", name, inverted, children).
    known: the variable names (default: the submit template ones)."""
    known = known or VARS
    text = _standalone(text)
    root, stack, pos = [], [], 0
    cur = root
    for m in TAG.finditer(text):
        if m.start() > pos:
            cur.append(text[pos:m.start()])
        pos = m.end()
        if m.group(0) == "\\{{":
            cur.append("{{")
            continue
        kind, var = m.group(1), m.group(2)
        if var not in known:
            raise PromptError("template %s: unknown {{%s}} (known: %s)" % (name, var, ", ".join(known)))
        if kind in ("#", "^"):
            if any(s[0] == var for s in stack):
                raise PromptError("template %s: {{%s%s}} nested inside itself" % (name, kind, var))
            node = ("sec", var, kind == "^", [])
            cur.append(node)
            stack.append((var, cur))
            cur = node[3]
        elif kind == "/":
            if not stack or stack[-1][0] != var:
                raise PromptError("template %s: {{/%s}} does not close the open section%s" % (
                    name, var, (" {{#%s}}" % stack[-1][0]) if stack else ""))
            cur = stack.pop()[1]
        else:
            cur.append(("var", var))
    if stack:
        raise PromptError("template %s: {{#%s}} is never closed" % (name, stack[-1][0]))
    if pos < len(text):
        cur.append(text[pos:])
    return root


def _uses(text, var):
    try:
        return any(_walk(_tree(text), lambda n: n[1] == var))
    except PromptError:
        return False


def _walk(nodes, pred):
    for n in nodes:
        if isinstance(n, tuple):
            if pred(n):
                yield n
            if n[0] == "sec":
                yield from _walk(n[3], pred)


def _empty(v):
    return not (v or "").strip()


def _render(nodes, values, emitted):
    """Render; `emitted` collects ("text"|var, str) in output order (for anchors)."""
    out = []
    for n in nodes:
        if isinstance(n, str):
            out.append(n)
            emitted.append(("text", n))
        elif n[0] == "var":
            v = values.get(n[1]) or ""
            out.append(v)
            emitted.append((n[1], v))
        elif _empty(values.get(n[1])) == n[2]:  # section kept
            out.append(_render(n[3], values, emitted))
    return "".join(out)


def is_hidden(c):
    return c not in "\t\n " and (unicodedata.category(c) in HIDDEN or c in HIDDEN_EXTRA)


def hidden(s):
    """The hidden characters of `s` (see HIDDEN), as sorted U+XXXX names."""
    return sorted({"U+%04X" % ord(c) for c in s if is_hidden(c)})


def header_problems(h):
    """Characters of `h` that must never be typed as the human, as readable names
    (also private-use and unassigned ones: no one knows what they show)."""
    bad = []
    for c in h:
        cat = unicodedata.category(c)
        if c in HEADER_ASCII_BAD or cat in ("Nd", "Co", "Cn") or is_hidden(c):
            name = repr(c) if c.isprintable() else "U+%04X" % ord(c)
            if name not in bad:
                bad.append(name)
    return bad


def check_header(header):
    """The header as it will be typed: one line, `[aic] ` first, nothing a
    terminal UI could take as a command, nothing invisible. Raises PromptError."""
    h = " ".join((header or "").split())
    if not h:
        raise PromptError("the header is empty: it is your typed request to the worker")
    if not h.startswith("[aic]"):
        h = PREFIX + h
    bad = header_problems(h)
    if bad:
        raise PromptError("the header can't contain %s (it is typed into the worker as you: digits could pick "
                          "dialog options, @ opens the file picker, invisible characters type words nobody "
                          "saw); move that into the body" % " ".join(bad))
    if len(h) > MAX_HEADER:
        raise PromptError("the header is %d characters; keep it under %d (details go in the body)" % (len(h), MAX_HEADER))
    return h


CONTROLS = re.compile("[\x00-\x08\x0b-\x1f\x7f]")


def visible(text):
    """Text that comes from files (the doc, anchors' content, diffs): its control characters (but tab and
    newline) shown as their visible symbols (U+2400 + code, DEL U+2421), so it can be sent: the human can't
    take them out of a file the prompt quotes. Template text and typed input are refused instead (check_body)."""
    return CONTROLS.sub(lambda m: chr(0x2421 if m.group() == "\x7f" else 0x2400 + ord(m.group())), text or "")


def check_body(body):
    """Hidden text (Unicode tags), bidi overrides or control characters in the
    pasted body would show the human something other than what the worker
    reads (or end the paste early)."""
    bad = sorted({"U+%04X" % ord(c) for c in BODY_BAD.findall(body or "")})
    if bad:
        raise PromptError("the body contains invisible, control or direction-changing characters (%s): remove them"
                          % " ".join(bad))


# -- rendering ----------------------------------------------------------------
def _diagnostics_text(sdir, doc):
    d = paths.read_json(docs.diag_path(sdir, doc), {})
    lines = []
    for it in (d.get("items") or []) if isinstance(d, dict) else []:
        if not isinstance(it, dict):
            continue
        lines.append("- [%s] %s:%s %s" % (it.get("kind"), it.get("file"), it.get("line"),
                                          " ".join(str(it.get("message")).split())))
    return "\n".join(lines)


def _hash(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def settings_path(root):
    return os.path.join(paths.aic_dir(root), "settings.json")


def tests_choice(root, tests=None):
    """{{tests}}: add tests (True) or not. A choice given (True/False) becomes the project's last one;
    None: the last one, default True."""
    if tests is None:
        s = paths.read_json(settings_path(root), {})
        return not (isinstance(s, dict) and s.get("tests") is False)
    paths.update_json(settings_path(root), tests=bool(tests))
    return bool(tests)


def render(root, sid, prompt, doc=docs.DEFAULT, line_from=None, line_to=None, input_text=None,
           builtin_only=False, tests=None, change=None, back=None):
    """-> {"header", "body", "receipt"} (+ "tests_forms": {{tests}}'s two sentences, when the template
    places it). tests: True/False for {{tests}} (remembered), None: the project's last choice. change:
    {{change}}, what review.back asks to put back; back: what its send marks (the receipt's `back`). Raises
    PromptError (or DocError)."""
    from . import worker  # (worker imports this module)
    t = find(root, prompt, builtin_only)
    meta = t["meta"]
    uses = meta["header"] + t["body"]
    if "selection" in meta["requires"] and not line_from and _uses(uses, "concept"):
        raise PromptError("%s: select the concepts first (V in the concept doc, or --from N --to M)" % prompt)
    # no worker yet (sid None): nothing was sent and nothing edited since, so render from the doc alone
    sdir = paths.session_dir(root, sid) if sid else None
    raw = docs.read(root, doc)
    text = docs.strip_marker(raw)
    previous = paths.read_text(docs.sent_path(sdir, doc)) if sdir else ""
    st = (paths.read_json(os.path.join(sdir, "state.json"), {}) or {}) if sdir else {}
    selection, sel_lines = "", ""
    if line_from:
        lines = raw.splitlines()
        line_to = line_to or line_from
        first = line_from - 1
        if first == 0 and lines and docs.MARKER.match(lines[0]):
            first = 1  # the marker line is the doc's settings, not content
        selection = "\n".join(lines[first:line_to])
        sel_lines = "%d-%d" % (line_from, line_to)
    diff = ""
    if previous.strip() and previous != text:
        diff = "".join(difflib.unified_diff(previous.splitlines(True), text.splitlines(True),
                                            "spec (last submit)", "spec (now)"))
    edits = worker._human_edits_since(sdir, st.get("submit_seq", 0)) if sdir else []
    concept, built = {"text": "", "several": ""}, None
    # a concept doc's diagnostics are the project's (.aic/concepts/), not a worker's
    is_concept = docs.is_concept(root, doc)
    ddir = docs.diag_dir(root, sdir, doc)
    if is_concept and any(_uses(meta["header"] + t["body"], v) for v in ("concept", "several", "scope")):
        from . import concepts  # (concepts imports this module)
        concept = concepts.build(root, doc, line_from, line_to, keep=prompt == "optimize")
        built = concept["built"]
    values = {
        "doc": text.strip(), "doc.name": doc, "selection": selection, "selection.lines": sel_lines,
        "content": selection if line_from else text.strip(), "previous": previous,
        "changed": "yes" if text != previous else "", "diff": diff, "anchors": "",
        "hand_edits": ", ".join(edits), "diagnostics": _diagnostics_text(ddir, doc) if ddir else "",
        "input": input_text or "", "concept": concept["text"], "several": concept["several"],
        "scope": concept.get("scope_line") or "", "change": change or "", "start_rules": START_RULES,
    }
    for k in ("doc", "selection", "content", "previous", "diff", "diagnostics", "concept", "scope",
              "change"):  # (files' text)
        values[k] = visible(values[k])
    with_tests = _uses(uses, "tests")
    if with_tests:
        tests = tests_choice(root, tests)
        values["tests"] = TESTS[tests]
    if meta.get("input") is not None or _uses(meta["header"] + t["body"], "input"):
        if _empty(input_text):
            raise PromptError("template %s asks for input (%s)" % (prompt, meta.get("input") or "Message"))
    for r in meta["requires"]:
        if _empty(values.get(r)):
            why = {"changed": "the doc is unchanged since it was last sent",
                   "selection": "select lines in the doc first", "diff": "nothing changed since the last send",
                   "concept": "build from a concept doc (.aic/docs/<name>.aic)",
                   "change": "`aic review back` renders it"}
            raise PromptError("%s: nothing to send: {{%s}} is empty%s" % (
                prompt, r, (" (%s)" % why[r]) if r in why else ""))

    body_tree = _tree(t["body"], prompt)
    emitted = []
    # first pass: what the anchors come from (with `anchors` non-empty, so
    # {{#anchors}}/{{^anchors}} sections take the branch the final body takes
    # whenever there are anchors to show)
    _render(body_tree, dict(values, anchors="\0"), emitted)
    src = []
    for kind, v in emitted:
        if kind in ("text", "input", "selection") or (kind == "content" and line_from):
            src.append(v)
        elif kind == "diff":
            src.append("\n".join(l[1:] for l in v.splitlines() if l.startswith("+") and not l.startswith("+++")))
        elif kind in ("doc", "content") and not ((diff and any(k == "diff" for k, _ in emitted))):
            src.append(v)
    ref = anchors.blocks("\n".join(src), root, sid, for_worker=True)
    values["anchors"] = ref = visible(ref)
    final = []
    body = _render(body_tree, values, final).strip("\n")
    placed = {k for k, _ in final}  # what the body really emitted, not just mentions
    if ref and "anchors" not in placed:
        body += ANCHOR_INTRO + ref
    if edits and "hand_edits" not in placed:
        body += EDITS_INTRO + values["hand_edits"]
    header = check_header(_render(_tree(meta["header"], prompt), values, []))
    check_body(body)
    receipt = {"prompt": prompt, "source": t["source"], "doc": doc, "marks_sent": meta["marks_sent"],
               "sid": sid, "seq_of": sid,  # (where it goes, which the human may change; whose trace `seq` counts)
               "sent": text if meta["marks_sent"] else None, "previous_hash": _hash(previous),
               # a diff/previous in the body goes stale like a marks_sent send does
               "uses_previous": bool(placed & {"diff", "previous", "changed"}),
               "edits_sent": bool(edits), "seq": paths.last_seq(sdir) if sdir else 0,
               "writes_doc": meta["writes_doc"], "shadows": t["shadows"]}
    if built and "concept" in placed:  # (a send records them: .aic/concepts/<doc>.sent.json)
        receipt["built"] = built
        if concept.get("scope"):  # (and what it is about: the session's scopes.json, review.py)
            receipt["scope"] = concept["scope"]
    if back and "change" in placed:
        receipt["back"] = back
    out = {"header": header, "body": body, "receipt": receipt}
    warnings = []  # (one line each: `aic render` prints them on stderr, an editor shows them)
    if concept.get("several") and "concept" in placed and not _uses(uses, "several"):
        warnings.append("template %s does not use {{several}}: its words may speak of one concept while it sends "
                        "%d" % (prompt, len(built or [])))
    if concept.get("stale") and "concept" in placed:
        from . import concepts
        warnings.append("%s: %s" % (doc, concepts.STALE))
    if warnings:
        out["warnings"] = warnings
    if with_tests:  # (a send remembers the choice; the editor swaps the sentence in its preview)
        receipt["tests"] = tests
        out["tests_forms"] = {"on": TESTS[True], "off": TESTS[False]}
    return out


def check_receipt(root, sid, receipt):
    """Before sending a rendered prompt: a well-formed receipt (it comes from a
    file), and the doc not sent as work since it was rendered (its diff would
    be stale). Raises PromptError (DocError for a bad doc name)."""
    doc = docs.check_name(receipt.get("doc"))
    sdir = paths.session_dir(root, sid)
    last = paths.last_seq(sdir)
    seq = receipt.get("seq")
    if not (isinstance(seq, int) and not isinstance(seq, bool) and 0 <= seq) \
            or seq > last and receipt.get("seq_of", sid) == sid:
        raise PromptError("bad receipt: seq %r" % (seq,))
    if not isinstance(receipt.get("marks_sent"), bool) or not isinstance(receipt.get("prompt"), str) \
            or not isinstance(receipt.get("sent"), (str, type(None))) \
            or not isinstance(receipt.get("edits_sent", False), bool) \
            or not isinstance(receipt.get("tests", False), bool) or not isinstance(receipt.get("writes_doc", False), bool):
        raise PromptError("bad receipt: render the prompt again")
    if receipt["marks_sent"] or receipt.get("uses_previous"):
        cur = paths.read_text(docs.sent_path(sdir, doc))
        if _hash(cur) != receipt.get("previous_hash") and receipt.get("seq_of", sid) != sid:
            raise PromptError("this goes by what another session was last sent of %s: attach the session it is for "
                              "and render it again" % doc)
        if _hash(cur) != receipt.get("previous_hash"):
            raise PromptError("%s was sent to the worker after this prompt was rendered; render it again" % doc)
    built = receipt.get("built", [])
    if not (isinstance(built, list) and all(isinstance(b, dict) and isinstance(b.get("key"), str)
                                            and isinstance(b.get("text"), str) for b in built)):
        raise PromptError("bad receipt: built")
    scope, back = receipt.get("scope"), receipt.get("back")
    if scope is not None and not (isinstance(scope, dict) and isinstance(scope.get("own"), list)):
        raise PromptError("bad receipt: scope")
    if back is not None and not (isinstance(back, dict) and isinstance(back.get("turn"), int)
                                 and isinstance(back.get("id"), str) and isinstance(back.get("events"), list)
                                 and all(isinstance(back.get(k, []), list) and all(isinstance(u, str) for u in back.get(
                                     k, [])) for k in ("units", "keys"))):
        raise PromptError("bad receipt: back")
