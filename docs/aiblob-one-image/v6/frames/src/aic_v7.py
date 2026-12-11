"""aic frames, round 2: the same content as aic_v6.py, laid out for reading (the user's notes in GRAMMAR.md).

The map is a storyboard: a grid of cells, one per frame, each read left to right and starting at its figure
(the cause): a blob, a call, a file. Captures come after, cropped to the line that matters, each under a header of
at most 3 words. Recurring figures (the worker's pane, compiler.py, the hook) tie the frames together.
WATCH=b (default): "Watch it" is one frame, transcript -> aic watch -> trace.jsonl -> history view.
WATCH=a: two frames, "Start watching" (:Aic -> aic status -> aic watch) and "Trace builds".
Captures: v7 scratch shots (capture_aic.py and friends; no model was called).
"""
import json
import os
import re
import sys
from pathlib import Path

import flask_v6 as fv
from flask_v6 import Tagged, at, chip, crystal, embed, grey, nm, road, side, station
from organism import Fig, PAL, HUES
from aic_v6 import crop, put, pane, bar, ticks

fv.SHOTS = Path("/tmp/claude-1000/s/176561046379/scratchpad/v7/shots")
CW, CH, GAP = 2400, 1300, 60
COLS = 3
GOLD, CREAM, PINK = "#ffcf5c", PAL["vessel"], HUES["err"]
LUA, CLI, HOOK, WATCH, COMP, TEST = HUES["page"], HUES["core"], HUES["gate"], HUES["data"], HUES["test"], HUES["test"]
WORKER, DESK, SRC, INK = "#ff8a5c", "#9dbcff", HUES["view"], PAL["ink"]
S = 34  # label size: a 2400-px cell renders at 0.57 for the smallest reader, 34 px -> 19 px
SPLIT = os.environ.get("WATCH", "b") == "a"

# cell index -> (step id, title)
CELLS = [
    (1, "Run it"), (2, "Set up"), (3, "Backend parts"),
    (4, "Editor parts"), (5, "Worker works"), (6, "Watch it"),
    (7, "Write a doc"), (8, "Ask it"), (9, "Steer it"),
    (10, "Hold it"), (11, "Docs guard"), (12, "Files kept"),
    (13, "Records"), (14, "At once"), (15, "One file"),
    (16, "Ways in"), (17, "Start watching"),
]
if SPLIT:  # (a): start watching, then the trace builds
    ORDER_IDS = [1, 2, 3, 4, 5, 17, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16]
    TITLES = {6: "Trace builds"}
else:
    ORDER_IDS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16]
    TITLES = {}
ORDER = {sid: i for i, sid in enumerate(ORDER_IDS, 1)}
W, H = COLS * CW + (COLS - 1) * GAP, 6 * CH + 5 * GAP


def origin(sid):
    i = [c[0] for c in CELLS].index(sid)
    return (i % COLS) * (CW + GAP), (i // COLS) * (CH + GAP)


def node(f, x, y, kind, name, pic=None, r=95, sub=None, ring=False):
    """A figure: a blob in the hue of its kind, an icon, its name under it, a grey note under that."""
    f.organ(x, y, 0, kind, r=r, seed=int(x + y) % 50, ring=ring)
    if pic:
        f.pic(pic, x, y - 6, r * .9)
    nm(f, name, x, y + r + 50, size=40, fill=HUES[kind])
    if sub:
        grey(f, sub, x, y + r + 105, size=32)


def flow(f, step, pts, color=CREAM, width=20):
    with at(f, road=step):
        road(f, pts, color, width=width, step=100, arrow=True)


def cap(f, header, im, x, y, k, frame="#33424d", color=INK):
    """A capture under its header (at most 3 words)."""
    chip(f, header, x + 4, y - 22, size=30, fill=color, anchor="start")
    return put(f, im, x, y, k, frame=frame)


def file_label(f, name, role, x, y, col, size=30):
    """One label: a file name (mono) and its role in two words; a small shape in front."""
    f.layers["bone"].append(f'<rect x="{x - 34}" y="{y - 22}" width="20" height="26" rx="4" fill="{col}" fill-opacity=".85"/>')
    f.layers["label"].append(
        f'<text class="lit" x="{x}" y="{y}" font-size="{size}" xml:space="preserve">'
        f'<tspan fill="{col}">{esc(name)}</tspan><tspan fill="{PAL["dim"]}">  {esc(role)}</tspan></text>')


def esc(t):
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def head(f, s, x, y, col, size=36):
    nm(f, s, x, y, size=size, fill=col, anchor="start", cls="nm")


def build():
    f = Fig("Review an AI while it works", W, H)
    f.steps, f.road = "", None
    f.defs.append('<filter id="dim"><feComponentTransfer><feFuncR type="linear" slope=".74"/><feFuncG type="linear" slope=".77"/>'
                  '<feFuncB type="linear" slope=".81"/></feComponentTransfer></filter>')
    f.title_xy = (430, 120)
    f.title_size = 84
    f.layers = {k: Tagged(f) for k in ("bg", "ext", "body", "organ", "vessel", "bone", "wound", "pic", "label")}

    # ---------------------------------------------------------------- 1. run it
    with at(f, 1):
        f.terminal(110, 330, s=1.35)
        f.vessel([(160, 330), (2280, 330)], width=6, chevrons=False, glow=False, color=GOLD)
        chip(f, "/path/to/aic/bin/aic init", 560, 340, size=S)
        chip(f, "claude", 1090, 340, size=S)
        grey(f, "in tmux", 1090, 410, size=32)
        chip(f, "require('aic').setup({})", 1640, 340, size=30)
        chip(f, ":Aic", 2230, 340, size=S)
        grey(f, "aic  AI compiler", 1650, 200, size=36)
        f.pic("📦", 140, 600, 60)
        grey(f, "Python 3.8+ stdlib", 220, 615, size=32, anchor="start")
        grey(f, "tmux  Neovim 0.10+", 220, 680, size=32, anchor="start")
        chip(f, "python3 -m unittest discover -s aic/tests", 220, 860, size=30, anchor="start")
        chip(f, "nvim --headless -l tests/smoke.lua", 220, 960, size=30, anchor="start")
        node(f, 1950, 700, "test", "tests/", "✅", r=110)
        cap(f, "results", crop("t-unittest", [(2, 2), (4, 4)]), 1760, 1030, .5, frame="#4b3f6b")
        put(f, crop("t-smoke", [(3, 3)]), 1760, 1170, .5, frame="#4b3f6b")

    # ---------------------------------------------------------------- 2. set up: init, the hooks, the worker registers
    ox, oy = origin(2)
    with at(f, 2):
        node(f, ox + 260, oy + 420, "core", "bin/aic", "🧱", r=90)
        chip(f, "aic init", ox + 260, oy + 270, size=S)
        node(f, ox + 900, oy + 270, "store", ".aic/", "📁", r=70)
        node(f, ox + 1500, oy + 420, "gate", "8 hooks", "🪝", r=70)
        grey(f, ".claude/", ox + 1500, oy + 300, size=30)
        cap(f, "settings.local.json", crop("t-hooks", [(1, 8)]), ox + 1720, oy + 230, .55, frame="#6b5a2a", color=HOOK)
        pane(f, ox + 80, oy + 800, 360, 300)
        f.pic("🤖", ox + 260, oy + 950, 90)
        grey(f, "worker starts", ox + 260, oy + 1160, size=32)
        node(f, ox + 920, oy + 950, "gate", "bin/aic-hook", "🪝", r=80)
        chip(f, "SessionStart", ox + 650, oy + 920, size=30, fill=HOOK)
        cap(f, "worker record", crop("t-worker", [(10, 11), (13, 13)]), ox + 1250, oy + 900, .55, frame="#6b5a2a", color=HOOK)
    flow(f, 2, [(ox + 360, oy + 380), (ox + 600, oy + 290), (ox + 820, oy + 270)], GOLD)
    flow(f, 2, [(ox + 360, oy + 440), (ox + 900, oy + 440), (ox + 1420, oy + 420)], GOLD)
    flow(f, 2, [(ox + 450, oy + 950), (ox + 830, oy + 950)], WORKER)
    flow(f, 2, [(ox + 1010, oy + 950), (ox + 1230, oy + 950)], WORKER)

    # ---------------------------------------------------------------- 3. backend parts (aic/aic/*.py), by role
    ox, oy = origin(3)
    with at(f, 3):
        nm(f, "aic/aic/*.py", ox + 600, oy + 230, size=40, fill=CLI, anchor="start", cls="fn")
        groups = [
            ("commands", CLI, [("cli.py", "command line"), ("worker.py", "worker commands"), ("history.py", "past prompts"),
                               ("usage.py", "cost tracking")]),
            ("trace", WATCH, [("watch.py", "trace builder"), ("transcript.py", "transcript parser")]),
            ("gate", HOOK, [("hook.py", "worker gate")]),
            ("compiler", COMP, [("compiler.py", "compiler Claude"), ("compiler_prompts.py", "its templates"),
                                ("fixes.py", "doc fixes"), ("sources.py", "one-file compile")]),
            ("shared", DESK, [("paths.py", "file helpers"), ("docs.py", "doc names"), ("prompts.py", "submit templates"),
                              ("anchors.py", "@anchor links")]),
        ]
        cols = [(ox + 120, oy + 360, groups[0]), (ox + 120, oy + 780, groups[1]), (ox + 120, oy + 1080, groups[2]),
                (ox + 1260, oy + 360, groups[3]), (ox + 1260, oy + 780, groups[4])]
        for x, y, (g, col, files) in cols:
            head(f, g, x - 40, y, col)
            for j, (n, role) in enumerate(files):
                file_label(f, n, role, x + 20, y + 60 + j * 52, col)

    # ---------------------------------------------------------------- 4. editor parts (nvim/lua/aic/*.lua), by role
    ox, oy = origin(4)
    with at(f, 4):
        nm(f, "nvim/lua/aic/*.lua", ox + 600, oy + 230, size=40, fill=LUA, anchor="start", cls="fn")
        groups = [
            ("setup", CLI, [("init.lua", "setup, keymaps"), ("config.lua", "options"), ("state.lua", "session state"),
                            ("backend.lua", "runs aic"), ("util.lua", "helpers")]),
            ("views", LUA, [("view.lua", "one window"), ("trace.lua", "history view"), ("chat.lua", "questions view"),
                            ("doc.lua", "docs"), ("usage.lua", "usage winbars"), ("status.lua", "statusline")]),
            ("actions", COMP, [("submit.lua", "submit preview"), ("ask.lua", "ask float"), ("fix.lua", "fix picker"),
                               ("anchors.lua", "anchor jumps"), ("blame.lua", "AI blame"), ("human.lua", "human edits")]),
        ]
        for (x, y, (g, col, files)) in [(ox + 120, oy + 360, groups[0]), (ox + 860, oy + 360, groups[1]),
                                        (ox + 1640, oy + 360, groups[2])]:
            head(f, g, x - 40, y, col)
            for j, (n, role) in enumerate(files):
                file_label(f, n, role, x + 20, y + 60 + j * 52, col, size=28)

    # ---------------------------------------------------------------- 5. worker works: its edit lands in its transcript
    ox, oy = origin(5)
    with at(f, 5):
        pane(f, ox + 90, oy + 420, 380, 360)
        f.pic("🤖", ox + 280, oy + 600, 110)
        grey(f, "Claude Code", ox + 280, oy + 860, size=S)
        grey(f, "tmux pane", ox + 280, oy + 920, size=30)
        chip(f, "Edit app.py", ox + 760, oy + 560, size=S, fill=WORKER)
        cap(f, "worker's edit", crop("n-app", [(3, 8)], 0, 30), ox + 620, oy + 660, .62, frame=WORKER, color=WORKER)
        node(f, ox + 1500, oy + 600, "api", "transcript", "📜", r=90, sub="by Claude Code")
        chip(f, "~/.claude/projects/…/<sid>.jsonl", ox + 1500, oy + 1010, size=28, fill=WORKER)
    flow(f, 5, [(ox + 470, oy + 600), (ox + 600, oy + 600)], WORKER)
    flow(f, 5, [(ox + 1060, oy + 600), (ox + 1390, oy + 600)], WORKER)

    # ---------------------------------------------------------------- 6. watch it: transcript -> aic watch -> trace -> history
    ox, oy = origin(6)
    with at(f, 6):
        f.pic("📜", ox + 150, oy + 560, 80)
        grey(f, "transcript", ox + 150, oy + 660, size=32)
        node(f, ox + 640, oy + 560, "data", "aic watch", "🔁", r=110, sub="every 0.3 s")
        grey(f, "watch.py", ox + 640, oy + 360, size=32)
        if not SPLIT:
            chip(f, ":Aic", ox + 640, oy + 880, size=S, fill=LUA)
            grey(f, "starts it", ox + 640, oy + 950, size=30)
        node(f, ox + 1190, oy + 560, "data", "trace.jsonl", "🧾", r=80)
        cap(f, "worker activity", crop("t-trace", [(2, 2)]), ox + 960, oy + 800, .55, frame="#2f5d66", color=WATCH)
        cap(f, "history view", crop("n-trace", [(1, 2)], 0, 58), ox + 1440, oy + 520, .55, frame=LUA, color=LUA)
        nm(f, "aic://trace", ox + 1760, oy + 760, size=36, fill=LUA)
        f.pic("🧑‍💻", ox + 2250, oy + 900, 90)
    flow(f, 6, [(ox + 210, oy + 560), (ox + 520, oy + 560)], WORKER)
    flow(f, 6, [(ox + 760, oy + 560), (ox + 1100, oy + 560)], WATCH)
    flow(f, 6, [(ox + 1280, oy + 560), (ox + 1420, oy + 560)], WATCH)
    if SPLIT:  # 17. start watching: :Aic -> aic status -> aic watch
        ox, oy = origin(17)
        with at(f, 17):
            f.pic("🧑‍💻", ox + 150, oy + 600, 90)
            chip(f, ":Aic", ox + 380, oy + 600, size=S, fill=LUA)
            node(f, ox + 820, oy + 600, "page", "aic status", "📋", r=90, sub="which worker")
            node(f, ox + 1400, oy + 600, "data", "aic watch", "🔁", r=100, sub="one per project")
            cap(f, "watch.pid", crop("t-touched", [(2, 2)], 0, 6), ox + 1300, oy + 950, .7, frame="#2f5d66", color=WATCH)
            chip(f, "VimLeavePre", ox + 1950, oy + 560, size=30, fill=LUA)
            chip(f, "SIGTERM", ox + 1950, oy + 640, size=30, fill=WATCH)
        flow(f, 17, [(ox + 460, oy + 600), (ox + 720, oy + 600)], LUA)
        flow(f, 17, [(ox + 920, oy + 600), (ox + 1290, oy + 600)], LUA)

    # ---------------------------------------------------------------- 7. write a doc: doc -> :w -> compile -> claude -p -> diagnostics -> E
    ox, oy = origin(7)
    with at(f, 7):
        cap(f, "your doc", crop("n-doc", [(1, 4)], 4, 48), ox + 60, oy + 380, .62, frame=LUA, color=LUA)
        chip(f, ":w", ox + 800, oy + 470, size=S, fill=LUA)
        node(f, ox + 1080, oy + 470, "core", "compiler.py", "⚙️", r=85, sub="aic compile --doc")
        crystal(f, ox + 1560, oy + 470, 85, seed=33)
        f.pic("🧠", ox + 1560, oy + 465, 70)
        grey(f, "claude -p  sonnet", ox + 1560, oy + 610, size=32)
        grey(f, "read-only", ox + 1560, oy + 670, size=32)
        chip(f, "spec.md + trace.jsonl", ox + 1080, oy + 300, size=28, fill=CLI)
        node(f, ox + 2020, oy + 470, "store", "diagnostics", "🩺", r=75)
        cap(f, "in your doc", crop("n-doc", [(4, 4), (47, 47)], 0, 74), ox + 1380, oy + 880, .6, frame=LUA, color=LUA)
    flow(f, 7, [(ox + 680, oy + 470), (ox + 990, oy + 470)], LUA)
    flow(f, 7, [(ox + 1170, oy + 470), (ox + 1470, oy + 470)], COMP)
    flow(f, 7, [(ox + 1650, oy + 470), (ox + 1940, oy + 470)], COMP)
    flow(f, 7, [(ox + 2020, oy + 620), (ox + 2020, oy + 820)], DESK)

    # ---------------------------------------------------------------- 8. ask it: question -> compiler.py -> opus ask session -> answer -> chat.md
    ox, oy = origin(8)
    with at(f, 8):
        f.pic("🧑‍💻", ox + 120, oy + 470, 80)
        chip(f, "<leader>z?", ox + 120, oy + 600, size=S, fill=LUA)
        cap(f, "your question", crop("n-ask", [(47, 47)], 0, 44), ox + 60, oy + 760, .55, frame=LUA, color=LUA)
        node(f, ox + 620, oy + 470, "core", "compiler.py", "⚙️", r=85, sub="aic ask")
        crystal(f, ox + 1100, oy + 470, 85, seed=34)
        f.pic("🧠", ox + 1100, oy + 465, 70)
        grey(f, "ask session  opus", ox + 1100, oy + 610, size=32)
        grey(f, "read-only", ox + 1100, oy + 670, size=32)
        cap(f, "answer float", crop("n-ask", [(14, 15)], 15, 108), ox + 1400, oy + 360, .5, frame=LUA, color=LUA)
        node(f, ox + 1500, oy + 850, "store", "chat.md", "💬", r=70)
        cap(f, "questions log", crop("n-questions", [(1, 2), (4, 5)], 0, 60), ox + 1700, oy + 800, .5, frame=LUA, color=DESK)
    flow(f, 8, [(ox + 200, oy + 470), (ox + 530, oy + 470)], LUA)
    flow(f, 8, [(ox + 710, oy + 470), (ox + 1010, oy + 470)], COMP)
    flow(f, 8, [(ox + 1190, oy + 470), (ox + 1380, oy + 420)], COMP)
    flow(f, 8, [(ox + 1500, oy + 560), (ox + 1500, oy + 760)], DESK)

    # ---------------------------------------------------------------- 9. steer it: pick -> preview -> :w -> aic submit -> tmux -> worker
    ox, oy = origin(9)
    with at(f, 9):
        chip(f, "<leader>zs", ox + 160, oy + 480, size=S, fill=LUA)
        cap(f, "pick template", crop("n-submit-pick", [(46, 46)], 0, 46), ox + 60, oy + 620, .55, frame=LUA, color=LUA)
        cap(f, "preview", crop("n-preview", [(0, 4)], 0, 50), ox + 560, oy + 300, .55, frame=LUA, color=LUA)
        chip(f, ":w", ox + 820, oy + 700, size=S, fill=LUA)
        node(f, ox + 1220, oy + 700, "core", "worker.py", "⚙️", r=85, sub="aic submit")
        chip(f, "tmux send-keys", ox + 1620, oy + 600, size=30, fill=CLI)
        chip(f, "paste-buffer", ox + 1620, oy + 800, size=30, fill=CLI)
        pane(f, ox + 1900, oy + 520, 400, 360)
        f.pic("🤖", ox + 2100, oy + 700, 110)
        grey(f, "Claude Code", ox + 2100, oy + 940, size=32)
    flow(f, 9, [(ox + 300, oy + 480), (ox + 540, oy + 400)], LUA)
    flow(f, 9, [(ox + 820, oy + 560), (ox + 820, oy + 650)], LUA)
    flow(f, 9, [(ox + 880, oy + 700), (ox + 1130, oy + 700)], LUA)
    flow(f, 9, [(ox + 1310, oy + 700), (ox + 1890, oy + 700)], CLI)

    # ---------------------------------------------------------------- 10. hold it: hold file -> PreToolUse -> deny -> stops; continue resumes
    ox, oy = origin(10)
    with at(f, 10):
        chip(f, "<leader>zh", ox + 160, oy + 420, size=S, fill=LUA)
        grey(f, "aic hold", ox + 160, oy + 490, size=30)
        node(f, ox + 560, oy + 420, "gate", "hold", "✋", r=70, sub="one-shot file")
        f.pic("🤖", ox + 930, oy + 420, 70)
        grey(f, "next tool call", ox + 930, oy + 330, size=30)
        node(f, ox + 1300, oy + 420, "gate", "PreToolUse", "🪝", r=80, sub="hook.py")
        cap(f, "hook answer", crop("t-held", [(4, 5), (8, 8)]), ox + 1520, oy + 230, .5, frame="#6b5a2a", color=HOOK)
        f.pic("⏸️", ox + 2150, oy + 470, 80)
        grey(f, "turn ends", ox + 2150, oy + 560, size=30)
        chip(f, "<leader>zc", ox + 160, oy + 950, size=S, fill=LUA)
        grey(f, "aic continue", ox + 160, oy + 1020, size=30)
        chip(f, "Continue.", ox + 900, oy + 950, size=S, fill=CLI)
        grey(f, "typed in tmux", ox + 900, oy + 1020, size=30)
        f.pic("▶️", ox + 1600, oy + 950, 80)
        grey(f, "worker resumes", ox + 1600, oy + 1050, size=30)
    flow(f, 10, [(ox + 280, oy + 420), (ox + 480, oy + 420)], LUA)
    flow(f, 10, [(ox + 640, oy + 420), (ox + 880, oy + 420)], HOOK)
    flow(f, 10, [(ox + 980, oy + 420), (ox + 1210, oy + 420)], WORKER)
    flow(f, 10, [(ox + 1390, oy + 520), (ox + 2080, oy + 520)], HOOK)
    flow(f, 10, [(ox + 290, oy + 950), (ox + 760, oy + 950)], LUA)
    flow(f, 10, [(ox + 1040, oy + 950), (ox + 1530, oy + 950)], CLI)

    # ---------------------------------------------------------------- 11. docs guard: worker writes .aic/docs -> hook -> deny
    ox, oy = origin(11)
    with at(f, 11):
        pane(f, ox + 80, oy + 450, 340, 320)
        f.pic("🤖", ox + 250, oy + 610, 100)
        chip(f, "Write .aic/docs/spec.md", ox + 820, oy + 500, size=30, fill=WORKER)
        node(f, ox + 1400, oy + 610, "gate", "PreToolUse", "🪝", r=80, sub="hook.py")
        chip(f, "deny", ox + 1800, oy + 610, size=S, fill=HOOK)
        cap(f, "hook answer", crop("t-guard", [(6, 7)]), ox + 360, oy + 950, .5, frame="#6b5a2a", color=HOOK)
        grey(f, "the human's own", ox + 2050, oy + 700, size=30)
    flow(f, 11, [(ox + 420, oy + 610), (ox + 1310, oy + 610)], WORKER)
    flow(f, 11, [(ox + 1490, oy + 610), (ox + 1720, oy + 610)], HOOK)

    # ---------------------------------------------------------------- 12. files kept: who writes which file, each with what it is
    ox, oy = origin(12)
    with at(f, 12):
        nm(f, ".aic/", ox + 600, oy + 230, size=48, fill=DESK, anchor="start", cls="fn")
        Sx = "sessions/<sid>/"
        writers = [("Neovim", LUA, [("docs/spec.md", "your doc")]),
                   ("aic watch", WATCH, [(Sx + "trace.jsonl", "worker activity"), (Sx + "touched.json", "changed lines")]),
                   ("aic-hook", HOOK, [("workers/<sid>.json", "worker record"), (Sx + "control.jsonl", "control events")]),
                   ("aic hold/submit", CLI, [(Sx + "hold", "hold marker"), (Sx + "sent.spec.md", "last sent")]),
                   ("aic compile/ask", COMP, [(Sx + "diagnostics.spec.json", "compiler findings"),
                                              (Sx + "chat.md", "questions log"), (Sx + "state.json", "compiler sessions")])]
        y = oy + 360
        for wname, col, files in writers:
            chip(f, wname, ox + 340, y + 8, size=30, fill=col)
            for j, (n, role) in enumerate(files):
                yy = y + j * 56
                f.layers["vessel"].append(f'<path d="M{ox + 560},{y} L{ox + 700},{yy}" stroke="{col}" stroke-width="5" fill="none"/>')
                file_label(f, n, role, ox + 760, yy + 10, col, size=30)
            y += max(1, len(files)) * 56 + 50

    # ---------------------------------------------------------------- 13. records: what the key files hold
    ox, oy = origin(13)
    with at(f, 13):
        cap(f, "worker record", crop("t-worker", [(2, 2), (6, 6), (10, 11), (13, 13)]), ox + 60, oy + 230, .66,
            frame="#2f4566", color=HOOK)
        cap(f, "compiler sessions", crop("t-state", [(2, 5)]), ox + 1300, oy + 230, .62, frame="#2f4566", color=COMP)
        cap(f, "compiler findings", crop("t-diag", [(5, 5), (8, 13)]), ox + 60, oy + 700, .58, frame="#2f4566", color=COMP)
        cap(f, "worker activity", crop("t-trace", [(1, 3)]), ox + 1300, oy + 1000, .66, frame="#2f4566", color=WATCH)

    # ---------------------------------------------------------------- 14. at once: who runs in parallel (as round 1)
    ox, oy = origin(14)
    with at(f, 14):
        lanes = [("Neovim", LUA, "bar"), ("worker", WORKER, "bar"), ("aic watch", WATCH, "ticks"),
                 ("aic-hook", HOOK, "ticks2"), ("compile", COMP, "one"), ("ask", COMP, "one2")]
        for i, (lab, col, kind) in enumerate(lanes):
            y = oy + 330 + i * 140
            chip(f, lab, ox + 80, y + 12, size=S, fill=col, anchor="start")
            x0, x1 = ox + 480, ox + 2330
            if kind == "bar":
                bar(f, x0, x1, y, col, h=40)
            elif kind == "ticks":
                ticks(f, x0, x1, y, 60, col, w=14, h=40)
            elif kind == "ticks2":
                for x in (0.1, 0.3, 0.55, 0.72, 0.93):
                    bar(f, x0 + (x1 - x0) * x, x0 + (x1 - x0) * x + 44, y, col, h=40)
            elif kind == "one":
                bar(f, x0 + (x1 - x0) * .25, x0 + (x1 - x0) * .62, y, col, h=40)
            else:
                bar(f, x0 + (x1 - x0) * .45, x0 + (x1 - x0) * .8, y, col, h=40)

    # ---------------------------------------------------------------- 15. one file: the standalone compiler (as round 1)
    ox, oy = origin(15)
    with at(f, 15):
        f.pic("🧑‍💻", ox + 120, oy + 330, 70)
        chip(f, "aic compile app.py", ox + 220, oy + 340, size=S, anchor="start")
        cap(f, "rustc-style answer", crop("t-compile-file", [(1, 10)]), ox + 220, oy + 470, .6, frame=COMP, color=COMP)
        chip(f, "aic fix app.py", ox + 1700, oy + 340, size=S, anchor="start")
        grey(f, "git restore -p", ox + 1700, oy + 430, size=S, anchor="start")
        grey(f, "hunk picker", ox + 1700, oy + 510, size=S, anchor="start")
        grey(f, "shell  no worker", ox + 1700, oy + 700, size=S, anchor="start")
        nm(f, "sources.py", ox + 1950, oy + 900, size=44, fill=SRC)

    # ---------------------------------------------------------------- 16. ways in: every command and key (as round 1)
    ox, oy = origin(16)
    with at(f, 16):
        cap(f, "aic -h", crop("t-help", [(6, 6), (11, 30)]), ox + 40, oy + 260, .56, frame="#8a8470", color=CLI)
        cap(f, ":nmap <leader>z", crop("n-keys", [(14, 46)], 0, 64), ox + 1330, oy + 260, .4, frame=LUA, color=LUA)
        cap(f, "hook events", crop("t-hooks", [(1, 8)]), ox + 1900, oy + 260, .5, frame="#6b5a2a", color=HOOK)

    off = set(os.environ.get("FRAMES_OFF", "").split(","))
    frames = []
    for sid in ORDER_IDS:
        ox, oy = origin(sid)
        title = TITLES.get(sid) or dict(CELLS)[sid]
        frames.append({"step": ORDER[sid], "title": title, "rect": [ox, oy, CW, CH]})
    spec = {"extras": {k: k not in off for k in ("highlight", "title", "trace")}, "dim": 0.16, "faint": 0.14,
            "frames": frames}
    f.defs.append('<metadata id="frames">' + json.dumps(spec) + '</metadata>')
    return f


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "aic.svg"
    svg = build().svg()
    renum = lambda m: m.group(1) + " ".join(str(ORDER[int(k)]) for k in m.group(2).split() if int(k) in ORDER) + '"'
    svg = re.sub(r'(data-steps=")([\d ]+)"', renum, svg)
    svg = re.sub(r'(data-road=")(\d+)"', renum, svg)
    Path(out).write_text(svg)
    print("wrote", out)
