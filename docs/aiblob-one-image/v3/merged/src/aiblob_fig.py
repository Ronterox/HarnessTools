"""aiblob, book figure.  uv run --with pillow --with shapely --with fonttools --with brotli python aiblob_fig.py OUT.svg"""
import sys
from pathlib import Path

from book import Fig, P

CAP = Path(__file__).resolve().parents[3] / "v2" / "preview" / "captures" / "aiblob"
C = dict(timeline="#f2b33d", replay="#f0705a", analyze="#5fd0d8", areas="#c9e86a", label="#e9a3c9", diffs="#9aa7ff",
         index="#6f8ef7", live="#ff9b4f", tests="#c3cbd6", exp="#b594ff", json="#ffd166")


def H(i, c0, c1):
    return (14 + c0 * 9.6 - 1, 12 + 22.08 * i + 1, (c1 - c0) * 9.6 + 2, 20.5)


def L(i, j=None, c0=0, c1=45):
    j = i if j is None else j
    return (8 + c0 * 9.6, 12 + 22.08 * i, 12 + (c1 - c0) * 9.6, 22.08 * (j - i + 1))


f = Fig("aiblob maps an AI coding session")

# ================================================================ line 1: the run, as seen
TOP = 150
GAPW = 36
MAP = (200, 70, 880, 540)       # the map area of a page capture, CSS px
BAR = (360, 728, 880, 52)        # the step bar under it
c1 = f.capture("c1", CAP / "t-start.png", 30, TOP, 0.64, [L(0, 2, 0, 45), L(5, 6, 0, 45)], frame="term",
               color=C["timeline"], hl=[(0, H(1, 0, 45)), (1, H(6, 0, 16))])
PS = 0.31
c2 = f.capture("c2", CAP / "p-step9.png", c1.x + c1.w + GAPW + 3, TOP, PS, [MAP, BAR], url="/?step=9",
               color=C["index"], hl=[(1, (690, 730, 30, 50))])
c3 = f.capture("c3", CAP / "p-map.png", c2.x + c2.w + GAPW + 3, TOP, PS, [MAP, BAR], url="/?step=18",
               color=C["index"], hl=[(1, (1205, 730, 34, 50))])
c4 = f.capture("c4", CAP / "p-drill.png", c3.x + c3.w + GAPW + 3, TOP, PS, [MAP],
               color=C["index"], hl=[])
c6 = f.capture("c6", CAP / "p-live.png", 1890 - 880 * PS - 3, TOP, PS, [(400, 0, 880, 44), MAP], url="/index.html?live=1",
               color=C["live"], hl=[(0, (722, 10, 68, 26))])
c5 = f.capture("c5", CAP / "t-live.png", c4.x + c4.w + GAPW, TOP, 0.56, [L(0, 0, 0, 34), L(2, 2, 0, 45), L(4, 4, 0, 37), L(14, 14, 0, 30)],
               frame="term", color=C["live"], hl=[(1, H(2, 9, 45)), (2, H(4, 9, 37)), (3, H(14, 0, 25))])
f.emoji("🖱️", c4.x - GAPW / 2 - 1, TOP + 70, 26, iid="click")
cards = [c1, c2, c3, c4, c5, c6]
for i, c in enumerate(cards):
    f.dice(f"d{i + 1}", c.x + 16, TOP - 26, i + 1)
f.chevron("v1", c2.x - GAPW / 2 - 2, TOP + 70, s=8)
f.keycap("k_right", c3.x - GAPW / 2 - 2, TOP + 70, "→", 18)
f.chevron("v4", c5.x - GAPW / 2, TOP + 70, s=8)
f.chevron("v5", c6.x - (c6.x - c5.x - c5.w) / 2 - 2, TOP + 70, s=8)
f.chip(c2.x + 76, TOP - 20, "make serve", 18, iid="n_serve")

f.emoji("🧑‍💻", c1.x + 50, TOP - 28, 30, iid="dev")
f.name(c1.x + 72, TOP - 18, "developer", iid="n_dev")
f.emoji("🌐", c2.x + 50, TOP - 28, 28, iid="ic_page")
f.emoji("📡", c5.x + 50, TOP - 28, 28, iid="ic_live")


# ================================================================ membrane: own code
f.membrane([(40, 580), (120, 476), (420, 466), (800, 472), (1200, 466), (1600, 470), (1860, 496), (1892, 620),
            (1840, 766), (1500, 782), (1100, 778), (700, 786), (300, 784), (70, 752), (30, 660)])
K = 1.5
timeline = f.blob("timeline", 190, 560, 568, C["timeline"], 5, K, icon="🎞️")
replay = f.blob("replay", 210, 700, 1234, C["replay"], 7, K, icon="📼")
analyze = f.blob("analyze", 440, 690, 6080, C["analyze"], 9, K, icon="🔬")
areas = f.blob("areas", 640, 690, 1081, C["areas"], 11, K, icon="🧭")
json = f.cylinder("json", 790, 690, 34, 40)
label = f.blob("label", 990, 690, 837, C["label"], 13, K, icon="🏷️")
diffs = f.blob("diffs", 1150, 700, 672, C["diffs"], 15, K, icon="🧾")
index = f.blob("index", 860, 545, 4486, C["index"], 17, K, icon="🗺️")
tests = f.blob("tests", 1360, 660, 13100, C["tests"], 19, K, hollow=True)
f.emoji("✅", tests.cx, tests.cy - 22, 38, reg=False)
exp = f.blob("exp", 1580, 680, 8800, C["exp"], 23, K, hollow=True)
f.emoji("🧪", exp.cx, exp.cy - 22, 36, reg=False)
live = f.blob("live", 1700, 560, 766 + 1773, C["live"], 29, K, icon="📡")

f.name(timeline.cx + timeline.r + 8, timeline.cy + 8, "timeline.py", iid="n_timeline")
f.name(replay.cx - replay.r - 8, replay.cy - 8, "replay.py", anchor="end", iid="n_replay")
f.name(analyze.cx, analyze.cy - analyze.r - 14, "analyze.py lang_*.py", anchor="middle", iid="n_analyze")
f.name(areas.cx, areas.cy - areas.r - 12, "areas.py clusters.py", anchor="middle", iid="n_areas")
f.lit(json.cx + 36, json.cy - 40, "web/timeline.json", 18, iid="n_json")
f.name(label.cx + label.r + 8, label.cy + 8, "label.py", iid="n_label")
f.name(diffs.cx, diffs.cy + diffs.r + 24, "diffs.py", anchor="middle", iid="n_diffs")
f.name(index.cx + index.r + 8, index.cy + 8, "web/index.html", iid="n_index")
f.name(tests.cx, tests.cy + 30, "tests/", anchor="middle", iid="n_tests")
f.lit(exp.cx, exp.cy + 28, "web/atlas/", 18, anchor="middle", iid="n_exp")
f.name(live.cx - live.r - 8, live.cy + 8, "live.py liveserve.py", anchor="end", iid="n_live")


def up(iid, blob, card, ax, color, deg=90, mid=None, w0=9):
    pts = [blob.at(deg, 0.85)] + (mid or []) + [(ax, card.y + card.h - 2)]
    return f.tendril(iid, pts, color, blob.id, card.id, w0=w0, w1=3)


up("u_c1", timeline, c1, timeline.cx, C["timeline"], 90)
up("u_c2", index, c2, c2.x + c2.w - 26, C["index"], 150, [(c2.x + c2.w - 26, 476)])
up("u_c3", index, c3, c3.x + 26, C["index"], 90, [(c3.x + 26, 476)])
up("u_c4", index, c4, c4.x + 26, C["index"], 30, [(c4.x + 26, 476)])
up("u_c5", live, c5, c5.x + c5.w - 30, C["live"], 120, [(c5.x + c5.w - 30, 476)])
up("u_c6", live, c6, c6.x + c6.w - 30, C["live"], 60, [(c6.x + c6.w - 30, 476)])

# ---------------- the run inside: one way through, left to right
def flow(iid, a, b, pa, pb, color, mid=None):
    f.tendril(iid, [pa] + (mid or []) + [pb], color, a, b, w0=6, w1=2.5, opacity=.85, head=True)


flow("e_tr", "timeline", "replay", timeline.at(-100, .9), replay.at(95, 1.15), C["timeline"])
flow("e_ra", "replay", "analyze", replay.at(0, .9), analyze.at(180, 1.06), C["replay"])
flow("e_aa", "analyze", "areas", analyze.at(0, .9), areas.at(180, 1.15), C["analyze"])
flow("e_aj", "areas", "json", areas.at(0, .9), (json.cx - 24, json.cy), C["areas"])
S_jl = f.tendril("e_lj", [(json.cx + 22, json.cy), label.at(180, 1.15)], C["json"], "json", "label", w0=6, w1=2.5, opacity=.85, head=True)
gq = S_jl[len(S_jl) // 2]
f.gate("g_relabel", gq[0], gq[1], on=("e_lj",))
f.lit(gq[0] - 60, gq[1] + 48, "--relabel-at 0.2", 16, iid="n_relabel")
flow("e_ji", "json", "index", (json.cx, json.cy - 30), index.at(-120, 1.12), C["json"])

# ---------------- rules: a gate where it bites, the real output beside it
GY = 412
f.gate("g_step", c3.x + 26, GY, on=("u_c3",))
f.capture("r3", CAP / "p-map.png", c3.x + 50, GY - 16, 0.66, [(14, 690, 404, 26)], frame="bare", color=P["rule"],
          hl=[(0, (16, 693, 48, 20)), (0, (318, 693, 96, 20))], hlcolor=P["rule"])
f.gate("g_blob", c4.x + 26, GY, on=("u_c4",))
f.capture("r4", CAP / "p-drill.png", c4.x + 50, GY - 36, 0.9, [(18, 58, 300, 54)], frame="bare", color=P["rule"], after=True,
          hl=[(0, (22, 92, 150, 18))], hlcolor=P["rule"])
gp = (areas.cx + 52, 690)
f.gate("g_size", gp[0], gp[1], on=("e_aj",))
f.lit(areas.cx - 140, 772, "SPLIT_LINES, SPLIT_FUNCS = 500, 50", 16, iid="n_split")

f.gate("g_lag", c5.x + c5.w - 30, GY, on=("u_c5",))
f.lit(c5.x + c5.w - 60, GY + 6, "--lag 60", 18, anchor="end", iid="n_lag")

# ================================================================ the band of foreign things
BY0, BY1 = 796, 872
f.band(BY0, BY1)
BC = (BY0 + BY1) / 2
trans = f.cylinder("x_tr", 160, BC, 34, 40)
f.lit(184, BC + 7, "~/.claude/projects/", 18, iid="n_tr")
ts = f.ext("x_ts", analyze.cx, BC, 22, "tree-sitter", size=21)
browser = f.ext("x_br", 1240, BC, 22, "browser", size=21)
http = f.ext("x_http", 1660, BC, 22, "http.server", size=21)


def down(iid, blob, ext, deg=-90, mid=None):
    pts = [blob.at(deg, .85)] + (mid or []) + [(ext.cx, ext.cy - ext.r * 0.86)]
    f.tendril(iid, pts, "#8a98a8", blob.id, ext.id, w0=3, w1=3, dash="6 6", opacity=.8)


down("h_tr", replay, trans, -80)
down("h_ts", analyze, ts, -90)
down("h_br", index, browser, -50, [(1000, 612), (1240, 630)])
down("h_http", live, http, -100, [(1700, 700)])

# ================================================================ breaks
CY0, CH = 888, 300
CW = (1860 - 2 * 20) / 3
lanes = ["🧑‍💻", "🌐", "📡"]


def chip(s, icon=None):
    def draw(x, y):
        if icon:
            f.emoji(icon, x + 12, y, 28, iid=f"ci_{s[:6]}")
            x += 36
        f.chip(x + 8, y + 7, s, 19, iid=f"kc_{s[:6]}", color=P["brk"])
    return draw


def ev1(x, y):
    f.capture("ev1", CAP / "t-nomodule.png", x, y, 0.7, [L(0, 0, 0, 28), L(2, 2, 0, 32)], frame="term",
              color="#55636e", hl=[(1, H(2, 0, 19))], hlcolor=P["brk"])


def ev2(x, y):
    f.capture("ev2", CAP / "e-noschema.png", x, y, 0.2, [(300, 60, 680, 420)], frame="bare", color=P["brk"])


for n, (cul, fails, ev) in enumerate([(chip("rm resource_facts.py"), (1, 0, 1), ev1),
                                       (chip("del(.schema)"), (0, 2, 0), ev2),
                                       (chip("demo/labels.json", "🗑️"), (2, 2, 2), None)], 1):
    f.break_card(n, 30 + (n - 1) * (CW + 20), CY0, CW, CH, lanes, fails, cul, ev, ev_at="right", lane_end=250)

bad = f.check()
f.save(sys.argv[1])
sys.exit(2 if bad else 0)
