#!/usr/bin/env python3
"""aipanel: live grid of every running Claude Code session and its running subagents.

Main sessions show their real tmux screen (colors kept, input box cut away);
subagents show a CLI-like view rebuilt from their transcript tail.
Keys: arrows/hjkl move, Enter jumps to the tile's tmux pane, f picks a filter, q/Esc quits.
"""
import argparse, functools, glob, json, math, os, re, select, signal, subprocess, sys, termios, time, tty, unicodedata

RESET = "\x1b[0m"
ESC_RE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|[PX^_][^\x1b]*(?:\x1b\\)?|[ -/]*[0-~])")
SGR_RE = re.compile(r"\x1b\[[0-9;:]*m\Z")
SUB_MAX_AGE = 600          # subagent jsonl must be younger than this (s)
SUB_BUSY_AGE = 30          # subagent counts as busy if its jsonl changed this recently (s)
TAIL_BYTES = 256_000       # how much of a transcript to parse (grown until it holds a whole line)
TAIL_MAX = 16_000_000
TILE_ASPECT = 2.5          # target tile width/height in cells (cells are ~1:2, so a landscape box)
WASTE_WEIGHT = 1.5         # layout penalty per share of empty grid cells (4 tiles: 2x2, not 3x2)
STRIP_PENALTY = 1.0        # layout penalty for a single row/column of 3+ tiles
ESC_WAIT = 0.15            # a lone ESC is the Esc key only if nothing follows within this (s)
FILTERS_FILE = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                            "aipanel", "filters.json")

# ---------------------------------------------------------------- activity rules (one table)
# Each tool call maps to an activity (or None = ignored). An agent's activity is the most common
# one among its last ACTIVITY_WINDOW classified tool calls (ties: the most recent wins), or
# "talking" when the last thing in its transcript is text (assistant reply / user message).
ACTIVITY_WINDOW = 4
ACTIVITY_TOOLS = {                 # tool name -> activity
    "Edit": "editing", "Write": "editing", "NotebookEdit": "editing", "MultiEdit": "editing",
    "WebSearch": "researching", "WebFetch": "researching", "Read": "researching",
    "Grep": "researching", "Glob": "researching", "LS": "researching",
}
ACTIVITY_AGENT_TOOLS = {"Agent", "Task"}   # researching if subagent_type matches below, else ignored
ACTIVITY_AGENT_RESEARCH = r"explore|research|document|search|scientist"
ACTIVITY_BASH = [                  # Bash: first match wins. Checked on the command with leading
    # `cd ... &&` steps, quoted strings and heredoc bodies removed.
    ("testing", r"\b(pytest|unittest|bun test|npm (run )?test|yarn test|pnpm test|make (check|test)"
                r"|go test|cargo test|ctest)\b|\btest_\w+\.py\b"),
    ("editing", r"\bsed\s+(-\w+\s+)*-i|\btee\b|(?<![0-9&=<>\-])>>?(?![=&>])\s*(?!/dev/null)[^\s|&;)]"),
    ("researching", r"^(grep|rg|find|cat|sed -n|ls|head|tail|wc|tree|git (log|show|diff|status|grep|blame))\b"),
    ("running", r""),
]
ACTIVITY_TAG = {"editing": ("edit", "\x1b[38;5;117m"), "researching": ("read", "\x1b[38;5;150m"),
                "testing": ("test", "\x1b[38;5;222m"), "running": ("run", "\x1b[38;5;180m"),
                "talking": ("talk", "\x1b[38;5;247m")}

# ---------------------------------------------------------------- text / ANSI


@functools.lru_cache(maxsize=4096)
def cwidth(ch):
    o = ord(ch)
    if o < 32 or 0x7F <= o < 0xA0:
        return 0
    if unicodedata.combining(ch) or unicodedata.category(ch) in ("Mn", "Me", "Cf"):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in "WF" else 1


def is_ctrl(ch):
    o = ord(ch)
    return o < 32 or 0x7F <= o < 0xA0


def tokens(s):
    """Yield (is_escape, text) pieces of s."""
    pos = 0
    for m in ESC_RE.finditer(s):
        if m.start() > pos:
            yield False, s[pos:m.start()]
        yield True, m.group()
        pos = m.end()
    if pos < len(s):
        yield False, s[pos:]


def strip_ansi(s):
    return ESC_RE.sub("", s)


def dwidth(s):
    return sum(cwidth(c) for c in strip_ansi(s))


def fit(s, n, pad=True):
    """Cut s to n display cells keeping SGR escapes (others dropped), then reset SGR.
    pad=True pads with spaces to exactly n cells; returns the string, or (string, used) if pad=False."""
    return cells(s, 0, n, pad)


def cells(s, a, b, pad=True):
    """Display cells [a, b) of s: SGR state from before a is kept, other escapes and control chars
    dropped, a wide char cut by an edge becomes spaces, and SGR is reset at the end."""
    n = max(0, b - a)
    pre, out, col, used = [], [], 0, 0
    for esc, txt in tokens(s.replace("\t", "    ")):
        if esc:
            if SGR_RE.match(txt):
                (out if col >= a else pre).append(txt)
            continue
        for ch in txt:
            if is_ctrl(ch):
                continue
            w = cwidth(ch)
            if w == 0:
                if a < col <= b and out:
                    out.append(ch)          # combining mark of an included char
                continue
            if col + w > b:
                if col < b and col >= a:    # wide char cut by the right edge
                    out.append(" " * (b - col)); used += b - col
                col = b
                break
            if col >= a:
                out.append(ch); used += w
            elif col + w > a:               # wide char cut by the left edge
                out.append(" " * (col + w - a)); used += col + w - a
            col += w
        if col >= b:
            break
    res = "".join(pre) + "".join(out) + RESET
    if pad:
        return res + " " * (n - used)
    return res, used


SGR_FLAGS = {"1": "bold", "2": "dim", "3": "italic", "4": "underline", "5": "blink", "7": "reverse",
             "8": "hidden", "9": "strike", "53": "overline"}
SGR_OFF = {"22": ("bold", "dim"), "23": ("italic",), "24": ("underline",), "25": ("blink",),
           "27": ("reverse",), "28": ("hidden",), "29": ("strike",), "55": ("overline",)}
FLAG_CODE = {v: k for k, v in SGR_FLAGS.items()}


def sgr_apply(state, params):
    """Apply one SGR's params to a state dict {fg, bg, ul, flag...}; reset clears it."""
    toks = params.split(";")
    i = 0
    while i < len(toks):
        t = toks[i]
        head = t.split(":")[0]
        if head in ("", "0"):
            state.clear()
        elif head in ("38", "48", "58"):
            slot = {"38": "fg", "48": "bg", "58": "ulc"}[head]
            if ":" in t:
                state[slot] = t
            elif i + 1 < len(toks) and toks[i + 1] == "5" and i + 2 < len(toks):
                state[slot] = ";".join(toks[i:i + 3]); i += 2
            elif i + 1 < len(toks) and toks[i + 1] == "2" and i + 4 < len(toks):
                state[slot] = ";".join(toks[i:i + 5]); i += 4
        elif head == "39":
            state.pop("fg", None)
        elif head == "49":
            state.pop("bg", None)
        elif head == "59":
            state.pop("ulc", None)
        elif head.isdigit() and (30 <= int(head) <= 37 or 90 <= int(head) <= 97):
            state["fg"] = head
        elif head.isdigit() and (40 <= int(head) <= 47 or 100 <= int(head) <= 107):
            state["bg"] = head
        elif head == "4":
            if t in ("4", "4:1", "4:2", "4:3", "4:4", "4:5") or ":" not in t:
                state["underline"] = t
            else:
                state.pop("underline", None)
        elif head in SGR_FLAGS:
            state[SGR_FLAGS[head]] = head
        elif head in SGR_OFF:
            for f in SGR_OFF[head]:
                state.pop(f, None)
        i += 1
    return state


def sgr_prefix(state):
    if not state:
        return ""
    parts = [state[k] for k in ("bold", "dim", "italic", "underline", "blink", "reverse", "hidden",
                                "strike", "overline") if k in state]
    parts += [state[k] for k in ("fg", "bg", "ulc") if k in state]
    return "\x1b[" + ";".join(parts) + "m"


def carry_sgr(lines):
    """tmux capture -e only emits SGR changes, so attributes can carry across lines.
    Prefix every line with the (compact) SGR state active at its start so lines stand alone."""
    out, state = [], {}
    for line in lines:
        out.append(sgr_prefix(state) + line)
        for esc, txt in tokens(line):
            if esc and SGR_RE.match(txt):
                sgr_apply(state, txt[2:-1])
    return out


def is_rule(plain):
    s = plain.strip()
    return len(s) >= 10 and s.count("─") >= 0.8 * len(s)


def prompt_cut(plain_lines):
    """Index where Claude's input box starts (a ──── line followed by a ❯ line), searching
    from the bottom; len(lines) if there is none."""
    for i in range(len(plain_lines) - 1, 0, -1):
        if plain_lines[i].lstrip().startswith("❯") and is_rule(plain_lines[i - 1]):
            return i - 1
    return len(plain_lines)


def screen_lines(captured):
    """Colored pane capture -> lines above the input box, trailing blanks dropped."""
    lines = carry_sgr(captured.rstrip("\n").split("\n"))
    plain = [strip_ansi(l) for l in lines]
    cut = prompt_cut(plain)
    lines, plain = lines[:cut], plain[:cut]
    while plain and not plain[-1].strip():
        plain.pop(); lines.pop()
    return lines


def wrap(text, width):
    """Word-wrap plain text to display width; keeps blank lines and leading indentation."""
    width = max(1, width)
    out = []
    for src in text.split("\n"):
        src = src.rstrip()
        if not src.strip():
            out.append("")
            continue
        indent = src[:len(src) - len(src.lstrip())]
        if dwidth(indent) > width // 2:
            indent = ""
        line, lw = indent, dwidth(indent)
        for word in src.split():
            ww = dwidth(word)
            if lw > dwidth(indent) and lw + 1 + ww > width:
                out.append(line)
                line, lw = indent, dwidth(indent)
            if lw > dwidth(indent):
                line += " "; lw += 1
            while lw + ww > width:            # word longer than the line: hard split
                room, piece, pw = width - lw, "", 0
                for ch in word:
                    if pw + cwidth(ch) > room:
                        break
                    piece += ch; pw += cwidth(ch)
                if not piece:                 # not even one char fits on a non-empty line
                    out.append(line); line, lw = indent, dwidth(indent)
                    if width - lw < 2:
                        indent, line, lw = "", "", 0
                    continue
                out.append(line + piece)
                word, ww = word[len(piece):], ww - pw
                line, lw = indent, dwidth(indent)
            line += word; lw += ww
        out.append(line)
    res = []                                  # collapse runs of blank lines
    for l in out:
        if l == "" and res and res[-1] == "":
            continue
        res.append(l)
    return res

# ---------------------------------------------------------------- transcripts

DIM, BOLD, RED, GREEN, GRAY = "\x1b[2m", "\x1b[1m", "\x1b[31m", "\x1b[32m", "\x1b[38;5;245m"
CODE = "\x1b[38;5;153m"


def _str(v, default=""):
    return v if isinstance(v, str) else default


def _key(v):
    """Hashable tool id, or None."""
    return v if isinstance(v, (str, int)) and not isinstance(v, bool) else None


def tool_arg(inp):
    if not isinstance(inp, dict):
        return ""
    for k in ("command", "file_path", "path", "pattern", "url", "query", "description", "prompt", "skill"):
        if isinstance(inp.get(k), str) and inp[k].strip():
            return " ".join(inp[k].split())
    for v in inp.values():
        if isinstance(v, str) and v.strip():
            return " ".join(v.split())
    return ""


def result_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(_str(x.get("text")) if x.get("type") == "text" else "[" + str(x.get("type")) + "]"
                         for x in content if isinstance(x, dict))
    return ""


_HEREDOC_RE = re.compile(r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n.*?(\n\s*\2\s*(?=\n|$)|\Z)", re.S)
_QUOTED_RE = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"")


def bash_activity(cmd):
    """Classify a Bash command with ACTIVITY_BASH."""
    c = _HEREDOC_RE.sub(lambda m: "<<" + m.group(2) + m.group(3), cmd or "")
    c = _QUOTED_RE.sub("''", c)
    c = re.sub(r"^\s*(cd\s+[^;&|]*(&&|;)\s*)+", "", c).strip()
    for act, rx in ACTIVITY_BASH:
        if re.search(rx, c):
            return act
    return "running"


def tool_activity(name, inp):
    """Activity of one tool call (None = ignored, e.g. TodoWrite)."""
    inp = inp if isinstance(inp, dict) else {}
    if name in ACTIVITY_TOOLS:
        return ACTIVITY_TOOLS[name]
    if name in ACTIVITY_AGENT_TOOLS:
        st = _str(inp.get("subagent_type"))
        return "researching" if re.search(ACTIVITY_AGENT_RESEARCH, st, re.I) else None
    if name == "Bash":
        return bash_activity(_str(inp.get("command")))
    return None


def classify(events):
    """Agent activity from its transcript events (see the activity table at the top)."""
    if not events:
        return None
    if events[-1][0] in ("text", "user"):
        return "talking"
    recent = [e[4] for e in events if e[0] == "tool" and e[4]][-ACTIVITY_WINDOW:]
    if not recent:
        return "talking" if any(e[0] == "text" for e in events) else None
    counts = {a: recent.count(a) for a in recent}
    best = max(counts.values())
    return next(a for a in reversed(recent) if counts[a] == best)


def parse_events(raw_lines):
    """jsonl lines -> events: ('text', s) | ('tool', name, arg, id, activity) |
    ('result', id, text, is_error) | ('user', s). Malformed records are skipped."""
    ev = []
    for r in raw_lines:
        try:
            e = json.loads(r)
        except Exception:
            continue
        if not isinstance(e, dict) or e.get("type") not in ("user", "assistant") or e.get("isMeta"):
            continue
        msg = e.get("message")
        c = msg.get("content") if isinstance(msg, dict) else None
        if isinstance(c, str):
            c = [{"type": "text", "text": c}]
        if not isinstance(c, list):
            continue
        for b in c:
            if not isinstance(b, dict):
                continue
            t = b.get("type")
            if t == "text" and _str(b.get("text")).strip():
                txt = b["text"].strip()
                if e["type"] == "assistant":
                    ev.append(("text", txt))
                elif e.get("parentUuid") is not None and not txt.startswith("<"):
                    ev.append(("user", txt))   # follow-up messages; the initial prompt has no parent
            elif t == "tool_use":
                name, inp = _str(b.get("name"), "?"), b.get("input")
                ev.append(("tool", name, tool_arg(inp), _key(b.get("id")), tool_activity(name, inp)))
            elif t == "tool_result":
                ev.append(("result", _key(b.get("tool_use_id")), result_text(b.get("content")),
                           bool(b.get("is_error"))))
    return ev


def md_line(s):
    if s.lstrip().startswith("#"):
        return BOLD + s.lstrip("# ").rstrip() + RESET
    s = re.sub(r"\*\*([^*]+)\*\*", BOLD + r"\1" + "\x1b[22m", s)
    s = re.sub(r"`([^`]+)`", CODE + r"\1" + "\x1b[39m", s)
    return s


RENDER_EVENTS = 300        # only the last events can be visible in a tile
RENDER_TEXT = 12_000       # ... and only the end of a very long text
_render_cache = {}


def render_events(events, width):
    """Events -> colored lines (not yet fitted) looking like the Claude Code CLI.
    Cached per (events object, width): transcripts are re-parsed only when they change."""
    hit = _render_cache.get((id(events), width))
    if hit and hit[0] is events:
        return hit[1]
    out = _render_events(events[-RENDER_EVENTS:], max(4, width))
    if len(_render_cache) > 256:
        _render_cache.clear()
    _render_cache[(id(events), width)] = (events, out)
    return out


def _render_events(events, width):
    done = {e[1]: e[3] for e in events if e[0] == "result" and e[1] is not None}
    out = []
    for e in events:
        kind = e[0]
        if kind == "text":
            out.append("")
            txt = e[1] if len(e[1]) <= RENDER_TEXT else "…" + e[1][-RENDER_TEXT:]
            for k, l in enumerate(wrap(txt, width - 2)):
                out.append(("⏺ " if k == 0 else "  ") + md_line(l))
        elif kind == "user":
            out.append("")
            body = wrap(e[1][:2000], width - 2)
            for k, l in enumerate(body[:3]):
                out.append(GRAY + ("❯ " if k == 0 else "  ") + l + RESET)
            if len(body) > 3:
                out.append(GRAY + f"  … +{len(body) - 3} lines" + RESET)
        elif kind == "tool":
            name, arg, tid = e[1], e[2], e[3]
            dot = (RED if done[tid] else GREEN) if tid in done else GRAY
            out.append(f"{dot}⏺{RESET} {BOLD}{name}{RESET}({arg})")
        elif kind == "result":
            lines = [l for l in e[2].split("\n") if l.strip()]
            first = lines[0].strip() if lines else "(no output)"
            col = RED if e[3] else DIM
            out.append(f"  {DIM}⎿{RESET}  {col}{first}{RESET}")
            if len(lines) > 1:
                out.append(f"     {DIM}… +{len(lines) - 1} lines{RESET}")
    while out and out[0] == "":
        out.pop(0)
    return out


def read_tail(path, size, start=TAIL_BYTES, cap=TAIL_MAX):
    """Complete lines at the end of a file. The window grows until it holds at least one
    whole non-empty line (a single huge record), up to cap bytes."""
    n = start
    with open(path, "rb") as f:
        while True:
            off = max(0, size - n)
            f.seek(off)
            raw = f.read(size - off).split(b"\n")
            if off:
                raw = raw[1:]                   # partial first line
            if not off or any(l.strip() for l in raw[:-1]) or n >= cap:
                return raw
            n *= 4


_tx_cache = {}


def transcript_events(path):
    """Parse the transcript tail; cached by (size, mtime)."""
    st = os.stat(path)
    key = (st.st_size, st.st_mtime_ns)
    hit = _tx_cache.get(path)
    if hit and hit[0] == key:
        return hit[1]
    ev = parse_events(read_tail(path, st.st_size))
    _tx_cache[path] = (key, ev)
    return ev

# ---------------------------------------------------------------- layout


def choose_layout(n, W, H):
    """Pick (cols, rows) for n equal tiles in W x H cells. Score = how far the tile shape is from
    TILE_ASPECT (|log ratio|) + WASTE_WEIGHT * share of empty grid cells (+ STRIP_PENALTY for a
    1xN / Nx1 strip of 3+ tiles); lowest wins.
    Tiles must be at least 3x3 cells."""
    if n <= 0:
        return 1, 1
    best = None
    for cols in range(1, n + 1):
        rows = math.ceil(n / cols)
        if (rows - 1) * cols >= n:
            continue                          # an empty last row: never useful
        w, h = W // cols, H // rows
        if w < 3 or h < 3:
            continue
        dist = abs(math.log((w / h) / TILE_ASPECT))
        score = dist + WASTE_WEIGHT * (cols * rows - n) / (cols * rows)
        if n >= 3 and (cols == 1 or rows == 1):
            score += STRIP_PENALTY            # 1xN / Nx1 strips only when the terminal forces it
        if best is None or score < best[0]:
            best = (score, cols, rows)
    if best is None:                          # nothing fits: smallest possible tiles
        cols = max(1, min(n, W // 3))
        return cols, math.ceil(n / cols)
    return best[1], best[2]


def split(total, parts):
    base, extra = divmod(total, parts)
    sizes = [base + (1 if i < extra else 0) for i in range(parts)]
    pos, out = 0, []
    for s in sizes:
        out.append((pos, s)); pos += s
    return out


def tile_rects(n, W, H, cols, rows):
    """(x, y, w, h) per tile in reading order on a regular grid; the last row may have empty cells."""
    xs, ys = split(W, cols), split(H, rows)
    rects = []
    for i in range(n):
        r, c = divmod(i, cols)
        if r >= rows:
            break
        rects.append((xs[c][0], ys[r][0], xs[c][1], ys[r][1]))
    return rects


def move(rects, sel, key):
    if not rects:
        return 0
    sel = min(max(0, sel), len(rects) - 1)
    if key == "left":
        return max(0, sel - 1)
    if key == "right":
        return min(len(rects) - 1, sel + 1)
    x, y, w, h = rects[sel]
    cx = x + w / 2
    if key == "up":
        cand = [i for i, r in enumerate(rects) if r[1] < y]
        if not cand:
            return sel
        ty = max(rects[i][1] for i in cand)
    else:
        cand = [i for i, r in enumerate(rects) if r[1] > y]
        if not cand:
            return sel
        ty = min(rects[i][1] for i in cand)
    row = [i for i in cand if rects[i][1] == ty]
    return min(row, key=lambda i: abs(rects[i][0] + rects[i][2] / 2 - cx))

# ---------------------------------------------------------------- tiles

STATUS_COLOR = {"busy": "\x1b[38;5;214m", "idle": "\x1b[38;5;240m", "error": "\x1b[38;5;203m"}
OTHER_COLOR = "\x1b[38;5;177m"
SEL_COLOR = "\x1b[1;38;5;51m"
LIGHT = "┌┐└┘─│"
HEAVY = "┏┓┗┛━┃"


class Tile:
    def __init__(self, tid, kind, title, status, pane, parent=None, lines=None, events=None,
                 project="", activity=None, text=""):
        self.id, self.kind, self.title, self.status, self.pane = tid, kind, title, status, pane
        self.parent, self.lines, self.events = parent, lines, events
        self.project, self.activity, self.text = project, activity, text

    def body(self, width):
        if self.events is not None:
            return render_events(self.events, width)
        return self.lines or []


def error_tile(tid, what, err):
    return Tile(tid, "main", f"⚠ {what}", "error", None, lines=[f"(unreadable: {type(err).__name__}: {err})"])


def box(title, body, w, h, status, selected):
    """Boxed tile as h strings of exactly w display cells."""
    col = SEL_COLOR if selected else STATUS_COLOR.get(status, OTHER_COLOR)
    tl, tr, bl, br, hz, vt = HEAVY if selected else LIGHT
    iw, ih = w - 2, h - 2
    if iw < 0 or ih < 0:
        return [fit("", w) for _ in range(max(0, h))]
    if iw >= 4:
        t, used = fit(title, iw - 3, pad=False)
        if selected:
            t = "\x1b[1m" + t
        top = col + tl + hz + " " + RESET + t + " " + col + hz * (iw - 3 - used) + tr + RESET
    else:
        top = col + tl + hz * iw + tr + RESET
    body = body[-ih:] if ih else []
    body = [""] * (ih - len(body)) + body
    side = col + vt + RESET
    return [top] + [side + fit(l, iw) + side for l in body] + [col + bl + hz * iw + br + RESET]


def ago(sec):
    s = int(max(0, sec))
    return f"{s}s" if s < 60 else f"{s // 60}m" if s < 3600 else f"{s // 3600}h"


def tag(activity):
    if activity not in ACTIVITY_TAG:
        return ""
    word, col = ACTIVITY_TAG[activity]
    return f"{col}[{word}]{RESET} "


def compose(tiles, W, H, sel, status_bar, empty_msg="no live Claude Code sessions"):
    """Full frame: list of H+1 strings (tiles area H rows + status bar), each W cells."""
    H = max(0, H)
    cols, rows = choose_layout(len(tiles), W, H)
    rects = tile_rects(len(tiles), W, H, cols, rows)
    canvas = [[] for _ in range(H)]
    for i, (t, (x, y, w, h)) in enumerate(zip(tiles, rects)):
        if y + h > H or w < 1 or h < 1:
            continue
        try:
            body = t.body(w - 2)
        except Exception as e:                # a broken transcript must not kill the dashboard
            body = [f"(render error: {type(e).__name__}: {e})"]
        for k, line in enumerate(box(t.title, body, w, h, t.status, i == sel)):
            canvas[y + k].append((x, line))
    if not tiles and H > 0:
        canvas[H // 2].append((0, fit(" " * max(0, (W - dwidth(empty_msg)) // 2) + GRAY + empty_msg, W)))
    frame = []
    for segs in canvas:
        segs.sort(key=lambda s: s[0])
        row = "".join(s for _, s in segs)
        used = sum(dwidth(s) for _, s in segs)
        frame.append(row + " " * max(0, W - used))
    frame.append(status_bar)
    return frame, rects

# ---------------------------------------------------------------- filters (data, not code)
# A filter is {"name": str, "match": {field: value or [values]}}: fields AND, a list ORs,
# strings compare case-insensitively, a "!" prefix negates ("!busy" = not busy).
# A new field is one entry in MATCH_FIELDS.


def _eq(attr):
    return lambda t, v: str(getattr(t, attr) or "").lower() == str(v).lower()


MATCH_FIELDS = {
    "kind": _eq("kind"),               # main | sub
    "status": _eq("status"),           # busy | idle | ... (subagents: busy if written recently)
    "project": _eq("project"),         # cwd basename (subagents: their parent's)
    "activity": _eq("activity"),       # editing | researching | testing | running | talking
    "text": lambda t, v: str(v).lower() in (t.text or "").lower(),   # name / description substring
}


def matches(match, tile):
    for field, want in match.items():
        test = MATCH_FIELDS.get(field)
        if test is None:
            return False
        if not any(_test(test, tile, v) for v in (want if isinstance(want, list) else [want])):
            return False
    return True


def _test(test, tile, v):
    if isinstance(v, str) and v.startswith("!"):
        return not test(tile, v[1:])
    return test(tile, v)


def builtin_filters(projects):
    return ([{"name": "All", "match": {}},
             {"name": "Working", "match": {"status": "busy"}},
             {"name": "Waiting", "match": {"status": "!busy"}}]
            + [{"name": f"Working · {p}", "match": {"status": "busy", "project": p}} for p in projects]
            + [{"name": "Main sessions only", "match": {"kind": "main"}},
               {"name": "Subagents only", "match": {"kind": "sub"}},
               {"name": "Editing files", "match": {"activity": "editing"}},
               {"name": "Researching", "match": {"activity": "researching"}},
               {"name": "Testing", "match": {"activity": "testing"}}])


def filter_error(f):
    if not isinstance(f, dict):
        return "not an object"
    if not isinstance(f.get("name"), str) or not f["name"].strip():
        return "missing name"
    m = f.get("match", {})
    if not isinstance(m, dict):
        return f"{f['name']}: match must be an object"
    for k, v in m.items():
        if k not in MATCH_FIELDS:
            return f"{f['name']}: unknown field {k!r}"
        vals = v if isinstance(v, list) else [v]
        if not vals or not all(isinstance(x, (str, int, float)) and not isinstance(x, bool) for x in vals):
            return f"{f['name']}: bad value for {k!r}"
    return None


def load_user_filters(path):
    """(filters, error or None). A missing file is no error; bad entries are skipped and reported."""
    if not path or not os.path.exists(path):
        return [], None
    try:
        with open(path) as fh:
            data = json.load(fh)
    except Exception as e:
        return [], f"{os.path.basename(path)}: {e}"
    if not isinstance(data, list):
        return [], f"{os.path.basename(path)}: expected a JSON list of filters"
    good, bad = [], []
    for f in data:
        err = filter_error(f)
        if err:
            bad.append(err)
        else:
            good.append({"name": f["name"].strip(), "match": f.get("match", {})})
    return good, (f"{os.path.basename(path)}: " + "; ".join(bad)) if bad else None


def all_filters(projects, path):
    """Built-ins plus the user's file; a user filter with a built-in's name replaces it."""
    user, err = load_user_filters(path)
    out = builtin_filters(projects)
    names = {f["name"].lower(): i for i, f in enumerate(out)}
    for f in user:
        i = names.get(f["name"].lower())
        if i is None:
            names[f["name"].lower()] = len(out)
            out.append(f)
        else:
            out[i] = f
    return out, err

# ---------------------------------------------------------------- data


def proc_start(pid):
    """Field 22 (starttime) of /proc/<pid>/stat, or None."""
    try:
        with open(f"/proc/{pid}/stat") as f:
            data = f.read()
        return data[data.rindex(")") + 2:].split()[19]
    except Exception:
        return None


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else 0


class Source:
    def __init__(self, claude_dir, tmux_cmd):
        self.dir, self.tmux = claude_dir, tmux_cmd
        self.tx_path = {}

    def capture(self, pane):
        try:
            p = subprocess.run(self.tmux + ["capture-pane", "-p", "-e", "-t", pane],
                               capture_output=True, text=True, timeout=2, errors="replace")
        except Exception as e:
            return [f"(tmux capture failed: {e})"]
        if p.returncode:
            return [f"(tmux capture failed: {p.stderr.strip()})"]
        return screen_lines(p.stdout)

    def transcript(self, sid):
        if not sid:
            return None
        p = self.tx_path.get(sid)
        if p and os.path.exists(p):
            return p
        hits = glob.glob(os.path.join(self.dir, "projects", "*", glob.escape(sid) + ".jsonl"))
        if hits:
            self.tx_path[sid] = hits[0]
            return hits[0]
        return None

    def sessions(self):
        """[(file, session dict, pid)] of live sessions; a reused pid (procStart differs) is skipped."""
        out = []
        for sf in glob.glob(os.path.join(self.dir, "sessions", "*.json")):
            try:
                with open(sf) as f:
                    s = json.load(f)
            except Exception:
                continue
            if not isinstance(s, dict):
                continue
            pid = s.get("pid")
            if isinstance(pid, str) and pid.isdigit():
                pid = int(pid)
            if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0 or not os.path.exists(f"/proc/{pid}"):
                continue
            ps = s.get("procStart")
            if isinstance(ps, (str, int)) and not isinstance(ps, bool) and str(ps) != proc_start(pid):
                continue                      # the pid now belongs to another process
            out.append((sf, s, pid))
        out.sort(key=lambda x: (_num(x[1].get("startedAt")), x[2]))
        return out

    def subagents(self, sid, now):
        tr = self.transcript(sid)
        if not tr:
            return []
        subs = []
        for m in glob.glob(glob.escape(tr[:-6]) + "/subagents/*.meta.json"):
            j = m[:-len(".meta.json")] + ".jsonl"
            try:
                with open(m) as f:
                    meta = json.load(f)
                mt = os.path.getmtime(j)
                order = os.path.getmtime(m)
            except Exception:
                continue
            meta = meta if isinstance(meta, dict) else {}
            if meta.get("finished") is True or now - mt > SUB_MAX_AGE:
                continue
            subs.append((order, m, j, meta, mt))
        subs.sort(key=lambda x: (x[0], x[1]))
        return [s[1:] for s in subs]

    def events_of(self, path):
        try:
            return transcript_events(path) if path else None
        except Exception:
            return None

    def session_tiles(self, s, pid, now):
        sid = _str(s.get("sessionId")) or None
        st = _str(s.get("status"), "?") or "?"
        proj = os.path.basename(_str(s.get("cwd")).rstrip("/")) or "?"
        name = _str(s.get("name"))
        pane = _str(s.get("tmux")).rsplit(".", 1)[-1] or None
        act = classify(self.events_of(self.transcript(sid)) or [])
        dot = (STATUS_COLOR["busy"] + "●" + RESET) if st == "busy" else "○"
        title = f"{dot} {tag(act)}{BOLD}{proj}{RESET} · " + " · ".join(([name] if name else []) + [st])
        lines = self.capture(pane) if pane else ["(no tmux pane)"]
        tid = "s:" + (sid or f"pid{pid}")
        out = [Tile(tid, "main", title, st, pane, lines=lines, project=proj, activity=act, text=name)]
        for m, j, meta, mt in self.subagents(sid, now):
            aid = os.path.basename(j)[:-len(".jsonl")]
            try:
                typ = _str(meta.get("agentType"), "?").split(":")[-1] or "?"
                desc, model = _str(meta.get("description")), _str(meta.get("model"), "?")
                age = now - mt
                try:
                    ev = transcript_events(j)
                except Exception as e:
                    ev = [("text", f"(transcript unreadable: {e})")]
                sact = classify(ev)
                title = f"↳ {tag(sact)}{BOLD}{typ}{RESET} ({model}) · {desc} · {ago(age)} ago"
                out.append(Tile("a:" + aid, "sub", title, "busy" if age < SUB_BUSY_AGE else "idle", pane,
                                parent=tid, events=ev, project=proj, activity=sact, text=f"{desc} {typ}"))
            except Exception as e:
                out.append(error_tile("a:" + aid, aid, e))
        return out

    def tiles(self):
        now = time.time()
        tiles = []
        for sf, s, pid in self.sessions():
            try:
                tiles += self.session_tiles(s, pid, now)
            except Exception as e:            # one odd session file must not kill the dashboard
                tiles.append(error_tile("err:" + sf, os.path.basename(sf), e))
        return tiles

# ---------------------------------------------------------------- app


def parse_keys(buf):
    """bytes -> (keys, leftover). A lone trailing ESC or an unfinished escape sequence is left
    over (the caller decides after ESC_WAIT if it is the Esc key). Alt+key and unknown
    sequences are ignored."""
    keys, i = [], 0
    seqs = {b"\x1b[A": "up", b"\x1b[B": "down", b"\x1b[C": "right", b"\x1b[D": "left",
            b"\x1bOA": "up", b"\x1bOB": "down", b"\x1bOC": "right", b"\x1bOD": "left"}
    single = {b"k": "up", b"j": "down", b"l": "right", b"h": "left", b"\r": "enter", b"\n": "enter",
              b"q": "quit", b"Q": "quit", b"\x03": "quit", b"f": "filter"}
    while i < len(buf):
        if buf[i:i + 1] == b"\x1b":
            if i + 1 == len(buf):
                return keys, buf[i:]
            nxt = buf[i + 1:i + 2]
            if nxt in (b"[", b"O"):
                m = re.match(rb"\x1b[\[O][0-?]*[ -/]*[@-~]", buf[i:])
                if not m:
                    if re.fullmatch(rb"\x1b[\[O][0-?]*[ -/]*", buf[i:]):
                        return keys, buf[i:]  # unfinished sequence: wait for the rest
                    i += 2                    # garbage: drop ESC [
                    continue
                if m.group() in seqs:
                    keys.append(seqs[m.group()])
                i += m.end()
                continue
            if nxt == b"\x1b":                # ESC ESC: the first one is a bare Esc
                keys.append("esc")
                i += 1
                continue
            i += 2                            # Alt+key: ignored
            continue
        k = single.get(buf[i:i + 1])
        if k:
            keys.append(k)
        i += 1
    return keys, b""


ALL = {"name": "All", "match": {}}


class App:
    def __init__(self, src, tmux_cmd, filters_path=None):
        self.src, self.tmux, self.filters_path = src, tmux_cmd, filters_path
        self.all, self.tiles, self.rects, self.sel_id, self.sel = [], [], [], None, 0
        self.msg, self.msg_err, self.msg_until = "", False, 0
        self.filter, self.filters, self.filter_err = ALL, [ALL], None
        self.picker = None                    # cursor index while the filter picker is open

    def refresh(self):
        self.all = self.src.tiles()
        projects = list(dict.fromkeys(t.project for t in self.all if t.kind == "main" and t.project))
        self.filters, self.filter_err = all_filters(projects, self.filters_path)
        for f in self.filters:                # pick up edits of the active filter
            if f["name"] == self.filter["name"]:
                self.filter = f
        if self.picker is not None:
            self.picker = min(self.picker, len(self.filters) - 1)
        self.apply_filter()

    def apply_filter(self):
        old = {t.id: t for t in self.tiles}
        old_ids = [t.id for t in self.tiles]
        self.tiles = [t for t in self.all if matches(self.filter["match"], t)]
        ids = [t.id for t in self.tiles]
        if self.sel_id in ids:
            self.sel = ids.index(self.sel_id)
        elif self.sel_id in old and old[self.sel_id].parent in ids:
            self.sel = ids.index(old[self.sel_id].parent)
        else:                                 # nearest surviving tile before the old one
            prev = old_ids[:old_ids.index(self.sel_id)] if self.sel_id in old_ids else []
            alive = [ids.index(i) for i in prev if i in ids]
            self.sel = alive[-1] if alive else 0
        self.sel = min(self.sel, max(0, len(self.tiles) - 1))
        self.sel_id = self.tiles[self.sel].id if self.tiles else None

    def set_filter(self, f):
        self.filter = f
        self.apply_filter()

    def find_filter(self, name):
        for f in self.filters:
            if f["name"].lower() == name.strip().lower():
                return f
        return None

    def status_bar(self, W):
        nm = sum(t.kind == "main" for t in self.tiles)
        counts = f"{nm} sessions · {len(self.tiles) - nm} subagents"
        if len(self.tiles) != len(self.all):
            counts += f" (of {len(self.all)})"
        hints = ("↑↓ choose · ⏎ apply · esc close" if self.picker is not None
                 else "←↓↑→/hjkl move · ⏎ jump · f filter · q quit")
        left = f" aipanel │ \x1b[1m{self.filter['name']}\x1b[22m │ {counts} │ {hints} "
        if self.msg and time.time() < self.msg_until:
            right = ("\x1b[1;38;5;203m" if self.msg_err else "\x1b[38;5;114m") + self.msg + " "
        elif self.filter_err:
            right = "\x1b[1;38;5;203m" + self.filter_err + " "
        else:
            right = time.strftime("%H:%M:%S ")
            if dwidth(left) + dwidth(right) > W:   # no room: the clock goes first
                right = ""
        lw, rw = dwidth(left), dwidth(right)
        bar = "\x1b[48;5;236;38;5;250m"
        if lw + rw > W:                       # too long: the message keeps at least half the bar
            right, rw = fit(right, min(rw, max(W - lw - 1, W // 2)), pad=False)
            left, lw = fit(left, max(0, W - rw - 1), pad=False)   # 1 space between the halves
        return bar + left + bar + " " * max(0, W - lw - rw) + bar + right + RESET

    def picker_box(self, W, H):
        """(x, y, lines) of the filter picker, centered."""
        names = [f["name"] for f in self.filters]
        counts = [sum(matches(f["match"], t) for t in self.all) for f in self.filters]
        w = min(W, max(34, max(dwidth(n) for n in names) + 12))
        h = min(H, len(names) + 2)
        if w < 8 or h < 3:
            return None
        iw, vis = w - 2, h - 2
        top = min(max(0, self.picker - vis // 2), len(names) - vis)
        col = SEL_COLOR
        title = " filter "
        lines = [col + "┏━" + title + "━" * (iw - 1 - len(title)) + "┓" + RESET]
        for i in range(top, top + vis):
            mark = "✓" if names[i] == self.filter["name"] else " "
            cnt = f"{counts[i]:>3} "
            name, used = fit(f" {mark} {names[i]}", iw - len(cnt), pad=False)
            row = name + " " * (iw - len(cnt) - used) + GRAY + cnt + RESET
            if i == self.picker:
                row = "\x1b[7m" + strip_ansi(row) + RESET
            elif counts[i] == 0:
                row = GRAY + strip_ansi(row) + RESET
            lines.append(col + "┃" + RESET + fit(row, iw) + col + "┃" + RESET)
        lines.append(col + "┗" + "━" * iw + "┛" + RESET)
        return (W - w) // 2, (H - h) // 2, lines

    def frame(self, W, H):
        if H <= 0:
            return []
        th = H - 1
        empty = "no live Claude Code sessions" if not self.all else f"no agents match {self.filter['name']}"
        rows, self.rects = compose(self.tiles, W, th, self.sel, "", empty)
        rows = rows[:th]
        if self.picker is not None:
            pb = self.picker_box(W, th)
            if pb:
                x, y, lines = pb
                for k, l in enumerate(lines):
                    r = rows[y + k]
                    rows[y + k] = cells(r, 0, x) + l + cells(r, x + dwidth(l), W)
        rows.append(fit(self.status_bar(W), W))
        return rows

    def key(self, k):
        """Handle one key; returns "quit" when the app should exit."""
        if self.picker is not None:
            if k == "up":
                self.picker = max(0, self.picker - 1)
            elif k == "down":
                self.picker = min(len(self.filters) - 1, self.picker + 1)
            elif k == "enter":
                self.set_filter(self.filters[self.picker])
                self.picker = None
            elif k in ("esc", "filter", "quit"):
                self.picker = None
            return None
        if k in ("quit", "esc"):
            return "quit"
        if k == "filter":
            names = [f["name"] for f in self.filters]
            self.picker = names.index(self.filter["name"]) if self.filter["name"] in names else 0
            if self.filter_err:
                self.say(self.filter_err, True)
        elif k in ("up", "down", "left", "right"):
            self.sel = move(self.rects, self.sel, k)
            if self.tiles:
                self.sel = min(self.sel, len(self.tiles) - 1)
                self.sel_id = self.tiles[self.sel].id
        elif k == "enter" and self.tiles:
            self.jump(self.tiles[min(self.sel, len(self.tiles) - 1)])
        return None

    def say(self, msg, err=False):
        self.msg, self.msg_err, self.msg_until = msg, err, time.time() + 6

    def jump(self, t):
        if not t.pane:
            return self.say("no tmux pane for this session", True)
        try:
            p = subprocess.run(self.tmux + ["switch-client", "-t", t.pane], capture_output=True, text=True, timeout=3)
        except Exception as e:
            return self.say(f"tmux failed: {e}", True)
        if p.returncode:
            err = p.stderr.strip() or f"exit {p.returncode}"
            if not os.environ.get("TMUX"):
                err += " (not inside tmux?)"
            return self.say(f"jump to {t.pane} failed: {err}", True)
        self.say(f"jumped to {t.pane}")


def run_tty(app, interval):
    fd_in, out = sys.stdin.fileno(), sys.stdout.buffer
    old = termios.tcgetattr(fd_in)
    rpipe, wpipe = os.pipe()
    os.set_blocking(wpipe, False)
    os.set_blocking(rpipe, False)
    signal.signal(signal.SIGWINCH, lambda *a: None)
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
    old_wake = signal.set_wakeup_fd(wpipe)

    def draw():
        W, H = os.get_terminal_size(sys.stdout.fileno())
        rows = app.frame(W, H)
        buf = ["\x1b[?2026h"]
        for r, row in enumerate(rows):
            buf.append(f"\x1b[{r + 1};1H{RESET}\x1b[2K{row}")   # no \x1b[K after: with autowrap off it would erase the last cell
        buf.append("\x1b[?2026l")
        out.write("".join(buf).encode("utf-8", "replace"))
        out.flush()

    try:
        tty.setcbreak(fd_in)
        out.write(b"\x1b[?1049h\x1b[?25l\x1b[?7l\x1b[2J")
        out.flush()
        next_tick = 0.0
        pending = b""
        while True:
            now = time.monotonic()
            if now >= next_tick:
                app.refresh()
                next_tick = now + interval
                draw()
            r, _, _ = select.select([fd_in, rpipe], [], [], max(0.0, next_tick - time.monotonic()))
            redraw = False
            if rpipe in r:
                try:
                    os.read(rpipe, 4096)
                except BlockingIOError:
                    pass
                redraw = True               # SIGWINCH (or other signal): relayout now
            if fd_in in r:
                try:
                    data = os.read(fd_in, 1024)
                except OSError:             # terminal gone (EIO)
                    return
                if not data:
                    return                  # EOF on stdin
                keys, pending = parse_keys(pending + data)
                if pending.startswith(b"\x1b") and not select.select([fd_in], [], [], ESC_WAIT)[0]:
                    if pending == b"\x1b":
                        keys.append("esc")  # bare Esc: nothing followed it
                    pending = b""           # else a broken sequence: drop it
                for k in keys:
                    if app.key(k) == "quit":
                        return
                redraw = redraw or bool(keys)
            if redraw:
                draw()
    finally:
        signal.set_wakeup_fd(old_wake)
        out.write(b"\x1b[0m\x1b[?7h\x1b[?25h\x1b[?1049l")
        out.flush()
        try:
            termios.tcsetattr(fd_in, termios.TCSADRAIN, old)
        except termios.error:               # the terminal is already gone
            pass


def parse_size(s):
    m = re.fullmatch(r"\s*(\d+)\s*[xX]\s*(\d+)\s*", s or "")
    if not m or int(m.group(1)) < 1 or int(m.group(2)) < 1:
        raise argparse.ArgumentTypeError(f"expected COLSxROWS like 200x50, got {s!r}")
    return int(m.group(1)), int(m.group(2))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--claude-dir", default=os.path.expanduser("~/.claude"))
    ap.add_argument("--tmux-socket", help="tmux server socket path (tmux -S); default: plain tmux")
    ap.add_argument("--once", action="store_true", help="print one frame to stdout and exit")
    ap.add_argument("--size", type=parse_size, help="COLSxROWS for --once (default: terminal size)")
    ap.add_argument("--interval", type=float, default=1.0)
    ap.add_argument("--filter", help="start with this filter (name, case-insensitive)")
    ap.add_argument("--filters-file", default=FILTERS_FILE, help=f"user filters (default {FILTERS_FILE})")
    a = ap.parse_args(argv)
    tmux_cmd = ["tmux"] + (["-S", a.tmux_socket] if a.tmux_socket else [])
    app = App(Source(a.claude_dir, tmux_cmd), tmux_cmd, a.filters_file)
    app.refresh()
    if a.filter:
        f = app.find_filter(a.filter)
        if not f:
            ap.error(f"unknown filter {a.filter!r}; available: " + ", ".join(x["name"] for x in app.filters))
        app.set_filter(f)
    if a.once:
        if a.size:
            W, H = a.size
        else:
            W, H = os.get_terminal_size() if sys.stdout.isatty() else (200, 50)
        sys.stdout.write("\n".join(app.frame(W, H)) + "\n")
        if app.filter_err:
            print(f"aipanel: {app.filter_err}", file=sys.stderr)
        return 0
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("aipanel: needs a terminal (or use --once)", file=sys.stderr)
        return 2
    try:
        run_tty(app, a.interval)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
