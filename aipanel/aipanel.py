#!/usr/bin/env python3
"""aipanel: live grid of every running Claude Code session and its running subagents
(plus live Codex and agy (Antigravity CLI) sessions).

Main sessions show their real tmux screen (colors kept, input box cut away);
subagents show a CLI-like view rebuilt from their transcript tail.
Keys: arrows/hjkl move, Enter jumps to the tile's tmux pane, f picks a filter, q/Esc quits.
"""
import argparse, collections, datetime, difflib, fcntl, functools, shlex, tempfile, uuid, glob, json, math, os, re, select, signal, sqlite3, subprocess, sys, termios, threading, time, tty, unicodedata, urllib.parse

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
HEAD_BYTES = 64_000        # first chunk of a transcript searched for the prompt that started it
HEAD_MAX = 4_000_000       # ... grown up to this when the first prompt is further in
CARD_MIN_INNER = 70        # tree view: a project card is at least this wide inside (else 1 column)
CARD_GAP = 1               # columns between card columns
TRAIL_LEN = 6              # tree view: glyphs in an agent's activity trail
GPU_EVERY = 2.0            # seconds between nvidia-smi samples (background thread)
GPU_TIMEOUT = 3.0          # nvidia-smi call timeout (s)
SPARK = "▁▂▃▄▅▆▇█"         # vertical bars: load sparklines and per-agent gauges
LOAD_COLORS = ((50, 108), (80, 179), (None, 167))  # % below -> 256-color: soft green, amber, soft red
# Context window by model-id prefix (first match); the session's HUD cache wins when present.
CONTEXT_WINDOW = [("claude-haiku", 200_000), ("haiku", 200_000)]
CONTEXT_DEFAULT = 1_000_000
FILE_EDIT_TOOLS = {"Edit", "MultiEdit", "Write", "NotebookEdit"}   # files view: "modified"
FILE_READ_TOOLS = {"Read", "NotebookRead"}                         # files view: "read"
GIT_TTL = 3.0              # files view: seconds a git numstat result is reused
STAT_BAR = 16              # files view: width of the +/- stat bar
STASH_FILE = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"),
                          "aipanel", "stash.jsonl")
STATE_FILE = os.path.join(os.path.dirname(STASH_FILE), "state.json")   # remembered filter ticks
ASKS_DIR = os.path.join(os.path.dirname(STASH_FILE), "asks")            # side questions (a / A)
ASK_ENV = "AIPANEL_ASK"    # set in the environment of ask children so they never show up as agents
# An ask is `claude -p` resumed from a fork of the session, read-only: --restricted ignores the
# user's settings and hooks and confines file tools to the working dirs; dontAsk denies anything
# not allowed below (verified with Claude Code 2.1.353; note `git -C <dir> …` doesn't match these
# prefixes, so it is denied too and the model falls back to reading files).
ASK_TOOLS = "Read,Grep,Glob,Bash"
ASK_ALLOWED = ["Read", "Grep", "Glob", "Bash(git log:*)", "Bash(git diff:*)", "Bash(git show:*)",
               "Bash(git status:*)", "Bash(git blame:*)"]
ASK_DENIED = ["Edit", "Write", "NotebookEdit", "MultiEdit"]
ASK_MODEL_LINE = re.compile(r"^\s*model:\s*(\S+)\s*$")
SCISSORS = "# ------------------------ >8 ------------------------"
CLEAR_KEYS = ("C-u", "C-k")   # kill to line start / end: alternating empties Claude's input box from
                              # any cursor position (verified on Claude Code 2.1.353); never Esc/C-c,
                              # which interrupt a busy turn
USAGE_FILE = ("plugins", "oh-my-claudecode", ".usage-cache-anthropic.json")   # under the claude dir
USAGE_EVERY = 10.0         # seconds between re-reads of the usage files
USAGE_STALE = 1800         # older than this (s): shown dim with its age
# Bars (top machine strip, bottom status bar, detail/header rules): open rules, no background.
RULE_C, LABEL_C, SECOND_C, MODE_C = "\x1b[38;5;244m", "\x1b[38;5;250m", "\x1b[38;5;245m", "\x1b[1;38;5;255m"
FILTERS_FILE = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                            "aipanel", "filters.json")
# Other CLIs. Neither keeps a session registry like ~/.claude/sessions: their live processes are
# found in /proc by comm, their session by the lock file the process holds open, their pane by
# TMUX / TMUX_PANE in its environment.
CODEX_DIR = os.path.expanduser("~/.codex")
AGY_DIR = os.path.expanduser("~/.gemini/antigravity-cli")
CLI_NAME = {"claude": "Claude", "codex": "Codex", "agy": "agy"}
CLI_STYLE = {"codex": ("codex", 180), "agy": ("agy", 109)}   # cli -> (title tag, 256-color: tan, sage)
CODEX_SHELL_TOOLS = {"shell", "exec_command", "local_shell", "container.exec"}   # -> Bash
AGY_STEP_DONE = {3, 4, 5, 6, 7, 12}   # agy steps.status (CortexStepStatus) of finished steps: DONE,
                           # INVALID, CLEARED, CANCELED, ERROR, INTERRUPTED. Unfinished: GENERATING 8,
                           # QUEUED 11, PENDING 1, RUNNING 2, WAITING 9 (any status not listed here on
                           # one of the last 2 steps counts as busy).
AGY_STEP_FAILED = {6, 7, 12}   # a tool step ending CANCELED / ERROR / INTERRUPTED: red result
AGY_BUSY_AGE = 10          # agy also counts as busy if its conversation db changed this recently (s)
AGY_TAIL_STEPS = 200       # how many of the last steps of an agy conversation are decoded
# agy conversation dbs keep each step as a protobuf blob. The field numbers below come from the
# schema agy itself embeds (serialized FileDescriptorProtos in the binary: gemini_coder.Step,
# exa.cortex_pb.*, exa.codeium_common_pb.*), not from guessing. A path is the field numbers from
# the blob's top message down; the names are the proto field names.
AGY_STEP_TYPES = {14: "user", 15: "planner", 17: "error", 132: "generic"}   # steps.step_type
# (CortexStepType USER_INPUT, PLANNER_RESPONSE, ERROR_MESSAGE, GENERIC = every agy tool call).
# Others are skipped: CHECKPOINT 23, SYSTEM_MESSAGE 101 (background task notifications), ...
AGY_FIELDS = {
    # steps.step_payload: gemini_coder.Step
    "user": (19, 2),               # user_input.user_response
    "query": (19, 1),              # user_input.query (older)
    "items": (19, 3, 1),           # user_input.items[].text
    "response": (20, 1),           # planner_response.response (assistant text; thinking is 3)
    "modified": (20, 8),           # planner_response.modified_response (wins when set)
    "call": (5, 4),                # metadata.tool_call: ChatToolCall {1 id, 2 name, 3 arguments_json}
    "usage": (5, 9),               # metadata.model_usage: ModelUsageStats {2 input, 4 cache write,
                                   # 5 cache read tokens}
    "args": (140, 1),              # generic.args: map<string, string> entries {1 key, 2 value}
    "result": (140, 2, 1),         # generic.result.result
    "exit": (140, 2, 3, 10, 3, 3), # generic.result.step_render_info.content_blocks.terminal.exit_code
    "error": (31,),                # error: CortexErrorDetails {1 user_error_message, 2 short_error}
    "error_msg": (24, 3),          # error_message.error: CortexErrorDetails
    # gen_metadata.data (one row per model call): CortexStepGeneratorMetadata
    "model": (3, 28),              # planner_config.model_name
    "response_model": (1, 19),     # chat_model.response_model
    "ctx": (1, 9, 10, 1),          # chat_model.chat_start_metadata.context_window_metadata
    "ctx_max": (1, 9, 10, 4),      #   .estimated_tokens_used / .max_context_tokens (agy's own Ctx %)
}
AGY_TOOLS = {   # agy tool -> (Claude tool it counts as, argument keys shown: first non-empty wins)
    "run_command": ("Bash", ("CommandLine",)),
    "read_file": ("Read", ("Path",)), "view_file": ("Read", ("AbsolutePath",)),
    "list_dir": ("LS", ("DirectoryPath",)), "find_by_name": ("Glob", ("Pattern",)),
    "grep_search": ("Grep", ("Query",)), "search_web": ("WebSearch", ("query",)),
    "read_url_content": ("WebFetch", ("Url",)),                  # guessed (not seen in a db yet)
    "edit_file": ("Edit", ("Path",)), "replace_file_content": ("Edit", ("TargetFile",)),
    "multi_replace_file_content": ("Edit", ("TargetFile",)),     # guessed (not seen in a db yet)
    "write_file": ("Write", ("Path",)), "write_to_file": ("Write", ("TargetFile",)),
    "invoke_subagent": ("Agent", ("toolSummary",)),   # activity from its Subagents[].TypeName
}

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
# Look of each activity, used everywhere (grid header tags, tree trails, legend):
# activity -> (trail glyph, tag word, 256-color). The colors avoid the busy orange (214),
# selection cyan (51) and error red (203).
ACTIVITY_STYLE = {
    "editing": ("✎", "edit", 221),       # yellow
    "researching": ("⌕", "read", 75),    # blue
    "running": ("▸", "run", 141),        # purple
    "testing": ("✓", "test", 114),       # green
    "talking": ("✉", "talk", 252),       # light gray
}


def acolor(activity):
    return f"\x1b[38;5;{ACTIVITY_STYLE[activity][2]}m"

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


def sgr_at(line, col):
    """SGR state at plain-text index col of a coloured line (made self-contained by carry_sgr);
    past the end of the text: the state after all of the line's escapes."""
    state, n = {}, 0
    for esc, txt in tokens(line):
        if esc:
            if SGR_RE.match(txt):
                sgr_apply(state, txt[2:-1])
        elif n + len(txt) > col:
            break
        else:
            n += len(txt)
    return state


def is_rule(plain):
    s = plain.strip()
    return len(s) >= 10 and s.count("─") >= 0.8 * len(s)


def prompt_cut(plain_lines, mark="❯", closed=False):
    """Index where Claude's input box starts (a ──── line followed by a ❯ line), searching
    from the bottom; len(lines) if there is none. agy draws the same box with a > mark, but also
    draws past prompts under a rule: closed=True wants the box's bottom rule a few lines below."""
    for i in range(len(plain_lines) - 1, 0, -1):
        if plain_lines[i].lstrip().startswith(mark) and is_rule(plain_lines[i - 1]) and (
                not closed or any(is_rule(l) for l in plain_lines[i + 1:i + 12])):
            return i - 1
    return len(plain_lines)


def codex_cut(plain_lines, near=12):
    """Index where Codex's composer starts: the bottom-most › line among the last `near` non-blank
    lines (past prompts further up also start with ›; a '› 1.' line is a menu choice, kept)."""
    seen = 0
    for i in range(len(plain_lines) - 1, -1, -1):
        s = plain_lines[i].lstrip()
        if not s:
            continue
        if s.startswith("›") and not re.match(r"›\s*\d+\.", s):
            return i
        seen += 1
        if seen >= near:
            break
    return len(plain_lines)


SCREEN_CUTS = {"claude": prompt_cut, "agy": functools.partial(prompt_cut, mark=">", closed=True), "codex": codex_cut}


def screen_lines(captured, cli="claude"):
    """Colored pane capture -> lines above the input box, trailing blanks dropped."""
    lines = carry_sgr(captured.rstrip("\n").split("\n"))
    plain = [strip_ansi(l) for l in lines]
    cut = SCREEN_CUTS.get(cli, prompt_cut)(plain)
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


def usage_tokens(msg):
    """Context size of an assistant message: input + cache read + cache creation tokens, or None."""
    u = msg.get("usage") if isinstance(msg, dict) else None
    if not isinstance(u, dict):
        return None
    n = sum(u.get(k) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
            if isinstance(u.get(k), int) and not isinstance(u.get(k), bool))
    return n or None


def parse_events(raw_lines, info=None):
    """jsonl lines -> events: ('text', s) | ('tool', name, arg, id, activity) |
    ('result', id, text, is_error) | ('user', s). Malformed records are skipped.
    If info is a dict, it gets "ctx" (tokens) and "model" of the last assistant record with usage."""
    ev = []
    for r in raw_lines:
        try:
            e = json.loads(r)
        except Exception:
            continue
        if not isinstance(e, dict) or e.get("type") not in ("user", "assistant") or e.get("isMeta"):
            continue
        msg = e.get("message")
        if info is not None and e["type"] == "assistant" and isinstance(msg, dict):
            n = usage_tokens(msg)
            if n and _str(msg.get("model")) != "<synthetic>":
                info["ctx"], info["model"] = n, _str(msg.get("model"))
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
                elif e.get("parentUuid") is not None and clean_prompt(txt):
                    ev.append(("user", clean_prompt(txt)))   # follow-ups; the initial prompt has no parent
            elif t == "tool_use":
                name, inp = _str(b.get("name"), "?"), b.get("input")
                ev.append(("tool", name, tool_arg(inp), _key(b.get("id")), tool_activity(name, inp)))
            elif t == "tool_result":
                ev.append(("result", _key(b.get("tool_use_id")), result_text(b.get("content")),
                           bool(b.get("is_error"))))
    return ev


_WRAPPER_RE = re.compile(r"<(system-reminder|command-name|command-message|command-args|local-command-\w+"
                         r"|user-prompt-submit-hook|bash-input|bash-stdout|bash-stderr|task-notification)>"
                         r".*?</\1>", re.S)


def clean_prompt(text):
    """A user message's own words, or None if it is only a wrapper (slash command, system
    reminder, local command output, task notification, interruption note)."""
    t = _WRAPPER_RE.sub("", text or "").strip()
    if not t or re.match(r"<[\w-]+>", t) or t.startswith(("Caveat:", "[Request interrupted")):
        return None
    return t


def prompt_of(e):
    """The real prompt in one transcript record, else None (tool results, meta, wrappers)."""
    if not isinstance(e, dict) or e.get("type") != "user" or e.get("isMeta") or e.get("isCompactSummary"):
        return None
    msg = e.get("message")
    c = msg.get("content") if isinstance(msg, dict) else None
    if isinstance(c, str):
        return clean_prompt(c)
    if not isinstance(c, list) or any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
        return None
    return clean_prompt("\n".join(_str(b.get("text")) for b in c if isinstance(b, dict) and b.get("type") == "text"))


def first_prompt_in(raw_lines):
    for r in raw_lines:
        try:
            p = prompt_of(json.loads(r))
        except Exception:
            continue
        if p:
            return p
    return None


_head_cache = {}


def first_prompt(path, find=first_prompt_in):
    """The first real user prompt of a transcript, read from its head (cached). The window grows
    from HEAD_BYTES up to HEAD_MAX; a file that has none yet is re-read when it grows.
    find(raw lines) -> prompt or None reads the transcript format (Claude's by default)."""
    size = os.path.getsize(path)
    hit = _head_cache.get(path)
    if hit and (hit[0] is not None or hit[1] >= min(size, HEAD_MAX)):
        return hit[0]
    n, p = HEAD_BYTES, None
    with open(path, "rb") as f:
        while True:
            f.seek(0)
            data = f.read(n)
            lines = data.split(b"\n")
            if len(data) == n:
                lines = lines[:-1]                # cut record at the end of the window
            p = find(lines)
            if p is not None or len(data) < n or n >= HEAD_MAX:
                break
            n = min(n * 4, HEAD_MAX)
    _head_cache[path] = (p, min(size, n))
    return p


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


def transcript_events(path, parse=None):
    """Parse the transcript tail with parse (Claude's parse_events by default); cached by
    (size, mtime)."""
    parse = parse or parse_events
    st = os.stat(path)
    key = (st.st_size, st.st_mtime_ns, parse)
    hit = _tx_cache.get(path)
    if hit and hit[0] == key:
        return hit[1]
    info = {}
    ev = parse(read_tail(path, st.st_size), info)
    _tx_cache[path] = (key, ev, info)
    return ev


def transcript_ctx(path):
    """(context tokens, model) of a transcript's last assistant record, from the parse cache."""
    transcript_events(path)
    info = _tx_cache[path][2]
    return info.get("ctx"), info.get("model", "")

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
                 project="", activity=None, text="", prompt=None, tx=None, parent_label="",
                 label="", model="", mtime=0, pid=None, worktree=None, ctx=None, ctx_max=None,
                 path=None, cwd=None, sid=None, cli="claude"):
        self.id, self.kind, self.title, self.status, self.pane = tid, kind, title, status, pane
        self.cli = cli                        # claude | codex | agy (a / m / asks are Claude-only)
        self.parent, self.lines, self.events = parent, lines, events
        self.project, self.activity, self.text = project, activity, text
        self.prompt = prompt                  # first real user prompt (tree view)
        self.tx = tx if tx is not None else events   # transcript events (tree view trail)
        self.parent_label = parent_label      # subagents: the parent's session name
        self.label, self.model, self.mtime = label, model, mtime   # tree view row name, model, last write
        self.pid, self.worktree = pid, worktree   # main: claude pid; sub: its worktree (CPU/GPU attribution)
        self.ctx, self.ctx_max = ctx, ctx_max     # context tokens in use / window
        self.path, self.cwd, self.sid = path, cwd, sid   # transcript, base dir of relative paths, session
        self.cpu = None                       # % of one core (None: not measurable)
        self.gpu = None                       # (sm %, MiB) or None: no GPU data

    def body(self, width):
        if self.events is not None:
            return render_events(self.events, width)
        return self.lines or []


def error_tile(tid, what, err):
    return Tile(tid, "main", f"⚠ {what}", "error", None, lines=[f"(unreadable: {type(err).__name__}: {err})"])


def box(title, body, w, h, status, selected, gauges=None):
    """Boxed tile as h strings of exactly w display cells. gauges(room) -> colored text for the
    bottom border (or "" if nothing fits)."""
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
    g = gauges(iw - 3) if gauges and iw >= 4 else ""
    if g:
        gw = dwidth(g)
        bottom = col + bl + hz + " " + RESET + g + " " + col + hz * (iw - 3 - gw) + br + RESET
    else:
        bottom = col + bl + hz * iw + br + RESET
    return [top] + [side + fit(l, iw) + side for l in body] + [bottom]


def ago(sec):
    s = int(max(0, sec))
    return f"{s}s" if s < 60 else f"{s // 60}m" if s < 3600 else f"{s // 3600}h"


def cli_tag(cli):
    """'codex ' / 'agy ' in the CLI's color for title / row names; '' for Claude."""
    if cli not in CLI_STYLE:
        return ""
    word, col = CLI_STYLE[cli]
    return f"\x1b[38;5;{col}m{word}{RESET} "


def tag(activity):
    if activity not in ACTIVITY_STYLE:
        return ""
    return f"{acolor(activity)}[{ACTIVITY_STYLE[activity][1]}]{RESET} "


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
        for k, line in enumerate(box(stash_badge(t).strip() + (" " if stash_badge(t) else "") + t.title,
                                     body, w, h, t.status, i == sel,
                                     functools.partial(tile_gauges, t))):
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

# ---------------------------------------------------------------- tree view (project cards)
# One rounded card per project; inside, one line per agent:
#   status dot · name · activity trail (newest right) · dim head of the prompt that started it.


def first_line(text):
    for l in (text or "").split("\n"):
        if l.strip():
            return " ".join(l.split())
    return ""


def ellip(s, n):
    """Fit plain-or-colored s into n cells, ending with … when cut (no padding)."""
    if n <= 0:
        return ""
    if dwidth(s) <= n:
        return s
    return fit(s, n - 1, pad=False)[0] + "…"


def trail(tx, n=TRAIL_LEN):
    """Activities of the last n tool calls / assistant comments, oldest first. Each item is
    classified with the activity rules; tool calls the rules ignore are skipped."""
    acts = []
    for e in reversed(tx or []):
        if e[0] == "tool" and len(e) > 4 and e[4]:
            acts.append(e[4])
        elif e[0] == "text":
            acts.append("talking")
        if len(acts) >= n:
            break
    return acts[::-1]


def trail_str(acts, n=TRAIL_LEN):
    """Colored glyphs, right-aligned in 2n-1 cells so trails line up across rows."""
    glyphs = [acolor(a) + ACTIVITY_STYLE[a][0] + RESET for a in acts[-n:]]
    if not glyphs:
        return " " * (2 * n - 1)
    return " " * (2 * (n - len(glyphs))) + " ".join(glyphs)


def legend():
    return "  ".join(acolor(a) + g + " " + w + RESET for a, (g, w, _) in ACTIVITY_STYLE.items())


def build_cards(tiles):
    """[(project, [tile index])]: projects with a busy agent first, then most recent activity."""
    groups = {}
    for i, t in enumerate(tiles):
        groups.setdefault(t.project or "?", []).append(i)
    first = {p: k for k, p in enumerate(groups)}

    def key(p):
        idx = groups[p]
        busy = any(tiles[i].status == "busy" for i in idx)
        recent = max(_num(tiles[i].mtime) for i in idx)
        return (not busy, -recent, first[p])
    return [(p, groups[p]) for p in sorted(groups, key=key)]


def row_parts(tiles, idx):
    """Per tile index in a card: (tree prefix, name text)."""
    shown = {tiles[i].id for i in idx}
    out = {}
    for k, i in enumerate(idx):
        t = tiles[i]
        if t.kind != "sub":
            out[i] = ("", cli_tag(t.cli) + (t.label or t.project or "?"))
            continue
        model = f"  {DIM}{t.model}{RESET}" if t.model else ""
        if t.parent in shown:
            nxt = idx[k + 1] if k + 1 < len(idx) else None
            last = nxt is None or tiles[nxt].kind != "sub" or tiles[nxt].parent != t.parent
            out[i] = ("└─ " if last else "├─ ", (t.label or "?") + model)
        else:
            of = f" {GRAY}of {t.parent_label}{RESET}" if t.parent_label else ""
            out[i] = ("↳ ", (t.label or "?") + model + of)
    return out


def card_columns(ncards, W, min_inner=CARD_MIN_INNER):
    """(number of card columns, card width)."""
    if ncards <= 0:
        return 1, W
    n = max(1, min(ncards, (W + CARD_GAP) // (min_inner + 2 + CARD_GAP)))
    return n, (W - CARD_GAP * (n - 1)) // n


CARD_BORDER = "\x1b[38;5;244m"


def card_lines(title, rows, w):
    """One rounded card of outer width w: title in the top border, then the given rows."""
    iw = max(0, w - 2)
    t, used = fit(title, max(0, iw - 3), pad=False)
    out = [CARD_BORDER + "╭─ " + RESET + t + " " + CARD_BORDER + "─" * max(0, iw - 3 - used) + "╮" + RESET]
    out += [CARD_BORDER + "│" + RESET + fit(r, iw) + CARD_BORDER + "│" + RESET for r in rows]
    out.append(CARD_BORDER + "╰" + "─" * iw + "╯" + RESET)
    return [fit(l, w) for l in out]


def pack_cards(cards, W, H, sel=None, footer="", min_inner=CARD_MIN_INNER):
    """Rounded cards flowing in masonry columns (each card goes to the shortest column), scrolled
    so the selected row stays visible; a dim footer and, if there is room, the activity legend
    at the bottom. cards: [(title, [(key, row_fn)])] where row_fn(inner width) -> colored row.
    Returns (H lines of exactly W cells, positions [(key, column, virtual y)] in reading order)."""
    if H <= 0 or W <= 0:
        return [], []
    ncol, cw = card_columns(len(cards), W, min_inner)
    iw = max(0, cw - 2)
    heights = [0] * ncol
    placed, positions = [], []
    for title, rows in cards:
        c = heights.index(min(heights))
        placed.append((c, heights[c], title, rows))
        for k, (key, _) in enumerate(rows):
            positions.append((key, c, heights[c] + 1 + k))
        heights[c] += len(rows) + 2
    positions.sort(key=lambda p: (p[1], p[2]))
    total = max(heights)
    canvas = {}
    for c, y, title, rows in placed:
        body = []
        for key, fn in rows:
            r = fn(iw)
            body.append("\x1b[7m" + fit(strip_ansi(r), iw) + RESET if key == sel and sel is not None else r)
        for k, l in enumerate(card_lines(title, body, cw)):
            canvas.setdefault(y + k, []).append((c * (cw + CARD_GAP), l))
    bottom = []
    if footer:
        bottom.append(fit(GRAY + footer, W))
    if total + len(bottom) + 1 <= H:          # spare room: show the activity legend
        bottom.append(fit(" " * max(0, W - dwidth(legend()) - 1) + legend(), W))
    avail = max(0, H - len(bottom))
    off = 0
    if total > avail and avail > 0:           # scroll so the selected row stays visible
        sy = next((p[2] for p in positions if p[0] == sel), 0)
        off = min(max(0, sy - avail // 2), total - avail)
    out = []
    for y in range(off, off + avail):
        segs = sorted(canvas.get(y, []), key=lambda s: s[0])
        line, used = "", 0
        for x, seg in segs:
            line += " " * (x - used) + seg
            used = x + dwidth(seg)
        out.append(line + " " * max(0, W - used))
    out += [" " * W] * (avail - len(out))
    return (out + bottom)[:H], positions


def agent_row(t, pre, name, namew, iw):
    """One agent line as the tree view draws it: dot · name · cpu/gpu/ctx bars · trail · prompt head."""
    dot = (STATUS_COLOR["busy"] + "●" if t.status == "busy" else GRAY + "○") + RESET
    badge = stash_badge(t)
    name = ellip(pre + name, max(0, namew - dwidth(badge))) + badge
    cell = " " + dot + " " + name + " " * (namew - dwidth(name)) + "  "
    cell += agent_bars(t) + "   " + trail_str(trail(t.tx)) + "  "
    cell += DIM + ellip(first_line(t.prompt), iw - dwidth(cell) - 1) + RESET
    return fit(cell, iw)


def card_title(name, busy):
    return (STATUS_COLOR["busy"] if busy else "") + BOLD + name + RESET


def cards_view(tiles, W, H, sel, footer=""):
    """Tree view: (H lines of exactly W cells, positions) where positions lists
    (tile index, card column, virtual y) for every agent row in reading order (down each column)."""
    if H <= 0 or W <= 0:
        return [], []
    cards = build_cards(tiles)
    parts = {}
    for _, idx in cards:
        parts.update(row_parts(tiles, idx))
    longest = max([dwidth(p + n) + dwidth(stash_badge(tiles[i])) for i, (p, n) in parts.items()] or [0])

    def row(i, iw):
        namew = min(longest, max(12, int(iw * 0.35)), 40)
        return agent_row(tiles[i], parts[i][0], parts[i][1], namew, iw)
    packed = [(card_title(proj, any(tiles[i].status == "busy" for i in idx)),
               [(i, functools.partial(row, i)) for i in idx]) for proj, idx in cards]
    return pack_cards(packed, W, H, sel, footer)


def card_move(positions, cur, key):
    """Next selected tile index in the tree view. up/down: previous/next row in reading order;
    left/right: the row nearest in height in the neighbouring card column."""
    if not positions:
        return cur
    order = [p[0] for p in positions]
    if cur not in order:
        return order[0]
    k = order.index(cur)
    if key in ("up", "down"):
        return order[max(0, min(len(order) - 1, k + (-1 if key == "up" else 1)))]
    _, c, y = positions[k]
    nc = c + (-1 if key == "left" else 1)
    cand = [p for p in positions if p[1] == nc]
    if not cand:
        return cur
    return min(cand, key=lambda p: (abs(p[2] - y), p[2]))[0]


def hidden_footer(hidden):
    """'idle · name · name   shell · name' for agents a filter hides, grouped by status."""
    groups = {}
    for t in hidden:
        groups.setdefault(t.status or "?", []).append(t.label or t.project or "?")
    return "   ".join(f"{st} · " + " · ".join(names) for st, names in groups.items())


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
    "cli": _eq("cli"),                 # claude | codex | agy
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
             {"name": "Idle", "match": {"status": "!busy"}}]
            + [f for p in projects for f in ({"name": f"Working · {p}", "match": {"status": "busy", "project": p}},
                                             {"name": f"Project · {p}", "match": {"project": p}})]
            + [{"name": "Main sessions only", "match": {"kind": "main"}},
               {"name": "Subagents only", "match": {"kind": "sub"}},
               {"name": "Editing files", "match": {"activity": "editing"}},
               {"name": "Researching", "match": {"activity": "researching"}},
               {"name": "Testing", "match": {"activity": "testing"}}])


def merge_filters(filters):
    """Several ticked filters as one: the same field's values are unioned (OR), different fields
    AND. A value list is the OR of its items, negated or not ("busy" + "!busy" = anything).
    "All" (an empty match) adds nothing; nothing ticked = All."""
    filters = [f for f in filters if f and f.get("match")]
    if not filters:
        return dict(ALL)
    match = {}
    for f in filters:
        for field, want in f["match"].items():
            vals = match.setdefault(field, [])
            for v in (want if isinstance(want, list) else [want]):
                if v not in vals:
                    vals.append(v)
    return {"name": " + ".join(f["name"] for f in filters), "match": match,
            "names": [f["name"] for f in filters]}


def filter_label(names, maxw):
    """'Working + Editing files', cut to 'Working + 2' when it doesn't fit maxw cells."""
    if not names:
        return "All"
    for k in range(len(names), 0, -1):
        s = " + ".join(names[:k]) + (f" + {len(names) - k}" if k < len(names) else "")
        if dwidth(s) <= maxw or k == 1:
            return s if dwidth(s) <= maxw else fit(s, maxw, pad=False)[0]


def load_state(path):
    try:
        with open(path) as f:
            d = json.load(f)
        names = d.get("filters") if isinstance(d, dict) else None
        return [n for n in names if isinstance(n, str)] if isinstance(names, list) else []
    except (OSError, ValueError):
        return []


def save_state(path, names):
    """Atomic write of the remembered filter ticks."""
    d = os.path.dirname(path)
    os.makedirs(d, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".state-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump({"filters": list(names)}, f)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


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


# ---------------------------------------------------------------- other CLIs: codex, agy
# Discovery (both): /proc comm -> pid; the lock file it holds open -> session; TMUX / TMUX_PANE in
# its environment -> pane (only on the tmux server aipanel talks to); /proc/<pid>/cwd -> project.
# Codex: thread id -> rollout jsonl (state db, else a sessions/ glob), parsed into the same events
# as Claude transcripts. agy: conversation id -> conversations/<id>.db, whose protobuf step blobs
# are decoded (see AGY_FIELDS) into the same events.


def find_procs(names, root="/proc"):
    """{pid: comm} of the processes whose comm is one of names."""
    out = {}
    try:
        entries = os.listdir(root)
    except OSError:
        return out
    for e in entries:
        if not e.isdigit():
            continue
        try:
            with open(os.path.join(root, e, "comm")) as f:
                comm = f.read().strip()
        except OSError:
            continue
        if comm in names:
            out[int(e)] = comm
    return out


def proc_environ(pid, root="/proc"):
    """TMUX / TMUX_PANE of a process's environment ({} if unreadable)."""
    try:
        with open(os.path.join(root, str(pid), "environ"), "rb") as f:
            data = f.read()
    except OSError:
        return {}
    out = {}
    for item in data.split(b"\0"):
        k, sep, v = item.partition(b"=")
        if sep and k in (b"TMUX", b"TMUX_PANE"):
            out[k.decode()] = v.decode("utf-8", "replace")
    return out


def proc_cwd(pid, root="/proc"):
    try:
        return os.readlink(os.path.join(root, str(pid), "cwd"))
    except OSError:
        return None


def agy_queue_mode(pid, agy_dir, root="/proc"):
    """agy's queuedMessages setting for this process: "queue" (its default: a message sent while
    a turn runs waits for it) or "send-immediately" (it interrupts); None if it can't be told.
    A --settings value (this session only: inline JSON or a file) wins over settings.json."""
    try:
        with open(os.path.join(root, str(pid), "cmdline"), "rb") as f:
            argv = f.read().decode("utf-8", "replace").split("\0")
    except OSError:
        argv = []
    given = None
    for k, a in enumerate(argv):
        name, eq, val = a.partition("=")
        if name in ("-settings", "--settings"):
            given = val if eq else (argv[k + 1] if k + 1 < len(argv) else "")
    sources = ([given] if given is not None else []) + [os.path.join(agy_dir, "settings.json")]
    for k, v in enumerate(sources):
        try:
            if v.lstrip().startswith("{"):
                d = json.loads(v)
            else:
                path = os.path.join(proc_cwd(pid, root) or "/", os.path.expanduser(v))
                if k == len(sources) - 1 and not os.path.exists(path):
                    return "queue"            # no settings.json: agy's default
                with open(path) as f:
                    d = json.load(f)
        except (OSError, ValueError):
            return None
        if not isinstance(d, dict):
            return None
        if "queuedMessages" in d:
            m = d["queuedMessages"]
            return m if m in ("queue", "send-immediately") else None
    return "queue"


def held_files(pid, d, root="/proc"):
    """Paths directly inside directory d that the process has open."""
    fd_dir = os.path.join(root, str(pid), "fd")
    d = os.path.realpath(d)
    out = set()
    try:
        fds = os.listdir(fd_dir)
    except OSError:
        return []
    for fd in fds:
        try:
            p = os.readlink(os.path.join(fd_dir, fd))
        except OSError:
            continue
        if os.path.dirname(p) == d:
            out.add(p)
    return sorted(out)


def tmux_socket(tmux_cmd, env=None):
    """Socket path of the tmux server that tmux_cmd talks to (-S / -L, else $TMUX, else default)."""
    env = os.environ if env is None else env
    args = list(tmux_cmd[1:])
    base = os.path.join(env.get("TMUX_TMPDIR") or "/tmp", f"tmux-{os.getuid()}")
    for k, a in enumerate(args[:-1]):
        if a == "-S":
            return args[k + 1]
        if a == "-L":
            return os.path.join(base, args[k + 1])
    if env.get("TMUX"):
        return env["TMUX"].split(",")[0]
    return os.path.join(base, "default")


def ro_query(path, sql, args=()):
    """Rows as dicts from an SQLite file opened read-only; [] when missing, locked or the schema
    differs (another process owns the file: never write, never wait long)."""
    try:
        con = sqlite3.connect(f"file:{urllib.parse.quote(path)}?mode=ro", uri=True, timeout=0.2)
    except Exception:
        return []
    try:
        cur = con.execute(sql, tuple(args))
        cols = [c[0] for c in cur.description or []]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    except Exception:
        return []
    finally:
        con.close()


def codex_state_db(codex_dir):
    """The newest state_<N>.sqlite in the codex dir, or None."""
    dbs = glob.glob(os.path.join(glob.escape(codex_dir), "state_*.sqlite"))
    num = lambda p: int(re.sub(r"\D", "", os.path.basename(p)) or 0)
    return max(dbs, key=num) if dbs else None


def codex_is_sub(row):
    return isinstance(row, dict) and (_str(row.get("thread_source")) == "subagent"
                                      or _str(row.get("source")).startswith('{"subagent"'))


def codex_status(info, mtime, now):
    """busy while a turn is open (task_started after the last task_complete / turn_aborted); when the
    transcript tail shows neither, busy if it was written in the last SUB_BUSY_AGE."""
    busy = info.get("busy")
    if busy is None:
        busy = now - mtime < SUB_BUSY_AGE
    return "busy" if busy else "idle"


def _codex_text(content):
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "\n".join(_str(c.get("text")) for c in content
                     if isinstance(c, dict) and c.get("type") in ("output_text", "input_text", "text", "Text"))


def _codex_cmd(v):
    """A command as codex records it (a string, or argv like [bash, -lc, cmd]) -> one string."""
    if isinstance(v, list):
        v = [x for x in v if isinstance(x, str)]
        if len(v) >= 3 and v[-2] in ("-lc", "-c"):
            return v[-1]
        return " ".join(v)
    return _str(v)


def _codex_output(out):
    """(text, is_error) of a function_call_output / custom_tool_call_output."""
    if isinstance(out, dict):
        txt = _codex_text(out.get("content"))
        return txt, out.get("success") is False
    txt = _codex_text(out)
    m = re.search(r"exited with code (-?\d+)", txt[:400])
    return txt, bool(m and m.group(1) != "0")


def _patch_files(patch):
    return ", ".join(re.findall(r"^\*\*\* (?:Add|Update|Delete) File: (.+)$", _str(patch), re.M))


def parse_codex(raw_lines, info=None):
    """Codex rollout jsonl lines -> the same events as parse_events. Shell commands become Bash,
    patches Edit, image views Read, web searches WebSearch, so the activity rules apply unchanged.
    Both record styles are read: tool calls as response_item function_call / custom_tool_call
    (older CLIs) and as event_msg item_completed items (code mode: its `exec` call is only a script
    around them, so it is skipped). Assistant text comes from response_item messages only (their
    agent_message / AgentMessage copies are skipped), user prompts from user_message / UserMessage.
    info gets "ctx" (tokens of the last request), "ctx_max", "model" and "busy" (True / False / None)."""
    info = info if info is not None else {}
    ev, calls = [], set()

    def tool(name, arg, cid, act):
        cid = _key(cid)
        ev.append(("tool", name, " ".join(_str(arg).split()), cid, act))
        if cid is not None:
            calls.add(cid)

    def result(cid, text, err):
        ev.append(("result", _key(cid), _str(text), bool(err)))

    for r in raw_lines:
        try:
            e = json.loads(r)
        except Exception:
            continue
        p = e.get("payload") if isinstance(e, dict) else None
        if not isinstance(p, dict):
            continue
        typ, pt = e.get("type"), p.get("type")
        if typ == "turn_context":
            if _str(p.get("model")):
                info["model"] = p["model"]
        elif typ == "response_item":
            if pt == "message" and p.get("role") == "assistant":
                txt = _codex_text(p.get("content")).strip()
                if txt:
                    ev.append(("text", txt))
            elif pt in ("function_call", "custom_tool_call", "local_shell_call"):
                name, cid = _str(p.get("name"), "?"), p.get("call_id")
                if pt == "custom_tool_call" and name == "exec":
                    continue
                if pt == "local_shell_call":
                    act_ = p.get("action")
                    cmd = _codex_cmd(act_.get("command") if isinstance(act_, dict) else None)
                    tool("Bash", cmd, cid, bash_activity(cmd))
                    continue
                args = p.get("arguments") if pt == "function_call" else p.get("input")
                if pt == "function_call" and isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except Exception:
                        pass
                inp = args if isinstance(args, dict) else {}
                if name in CODEX_SHELL_TOOLS:
                    cmd = _codex_cmd(inp.get("cmd", inp.get("command")))
                    tool("Bash", cmd, cid, bash_activity(cmd))
                elif name == "apply_patch":
                    tool("Edit", _patch_files(args if isinstance(args, str) else inp.get("input")), cid, "editing")
                elif name == "view_image":
                    tool("Read", _str(inp.get("path")), cid, "researching")
                else:
                    tool(name, tool_arg(inp) if inp else _str(args)[:200], cid, tool_activity(name, inp))
            elif pt in ("function_call_output", "custom_tool_call_output"):
                if _key(p.get("call_id")) in calls:
                    result(p.get("call_id"), *_codex_output(p.get("output")))
        elif typ == "event_msg":
            if pt == "task_started":
                info["busy"] = True
                if isinstance(p.get("model_context_window"), int):
                    info["ctx_max"] = p["model_context_window"]
            elif pt in ("task_complete", "turn_aborted"):
                info["busy"] = False
            elif pt == "token_count" and isinstance(p.get("info"), dict):
                i = p["info"]
                last = i.get("last_token_usage") if isinstance(i.get("last_token_usage"), dict) else {}
                n = last.get("total_tokens", last.get("input_tokens"))
                if isinstance(n, int) and not isinstance(n, bool) and n > 0:
                    info["ctx"] = n
                if isinstance(i.get("model_context_window"), int) and i["model_context_window"] > 0:
                    info["ctx_max"] = i["model_context_window"]
            elif pt == "user_message":
                txt = _str(p.get("message")).strip()
                if txt:
                    ev.append(("user", txt))
            elif pt == "web_search_end":
                tool("WebSearch", _str(p.get("query")), p.get("call_id"), "researching")
            elif pt == "item_completed" and isinstance(p.get("item"), dict):
                it = p["item"]
                kind, iid = it.get("type"), it.get("id")
                if kind == "UserMessage":
                    txt = _codex_text(it.get("content")).strip()
                    if txt:
                        ev.append(("user", txt))
                elif kind == "CommandExecution":
                    cmd = _codex_cmd(it.get("command"))
                    tool("Bash", cmd, iid, bash_activity(cmd))
                    code = it.get("exit_code")
                    result(iid, it.get("aggregated_output"),
                           (isinstance(code, int) and code != 0) or it.get("status") == "failed")
                elif kind == "FileChange":
                    ch = it.get("changes")
                    tool("Edit", ", ".join(ch) if isinstance(ch, dict) else "", iid, "editing")
                    result(iid, _str(it.get("stdout")) or _str(it.get("stderr")),
                           it.get("status") not in (None, "completed"))
                elif kind == "McpToolCall":
                    name = f"{_str(it.get('server'), '?')}.{_str(it.get('tool'), '?')}"
                    args = it.get("arguments") if isinstance(it.get("arguments"), dict) else {}
                    tool(name, tool_arg(args), iid, None)
                    res = it.get("result")
                    result(iid, _codex_text(res.get("content")) if isinstance(res, dict) else "",
                           it.get("status") == "failed")
                elif kind == "ImageView":
                    tool("Read", re.sub(r"^file://", "", _str(it.get("path"))), iid, "researching")
                elif kind == "Extension" and it.get("kind") == "web.search":
                    tool("WebSearch", _str(it.get("query")), iid, "researching")
                elif kind == "Plan" and _str(it.get("text")).strip():
                    ev.append(("text", it["text"].strip()))
    return ev


def codex_prompt_in(raw_lines):
    """First user prompt in codex rollout lines (event_msg user_message / item_completed UserMessage)."""
    for r in raw_lines:
        try:
            e = json.loads(r)
        except Exception:
            continue
        p = e.get("payload") if isinstance(e, dict) else None
        if not isinstance(p, dict) or e.get("type") != "event_msg":
            continue
        if p.get("type") == "user_message":
            txt = _str(p.get("message")).strip()
        elif p.get("type") == "item_completed" and isinstance(p.get("item"), dict) \
                and p["item"].get("type") == "UserMessage":
            txt = _codex_text(p["item"].get("content")).strip()
        else:
            continue
        if txt:
            return txt
    return None


def _pb_varint(b, i):
    r = s = 0
    while True:
        c = b[i]                              # IndexError past the end: truncated
        i += 1
        r |= (c & 0x7f) << s
        if c < 0x80:
            return r, i
        s += 7
        if s > 63:
            raise IndexError("varint too long")


def pb_fields(b):
    """[(field number, value)] of one protobuf message (wire format, no schema): varints and
    fixed64 / fixed32 as unsigned ints, length-delimited fields as bytes. Stops quietly at the
    first malformed or truncated field; anything but bytes gives []."""
    out = []
    if not isinstance(b, (bytes, bytearray)):
        return out
    i, n = 0, len(b)
    try:
        while i < n:
            tag, i = _pb_varint(b, i)
            f, wt = tag >> 3, tag & 7
            if f == 0:
                break
            if wt == 0:
                v, i = _pb_varint(b, i)
            elif wt in (1, 5):
                k = 8 if wt == 1 else 4
                v, i = int.from_bytes(b[i:i + k], "little"), i + k
            elif wt == 2:
                ln, i = _pb_varint(b, i)
                v, i = bytes(b[i:i + ln]), i + ln
            else:
                break                         # groups: not used by agy
            if i > n:
                break
            out.append((f, v))
    except IndexError:
        pass
    return out


def pb_get(b, *path):
    """All values at a field-number path (repeated fields at any level are all followed)."""
    vals = [b]
    for f in path:
        vals = [v for x in vals if isinstance(x, bytes) for k, v in pb_fields(x) if k == f]
    return vals


def pb_str(b, *path):
    """The string at path ('' if none; a repeated / doubled singular field: the last one wins)."""
    v = [x for x in pb_get(b, *path) if isinstance(x, bytes)]
    return v[-1].decode("utf-8", "replace") if v else ""


def pb_int(b, *path):
    """The (signed 64-bit) int at path, or None."""
    v = [x for x in pb_get(b, *path) if isinstance(x, int)]
    if not v:
        return None
    return v[-1] - (1 << 64) if v[-1] >= 1 << 63 else v[-1]


# Lines agy puts before a tool's output: timestamps (older CLIs), a command's exit code.
_AGY_RESULT_HEAD = re.compile(r"(?:(?:Created|Completed) At: [^\n]*\n)*"
                              r"(?:Command exited with code (-?\d+)\.\s*(?:Command output:\n)?)?")


def _agy_inp(call, payload):
    """Tool input dict: the call's arguments_json, else the generic step's string args."""
    try:
        inp = json.loads(pb_str(call, 3))
    except Exception:
        inp = None
    if isinstance(inp, dict):
        return inp
    return {pb_str(e, 1): pb_str(e, 2) for e in pb_get(payload, *AGY_FIELDS["args"])}


def agy_step(idx, step_type, status, payload):
    """One agy step (steps row) -> (events like parse_events', context tokens of its model call or
    None). Unknown step types and undecodable payloads give ([], None)."""
    kind, F = AGY_STEP_TYPES.get(step_type), AGY_FIELDS
    p = payload if isinstance(payload, bytes) else b""
    if kind == "user":
        txt = (pb_str(p, *F["user"]) or pb_str(p, *F["query"])
               or "\n".join(x.decode("utf-8", "replace") for x in pb_get(p, *F["items"]) if isinstance(x, bytes)))
        return ([("user", txt.strip())] if txt.strip() else []), None
    if kind == "planner":
        txt = (pb_str(p, *F["modified"]) or pb_str(p, *F["response"])).strip()
        u = (pb_get(p, *F["usage"]) or [b""])[-1]
        n = sum(pb_int(u, k) or 0 for k in (2, 4, 5))
        return ([("text", txt)] if txt else []), (n or None)
    if kind == "error":
        d = (pb_get(p, *F["error_msg"]) or [b""])[-1]
        txt = (pb_str(d, 1) or pb_str(d, 2)).strip()
        return ([("result", None, txt, True)] if txt else []), None
    if kind != "generic" or not (pb_get(p, *F["call"]) or pb_get(p, F["args"][0])):
        return [], None
    call = (pb_get(p, *F["call"]) or [b""])[-1]
    name, cid = pb_str(call, 2) or "?", pb_str(call, 1) or f"agy-step-{idx}"
    inp = _agy_inp(call, p)
    claude, keys = AGY_TOOLS.get(name, (name, ()))
    arg = next((_str(inp.get(k)) for k in keys if _str(inp.get(k)).strip()), "")
    arg = re.sub(r"^file://", "", arg) or _str(inp.get("toolSummary")) or tool_arg(
        {k: v for k, v in inp.items() if k not in ("toolAction", "toolSummary")})
    if claude == "Bash":
        act = bash_activity(arg)
    elif claude == "Agent":
        subs = inp.get("Subagents") if isinstance(inp.get("Subagents"), list) else []
        act = tool_activity("Agent", {"subagent_type": " ".join(
            _str(s.get("TypeName")) for s in subs if isinstance(s, dict))})
    else:
        act = tool_activity(claude, inp)
    ev = [("tool", claude, " ".join(arg.split()), cid, act)]
    if status in AGY_STEP_DONE:
        err = (pb_get(p, *F["error"]) or [None])[-1]
        txt = pb_str(p, *F["result"]) or (pb_str(err, 2) or pb_str(err, 1) if err is not None else "")
        code = pb_int(p, *F["exit"])
        m = _AGY_RESULT_HEAD.match(txt)
        if m and code is None and m.group(1):
            code = int(m.group(1))
        ev.append(("result", cid, txt[m.end():] if m else txt,
                   status in AGY_STEP_FAILED or err is not None or code not in (None, 0)))
    return ev, None


def parse_agy(rows, info=None):
    """agy steps rows (idx, step_type, status, step_payload), oldest first -> the same events as
    parse_events. info gets "ctx" (tokens of the last model call's request) when one has usage."""
    info = info if info is not None else {}
    ev = []
    for idx, typ, status, payload in rows:
        try:
            e, n = agy_step(idx, typ, status, payload)
        except Exception:                     # an odd blob: skip the step, keep the rest
            continue
        ev += e
        if n:
            info["ctx"] = n
    return ev


_agy_tx = {}                                  # db -> (write time, {idx: (row sig, events, ctx)}, events, info)
_agy_gen = {}                                 # db -> ((idx, size) of the last gen_metadata row, info)
_agy_first = {}                               # db -> first prompt


def agy_gen(db):
    """{"model", "ctx", "ctx_max"} of the last model call of a conversation (gen_metadata), cached
    by that row's idx and size: the blob is large (the whole prompt), so it is read only when new."""
    last = ro_query(db, "select idx, length(data) as n from gen_metadata order by idx desc limit 1")
    key = (last[0].get("idx"), last[0].get("n")) if last else None
    hit = _agy_gen.get(db)
    if hit and hit[0] == key:
        return hit[1]
    info = {}
    if key:
        rows = ro_query(db, "select data from gen_metadata where idx = ?", (key[0],))
        d = rows[0].get("data") if rows else None
        F = AGY_FIELDS
        model = pb_str(d, *F["model"]) or pb_str(d, *F["response_model"])
        if model:
            info["model"] = model
        for k in ("ctx", "ctx_max"):
            n = pb_int(d, *F[k])
            if n and n > 0:
                info[k] = n
    _agy_gen[db] = (key, info)
    return info


def agy_transcript(db):
    """(events, info) of an agy conversation db: its last AGY_TAIL_STEPS steps decoded, oldest first.
    Cached by the db's write time; on a change only the steps whose type / status / payload size
    changed are read again. info: "steps" ([{idx, status}] newest first, for agy_busy), "ctx",
    "ctx_max", "model" (the last model call's, else ctx from the last step usage)."""
    mt = agy_mtime(db)
    hit = _agy_tx.get(db)
    if hit and hit[0] == mt:
        return hit[2], hit[3]
    old = hit[1] if hit else {}
    rows = ro_query(db, "select idx, step_type, status, length(step_payload) as n from steps"
                        " order by idx desc limit ?", (AGY_TAIL_STEPS,))
    sig = {r.get("idx"): (r.get("step_type"), r.get("status"), r.get("n")) for r in rows}
    need = [i for i, s in sig.items() if i not in old or old[i][0] != s]
    blobs = {}
    for k in range(0, len(need), 500):        # stay under SQLite's bound-variable limit
        part = need[k:k + 500]
        blobs.update((r.get("idx"), r.get("step_payload")) for r in ro_query(
            db, f"select idx, step_payload from steps where idx in ({','.join('?' * len(part))})", part))
    steps, complete = {}, True
    for i in sorted(k for k in sig if isinstance(k, int)):
        s = sig[i]
        if i in old and old[i][0] == s:
            steps[i] = old[i]
        elif i in blobs:
            si = {}
            steps[i] = (s, parse_agy([(i, s[0], s[1], blobs[i])], si), si.get("ctx"))
        else:
            complete = False                  # vanished or unreadable meanwhile: retried next time
    ev = [e for i in steps for e in steps[i][1]]
    info = {"steps": [{"idx": i, "status": sig[i][1]} for i in sorted(steps, reverse=True)]}
    ctx = next((steps[i][2] for i in sorted(steps, reverse=True) if steps[i][2]), None)
    if ctx:
        info["ctx"] = ctx
    info.update(agy_gen(db))
    _agy_tx[db] = (mt if complete else None, steps, ev, info)
    return ev, info


def agy_first_prompt(db):
    """The first user step's text in an agy conversation db (cached once found), or None."""
    if db in _agy_first:
        return _agy_first[db]
    rows = ro_query(db, "select step_payload from steps where step_type = 14 order by idx limit 1")
    ev = parse_agy([(0, 14, 3, rows[0].get("step_payload"))]) if rows else []
    if ev:
        _agy_first[db] = ev[0][1]
        return ev[0][1]
    return None


def agy_mtime(db):
    """Last write to an agy conversation db: the db file, or its WAL while that holds data (readers
    touch only -shm)."""
    ts = []
    for p in (db, db + "-wal"):
        try:
            st = os.stat(p)
        except OSError:
            continue
        if p == db or st.st_size > 0:
            ts.append(st.st_mtime)
    return max(ts or [0])


def agy_busy(steps, summ, mtime, now):
    """agy is busy if a recent step is unfinished, its summary says running / not fully idle, or its
    conversation db was written in the last AGY_BUSY_AGE."""
    if any(isinstance(s.get("status"), int) and s["status"] not in AGY_STEP_DONE for s in steps[:2]):
        return True
    if "RUNNING" in _str(summ.get("status")).upper() or summ.get("not_fully_idle") in (1, True):
        return True
    return now - mtime < AGY_BUSY_AGE


_agy_hist = {}


def agy_prompt(agy_dir, conv):
    """First typed prompt of an agy conversation (history.jsonl, slash commands skipped; cached by
    the file's size and mtime)."""
    if not conv:
        return None
    path = os.path.join(agy_dir, "history.jsonl")
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (st.st_size, st.st_mtime_ns)
    hit = _agy_hist.get(path)
    if not hit or hit[0] != key:
        first = {}
        with open(path, "rb") as f:
            for line in f:
                try:
                    h = json.loads(line)
                except Exception:
                    continue
                if isinstance(h, dict) and not h.get("type") and _str(h.get("display")).strip():
                    first.setdefault(_str(h.get("conversationId")), h["display"].strip())
        hit = _agy_hist[path] = (key, first)
    return hit[1].get(conv)


class Source:
    def __init__(self, claude_dir, tmux_cmd, codex_dir=None, agy_dir=None, proc_root="/proc"):
        """codex_dir / agy_dir None: that CLI is not looked for (main passes the real dirs)."""
        self.dir, self.tmux = claude_dir, tmux_cmd
        self.codex_dir, self.agy_dir, self.proc_root = codex_dir, agy_dir, proc_root
        self.socket = tmux_socket(tmux_cmd)
        self.tx_path = {}

    def capture(self, pane, cli="claude"):
        try:
            p = subprocess.run(self.tmux + ["capture-pane", "-p", "-e", "-t", pane],
                               capture_output=True, text=True, timeout=2, errors="replace")
        except Exception as e:
            return [f"(tmux capture failed: {e})"]
        if p.returncode:
            return [f"(tmux capture failed: {p.stderr.strip()})"]
        return screen_lines(p.stdout, cli)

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
            if is_ask_process(pid):
                continue                      # a side question started by aipanel, not an agent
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

    def ctx_of(self, path):
        try:
            return transcript_ctx(path) if path else (None, "")
        except Exception:
            return None, ""

    def hud_window(self, sid):
        """Context window size the statusline last reported for this session (HUD cache), or None."""
        if not sid:
            return None
        try:
            with open(os.path.join(self.dir, "hud", "cache", f"stdin.{sid}.json")) as f:
                n = (json.load(f).get("context_window") or {}).get("context_window_size")
            return n if isinstance(n, int) and n > 0 else None
        except Exception:
            return None

    def prompt_of(self, path):
        try:
            return first_prompt(path) if path else None
        except Exception:
            return None

    def session_tiles(self, s, pid, now, capture=True):
        sid = _str(s.get("sessionId")) or None
        st = _str(s.get("status"), "?") or "?"
        proj = os.path.basename(_str(s.get("cwd")).rstrip("/")) or "?"
        name = _str(s.get("name"))
        pane = _str(s.get("tmux")).rsplit(".", 1)[-1] or None
        tr = self.transcript(sid)
        tx = self.events_of(tr) or []
        act = classify(tx)
        dot = (STATUS_COLOR["busy"] + "●" + RESET) if st == "busy" else "○"
        names = " · ".join(([name] if name else []) + [st])
        title = f"{dot} {tag(act)}{BOLD}{proj}{RESET} · {names}"
        if not capture:
            lines = ["(screen not captured in tree view)"]
        else:
            lines = self.capture(pane) if pane else ["(no tmux pane)"]
        tid = "s:" + (sid or f"pid{pid}")
        if tid in self.seen_ids:              # the same session id live twice: keep tile ids unique
            tid += f"@{pid}"
        self.seen_ids.add(tid)
        try:
            mtime = os.path.getmtime(tr) if tr else 0
        except OSError:
            mtime = 0
        ctx, model = self.ctx_of(tr)
        out = [Tile(tid, "main", title, st, pane, lines=lines, project=proj, activity=act, text=name,
                    prompt=self.prompt_of(tr), tx=tx, label=name or proj, mtime=mtime, pid=pid,
                    ctx=ctx, ctx_max=self.hud_window(sid) or context_window(model),
                    path=tr, cwd=_str(s.get("cwd")) or None, sid=sid, model=model or "")]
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
                sst = "busy" if age < SUB_BUSY_AGE else "idle"
                sctx, smodel = self.ctx_of(j)
                wt = _str(meta.get("worktreePath")) or None
                sub_id = "a:" + aid + (f"@{pid}" if "a:" + aid in self.seen_ids else "")
                self.seen_ids.add(sub_id)
                out.append(Tile(sub_id, "sub", title, sst, pane, parent=tid, events=ev, project=proj,
                                activity=sact, text=f"{desc} {typ}", prompt=self.prompt_of(j),
                                parent_label=name or proj, label=desc or typ, model=model, mtime=mt,
                                worktree=wt, ctx=sctx,
                                ctx_max=context_window(smodel or _str(meta.get("pickedEffortModel"))),
                                path=j, cwd=wt or _str(s.get("cwd")) or None))
            except Exception as e:
                out.append(error_tile("a:" + aid, aid, e))
        return out

    def tiles(self, capture=True):
        """All tiles; capture=False skips the tmux screen captures (the tree view needs none)."""
        now = time.time()
        self.seen_ids = set()
        tiles = []
        for sf, s, pid in self.sessions():
            try:
                tiles += self.session_tiles(s, pid, now, capture)
            except Exception as e:            # one odd session file must not kill the dashboard
                tiles.append(error_tile("err:" + sf, os.path.basename(sf), e))
        try:
            procs = self.cli_procs()
        except Exception as e:
            return tiles + [error_tile("err:procs", "codex/agy scan", e)]
        for pid, cli in procs:
            try:
                tiles += (self.codex_tiles if cli == "codex" else self.agy_tiles)(pid, now, capture)
            except Exception as e:            # same for one odd codex / agy process
                tiles.append(error_tile(f"err:{cli}{pid}", f"{cli} {pid}", e))
        return tiles

    # ---- codex / agy (see "other CLIs" above Source)

    def cli_procs(self):
        """[(pid, cli)] of live codex / agy processes; a helper child of a live one is skipped."""
        want = {c for c, d in (("codex", self.codex_dir), ("agy", self.agy_dir)) if d}
        if not want:
            return []
        procs = find_procs(want, self.proc_root)
        out = []
        for pid, cli in sorted(procs.items()):
            f = proc_fields(pid, self.proc_root)
            if f and f[1].isdigit() and procs.get(int(f[1])) == cli:
                continue
            out.append((pid, cli))
        return out

    def proc_pane(self, pid):
        """The process's tmux pane (TMUX_PANE) if it runs on the tmux server aipanel talks to."""
        env = proc_environ(pid, self.proc_root)
        pane, sock = env.get("TMUX_PANE"), env.get("TMUX", "").split(",")[0]
        if not pane or not sock:
            return None
        return pane if os.path.realpath(sock) == os.path.realpath(self.socket) else None

    def cli_main(self, cli, pid, sid, capture):
        """Shared parts of a codex / agy main tile: tile id, cwd, project, pane, screen lines."""
        cwd = proc_cwd(pid, self.proc_root)
        proj = os.path.basename((cwd or "").rstrip("/")) or "?"
        pane = self.proc_pane(pid)
        if not capture:
            lines = ["(screen not captured in tree view)"]
        else:
            lines = self.capture(pane, cli) if pane else ["(no tmux pane on this tmux server)"]
        tid = ("x:" if cli == "codex" else "g:") + (sid or f"pid{pid}")
        if tid in self.seen_ids:
            tid += f"@{pid}"
        self.seen_ids.add(tid)
        return tid, cwd, proj, pane, lines

    def codex_rows(self, sql, args=()):
        db = codex_state_db(self.codex_dir)
        return ro_query(db, sql, args) if db else []

    def codex_rollout(self, thread, row=None):
        """Rollout jsonl of a codex thread: the state db's rollout_path, else a sessions/ glob."""
        p = _str((row or {}).get("rollout_path"))
        if p and os.path.exists(p):
            return p
        p = self.tx_path.get(("codex", thread))
        if p and os.path.exists(p):
            return p
        hits = sorted(glob.glob(os.path.join(self.codex_dir, "sessions", "*", "*", "*",
                                             "rollout-*" + glob.escape(thread) + "*.jsonl")))
        if hits:
            self.tx_path[("codex", thread)] = hits[-1]
            return hits[-1]
        return None

    def codex_tiles(self, pid, now, capture=True):
        locks = held_files(pid, os.path.join(self.codex_dir, "thread-writer-locks"), self.proc_root)
        ids = sorted(os.path.basename(p)[:-len(".lock")] for p in locks if p.endswith(".lock"))
        rows = {}
        if ids:
            q = ",".join("?" * len(ids))
            rows = {r.get("id"): r for r in self.codex_rows(f"select * from threads where id in ({q})", ids)}
        mains = [i for i in ids if not codex_is_sub(rows.get(i))] or ids
        thread = max(mains, key=lambda i: (_num(rows.get(i, {}).get("updated_at")), i)) if mains else None
        row = rows.get(thread) or {}
        tid, cwd, proj, pane, lines = self.cli_main("codex", pid, thread, capture)
        tr = self.codex_rollout(thread, row) if thread else None
        tx, info = self.codex_events(tr)
        try:
            mtime = os.path.getmtime(tr) if tr else 0
        except OSError:
            mtime = 0
        st = codex_status(info, mtime, now)
        act = classify(tx)
        name = _str(row.get("name"))
        dot = (STATUS_COLOR["busy"] + "●" + RESET) if st == "busy" else "○"
        names = " · ".join(([name] if name else []) + [st] + ([] if thread else ["no thread yet"]))
        title = f"{dot} {cli_tag('codex')}{tag(act)}{BOLD}{proj}{RESET} · {names}"
        model = info.get("model") or _str(row.get("model"))
        out = [Tile(tid, "main", title, st, pane, lines=lines, project=proj, activity=act, text=name,
                    prompt=_str(row.get("first_user_message")).strip() or self.codex_prompt(tr),
                    tx=tx, label=name or proj, mtime=mtime, pid=pid,
                    ctx=info.get("ctx"), ctx_max=info.get("ctx_max"), path=tr, cwd=cwd or None,
                    model=model, cli="codex", sid=tid)]   # sid: pins p / stash sends to this tile
        if thread:
            out += self.codex_subs(thread, tid, name or proj, proj, cwd, pane, now)
        return out

    def codex_events(self, path):
        try:
            if path:
                ev = transcript_events(path, parse_codex)
                return ev, _tx_cache[path][2]
        except Exception:
            pass
        return [], {}

    def codex_prompt(self, path):
        try:
            return first_prompt(path, codex_prompt_in) if path else None
        except Exception:
            return None

    def codex_subs(self, thread, parent_tid, parent_label, proj, cwd, pane, now):
        """Subagent tiles: spawned threads (and theirs, a few levels) written in the last SUB_MAX_AGE."""
        out, todo, seen = [], [thread], {thread}
        for _ in range(3):
            if not todo:
                break
            q = ",".join("?" * len(todo))
            kids = [r.get("child_thread_id") for r in self.codex_rows(
                f"select child_thread_id from thread_spawn_edges where parent_thread_id in ({q})", todo)]
            kids = [k for k in kids if isinstance(k, str) and k not in seen]
            seen.update(kids)
            todo = kids
            if not kids:
                break
            q = ",".join("?" * len(kids))
            rows = {r.get("id"): r for r in self.codex_rows(f"select * from threads where id in ({q})", kids)}
            for k in kids:
                try:
                    row = rows.get(k) or {}
                    tr = self.codex_rollout(k, row)
                    mt = os.path.getmtime(tr) if tr else 0
                    if now - mt > SUB_MAX_AGE:
                        continue
                    ev, info = self.codex_events(tr)
                    sact = classify(ev)
                    nick = _str(row.get("agent_nickname")) or _str(row.get("agent_role")) or k[:8]
                    what = _str(row.get("agent_path")) or _str(row.get("title"))
                    model = info.get("model") or _str(row.get("model"), "?")
                    sst = codex_status(info, mt, now)
                    title = f"↳ {tag(sact)}{BOLD}{nick}{RESET} ({model}) · {what} · {ago(now - mt)} ago"
                    sid = "xa:" + k + (f"@{parent_tid}" if "xa:" + k in self.seen_ids else "")
                    self.seen_ids.add(sid)
                    out.append(Tile(sid, "sub", title, sst, pane, parent=parent_tid, events=ev, project=proj,
                                    activity=sact, text=f"{nick} {what}",
                                    prompt=_str(row.get("first_user_message")).strip() or self.codex_prompt(tr),
                                    parent_label=parent_label, label=nick, model=model, mtime=mt,
                                    ctx=info.get("ctx"), ctx_max=info.get("ctx_max"), path=tr,
                                    cwd=_str(row.get("cwd")) or cwd, cli="codex"))
                except Exception as e:
                    out.append(error_tile("xa:" + k, k, e))
        return out

    def agy_summaries(self, sql, args=()):
        return ro_query(os.path.join(self.agy_dir, "conversation_summaries.db"), sql, args)

    def agy_db(self, conv):
        return os.path.join(self.agy_dir, "conversations", f"{conv}.db")

    def agy_events(self, db):
        try:
            if db and os.path.exists(db):
                return agy_transcript(db)
        except Exception:
            pass
        return [], {}

    def agy_prompt_of(self, db):
        try:
            return agy_first_prompt(db) if db and os.path.exists(db) else None
        except Exception:
            return None

    def agy_tiles(self, pid, now, capture=True):
        locks = held_files(pid, os.path.join(self.agy_dir, "presence"), self.proc_root)
        convs = sorted(os.path.basename(p)[:-len(".lock")] for p in locks if p.endswith(".lock"))
        if len(convs) > 1:                    # prefer a top-level conversation over a subagent's
            q = ",".join("?" * len(convs))
            subs = {r.get("conversation_id") for r in self.agy_summaries(
                f"select conversation_id from conversation_summaries where conversation_id in ({q})"
                " and parent_conversation_id != ''", convs)}
            convs = [c for c in convs if c not in subs] or convs
        conv = max(convs, key=lambda c: (agy_mtime(self.agy_db(c)), c)) if convs else None
        tid, cwd, proj, pane, lines = self.cli_main("agy", pid, conv, capture)
        db = self.agy_db(conv) if conv else None
        summ, mtime = {}, 0
        tx, info = self.agy_events(db)
        if db and os.path.exists(db):
            mtime = agy_mtime(db)
            summ = next(iter(self.agy_summaries("select * from conversation_summaries where conversation_id = ?",
                                                (conv,))), {})
        steps = info.get("steps", [])
        n = (_num(steps[0].get("idx")) + 1) if steps else 0
        st = "busy" if agy_busy(steps, summ, mtime, now) else "idle"
        act = classify(tx)
        name = _str(summ.get("title"))
        dot = (STATUS_COLOR["busy"] + "●" + RESET) if st == "busy" else "○"
        names = " · ".join(([name] if name else []) + ([f"{n} steps"] if n else []) + [st]
                           + ([] if conv else ["no conversation yet"]))
        title = f"{dot} {cli_tag('agy')}{tag(act)}{BOLD}{proj}{RESET} · {names}"
        model = info.get("model", "")
        out = [Tile(tid, "main", title, st, pane, lines=lines, project=proj, activity=act, text=name, tx=tx,
                    prompt=self.agy_prompt_of(db) or agy_prompt(self.agy_dir, conv) or name or None,
                    label=name or proj, mtime=mtime, pid=pid, ctx=info.get("ctx"),
                    ctx_max=info.get("ctx_max") or (context_window(model) if info.get("ctx") else None),
                    path=db, cwd=cwd or None, model=model, cli="agy", sid=tid)]
        out[0].queue_mode = agy_queue_mode(pid, self.agy_dir, self.proc_root)
        if conv:
            out += self.agy_subs(conv, tid, name or proj, proj, cwd, pane, now)
        return out

    def agy_subs(self, conv, parent_tid, parent_label, proj, cwd, pane, now):
        """Subagent tiles: conversations whose summary names this one as parent (and theirs, a few
        levels), written in the last SUB_MAX_AGE."""
        out, todo, seen = [], [conv], {conv}
        for _ in range(3):
            if not todo:
                break
            q = ",".join("?" * len(todo))
            rows = [r for r in self.agy_summaries(
                f"select * from conversation_summaries where parent_conversation_id in ({q})"
                " order by last_modified_time", todo)
                if isinstance(r.get("conversation_id"), str) and r["conversation_id"] not in seen]
            todo = [r["conversation_id"] for r in rows]
            seen.update(todo)
            for r in rows:
                k = r["conversation_id"]
                try:
                    db = self.agy_db(k)
                    mt = agy_mtime(db) if os.path.exists(db) else 0
                    if now - mt > SUB_MAX_AGE:
                        continue
                    ev, info = self.agy_events(db)
                    sact = classify(ev)
                    nick = _str(r.get("agent_name")) or k[:8]
                    prompt = self.agy_prompt_of(db)
                    what = _str(r.get("title")) or first_line(prompt or "")
                    model = info.get("model") or "?"
                    sst = "busy" if agy_busy(info.get("steps", []), r, mt, now) else "idle"
                    title = f"↳ {tag(sact)}{BOLD}{nick}{RESET} ({model}) · {what} · {ago(now - mt)} ago"
                    sid = "ga:" + k + (f"@{parent_tid}" if "ga:" + k in self.seen_ids else "")
                    self.seen_ids.add(sid)
                    out.append(Tile(sid, "sub", title, sst, pane, parent=parent_tid, events=ev, project=proj,
                                    activity=sact, text=f"{nick} {what}", prompt=prompt,
                                    parent_label=parent_label, label=nick, model=model, mtime=mt,
                                    ctx=info.get("ctx"), path=db, cwd=cwd, cli="agy",
                                    ctx_max=info.get("ctx_max") or (context_window(model) if info.get("ctx") else None)))
                except Exception as e:
                    out.append(error_tile("ga:" + k, k, e))
        return out

# ---------------------------------------------------------------- load: CPU, GPU, context


def context_window(model):
    m = (model or "").lower()
    for prefix, n in CONTEXT_WINDOW:
        if m.startswith(prefix):
            return n
    return CONTEXT_DEFAULT


def load_color(pct):
    for limit, col in LOAD_COLORS:
        if limit is None or pct < limit:
            return f"\x1b[38;5;{col}m"


def bar(frac):
    """One vertical bar for a 0..1 fraction (clipped)."""
    return SPARK[max(0, min(len(SPARK) - 1, int(max(0.0, frac) * len(SPARK))))]


def spark(values):
    """Colored sparkline of percentages (0..100)."""
    return "".join(load_color(v) + bar(v / 100) + RESET for v in values)


def human(n):
    if n is None:
        return "?"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.3g}M".replace(".0M", "M")
    if n >= 1000:
        return f"{round(n / 1000)}k"
    return str(n)


class ProcSampler:
    """Per-tick snapshot of /proc: parent map and CPU jiffies; % = Δjiffies / (Δt · CLK_TCK) · 100."""

    def __init__(self, root="/proc", clk=None, clock=time.monotonic):
        self.root, self.clock = root, clock
        self.clk = clk or os.sysconf("SC_CLK_TCK")
        self.prev, self.prev_t, self.prev_stat = {}, None, None
        self.cur, self.delta, self.dt = {}, {}, 0.0
        self.children = {}
        self.total = None                     # whole machine, 0..100
        self.hist = collections.deque(maxlen=8)
        self._cwd = {}

    def _stat(self, pid):
        with open(os.path.join(self.root, pid, "stat"), "rb") as f:
            data = f.read().decode("ascii", "replace")
        rest = data[data.rindex(")") + 2:].split()
        return int(rest[1]), int(rest[11]) + int(rest[12]), rest[19]    # ppid, utime+stime, starttime

    def sample(self):
        now = self.clock()
        cur, children = {}, {}
        try:
            names = os.listdir(self.root)
        except OSError:
            names = []
        for name in names:
            if not name.isdigit():
                continue
            try:
                ppid, jif, start = self._stat(name)
            except Exception:
                continue                      # gone, or unreadable
            pid = int(name)
            cur[pid] = (ppid, jif, start)
            children.setdefault(ppid, []).append(pid)
        self.delta = {}
        if self.prev_t is not None:
            for pid, (ppid, jif, start) in cur.items():
                old = self.prev.get(pid)
                if old and old[2] == start:   # same process (pid not reused)
                    self.delta[pid] = max(0, jif - old[1])
            self.dt = max(1e-6, now - self.prev_t)
        stat = self._machine()
        if stat and self.prev_stat:
            busy = stat[0] - self.prev_stat[0]
            tot = stat[1] - self.prev_stat[1]
            if tot > 0:
                self.total = max(0.0, min(100.0, 100.0 * busy / tot))
                self.hist.append(self.total)
        self.prev, self.prev_t, self.prev_stat = cur, now, stat or self.prev_stat
        self.cur, self.children, self._cwd = cur, children, {}

    def _machine(self):
        try:
            with open(os.path.join(self.root, "stat")) as f:
                v = [int(x) for x in f.readline().split()[1:]]
            idle = v[3] + (v[4] if len(v) > 4 else 0)
            tot = sum(v[:8])
            return tot - idle, tot
        except Exception:
            return None

    def tree(self, pid):
        """pid and all its descendants."""
        out, todo = set(), [pid]
        while todo:
            p = todo.pop()
            if p in out:
                continue
            out.add(p)
            todo += self.children.get(p, [])
        return out

    def cwd(self, pid):
        if pid not in self._cwd:
            try:
                self._cwd[pid] = os.readlink(os.path.join(self.root, str(pid), "cwd"))
            except OSError:
                self._cwd[pid] = None
        return self._cwd[pid]

    def pct(self, pids):
        """CPU % of one core used by pids since the previous sample (None before two samples)."""
        if self.prev_t is None or not self.dt or not self.delta and not self.prev:
            return None
        return 100.0 * sum(self.delta.get(p, 0) for p in pids) / (self.dt * self.clk)


def parse_gpu(text):
    """nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total ... -> (util %, MiB, MiB)."""
    for line in (text or "").splitlines():
        parts = [p.strip() for p in line.split(",")]
        try:
            return float(parts[0]), float(parts[1]), float(parts[2])
        except (ValueError, IndexError):
            continue
    return None


def parse_apps(text):
    """--query-compute-apps=pid,used_memory -> {pid: MiB}."""
    out = {}
    for line in (text or "").splitlines():
        parts = [p.strip() for p in line.split(",")]
        try:
            out[int(parts[0])] = out.get(int(parts[0]), 0.0) + float(parts[1])
        except (ValueError, IndexError):
            continue
    return out


def parse_pmon(text):
    """nvidia-smi pmon -c 1 -s u -> {pid: sm %} ('-' counts as 0)."""
    out = {}
    for line in (text or "").splitlines():
        if line.lstrip().startswith("#"):
            continue
        parts = line.split()
        try:
            pid = int(parts[1])
            sm = 0.0 if parts[3] == "-" else float(parts[3])
        except (ValueError, IndexError):
            continue
        out[pid] = out.get(pid, 0.0) + sm
    return out


class GpuSampler:
    """nvidia-smi every GPU_EVERY s in a daemon thread (never blocks the UI). .data is
    {"util", "used", "total", "procs": {pid: (sm %, MiB)}} or None (no GPU / nvidia-smi failed)."""

    def __init__(self, cmd="nvidia-smi", every=GPU_EVERY, timeout=GPU_TIMEOUT):
        self.cmd, self.every, self.timeout = cmd, every, timeout
        self.data, self.hist, self.dead = None, collections.deque(maxlen=8), False
        self.thread = None

    def _run(self, args):
        p = subprocess.run([self.cmd] + args, capture_output=True, text=True, timeout=self.timeout)
        return p.stdout if p.returncode == 0 else ""

    def poll(self):
        try:
            g = parse_gpu(self._run(["--query-gpu=utilization.gpu,memory.used,memory.total",
                                     "--format=csv,noheader,nounits"]))
            if not g:
                self.data = None
                return
            mem = parse_apps(self._run(["--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"]))
            sm = parse_pmon(self._run(["pmon", "-c", "1", "-s", "u"]))
            procs = {pid: (sm.get(pid, 0.0), mem.get(pid, 0.0)) for pid in set(mem) | set(sm)}
            self.data = {"util": g[0], "used": g[1], "total": g[2], "procs": procs}
            self.hist.append(g[0])
        except FileNotFoundError:
            self.dead, self.data = True, None # no nvidia-smi: stop trying, no error spam
        except Exception:
            self.data = None

    def start(self):
        def loop():
            while not self.dead:
                self.poll()
                time.sleep(self.every)
        self.thread = threading.Thread(target=loop, name="aipanel-gpu", daemon=True)
        self.thread.start()


class Metrics:
    """Attach cpu / gpu numbers to tiles: a main session owns its claude pid and all descendants,
    except processes whose cwd is inside one of its subagents' worktrees (those belong to that
    subagent). Other subagents run inside the parent process: their CPU is not measurable."""

    def __init__(self, proc=None, gpu=None):
        self.proc = proc or ProcSampler()
        self.gpu = gpu

    def update(self, tiles):
        t0 = time.perf_counter()
        self.proc.sample()
        gd = self.gpu.data if self.gpu else None
        subs = {}
        for t in tiles:
            if t.kind == "sub" and t.worktree:
                subs.setdefault(t.parent, []).append(t)
        mains = {t.id: t for t in tiles if t.kind == "main"}
        for t in tiles:
            t.cpu, t.gpu = None, None
        for tid, m in mains.items():
            if not isinstance(m.pid, int):
                continue
            pids = self.proc.tree(m.pid)
            for sub in subs.get(tid, []):
                root = sub.worktree.rstrip("/") + "/"
                mine = set()
                for p in pids - {m.pid}:
                    c = self.proc.cwd(p)
                    if c and (c + "/").startswith(root):
                        mine |= self.proc.tree(p)
                mine &= pids
                pids = pids - mine
                sub.cpu, sub.gpu = self.proc.pct(mine), gpu_of(gd, mine)
            m.cpu, m.gpu = self.proc.pct(pids), gpu_of(gd, pids)
        self.cost = time.perf_counter() - t0
        return self.cost


def gpu_of(gd, pids):
    if not gd:
        return None
    sm = sum(gd["procs"][p][0] for p in pids if p in gd["procs"])
    mem = sum(gd["procs"][p][1] for p in pids if p in gd["procs"])
    return sm, mem


def agent_bars(t):
    """cpu · gpu · ctx as three tiny colored bars ('·' dim: not measurable, '─' dim: no GPU data)."""
    out = []
    if t.cpu is None:
        out.append(GRAY + "·" + RESET)
    else:
        out.append(load_color(t.cpu) + bar(t.cpu / 100) + RESET)
    if t.gpu is None:
        out.append(GRAY + "─" + RESET)
    else:
        out.append(load_color(t.gpu[0]) + bar(t.gpu[0] / 100) + RESET)
    if t.ctx and t.ctx_max:
        pct = 100 * t.ctx / t.ctx_max
        out.append(load_color(pct) + bar(pct / 100) + RESET)
    else:
        out.append(GRAY + "·" + RESET)
    return " ".join(out)


def meter(pct, n=5):
    k = max(0, min(n, round(pct / 100 * n)))
    return load_color(pct) + "▰" * k + RESET + GRAY + "▱" * (n - k) + RESET


def gauge_parts(t):
    """[(label, meter or "", value text)] for cpu, gpu, ctx."""
    if t.cpu is None:
        cpu = ("cpu", "", GRAY + "·" + RESET)
    else:
        cpu = ("cpu", meter(min(t.cpu, 100)), load_color(t.cpu) + f"{t.cpu:.0f}%" + RESET)
    if t.gpu is None:
        gpu = ("gpu", "", GRAY + "─" + RESET)
    else:
        mem = f" {t.gpu[1] / 1024:.1f}G" if t.gpu[1] else ""
        gpu = ("gpu", meter(t.gpu[0]), load_color(t.gpu[0]) + f"{t.gpu[0]:.0f}%{mem}" + RESET)
    if t.ctx and t.ctx_max:
        pct = 100 * t.ctx / t.ctx_max
        ctx = ("ctx", meter(pct), load_color(pct) + f"{human(t.ctx)}/{human(t.ctx_max)}" + RESET)
    else:
        ctx = ("ctx", "", GRAY + "·" + RESET)
    return [cpu, gpu, ctx]


def tile_gauges(t, room):
    """Bottom-border gauges that fit in room cells: meters + labels, then labels only, then values
    only, else nothing."""
    parts = gauge_parts(t)
    short = [(lb, m, v.split("/")[0] + RESET if lb == "ctx" and "/" in v else v) for lb, m, v in parts]
    candidates = [
        " ── ".join(f"{lb} {m} {v}" if m else f"{lb} {v}" for lb, m, v in parts),
        " ── ".join(f"{lb} {v}" for lb, m, v in parts),
        " ".join(f"{lb} {v}" for lb, m, v in short),     # labels kept, ctx without its window
        " ".join(v for lb, m, v in short),
    ]
    for s in candidates:
        if dwidth(s) <= room:
            return s
    return ""


def rule(segs, W, right=""):
    """'── seg ── seg ─────── right': an open rule in the card-border grey, no background,
    exactly W cells. Returns None if the segments don't fit."""
    sep = RESET + RULE_C + " ── " + RESET
    body = RULE_C + "── " + RESET + sep.join(segs) + RESET + RULE_C + " " if segs else RULE_C
    tail = (" " + right + RESET) if right else ""
    fill = W - dwidth(body) - dwidth(tail)
    if fill < (1 if segs else 0):
        return None
    return body + RULE_C + "─" * fill + RESET + tail


def fit_rule(variants, W, right=""):
    """First variant (a list of segments) that fits, then segments dropped from the right."""
    for segs in variants:
        r = rule(segs, W, right)
        if r is not None:
            return r
    segs = list(variants[-1]) if variants else []
    while segs:
        segs.pop()
        r = rule(segs, W, right)
        if r is not None:
            return r
    return fit(RULE_C + "─" * W + RESET, W)


def ago_short(sec):
    sec = max(0, int(sec))
    d, h, m = sec // 86400, sec % 86400 // 3600, sec % 3600 // 60
    return f"{d}d {h}h" if d else f"{h}h" if h else f"{m}m"


def parse_time(v):
    """Epoch seconds from an ISO string or a number (seconds, or milliseconds if huge)."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v / 1000 if v > 1e11 else float(v)
    if isinstance(v, str):
        try:
            return datetime.datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


class Usage:
    """Weekly Claude usage, read-only from files (never an API, never credentials):
    1. the statusline plugin's cache <claude>/plugins/oh-my-claudecode/.usage-cache-anthropic.json;
    2. else the newest <claude>/hud/cache/stdin.<session>.json with rate_limits.seven_day
       (Claude Code's own statusline input), which may also carry rate_limits.five_hour.
    Re-read at most every USAGE_EVERY s. .get() -> dict or None."""

    def __init__(self, claude_dir, clock=time.time):
        self.dir, self.clock = claude_dir, clock
        self.at, self.value = None, None

    def get(self):
        now = self.clock()
        if self.at is None or now - self.at >= USAGE_EVERY:
            self.at = now
            try:
                self.value = self.read_plugin(now) or self.read_hud(now)
            except Exception:
                self.value = None
        return self.value

    def read_plugin(self, now):
        try:
            with open(os.path.join(self.dir, *USAGE_FILE)) as f:
                d = json.load(f)
        except (OSError, ValueError):
            return None
        data = d.get("data") if isinstance(d, dict) else None
        pct = data.get("weeklyPercent") if isinstance(data, dict) else None
        if not isinstance(pct, (int, float)) or isinstance(pct, bool):
            return None
        buckets = []
        for bk in data.get("scopedWeeklyBuckets") or []:
            if isinstance(bk, dict) and isinstance(bk.get("percent"), (int, float)):
                buckets.append(((_str(bk.get("label")) or _str(bk.get("id")) or "?").lower(), bk["percent"]))
        ts = parse_time(d.get("timestamp"))
        age = now - ts if ts else None
        stale = bool(d.get("error")) or age is None or age > USAGE_STALE
        return {"pct": float(pct), "buckets": buckets, "resets": parse_time(data.get("weeklyResetsAt")),
                "five": None, "age": age, "stale": stale}

    def read_hud(self, now):
        files = glob.glob(os.path.join(self.dir, "hud", "cache", "stdin.*.json"))
        for p in sorted(files, key=lambda p: os.path.getmtime(p) if os.path.exists(p) else 0, reverse=True):
            try:
                with open(p) as f:
                    rl = json.load(f).get("rate_limits")
                week = rl.get("seven_day") if isinstance(rl, dict) else None
                pct = week.get("used_percentage") if isinstance(week, dict) else None
                if not isinstance(pct, (int, float)) or isinstance(pct, bool):
                    continue
                five = rl.get("five_hour") if isinstance(rl.get("five_hour"), dict) else {}
                fp = five.get("used_percentage")
                age = now - os.path.getmtime(p)
                return {"pct": float(pct), "buckets": [], "resets": parse_time(week.get("resets_at")),
                        "five": float(fp) if isinstance(fp, (int, float)) and not isinstance(fp, bool) else None,
                        "age": age, "stale": age > USAGE_STALE}
            except Exception:
                continue
        return None


def week_segment(u, now, buckets=True, reset=True):
    if not u:
        return None
    if u["stale"]:
        age = f" · {ago_short(u['age'])} old" if u.get("age") is not None else " · stale"
        return GRAY + f"week {u['pct']:.0f}%" + age + RESET
    m = load_color(u["pct"])
    k = max(0, min(8, round(u["pct"] / 100 * 8)))
    s = LABEL_C + "week " + RESET + m + "▰" * k + RESET + GRAY + "▱" * (8 - k) + RESET + " " + m + f"{u['pct']:.0f}%" + RESET
    if u.get("five") is not None:
        s += SECOND_C + " · 5h " + RESET + load_color(u["five"]) + f"{u['five']:.0f}%" + RESET
    if buckets:
        for name, pct in u["buckets"]:
            s += SECOND_C + f" · {name} " + RESET + load_color(pct) + f"{pct:.0f}%" + RESET
    if reset and u.get("resets"):
        s += SECOND_C + f" · resets {ago_short(u['resets'] - now)}" + RESET
    return s


def machine_strip(proc, gpu, tiles, W, usage=None, now=None):
    """Top bar: ── CPU ▂▄▆ 38% ── GPU ▁▂ 20% 0.1/6 GB ── 10 agents · ctx 2.3M ── week ▰▰▱ 71% · … ──
    When narrow, drops: bucket list, reset time, GPU memory, sparklines, then segments from the right."""
    now = now if now is not None else time.time()
    gd = gpu.data if gpu else None
    ctx = sum(t.ctx or 0 for t in tiles)
    agents = LABEL_C + f"{len(tiles)} agent{'s' if len(tiles) != 1 else ''} · ctx " + RESET + BOLD + human(ctx) + RESET

    def segs(level):
        sp = level < 4
        if proc.total is None:
            cpu = LABEL_C + "CPU " + RESET + GRAY + "·" + RESET
        else:
            cpu = (LABEL_C + "CPU " + RESET + (spark(proc.hist) + " " if sp else "")
                   + load_color(proc.total) + f"{proc.total:.0f}%" + RESET)
        if gd:
            g = (LABEL_C + "GPU " + RESET + (spark(gpu.hist) + " " if sp else "")
                 + load_color(gd["util"]) + f"{gd['util']:.0f}%" + RESET
                 + (SECOND_C + f" {gd['used'] / 1024:.1f}/{gd['total'] / 1024:.0f} GB" + RESET if level < 3 else ""))
        else:
            g = LABEL_C + "GPU " + RESET + GRAY + "─" + RESET
        out = [cpu, g, agents]
        w = week_segment(usage.get() if usage else None, now, buckets=level < 1, reset=level < 2)
        if w:
            out.append(w)
        return out
    return fit_rule([segs(level) for level in range(5)], W)


def detail_line(t, W):
    """── ▸ name ── cpu 83% ── gpu 31% 1.2 GB ── ctx 12k/1M ──── for the selected agent."""
    if t is None:
        return " " * W
    cpu = LABEL_C + "cpu " + RESET + (GRAY + "·" if t.cpu is None else load_color(t.cpu) + f"{t.cpu:.0f}%") + RESET
    if t.gpu is None:
        gpu = LABEL_C + "gpu " + RESET + GRAY + "─" + RESET
    else:
        gpu = (LABEL_C + "gpu " + RESET + load_color(t.gpu[0]) + f"{t.gpu[0]:.0f}%" + RESET
               + (SECOND_C + f" {t.gpu[1] / 1024:.1f} GB" + RESET if t.gpu[1] else ""))
    if t.ctx:
        pct = 100 * t.ctx / t.ctx_max if t.ctx_max else 0
        ctx = LABEL_C + "ctx " + RESET + load_color(pct) + human(t.ctx) + RESET + SECOND_C + f"/{human(t.ctx_max)}" + RESET
    else:
        ctx = LABEL_C + "ctx " + RESET + GRAY + "·" + RESET
    name = "▸ " + BOLD + (t.label or t.project or "?") + RESET
    return fit_rule([[name, cpu, gpu, ctx]], W)


# ---------------------------------------------------------------- files view (m)


def text_lines(s):
    return s.splitlines() if isinstance(s, str) else []


def line_delta(old, new):
    """(+lines, -lines) between two texts, like diff (common lines don't count)."""
    a, b = text_lines(old), text_lines(new)
    plus = minus = 0
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op != "equal":
            minus += i2 - i1
            plus += j2 - j1
    return plus, minus


class TranscriptFiles:
    """Files an agent touched, from its WHOLE transcript, read incrementally: each call parses
    only the bytes appended since the last one (complete lines only)."""

    def __init__(self):
        self.offset = 0
        self.edits = {}       # raw path -> number of edit tool calls
        self.delta = {}       # raw path -> [+lines, -lines] from the tool inputs
        self.reads = {}       # raw path -> True (insertion order)
        self.backups = {}     # abs path -> (version, backupFileName or None): earliest file-history entry

    def feed(self, path):
        size = os.path.getsize(path)
        if size < self.offset:                # truncated or replaced: start over
            self.__init__()
        if size == self.offset:
            return self
        with open(path, "rb") as f:
            f.seek(self.offset)
            data = f.read(size - self.offset)
        end = data.rfind(b"\n") + 1           # complete lines only
        self.offset += end
        for line in data[:end].split(b"\n"):
            if b"tool_use" in line or b"file-history" in line:
                try:
                    self.record(json.loads(line))
                except Exception:
                    continue
        return self

    def record(self, e):
        if not isinstance(e, dict):
            return
        typ = e.get("type")
        if typ == "file-history-snapshot":
            snap = e.get("snapshot")
            tracked = snap.get("trackedFileBackups") if isinstance(snap, dict) else None
            for k, v in (tracked.items() if isinstance(tracked, dict) else ()):
                self.backup(k, v)
        elif typ == "file-history-delta":
            self.backup(e.get("trackingPath"), e.get("backup"))
        elif typ == "assistant":
            msg = e.get("message")
            c = msg.get("content") if isinstance(msg, dict) else None
            for b in (c if isinstance(c, list) else ()):
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    self.tool(_str(b.get("name")), b.get("input"))

    def backup(self, key, v):
        if not isinstance(key, str) or not key or not isinstance(v, dict):
            return
        parent = _str(v.get("realParentDir"))
        absp = key if os.path.isabs(key) else os.path.join(parent, os.path.basename(key)) if parent else key
        ver = v.get("version")
        if not isinstance(ver, int) or isinstance(ver, bool):
            return
        name = v.get("backupFileName") if isinstance(v.get("backupFileName"), str) else None
        old = self.backups.get(absp)
        if old is None or ver < old[0]:
            self.backups[absp] = (ver, name)

    def tool(self, name, inp):
        if not isinstance(inp, dict):
            return
        fp = _str(inp.get("file_path")) or _str(inp.get("notebook_path"))
        if not fp:
            return
        if name in FILE_EDIT_TOOLS:
            self.edits[fp] = self.edits.get(fp, 0) + 1
            d = self.delta.setdefault(fp, [0, 0])
            if name == "Edit":
                p, m = line_delta(inp.get("old_string"), inp.get("new_string"))
            elif name == "MultiEdit":
                p = m = 0
                for ed in (inp.get("edits") if isinstance(inp.get("edits"), list) else ()):
                    if isinstance(ed, dict):
                        a, b = line_delta(ed.get("old_string"), ed.get("new_string"))
                        p, m = p + a, m + b
            elif name == "Write":
                p, m = len(text_lines(inp.get("content"))), 0
            else:
                p, m = len(text_lines(inp.get("new_source"))), 0
            d[0] += p
            d[1] += m
        elif name in FILE_READ_TOOLS:
            self.reads[fp] = True


def parse_numstat(text):
    """git diff --numstat -z -> {path: (+, -)}; binary files give (None, None)."""
    out = {}
    for rec in (text or "").split("\0"):
        parts = rec.split("\t", 2)
        if len(parts) != 3 or not parts[2]:
            continue
        a, b, path = parts
        if a == "-" and b == "-":
            out[path] = (None, None)
        elif a.isdigit() and b.isdigit():
            out[path] = (int(a), int(b))
    return out


def count_lines(path, cap=5_000_000):
    try:
        with open(path, "rb") as f:
            data = f.read(cap)
        return data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)
    except OSError:
        return 0


class GitIndex:
    """Read-only git queries for the files view (rev-parse, diff --numstat, ls-files), with a
    short TTL cache. GIT_OPTIONAL_LOCKS=0 keeps git from refreshing the index file."""

    def __init__(self, ttl=GIT_TTL, git="git"):
        self.ttl, self.git = ttl, git
        self.roots, self.cache = {}, {}
        self.env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")

    def run(self, root, args, ok=(0,)):
        p = subprocess.run([self.git, "-C", root] + args, capture_output=True, text=True, timeout=5,
                           env=self.env, errors="replace")
        return p.stdout if p.returncode in ok else None

    def root(self, d):
        """Top of the git repo containing directory d (walking up to an existing dir), or None."""
        while d and not os.path.isdir(d):
            d = os.path.dirname(d)
        if not d:
            return None
        if d not in self.roots:
            try:
                out = self.run(d, ["rev-parse", "--show-toplevel"])
            except Exception:
                out = None
            self.roots[d] = out.strip() if out else None
        return self.roots[d]

    def info(self, paths):
        """{abs path: (state, +, -)}: state is diff | new | binary | committed | ignored | nogit."""
        groups, out = {}, {}
        for pth in paths:
            r = self.root(os.path.dirname(pth))
            if r and (pth + "/").startswith(r.rstrip("/") + "/"):
                groups.setdefault(r, []).append(pth)
            else:
                out[pth] = ("nogit", None, None)
        for r, ps in groups.items():
            out.update(self.repo_info(r, sorted(ps)))
        return out

    def repo_info(self, root, paths):
        key = (root, tuple(paths))
        hit = self.cache.get(key)
        if hit and time.monotonic() - hit[0] < self.ttl:
            return hit[1]
        rel = {os.path.relpath(p, root): p for p in paths}
        res = {}
        try:
            num = parse_numstat(self.run(root, ["-c", "core.quotePath=false", "diff", "--numstat", "-z",
                                                "HEAD", "--"] + list(rel)) or "")
            tracked = set(filter(None, (self.run(root, ["ls-files", "-z", "--"] + list(rel)) or "").split("\0")))
            untracked = set(filter(None, (self.run(root, ["ls-files", "-z", "--others", "--exclude-standard",
                                                          "--"] + list(rel)) or "").split("\0")))
        except Exception:
            num, tracked, untracked = {}, set(), set()
        for r, pth in rel.items():
            if r in num:
                a, b = num[r]
                res[pth] = ("binary", None, None) if a is None else ("diff", a, b)
            elif r in untracked:
                res[pth] = ("new", count_lines(pth), 0)
            elif r in tracked:
                res[pth] = ("committed", None, None)
            elif not os.path.exists(pth):
                res[pth] = ("gone", None, None)   # deleted, never committed
            else:
                res[pth] = ("ignored", None, None)
        self.cache[key] = (time.monotonic(), res)
        return res

    def diff_text(self, pth, state):
        root = self.root(os.path.dirname(pth))
        if not root:
            return None
        rel = os.path.relpath(pth, root)
        if state == "new":                    # untracked: a diff against nothing (exit status 1)
            return self.run(root, ["--no-pager", "diff", "--no-color", "--no-index", "--", "/dev/null", rel],
                            ok=(0, 1))
        return self.run(root, ["--no-pager", "diff", "--no-color", "HEAD", "--", rel])


class FileIndex:
    """Builds the files-view model of an agent: transcript scan + git + backup diffs (cached)."""

    def __init__(self, claude_dir, git=None):
        self.dir = claude_dir
        self.git = git or GitIndex()
        self.scans, self.backup_cache = {}, {}

    def scan(self, path):
        sc = self.scans.setdefault(path, TranscriptFiles())
        try:
            sc.feed(path)
        except OSError:
            pass
        return sc

    def backup_path(self, sid, name):
        return os.path.join(self.dir, "file-history", sid, name) if sid and name else None

    def agent_delta(self, t, sc, absp, raw_delta):
        """The agent's own change: earliest file-history backup vs now (main sessions), else
        the Edit/Write line deltas from the transcript."""
        b = sc.backups.get(absp)
        if t.kind == "main" and b is not None:
            bp = self.backup_path(t.sid, b[1])
            if b[1] is None or (bp and os.path.exists(bp)):
                try:
                    st = os.stat(absp)
                    key = (bp, absp, st.st_mtime_ns, st.st_size)
                except OSError:
                    key = (bp, absp, None, None)
                if key not in self.backup_cache:
                    self.backup_cache[key] = backup_delta(bp, absp)
                return self.backup_cache[key]
        return tuple(raw_delta) if raw_delta else None

    def model(self, t):
        sc = self.scan(t.path) if t.path else TranscriptFiles()
        base = t.cwd or os.path.expanduser("~")

        def absolute(p):
            return os.path.normpath(p if os.path.isabs(p) else os.path.join(base, p))
        edits, delta = {}, {}
        for p, n in sc.edits.items():
            a = absolute(p)
            edits[a] = edits.get(a, 0) + n
            d = delta.setdefault(a, [0, 0])
            d[0] += sc.delta.get(p, [0, 0])[0]
            d[1] += sc.delta.get(p, [0, 0])[1]
        reads = [a for a in dict.fromkeys(absolute(p) for p in sc.reads) if a not in edits]
        info = self.git.info(list(edits))
        root = self.git.root(base) or base
        files = []
        for a, n in edits.items():
            state, plus, minus = info.get(a, ("nogit", None, None))
            files.append({"path": a, "rel": display_path(a, root), "edits": n, "state": state,
                          "plus": plus, "minus": minus, "agent": self.agent_delta(t, sc, a, delta.get(a)),
                          "missing": not os.path.exists(a)})
        return {"files": files, "reads": [{"path": a, "rel": display_path(a, root),
                                           "missing": not os.path.exists(a)} for a in reads],
                "root": root}

    def diff_text(self, t, f):
        """Plain unified diff for the user's git pager (delta, less…): git diff, or the agent's own
        diff from its first backup."""
        if f["state"] in ("diff", "new", "binary"):
            txt = self.git.diff_text(f["path"], f["state"])
            if txt:
                return txt
        sc = self.scans.get(t.path)
        b = sc.backups.get(f["path"]) if sc else None
        if t.kind == "main" and b is not None:
            bp = self.backup_path(t.sid, b[1])
            old = read_text(bp) if bp else ""
            new = read_text(f["path"])
            name = os.path.basename(f["path"])
            out = list(difflib.unified_diff(old.splitlines(), new.splitlines(),
                                            f"a/{name} (before the agent's first edit)", f"b/{name}",
                                            lineterm=""))
            return "\n".join(out) + "\n" if out else "(no change since the agent's first backup)\n"
        return None


def read_text(p):
    try:
        with open(p, errors="replace") as f:
            return f.read()
    except (OSError, TypeError):
        return ""


def backup_delta(backup, current):
    """(+, -) from a file-history backup (None: the file did not exist) to the current file."""
    return line_delta(read_text(backup) if backup else "", read_text(current))


def display_path(p, root):
    root = (root or "").rstrip("/")
    if root and (p + "/").startswith(root + "/"):
        return os.path.relpath(p, root)
    home = os.path.expanduser("~")
    if (p + "/").startswith(home + "/"):
        return "~/" + os.path.relpath(p, home)
    return p


ADD = "\x1b[38;5;114m"      # files view: added lines (the activity palette's green)
DEL = "\x1b[38;5;203m"      # files view: removed lines (the error red)
FILE_CARD_MIN_INNER = 60       # file cards: narrower than project cards, still room for all columns


def stat_bar(plus, minus, biggest, width=STAT_BAR):
    """git --stat-like bar: green + then red −, scaled so `biggest` fills `width` cells."""
    plus, minus = plus or 0, minus or 0
    if biggest <= 0 or plus + minus <= 0 or width <= 0:
        return ""
    eighths = max(1, round((plus + minus) / biggest * width * 8))
    pe = round(eighths * plus / (plus + minus))
    me = eighths - pe

    def blocks(n, col):
        if n <= 0:
            return ""
        full, part = divmod(n, 8)
        return col + "█" * full + ("▏▎▍▌▋▊▉"[part - 1] if part else "") + RESET
    return blocks(pe, ADD) + blocks(me, DEL)


def plusminus(plus, minus):
    bits = []
    if plus:
        bits.append(f"{ADD}+{plus}{RESET}")
    if minus:
        bits.append(f"{DEL}−{minus}{RESET}")
    return " ".join(bits) or GRAY + "±0" + RESET


def git_cell(f):
    st = f["state"]
    if st in ("diff", "new"):
        return plusminus(f["plus"], f["minus"])
    if st == "binary":
        return "binary"
    if st in ("committed", "ignored", "gone"):
        return GRAY + ("deleted" if st == "gone" else st) + RESET
    return GRAY + "no git" + RESET


def edit_trail(n, cap=TRAIL_LEN):
    """Edit count as ✎ glyphs (right-aligned in a trail-wide column), or ✎×n past the cap."""
    col = acolor("editing")
    s = " ".join([col + "✎" + RESET] * n) if n <= cap else col + f"✎×{n}" + RESET
    return " " * max(0, 2 * cap - 1 - dwidth(s)) + s


def file_glyph(f):
    if f["missing"]:
        return GRAY + "✎" + RESET
    return acolor("editing") + ("+" if f["state"] == "new" else "✎") + RESET


def files_cards(model, mode, show_reads):
    """[(card title, [(key, file dict, display name)])]: one card per directory (or one
    'all files' card in flat mode), then read-only files as ⌕ cards when expanded."""
    files = model["files"]
    cards = []
    if mode == "flat":
        fs = sorted(files, key=lambda f: (-((f["plus"] or 0) + (f["minus"] or 0)),
                                          -sum(f["agent"] or (0, 0)), f["rel"]))
        if fs:
            cards.append((BOLD + "all files" + RESET, [(("f", f["path"]), f, f["rel"]) for f in fs]))
    else:
        groups = {}
        for f in sorted(files, key=lambda f: f["rel"]):
            groups.setdefault(os.path.dirname(f["rel"]), []).append(f)
        for d, fs in groups.items():
            cards.append((BOLD + (d + "/" if d else "./") + RESET,
                          [(("f", f["path"]), f, os.path.basename(f["rel"])) for f in fs]))
    if show_reads and model["reads"]:
        groups = {}
        for r in model["reads"]:
            groups.setdefault(os.path.dirname(r["rel"]), []).append(r)
        for d, rs in groups.items():
            cards.append((acolor("researching") + "⌕ " + (d + "/" if d else "./") + RESET,
                          [(("r", r["path"]), r, os.path.basename(r["rel"])) for r in rs]))
    return cards


def files_view(model, W, H, sel, mode, show_reads, tile):
    """Files view: the agent's own tree row in a card on top, then the file cards packed like the
    tree view. Returns (H lines of exactly W cells, positions [(key, column, y)])."""
    if H <= 0 or W <= 0:
        return [], []
    top = []
    if H >= 3:
        n_files, n_reads = len(model["files"]), len(model["reads"])
        top = [fit_rule([[MODE_C + "files" + RESET,
                          LABEL_C + f"{n_files} modified · {n_reads} read" + RESET,
                          SECOND_C + ("flat list" if mode == "flat" else "by directory") + RESET]], W)]
    if tile is not None and H >= 7:
        pre, name = row_parts([tile], [0])[0]
        iw = max(0, W - 2)
        top += card_lines(card_title(tile.project or "?", tile.status == "busy"),
                          [agent_row(tile, pre, name, min(dwidth(pre + name), max(12, int(iw * 0.35)), 40), iw)], W)
    cards = files_cards(model, mode, show_reads)
    files = model["files"]
    biggest = max([(f["plus"] or 0) + (f["minus"] or 0) for f in files] + [0]) or \
        max([sum(f["agent"]) for f in files if f["agent"]] + [0])
    names = [dwidth(n) for _, rows in cards for _, _, n in rows]
    gitw = max([dwidth(git_cell(f)) for f in files] + [0])
    agents = {f["path"]: GRAY + "agent " + plusminus(*f["agent"]) + RESET if f["agent"] else "" for f in files}
    agentw = max([dwidth(a) for a in agents.values()] + [0])

    def frow(f, name, iw):
        namew = min(max(names + [8]), max(10, int(iw * 0.4)))
        nm = ellip(name, namew)
        head = " " + file_glyph(f) + " " + nm + " " * (namew - dwidth(nm)) + "  " + edit_trail(f["edits"]) + "  "
        g = git_cell(f)
        head += g + " " * (gitw - dwidth(g)) + "  "
        barw = max(0, min(STAT_BAR, iw - dwidth(head) - agentw - 4))
        bar_ = (stat_bar(f["plus"], f["minus"], biggest, barw) if f["state"] in ("diff", "new")
                else stat_bar(*(f["agent"] or (0, 0)), biggest, barw) if f["state"] == "nogit" else "")
        line = head + (bar_ + " " * (barw - dwidth(bar_)) + "  " if barw else "") + agents[f["path"]]
        return GRAY + strip_ansi(line) + RESET if f["missing"] else line

    def rrow(r, name, iw):
        col = GRAY if r["missing"] else acolor("researching")
        return " " + col + "⌕ " + name + RESET

    packed = [(title, [(key, functools.partial(frow if key[0] == "f" else rrow, item, name))
                       for key, item, name in rows]) for title, rows in cards]
    note = "bash edits (sed -i, >, heredocs) not tracked"
    if model["reads"] and not show_reads:
        footer = "read · " + " · ".join(os.path.basename(r["rel"]) for r in model["reads"]) + "   " + note
    else:
        footer = note
    lines, pos = pack_cards(packed, W, H - len(top), sel, footer, FILE_CARD_MIN_INNER)
    if not cards and len(lines) > 2:
        msg = "no files touched yet" if not model.get("error") else f"files unavailable: {model['error']}"
        lines[len(lines) // 2 - 1] = fit(" " * max(0, (W - dwidth(msg)) // 2) + GRAY + msg, W)
    return top + lines, pos


# ---------------------------------------------------------------- prompt an agent (p) and stash (S)


def stash_badge(t):
    """Small badges after an agent's name: ✉n stashed prompts, ?n side questions (asks)."""
    n, q = getattr(t, "stash_n", 0), getattr(t, "ask_n", 0)
    return ((f" {acolor('talking')}✉{n}{RESET}" if n else "")
            + (f" {acolor('researching')}?{q}{RESET}" if q else ""))


_PLACEHOLDER = re.compile(r"\[(Pasted text|Image) #\d+")


def input_box(lines):
    """Pending text in Claude's input box from a plain pane capture: the lines between the rule
    above the ❯ line and the closing rule below it (searching from the bottom). Returns
    {"text", "lines", "opaque", "width"} or None if no input box is visible.
    Limits: the screen shows the box wrapped, so wrapped lines are re-joined by a width rule
    (a line continues the previous one if its first word would not have fitted there) — a real
    newline right after an almost full line is joined too; pasted text Claude shows as
    "[Pasted text #n …]" (and images) can't be read back ("opaque")."""
    plain = [strip_ansi(l).rstrip() for l in lines]
    for i in range(len(plain) - 1, 0, -1):
        if plain[i].lstrip().startswith("❯") and is_rule(plain[i - 1]):
            j = next((k for k in range(i + 1, len(plain)) if is_rule(plain[k])), None)
            if j is None:
                return None
            width = dwidth(plain[i - 1])
            body = []
            for k, l in enumerate(plain[i:j]):
                if k == 0:
                    l = l.lstrip()[1:]
                    l = l[1:] if l[:1] in ("\xa0", " ") else l
                else:
                    l = l[2:] if l.startswith("  ") else l.lstrip(" ")
                body.append(l)
            cw = max(1, width - 2)
            text, prev = "", None
            for l in body:
                if prev is None:
                    text = l
                elif l and not l.startswith(" ") and dwidth(prev) >= cw:
                    text += l                 # a long word wrapped mid-way
                elif l and not l.startswith(" ") and dwidth(prev) + 1 + dwidth(l.split(" ")[0]) > cw:
                    text += " " + l           # wrapped at a space
                else:
                    text += "\n" + l
                prev = l
            text = text.rstrip()
            return {"text": text, "lines": tuple(body), "opaque": bool(_PLACEHOLDER.search(text)), "width": width}
    return None


_PLACEHOLDERS_ONLY = re.compile(r"^(\s*\[(Pasted text #\d+( \+\d+ lines)?|Image #\d+)\]\s*)+$")


def cli_rejoin(body, hard, soft):
    """Codex / agy box lines (mark / indent removed) -> text. Both wrap at spaces and break a
    word only if it doesn't fit on a line of its own, so a mid-word break follows a full line
    without spaces (hard = text width); a line was wrapped at a space if its first word wouldn't
    have fitted after the previous one (soft = the width a word may end at: agy keeps one cell
    free after it)."""
    text, prev = "", None
    for l in body:
        if prev is None:
            text = l
        elif l and not l.startswith(" ") and " " not in prev and dwidth(prev) >= hard:
            text += l                 # a long word wrapped mid-way
        elif l and not l.startswith(" ") and dwidth(prev) + 1 + dwidth(l.split(" ")[0]) > soft:
            text += " " + l           # wrapped at a space
        else:
            text += "\n" + l
        prev = l
    return text.rstrip()


# How to find and work each CLI's input box (one place; verified live with Claude Code 2.1.353,
# Codex 0.179.0, agy 1.6.1). Claude's box is read by input_box from a plain capture; Codex's and
# agy's by cli_box from a coloured one:
#   mark      first character of the box's first line
#   hint(st)  SGR state of the first typed cell -> True if it is the CLI's grey "Ask Codex to do
#             anything" style hint of an empty box, not typed text (Claude: plain text is enough)
#   opaque    pasted text / images shown as a placeholder that can't be read back
#   only      the box holds nothing but such placeholders (a paste that landed as one)
#   clear     keys alternated to empty the box (repeated per line, re-checked each round)
#   submit    key that sends the box; it must also *queue* while a turn runs — Enter on a busy
#             Codex steers into the running turn, so Codex uses Tab (sends when idle, queues
#             when busy). agy: per its queuedMessages setting, see agy_queue_mode.
#   cw        (hard, soft): text width = pane width - hard; a word may end at pane width - soft
BOX_PROFILES = {
    "claude": {"mark": "❯", "only": _PLACEHOLDERS_ONLY, "clear": CLEAR_KEYS, "submit": "Enter"},
    # Codex: no hint colour of its own, the hint is dim (it rotates the text). Two looks: a
    # shaded block (background colour, blank padding lines) when Codex knows the terminal's
    # background, else rules above and below. Large pastes show as [Pasted Content N chars].
    "codex": {"mark": "›", "hint": lambda st: "dim" in st,
              "opaque": re.compile(r"\[(Pasted Content \d+ chars|[Ii]mage\b[^\]]*)\]"),
              "only": re.compile(r"^(\s*\[(Pasted Content \d+ chars|[Ii]mage\b[^\]]*)\]\s*)+$"),
              "clear": CLEAR_KEYS, "submit": "Tab", "cw": (3, 3)},
    # agy: the hint ("Auto mode: edits & safe commands auto-approved …") is coloured, typed
    # text is not. Ctrl+K is "approve subagent fast" in agy, so it is cleared with Ctrl+U only
    # (each press kills to the line start, then the line break before it). queue mode -> key:
    # "Queue" (agy's default) holds Enter-sent messages until the turn ends; alt+m sends with
    # the opposite setting.
    # A long single-line paste shows as [Pasted text #n N chars].
    "agy": {"mark": ">", "hint": lambda st: "fg" in st or "dim" in st, "opaque": _PLACEHOLDER,
            "only": re.compile(r"^(\s*\[(Pasted text #\d+( \+\d+ lines| \d+ chars)?|Image #\d+)\]\s*)+$"),
            "clear": ("C-u", "C-u"), "submit": {"queue": "Enter", "send-immediately": "M-m"}, "cw": (3, 4)},
}


def cli_box(lines, cli, width=None):
    """input_box for Codex / agy, from a coloured (-e) capture: their empty box shows a grey hint
    that only its colour tells apart from typed text. width: the pane's (None: the rule's)."""
    prof = BOX_PROFILES[cli]
    lines = carry_sgr([l.rstrip() for l in lines])
    plain = [strip_ansi(l).rstrip() for l in lines]
    if cli == "agy":                          # like Claude's: rule, > line, closing rule (an open
        i = next((k for k in range(len(plain) - 1, 0, -1)   # slash-command menu has none: None)
                  if plain[k].lstrip().startswith(prof["mark"]) and is_rule(plain[k - 1])), None)
        j = i and next((k for k in range(i + 1, len(plain)) if is_rule(plain[k])), None)
        if not j:
            return None
    else:
        i = codex_cut(plain, near=len(plain))
        if i >= len(plain):
            return None
        if i > 0 and is_rule(plain[i - 1]):
            j = next((k for k in range(i + 1, len(plain)) if is_rule(plain[k])), None)
        elif "bg" in sgr_at(lines[i], 0):     # shaded: the box is the run of lines with a background
            j = next((k for k in range(i + 1, len(plain)) if "bg" not in sgr_at(lines[k], 0)), len(plain))
        else:
            j = None
        # the composer is the last thing above the footer (else: a past prompt, the composer
        # is hidden by a dialog or scrolled)
        if j is None or sum(1 for l in plain[j:] if l.strip() and not is_rule(l)) > 3:
            return None
    width = width or (dwidth(plain[i - 1]) if i > 0 and is_rule(plain[i - 1]) else max(map(dwidth, plain)))
    body = []
    for k, l in enumerate(plain[i:j]):
        if k == 0:
            l = l.lstrip()[1:]
            l = l[1:] if l[:1] in ("\xa0", " ") else l
        else:
            l = l[2:] if l.startswith("  ") else l.lstrip(" ")
        body.append(l)
    while len(body) > 1 and not body[-1]:      # Codex's bottom padding line
        body.pop()
    if len(body) == 1 and body[0].strip():
        col = len(plain[i]) - len(body[0])     # the first typed cell
        if prof["hint"](sgr_at(lines[i], col)):
            body = [""]
    text = cli_rejoin(body, max(1, width - prof["cw"][0]), max(1, width - prof["cw"][1]))
    return {"text": text, "lines": tuple(body), "opaque": bool(prof["opaque"].search(text)), "width": width,
            "cli": cli}


AGY_NO_QUEUE = ("agy's queuedMessages setting can't be read, so aipanel doesn't know which key queues; "
                "not sending while it is busy")


def submit_key(t):
    """The key that sends t's typed prompt — and queues it if a turn is running; None: unknown
    (agy with an unreadable queuedMessages setting)."""
    k = BOX_PROFILES[getattr(t, "cli", "claude")]["submit"]
    return k.get(getattr(t, "queue_mode", None)) if isinstance(k, dict) else k


def proc_fields(pid, root="/proc"):
    """Fields after the command name of /proc/<pid>/stat (index 0 = state, 1 = ppid, 2 = pgrp,
    5 = tpgid), or None."""
    try:
        with open(os.path.join(root, str(pid), "stat"), "rb") as f:
            data = f.read().decode("ascii", "replace")
        return data[data.rindex(")") + 2:].split()
    except (OSError, ValueError):
        return None


def ancestors(pid, root="/proc", limit=64):
    """pid and its parents up to init."""
    out = []
    while isinstance(pid, int) and pid > 0 and len(out) < limit:
        out.append(pid)
        f = proc_fields(pid, root)
        if not f:
            break
        pid = int(f[1]) if f[1].isdigit() else 0
    return out


def pane_problem(info, pid, strict, root="/proc"):
    """Why keys must not go to this pane for the session whose claude process is pid (None: OK).
    The pane must belong to the session: its shell is the claude process or one of its parents
    (a %N pane id alone could be on another tmux server). strict (sending keys): not dead, not
    in copy mode, no synchronize-panes, claude not stopped and in the terminal's foreground."""
    if not info:
        return "can't read the session's tmux pane"
    if info["dead"]:
        return "the session's pane is dead"
    if not isinstance(pid, int) or info["pane_pid"] not in ancestors(pid, root):
        return "that tmux pane doesn't belong to this session (another tmux server?)"
    if strict:
        if info["in_mode"]:
            return "the session's pane is in copy mode"
        if info["sync"]:
            return "synchronize-panes is on in that window"
        f = proc_fields(pid, root)
        if not f:
            return "the session's process is gone"
        if f[0] in ("T", "t"):
            return "the session is stopped (Ctrl+Z?)"
        if f[2] != f[5]:
            return "the session isn't in the foreground of its terminal"
    return None


class PaneIO:
    """The tmux side of sending a prompt: pane info, input box, keys, bracketed paste.
    keys / paste return True only if every tmux call succeeded."""

    def __init__(self, tmux, proc_root="/proc"):
        self.tmux, self.proc_root = tmux, proc_root
        self.clis = {}                        # pane -> codex / agy (else Claude), set by App.refresh

    def run(self, args, input=None):
        return subprocess.run(self.tmux + args, input=input, capture_output=True, text=True, timeout=3)

    def info(self, pane):
        try:
            p = self.run(["display", "-p", "-t", pane,
                          "#{pane_pid} #{pane_in_mode} #{pane_dead} #{synchronize-panes}"])
            parts = p.stdout.split()
            if p.returncode or len(parts) != 4 or not all(x.isdigit() for x in parts):
                return None
            return {"pane_pid": int(parts[0]), "in_mode": parts[1] != "0", "dead": parts[2] != "0",
                    "sync": parts[3] != "0"}
        except Exception:
            return None

    def problem(self, pane, pid, strict=True):
        return pane_problem(self.info(pane), pid, strict, self.proc_root)

    def box(self, pane):
        cli = self.clis.get(pane, "claude")
        try:
            if cli == "claude":
                p = self.run(["capture-pane", "-p", "-t", pane])
                return input_box(p.stdout.split("\n")) if p.returncode == 0 else None
            p = self.run(["capture-pane", "-p", "-e", "-t", pane])
            w = self.run(["display", "-p", "-t", pane, "#{pane_width}"]).stdout.strip()
        except Exception:
            return None
        return cli_box(p.stdout.split("\n"), cli, int(w) if w.isdigit() else None) if p.returncode == 0 else None

    def keys(self, pane, *keys):
        try:
            return self.run(["send-keys", "-t", pane] + list(keys)).returncode == 0
        except Exception:
            return False

    def paste(self, pane, text):
        buf = f"aipanel-{os.getpid()}"
        try:
            ok = self.run(["load-buffer", "-b", buf, "-"], input=text).returncode == 0
            ok = ok and self.run(["paste-buffer", "-p", "-d", "-b", buf, "-t", pane]).returncode == 0
        except Exception:
            ok = False
        if not ok:
            try:
                self.run(["delete-buffer", "-b", buf])
            except Exception:
                pass
        return ok


def clear_box(io, pane, sleep=time.sleep, rounds=6, keys=CLEAR_KEYS):
    """Empty the input box with alternating C-u / C-k (keys), checking after each round."""
    for _ in range(rounds):
        b = io.box(pane)
        if b is None:
            return False
        if not b["text"]:
            return True
        if not io.keys(pane, *(list(keys) * (len(b["lines"]) + 2))):
            return False
        sleep(0.15)
    b = io.box(pane)
    return bool(b) and not b["text"]


def clean_prompt_text(text):
    """What may be pasted: no control characters except newline and tab (an ESC could end the
    bracketed paste early and turn the rest of the prompt into keystrokes)."""
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f\x80-\x9f]", "", text.replace("\r\n", "\n").replace("\r", "\n"))


def same_text(a, b):
    return " ".join((a or "").split()) == " ".join((b or "").split())


def paste_landed(box, prompt):
    """After the paste: the box shows exactly the prompt (whitespace-normalised, as the screen
    re-wraps it) or only a paste placeholder (Claude's [Pasted text #n +k lines], the box's CLI's own)."""
    return bool(box) and (same_text(box["text"], prompt) or
                          bool(BOX_PROFILES[box.get("cli", "claude")]["only"].match(box["text"] or "")))


def build_template(pending, target, ctx_tile=None, note=""):
    """The editor file: the prompt on top, a scissors line, then context that is ignored."""
    src = ctx_tile or target
    tx = src.tx or []
    last = next((e[1] for e in reversed(tx) if e[0] == "text"), "")
    prev = next((e[1] for e in reversed(tx) if e[0] == "user"), None) or src.prompt or ""
    tool = next((e for e in reversed(tx) if e[0] == "tool"), None)
    busy = target.status == "busy"
    out = [pending or "", "", SCISSORS,
           "# Everything below this line is ignored.",
           "# Save + quit = choose send/stash · Quit without saving = cancel"
           " (the session's input stays as it was)",
           f"# Target: {target.project} · {target.label} ({target.status}"
           + (" → it will be queued)" if busy else ")")]
    if ctx_tile is not None and ctx_tile is not target:
        out.append(f"# Re: subagent {ctx_tile.label} ({ctx_tile.model or '?'}) — its session gets the prompt")
    if note:
        out.append("# Note: " + note)
    out.append("")
    if last:
        out.append(f"Last from {CLI_NAME.get(getattr(target, 'cli', 'claude'), 'Claude')}:")
        out += ["  " + l for l in last.splitlines()[-12:]]
    if prev:
        out.append("Your previous prompt:")
        out += ["  " + l for l in prev.splitlines()[:3]]
    now = []
    if tool:
        glyph = ACTIVITY_STYLE[tool[4]][0] + " " if len(tool) > 4 and tool[4] in ACTIVITY_STYLE else ""
        now.append(f"{glyph}{tool[1]} {tool[2]}"[:120])
    if src.ctx:
        now.append(f"ctx {human(src.ctx)}/{human(src.ctx_max)}")
    if now:
        out.append("Now: " + " · ".join(now))
    return "\n".join(out) + "\n"


def parse_template(text):
    """The prompt: everything above the scissors line (all of it if the line was deleted),
    trailing whitespace stripped. '#' lines are kept: prompts contain markdown headings."""
    lines = text.split("\n")
    if SCISSORS in [l.strip() for l in lines]:
        lines = lines[:[l.strip() for l in lines].index(SCISSORS)]
    while lines and not lines[0].strip():     # leading blank lines go, like git
        lines.pop(0)
    return "\n".join(lines).rstrip()


def runtime_dir():
    d = os.environ.get("XDG_RUNTIME_DIR")
    return d if d and os.path.isdir(d) and os.access(d, os.W_OK) else tempfile.gettempdir()


def write_private(path, text):
    """Create a new private file (never follows or reuses an existing path)."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)


def file_state(path):
    try:
        with open(path, "rb") as f:
            return os.stat(path).st_mtime_ns, f.read()
    except OSError:
        return None, None


class Stash:
    """aipanel's own prompt stash: one JSON object per line, rewritten atomically (temp file +
    rename, mode 600). Malformed lines are skipped (and dropped on the next write)."""

    def __init__(self, path=STASH_FILE, clock=time.time):
        self.path, self.clock = path, clock

    def load(self):
        out = []
        try:
            with open(self.path) as f:
                for line in f:
                    try:
                        e = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(e, dict) and isinstance(e.get("id"), str) and isinstance(e.get("text"), str):
                        out.append(e)
        except OSError:
            pass
        return out

    def save(self, entries):
        d = os.path.dirname(self.path)
        os.makedirs(d, mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=d, prefix=".stash-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as f:
                for e in entries:
                    f.write(json.dumps(e, ensure_ascii=False) + "\n")
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def locked(self):
        """Exclusive lock around a read-modify-write (other aipanels share the file)."""
        d = os.path.dirname(self.path)
        os.makedirs(d, mode=0o700, exist_ok=True)
        fd = os.open(self.path + ".lock", os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        return fd

    def unlock(self, fd):
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)

    def entry(self, text, target, eid=None):
        now = self.clock()
        return {"id": eid or uuid.uuid4().hex[:12], "text": text, "sid": target.sid, "pane": target.pane,
                "project": target.project, "session": target.label, "created": now, "updated": now}

    def add(self, text, target):
        lk = self.locked()
        try:
            e = self.entry(text, target)
            self.save(self.load() + [e])
            return e
        finally:
            self.unlock(lk)

    def update(self, eid, text, target=None):
        """Replace an entry's text; if it vanished (deleted elsewhere), add it again."""
        lk = self.locked()
        try:
            entries = self.load()
            hit = [e for e in entries if e["id"] == eid]
            for e in hit:
                e["text"], e["updated"] = text, self.clock()
            if not hit:
                if target is None:
                    raise ValueError("stash entry vanished and no target to re-add it")
                entries.append(self.entry(text, target, eid))
            self.save(entries)
        finally:
            self.unlock(lk)

    def remove(self, eid):
        lk = self.locked()
        try:
            self.save([e for e in self.load() if e["id"] != eid])
        finally:
            self.unlock(lk)


def stash_view(entries, alive, W, H, sel, now):
    """Stash view: one card per project, one row per stashed prompt, like the tree.
    Returns (H lines of exactly W cells, positions [(id, column, y)])."""
    groups = {}
    for e in sorted(entries, key=lambda e: -_num(e.get("updated"))):
        groups.setdefault(_str(e.get("project")) or "?", []).append(e)

    def row(e, iw):
        ended = e.get("sid") not in alive
        age = ago_short(now - _num(e.get("updated"))) if now - _num(e.get("updated")) >= 60 else "now"
        line = (f" {acolor('talking')}✉{RESET} {GRAY}{age:>4}{RESET}  → {BOLD}{_str(e.get('session')) or '?'}{RESET}"
                + (f" {GRAY}(ended){RESET}" if ended else "") + "  ")
        line += DIM + ellip(first_line(e["text"]), iw - dwidth(line) - 1) + RESET
        return GRAY + strip_ansi(line) + RESET if ended else line
    cards = [(card_title(p, False), [(e["id"], functools.partial(row, e)) for e in es]) for p, es in groups.items()]
    lines, pos = pack_cards(cards, W, H, sel, f"{len(entries)} stashed prompt{'s' if len(entries) != 1 else ''} · kept until sent or deleted")
    if not entries and len(lines) > 2:
        msg = "nothing stashed"
        lines[len(lines) // 2 - 1] = fit(" " * max(0, (W - len(msg)) // 2) + GRAY + msg, W)
    return lines, pos

# ---------------------------------------------------------------- side questions (a / A)


def is_ask_process(pid, root="/proc"):
    """True for a `claude -p` that aipanel started for an ask (marked in its environment)."""
    try:
        with open(os.path.join(root, str(pid), "environ"), "rb") as f:
            return (ASK_ENV + "=1").encode() in f.read().split(b"\0")
    except OSError:
        return False


def model_family(model):
    m = (model or "").lower()
    return next((f for f in ("opus", "sonnet", "haiku", "fable") if f in m), m or "opus")


def build_ask_template(target, ctx_tile=None, model="opus"):
    """The editor file for `a`: the question on top; below the scissors only the model line counts."""
    src = ctx_tile or target
    tx = src.tx or []
    last = next((e[1] for e in reversed(tx) if e[0] == "text"), "")
    tool = next((e for e in reversed(tx) if e[0] == "tool"), None)
    ctx = f"~{human(target.ctx)} tokens" if target.ctx else "its"
    out = ["", "", SCISSORS,
           "# Everything below this line is ignored, except the model line.",
           "# Save + quit = ask now (a separate, read-only `claude -p`) · Quit without saving = cancel",
           f"# Target: {target.project} · {target.label}",
           f"# This forks the session ({ctx} of context) — that context is billed as input.",
           "# The original session is not touched; the answer shows up under A."]
    if ctx_tile is not None and ctx_tile is not target:
        out.append(f"# Re: subagent {ctx_tile.label} ({ctx_tile.model or '?'}) — its parent session is forked")
    out += ["", f"model: {model}", ""]
    if last:
        out.append("Last from Claude:")
        out += ["  " + l for l in last.splitlines()[-12:]]
    now = []
    if tool:
        glyph = ACTIVITY_STYLE[tool[4]][0] + " " if len(tool) > 4 and tool[4] in ACTIVITY_STYLE else ""
        now.append(f"{glyph}{tool[1]} {tool[2]}"[:120])
    if src.ctx:
        now.append(f"ctx {human(src.ctx)}/{human(src.ctx_max)}")
    if now:
        out.append("Now: " + " · ".join(now))
    return "\n".join(out) + "\n"


def parse_ask_template(text, default_model):
    """(question, model): the question above the scissors, the model from a `model: x` line below."""
    lines = text.split("\n")
    stripped = [l.strip() for l in lines]
    below = lines[stripped.index(SCISSORS) + 1:] if SCISSORS in stripped else []
    model = next((m.group(1) for m in map(ASK_MODEL_LINE.match, below) if m), None) or default_model
    return clean_prompt_text(parse_template(text)).rstrip(), model


def ask_note(width, sub=None):
    note = (f"This is a side question asked from aipanel, a terminal dashboard, about this session's work. "
            f"Answer in plain text for a terminal panel about {width} columns wide. Draw any diagram with "
            f"ASCII or Unicode box-drawing characters inside a fenced code block — never images or mermaid. "
            f"Do not modify any files: you are read-only. You are already in the right directory: run git "
            f"commands plainly (git log, git diff, git show, git status), without -C or cd.")
    if sub is not None:
        note += (f" The question is about the subagent '{sub.label}' ({sub.model or '?'}) of this session"
                 + (f", working in {sub.worktree}" if sub.worktree else "")
                 + (f"; read its transcript {sub.path} if needed" if sub.path else "") + ".")
    return note


def ask_command(question, main, sub=None, model="opus", width=100, claude="claude"):
    """(argv, cwd) of the read-only forked `claude -p` for a side question."""
    argv = [claude, "-p", "--restricted", "--resume", main.sid, "--fork-session", "--no-session-persistence",
            "--model", model, "--output-format", "stream-json", "--verbose", "--include-partial-messages",
            "--permission-mode", "dontAsk", "--tools", ASK_TOOLS,
            "--allowedTools", *ASK_ALLOWED, "--disallowedTools", *ASK_DENIED,
            "--append-system-prompt", ask_note(width, sub)]
    if sub is not None and sub.path:
        argv += ["--add-dir", os.path.dirname(sub.path)]   # file tools are confined to working dirs
    cwd = (sub.worktree if sub is not None and sub.worktree and os.path.isdir(sub.worktree) else None) \
        or main.cwd or os.path.expanduser("~")
    return argv + ["--", question], cwd


class Ask:
    """One side question: fed stream-json lines; thread-safe snapshot via .lock."""

    FIELDS = ("id", "question", "target_id", "target", "cwd", "model", "status", "started", "ended",
              "cost", "usage", "text", "tools", "error", "denied", "session")

    def __init__(self, **kw):
        self.lock = threading.Lock()
        self.id = kw.get("id") or uuid.uuid4().hex[:12]
        self.question, self.target_id = kw.get("question", ""), kw.get("target_id")
        self.target = kw.get("target") or {}
        self.cwd, self.model = kw.get("cwd"), kw.get("model")
        self.status = kw.get("status", "running")
        self.started, self.ended = kw.get("started") or time.time(), kw.get("ended")
        self.cost, self.usage, self.error = kw.get("cost"), kw.get("usage"), kw.get("error")
        self.text = kw.get("text") or ""
        self.tools = [tuple(x) for x in kw.get("tools") or [] if isinstance(x, (list, tuple)) and len(x) == 2]
        self.denied, self.session = kw.get("denied") or 0, kw.get("session")
        self.blocks = {}                      # (message id, index) -> text being streamed
        self.final_texts = []                 # complete assistant texts, in order
        self.proc = None

    def to_json(self):
        with self.lock:
            return {k: getattr(self, k) for k in self.FIELDS}

    @classmethod
    def from_json(cls, d):
        if not isinstance(d, dict) or not isinstance(d.get("id"), str):
            raise ValueError("not an ask")
        return cls(**{k: d.get(k) for k in cls.FIELDS})

    def feed(self, line):
        """One stream-json line. Text is streamed from partial deltas and settled by the full
        assistant messages; tool calls become trail items; the result event ends it."""
        try:
            e = json.loads(line)
        except ValueError:
            return
        if not isinstance(e, dict):
            return
        with self.lock:
            t = e.get("type")
            if t == "system" and e.get("subtype") == "init":
                self.session = e.get("session_id")
            elif t == "system" and e.get("subtype") == "permission_denied":
                self.denied += 1
            elif t == "stream_event":
                ev = e.get("event") or {}
                key = (e.get("api_message_id") or "", ev.get("index"))
                if ev.get("type") == "content_block_start" and (ev.get("content_block") or {}).get("type") == "text":
                    self.blocks[key] = ""
                elif ev.get("type") == "content_block_delta":
                    d = ev.get("delta") or {}
                    if d.get("type") == "text_delta" and key in self.blocks:
                        self.blocks[key] += _str(d.get("text"))
            elif t == "assistant":
                msg = e.get("message") or {}
                for b in msg.get("content") or []:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "text" and _str(b.get("text")).strip():
                        self.final_texts.append(b["text"].strip())
                    elif b.get("type") == "tool_use":
                        name = _str(b.get("name"), "?")
                        self.tools.append((name, tool_activity(name, b.get("input"))))
                self.blocks = {k: v for k, v in self.blocks.items() if k[0] != _str(e.get("api_message_id"))
                               and k[0] != _str(msg.get("id"))}
            elif t == "result":
                self.cost = e.get("total_cost_usd")
                self.usage = e.get("usage")
                self.status = "error" if e.get("is_error") else "done"
                if e.get("is_error"):
                    self.error = _str(e.get("result")) or _str(e.get("subtype"))
                if not self.final_texts and _str(e.get("result")):
                    self.final_texts.append(e["result"].strip())
                self.ended = time.time()
            self.text = "\n\n".join(self.final_texts + [v.strip() for v in self.blocks.values() if v.strip()])

    def finish(self, rc, stderr=""):
        with self.lock:
            if self.status == "running":
                self.status = "stopped" if rc in (-signal.SIGTERM, 143) else ("done" if rc == 0 else "error")
                if self.status == "error":
                    self.error = (stderr or "").strip()[-500:] or f"claude exited with status {rc}"
            self.ended = self.ended or time.time()


class AskStore:
    """One JSON file per ask in ~/.local/state/aipanel/asks, written atomically."""

    def __init__(self, path=ASKS_DIR):
        self.path = path

    def save(self, ask):
        os.makedirs(self.path, mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path, prefix=".ask-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(ask.to_json(), f, ensure_ascii=False)
            os.replace(tmp, os.path.join(self.path, ask.id + ".json"))
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def load(self):
        out = []
        for p in glob.glob(os.path.join(self.path, "*.json")):
            try:
                with open(p) as f:
                    a = Ask.from_json(json.load(f))
            except (OSError, ValueError, TypeError):
                continue
            if a.status == "running":          # aipanel ended while it ran
                a.status, a.error = "error", a.error or "interrupted (aipanel was closed)"
            out.append(a)
        return sorted(out, key=lambda a: _num(a.started))

    def delete(self, aid):
        try:
            os.unlink(os.path.join(self.path, aid + ".json"))
        except FileNotFoundError:
            pass


class AskRunner:
    """Runs asks in the background: one reader thread per child, saves as it goes, and calls
    notify(ask) for redraws (throttled) and when one finishes."""

    def __init__(self, store, notify=lambda ask, done: None):
        self.store, self.notify = store, notify

    def start(self, ask, argv, cwd):
        env = dict(os.environ, **{ASK_ENV: "1"})
        ask.proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, start_new_session=True)
        self.store.save(ask)
        threading.Thread(target=self.read, args=(ask,), name=f"ask-{ask.id}", daemon=True).start()
        return ask

    def read(self, ask):
        last = 0.0
        err = []
        threading.Thread(target=lambda: err.append(ask.proc.stderr.read().decode("utf-8", "replace")),
                         daemon=True).start()
        for raw in ask.proc.stdout:
            ask.feed(raw.decode("utf-8", "replace"))
            now = time.monotonic()
            if now - last > 0.1:
                last = now
                self.notify(ask, False)
                if now - getattr(ask, "_saved", 0) > 2:
                    ask._saved = now
                    self.safe_save(ask)
        rc = ask.proc.wait()
        time.sleep(0.05)
        ask.finish(rc, "".join(err))
        self.safe_save(ask)
        self.notify(ask, True)

    def safe_save(self, ask):
        try:
            self.store.save(ask)
        except OSError:
            pass

    def stop(self, ask):
        if ask.proc and ask.proc.poll() is None:
            try:
                os.killpg(ask.proc.pid, signal.SIGTERM)
            except OSError:
                ask.proc.terminate()
            with ask.lock:
                ask.status = "stopped"


_FENCE = re.compile(r"^\s*(```|~~~)")
_BOXY = re.compile(r"[─│┌┐└┘├┤┬┴┼╭╮╰╯═║╔╗╚╝╠╣╦╩╬━┃┏┓┗┛▶◀▲▼→←↑↓]|^\s*[+|].*[+|]\s*$")


def render_answer(text, width):
    """Answer text -> display lines (colored, not yet fitted): paragraphs word-wrapped with light
    markdown (headings bold, `code`), fenced blocks and box drawings kept verbatim (never wrapped)."""
    out, fence = [], False
    for line in (text or "").split("\n"):
        if _FENCE.match(line):
            fence = not fence
            out.append(GRAY + line + RESET)
        elif fence:
            out.append(CODE + line + RESET)
        elif _BOXY.search(line):
            out.append(line)
        elif not line.strip():
            out.append("")
        else:
            out += [md_line(l) for l in wrap(line, max(10, width))]
    return out


def ask_spinner(now):
    return "◐◓◑◒"[int(now * 4) % 4]


def ask_status_glyph(a, now):
    if a.status == "running":
        return STATUS_COLOR["busy"] + ask_spinner(now) + RESET
    if a.status == "done":
        return ADD + "✓" + RESET
    if a.status == "stopped":
        return GRAY + "■" + RESET
    return DEL + "✗" + RESET


def asks_view(asks, W, H, sel, now):
    """Asks view: one card per target project, one row per ask (status · age · agent · question ·
    tool trail · cost). Returns (H lines of exactly W cells, positions)."""
    groups = {}
    for a in sorted(asks, key=lambda a: -_num(a.started)):
        groups.setdefault(_str(a.target.get("project")) or "?", []).append(a)

    def row(a, iw):
        acts = [x[1] for x in a.tools if x[1]]
        cost = f"${a.cost:.3f}" if isinstance(a.cost, (int, float)) else ""
        age = ago_short(now - _num(a.started)) if now - _num(a.started) >= 60 else "now"
        head = (f" {ask_status_glyph(a, now)} {GRAY}{age:>6}{RESET}  "
                f"{BOLD}{ellip(_str(a.target.get('label')) or '?', 24)}{RESET}  ")
        tail = "  " + trail_str(acts) + "  " + GRAY + f"{cost:>7}" + RESET
        q = ellip(first_line(a.question), max(0, iw - dwidth(head) - dwidth(tail) - 1))
        return head + q + " " * max(0, iw - dwidth(head) - dwidth(q) - dwidth(tail) - 1) + tail
    cards = [(card_title(p, any(a.status == "running" for a in as_)), [(a.id, functools.partial(row, a))
                                                                       for a in as_])
             for p, as_ in groups.items()]
    lines, pos = pack_cards(cards, W, H, sel, f"{len(asks)} ask{'s' if len(asks) != 1 else ''} · ⏎ read · "
                                              "answers kept until deleted")
    if not asks and len(lines) > 2:
        msg = "no questions asked yet — a on an agent asks one"
        lines[len(lines) // 2 - 1] = fit(" " * max(0, (W - dwidth(msg)) // 2) + GRAY + msg, W)
    return lines, pos


def ask_output(a, W, H, top, now):
    """Output view: header rule, the answer (wrapped), streaming while running. top = first
    body line shown, or None to follow the tail. Returns (lines, body line count, top used)."""
    with a.lock:
        text, status, cost = a.text, a.status, a.cost
    body = render_answer(text or ("…" if status == "running" else "(no answer)"), W - 2)
    if status == "running":
        body.append(GRAY + ask_spinner(now) + " thinking…" + RESET)
    elif a.error:
        body += ["", DEL + "✗ " + a.error + RESET]
    avail = max(0, H - 1)
    top = max(0, len(body) - avail) if top is None else max(0, min(top, max(0, len(body) - avail)))
    segs = [MODE_C + "ask" + RESET, ask_status_glyph(a, now) + " " + LABEL_C + status + RESET,
            LABEL_C + (_str(a.target.get("label")) or "?") + RESET]
    if isinstance(cost, (int, float)):
        segs.append(SECOND_C + f"${cost:.3f}" + RESET)
    segs.append(SECOND_C + ellip(first_line(a.question), max(10, W // 3)) + RESET)
    lines = [fit_rule([segs, segs[:3]], W)] if H > 0 else []
    lines += [fit(" " + l, W) for l in body[top:top + avail]]
    lines += [" " * W] * (H - len(lines))
    return lines[:H], len(body), top


def copy_to_clipboard(text):
    """(ok, message) — wl-copy / xclip / xsel, whichever exists."""
    import shutil
    cands = []
    if os.environ.get("WAYLAND_DISPLAY"):
        cands.append(["wl-copy"])
    cands += [["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]]
    for c in cands:
        if shutil.which(c[0]):
            try:
                p = subprocess.run(c, input=text.encode("utf-8"), timeout=3, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL)   # xclip stays to serve the selection
                if p.returncode == 0:
                    return True, f"copied with {c[0]}"
            except Exception:
                continue
    return False, "no clipboard tool found (wl-copy, xclip or xsel)"

# ---------------------------------------------------------------- app


def parse_keys(buf):
    """bytes -> (keys, leftover). A lone trailing ESC or an unfinished escape sequence is left
    over (the caller decides after ESC_WAIT if it is the Esc key). Alt+key and unknown
    sequences are ignored."""
    keys, i = [], 0
    seqs = {b"\x1b[A": "up", b"\x1b[B": "down", b"\x1b[C": "right", b"\x1b[D": "left",
            b"\x1b[5~": "pgup", b"\x1b[6~": "pgdn", b"\x1b[H": "g", b"\x1b[F": "G",
            b"\x1bOA": "up", b"\x1bOB": "down", b"\x1bOC": "right", b"\x1bOD": "left"}
    single = {b"k": "up", b"j": "down", b"l": "right", b"h": "left", b"\r": "enter", b"\n": "enter",
              b"q": "quit", b"Q": "quit", b"\x03": "ctrl-c", b"f": "filter", b"t": "tree",
              b"m": "files", b"r": "reads", b"p": "prompt", b"S": "stash", b"s": "s", b"e": "e",
              b"a": "a", b"d": "d", b"y": "y", b"n": "n", b" ": "space", b"c": "c", b"A": "asks",
              b"g": "g", b"G": "G", b"o": "o", b"x": "x", b"\t": "tab"}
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


ALL = {"name": "All", "match": {}, "names": []}


class App:
    def __init__(self, src, tmux_cmd, filters_path=None, view="grid", metrics=None,
                 quit_on_jump=False, tmux_client=None):
        self.src, self.tmux, self.filters_path, self.view = src, tmux_cmd, filters_path, view
        self.metrics = metrics
        self.quit_on_jump, self.tmux_client = quit_on_jump, tmux_client
        self.usage = Usage(src.dir) if isinstance(getattr(src, "dir", None), str) else None
        self.all, self.tiles, self.rects, self.sel_id, self.sel = [], [], [], None, 0
        self.zoom = None                      # id of the tile shown full-size (Tab), grid view only
        self.msg, self.msg_err, self.msg_until = "", False, 0
        self.filter, self.filters, self.filter_err = ALL, [ALL], None
        self.picker = None                    # cursor index while the filter picker is open
        self.ticks = []                       # filter names ticked in the picker (in order)
        self.active = []                      # the applied filters (dicts); their merge is self.filter
        self.state_path = None                # remembered ticks (set by main)
        self.card_pos = []                    # tree view: (tile index, column, y) per row, reading order
        self.size = (120, 30)                 # last drawn tile area (W, H), for moves between frames
        self.files = None                     # files view state while open (m)
        self.findex = None                    # FileIndex, made on first use
        self.io = PaneIO(tmux_cmd)            # input box / keys / paste in a session's pane
        self.stash = None                     # Stash (set by main / tests)
        self.job = None                       # prompt being written: template file, target, ...
        self.action = False                   # the send/stash action bar is showing
        self.stash_open = None                # stash view state while open (S)
        self.confirm = None                   # (question, callback) waiting for y/n
        self.asks = {}                        # id -> Ask (loaded + started)
        self.ask_store = None                 # AskStore (set by main / tests)
        self.runner = None                    # AskRunner
        self.claude_bin = "claude"
        self.asks_open = None                 # asks view state while open (A)
        self.ask_out = None                   # output view: {"id", "top" (None = follow)}
        self.wake = lambda: None              # run_tty: redraw now (from reader threads)
        self.done_queue = []                  # asks finished since the last refresh

    def refresh(self):
        if self.view == "tree":
            self.all = self.src.tiles(capture=False)
        else:
            self.all = self.src.tiles()
        self.io.clis = {t.pane: t.cli for t in self.all if t.kind == "main" and t.pane and t.cli != "claude"}
        if self.metrics:
            try:
                self.metrics.update(self.all)
            except Exception:                 # load numbers are optional; never kill the loop
                pass
        projects = list(dict.fromkeys(t.project for t in self.all if t.kind == "main" and t.project))
        self.filters, self.filter_err = all_filters(projects, self.filters_path)
        by_name = {f["name"]: f for f in self.filters}   # pick up edits of the active filters
        self.active = [by_name.get(f["name"], f) for f in self.active]
        self.filter = merge_filters(self.active)
        if self.picker is not None:
            self.picker = min(self.picker, len(self.filters) - 1)
        acount = collections.Counter(a.target_id for a in self.asks.values())
        for t in self.all:
            t.ask_n = acount.get(t.id, 0)
        while self.done_queue:
            a = self.done_queue.pop(0)
            if not (self.ask_out and self.ask_out["id"] == a.id):
                self.say(f"ask {a.status}: {ellip(first_line(a.question), 40)} — A to read", a.status == "error")
        if self.stash is not None:
            counts = collections.Counter(e.get("sid") for e in self.stash.load())
            for t in self.all:
                t.stash_n = counts.get(t.sid, 0) if t.kind == "main" and t.sid else 0
        self.apply_filter()
        if self.files is not None:
            self.files_model()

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
        if self.zoom not in ids:              # the zoomed tile is gone: back to the grid
            self.zoom = None

    def set_filter(self, f):
        self.set_filters([f])

    def set_filters(self, fs, save=False):
        """Apply several filters at once (merged); optionally remember them for the next run."""
        self.active = [f for f in fs if f and f.get("match")]
        self.filter = merge_filters(self.active)
        self.apply_filter()
        if save and self.state_path:
            try:
                save_state(self.state_path, [f["name"] for f in self.active])
            except OSError as e:
                self.say(f"couldn't remember the filters: {e}", True)

    def restore_filters(self, names):
        """Tick these filter names (unknown ones are dropped silently)."""
        self.set_filters([f for f in (self.find_filter(n) for n in names) if f])

    def find_filter(self, name):
        for f in self.filters:
            if f["name"].lower() == name.strip().lower():
                return f
        return None

    def special_bar(self, W):
        """The y/n confirm or the send/stash action bar in the bottom rule, else None."""
        def ks(pairs):
            return "  ".join(SEL_COLOR.replace("1;", "") + a + RESET + " " + SECOND_C + w + RESET for a, w in pairs)
        msg = ""
        if self.msg and time.time() < self.msg_until:
            msg = ("\x1b[38;5;203m" if self.msg_err else "\x1b[38;5;114m") + self.msg + RESET
        if self.confirm:
            return fit_rule([[MODE_C + self.confirm[0] + RESET, ks([("y", "yes"), ("n", "no")])]], W, msg)
        if self.action and self.job:
            who = self.job["target"].label or self.job["target"].project or "?"
            return fit_rule([[MODE_C + f"send to {who}?" + RESET,
                              ks([("⏎", "send"), ("s", "stash"), ("e", "edit again"), ("esc", "stash"),
                                  ("^C", "discard")])],
                             [MODE_C + "send?" + RESET, ks([("⏎", "send"), ("s", "stash"), ("e", "edit"),
                                                           ("^C", "discard")])]], W, msg)
        return None

    def status_bar(self, W):
        """── mode ── filter ── counts ── keys ───── clock (or a message)."""
        special = self.special_bar(W)
        if special:
            return special
        nm = sum(t.kind == "main" for t in self.tiles)
        counts = f"{nm} main · {len(self.tiles) - nm} sub"
        if len(self.tiles) != len(self.all):
            counts += f" (of {len(self.all)})"
        if self.ask_out is not None:
            mode = "answer"
            keys = [("↑↓", "scroll"), ("g/G", "top/end"), ("o", "pager"), ("y", "copy"), ("x", "stop"),
                    ("d", "delete"), ("esc", "back")]
        elif self.zoom is not None and self.view == "grid" and self.files is None and self.picker is None \
                and self.asks_open is None and self.stash_open is None:
            mode = "zoom"
            keys = [("tab", "grid"), ("←→", "prev/next"), ("⏎", "jump"), ("p", "prompt"), ("a", "ask"),
                    ("A", "asks"), ("f", "filter"), ("m", "files"), ("S", "stash"), ("q", "quit")]
        elif self.asks_open is not None:
            mode = "asks"
            keys = [("↑↓", "move"), ("⏎", "read"), ("x", "stop"), ("d", "delete"), ("A", "back")]
        elif self.stash_open is not None:
            mode = "stash"
            keys = [("↑↓", "move"), ("⏎", "edit"), ("a", "to selected agent"), ("d", "delete"), ("S", "back")]
        elif self.files is not None:
            mode = "files"
            keys = [("↑↓", "move"), ("⏎", "diff"), ("t", "tree" if self.files["mode"] == "flat" else "flat"),
                    ("r", "reads"), ("m", "back")]
        elif self.picker is not None:
            mode = "filter"
            keys = [("space", "tick"), ("⏎", "apply"), ("c", "clear"), ("esc", "close")]
        else:
            mode = self.view
            keys = [("↑↓" if self.view == "tree" else "←↓↑→", "move"), ("⏎", "jump")]
            if self.view == "grid":
                keys.append(("tab", "zoom"))
            keys += [("p", "prompt"), ("a", "ask"), ("A", "asks"), ("f", "filter"), ("t", "grid" if self.view == "tree" else "tree"),
                    ("m", "files"), ("S", "stash"), ("q", "quit")]
        if self.msg and time.time() < self.msg_until:
            right = ("\x1b[38;5;203m" if self.msg_err else "\x1b[38;5;114m") + self.msg + RESET
        elif self.filter_err:
            right = "\x1b[38;5;203m" + self.filter_err + RESET
        else:
            right = SECOND_C + time.strftime("%H:%M:%S") + RESET
        if dwidth(right) > W // 2:            # a long message keeps at most half the bar
            right = fit(right, W // 2, pad=False)[0]
        head = [MODE_C + mode + RESET, STATUS_COLOR["busy"] + filter_label(self.filter.get("names") or [],
                                                                           max(12, W // 4)) + RESET,
                LABEL_C + counts + RESET]

        def keyseg(ks):
            return "  ".join(SEL_COLOR.replace("1;", "") + a + RESET + " " + SECOND_C + w + RESET for a, w in ks)
        clock_only = not (self.msg and time.time() < self.msg_until) and not self.filter_err
        variants = [head + [keyseg(keys[:n])] for n in range(len(keys), 0, -1)] + [head]
        for v in variants:
            got = rule(v, W, right)
            if got is not None:
                return got
            if clock_only:                    # the clock goes before any key hint
                got = rule(v, W)
                if got is not None:
                    return got
        return fit_rule([head], W, right if not clock_only else "")

    def picker_box(self, W, H):
        """(x, y, lines) of the filter picker, centered: [x] tick column, live counts, and the
        count of the ticked combination at the bottom."""
        names = [f["name"] for f in self.filters]
        counts = [sum(matches(f["match"], t) for t in self.all) for f in self.filters]
        w = min(W, max(40, max(dwidth(n) for n in names) + 16))
        h = min(H, len(names) + 4)
        if w < 12 or h < 5:
            return None
        iw, vis = w - 2, h - 4
        top = min(max(0, self.picker - vis // 2), len(names) - vis)
        col = SEL_COLOR
        title = " filter "
        lines = [col + "┏━" + title + "━" * (iw - 1 - len(title)) + "┓" + RESET]
        tick = SEL_COLOR.replace("1;", "")
        for i in range(top, top + vis):
            on = names[i] in self.ticks
            box_ = (tick + "[x]" + RESET) if on else GRAY + "[ ]" + RESET
            cnt = f"{counts[i]:>3} "
            name, used = fit(f" {box_} {names[i]}", iw - len(cnt), pad=False)
            row = name + " " * (iw - len(cnt) - used) + GRAY + cnt + RESET
            if i == self.picker:
                row = "\x1b[7m" + strip_ansi(row) + RESET
            elif counts[i] == 0 and not on:
                row = GRAY + strip_ansi(row) + RESET
            lines.append(col + "┃" + RESET + fit(row, iw) + col + "┃" + RESET)
        chosen = [f for f in self.filters if f["name"] in self.ticks] or [self.filters[self.picker]]
        combo = merge_filters(chosen)
        n = sum(matches(combo["match"], t) for t in self.all)
        label = filter_label(combo.get("names") or [], max(8, iw - 10))
        foot = fit(f" {GRAY}→{RESET} {label}", iw - 5, pad=False)
        lines.append(col + "┃" + RESET + fit(GRAY + "─" * iw + RESET, iw) + col + "┃" + RESET)
        lines.append(col + "┃" + RESET + foot[0] + " " * (iw - 5 - foot[1]) + BOLD + f"{n:>4} " + RESET
                     + col + "┃" + RESET)
        lines.append(col + "┗" + "━" * iw + "┛" + RESET)
        return (W - w) // 2, (H - len(lines)) // 2, lines

    def frame(self, W, H):
        if H <= 0:
            return []
        strip = []
        if self.metrics and H >= 6:           # machine load strip on top
            strip = [machine_strip(self.metrics.proc, self.metrics.gpu, self.tiles, W, self.usage)]
        th = H - 1 - len(strip)
        if self.ask_out is not None:
            return strip + self.ask_out_layout(W, th) + [fit(self.status_bar(W), W)]
        if self.asks_open is not None:
            return strip + self.asks_layout(W, th) + [fit(self.status_bar(W), W)]
        if self.stash_open is not None:
            return strip + self.stash_layout(W, th) + [fit(self.status_bar(W), W)]
        if self.files is not None:
            return self.files_frame(W, H, strip)
        self.size = (W, th)
        empty = "no live Claude Code / Codex / agy sessions" if not self.all else f"no agents match {self.filter['name']}"
        if self.view == "tree":
            self.rects = []
            shown = {t.id for t in self.tiles}
            footer = hidden_footer([t for t in self.all if t.id not in shown])
            detail = []
            if self.metrics and self.tiles and th >= 4:   # exact numbers of the selected row
                detail = [detail_line(self.tiles[min(self.sel, len(self.tiles) - 1)], W)]
            rows, self.card_pos = cards_view(self.tiles, W, th - len(detail), self.sel, footer)
            if not self.tiles and th > 0:
                rows[th // 2] = fit(" " * max(0, (W - dwidth(empty)) // 2) + GRAY + empty, W)
            rows += detail
        else:
            zoomed = [t for t in self.tiles if t.id == self.zoom]
            if not zoomed:
                self.zoom = None
            rows, self.rects = compose(zoomed or self.tiles, W, th, 0 if zoomed else self.sel, "", empty)
            rows = rows[:th]
        self.size = (W, th - (len(detail) if self.view == "tree" else 0))
        rows = strip + rows
        if self.picker is not None:
            pb = self.picker_box(W, H - 1)
            if pb:
                x, y, lines = pb
                for k, l in enumerate(lines):
                    r = rows[y + k]
                    rows[y + k] = cells(r, 0, x) + l + cells(r, x + dwidth(l), W)
        rows.append(fit(self.status_bar(W), W))
        return rows

    def claude_only(self, t, what):
        """True (with a status message) if t is a codex / agy agent, for which `what` doesn't work."""
        cli = getattr(t, "cli", "claude") if t is not None else "claude"
        if cli == "claude":
            return False
        self.say(f"{what} works on Claude Code sessions only, not on this {cli} session", True)
        return True

    def open_files(self, t):
        if self.claude_only(t, "the files view (m)"):
            return
        if self.findex is None:
            self.findex = FileIndex(self.src.dir if hasattr(self.src, "dir") else os.path.expanduser("~/.claude"))
        self.files = {"tile": t, "mode": "tree", "reads": False, "sel": None, "pos": [], "model": None}
        self.files_model()

    def files_model(self):
        fv = self.files
        live = {t.id: t for t in self.all}
        fv["tile"] = live.get(fv["tile"].id, fv["tile"])   # keep the last known one if it finished
        try:
            fv["model"] = self.findex.model(fv["tile"])
        except Exception as e:
            fv["model"] = {"files": [], "reads": [], "root": None, "error": str(e)}

    def files_layout(self, W, H):
        fv = self.files
        lines, fv["pos"] = files_view(fv["model"], W, H, fv["sel"], fv["mode"], fv["reads"], fv["tile"])
        keys = [p[0] for p in fv["pos"]]
        if fv["sel"] not in keys:             # first open, toggles, or the file went away
            fv["sel"] = keys[0] if keys else None
            lines, fv["pos"] = files_view(fv["model"], W, H, fv["sel"], fv["mode"], fv["reads"], fv["tile"])
        return lines

    def files_frame(self, W, H, strip):
        th = H - 1 - len(strip)
        self.fsize = (W, th)
        return strip + self.files_layout(W, th) + [fit(self.status_bar(W), W)]

    def files_selected(self):
        fv = self.files
        if not fv["sel"]:
            return None
        kind, path = fv["sel"]
        items = fv["model"]["files"] if kind == "f" else fv["model"]["reads"]
        hit = next((x for x in items if x["path"] == path), None)
        return (kind, hit) if hit else None

    def files_key(self, k):
        fv = self.files
        if k in ("files", "esc", "quit"):
            self.files = None
        elif k in ("up", "down", "left", "right"):
            self.files_layout(*getattr(self, "fsize", self.size))   # positions for the current model
            if fv["pos"]:
                fv["sel"] = card_move(fv["pos"], fv["sel"], k)
        elif k == "tree":
            fv["mode"] = "flat" if fv["mode"] == "tree" else "tree"
        elif k == "reads":
            fv["reads"] = not fv["reads"]
        elif k == "enter":
            hit = self.files_selected()
            if not hit or hit[0] != "f":
                return None
            txt = self.findex.diff_text(fv["tile"], hit[1])
            if not txt:
                self.say("no diff to show for this file (outside git, no backup)", True)
                return None
            return ("pager", txt)
        return None

    # ---- prompt (p) / stash (S)

    def main_of(self, t):
        """The main session tile a prompt for t goes to (a subagent's parent), or None."""
        if t.kind == "main":
            return t
        return next((x for x in self.all if x.id == t.parent), None)

    def start_prompt(self, t, text=None, stash_id=None):
        """Write the template for t's session and ask run_tty to open the editor."""
        target = self.main_of(t)
        if target is None or not target.pane:
            return self.say("no tmux pane for this session", True)
        problem = self.io.problem(target.pane, target.pid, strict=False)
        box = self.io.box(target.pane) if not problem else None
        note = ""
        if problem:
            note = problem + "; sending will stash instead"
        elif box is None:
            note = "the session isn't showing its input box right now (a dialog?); sending will stash instead"
        elif box["opaque"]:
            note = "the session's input holds pasted text or images aipanel can't read; sending will stash instead"
        elif text is not None and box["text"]:
            note = ("the session's input already holds text, which this prompt would replace; sending will "
                    "stash instead (send or clear it there first)")
        if self.twins(target):
            note = "two live sessions share this session id; sending will stash instead"
        elif not note and target.status == "busy" and submit_key(target) is None:
            note = AGY_NO_QUEUE + "; sending will stash instead"
        pending = text if text is not None else (box["text"] if box and not box["opaque"] else "")
        path = os.path.join(runtime_dir(), f"aipanel-prompt-{os.getpid()}-{uuid.uuid4().hex[:8]}.md")
        try:
            write_private(path, build_template(pending, target, t if t is not target else None, note))
        except OSError as e:
            return self.say(f"can't write the prompt file: {e}", True)
        self.job = {"path": path, "target": target, "sid": target.sid, "pid": target.pid, "box": box,
                    "stash_id": stash_id, "before": file_state(path), "prompt": None, "prefilled": text is None}
        self.action = False
        return ("edit", path)

    def twins(self, target):
        return target.sid is not None and sum(
            1 for x in self.all if x.kind == "main" and x.sid == target.sid) > 1

    def start_ask(self, t):
        """`a`: write the question template for t and ask run_tty to open the editor."""
        target = self.main_of(t)
        if self.claude_only(target or t, "asking (a)"):
            return None
        if target is None or not target.sid:
            return self.say("can't ask: no resumable session for this agent", True)
        model = model_family(t.model if t.kind == "sub" else target.model)
        path = os.path.join(runtime_dir(), f"aipanel-ask-{os.getpid()}-{uuid.uuid4().hex[:8]}.md")
        try:
            write_private(path, build_ask_template(target, t if t is not target else None, model))
        except OSError as e:
            return self.say(f"can't write the question file: {e}", True)
        self.job = {"kind": "ask", "path": path, "target": target, "about": t, "model": model,
                    "before": file_state(path), "prompt": None}
        return ("edit", path)

    def launch_ask(self, question, model):
        job = self.job
        target, about = job["target"], job["about"]
        sub = about if about.kind == "sub" else None
        argv, cwd = ask_command(question, target, sub, model, max(40, self.size[0] - 4), self.claude_bin)
        a = Ask(question=question, target_id=about.id, cwd=cwd, model=model,
                target={"label": about.label, "project": about.project, "kind": about.kind, "sid": target.sid})
        if self.runner is None:
            self.runner = AskRunner(self.ask_store or AskStore(), self.ask_event)
        try:
            self.runner.start(a, argv, cwd)
        except Exception as e:
            return self.end_job(f"couldn't start claude: {e}", err=True)
        self.asks[a.id] = a
        self.end_job(f"asking {about.label or about.project}… (A to watch)")

    def ask_event(self, ask, done):
        """From a reader thread: redraw soon; remember finished asks for a status message."""
        if done:
            self.done_queue.append(ask)
        self.wake()

    def after_edit(self, rc=0, error=None):
        """Called when the editor exits: cancel (unchanged / empty / editor failed) or show the bar."""
        job = self.job
        if not job:
            return
        if job.get("kind") == "ask":
            if error is not None:
                return self.end_job(f"couldn't run the editor: {error}", err=True)
            state = file_state(job["path"])
            if rc or state == job["before"]:
                return self.end_job("cancelled", err=False)
            question, model = parse_ask_template((state[1] or b"").decode("utf-8", "replace"), job["model"])
            if not question:
                return self.end_job("empty question: cancelled", err=False)
            return self.launch_ask(question, model)
        if error is not None:
            return self.end_job(f"couldn't run the editor: {error}", err=True)
        if rc:
            if job["prompt"] is None:
                return self.end_job(f"editor exited with status {rc}: cancelled", err=False)
            self.action = True                # :cq on "edit again": back to the bar, same prompt
            return
        state = file_state(job["path"])
        if state == job["before"]:
            if job["prompt"] is None:         # :q on the first edit: nothing happens
                return self.end_job("cancelled", err=False)
            self.action = True                # :q on "edit again": back to the bar, same prompt
            return
        prompt = clean_prompt_text(parse_template((state[1] or b"").decode("utf-8", "replace"))).rstrip()
        if not prompt:
            return self.end_job("empty prompt: cancelled", err=False)
        job["prompt"], job["before"] = prompt, state
        self.action = True

    def end_job(self, msg, err=False, keep_file=False):
        if self.job and not keep_file:
            try:
                os.unlink(self.job["path"])
            except OSError:
                pass
        self.job, self.action = None, False
        if msg:
            self.say(msg, err)

    def stash_job(self, why="", msg=None):
        """Save the prompt to the stash. why: the reason a send didn't happen; msg: the whole
        message instead of "not sent — stashed: <why>"."""
        job = self.job
        if self.stash is None:
            raise OSError("no stash file configured")
        if job["stash_id"]:
            self.stash.update(job["stash_id"], job["prompt"], job["target"])
        else:
            self.stash.add(job["prompt"], job["target"])
        self.end_job(msg or (f"not sent — stashed: {why}" if why else "stashed (S to see it)"),
                     err=bool(why or msg))

    def send_target(self):
        """The live session the prompt was written for, pinned by session id + pid; or a reason."""
        job = self.job
        same = [x for x in self.all if x.kind == "main" and x.sid == job["sid"]]
        if len(same) > 1:
            return None, "two live sessions share this session id"
        if not same or (job["pid"] is not None and same[0].pid != job["pid"]):
            return None, "the session ended (or restarted)"
        if not same[0].pane:
            return None, "the session has no tmux pane"
        return same[0], None

    def send_job(self, sleep=time.sleep):
        """Send with checks before every key: pane ownership and state, the box unchanged since
        the editor opened, the paste landed. Anything off: no Enter, the prompt goes to the stash."""
        job = self.job
        target, why = self.send_target()
        if why:
            return self.stash_job(why)
        pane, pid, io = target.pane, target.pid, self.io

        def check():
            return io.problem(pane, pid, strict=True)
        why = check()
        if why:
            return self.stash_job(why)
        box = io.box(pane)
        if box is None:
            return self.stash_job("the session isn't showing its input box")
        if job["box"] is None or box["lines"] != job["box"]["lines"]:
            return self.stash_job("the session's input changed since you opened the editor")
        if box["opaque"]:
            return self.stash_job("the session's input holds pasted text aipanel can't read")
        if box["text"] and not job["prefilled"]:   # the prompt doesn't include what's in the box
            return self.stash_job("the session's input isn't empty")
        key = submit_key(target)
        if key is None:
            if target.status == "busy":
                return self.stash_job(AGY_NO_QUEUE)
            key = "Enter"                     # idle: Enter sends in either agy mode
        if not clear_box(io, pane, sleep, keys=BOX_PROFILES[target.cli]["clear"]):
            return self.stash_job("couldn't clear the session's input box")
        why = check()
        if why:
            return self.stash_job(why)
        if not io.paste(pane, job["prompt"]):
            return self.stash_job("tmux paste failed")
        landed = None
        for _ in range(20):                   # wait until the paste shows up in the box
            sleep(0.05)
            landed = io.box(pane)
            if paste_landed(landed, job["prompt"]):
                break
        if not paste_landed(landed, job["prompt"]):
            return self.stash_job("the paste didn't show up in the input box as written"
                                  + (" (a dialog?)" if landed is None else
                                     "; the box may now hold part of it"))
        why = check()
        if why:
            return self.stash_job(why + f" (the prompt is typed in the box, {key} not pressed)")
        if not io.keys(pane, key):
            return self.stash_job(f"tmux send-keys {key} failed (the prompt is typed in the box)")
        for _ in range(20):                   # submitted: the box no longer holds the prompt
            sleep(0.05)
            after = io.box(pane)
            if after is not None and not paste_landed(after, job["prompt"]):
                break
        else:
            return self.stash_job(msg=f"{key} pressed but couldn't confirm it was submitted — check the "
                                      "session before resending (a copy is in the stash)")
        stash_id = job["stash_id"]
        # the job ends before the stash cleanup: a failing remove must not leave a job a second
        # ⏎ could send again
        self.end_job(f"sent to {target.label or target.project}" + (" (queued)" if target.status == "busy" else ""))
        if stash_id and self.stash is not None:
            try:
                self.stash.remove(stash_id)
            except Exception as e:
                self.say(f"sent, but couldn't remove it from the stash: {e}", True)

    def action_key(self, k):
        """The send / stash bar. Only ^C discards; q does nothing. Any failure keeps the file."""
        try:
            if k == "enter":
                self.send_job()
            elif k in ("s", "esc"):
                self.stash_job()
            elif k == "e":
                self.action = False
                self.job["before"] = file_state(self.job["path"])
                return ("edit", self.job["path"])
            elif k == "ctrl-c":
                self.end_job("discarded", err=False)
        except Exception as e:                # never lose the prompt, never crash
            path = self.job["path"] if self.job else "?"
            self.action = bool(self.job)
            self.say(f"error: {type(e).__name__}: {e} — your prompt is kept in {path}", True)
        return None

    def asks_list(self):
        return list(self.asks.values())

    def asks_layout(self, W, H):
        av = self.asks_open
        lines, av["pos"] = asks_view(self.asks_list(), W, H, av["sel"], time.time())
        ids = [p[0] for p in av["pos"]]
        if av["sel"] not in ids:
            av["sel"] = ids[0] if ids else None
            lines, av["pos"] = asks_view(self.asks_list(), W, H, av["sel"], time.time())
        self.asize = (W, H)
        return lines

    def ask_out_layout(self, W, H):
        ao = self.ask_out
        a = self.asks.get(ao["id"])
        if a is None:
            self.ask_out = None
            return [" " * W] * H
        lines, ao["n"], used = ask_output(a, W, H, ao["top"], time.time())
        if ao["top"] is not None:
            ao["top"] = used
        ao["h"] = max(1, H - 1)
        return lines

    def delete_ask(self, a):
        def go():
            try:
                (self.ask_store or AskStore()).delete(a.id)
                self.asks.pop(a.id, None)
                self.ask_out = None
                self.say("ask deleted")
            except Exception as e:
                self.say(f"couldn't delete: {e}", True)
        self.confirm = ("delete this ask?", go)

    def asks_key(self, k):
        av = self.asks_open
        a = self.asks.get(av["sel"]) if av["sel"] else None
        if k in ("asks", "esc", "quit"):
            self.asks_open = None
        elif k in ("up", "down", "left", "right"):
            self.asks_layout(*getattr(self, "asize", self.size))
            if av["pos"]:
                av["sel"] = card_move(av["pos"], av["sel"], k)
        elif k == "enter" and a:
            self.ask_out = {"id": a.id, "top": None, "n": 0, "h": 20}
        elif k == "x" and a and self.runner:
            self.runner.stop(a)
        elif k == "d" and a:
            if a.status == "running":
                return self.say("stop it first (x)", True)
            self.delete_ask(a)
        return None

    def ask_out_key(self, k):
        ao = self.ask_out
        a = self.asks.get(ao["id"])
        n, h = ao.get("n", 0), ao.get("h", 20)
        last_top = max(0, n - h)
        top = last_top if ao["top"] is None else ao["top"]
        step = {"up": -1, "down": 1, "pgup": -max(1, h - 2), "pgdn": max(1, h - 2)}
        if k in ("esc", "quit"):
            self.ask_out = None
        elif k in step:
            top = max(0, min(last_top, top + step[k]))
            ao["top"] = None if top >= last_top else top      # at the end: follow the tail again
        elif k == "g":
            ao["top"] = 0
        elif k == "G":
            ao["top"] = None
        elif k == "o" and a:
            with a.lock:
                return ("pager_text", a.text or "")
        elif k == "y" and a:
            ok, msg = copy_to_clipboard(a.text or "")
            self.say(msg, not ok)
        elif k == "x" and a and self.runner:
            self.runner.stop(a)
        elif k == "d" and a:
            if a.status == "running":
                return self.say("stop it first (x)", True)
            self.delete_ask(a)
        return None

    def stash_layout(self, W, H):
        sv = self.stash_open
        entries = self.stash.load() if self.stash else []
        alive = {t.sid for t in self.all if t.kind == "main" and t.sid}
        lines, sv["pos"] = stash_view(entries, alive, W, H, sv["sel"], time.time())
        ids = [p[0] for p in sv["pos"]]
        if sv["sel"] not in ids:
            sv["sel"] = ids[0] if ids else None
            lines, sv["pos"] = stash_view(entries, alive, W, H, sv["sel"], time.time())
        self.ssize = (W, H)
        return lines

    def stash_key(self, k):
        sv = self.stash_open
        entries = {e["id"]: e for e in (self.stash.load() if self.stash else [])}
        e = entries.get(sv["sel"])
        if k in ("stash", "esc", "quit"):
            self.stash_open = None
        elif k in ("up", "down", "left", "right"):
            self.stash_layout(*getattr(self, "ssize", self.size))
            if sv["pos"]:
                sv["sel"] = card_move(sv["pos"], sv["sel"], k)
        elif k == "enter" and e:
            target = next((t for t in self.all if t.kind == "main" and t.sid == e.get("sid")), None)
            if target is None:
                return self.say("that session ended: press a to send it to the agent you had selected", True)
            return self.start_prompt(target, e["text"], e["id"])
        elif k == "a" and e:
            t = sv.get("agent")
            if t is None:
                return self.say("no agent was selected", True)
            return self.start_prompt(t, e["text"], e["id"])
        elif k == "d" and e:
            def delete():
                try:
                    self.stash.remove(e["id"])
                    self.say("stash deleted")
                except Exception as err:
                    self.say(f"couldn't delete: {type(err).__name__}: {err}", True)
            self.confirm = ("delete this stash?", delete)
        return None

    def key(self, k):
        """Handle one key; returns "quit" when the app should exit, ("pager", text) or ("edit", path)."""
        if self.confirm:
            q, fn = self.confirm
            self.confirm = None
            if k == "y":
                fn()
            return None
        if self.action:
            return self.action_key(k)
        if self.stash_open is not None:
            return self.stash_key(k)
        if self.ask_out is not None:
            return self.ask_out_key(k)
        if self.asks_open is not None:
            return self.asks_key(k)
        if k == "ctrl-c":
            return "quit"
        if self.picker is not None:
            return self.picker_key(k)
        if k == "prompt":
            t = self.files["tile"] if self.files is not None else (
                self.tiles[min(self.sel, len(self.tiles) - 1)] if self.tiles else None)
            return self.start_prompt(t) if t else None
        if k == "stash":
            self.stash_open = {"sel": None, "pos": [], "agent": self.tiles[min(self.sel, len(self.tiles) - 1)]
                               if self.tiles else None}
            return None
        if k == "a":
            t = self.files["tile"] if self.files is not None else (
                self.tiles[min(self.sel, len(self.tiles) - 1)] if self.tiles else None)
            return self.start_ask(t) if t else None
        if k == "asks":
            self.asks_open = {"sel": None, "pos": []}
            return None
        if self.files is not None:
            return self.files_key(k)
        if k == "esc" and self.zoom is not None:
            self.zoom = None
            return None
        if k in ("quit", "esc"):
            return "quit"
        if k == "files" and self.tiles:
            self.open_files(self.tiles[min(self.sel, len(self.tiles) - 1)])
            return None
        if k == "filter":
            names = [f["name"] for f in self.filters]
            active = [f["name"] for f in self.active if f["name"] in names]
            # a combination opens ticked; a single filter just puts the cursor on it, so
            # moving + Enter picks another one as before
            self.ticks = active if len(active) > 1 else []
            self.picker = names.index(active[0]) if active else 0
            if self.filter_err:
                self.say(self.filter_err, True)
        elif k == "tree":
            self.view = "tree" if self.view == "grid" else "grid"
            self.zoom = None
            self.refresh()                    # the grid needs fresh screen captures
        elif k == "tab" and self.view == "grid":
            self.zoom = None if self.zoom is not None else (self.tiles[self.sel].id if self.tiles else None)
        elif k in ("up", "down", "left", "right") and self.zoom is not None and self.tiles:
            self.sel = (min(self.sel, len(self.tiles) - 1) + (-1 if k in ("left", "up") else 1)) % len(self.tiles)
            self.sel_id = self.zoom = self.tiles[self.sel].id
        elif k in ("up", "down", "left", "right") and self.view == "tree":
            if self.tiles:                    # positions of the current tiles (keys may precede a redraw)
                _, self.card_pos = cards_view(self.tiles, self.size[0], self.size[1], self.sel)
                self.sel = min(card_move(self.card_pos, self.sel, k), len(self.tiles) - 1)
                self.sel_id = self.tiles[self.sel].id
        elif k in ("up", "down", "left", "right"):
            W, H = self.size
            self.rects = tile_rects(len(self.tiles), W, H, *choose_layout(len(self.tiles), W, H))
            self.sel = move(self.rects, self.sel, k)
            if self.tiles:
                self.sel = min(self.sel, len(self.tiles) - 1)
                self.sel_id = self.tiles[self.sel].id
        elif k == "enter" and self.tiles:
            return self.jump(self.tiles[min(self.sel, len(self.tiles) - 1)])
        return None

    def picker_key(self, k):
        """Filter picker: space ticks, Enter applies the ticked ones (or the one under the cursor
        when none is ticked), c clears the ticks, Esc / f / q close."""
        if k == "up":
            self.picker = max(0, self.picker - 1)
        elif k == "down":
            self.picker = min(len(self.filters) - 1, self.picker + 1)
        elif k == "space":
            name = self.filters[self.picker]["name"]
            if not self.filters[self.picker]["match"]:   # ticking "All" = no ticks
                self.ticks = []
            elif name in self.ticks:
                self.ticks.remove(name)
            else:
                self.ticks.append(name)
        elif k == "c":
            self.ticks = []
        elif k == "enter":
            chosen = [f for f in self.filters if f["name"] in self.ticks] or [self.filters[self.picker]]
            self.set_filters(chosen, save=True)
            self.picker = None
        elif k in ("esc", "filter", "quit"):
            self.picker = None
        return None

    def say(self, msg, err=False):
        self.msg, self.msg_err, self.msg_until = msg, err, time.time() + 6

    def jump(self, t):
        if not t.pane:
            return self.say("no tmux pane for this session", True)
        owner = self.main_of(t) if t.kind == "sub" else t
        problem = self.io.problem(t.pane, owner.pid if owner else None, strict=False) if owner else \
            "its session is gone"
        if problem:
            return self.say(f"not jumping: {problem}", True)
        cmd = self.tmux + ["switch-client"] + (["-c", self.tmux_client] if self.tmux_client else []) + ["-t", t.pane]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=3)
        except Exception as e:
            return self.say(f"tmux failed: {e}", True)
        if p.returncode:
            err = p.stderr.strip() or f"exit {p.returncode}"
            if not os.environ.get("TMUX"):
                err += " (not inside tmux?)"
            return self.say(f"jump to {t.pane} failed: {err}", True)
        self.say(f"jumped to {t.pane}")
        return "quit" if self.quit_on_jump else None


def run_tty(app, interval):
    fd_in, out = sys.stdin.fileno(), sys.stdout.buffer
    old = termios.tcgetattr(fd_in)
    rpipe, wpipe = os.pipe()
    os.set_blocking(wpipe, False)
    os.set_blocking(rpipe, False)
    signal.signal(signal.SIGWINCH, lambda *a: None)
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
    ctrl_c = []

    def on_int(*a):                         # Ctrl+C: a key for the action bar, else quit
        if app.action or app.confirm:
            ctrl_c.append(1)
        else:
            raise KeyboardInterrupt
    signal.signal(signal.SIGINT, on_int)
    old_wake = signal.set_wakeup_fd(wpipe)

    def wake():                             # reader threads: redraw soon
        try:
            os.write(wpipe, b"w")
        except OSError:
            pass
    app.wake = wake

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
                if ctrl_c:                  # Ctrl+C while the action bar / a confirm was showing
                    ctrl_c.clear()
                    app.key("ctrl-c")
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
                    res = app.key(k)
                    while isinstance(res, tuple) and res[0] == "edit":
                        rc, err = suspended(fd_in, old, out, lambda: run_editor(res[1]))
                        res = app.after_edit(rc or 0, err)
                        redraw = True
                    if res == "quit":
                        return
                    if isinstance(res, tuple) and res[0] == "pager":
                        suspended(fd_in, old, out, lambda: run_pager(res[1]))
                        redraw = True
                    if isinstance(res, tuple) and res[0] == "pager_text":
                        suspended(fd_in, old, out, lambda: subprocess.run(
                            os.environ.get("PAGER") or "less -R", shell=True,
                            input=res[1].encode("utf-8", "replace"), env=pager_env()))
                        redraw = True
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


def git_pager():
    """The pager git itself would use (GIT_PAGER, core.pager, PAGER, less), e.g. delta."""
    try:
        p = subprocess.run(["git", "var", "GIT_PAGER"], capture_output=True, text=True, timeout=3)
        cmd = p.stdout.strip() if p.returncode == 0 else ""
    except Exception:
        cmd = ""
    return cmd if cmd and cmd != "cat" else "less -R"


def pager_env(env=None):
    """Like git: LESS defaults are set when unset, but without F (quit if one screen) so a short
    diff doesn't flash and vanish; delta gets a pager that stays open."""
    env = dict(os.environ if env is None else env)
    env.setdefault("LESS", "RX")
    env.setdefault("LV", "-c")
    if "DELTA_PAGER" not in env and "BAT_PAGER" not in env:
        env["DELTA_PAGER"] = "less -R"
    return env


def run_pager(text):
    """Show a diff through the user's git pager, run by the shell like git does."""
    return subprocess.run(git_pager(), shell=True, input=text.encode("utf-8", "replace"), env=pager_env())


def suspended(fd_in, cooked, out, fn):
    """Run fn (less, the editor) on the normal screen with the terminal as it was, then come back.
    Ctrl+C meanwhile belongs to the child, not to aipanel."""
    out.write(b"\x1b[0m\x1b[?7h\x1b[?25h\x1b[?1049l")
    out.flush()
    termios.tcsetattr(fd_in, termios.TCSADRAIN, cooked)
    old_int = signal.signal(signal.SIGINT, lambda *a: None)   # a handler (not SIG_IGN): reset on exec
    try:
        return fn(), None
    except Exception as e:
        return None, e
    finally:
        signal.signal(signal.SIGINT, old_int)
        tty.setcbreak(fd_in)
        out.write(b"\x1b[?1049h\x1b[?25l\x1b[?7l\x1b[2J")
        out.flush()


def run_editor(path):
    """Run $VISUAL / $EDITOR / vi on path; returns its exit status (raises if it can't start)."""
    cmd = os.environ.get("VISUAL") or os.environ.get("EDITOR") or "vi"
    return subprocess.run(shlex.split(cmd) + [path]).returncode


def parse_size(s):
    m = re.fullmatch(r"\s*(\d+)\s*[xX]\s*(\d+)\s*", s or "")
    if not m or int(m.group(1)) < 1 or int(m.group(2)) < 1:
        raise argparse.ArgumentTypeError(f"expected COLSxROWS like 200x50, got {s!r}")
    return int(m.group(1)), int(m.group(2))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--claude-dir", default=os.path.expanduser("~/.claude"))
    ap.add_argument("--codex-dir", default=CODEX_DIR, help=f"Codex home (default {CODEX_DIR})")
    ap.add_argument("--agy-dir", default=AGY_DIR, help=f"agy (Antigravity CLI) dir (default {AGY_DIR})")
    ap.add_argument("--no-codex", action="store_true", help="don't show Codex sessions")
    ap.add_argument("--no-agy", action="store_true", help="don't show agy sessions")
    ap.add_argument("--tmux-socket", help="tmux server socket path (tmux -S); default: plain tmux")
    ap.add_argument("--once", action="store_true", help="print one frame to stdout and exit")
    ap.add_argument("--size", type=parse_size, help="COLSxROWS for --once (default: terminal size)")
    ap.add_argument("--interval", type=float, default=1.0)
    ap.add_argument("--filter", help="start with this filter (name, case-insensitive)")
    ap.add_argument("--filters-file", default=FILTERS_FILE, help=f"user filters (default {FILTERS_FILE})")
    ap.add_argument("--view", choices=("grid", "tree"), default="grid", help="start in this view (t toggles)")
    ap.add_argument("--files", metavar="TEXT", help="open the files view of the first agent whose name contains TEXT")
    ap.add_argument("--stash-file", default=STASH_FILE, help=f"prompt stash (default {STASH_FILE})")
    ap.add_argument("--state-file", default=STATE_FILE, help=f"remembered filters (default {STATE_FILE})")
    ap.add_argument("--asks-dir", default=ASKS_DIR, help=f"side questions (default {ASKS_DIR})")
    ap.add_argument("--claude-bin", default="claude", help="claude executable used for asks")
    ap.add_argument("--asks", action="store_true", help="open the asks view (A)")
    ap.add_argument("--stash", action="store_true", help="open the stash view (S)")
    ap.add_argument("--quit-on-jump", action="store_true",
                    help="exit after jumping to a pane (for tmux display-popup -E)")
    ap.add_argument("--client", help="tmux client for switch-client -c")
    a = ap.parse_args(argv)
    tmux_cmd = ["tmux"] + (["-S", a.tmux_socket] if a.tmux_socket else [])
    gpu = GpuSampler()
    metrics = Metrics(ProcSampler(), gpu)
    src = Source(a.claude_dir, tmux_cmd, codex_dir=None if a.no_codex else a.codex_dir,
                 agy_dir=None if a.no_agy else a.agy_dir)
    app = App(src, tmux_cmd, a.filters_file, a.view, metrics,
              quit_on_jump=a.quit_on_jump, tmux_client=a.client)
    app.stash = Stash(a.stash_file)
    app.ask_store, app.claude_bin = AskStore(a.asks_dir), a.claude_bin
    app.asks = {x.id: x for x in app.ask_store.load()}
    if a.once:
        gpu.poll()                            # one synchronous GPU sample
        metrics.proc.sample()                 # CPU needs two samples
        time.sleep(0.3)
    else:
        gpu.start()
    app.refresh()
    if a.filter:                              # overrides the remembered ticks; "A+B" ticks both
        chosen = []
        for name in [n.strip() for n in a.filter.split("+") if n.strip()]:
            f = app.find_filter(name)
            if not f:
                ap.error(f"unknown filter {name!r}; available: " + ", ".join(x["name"] for x in app.filters))
            chosen.append(f)
        app.set_filters(chosen)
    else:
        app.restore_filters(load_state(a.state_file))
    app.state_path = a.state_file
    if a.files:
        want = a.files.lower()
        hit = next((t for t in app.tiles if want in strip_ansi(" ".join(
            [t.label or "", t.text or "", t.project or "", t.title or ""])).lower()), None)
        if not hit:
            ap.error(f"no agent matches {a.files!r}")
        app.sel, app.sel_id = app.tiles.index(hit), hit.id
        app.open_files(hit)
    if a.stash:
        app.key("stash")
    if a.asks:
        app.key("asks")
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
