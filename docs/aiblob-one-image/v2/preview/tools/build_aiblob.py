"""aiblob: preview-first figure.  usage: uv run --with pillow python build_aiblob.py OUT.svg"""
import sys
from pathlib import Path

from figkit import Fig, RED, FOREIGN, INK, DIM, anchor

CAP = Path(__file__).resolve().parents[1] / "captures" / "aiblob"
f = Fig("aiblob maps an AI coding session", waterline=975)

C = dict(replay="#f0705a", analyze="#4fb4f2", areas="#52d6d0", timeline="#f2b33d", diffs="#e3d44f", label="#f08bc4",
         live="#b6e36a", liveserve="#4fcf86", page="#a98bf5", tests="#c9d3df", exp="#9aa7b8", data="#7b8ef7")
HALO = "#123445"

# ------------------------------------------------------------------ the strip: real use, in order
t_start = f.picture(CAP / "t-start.png", 24, 124, 0.72)
f.terminal(t_start)
f.region(t_start, t_start.line(8, 11), FOREIGN, pad=1)
f.lit(30, 359, "make serve", size=18)
f.emoji("▶", 40, 104, 26)
t_live = f.picture(CAP / "t-live.png", 24, 372, 0.66)
f.terminal(t_live)

p_map = f.picture(CAP / "p-map.png", 396, 158, 0.52)
f.browser(p_map, "/?step=18", color="#cfd8e3")
i_bar = f.picture(CAP / "p-map.png", 396, 586, 0.757, crop=(0, 688, 880, 30))
f.shot(i_bar, color=C["page"], sw=1.5)
f.emoji("📌", i_bar.x + i_bar.w, i_bar.y, 26)

p_drill = f.picture(CAP / "p-drill.png", 1098, 158, 0.37)
f.shot(p_drill)
f.emoji("🖱", 1080, 300, 34)
i_head = f.picture(CAP / "p-drill.png", 1098, 466, 0.8, crop=(14, 44, 330, 172))
f.shot(i_head, color=C["page"], sw=2)
f.emoji("📌", i_head.x + i_head.w, i_head.y, 26)
i_keys = f.picture(CAP / "p-legend3.png", 1098, 616, 0.8, crop=(972, 588, 290, 186))
f.shot(i_keys, color=C["page"], sw=2)
i_stain = f.picture(CAP / "screenshot-stain.png", 1346, 616, 0.78, crop=(772, 565, 337, 96))
f.shot(i_stain, color=C["diffs"], sw=2)
i_stb = f.picture(CAP / "screenshot-stain.png", 1376, 466, 0.4, crop=(480, 230, 440, 290))
f.shot(i_stb, color=C["diffs"], sw=2)

i_leg = f.picture(CAP / "p-legend.png", 1614, 158, 0.93, crop=(966, 412, 300, 190))
f.shot(i_leg, color=C["page"], sw=2.5)
i_leg2 = f.picture(CAP / "p-legend3.png", 1614, 344, 0.93, crop=(966, 108, 300, 362))
f.shot(i_leg2, color=C["page"], sw=2.5)
f.emoji("📌", i_leg.x + i_leg.w, i_leg.y, 30)

f.emoji("🧑‍💻", 640, 86, 40)
f.name(668, 96, "developer", size=21)

# ------------------------------------------------------------------ own code: blobs sized by lines
K = 2.2
live = f.blob(70, 636, 766, C["live"], 3, K)
liveserve = f.blob(90, 850, 1773, C["liveserve"], 5, K)
replay = f.blob(240, 730, 1234, C["replay"], 7, K)
analyze = f.blob(400, 810, 6080, C["analyze"], 9, K)
areas = f.blob(560, 720, 1081, C["areas"], 11, K)
timeline = f.blob(680, 800, 568, C["timeline"], 13, K)
label = f.blob(880, 880, 1605, C["label"], 15, K)
page = f.blob(950, 700, 4486, C["page"], 17, K)
diffs = f.blob(1180, 850, 672, C["diffs"], 19, K)
exp = f.blob(1500, 870, 8800, C["exp"], 21, K, hollow=True)
tests = f.blob(1770, 830, 13400, C["tests"], 23, K, hollow=True)

store = f.cylinder(70, 730, 62, 44, color="#d9f5a8", fill=C["live"], top="#d9f5a8")
tj = f.cylinder(820, 740, 76, 56, color="#ffe2a6", fill=C["timeline"], top="#ffe2a6")
lj = f.cylinder(1010, 920, 60, 44, color="#ffd0e8", fill=C["label"], top="#ffd0e8")


def tag(b, emoji, name, dx=None, dy=8, anchor_="start", es=None):
    f.emoji(emoji, b.cx, b.cy, es or min(46, b.r * 0.95))
    x = b.cx + b.r + 8 if dx is None else b.cx + dx
    f.name(x, b.cy + dy, name, anchor=anchor_)


tag(live, "📡", "live.py", dx=34, dy=-14)
tag(liveserve, "📶", "liveserve.py livelabel.py", dx=-70, dy=64)
tag(replay, "📼", "replay.py", dx=0, dy=-42, anchor_="middle")
tag(analyze, "🔬", "analyze.py lang_*.py", dx=-110, dy=96)
tag(areas, "🧭", "areas.py clusters.py", dx=-60, dy=-40)
tag(timeline, "🎞", "timeline.py", dx=-30, dy=50, anchor_="middle")
tag(label, "🏷", "label.py", dx=-44, dy=40, anchor_="end")
tag(page, "🗺", "web/index.html", dx=10, dy=88)
tag(diffs, "🧾", "diffs.py thumbs.py", dx=-30, anchor_="end")
f.emoji("🧪", exp.cx, exp.cy - 16, 44)
f.name(exp.cx, exp.cy + 36, "web/atlas/ study_server.py", anchor="middle", size=20)
f.emoji("✅", tests.cx, tests.cy - 16, 46)
f.name(tests.cx, tests.cy + 40, "tests/", anchor="middle")
f.lit(store.cx - 44, store.cy + 50, "live/NAME/", size=16)
f.lit(tj.cx - 84, tj.cy - 44, "web/timeline.json", size=16)
f.lit(lj.cx + 38, lj.cy + 8, "demo/labels.json", size=16)

# tendrils: this blob makes that region
r = f.region(t_start, t_start.line(1, 4), C["timeline"])
r = f.region(t_start, t_start.line(5, 7), C["label"])
r = f.region(t_live, t_live.line(2, 2), C["live"])
f.vine([live.at(100, .8), (60, 600), (60, t_live.bottom + 6)], C["live"], w0=9)
r = f.region(t_live, t_live.line(8, 11), C["liveserve"])
f.vine([liveserve.at(60, .8), (170, 760), (176, 620), (190, t_live.bottom + 6)], C["liveserve"], w0=9)
f.vine([page.at(100, .8), (900, 640), (880, i_bar.bottom + 4)], C["page"], w0=26, w1=12)
f.vine([page.at(20, .8), (1060, 650), (1082, 560), (1084, 420), (p_drill.x - 3, 380)], C["page"], w0=12)
f.vine([diffs.at(60, .8), (1340, 760), (1420, i_stain.bottom + 4)], C["diffs"], w0=10)


def call(a, b, w0=12, color="#dfe6f0", op=.5, bend=0.5, vertical=True):
    f.tendril(a.toward((b.cx, b.cy), 0.85), b.toward((a.cx, a.cy), 0.9), color, w0=w0, w1=2, opacity=op, layer="ribbon",
              bend=bend, vertical=vertical)


call(live, replay, w0=7, vertical=False)
call(live, store, w0=8)
call(store, liveserve, w0=8)
call(label, lj, w0=7, vertical=False)
call(diffs, page, w0=7, vertical=False)

# the run, entry to exit
f.dice(replay.cx - 56, replay.cy + 6, 1)
f.dice(analyze.cx + 4, analyze.cy - 84, 2)
f.dice(areas.cx + 54, areas.cy - 10, 3)
f.dice(timeline.cx - 50, timeline.cy - 6, 4)
f.dice(label.cx + 58, label.cy + 6, 5)
f.dice(page.cx - 86, page.cy - 34, 6)
G = dict(w=6, head=18)
f.flow([(t_start.x + t_start.w + 8, 300), (376, 340), (376, 620), (300, 670), (replay.cx + 22, replay.cy - 26)], **G)
f.flow([(replay.cx + 26, replay.cy + 20), (analyze.cx - 62, analyze.cy - 30)], **G)
f.flow([(analyze.cx + 56, analyze.cy - 40), (areas.cx - 30, areas.cy + 18)], **G)
f.flow([(areas.cx + 24, areas.cy + 22), (timeline.cx - 22, timeline.cy - 16)], **G)
f.flow([(timeline.cx + 22, timeline.cy - 12), (tj.cx - 40, tj.cy + 8)], **G)
f.flow([(timeline.cx + 26, timeline.cy + 14), (label.cx - 44, label.cy - 14)], **G)
f.flow([(label.cx - 14, label.cy - 40), (tj.cx + 10, tj.cy + 38)], **G)
f.flow([(tj.cx + 42, tj.cy - 8), (page.cx - 54, page.cy + 22)], **G)
f.flow([(timeline.cx + 26, timeline.cy), (800, 806), (1000, 800), (diffs.cx - 28, diffs.cy - 12)], **G)

# ------------------------------------------------------------------ below the waterline: foreign things
tr = f.cylinder(470, 1100, 92, 88)
f.lit(tr.cx - 96, tr.cy + 82, "~/.claude/projects/", size=17)
gt = f.crystal(610, 1150, 38, 2)
tsit = f.crystal(700, 1060, 56, 3)
ll = f.crystal(880, 1090, 62, 4)
bw = f.crystal(1120, 1060, 52, 5)
hs = f.crystal(1240, 1140, 56, 6)
pl = f.crystal(1350, 1050, 42, 7)
nvs = f.crystal(1010, 1150, 54, 8)
for b, s, sz in ((gt, "git", 20), (tsit, "tree-sitter", 18), (ll, "llama-server", 18), (bw, "browser", 20), (hs, "http.server", 18), (pl, "Pillow", 18), (nvs, "nvidia-smi", 17)):
    f.name(b.cx, b.cy + 7, s, anchor="middle", fill="#cdeaf6", size=sz, halo=HALO)


def root(pts, w0=8):
    f.vine(pts, FOREIGN, w0=w0, w1=4, opacity=.85, layer="ribbon")


root([replay.at(-80, .85), (300, 900), (420, 1000), (tr.cx - 20, tr.cy - 50)], 12)
root([replay.at(-50, .85), (540, 960), gt.at(100, .95)], 6)
root([analyze.at(-50, .85), (600, 960), tsit.at(120, .95)], 10)
root([label.at(-70, .85), (860, 1000), ll.at(100, .95)], 8)
root([page.at(-40, .85), (1060, 900), bw.at(90, .95)], 10)
root([page.at(-20, .85), (1100, 900), (1220, 1000), hs.at(100, .95)], 7)
root([diffs.at(-40, .85), (1300, 960), pl.at(110, .95)], 6)
root([label.at(-40, .85), (960, 1040), nvs.at(110, .95)], 5)
f.flow([(tr.cx - 30, tr.cy - 60), (330, 900), (replay.cx + 4, replay.cy + 40)], **G)

# ------------------------------------------------------------------ breaks: real failures, red tendril to the cause
BS = 0.78
b_mod = f.picture(CAP / "t-nomodule.png", 24, 1046, BS)
f.terminal(b_mod, broken=True)
f.crack(24, 1046, 28)
f.vine([(b_mod.x + b_mod.w - 60, b_mod.y - 6), (330, 960), analyze.at(-130, 1.0)], RED, w0=5, dash="3 10")
f.crack(analyze.cx - 40, analyze.cy + 40, 20)

b_sch = f.picture(CAP / "t-noschema.png", 1500, 990, BS)
f.terminal(b_sch, broken=True)
f.crack(1500, 990, 28)
e_ok = f.picture(CAP / "p-map.png", 1500, 1054, 0.3, crop=(320, 150, 640, 420))
f.stamp(e_ok, color="#cfd8e3", sw=2)
e_sch = f.picture(CAP / "e-noschema.png", 1716, 1054, 0.3, crop=(320, 150, 640, 420))
f.stamp(e_sch, color=RED)
f.flow([(e_ok.x + e_ok.w + 2, 1116), (e_sch.x - 8, 1116)], color=RED, w=5, head=14)
f.vine([(b_sch.x - 6, 1016), (1380, 960), (1080, 860), page.at(-60, 1.0)], RED, w0=5, dash="3 10")
f.crack(page.cx + 30, page.cy + 36, 20)

# the drill-down's own notice: no diffs folder
f.region(p_drill, (16, 176, 262, 60), RED, pad=2)
r = f.region(i_head, (14, 176, 300, 40), RED, pad=1)
f.crack(r[0], r[1], 18)
f.vine([(r[0] + 60, r[1] + r[3]), (1090, 640), (1086, 760), diffs.at(150, 1.0)], RED, w0=5, dash="3 10")

f.save(sys.argv[1])
