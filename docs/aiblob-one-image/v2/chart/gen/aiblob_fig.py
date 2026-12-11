"""aiblob as a chart. Numbers from facts/aiblob.md: lines per component (section 5); two ways through (batch, live)."""
import math
import sys
from pathlib import Path

from chartkit import Fig, INK, RED, blob_path, icon

HERE = Path(__file__).resolve().parent
WEB = HERE / "shots"
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parent / "aiblob.svg"

BLUE, GREEN, VIOLET = "#2B66F6", "#0FA05A", "#8E44E8"   # which way through: recorded session / live session / names for blobs
DOOR, DATA, SHOW, WIRE = "#1A2947", "#0A5F6B", "#7A2E63", "#55627A"  # kind of work: entry / turning records into a map / showing / naming
STORE = "#BFE6E2"
U = 14     # px of ribbon per way that uses the path
KA = 0.95  # px of radius per sqrt(line): this image's own scale


def R(lines):
    return KA * math.sqrt(lines)


f = Fig(baseline=745, strip_top=925)
f.text(40, 64, "aiblob — map of what AI changed", "title", "start")
f.hull([(548, 330), (585, 150), (880, 100), (1250, 96), (1530, 125), (1590, 400), (1586, 650), (1500, 736), (1200, 740), (880, 736), (640, 728), (556, 560)])
f.text(50, 850, "external", "axis", "start")

# ---------------------------------------------------------------- own code (area = lines)
f.blob("timeline", 594, 300, 568, DOOR, "play", "timeline.py", "above", r=R(568), icon_size=22)
f.blob("live", 594, 500, 766, DOOR, "clockarrow", "live.py", "below", r=R(766), icon_size=26)
f.blob("replay", 737, 400, 1234, DATA, "transcript", None, r=R(1234), icon_size=34)
f.text(760, 348, "replay.py", "n", "end")
f.blob("analyze", 907, 400, 6080, DATA, "branch", "analyze.py", r=R(6080))
f.blob("areas", 1077, 400, 1081, DATA, "scissors", None, r=R(1081), icon_size=32)
f.text(1062, 352, "areas.py", "n", "middle")
f.blob("label", 1336, 404, 837, WIRE, "tag", None, r=R(837), icon_size=28)
f.text(1300, 412, "label.py", "n", "end")
f.blob("liveserve", 1492, 612, 1773, DOOR, "socket", "liveserve.py", "below", r=R(1773))
f.blob("page", 1472, 262, 4486, SHOW, "windows", "index.html", r=R(4486))

# own data, made at run time
f.store("tl", 1222, 236, 92, 54, STORE, DATA, "web/timeline.json", name_y=188)
f.store("store", 1150, 606, 92, 54, STORE, DATA)
f.store("cache", 1416, 476, 80, 48, "#E3D4FA", VIOLET, "demo/labels.json", name_x=1372, name_y=544)

# ---------------------------------------------------------------- who starts it, and the two ways through
f.actor("dev", 86, 262, "person", INK, size=64)
tw, th, ys = f.terminal(30, 300, ["$ make timeline", "$ make serve", '$ make live NAME=x PROJECT="dir…" ROOT=…', "$ make live-serve NAME=x LABELS=…"])
tx = 30 + tw
f.ribbon("r_start_b", (tx, ys[0] - 6), (572, 300), [(BLUE, U)], a0=0, a1=-20, chev=())
f.ribbon("r_start_g", (tx, ys[2] - 6), (569, 494), [(GREEN, U)], a0=0, a1=40, chev=())
f.ribbon("r_tl_replay", (616, 306), (708, 386), [(BLUE, U)], a0=20, a1=50, chev=(0.5,))
f.ribbon("r_live_replay", (620, 494), (708, 416), [(GREEN, U)], a0=-20, a1=-50, chev=(0.5,))
f.ribbon("r_replay_an", (768, 400), (835, 400), [(BLUE, U), (GREEN, U)], chev=())
f.ribbon("r_an_areas", (980, 400), (1048, 400), [(BLUE, U), (GREEN, U)], chev=())
f.ribbon("r_areas_tl", (1100, 384), (1178, 244), [(BLUE, U)], a0=-45, a1=-20, chev=(0.5,))
f.ribbon("r_tl_page", (1268, 240), (1410, 256), [(BLUE, U)], a0=0, a1=10, chev=(0.5,))
f.ribbon("r_areas_store", (1098, 422), (1150, 574), [(GREEN, U)], a0=60, a1=90, chev=(0.55,))
f.ribbon("r_store_serve", (1196, 610), (1452, 612), [(GREEN, U)], chev=(0.45,))
f.ribbon("r_serve_page", (1500, 572), (1500, 322), [(GREEN, U)], a0=-90, a1=-90, chev=(0.5,))
f.add("roots", f'<path d="M{tx},{ys[1] - 6} C{tx + 24},{ys[1] - 6} {tx + 6},84 {tx + 70},84 H1560 Q1596,84 1606,90" fill="none" stroke="{BLUE}" stroke-width="4"/>'
               f'<path d="M-6,-8 L5,0 L-6,8" transform="translate(1100,84)" fill="none" stroke="{BLUE}" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>'
               f'<path d="M{tx},{ys[3] - 6} C{tx + 30},{ys[3] - 6} {tx + 10},722 {tx + 80},722 H1340 Q1372,722 1386,712" fill="none" stroke="{GREEN}" stroke-width="4"/>'
               f'<path d="M-6,-8 L5,0 L-6,8" transform="translate(1040,722)" fill="none" stroke="{GREEN}" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>')
# what it reads: the agent's transcripts come up from outside
f.ribbon("r_in", (735, 800), (737, 434), [("#8A94A6", 26)], a0=-90, a1=-90, chev=(0.3, 0.7), opacity=0.9)
# names for blobs: asked from a local model, kept in a cache, written onto the map
f.ribbon("r_llm_label", (1336, 800), (1336, 432), [(VIOLET, 8)], a0=-90, a1=-90, chev=(0.2,))
f.ribbon("r_label_tl", (1318, 384), (1262, 262), [(VIOLET, 8)], a0=-110, a1=-150, chev=(0.6,))
f.ribbon("r_label_cache", (1356, 424), (1378, 468), [(VIOLET, 8)], a0=50, a1=40, chev=())
f.chip(1250, 350, "--relabel-at 0.2")
f.chip(1392, 716, "127.0.0.1:8791")

# rules sit on the rim of the part that decides them
RULES = [(766, 372, "bubble", None, None), (907, 322, "sizes", None, None), (1052, 428, "merge", None, None)]


def plate(x0, y0, w, h, words, ws, glyphs):
    """A rule shown, not told: one small picture per name, the names under their pictures (one label)."""
    nat = len(words) * 11.4
    start = x0 + (w - nat - ws * (len(words.split()) - 1)) / 2
    f.add("top", f'<rect x="{x0}" y="{y0}" width="{w}" height="{h}" rx="10" fill="{INK}" opacity="0.9" transform="translate(2.5,3)"/>'
                 f'<rect x="{x0}" y="{y0}" width="{w}" height="{h}" rx="10" fill="#fff" stroke="{INK}" stroke-width="2"/>')
    cx, xs = start, []
    for wd in words.split():
        xs.append(cx + len(wd) * 11.4 / 2)
        cx += len(wd) * 11.4 + 11.4 + ws
    for gx, g in zip(xs, glyphs):
        f.add("top", g(gx, y0 + 30))
    f.add("top", f'<text class="r" x="{start:.1f}" y="{y0 + h - 12}" text-anchor="start" style="word-spacing:{ws}px">{words}</text>')


def dot(x, y, r=4.5, fill=DATA):
    return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{fill}"/>'


def line(x1, y1, x2, y2, col=DATA, dash=""):
    return f'<path d="M{x1:.1f},{y1:.1f} L{x2:.1f},{y2:.1f}" stroke="{col}" stroke-width="2.6" stroke-linecap="round" fill="none"{dash}/>'


# what a blob is: one way in plus what only it reaches; shared by several = hub; reached by none = orphan
g_blob = lambda x, y: (f'<path d="{blob_path(x + 2, y, 21, "gb")}" fill="#D8EFEC" stroke="{DATA}" stroke-width="2.6"/>' + line(x - 10, y, x + 7, y - 8) + line(x - 10, y, x + 8, y + 8)
                       + f'<path d="M{x - 30:.1f},{y:.1f} H{x - 17:.1f}" stroke="{INK}" stroke-width="3" stroke-linecap="round"/><path d="M{x - 21:.1f},{y - 5:.1f} l6,5 l-6,5" fill="none" stroke="{INK}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>'
                       + dot(x - 10, y, 5.5, INK) + dot(x + 8, y - 8, 4) + dot(x + 9, y + 8, 4))
g_hub = lambda x, y: (line(x - 18, y - 13, x + 8, y) + line(x - 18, y + 13, x + 8, y) + dot(x - 18, y - 13, 5.5, INK) + dot(x - 18, y + 13, 5.5, INK)
                      + f'<circle cx="{x + 10:.1f}" cy="{y:.1f}" r="8" fill="#F0B400" stroke="{INK}" stroke-width="2.4"/>')
g_orphan = lambda x, y: f'<circle cx="{x:.1f}" cy="{y:.1f}" r="15" fill="none" stroke="#8A94A6" stroke-width="2.4" stroke-dasharray="3 5"/>' + dot(x, y, 5, "#8A94A6")
# readable sizes: small ones fold into a host, big ones are cut, the rest is grouped
g_fold = lambda x, y: (f'<circle cx="{x + 8:.1f}" cy="{y:.1f}" r="14" fill="#D8EFEC" stroke="{DATA}" stroke-width="2.6"/>' + dot(x - 17, y, 4.5)
                       + f'<path d="M{x - 11:.1f},{y:.1f} H{x:.1f}" stroke="{INK}" stroke-width="3" stroke-linecap="round"/><path d="M{x - 3:.1f},{y - 5:.1f} l6,5 l-6,5" fill="none" stroke="{INK}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>')
g_cut = lambda x, y: (f'<path d="M{x - 3:.1f},{y - 16:.1f} a16,16 0 0 0 0,32 z" fill="#D8EFEC" stroke="{DATA}" stroke-width="2.6"/><path d="M{x + 5:.1f},{y - 16:.1f} a16,16 0 0 1 0,32 z" fill="#D8EFEC" stroke="{DATA}" stroke-width="2.6"/>'
                      + f'<path d="M{x + 1:.1f},{y - 22:.1f} V{y + 22:.1f}" stroke="{RED}" stroke-width="2.6" stroke-dasharray="4 4"/>')
g_areas = lambda x, y: (f'<rect x="{x - 24:.1f}" y="{y - 17:.1f}" width="48" height="34" rx="12" fill="none" stroke="{INK}" stroke-width="2.4" stroke-dasharray="4 4"/>'
                        + dot(x - 11, y - 3, 6) + dot(x + 6, y + 5, 5) + dot(x + 9, y - 8, 4))

# ---------------------------------------------------------------- what comes out (genuine screenshots of the page)
TX, TW = 1652, 240
h1 = f.thumb("o_map", TX, 118, TW, WEB / "screenshot-real-step18.png", SHOW, "person")
y2 = 118 + h1 + 56
h2 = f.thumb("o_drill", TX, y2, TW, WEB / "screenshot-real-login-drill.png", SHOW, "person")
f.ribbon("r_page_map", (1532, 244), (TX - 4, 118 + h1 / 2), [(SHOW, 12)], a0=-10, a1=0, chev=(0.5,))
f.ribbon("r_page_drill", (1524, 296), (TX - 4, y2 + h2 / 2), [(SHOW, 12)], a0=35, a1=0, chev=(0.6,))
f.chip(1892, 100, "127.0.0.1:8790/?step=18", anchor="end")
# in the page: a click goes into a blob, one key plays the steps
f.keycap(TX + 44, y2 + h2 + 46, "Space")
f.keycap(TX + TW - 26, 118 + h1 + 26, "Esc")
for kx, d in ((TX + 112, -1), (TX + 156, 1)):  # the two arrow keys, drawn (one step back, one step on)
    f.add("thumbs", f'<rect x="{kx - 19}" y="{y2 + h2 + 27}" width="38" height="44" rx="9" fill="{INK}"/><rect x="{kx - 19}" y="{y2 + h2 + 27}" width="38" height="37" rx="9" fill="#fff" stroke="{INK}" stroke-width="2.5"/>'
                    f'<path d="M{kx - 9 * d},{y2 + h2 + 45.5} h{18 * d} m{-7 * d},-7 l{7 * d},7 l{-7 * d},7" fill="none" stroke="{INK}" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>')
f.add("thumbs", "".join(
    f'<rect x="{TX + 190 + i * 12}" y="{y2 + h2 + 58 - hh}" width="8" height="{hh}" rx="2" fill="{"#2FD27C" if i != 2 else INK}"/>' for i, hh in enumerate([12, 22, 26, 20, 16])))
f.text(TX + TW / 2 - 22, 118 + h1 + 36, "drill-down", "r", "end", layer="thumbs")
cxm = TX + TW / 2
f.add("thumbs", f'<path d="M{cxm},{118 + h1 + 8} v38" stroke="{SHOW}" stroke-width="6" stroke-linecap="round"/>'
                f'<path d="M{cxm - 9},{118 + h1 + 36} l9,10 l9,-10" fill="none" stroke="{SHOW}" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"/>'
                f'<path d="M{cxm + 22},{118 + h1 + 12} l0,26 l7,-6 l5,11 l5,-2 l-5,-11 l9,-1 z" fill="#fff" stroke="{INK}" stroke-width="2.5" stroke-linejoin="round"/>'
                f'<path d="M{cxm + 14},{118 + h1 + 8} l-7,-5 M{cxm + 22},{118 + h1 + 4} v-8 M{cxm + 30},{118 + h1 + 8} l7,-5" stroke="{INK}" stroke-width="2.5" stroke-linecap="round"/>')

# ---------------------------------------------------------------- below the ground line: not this app's code
f.rock("claude", 735, 836, 0, None, "~/.claude/projects/", shape="cyl", cls="lit", w=92, h=58)
f.rock("ts", 950, 836, 38, "tree", "tree-sitter")
# who writes the transcripts: an AI coding agent, outside
f.add("ext", f'<circle cx="572" cy="836" r="36" fill="#fff" stroke="{INK}" stroke-width="3.5"/>' + icon("robot", 572, 836, 46, c=INK, bg="#fff") + f'<path d="M614,836 H676" stroke="{INK}" stroke-width="6" stroke-dasharray="0.1 11" stroke-linecap="round"/><path d="M668,827 l10,9 l-10,9" fill="none" stroke="{INK}" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>')
f.rock("llm", 1336, 836, 38, "brain", "llama-server")
f.root("root_ts", (866, 462), (950, 796), a0=100, a1=80)

# ---------------------------------------------------------------- breaks: each way through as a lane
LANES = [dict(ic="play", col=BLUE, wd=13), dict(ic="clockarrow", col=GREEN, wd=13), dict(ic="tag", col=VIOLET, wd=7)]
NODES = [dict(id="replay", fx=0.16, rows=(0, 1), ic="transcript", fill=DATA),
         dict(id="analyze", fx=0.36, rows=(0, 1), ic="branch", fill=DATA),
         dict(id="label", fx=0.36, rows=(2, 2), ic="tag", fill=WIRE),
         dict(id="tl", fx=0.6, rows=(0, 0), ic=None, fill=STORE, shape="cyl"),
         dict(id="store", fx=0.6, rows=(1, 1), ic=None, fill=STORE, shape="cyl"),
         dict(id="cache", fx=0.6, rows=(2, 2), ic=None, fill="#E3D4FA", shape="cyl"),
         dict(id="page", fx=0.86, rows=(0, 2), ic="windows", fill=SHOW)]
CW, CH, CY = 918, 254, 937
cards = [
    dict(culprit=dict(node="analyze", ic="cross"), cut={0: 0.36, 1: 0.36, 2: 0.36}, extra_dead=("label",), label="resource_facts.py", label_at=(240, 1168, "start")),
    dict(culprit=dict(node="cache", ic="cross"), cut={2: 0.6}, label="demo/labels.json", label_at=(420, 1168, "start")),
]
for i, c in enumerate(cards):
    cx = 30 + i * 942
    la = c.get("label_at")
    cul = dict(c["culprit"], dead_nodes=c.get("extra_dead", ()))
    f.lane_card(cx, CY, CW, CH, LANES, NODES, cul, c["cut"], label=c.get("label"),
                label_at=(cx + la[0], la[1], la[2]) if la else None, lane_gap=58, top=44, dim=c.get("dim"), rr=23)

for rx, ry_, ic_, nm, anc in RULES:
    f.add("top", f'<circle cx="{rx}" cy="{ry_}" r="19" fill="{INK}" stroke="#fff" stroke-width="3.5"/>' + icon(ic_, rx, ry_, 26, c="#FFD23F", bg=INK, sw=4.6))
    if nm:
        f.text(rx + 26, ry_ - 8, nm, "r", "start")
plate(772, 210, 270, 92, "blob hub orphan", 30, [g_blob, g_hub, g_orphan])
g_named = lambda x, y: (f'<path d="{blob_path(x - 6, y + 4, 19, "named")}" fill="#D8EFEC" stroke="{DATA}" stroke-width="2.6"/>'
                        f'<path d="M{x + 8},{y - 18} h14 l12,12 l-10,10 l-16,-16 z" fill="{VIOLET}" stroke="#fff" stroke-width="2"/><circle cx="{x + 16}" cy="{y - 11}" r="2.4" fill="#fff"/>')
plate(1206, 424, 92, 88, "blob", 0, [g_named])
plate(880, 488, 222, 88, "fold cut areas", 18, [g_fold, g_cut, g_areas])

f.save(OUT)
print("wrote", OUT)
