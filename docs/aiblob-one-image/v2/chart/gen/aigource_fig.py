"""aigource as a chart. Numbers from facts/aigource.md: lines per component (section 5), modes per path (section 4)."""
import math
import sys
from pathlib import Path

from chartkit import Fig, INK, RED, bez, icon

HERE = Path(__file__).resolve().parent
SHOTS = HERE / "shots"
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parent / "aigource.svg"

BLUE, GREEN, VIOLET = "#2B66F6", "#0FA05A", "#8E44E8"   # who came in: developer at the window / dump reader / editor program
DOOR, DATA, SHOW, WIRE = "#1A2947", "#0A5F6B", "#7A2E63", "#55627A"  # kind of work: wiring / reading+analysis / screens
U = 7      # px of ribbon per mode that uses the path
KA = 1.0   # px of radius per sqrt(line): this image's own scale


def R(lines):
    return KA * math.sqrt(lines)


f = Fig(baseline=745, strip_top=925)
f.text(40, 64, "aigource — replay, follow, blame AI edits", "title", "start")
f.hull([(552, 300), (600, 130), (900, 96), (1250, 96), (1530, 125), (1586, 400), (1582, 650), (1500, 736), (1200, 740), (880, 736), (640, 728), (560, 560)])
f.text(50, 850, "external", "axis", "start")

# ---------------------------------------------------------------- own code (area = lines)
f.blob("main", 585, 292, 989, WIRE, "power", "main.c", "above", r=R(989))
f.blob("transcript", 742, 342, 3123, DATA, "transcript", "transcript.c", "above", r=R(3123))
f.blob("model", 930, 262, 988, DATA, "folder", None, r=R(988))
f.text(906, 224, "model.c", "n", "end")
f.blob("render", 1080, 262, 1893, SHOW, "play", None, r=R(1893), icon_size=40)
f.text(1128, 224, "render.c", "n", "start")
f.blob("context", 1228, 388, 5281, DATA, "stack", "context.c", r=R(5281))
f.blob("cview", 1432, 388, 2992, SHOW, "windows", "Context", r=R(2992))
f.blob("analysis", 940, 562, 3996, DATA, "lines", "analysis.c", r=R(3996))
f.blob("sview", 1256, 574, 5093, SHOW, "treemap", "Structure", r=R(5093))
f.blob("serve", 1126, 690, 976, DOOR, "socket", "serve.c", "above", r=R(976))

f.blob("ui", 1474, 610, 2296, WIRE, "pen", "ui.c", r=R(2296))

# ---------------------------------------------------------------- who comes in
f.actor("dev", 80, 250, "person", BLUE, size=84)
f.rock("nvim", 80, 420, 44, "editor", "Neovim")
f.ribbon("r_dump", (132, 232), (556, 271), [(GREEN, 3 * U)], a0=-25, a1=10, k=0.36, chev=(0.6,))
f.ribbon("r_dev", (132, 262), (554, 295.5), [(BLUE, 4 * U)], a0=10, a1=0, chev=(0.6,))
f.ribbon("r_editor", (136, 420), (556, 313), [(VIOLET, U)], a0=0, a1=0, chev=(0.5,))
f.chip(196, 176, "--dump")
f.chip(160, 462, "--serve")

# ---------------------------------------------------------------- the shared trunk, then the branches
f.ribbon("r_main_tr", (614, 295), (690, 330), [(GREEN, 2 * U), (BLUE, 4 * U), (VIOLET, U)], a0=10, a1=25, chev=())
# what it reads: the agents' transcripts come up from outside
f.ribbon("r_in", (730, 800), (738, 398), [("#8A94A6", 26)], a0=-90, a1=-90, chev=(0.3, 0.62), opacity=0.9)
f.ribbon("r_tr_out", (792, 316), (1648, 128), [(GREEN, 2 * U)], a0=-38, a1=0, k=0.26, chev=(0.5, 0.85))
f.ribbon("r_tr_model", (795, 326), (901, 266), [(BLUE, 4 * U)], a0=-20, a1=-25, chev=())
f.ribbon("r_model_render", (959, 262), (1038, 262), [(BLUE, 4 * U)], chev=())
g = f.ribbon("r_tr_an", (772, 390), (880, 548), [(BLUE, 2 * U), (GREEN, U), (VIOLET, U)], a0=62, a1=25, chev=(0.9,))
# rules sit on the rim of the part that decides them
f.add("top", "")
RULES = [(984, 510, "bubble", "turn", "start"), (930, 295, "sizes", "minor notable major", "below")]
g = f.ribbon("r_render_ctx", (1108, 294), (1162, 362), [(BLUE, 2 * U)], a0=55, a1=35, chev=())
f.ribbon("r_ctx_cview", (1300, 388), (1378, 388), [(BLUE, 2 * U)], chev=(0.5,))
f.ribbon("r_an_sview", (1002, 566), (1186, 572), [(GREEN, U), (BLUE, 2 * U)], chev=(0.75,))
g = f.ribbon("r_an_serve", (984, 608), (1096, 688), [(VIOLET, U)], a0=45, a1=5, chev=())

# keys pressed in the window
f.keycap(1350, 388, "X")
f.keycap(1160, 572, "S")
# the frame loop: render.c keeps turning
f.add("marks", f'<path d="M1123,228 A54,54 0 1 0 1132,280" fill="none" stroke="{INK}" stroke-width="3.5" stroke-dasharray="2 7" stroke-linecap="round"/><path d="M1138,268 L1132,282 L1119,274" fill="none" stroke="{INK}" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"/>')

# ---------------------------------------------------------------- what comes out
TX, TW = 1652, 240
def ndjson(x, y, w, h):
    rows = [(0, 150), (0, 196), (0, 120), (0, 176)]
    return "".join(f'<rect x="{x + 14}" y="{y + 9 + i * 11}" width="{ww}" height="5" rx="2.5" fill="{GREEN}" opacity="{0.9 - 0.12 * i}"/>' for i, (_, ww) in enumerate(rows))
f.panel("o_dump", TX, 100, TW, 56, GREEN, ndjson, who="person")
f.panel("o_stage", TX, 178, TW, 112, BLUE, "film", who="person", name="Stage")
h_ctx = f.thumb("o_ctx", TX, 312, TW, SHOTS / "context-shot.png", BLUE, "person")
h_st = f.thumb("o_struct", TX, 312 + h_ctx + 14, TW, SHOTS / "search-shot.png", BLUE, "person")
f.ribbon("r_render_stage", (1123, 260), (TX - 4, 234), [(BLUE, 4 * U)], chev=(0.5,))
f.ribbon("r_cview_out", (1486, 384), (TX - 4, 312 + h_ctx / 2), [(BLUE, 2 * U)], chev=(0.55,))
f.ribbon("r_sview_out", (1326, 560), (TX - 4, 312 + h_ctx + 14 + h_st / 2), [(GREEN, U), (BLUE, 2 * U)], a0=-10, a1=0, chev=(0.6,))
# leaving: one key, the window closes
yq = 312 + h_ctx + 14 + h_st + 40
f.keycap(TX + 150, yq - 8, "Q")
f.add("thumbs", icon("exit", TX + 200, yq - 7, 32, c=BLUE, sw=5))
# what the editor gets back
def blame(x, y, w, h):
    cols = ["#F08400", "#F08400", "#12A150", "#2B66F6"]
    return "".join(f'<rect x="{x + 12}" y="{y + 8 + i * 11}" width="7" height="8" fill="{cols[i]}"/><rect x="{x + 26}" y="{y + 10 + i * 11}" width="{[36, 28, 40, 22][i]}" height="4" rx="2" fill="#8A94A6"/>' for i in range(4))
f.panel("o_blame", TX, 676, TW, 56, VIOLET, blame, who="editor")
f.text(TX + 84, 713, "AI blame", "n", "start", layer="thumbs")
f.ribbon("r_serve_out", (1157, 694), (TX - 4, 704), [(VIOLET, U)], a0=10, a1=0, chev=(0.3, 0.8))

# ---------------------------------------------------------------- how it starts
tw, th, ys = f.terminal(30, 570, ["$ make", "$ make test", "$ cd your-repo && /path/to/build/aigource"])
f.add("ribbons", f'<path d="M{30 + tw},{ys[2] - 6} C{30 + tw + 60},{ys[2] - 6} 585,420 585,325" fill="none" stroke="{INK}" stroke-width="7" stroke-linecap="round"/>')
f.add("ribbons", f'<path d="M-5,-8 L5,0 L-5,8" transform="translate(583,400) rotate(-90)" fill="none" stroke="#fff" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>')

# ---------------------------------------------------------------- below the ground line: not this app's code
f.rock("claude", 730, 836, 0, None, "~/.claude/projects/", shape="cyl", cls="lit", w=92, h=58)
f.rock("git", 900, 836, 38, "branch", "git")
f.rock("raylib", 1068, 836, 38, "monitor", "raylib X11 OpenGL")
f.root("root_git", (930, 624), (900, 796), a0=95, a1=90)
f.root("root_raylib", (1080, 308), (1068, 796))

# ---------------------------------------------------------------- breaks: each way out as a lane
LANES = [dict(ic="person", col=GREEN, wd=10), dict(ic="editor", col=VIOLET, wd=6), dict(ic="person", col=BLUE, wd=17)]
NODES = [dict(id="main", fx=0.06, rows=(0, 2), ic="power", fill=WIRE),
         dict(id="transcript", fx=0.3, rows=(0, 2), ic="transcript", fill=DATA),
         dict(id="analysis", fx=0.52, rows=(1, 2), ic="lines", fill=DATA),
         dict(id="window", fx=0.86, rows=(2, 2), ic="monitor", fill="#8A94A6")]
CW, CH, CY = 918, 254, 937
cards = [
    dict(culprit=dict(node="window", ic="monitor"), cut={2: 0.86}, label="DISPLAY", label_at=(700, 1150, "start")),
    dict(culprit=dict(node=None, fx=0.3, rows=(3.0, 3.0), shape="cyl", ic="cross"), cut={}, dim={0: 0.3, 1: 0.3, 2: 0.3}, link=((0.3, 2.62), (0.3, 2.42)), label="bashEditDiff", label_at=(352, 1132, "start")),
]
for i, c in enumerate(cards):
    cx = 30 + i * 942
    la = c.get("label_at")
    f.lane_card(cx, CY, CW, CH, LANES, NODES, c["culprit"], c["cut"], label=c.get("label"),
                label_at=(cx + la[0], la[1], la[2]) if la else None, lane_gap=50, top=38, dim=c.get("dim"), rr=21, link=c.get("link"))

for rx, ry_, ic_, nm, anc in RULES:
    f.add("top", f'<circle cx="{rx}" cy="{ry_}" r="19" fill="{INK}" stroke="#fff" stroke-width="3.5"/>' + icon(ic_, rx, ry_, 26, c="#FFD23F", bg=INK, sw=4.6))
    if anc == "below":
        f.text(rx + 16, ry_ + 44, nm, "r", "middle")
    else:
        f.text(rx - 26 if anc == "end" else rx + 26, ry_ + 7, nm, "r", anc)

f.save(OUT)
print("wrote", OUT)
