"""Round 6 for aic: the frame grammar (GRAMMAR.md) on an app that is not a web server. Facts: ../../../facts/aic.md.

aic's run path is a loop, not a request: the human in Neovim steers a coding Claude (the worker, in tmux); the
worker's transcript comes back through `aic watch` into the trace the human reads. The map draws that loop as a
ring, clockwise: the human's road along the top, delivery down the right, the worker's road along the bottom,
the trace back up the left. The `.aic/` files (the interface between all of them) sit inside the ring; the
read-only compiler Claude hangs off the top road. Below the ring: the standalone one-file path and the
processes that run at once. Captures: v7 scratch shots (capture_aic.py), real aic/Neovim output; the worker's
transcript and the compiler's answers are fixtures (no model was called).
"""
import json
import os
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw

import flask_v6 as fv
from flask_v6 import Tagged, at, chip, crystal, embed, grey, legs, nm, side, station
from organism import Fig, PAL, HUES

fv.SHOTS = Path("/tmp/claude-1000/s/176561046379/scratchpad/v7/shots")
W, H = 6600, 7440
GOLD, CREAM, O, PINK = "#ffcf5c", PAL["vessel"], HUES["api"], HUES["err"]
LUA, CLI, HOOK, WATCH, COMP, DESK, SRC, TEST = (HUES["page"], HUES["core"], HUES["gate"], HUES["data"], HUES["test"],
                                               HUES["store"], HUES["view"], HUES["test"])
WORKER = "#ff8a5c"
EXT = "#8794a3"


def lines_of(stem):
    return (fv.SHOTS / f"{stem}.txt").read_text().rstrip("\n").split("\n")


def crop(stem, rows=None, c0=0, c1=None):
    """Rows (by text line) of a genuine terminal or Neovim screen photographed from tmux; skipped rows become a
    grey '…' strip. Default: every line but a trailing shell prompt."""
    im = Image.open(fv.SHOTS / f"{stem}.png").convert("RGB")
    txt = lines_of(stem)
    if rows is None:
        n = len(txt) - (1 if txt and txt[-1].strip() == "$" else 0)
        rows = [(0, n - 1)]
    if c1 is None:
        c1 = max(len(txt[i]) for a, b in rows for i in range(a, b + 1)) + 1
    lh, top, cw, left = 48.28, 20, 20.4, 28
    parts = [im.crop((max(0, int(left + c0 * cw) - 6), int(top + a * lh), min(im.width, int(left + c1 * cw) + 6),
                      int(top + (b + 1) * lh))) for a, b in rows]
    gap = 30
    out = Image.new("RGB", (max(p.width for p in parts), sum(p.height for p in parts) + gap * (len(parts) - 1)),
                    (11, 17, 23))
    d = ImageDraw.Draw(out)
    y = 0
    for i, p in enumerate(parts):
        out.paste(p, (0, y))
        y += p.height
        if i < len(parts) - 1:
            for j in range(3):
                d.ellipse((36 + j * 14 - 3, y + gap // 2 - 3, 36 + j * 14 + 3, y + gap // 2 + 3), fill=(93, 107, 120))
            y += gap
    return out


nvim = lambda stem, rows, c0=0, c1=120: crop(stem, rows, c0, c1)


def put(f, im, x, y, k=.6, frame="#33424d", **kw):
    """A capture drawn at scale k of its raw (2x) pixels."""
    return embed(f, im, x, y, int(im.width * k), frame=frame, **kw)


def pane(f, x, y, w, h, color=WORKER):
    """A tmux pane: a dark terminal box (the worker's home)."""
    f.layers["organ"].append(
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="#05090c" stroke="{color}" stroke-width="5"/>'
        f'<rect x="{x}" y="{y}" width="{w}" height="34" rx="14" fill="{color}" fill-opacity=".35"/>')


def ticks(f, x0, x1, y, every, color, w=10, h=34):
    for x in range(int(x0), int(x1), every):
        f.layers["bone"].append(f'<rect x="{x}" y="{y - h / 2}" width="{w}" height="{h}" rx="3" fill="{color}"/>')


def bar(f, x0, x1, y, color, h=34):
    f.layers["bone"].append(f'<rect x="{x0}" y="{y - h / 2}" width="{x1 - x0}" height="{h}" rx="{h / 2}" fill="{color}"/>')


# step id, title (<= 3 words), rect; in frame order
FRAMES = [
    (1, "Run it", (0, 0, 2360, 1100)),
    (2, "Set up", (2330, 0, 2500, 1100)),
    (14, "Its parts", (0, 6420, 2380, 1000)),
    (4, "Watch it", (0, 2180, 3300, 1520)),
    (5, "Write a doc", (100, 1120, 2250, 1100)),
    (6, "Ask it", (2150, 1120, 1850, 1180)),
    (7, "Steer it", (3330, 1040, 3270, 1580)),
    (3, "Worker works", (3200, 1880, 3400, 1820)),
    (8, "Hold it", (3150, 2700, 3100, 1360)),
    (9, "Files kept", (1150, 1930, 3700, 1150)),
    (12, "Records", (0, 5180, 2700, 1230)),
    (10, "At once", (3020, 4280, 3580, 840)),
    (11, "One file", (0, 4280, 2700, 860)),
    (13, "Ways in", (2760, 5180, 2560, 1000)),
]
ORDER = {sid: i for i, (sid, _, _) in enumerate(FRAMES, 1)}
S = 38  # label size in the ring (frames there are ~3000 map px wide)


def build():
    f = Fig("Review an AI while it works", W, H)
    f.steps, f.road = "", None
    f.defs.append('<filter id="dim"><feComponentTransfer><feFuncR type="linear" slope=".74"/><feFuncG type="linear" slope=".77"/>'
                  '<feFuncB type="linear" slope=".81"/></feComponentTransfer></filter>')
    f.title_xy = (430, 120)
    f.title_size = 84
    f.layers = {k: Tagged(f) for k in ("bg", "ext", "body", "organ", "vessel", "bone", "wound", "pic", "label")}
    XL, XR, YT, YB = 500, 5600, 1350, 3450

    # ================================================= the project's own code (the ring's skin)
    f.membrane([(XL - 120, YT - 130), (3000, YT - 150), (XR + 110, YT - 130), (XR + 130, 2700), (XR + 110, 4150),
                (3000, 4200), (XL - 120, 4150), (XL - 150, 2700)])

    # ================================================= 1. run it
    with at(f, 1):
        f.terminal(110, 300, s=1.35)
        f.vessel([(160, 300), (2200, 300)], width=6, chevrons=False, glow=False, color=GOLD)
        chip(f, "/path/to/aic/bin/aic init", 560, 310, size=34)
        chip(f, "claude", 1080, 310, size=36)
        grey(f, "in tmux", 1080, 385, size=34)
        chip(f, "require('aic').setup({})", 1620, 310, size=32)
        chip(f, ":Aic", 2210, 310, size=36)
        f.pic("📦", 140, 560, 60)
        grey(f, "Python 3.8+ stdlib", 220, 575, size=34, anchor="start")
        grey(f, "tmux  Neovim 0.10+", 220, 645, size=34, anchor="start")
        chip(f, "python3 -m unittest discover -s aic/tests", 220, 800, size=30, anchor="start")
        chip(f, "nvim --headless -l tests/smoke.lua", 220, 900, size=30, anchor="start")
        f.organ(1900, 640, 0, "test", r=110, seed=41)
        f.dots(1900, 640, 84, 20, TEST, size=5)
        f.pic("✅", 1900, 640, 64)
        nm(f, "tests/", 1900, 810, size=44, fill=TEST)
        put(f, crop("t-unittest", [(2, 2), (4, 4)]), 1720, 860, .5, frame="#4b3f6b")
        put(f, crop("t-smoke", [(3, 3)]), 1720, 990, .5, frame="#4b3f6b")

    # ================================================= 2. set up: aic init, the hooks, the worker registers
    with at(f, 2):
        f.organ(2700, 520, 0, "core", r=100, seed=3, ring=True)
        f.pic("🧱", 2700, 505, 52)
        nm(f, "bin/aic", 2700, 680, size=40, fill=CLI)
        put(f, crop("t-init", [(0, 2)]), 2400, 760, .5, frame="#8a8470")
        f.pic("🪝", 3300, 300, 52)
        chip(f, "settings.local.json", 3300, 390, size=30, fill=HOOK)
        put(f, crop("t-hooks", [(1, 8)]), 3130, 430, .6, frame="#6b5a2a")
        f.pic("🤖", 4200, 210, 64)
        nm(f, "bin/aic-hook", 4200, 320, size=40, fill=HOOK)
        chip(f, "SessionStart", 4200, 400, size=32, fill=HOOK)
        put(f, crop("t-worker", [(1, 2), (6, 6), (10, 11), (13, 14)]), 3760, 440, .42, frame="#6b5a2a")

    # ================================================= the human and the worker at their doors
    with at(f, "4 5 6 7"):
        f.pic("🧑‍💻", 230, YT, 96)
        grey(f, "Neovim", 230, YT + 110, size=S)
    with at(f, "3 7 8"):
        pane(f, 5760, 1960, 760, 560)
        f.pic("🤖", 6140, 2250, 120)
        grey(f, "Claude Code", 6140, 2420, size=S)
        grey(f, "tmux pane", 6140, 2050, size=S)

    # ================================================= the ring, clockwise: the human's road on top, down to the worker
    top = [(330, YT), (XL, YT), (900, YT), (1150, YT), (1500, YT), (1900, YT), (2300, YT), (2700, YT), (3100, YT),
           (3700, YT), (4100, YT), (4500, YT), (5150, YT), (XR - 100, YT), (XR, YT + 120), (XR, 1800), (5680, 2150)]
    legs(f, top, [(1, 4), (6, 5), (9, 6), (16, 7)], CREAM)
    # the worker's road: out of its pane, through the hook at each tool call, its transcript, aic watch, up to the trace
    bottom = [(5680, 2350), (XR, 2600), (XR, 3100), (XR - 100, YB), (5000, YB), (4600, YB), (4100, YB), (3600, YB),
              (3000, YB), (2400, YB), (1800, YB), (1200, YB), (XL + 80, YB), (XL, YB - 120), (XL, 2900), (XL, 2400),
              (XL, 1900), (XL, YT + 60)]
    legs(f, bottom, [(7, 3), (17, 4)], WORKER)

    # ---- 3. the worker works: its tool calls pass the hook; its transcript is written
    with at(f, "3 8"):
        f.organ(5150, 2950, 0, "gate", r=120, seed=5, sx=1.4)
        nm(f, "hook.py", 5150, 3130, size=44, fill=HOOK)
        station(f, 5150, 2950, HOOK)
        chip(f, "PreToolUse", 5150, 2860, size=S, fill=HOOK)
        side(f, [(XR - 10, 2700), (5400, 2800), (5200, 2930)], HOOK, width=8, arrow=False)
    with at(f, 3):
        f.pic("📜", 4700, YB - 95, 56)
        chip(f, "transcript", 4700, YB + 85, size=S, fill=WORKER)
        f.pic("🤖", 4930, YB + 80, 44)
        put(f, crop("n-app", [(0, 8)], 0, 30), 3700, 2700, .62, frame=WORKER)
        chip(f, "Edit app.py", 4350, 2660, size=S, fill=WORKER, anchor="start")
    # ---- 4. watch it: aic watch turns the transcript into the trace the human reads in Neovim
    with at(f, 4):
        f.organ(2400, YB, 0, "data", r=150, seed=12, sx=1.6)
        nm(f, "watch.py", 2400, YB + 190, size=44, fill=WATCH)
        station(f, 2400, YB, WATCH)
        chip(f, "aic watch", 2400, YB - 75, size=S, fill=WATCH)
        f.pic("🔁", 2760, YB - 95, 54)
        grey(f, "every 0.3 s", 2760, YB - 160, size=34)
        chip(f, "transcript.py", 1850, YB + 110, size=34, fill=WATCH)
        put(f, crop("t-trace", [(1, 3)]), 1500, 3000, .58, frame="#2f5d66")
        chip(f, "trace.jsonl", 2050, 2950, size=34, fill=WATCH)
        station(f, XL, 2500, LUA)
        chip(f, ":Aic", XL + 40, 2490, size=S, fill=LUA, anchor="start")
        side(f, [(XL + 30, 2520), (1500, 2900), (2300, YB - 60)], LUA, width=7, dash="6 8")
        chip(f, "VimLeavePre", 2950, YB + 110, size=34, fill=LUA)
        chip(f, "SIGTERM", 2950, YB + 190, size=34, fill=WATCH)
        put(f, crop("n-trace", [(0, 3)], 0, 98), 600, 2600, .55, frame=LUA)
        nm(f, "aic://trace", 1000, 2570, size=40, fill=LUA)

    # ---- 5. write a doc: :w compiles it against the worker's activity (the compiler Claude, read-only)
    with at(f, 5):
        nm(f, "nvim/lua/aic/", 900, 1265, size=40, fill=LUA)
        station(f, 1150, YT, LUA)
        chip(f, ":w", 1150, YT - 70, size=S, fill=LUA)
        put(f, crop("n-doc", [(1, 4), (35, 35)], 0, 74), 560, 1430, .72, frame=LUA)
        chip(f, "<!-- aic: compile -->", 1150, 1830, size=34, fill=LUA)
        chip(f, "spec.md + trace.jsonl", 1150, 1920, size=34, fill=CLI)
        station(f, 1900, YT, CLI)
        chip(f, "aic compile --doc", 1900, YT - 70, size=34, fill=CLI)
        crystal(f, 2150, 1830, 80, seed=33)
        f.pic("🧠", 2150, 1820, 64)
        grey(f, "claude -p", 1900, 1760, size=S, anchor="end")
        grey(f, "sonnet  read-only", 1900, 1840, size=34, anchor="end")
        chip(f, "Read Grep Glob", 1900, 1930, size=34, fill=COMP, anchor="end")
        side(f, [(1920, YT + 30), (2000, 1600), (2100, 1760)], COMP, width=8)
        nm(f, "compiler.py", 2150, 2000, size=40, fill=COMP)
    # ---- 6. ask it: the same compiler, its own ask session, answers at the cursor
    with at(f, 6):
        station(f, 2700, YT, LUA)
        chip(f, "<leader>z?", 2700, YT - 70, size=S, fill=LUA)
        chip(f, "aic ask", 3150, YT - 70, size=S, fill=CLI)
        put(f, crop("n-ask", [(7, 13)], 15, 108), 2380, 1430, .54, frame=LUA)
        side(f, [(2720, YT + 30), (2500, 1780), (2240, 1840)], COMP, width=8)
        grey(f, "opus", 2400, 1960, size=34)
    # ---- 7. steer it: a submit typed into the worker's pane, or a hold
    with at(f, 7):
        station(f, 3700, YT, LUA)
        chip(f, "<leader>zs", 3700, YT - 70, size=S, fill=LUA)
        put(f, crop("n-preview", [(0, 4)], 0, 62), 3560, 1430, .6, frame=LUA)
        chip(f, "prompts/*.md", 3800, 1800, size=34, fill=CLI)
        put(f, crop("t-template", [(1, 5)]), 3560, 1850, .45, frame="#8a8470")
        grey(f, "/proc", XR - 40, 1880, size=34, anchor="end")
        station(f, 4500, YT, CLI)
        chip(f, "aic submit", 4500, YT - 70, size=S, fill=CLI)
        nm(f, "worker.py", 4500, 1525, size=40, fill=CLI)
        chip(f, "tmux send-keys", XR - 30, 1700, size=S, fill=CLI, anchor="end")
        chip(f, "paste-buffer", XR - 30, 1790, size=S, fill=CLI, anchor="end")
    with at(f, "7 8"):
        station(f, 5150, YT, LUA)
        chip(f, "<leader>zh", 5150, YT - 70, size=S, fill=LUA)
        f.pic("✋", 5000, 1560, 56)
        chip(f, "hold", 5090, 1575, size=S, fill=HOOK, anchor="start")
        chip(f, "<leader>zc", 4780, 1680, size=34, fill=LUA)
        chip(f, "aic continue", 4780, 1760, size=34, fill=CLI)
    # ---- 8. hold it: the hook stops the worker at its next tool call; the docs guard
    with at(f, 8):
        side(f, [(5050, 1630), (5100, 2300), (5140, 2860)], HOOK, width=8)
        put(f, crop("t-held", [(3, 12)]), 3200, 3560, .5, frame="#6b5a2a")
        put(f, crop("t-guard", [(3, 9)]), 4280, 3700, .5, frame="#6b5a2a")
        chip(f, "deny", 5600, 3200, size=S, fill=HOOK)
        chip(f, "one-shot", 3500, 3530, size=S, fill=HOOK)
        chip(f, "docs guard", 4600, 3670, size=S, fill=HOOK)

    # ================================================= 9. files kept: .aic/ is the interface between them all
    with at(f, 9):
        f.organ(2950, 2470, 0, "store", r=380, seed=15, sx=2.9, sy=.95)
        nm(f, ".aic/", 1450, 2120, size=52, fill="#9dbcff")
        nm(f, "paths.py", 4450, 2120, size=40, fill="#9dbcff")
        files = [("docs/spec.md", 1750, 2250), ("diagnostics.spec.json", 2650, 2250), ("chat.md", 3550, 2250),
                 ("workers/<sid>.json", 4300, 2250), ("trace.jsonl", 1750, 2450), ("touched.json", 2550, 2450),
                 ("control.jsonl", 3350, 2450), ("hold", 4050, 2450), ("sent.spec.md", 2050, 2650),
                 ("state.json", 2900, 2650), ("compilers.json", 3750, 2650)]
        for name, x, y in files:
            chip(f, name, x, y, size=S, fill="#9dbcff")
    with at(f, "5 9"):
        side(f, [(2150, 1910), (2350, 2050), (2550, 2200)], DESK, width=6, dash="6 8")
    with at(f, "6 9"):
        side(f, [(2260, 1880), (3000, 2000), (3450, 2200)], DESK, width=6, dash="6 8")
    with at(f, "8 9"):
        side(f, [(5000, 1650), (4300, 2100), (4080, 2400)], DESK, width=6, dash="6 8")
    with at(f, "4 9"):
        side(f, [(2400, YB - 40), (2100, 3100), (1800, 2490)], DESK, width=6, dash="6 8")

    # ================================================= 10. at once: who runs in parallel
    with at(f, 10):
        lanes = [("Neovim", LUA, "bar"), ("worker", WORKER, "bar"), ("aic watch", WATCH, "ticks"),
                 ("aic-hook", HOOK, "ticks2"), ("compile", COMP, "one"), ("ask", COMP, "one2")]
        for i, (lab, col, kind) in enumerate(lanes):
            y = 4500 + i * 100
            chip(f, lab, 3100, y + 12, size=S, fill=col, anchor="start")
            if kind == "bar":
                bar(f, 3500, 6500, y, col, h=34)
            elif kind == "ticks":
                ticks(f, 3500, 6500, y, 75, col, w=14, h=34)
            elif kind == "ticks2":
                for x in (3800, 4300, 5100, 5600, 6300):
                    bar(f, x, x + 44, y, col, h=34)
            elif kind == "one":
                bar(f, 4200, 5400, y, col, h=34)
            else:
                bar(f, 4800, 5900, y, col, h=34)

    # ================================================= 11. one file: the standalone compiler, any file
    with at(f, 11):
        f.pic("🧑‍💻", 100, 4520, 70)
        grey(f, "shell  no worker", 1700, 4800, size=S, anchor="start")
        chip(f, "aic compile app.py", 190, 4530, size=S, anchor="start")
        put(f, crop("t-compile-file", [(1, 10)]), 190, 4590, .58, frame=COMP)
        chip(f, "aic fix app.py", 1700, 4530, size=S, anchor="start")
        grey(f, "git restore -p", 1700, 4620, size=S, anchor="start")
        grey(f, "hunk picker", 1700, 4700, size=S, anchor="start")
        nm(f, "sources.py", 2050, 4880, size=44, fill=SRC)

    # ================================================= 12. records: what the key files hold
    with at(f, 12):
        for (stem, rows, x, y, k, name) in (
                ("t-worker", [(1, 2), (6, 6), (8, 11), (13, 14)], 60, 5420, .58, "workers/<sid>.json"),
                ("t-state", [(1, 6)], 1560, 5420, .58, "state.json"),
                ("t-diag", [(5, 6), (8, 13)], 60, 5810, .55, "diagnostics.spec.json"),
                ("t-event", [(2, 3)], 60, 6230, .5, "trace.jsonl")):
            chip(f, name, x + 10, y - 30, size=36, fill="#9dbcff", anchor="start")
            put(f, crop(stem, rows), x, y, k, frame="#2f4566")
    # ================================================= 13. ways in: every command and key
    with at(f, 13):
        chip(f, "aic -h", 3500, 5370, size=36, fill=CLI, anchor="start")
        put(f, crop("t-help", [(11, 30)]), 2800, 5410, .58, frame="#8a8470")
        chip(f, ":nmap <leader>z", 4120, 5370, size=36, fill=LUA, anchor="start")
        put(f, crop("n-keys", [(14, 46)], 0, 64), 4120, 5410, .4, frame=LUA)
        chip(f, "hook events", 4700, 5370, size=36, fill=HOOK, anchor="start")
        put(f, crop("t-hooks", [(1, 8)]), 4700, 5410, .5, frame="#6b5a2a")

    # ================================================= its parts: each file in its own words (first docstring line)
    with at(f, 14):
        chip(f, "aic/aic/*.py", 60, 6680, size=36, fill=CLI, anchor="start")
        put(f, crop("t-parts-py", [(2, 16)]), 50, 6720, .44, frame="#8a8470")
        chip(f, "nvim/lua/aic/*.lua", 1230, 6680, size=36, fill=LUA, anchor="start")
        put(f, crop("t-parts-lua", [(2, 18)]), 1220, 6720, .4, frame=LUA)

    off = set(os.environ.get("FRAMES_OFF", "").split(","))
    spec = {"extras": {k: k not in off for k in ("highlight", "title", "trace")}, "dim": 0.16, "faint": 0.14,
            "frames": [{"step": ORDER[n], "title": t, "rect": list(r)} for n, t, r in FRAMES]}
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
