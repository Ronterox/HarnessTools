"""aigource: preview-first figure.  usage: uv run --with pillow python build_aigource.py OUT.svg"""
import sys
from pathlib import Path

from figkit import Fig, RED, FOREIGN, INK, DIM, anchor

CAP = Path(__file__).resolve().parents[1] / "captures" / "aigource"
f = Fig("aigource replays AI agents' repo edits", waterline=968)

C = dict(main="#f2b33d", ingest="#f0705a", model="#e59a5a", render="#4fcf86", ui="#f08bc4", analysis="#a98bf5",
         sview="#4fb4f2", context="#7b8ef7", cview="#52d6d0", serve="#e3d44f", nvim="#b6e36a", tests="#c9d3df")
HALO = "#123445"
TS = 0.72

# ------------------------------------------------------------------ the strip: real use, in order
t_build = f.picture(CAP / "t-build.png", 24, 124, TS)
f.terminal(t_build)
f.emoji("▶", 40, 104, 26)

# the window: three screens, one key apart
WX0, WX1, WY0, WY1 = 374, 1556, 96, 690
f.add("bg", f'<rect x="{WX0}" y="{WY0}" width="{WX1 - WX0}" height="{WY1 - WY0}" rx="14" fill="#141c2b" stroke="#5b6b82" stroke-width="2"/>'
            f'<rect x="{WX0}" y="{WY0}" width="{WX1 - WX0}" height="34" rx="14" fill="#243044"/>')
for i, c in enumerate(("#ff6b6b", "#ffd166", "#6bdc8b")):
    f.add("bg", f'<circle cx="{WX0 + 20 + i * 15}" cy="{WY0 + 17}" r="5" fill="{c}"/>')
f.lit(WX0 + 74, WY0 + 23, "cd your-repo && /path/to/build/aigource", size=17)

SY = 152
# stage: never launched in the fact-check, so no capture exists: an honest empty frame
f.add("back", f'<rect x="394" y="{SY}" width="150" height="250" rx="8" fill="none" stroke="{DIM}" stroke-width="2" stroke-dasharray="7 7"/>')
f.emoji("🎬", 469, SY + 100, 56)
f.name(469, SY + 170, "stage", anchor="middle")
f.keycap(566, SY + 120, "S")
p_st = f.picture(CAP / "search-shot.png", 594, SY, 0.25)
f.shot(p_st)
f.name(p_st.x + 8, p_st.y - 10, "structure", size=20)
f.keycap(1030, SY + 120, "X")
p_cx = f.picture(CAP / "context-shot.png", 1066, SY, 0.25)
f.shot(p_cx)
f.name(p_cx.x + 8, p_cx.y - 10, "context", size=20)
f.keycap(WX1 - 62, WY0 + 17, "Q", size=17)
f.emoji("🚪", WX1 - 22, WY0 + 17, 28)

# enlarged pieces of the two real screenshots
IS = 0.72
i_blame = f.picture(CAP / "search-shot.png", 630, 392, IS, crop=(1190, 386, 400, 170))
f.lens(p_st, (1190, 386, 400, 170), i_blame, color=C["analysis"])
f.emoji("📌", i_blame.x + i_blame.w, i_blame.y, 28)
i_flags = f.picture(CAP / "search-shot.png", 630, 524, IS, crop=(1190, 190, 400, 180))
f.lens(p_st, (1190, 190, 400, 180), i_flags, color=C["sview"])
f.emoji("📌", i_flags.x + i_flags.w, i_flags.y, 28)
i_ctx = f.picture(CAP / "context-shot.png", 1070, 392, 0.8, crop=(1272, 48, 328, 238))
f.lens(p_cx, (1272, 48, 328, 238), i_ctx, color=C["cview"])
i_win = f.picture(CAP / "context-shot.png", 1344, 392, 0.68, crop=(786, 274, 304, 172))
f.lens(p_cx, (786, 274, 304, 172), i_win, color=C["context"])

# the screens' own hint bars: what the keys and the mouse do
h_st = f.picture(CAP / "search-shot.png", 388, 664, 0.8, crop=(0, 871, 846, 28))
f.shot(h_st, color=C["sview"], sw=1.5)
h_c1 = f.picture(CAP / "context-shot.png", 1066, 596, 0.8, crop=(0, 871, 598, 28))
f.shot(h_c1, color=C["cview"], sw=1.5)
h_c2 = f.picture(CAP / "context-shot.png", 1066, 628, 0.8, crop=(598, 871, 540, 28))
f.shot(h_c2, color=C["cview"], sw=1.5)

# no window: a program asks who wrote each line
t_serve = f.picture(CAP / "t-serve.png", 1572, 124, TS)
f.terminal(t_serve)
t_dump = f.picture(CAP / "t-dump.png", 24, 372, TS)
f.terminal(t_dump)

# who
f.emoji("🧑‍💻", 900, 62, 40)
f.name(928, 72, "developer", size=21)
f.emoji("🤖", 1640, 76, 38)
f.name(1668, 86, "Neovim plugin", size=21)

# ------------------------------------------------------------------ own code: blobs sized by lines
K = 2.4
main = f.blob(196, 322, 989, C["main"], 3, K)
ingest = f.blob(150, 660, 3123, C["ingest"], 5, K)
model = f.blob(400, 720, 988, C["model"], 7, K)
render = f.blob(500, 800, 1893, C["render"], 9, K)
sview = f.blob(800, 772, 5093, C["sview"], 11, K)
analysis = f.blob(1020, 880, 3996, C["analysis"], 13, K)
ui = f.blob(660, 896, 2296, C["ui"], 15, K)
cview = f.blob(1250, 770, 2992, C["cview"], 17, K)
context = f.blob(1430, 870, 5281, C["context"], 19, K)
serve = f.blob(1736, 360, 976, C["serve"], 21, K)
nvim = f.blob(1580, 890, 564, C["nvim"], 23, K)
tests = f.blob(1740, 720, 12027, C["tests"], 25, K, hollow=True)

def tag(b, emoji, name, dx=None, dy=8, anchor_="start", es=None):
    f.emoji(emoji, b.cx, b.cy, es or min(46, b.r * 0.95))
    x = b.cx + b.r + 8 if dx is None else b.cx + dx
    f.name(x, b.cy + dy, name, anchor=anchor_)

tag(main, "🚩", "main.c", dx=-36, anchor_="end")
tag(ingest, "📥", "transcript.c ingest.c", dx=-50, dy=82)
f.emoji("🧵", ingest.cx + 44, ingest.cy - 40, 26)
tag(model, "🎭", "model.c timeline.c", dx=-150, dy=54)
tag(render, "🎬", "render.c", dx=-48, anchor_="end", dy=30)
f.add("mark", f'<path d="M{render.cx + 46:.1f},{render.cy - 30:.1f} A56,56 0 1 1 {render.cx - 20:.1f},{render.cy - 52:.1f}" fill="none" stroke="#ffd479" stroke-width="4.5" stroke-dasharray="10 7"/>')
f.add("mark", f'<path d="M{render.cx - 10:.1f},{render.cy - 62:.1f} l-16,4 l10,14 Z" fill="#ffd479"/>')
tag(sview, "🗺", "sview.c sinsp.c")
tag(analysis, "🔬", "analysis.c engine.c")
tag(ui, "🔤", "ui.c syntax.c", dx=-40, dy=62)
tag(cview, "🪟", "cview.c cwin.c")
tag(context, "🧠", "context.c", dx=-40, dy=92)
tag(serve, "🔌", "serve.c", dx=-36, anchor_="end")
tag(nvim, "📤", "nvim.c", dx=0, dy=-30, anchor_="middle")
f.emoji("✅", tests.cx, tests.cy - 16, 46)
f.name(tests.cx, tests.cy + 40, "tests/ draft/", anchor="middle")

# tendrils: this blob makes that region
r = f.region(t_build, t_build.line(3, 8), C["main"])
f.vine([main.at(110, .8), (170, 300), (160, r[1] + r[3])], C["main"], w0=10)
f.region(t_dump, t_dump.line(3, 6), C["ingest"])
r = f.region(t_dump, t_dump.line(7, 9), C["ingest"])
f.emoji("💬", t_dump.x + t_dump.w - 22, t_dump.box(t_dump.line(3))[1] + 10, 24)
f.emoji("💬", t_dump.x + t_dump.w - 22, t_dump.box(t_dump.line(7))[1] + 10, 24)
f.emoji("📌", t_dump.x + t_dump.w, t_dump.box(t_dump.line(3))[1] - 6, 26)
f.vine([ingest.at(90, .8), (150, 560), (150, r[1] + r[3])], C["ingest"], w0=16)
f.vine([render.at(100, .8), (480, 600), (469, SY + 252)], C["render"], w0=13)
f.vine([sview.at(140, .8), (640, 720), (566, 640), (564, 320), (p_st.x - 3, 290)], C["sview"], w0=16)
f.vine([sview.at(80, .8), (810, 720), (800, h_st.bottom + 4)], C["sview"], w0=12)
f.vine([analysis.at(110, .8), (990, 700), (984, 520), (i_blame.x + i_blame.w + 4, 470)], C["analysis"], w0=11)
f.vine([cview.at(150, .8), (1080, 740), (1034, 660), (1030, 320), (p_cx.x - 3, 290)], C["cview"], w0=14)
f.vine([cview.at(70, .8), (1290, 690), (1300, h_c2.bottom + 4)], C["cview"], w0=10)
f.vine([context.at(120, .8), (1560, 760), (1570, 600), (i_win.x + i_win.w + 4, 440)], C["context"], w0=11)
r = f.region(t_serve, t_serve.line(5, 7), C["serve"])
f.vine([serve.at(95, .8), (1730, 300), (1736, r[1] + r[3])], C["serve"], w0=10)


def call(a, b, w0=12, color="#dfe6f0", op=.5, bend=0.5, vertical=True):
    f.tendril(a.toward((b.cx, b.cy), 0.85), b.toward((a.cx, a.cy), 0.9), color, w0=w0, w1=2, opacity=op, layer="ribbon",
              bend=bend, vertical=vertical)


call(main, ingest, w0=8)
call(ingest, model, vertical=False)
call(model, render, w0=10)
call(ingest, analysis, vertical=False, bend=.4, w0=14)
call(analysis, sview, w0=14)
call(analysis, serve, vertical=False, bend=.7, w0=10)
call(ui, render, vertical=False, w0=8)
call(ui, sview, w0=8)
call(ui, cview, vertical=False, w0=8, bend=.6)
call(context, cview, w0=14)
call(sview, nvim, w0=6, vertical=False, bend=.3, op=.35)

# the run, entry to exit
f.dice(main.cx + 50, main.cy - 4, 1)
f.dice(ingest.cx - 76, ingest.cy - 44, 2)
f.dice(model.cx + 56, model.cy - 6, 3)
f.dice(render.cx + 6, render.cy + 62, 4)
f.dice(p_st.x + p_st.w - 20, p_st.y - 14, 5, size=30)
f.dice(p_cx.x + p_cx.w - 20, p_cx.y - 14, 6, size=30)
f.flow([(120, t_build.bottom + 8), (150, 306), (main.cx - 28, main.cy - 6)])
f.flow([(main.cx + 22, main.cy + 20), (350, 350), (366, 420), (366, 560), (300, 630), (ingest.cx + 52, ingest.cy - 10)])
f.flow([(ingest.cx + 50, ingest.cy + 20), (300, 720), (model.cx - 30, model.cy)])
f.flow([(model.cx + 24, model.cy + 20), (render.cx - 30, render.cy - 24)])
f.flow([(render.cx + 4, render.cy - 40), (440, 600), (430, 420), (440, SY + 250)])
f.flow([(520, SY + 60), (544, SY + 84), (554, SY + 100)])
f.flow([(580, SY + 100), (p_st.x - 6, SY + 60)])
f.flow([(p_st.x + p_st.w + 6, SY + 60), (1018, SY + 100)])
f.flow([(1042, SY + 100), (p_cx.x - 6, SY + 60)])
f.flow([(p_cx.x + p_cx.w + 6, SY + 20), (1480, 140), (WX1 - 66, WY0 + 40)])

# ------------------------------------------------------------------ below the waterline: foreign things
tr = f.cylinder(476, 1096, 92, 92)
f.lit(tr.cx - 60, tr.cy + 84, "~/.claude/projects/", size=17)
yy = f.crystal(620, 1056, 42, 2)
rl = f.crystal(900, 1056, 50, 3)
x11 = f.crystal(1010, 1136, 54, 4)
ts = f.crystal(760, 1120, 54, 5)
gt = f.crystal(1140, 1040, 36, 6)
rp = f.cylinder(1250, 1110, 80, 80)
nv = f.crystal(1830, 1090, 54, 8)
for b, s, sz in ((yy, "yyjson", 18), (rl, "raylib", 20), (ts, "tree-sitter", 18), (gt, "git", 20), (nv, "Neovim", 20)):
    f.name(b.cx, b.cy + 7, s, anchor="middle", fill="#cdeaf6", size=sz, halo=HALO)
f.name(x11.cx, x11.cy + 7, "X11 OpenGL", anchor="middle", fill="#cdeaf6", size=17, halo=HALO)
f.lit(rp.cx - 44, rp.cy + 76, "your-repo", size=17)


def root(pts, w0=8):
    f.vine(pts, FOREIGN, w0=w0, w1=4, opacity=.85, layer="ribbon")


root([ingest.at(-50, .85), (360, 820), (440, 960), (tr.cx - 10, tr.cy - 52)], 14)
root([context.at(-120, .85), (1200, 1000), (700, 1000), (tr.cx + 30, tr.cy - 50)], 10)
root([ingest.at(-20, .85), (480, 860), yy.at(110, .95)], 6)
root([render.at(-60, .85), (760, 960), rl.at(150, .95)], 9)
root([rl.at(-40, .95), x11.at(120, .95)], 9)
root([ui.at(-80, .85), (720, 1000), ts.at(100, .95)], 8)
root([analysis.at(-60, .85), (1100, 960), gt.at(90, .95)], 8)
root([analysis.at(-40, .85), (1200, 980), (rp.cx, rp.cy - 46)], 8)
root([nvim.at(-40, .85), (1700, 960), nv.at(120, .95)], 7)

# ------------------------------------------------------------------ breaks: real failures, red tendril to the cause
BS = 0.78
b_ren = f.picture(CAP / "t-rename.png", 24, 1026, BS)
f.terminal(b_ren, broken=True)
f.crack(24, 1026, 28)
f.vine([(b_ren.x + b_ren.w + 6, 1090), (tr.cx - 46, tr.cy)], RED, w0=5, dash="3 10")
f.vine([(tr.cx - 30, tr.cy - 56), (400, 860), ingest.at(-40, 1.0)], RED, w0=5, dash="3 10")
f.crack(ingest.cx + 30, ingest.cy + 26, 20)

b_nod = f.picture(CAP / "t-nodisplay.png", 1330, 1050, BS)
f.terminal(b_nod, broken=True)
f.crack(1330, 1050, 28)
f.vine([(b_nod.x - 6, 1150), (1150, 1180), x11.at(-30, 1.0)], RED, w0=5, dash="3 10")
f.vine([x11.at(150, 1.0), (800, 1010), (600, 920), render.at(-40, 1.0)], RED, w0=5, dash="3 10")
f.crack(render.cx + 24, render.cy + 20, 18)

b_nos = f.picture(CAP / "t-nosessions.png", 24, 850, BS)
f.terminal(b_nos, broken=True)
f.crack(24, 850, 28)
f.vine([(b_nos.x + b_nos.w + 6, 930), (430, 980), (tr.cx, tr.cy - 56)], RED, w0=5, dash="3 10")

f.save(sys.argv[1])
