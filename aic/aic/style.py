"""Colour for aic's human output, cargo/rustc style.

Cyan is the main colour (gutters, `-->`, line numbers, section names), bold
for names, orange for file paths, green for done, yellow for warnings and
to-build, red for errors, dim for secondary detail. Status verbs are right-aligned to 12
columns as cargo prints them ("   Compiling app", "    Finished in 3.4s").

Colour is for humans only, decided per stream: on when that stream is a
terminal, off with NO_COLOR, forced with FORCE_COLOR or CLICOLOR_FORCE (not
"0"). Never when an agent runs aic (CLAUDECODE=1: the worker's own shell, as
in `aic history | head`; AIC_ROLE: the compiler): what it reads stays plain.
Machine output (--json, `aic hook`, files, what is sent to the worker) is
always written with PLAIN.
"""
import argparse
import os
import re
import sys

COLORS = {
    # rustc's own (aic compile FILE prints exactly what rustc would; 256-colour 9-14 are the theme's bright ones)
    "error": "1;38;5;9", "warning": "1;38;5;11", "note": "1;38;5;10", "help": "1;38;5;14", "blue": "1;38;5;12",
    "red": "38;5;9", "green": "38;5;10",
    # everything else: the 16 ANSI colours, so the terminal theme picks shades readable on dark and light
    "bold": "1", "dim": "2", "italic": "2;3", "cyan": "36", "head": "1;36", "ok": "1;32", "good": "32",
    "yellow": "33", "bad": "31", "magenta": "35", "method": "1;35", "url": "34", "param": "2;3;34",
    # file paths: a hue of their own (256-colour orange), apart from the blue of URL paths and the cyan of lines
    "path": "38;5;173",
}
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")
STATES = {"ok": "good", "done": "good", "to-build": "yellow", "unspecified": "yellow", "incoherent": "yellow",
          "warning": "yellow", "mismatch": "bad", "error": "bad", "failed": "bad"}  # (the rest: dim)
ENTRY_KINDS = ("error handler", "python -m", "python", "commands", "command", "hook", "test", "run")
DATA = ("table", "session", "g", "config", "env", "file", "cookie", "header", "form", "args", "json")
EXTS = ("py", "pyi", "lua", "js", "ts", "tsx", "jsx", "html", "css", "md", "json", "jsonl", "aic", "sh", "toml",
        "ya?ml", "txt", "lock", "sqlite", "c", "h", "rs", "go", "sql", "cfg", "ini", "log", "pid")
_M = "|".join(METHODS)
_TOKEN_RX = (r"""
    (?P<route>\b(?:%(m)s)(?:,(?:%(m)s))*\s+/[^\s,;)\]]*)
  | (?P<method>\b(?:%(m)s)(?:,(?:%(m)s))*\b)
  | (?P<codes>\b(?:codes?|status|error\ handler)\s+[1-5]\d\d(?:\s*,\s*[1-5]\d\d)*)
  | (?P<data>\b(?:%(d)s):[\w.\-/]+)
  | (?P<span>[\w.\-/<>~]*\w\.\w+:\d+(?:-\d+)?)
  | (?P<unit>[\w.\-/~]*\w\.\w+:[A-Za-z_<][\w.<>]*)
  | (?P<lkey>\bL\d+\ (?:[\w\-]+(?:/[\w\-]+)+|[\w\-]+(?=\n|\Z)))
  | (?P<line>\bL\d+\b)
  | (?P<uuid>\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b)
  | (?P<tick>`[^`\n]+`)
  | (?P<path>(?<![\w@./~:\-<])(?:(?:~|\.{1,2}|\.[a-z]+)?/[\w.\-+]*[\w\-+](?:/[\w.\-+]*[\w\-+])*/?
        |[\w\-][\w.\-]*(?:/[\w.\-]+)*\.(?:%(x)s)\b))
  | (?P<anchor>(?<![\w@])@[\w./~:\-]+[\w/])
  | (?P<arrow>->|→)
  | (?P<aside>\((?:[^()\n]{0,60})\))
  | (?P<pane>(?<!\w)%%\d+\b)
  | (?P<quoted>(?<![\w'])'[^'\s][^'\n]{0,78}?'(?![\w']))
  | (?P<num>(?<![\w./\-])\$?\d+(?:\.\d+)?[kM%%]?(?![\w./\-]))
""" % {"m": _M, "d": "|".join(DATA), "x": "|".join(EXTS)}, re.X)
_TOKENS = []  # (_TOKEN_RX compiled, the first time text is coloured: most commands print no colour)


def _token():
    if not _TOKENS:
        _TOKENS.append(re.compile(*_TOKEN_RX))
    return _TOKENS[0]
WHEN = "auto"  # --color of this command line (aic's cli sets it): what Style(stream) decides by
PROSE = ("span", "unit", "path", "tick", "anchor", "lkey")  # (the kinds of token auto(only=) leaves in text)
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

    def __init__(self, on=False, when=None):
        self.on = on if isinstance(on, bool) else enabled(on, WHEN if when is None else when)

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
    def path(self, p):
        """A file path, orange (a path to a file, not a URL path or a concept's key)."""
        return self("path", p)

    def span(self, f, start=None, end=None):
        """file:10-20: the file orange, the lines cyan."""
        if start is None:
            return self.path(f)
        return self.path(f) + self("cyan", ":%s" % start + ("-%s" % end if end is not None and end != start else ""))

    def unit(self, uid):
        """A unit id `file:symbol`: the symbol bold, apart from its file (orange). A file alone: orange."""
        f, sep, sym = uid.rpartition(":")
        return self.path(f) + self("dim", sep) + self("bold", sym) if f and sym and "/" not in sym else self.path(uid)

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

    def _aside(self, t):
        """(a remark): dim, its file paths and file:lines kept in their colours."""
        parts, at = [], 0
        for m in _token().finditer(t[1:-1]):
            if m.lastgroup in ("span", "unit", "path", "tick"):
                parts += [self("dim", t[at:m.start() + 1]), self.auto(m.group())]
                at = m.end() + 1
        if not parts:
            return self.aside(t)
        return "".join(parts) + self("dim", t[at:])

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

    def value(self, v, nested=False):
        """A JSON-ish value: true green, false/null dim, numbers bold, the rest as aic text. Inside a
        dict or list it reads as Python shows it (str(v)): keys cyan, strings in quotes."""
        if isinstance(v, dict):
            return "{" + ", ".join("%s: %s" % (self("cyan", repr(k)), self.value(x, True)) for k, x in v.items()) + "}"
        if isinstance(v, (list, tuple)):
            o, c = ("[", "]") if isinstance(v, list) else ("(", ",)" if len(v) == 1 else ")")
            return o + ", ".join(self.value(x, True) for x in v) + c
        if nested and isinstance(v, str):
            r = repr(v)
            return self("dim", r[0]) + self.auto(r[1:-1]) + self("dim", r[-1])
        if v is True:
            return self("good", "True")
        if v is False or v is None:
            return self("dim", str(v))
        if isinstance(v, (int, float)):
            return self("bold", str(v))
        return self.auto(str(v))

    def md(self, text, aic=False):
        """Markdown as a terminal shows it (the text unchanged): headings bold cyan, fences dim,
        `code` cyan, @anchors, file paths and file:lines coloured, and inside a diff fence +lines green,
        -lines red, @@ cyan. aic: the text is aic's own (a prompt it builds): every token as in auto."""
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
            elif fence is not None:  # (numbered code, `  78| line`: the gutter cyan)
                g = re.match(r"( *\d+\|)(.*)", l)
                out.append(self("cyan", g.group(1)) + g.group(2) if g else l)
            elif l.startswith("#") or (l.startswith("== ") and l.endswith(" ==")):  # (a heading; aic's prompt sections)
                out.append(self("head", l))
            else:
                out.append(self.auto(l) if aic else self.prose(l))
        return "\n".join(out)

    def prose(self, text):
        """What a model or a person wrote: only its `code`, @anchors, file paths, file:lines and file:symbols
        coloured (its numbers and (asides) are its own words, not aic's)."""
        return self.auto(text, PROSE)

    def auto(self, text, only=None):
        """aic's own one-line text (never model prose: see prose), coloured token by token: routes, status
        codes, data, file:lines, file:symbol, Lnn, @anchors, arrows, (asides), %panes, numbers.
        only: just these kinds of token."""
        if not self.on or not text:
            return text
        out, at = [], 0
        for m in _token().finditer(text):
            out.append(text[at:m.start()])
            at = m.end()
            g, t = m.lastgroup, m.group()
            if only and g not in only:  # (an aside: its inside can still hold a path or `code`)
                out.append("(" + self.auto(t[1:-1], only) + ")" if g == "aside" else t)
            elif g == "route":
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
                out.append(self.path(f) + self("cyan", ":" + rng))
            elif g == "path":
                out.append(self.path(t))
            elif g == "lkey":
                n, _, k = t[1:].partition(" ")
                out.append(self.line(n) + " " + self.key(k))
            elif g == "uuid":
                out.append(self("dim", t))
            elif g == "tick":
                out.append(self("cyan", t))
            elif g == "quoted":  # a name in quotes: the quotes dim, the name as its tokens, else bold
                inner = self.auto(t[1:-1])
                out.append(self("dim", "'") + (inner if inner != t[1:-1] else self("bold", inner)) + self("dim", "'"))
            elif g == "unit":
                out.append(self.unit(t))
            elif g in ("line", "anchor", "arrow", "pane"):
                out.append(self("cyan", t))
            elif g == "aside":
                out.append(self.aside(t) if only else self._aside(t))
            else:
                out.append(self("bold", t))
        return "".join(out) + text[at:]


PLAIN = Style(False)


def strip(s):
    return ANSI.sub("", s)


_CONTROLS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def printable(s):
    """Model text for a terminal: control characters (escape sequences) removed, newlines and tabs kept."""
    return _CONTROLS.sub("", s)


_FLAG = re.compile(r"(?<![\w-])(-{1,2}[A-Za-z][\w-]*)")
_ITEM = re.compile(r"^( {2,4})(\S+(?:, \S+)*(?: [A-Z][A-Z_.\[\]]*)*)(?=  |$)")


def help_text(text, st):
    """argparse's help or usage, coloured: section names bold cyan, flags cyan, the names of commands
    and arguments bold, METAVARS dim italic. The words are as argparse wrote them."""
    if not st.on:
        return text
    out = []
    for l in text.split("\n"):
        m = _ITEM.match(l)
        if l.startswith("usage:"):
            l = st("head", "usage:") + _FLAG.sub(lambda f: st("cyan", f.group()), l[6:])
        elif re.match(r"^[a-z][a-z ]*:$", l):
            l = st("head", l)
        elif m:
            item = _FLAG.sub(lambda f: st("cyan", f.group()), m.group(2)) if m.group(2).startswith("-") \
                else st("bold", m.group(2))
            l = m.group(1) + re.sub(r"(?<= )[A-Z][A-Z_.\[\]]*\b", lambda v: st("param", v.group()), item) + l[m.end():]
        elif l.startswith("  ") and "--" in l:  # (a wrapped description or the usage's continued lines)
            l = _FLAG.sub(lambda f: st("cyan", f.group()), l)
        out.append(l)
    return "\n".join(out)


class Parser(argparse.ArgumentParser):
    """argparse with colour for its help, usage and errors, decided like the rest (--color on the command
    line, the environment, the stream). Uncoloured, what it prints is argparse's own text."""
    argv = ()  # (the command line being parsed: `--color` is looked up there, the parsers do not know it yet)

    def parse_args(self, args=None, namespace=None):
        Parser.argv = list(sys.argv[1:] if args is None else args)
        return super().parse_args(args, namespace)

    def _when(self):
        a = Parser.argv
        for i, x in enumerate(a):
            v = x[8:] if x.startswith("--color=") else a[i + 1] if x == "--color" and i + 1 < len(a) else None
            if v in ("always", "never", "auto"):
                return v
        return "auto"

    def _print_message(self, message, file=None):
        st = Style(file or sys.stderr, self._when())
        if st.on and message:
            if message.startswith("usage:"):
                message = help_text(message, st)
            else:
                m = re.match(r"(.*?): error: (.*)", message, re.S)  # (error(): "PROG: error: MESSAGE")
                if m:
                    message = "%s: %s %s\n" % (st("bold", m.group(1)), st("error", "error:"),
                                              st.auto(printable(m.group(2).rstrip())))
        super()._print_message(message, file)
