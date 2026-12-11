"""aigource, book figure.  uv run --with pillow --with shapely --with fonttools --with brotli python aigource_fig.py OUT.svg"""
import sys
from pathlib import Path

from book import Fig, P

CAP = Path(__file__).resolve().parents[3] / "v2" / "preview" / "captures" / "aigource"
C = dict(main="#f2b33d", ingest="#f0705a", model="#e9a3c9", render="#ffd166", ui="#c9e86a", analysis="#a98bf5",
         sview="#5fd0d8", context="#6f8ef7", cview="#7cc7ff", serve="#ff9b4f", nvim="#4fcf86", tests="#c3cbd6")


def H(i, c0, c1):
    return (14 + c0 * 9.6 - 1, 12 + 22.08 * i + 1, (c1 - c0) * 9.6 + 2, 20.5)


def L(i, j=None, c0=0, c1=45):
    j = i if j is None else j
    return (8 + c0 * 9.6, 12 + 22.08 * i, 12 + (c1 - c0) * 9.6, 22.08 * (j - i + 1))


f = Fig("aigource replays and blames AI edits")

# ================================================================ line 1: the run, as seen
TOP = 150
TS = 0.7
SS = 0.85
GAPW, KEYGAP = 24, 58
c1 = f.capture("c1", CAP / "t-build.png", 30, TOP, TS, [L(0, 0, 0, 19), L(2, 2, 0, 31)], frame="term", color=C["main"],
               hl=[(1, H(2, 0, 19))])
c2 = f.capture("c2", CAP / "t-dump.png", c1.x + c1.w + GAPW, TOP, TS, [L(0, 0, 0, 30), L(3, 9, 0, 30)], frame="term",
               color=C["ingest"], hl=[(1, H(3, 0, 25)), (1, H(7, 0, 22))])
c3 = f.empty_window("c3", c2.x + c2.w + GAPW, TOP, 250, 150, C["render"])
f.emoji("🖥️", c3.x + c3.w / 2, c3.y + 40, 34, iid="ic_win")
f.name(c3.x + c3.w / 2, c3.y + c3.h - 20, "stage", anchor="middle", iid="n_stage")
c4 = f.capture("c4", CAP / "search-shot.png", c3.x + c3.w + KEYGAP + 3, TOP, SS,
               [(0, 0, 330, 44), (1190, 386, 400, 74), (1190, 512, 400, 46)], frame="bare", color=C["sview"],
               hl=[(1, (1193, 408, 10, 50)), (2, (1194, 515, 250, 40))])
c5 = f.capture("c5", CAP / "context-shot.png", c4.x + c4.w + KEYGAP + 3, TOP, SS, [(0, 0, 330, 44), (1272, 52, 328, 120)],
               frame="bare", color=C["cview"], hl=[(1, (1276, 92, 320, 76))])
TW6 = 12 + 45 * 9.6 * 0.66 + 6
c6 = f.capture("c6", CAP / "t-serve.png", 1890 - TW6, TOP, 0.66, [L(0, 0, 0, 40), L(2, 4, 0, 45), L(5, 7, 0, 45)],
               frame="term", color=C["serve"], hl=[(2, H(5, 0, 13)), (2, H(6, 0, 25)), (2, H(7, 0, 26))])
f.keycap("kS", c3.x + c3.w + (KEYGAP + 3) / 2, TOP + 70, "S")
f.keycap("kX", c4.x + c4.w + (KEYGAP + 3) / 2, TOP + 70, "X")
qx = (c5.x + c5.w + c6.x) / 2
f.keycap("kQ", qx, TOP + 70, "Q")
f.emoji("🚪", qx, TOP + 120, 30, iid="exit")

cards = [c1, c2, c3, c4, c5, c6]
for i, c in enumerate(cards):
    f.dice(f"d{i + 1}", c.x + 16, TOP - 26, i + 1)
f.chevron("v1", c2.x - GAPW / 2 - 1, TOP + 64, s=8)
f.chevron("v2", c3.x - GAPW / 2 - 1, TOP + 64, s=8)

# who
f.emoji("🧑‍💻", c1.x + 50, TOP - 28, 30, iid="dev")
f.name(c1.x + 72, TOP - 18, "developer", iid="n_dev")
f.emoji("📜", c2.x + 50, TOP - 28, 28, iid="ic_dump")
f.chip(c3.x + 44, TOP - 20, "cd your-repo && aigource", 16, iid="run")
f.emoji("🔌", c6.x + 50, TOP - 28, 30, iid="ic_plug")
f.name(c6.x + 72, TOP - 18, "Neovim", iid="n_plug")

# ================================================================ membrane: own code
f.membrane([(40, 580), (120, 476), (420, 466), (800, 472), (1200, 466), (1600, 470), (1860, 496), (1892, 620),
            (1840, 766), (1500, 782), (1100, 778), (700, 786), (300, 784), (70, 752), (30, 660)])
K = 1.6
tests = f.blob("tests", 112, 672, 12027, C["tests"], 3, K, hollow=True)
f.emoji("✅", tests.cx, tests.cy - 22, 40, reg=False)
main = f.blob("main", 150, 556, 989, C["main"], 5, K, icon="🚩")
ingest = f.blob("ingest", c2.x + c2.w / 2 + 10, 568, 3123, C["ingest"], 7, K, icon="📥")
model = f.blob("model", 330, 716, 988, C["model"], 9, K, icon="🎭")
render = f.blob("render", c3.x + c3.w / 2 + 6, 560, 1893, C["render"], 11, K, icon="🎬")
ui = f.blob("ui", 720, 698, 2296, C["ui"], 13, K, icon="🔤")
sview = f.blob("sview", c4.x + c4.w / 2 - 10, 566, 5093, C["sview"], 17, K, icon="🗺️")
analysis = f.blob("analysis", 1010, 712, 3996, C["analysis"], 19, K, icon="🔬")
nvim = f.blob("nvim", 1310, 724, 564, C["nvim"], 37, K, icon="✏️")
cview = f.blob("cview", c5.x + c5.w / 2, 556, 2992, C["cview"], 23, K, icon="🪟")
context = f.blob("context", 1480, 694, 5281, C["context"], 29, K, icon="🧠")
serve = f.blob("serve", c6.x + c6.w - 60, 568, 976, C["serve"], 31, K, icon="🔌")
f.emoji("🔁", ingest.cx + 30, ingest.cy - 44, 24, iid="loop_in")
f.emoji("🔁", render.cx + 30, render.cy - 40, 24, iid="loop_re")

f.name(tests.cx, tests.cy + 30, "tests/ draft/", anchor="middle", iid="n_tests")
f.name(main.cx + main.r + 8, main.cy - 10, "main.c", iid="n_main")
f.name(ingest.cx + ingest.r + 6, ingest.cy - 26, "transcript.c", iid="n_ingest")
f.name(model.cx + model.r + 10, model.cy + 22, "model.c timeline.c", 22, iid="n_model")
f.name(render.cx + render.r + 8, render.cy + 34, "render.c", iid="n_render")
f.name(ui.cx + ui.r + 8, ui.cy + 34, "ui.c syntax.c", iid="n_ui")
f.name(sview.cx + sview.r + 8, sview.cy + 8, "sview.c", iid="n_sview")
f.name(analysis.cx + analysis.r + 8, analysis.cy + 34, "analysis.c engine.c", iid="n_analysis")
f.name(nvim.cx + nvim.r + 8, nvim.cy + 8, "nvim.c", iid="n_nvim")
f.name(cview.cx + cview.r + 8, cview.cy + 8, "cview.c", iid="n_cview")
f.name(context.cx + context.r + 8, context.cy + 34, "context.c", iid="n_context")
f.name(serve.cx - serve.r - 8, serve.cy + 8, "serve.c", anchor="end", iid="n_serve")


def up(iid, blob, card, ax, color, deg=90, mid=None, w0=9):
    pts = [blob.at(deg, 0.85)] + (mid or []) + [(ax, card.y + card.h - 2)]
    return f.tendril(iid, pts, color, blob.id, card.id, w0=w0, w1=3)


up("u_c1", main, c1, main.cx - 4, C["main"], 90)
up("u_c2", ingest, c2, c2.x + 24, C["ingest"], 130, [(c2.x + 26, 476)])
up("u_c3", render, c3, c3.x + 120, C["render"], 95, [(c3.x + 122, 476)])
up("u_c4", sview, c4, c4.x + c4.w - 26, C["sview"], 50, [(c4.x + c4.w - 28, 476)])
up("u_c5", cview, c5, c5.x + c5.w - 26, C["cview"], 50, [(c5.x + c5.w - 28, 476)])
up("u_c6", serve, c6, c6.x + c6.w - 26, C["serve"], 70, [(c6.x + c6.w - 26, 476)])

# ---------------- rules: a gate where it bites, the real output beside it
GY = 380
f.gate("g_turn", c2.x + 26, GY, on=("u_c2",))
f.capture("r2", CAP / "t-dump-raw.png", c2.x + 50, GY - 46, 0.62, [L(2, 4, 0, 42)], frame="term", color=P["rule"],
          hl=[(0, H(2, 19, 31)), (0, H(4, 25, 41))], hlcolor=P["rule"])
f.gate("g_flag", c4.x + c4.w - 26, GY, on=("u_c4",))
f.capture("r4", CAP / "search-shot.png", c4.x + 6, GY - 42, 0.7, [(1190, 210, 400, 116)], frame="bare",
          color=P["rule"], hl=[(0, (1192, 212, 396, 42))], hlcolor=P["rule"])

# ---------------- calls inside (few; none cross)
f.tendril("e_mi", [main.at(-10, .9), ingest.at(190, 1.05)], C["main"], "main", "ingest", w0=6, w1=2.5, opacity=.8, head=True)
f.tendril("e_im", [ingest.at(-60, .9), model.at(110, 1.1)], C["ingest"], "ingest", "model", w0=6, w1=2.5, opacity=.8, head=True)
S_mr = f.tendril("e_mr", [model.at(40, .9), render.at(230, 1.1)], C["model"], "model", "render", w0=6, w1=2.5, opacity=.8, head=True)
gp = S_mr[len(S_mr) // 4]
f.gate("g_ring", gp[0], gp[1], on=("e_mr",))
f.lit(model.cx + model.r + 10, model.cy + 52, "RING_NOTABLE_AT 0.15f", 16, iid="n_ring")
f.tendril("e_ru", [render.at(-40, .9), ui.at(140, .9)], C["render"], "render", "ui", w0=6, w1=2.5, opacity=.6)
f.tendril("e_sa", [sview.at(-60, .9), analysis.at(110, .9)], C["sview"], "sview", "analysis", w0=6, w1=2.5, opacity=.6)
f.tendril("e_sn", [sview.at(-40, .9), nvim.at(130, .9)], C["sview"], "sview", "nvim", w0=5, w1=2.5, opacity=.6)
f.tendril("e_cc", [cview.at(-50, .9), context.at(120, .9)], C["cview"], "cview", "context", w0=6, w1=2.5, opacity=.6)

# ================================================================ the band of foreign things
BY0, BY1 = 796, 872
f.band(BY0, BY1)
BC = (BY0 + BY1) / 2
yy = f.ext("x_yy", 120, BC, 22, "yyjson", size=21)
trans = f.cylinder("x_tr", 300, BC, 34, 40)
f.lit(326, BC + 7, "~/.claude/projects/", 18, iid="n_tr")
ray = f.ext("x_ray", 600, BC, 22, "raylib", size=21)
x11 = f.ext("x_x11", 760, BC, 22, "X11 OpenGL", size=21)
ts = f.ext("x_ts", 1010, BC, 22, "tree-sitter", size=21)
git = f.ext("x_git", 1250, BC, 22, "git", size=21)
nv = f.ext("x_nv", 1460, BC, 22, "Neovim", size=21)


def down(iid, blob, ext, deg=-90, mid=None):
    pts = [blob.at(deg, .85)] + (mid or []) + [(ext.cx, ext.cy - ext.r * 0.86)]
    f.tendril(iid, pts, "#8a98a8", blob.id, ext.id, w0=3, w1=3, dash="6 6", opacity=.8)


down("h_tr", ingest, trans, -112, [(276, 706)])
down("h_yy", ingest, yy, -150, [(215, 700)])
down("h_ray", render, ray, -85)
f.tendril("h_x11", [(ray.cx + 21, BC), (x11.cx - 21, BC)], "#8a98a8", "x_ray", "x_x11", w0=3, w1=3, dash="6 6")
f.items[-1].touch.add("x_ray_n")
down("h_ts", ui, ts, -80, [(800, 776)])
down("h_git", analysis, git, -95, [(1040, 790)])
down("h_nv", nvim, nv, -60, [(1300, 790)])

# ================================================================ breaks
CY0, CH = 888, 300
CW = (1860 - 2 * 20) / 3
lanes = ["🖥️", "📜", "🔌"]


def chip(s, icon=None):
    def draw(x, y):
        if icon:
            f.emoji(icon, x + 12, y, 28, iid=f"ci_{s[:6]}")
            x += 36
        f.chip(x + 8, y + 7, s, 19, iid=f"kc_{s[:6]}", color=P["brk"])
    return draw


def ev1(x, y):
    f.capture("ev1", CAP / "t-rename.png", x, y, 0.8, [L(2, 2, 0, 3), L(3, 3, 0, 31), L(7, 7, 0, 3)], frame="term",
              color="#55636e", hl=[(0, H(2, 0, 1)), (1, H(3, 19, 31)), (2, H(7, 0, 1))], hlcolor=P["brk"])


def ev2(x, y):
    f.capture("ev2", CAP / "t-nodisplay.png", x, y, 0.8, [L(0, 0, 0, 28), L(5, 6, 0, 32)], frame="term",
              color="#55636e", hl=[(1, H(5, 0, 32)), (1, H(6, 0, 3))], hlcolor=P["brk"])


def ev3(x, y):
    f.capture("ev3", CAP / "t-nosessions.png", x, y, 0.8, [L(0, 1, 0, 34), L(4, 4, 0, 3)], frame="term",
              color="#55636e", hl=[(0, H(1, 0, 34)), (1, H(4, 0, 1))], hlcolor=P["brk"])


def empty(x, y):
    f.add("mark", f'<path d="M{x},{y - 12} L{x},{y + 12} A14,5 0 0 0 {x + 28},{y + 12} L{x + 28},{y - 12}" fill="none" stroke="#9aa8ba" stroke-width="2" stroke-dasharray="4 3"/>'
                  f'<ellipse cx="{x + 14}" cy="{y - 12}" rx="14" ry="5" fill="none" stroke="#9aa8ba" stroke-width="2" stroke-dasharray="4 3"/>')
    from shapely.geometry import box as sb
    f.reg("ci_empty", sb(x, y - 18, x + 28, y + 18), "box")


for n, (cul, fails, ev) in enumerate([(chip("bashEditDiff", "✏️"), (2, 2, 2), ev1),
                                       (chip("DISPLAY="), (1, 0, 0), ev2),
                                       (empty, (1, 1, 0), ev3)], 1):
    f.break_card(n, 30 + (n - 1) * (CW + 20), CY0, CW, CH, lanes, fails, cul, ev, ev_at="right", lane_end=250)

bad = f.check()
f.save(sys.argv[1])
sys.exit(2 if bad else 0)
