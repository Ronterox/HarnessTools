"""Colour for aic's human output, cargo/rustc style.

Cyan is the main colour (gutters, `-->`, line numbers, section names), bold
for names, green for done, yellow for warnings and to-build, red for errors,
dim for paths and secondary detail. Status verbs are right-aligned to 12
columns as cargo prints them ("   Compiling app", "    Finished in 3.4s").

Colour is for humans only, decided per stream: on when that stream is a
terminal, off with NO_COLOR, forced with FORCE_COLOR or CLICOLOR_FORCE (not
"0"). Never when an agent runs aic (CLAUDECODE=1: the worker's own shell, as
in `aic history | head`; AIC_ROLE: the compiler): what it reads stays plain.
Machine output (--json, `aic hook`, files, what is sent to the worker) is
always written with PLAIN.
"""
import os
import re

COLORS = {
    # rustc's own (aic compile FILE prints exactly what rustc would; 256-colour 9-14 are the theme's bright ones)
    "error": "1;38;5;9", "warning": "1;38;5;11", "note": "1;38;5;10", "help": "1;38;5;14", "blue": "1;38;5;12",
    "red": "38;5;9", "green": "38;5;10",
    # everything else: the 16 ANSI colours, so the terminal theme picks shades readable on dark and light
    "bold": "1", "dim": "2", "italic": "2;3", "cyan": "36", "head": "1;36", "ok": "1;32", "good": "32",
    "yellow": "33", "bad": "31", "magenta": "35", "method": "1;35", "url": "34", "param": "2;3;34",
}
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")
STATES = {"ok": "good", "done": "good", "to-build": "yellow", "unspecified": "yellow", "incoherent": "yellow",
          "warning": "yellow", "mismatch": "bad", "error": "bad", "failed": "bad"}  # (the rest: dim)
ENTRY_KINDS = ("error handler", "python -m", "python", "commands", "command", "hook", "test", "run")
DATA = ("table", "session", "g", "config", "env", "file", "cookie", "header", "form", "args", "json")
_M = "|".join(METHODS)
_TOKEN = re.compile(r"""
    (?P<route>\b(?:%(m)s)(?:,(?:%(m)s))*\s+/[^\s,;)\]]*)
  | (?P<method>\b(?:%(m)s)(?:,(?:%(m)s))*\b)
  | (?P<codes>\b(?:codes?|status|error\ handler)\s+[1-5]\d\d(?:\s*,\s*[1-5]\d\d)*)
  | (?P<data>\b(?:%(d)s):[\w.\-/]+)
  | (?P<span>[\w.\-/<>~]*\w\.\w+:\d+(?:-\d+)?)
  | (?P<unit>[\w.\-/~]*\w\.\w+:[A-Za-z_<][\w.<>]*)
  | (?P<line>\bL\d+\b)
  | (?P<anchor>(?<![\w@])@[\w./~:\-]+[\w/])
  | (?P<arrow>->|→)
  | (?P<aside>\((?:[^()\n]{0,60})\))
  | (?P<pane>(?<!\w)%%\d+\b)
  | (?P<num>(?<![\w./\-])\$?\d+(?:\.\d+)?[kM%%]?(?![\w./\-]))
""" % {"m": _M, "d": "|".join(DATA)}, re.X)
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _forced():
    return any(os.environ.get(k, "") not in ("", "0") for k in ("FORCE_COLOR", "CLICOLOR_FORCE"))


def agent():
    """Is a Claude Code agent running aic (its output goes into the model's context)?"""
    return os.environ.get("CLAUDECODE") == "1" or bool(os.environ.get("AIC_ROLE"))


def enabled(stream, when="auto"):
    """Colour on `stream`? when: "always" | "never" | "auto" (the environment, then the stream)."""
    if agent():
        return False
    if when in ("always", "never"):
        return when == "always"
    if os.environ.get("NO_COLOR"):
        return False
    if _forced():
        return True
    try:
        return bool(stream.isatty())
    except (AttributeError, ValueError):  # (no isatty, or a closed stream)
        return False


class Style:
    """st(name, text) colours text when on. on: a bool, or a stream to decide by."""

    def __init__(self, on=False, when="auto"):
        self.on = on if isinstance(on, bool) else enabled(on, when)

    def __call__(self, name, s):
        return "\x1b[%sm%s\x1b[0m" % (COLORS[name], s) if self.on and s else s

    def status(self, verb, what="", name="ok"):
        """cargo's status line: the verb right-aligned in 12 columns, bold."""
        return ("%s %s" % (self(name, verb.rjust(12)), what)).rstrip()

    def say(self, msg, name="ok"):
        """A one-line message as a status line: its first word is the verb."""
        verb, _, rest = msg.partition(" ")
        return self.status(verb[:1].upper() + verb[1:], self.auto(rest), name)

    def pad(self, name, s, width):
        """s left-aligned in `width` columns, then coloured (escapes don't count)."""
        return self(name, s) + " " * max(width - len(s), 0)

    # -- tokens: the same thing looks the same in every command ------------------
    def span(self, f, start=None, end=None):
        """file:10-20: the file as it is, the lines cyan."""
        if start is None:
            return f
        return f + self("cyan", ":%s" % start + ("-%s" % end if end is not None and end != start else ""))

    def unit(self, uid):
        """A unit id `file:symbol`: the symbol bold, apart from its file."""
        f, sep, sym = uid.rpartition(":")
        return f + self("dim", sep) + self("bold", sym) if f and sym and "/" not in sym else uid

    def key(self, k):
        """A concept key `app/notes/share`: the path to it dim, its own name bold."""
        up, sep, leaf = k.rpartition("/")
        return self("dim", up + sep) + self("bold", leaf)

    def line(self, n):
        """A concept doc line: L12."""
        return self("cyan", "L%s" % n)

    def code(self, c):
        """An HTTP status code by class: 2xx green, 3xx cyan, 4xx yellow, 5xx red."""
        return self({"2": "good", "3": "cyan", "4": "yellow", "5": "bad"}.get(str(c)[:1], "bold"), str(c))

    def route(self, s):
        """"GET,POST /notes/<int:note_id>": methods bold magenta, the path blue, its <params> dim."""
        methods, _, path = s.partition(" ")
        return self("method", methods) + (" " + "".join(
            self("param", x) if x.startswith("<") else self("url", x) for x in re.split(r"(<[^>]*>)", path) if x)
            if path else "")

    def entry(self, label):
        """An entry point's label: a route, or its kind dim and its name cyan
        ("hook before_app_request", "error handler 404,500", "run bin/aic")."""
        if re.match(r"(?:%s)(?:,(?:%s))*(?:\s|$)" % (_M, _M), label):
            return self.route(label)
        for kind in ENTRY_KINDS:
            if label.startswith(kind + " "):
                rest = label[len(kind):]
                return self("dim", kind) + (re.sub(r"\d+", lambda m: self.code(m.group()), rest)
                                            if kind == "error handler" else self("cyan", rest))
        return self("cyan", label)

    def data(self, s):
        """`table:notes`, `session:uid`...: the kind dim, the name magenta."""
        kind, sep, name = s.partition(":")
        return self("dim", kind + sep) + self("magenta", name) if sep else self("magenta", s)

    def state(self, s):
        """A status: ok green, to-build/unspecified yellow, mismatch/errors red, others dim."""
        return self(STATES.get(s, "dim"), s)

    def aside(self, s):
        """A count or remark in brackets: (1 hop), (+9 more), (none)."""
        return self("dim", s)

    def figures(self, s):
        """Costs, tokens, seconds: the numbers as they are, the words and units around them dim."""
        if not self.on:
            return s
        return "".join(self("dim", x) if i % 2 == 0 else x
                       for i, x in enumerate(re.split(r"(\d+(?:\.\d+)?)", s)))

    def anchors(self, text):
        """Only the @anchors cyan (for text a person wrote)."""
        if not self.on or not text:
            return text
        return re.sub(r"(?<![\w@])@[\w./~:\-]+[\w/]", lambda m: self("cyan", m.group()), text)

    def value(self, v):
        """A JSON-ish value: true green, false/null dim, numbers bold, the rest as aic text."""
        if v is True:
            return self("good", "True")
        if v is False or v is None:
            return self("dim", str(v))
        if isinstance(v, (int, float)):
            return self("bold", str(v))
        return self.auto(str(v))

    def md(self, text):
        """Markdown as a terminal shows it (the text unchanged): headings bold cyan, fences dim,
        `code` cyan, @anchors cyan, and inside a diff fence +lines green, -lines red, @@ cyan."""
        if not self.on:
            return text
        out, fence = [], None
        for l in text.split("\n"):
            if l.startswith("```"):
                fence = None if fence is not None else l[3:].strip()
                out.append(self("dim", l))
            elif fence == "diff" or (fence is not None and l[:2] in ("@@", "+ ", "- ")):
                out.append(self("good", l) if l.startswith("+") and not l.startswith("+++") else
                           self("bad", l) if l.startswith("-") and not l.startswith("---") else
                           self("cyan", l) if l.startswith("@@") else self("dim", l) if l[:4] in ("diff", "inde")
                           else l)
            elif fence is not None:
                out.append(l)
            elif l.startswith("#"):
                out.append(self("head", l))
            else:
                out.append(self.anchors(re.sub(r"`[^`\n]+`", lambda m: self("cyan", m.group()), l)))
        return "\n".join(out)

    def auto(self, text):
        """aic's own one-line text (never model prose), coloured token by token: routes, status
        codes, data, file:lines, file:symbol, Lnn, @anchors, arrows, (asides), %panes, numbers."""
        if not self.on or not text:
            return text
        out, at = [], 0
        for m in _TOKEN.finditer(text):
            out.append(text[at:m.start()])
            at = m.end()
            g, t = m.lastgroup, m.group()
            if g == "route":
                out.append(self.route(t))
            elif g == "method":
                out.append(self("method", t))
            elif g == "codes":
                word, nums = re.match(r"(\D+)(.*)", t).groups()
                out.append(word + re.sub(r"\d+", lambda x: self.code(x.group()), nums))
            elif g == "data":
                out.append(self.data(t))
            elif g == "span":
                f, _, rng = t.rpartition(":")
                out.append(f + self("cyan", ":" + rng))
            elif g == "unit":
                out.append(self.unit(t))
            elif g in ("line", "anchor", "arrow", "pane"):
                out.append(self("cyan", t))
            elif g == "aside":
                out.append(self.aside(t))
            else:
                out.append(self("bold", t))
        return "".join(out) + text[at:]


PLAIN = Style(False)


def strip(s):
    return ANSI.sub("", s)


def printable(s):
    """Model text for a terminal: control characters (escape sequences) removed, newlines and tabs kept."""
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "", s)
