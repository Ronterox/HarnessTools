"""Live feedback while a model call runs.

A model call takes seconds to minutes; without feedback it looks hung. Every
`claude -p` aic runs goes through compiler.run_claude, which streams the call
(`--output-format stream-json --include-partial-messages`) whenever someone
watches it, and feeds each event to a Call:

- on a terminal (stderr is a TTY, no -q): a status line redrawn in place,
  cargo-style: "   Compiling app ⠙ 12s · sonnet-5-5 · Read auth.py", the
  model's text and thinking as dim one-line snippets above it, then
  "    Finished compile app in 3.6s · 12.4k in / 380 out · cache 9.1k · $0.02";
- for editors: .aic/progress/<pid>-<n>.json, rewritten as the call goes and
  left with state "done" (or "error") and the summary at the end; the editor
  shows it and deletes the file. Written when the project has .aic/ and the
  call is streamed (AIC_PROGRESS=1 in the environment asks for that without
  a terminal: Neovim sets it).

Nothing here ever writes to stdout.
"""
import itertools
import os
import re
import sys
import threading
import time

from . import paths, style

QUIET = False  # -q: no status line, no Finished line (and so no stream unless an editor asks: AIC_PROGRESS)
COLOR = "auto"  # the CLI's --color: always | never | auto
SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
VERBS = {"compile": "Compiling", "concepts": "Compiling", "ask": "Asking", "whatif": "Asking", "fix": "Fixing",
         "outline": "Outlining", "find": "Finding", "expand": "Expanding", "compact": "Compacting"}
NOUNS = {"concepts": "compile", "whatif": "what-if"}  # (the Finished line names the task as the human knows it)
STALE = 600  # seconds after which a progress file nobody collected is removed
DONE_KEPT = 60  # ...and a finished one (an editor collects it within a second; terminal-only runs leave theirs)
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")  # (model text must never drive the terminal: OSC 52, CSI 2J...)
_seq = itertools.count(1)


def tty(out=None):
    out = out or sys.stderr
    try:
        return bool(out.isatty())
    except (AttributeError, ValueError):
        return False


def showing(out=None):
    """Draw the live line and the Finished line on `out` (default stderr)?"""
    return not QUIET and not style.agent() and tty(out)


def wanted():
    """Stream this call? Only when someone watches: a terminal, or an editor (AIC_PROGRESS)."""
    return showing() or os.environ.get("AIC_PROGRESS", "") not in ("", "0")


def _int(v):
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def _num(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def k(n):
    """Token counts as people read them: 380, 9.1k, 412k, 1.2M."""
    n = _int(n)
    if n < 1000:
        return str(n)
    if n < 100000:
        return ("%.1fk" % (n / 1000.0)).replace(".0k", "k")
    if n < 1000000:
        return "%dk" % round(n / 1000.0)
    return ("%.1fM" % (n / 1000000.0)).replace(".0M", "M")


def tokens(out):
    """(prompt tokens: input + cache read + cache write, output tokens, cache read) of a result."""
    u = out.get("usage") if isinstance(out.get("usage"), dict) else {}
    read = _int(u.get("cache_read_input_tokens"))
    return (_int(u.get("input_tokens")) + read + _int(u.get("cache_creation_input_tokens")),
            _int(u.get("output_tokens")), read)


def summary(out, seconds, what="", tools=None):
    """The Finished line's text: "<what> in 3.6s · 12.4k in / 380 out · cache 9.1k · $0.02"."""
    i, o, c = tokens(out)
    parts = ["%sin %.1fs" % (what + " " if what else "", _num(seconds)), "%s in / %s out" % (k(i), k(o))]
    if c:
        parts.append("cache " + k(c))
    parts.append("$%.2f" % _num(out.get("total_cost_usd")))
    tools = _int(tools)
    if tools:
        parts.append("%d tool call%s" % (tools, "" if tools == 1 else "s"))
    return " · ".join(parts)


def short_model(m):
    return oneline(m or "?").replace("claude-", "")


def oneline(s):
    """One line of plain text: control characters (escape sequences included) become spaces."""
    return " ".join(CONTROL.sub(" ", str(s or "")).split())


def _rel(p, root):
    p = p or "."
    if root and os.path.isabs(p):
        r = os.path.relpath(p, root)
        return p if r.startswith("..") else r
    return p


def doing(name, i, root=None):
    """A tool call as a few words: "Read auth.py:10-40", "Grep record_failure"."""
    return oneline(_doing(name, i, root))


def _doing(name, i, root):
    i = i if isinstance(i, dict) else {}
    if name == "Read":
        off, lim = i.get("offset"), i.get("limit")
        off, lim = _int(off), _int(lim)
        rng = ":%s-%s" % (off or 1, (off or 1) + lim - 1) if lim else ":%s-" % off if off else ""
        return "Read " + _rel(str(i.get("file_path") or ""), root) + rng
    if name == "Grep":
        return "Grep %s%s" % (i.get("pattern") or "", " in " + _rel(str(i["path"]), root) if i.get("path") else "")
    if name == "Glob":
        return "Glob %s" % (i.get("pattern") or "")
    if name == "StructuredOutput":
        return "writing the answer"
    return name or "?"


_PARTIAL = re.compile(r'"(file_path|pattern)"\s*:\s*"((?:[^"\\]|\\.)*)"')  # (once the value is complete)


class Call:
    """One model call's live state, fed with its stream-json events."""

    def __init__(self, task, doc, model, root=None, out=None, show=None):
        self.task, self.doc, self.model, self.root = task, oneline(doc) or None, oneline(model), root
        self.out = out or sys.stderr
        self.show = showing(self.out) if show is None else show
        self.st = style.Style(self.out, COLOR) if self.show else style.PLAIN
        self.result, self.error = "", ""
        self.t0 = time.time()
        self.now = "starting"
        self.tail = ""  # the text or thinking streaming in now
        self.pending = None  # a text block: shown once the model goes on (the last one is the answer)
        self.partial = ""  # a tool call's input as it streams in
        self.tools, self.msgs, self.state = 0, set(), "running"
        self.lock = threading.Lock()
        self.drawn = False
        self.written = 0.0
        self.file = None
        aic = paths.aic_dir(root) if root else None
        if aic and os.path.isdir(aic):
            self.file = os.path.join(aic, "progress", "%d-%d.json" % (os.getpid(), next(_seq)))
            _sweep(os.path.dirname(self.file))
        self.stop = threading.Event()
        self.ticker = None
        if self.show or self.file:  # (redraws the line; keeps the file's last step even when events pause)
            self.ticker = threading.Thread(target=self._tick, daemon=True)
            self.ticker.start()
        self._write(force=True)

    # -- events ---------------------------------------------------------------
    def __call__(self, ev):
        with self.lock:
            self._event(ev)
        self._write()

    def _event(self, ev):
        t = ev.get("type")
        if t == "system" and ev.get("subtype") == "init":
            self.model = oneline(ev.get("model")) or self.model
            self.now = "starting"
        elif t == "system" and ev.get("status") == "requesting":
            self.now, self.tail = "waiting for the model", ""
        elif t == "stream_event":
            self._partial(ev.get("event") or {})
        elif t == "assistant":
            m = ev.get("message") or {}
            if m.get("id"):
                self.msgs.add(m["id"])
            for c in m.get("content") or []:
                if not isinstance(c, dict):
                    continue
                if c.get("type") == "text" and oneline(c.get("text")):
                    self._flush()
                    self.pending = oneline(c["text"])
                elif c.get("type") == "thinking" and oneline(c.get("thinking")):
                    self._flush()
                    self._print(self.st("italic", " " * 13 + "thinking: ") + self._fit(oneline(c["thinking"]), 23,
                                                                                    "italic"))
                elif c.get("type") == "tool_use":
                    self._flush()
                    self.tools += 1
                    self.now, self.tail = doing(c.get("name"), c.get("input"), self.root), ""
        elif t == "user":
            self._flush()
            for c in (ev.get("message") or {}).get("content") or []:
                if isinstance(c, dict) and c.get("type") == "tool_result" and c.get("is_error"):
                    msg = c.get("content")
                    msg = msg if isinstance(msg, str) else " ".join(
                        x.get("text", "") for x in msg or [] if isinstance(x, dict))
                    self._print(self.st.status("Failed", "", "warning") + " " + self._fit(
                        "%s: %s" % (self.now, oneline(msg)), 13))

    def _partial(self, e):
        t = e.get("type")
        if t == "content_block_start":
            b = e.get("content_block") or {}
            self.tail = ""
            if b.get("type") == "tool_use":
                self.now = oneline(b.get("name")) or "?"
                self.partial = ""
            elif b.get("type") == "thinking":
                self.now = "thinking"
            elif b.get("type") == "text":
                self.now = "writing"
        elif t == "content_block_delta":
            d = e.get("delta") or {}
            if d.get("type") == "text_delta":
                self.tail = (self.tail + (d.get("text") or ""))[-400:]
            elif d.get("type") == "thinking_delta":
                self.tail = (self.tail + (d.get("thinking") or ""))[-400:]
            elif d.get("type") == "input_json_delta":
                self.partial = (self.partial + (d.get("partial_json") or ""))[-2000:]
                m = _PARTIAL.search(self.partial)
                if m and self.now.split(" ")[0] in ("Read", "Grep", "Glob"):
                    v = m.group(2).replace("\\\\", "\\").replace('\\"', '"')
                    self.now = oneline("%s %s" % (self.now.split(" ")[0], _rel(v, self.root)
                                                  if m.group(1) == "file_path" else v))

    def _flush(self):
        """The model went on after a text block: it was commentary, not the answer."""
        if self.pending:
            self._print(self.st("dim", " " * 13 + self._fit(self.pending, 13)))
            self.pending = None

    # -- terminal -------------------------------------------------------------
    def _width(self):
        """The width of the terminal we draw on (not stdout's: it may be redirected)."""
        try:
            return os.get_terminal_size(self.out.fileno()).columns or 100  # (0: a terminal that doesn't say)
        except (OSError, ValueError, AttributeError):  # (io.UnsupportedOperation is an OSError)
            return 100

    def _fit(self, s, used, name=None):
        room = max(self._width() - used - 1, 10)
        s = s if len(s) <= room else s[:room - 1] + "…"
        return self.st(name, s) if name else s

    def line(self):
        """The status line (no colour codes counted in its width)."""
        spin = SPIN[int((time.time() - self.t0) * 10) % len(SPIN)]
        verb = VERBS.get(self.task, "Running")
        segs = [(verb.rjust(12), "head"), (" " + self.doc, "bold") if self.doc else ("", None),
                (" " + spin, "cyan"), (" %ds" % (time.time() - self.t0), "dim"),
                (" · " + short_model(self.model), "dim"), (" · " + oneline(self.now), "cyan")]
        tail = oneline(self.tail)
        if tail:
            segs.append(("  " + tail[-80:], "dim"))
        room, out = self._width() - 1, ""
        for s, name in segs:
            if not s:
                continue
            if len(s) > room:
                s = s[:max(room - 1, 0)] + "…" if room > 1 else ""
            room -= len(s)
            out += self.st(name, s) if name else s
            if room <= 0:
                break
        return out

    def _print(self, text):
        """A permanent line above the status line (nothing when not shown)."""
        if not self.show:
            return
        self.out.write("\r\x1b[2K" + text + "\n")
        self.drawn = False
        self.out.flush()

    def _tick(self):
        while not self.stop.wait(0.1):
            with self.lock:
                if self.show and self.state == "running":
                    self.out.write("\r\x1b[2K" + self.line())
                    self.out.flush()
                    self.drawn = True
            self._write()

    def _clear(self):
        if self.ticker:
            self.stop.set()
            self.ticker.join()
            self.ticker = None
        if self.show and self.drawn:
            self.out.write("\r\x1b[2K")
            self.out.flush()
            self.drawn = False

    # -- the end --------------------------------------------------------------
    def stats(self):
        return {"tools": self.tools, "seconds": round(time.time() - self.t0, 1)}

    def finish(self, out):
        """The call returned `out` (its result): the Finished line, and the progress file says done."""
        what = ("%s %s" % (NOUNS.get(self.task, self.task), self.doc or "")).strip()
        seconds = time.time() - self.t0
        result = summary(out, seconds, what, self.tools)
        shown = self.st("bold", what) + " " + self.st.figures(summary(out, seconds, "", self.tools))
        with self.lock:
            self.result = result  # (before the state: the ticker writes the summary once it says done)
            self.state = "done"
            self.pending = None  # (the last text block is the answer: the command prints it)
        self._clear()
        if self.show:
            self.out.write(self.st.status("Finished", shown) + "\n")
            self.out.flush()
        self._write(force=True)

    def fail(self, err):
        with self.lock:
            self.error = oneline(err)
            self.state = "error"
        self._clear()
        self._write(force=True)

    def close(self):
        """Always called: a call interrupted (^C) leaves no status line and no running file behind."""
        self._clear()
        if self.state == "running":
            with self.lock:
                self.error = "interrupted"
                self.state = "error"
            self._write(force=True)

    def _write(self, force=False):
        if not self.file or (not force and time.time() - self.written < 0.3):
            return
        self.written = time.time()
        with self.lock:
            d = {"pid": os.getpid(), "task": self.task, "doc": self.doc, "verb": VERBS.get(self.task, "Running"),
                 "model": self.model, "started": self.t0, "updated": self.written, "state": self.state,
                 "doing": self.now, "text": oneline(self.tail)[-200:], "tools": self.tools,
                 "seconds": round(self.written - self.t0, 1)}
            if self.state == "done":
                d["summary"] = "Finished " + self.result
            elif self.state == "error":
                d["error"] = self.error
        try:
            paths.write_json(self.file, d)
        except OSError:  # (feedback never breaks a call)
            self.file = None


def _sweep(d):
    """Progress files no editor collected: older than STALE, finished more than DONE_KEPT ago, or left
    running by a process that died."""
    try:
        names = os.listdir(d)
    except OSError:
        return
    for n in names:
        p = os.path.join(d, n)
        try:
            pid = int(n.split("-")[0])
            age = time.time() - os.path.getmtime(p)
        except (ValueError, OSError):
            continue
        state = (paths.read_json(p) or {}).get("state")
        if age > STALE or (state in ("done", "error") and age > DONE_KEPT) or \
                (state == "running" and not paths.pid_alive(pid)):
            try:
                os.unlink(p)
            except OSError:
                pass
