"""aiblob as one organism. Facts: ../../../facts/aiblob.md only."""
import sys
from pathlib import Path

from organism import Fig, PAL, HUES, blob

WEB = Path("/home/rontero/Documents/Projects/AIProjects/HarnessTools/aiblob/web")
MAP = WEB / "screenshot-real-step18.png"
SAMPLE = WEB / "screenshot.png"
STAIN = WEB / "screenshot-stain.png"
GOLD, CORAL, READ, THINK, STORE, PINK, DRAW = PAL["vessel"], "#ff8a5c", "#f6b73c", "#4fd1e8", "#7aa2ff", "#ff9ecb", "#6fdc8c"
HUES.update(replay=READ, an=THINK, out=STORE, name=PINK, lserve=CORAL, page=DRAW, exp="#c9bfae")


def minimap(f, x, y, n, layer="pic", w=92, h=60):
    """A wordless sketch of the map with n blobs."""
    pts = [(22, 20), (48, 14), (70, 26), (30, 42), (56, 44), (76, 46)][:n]
    g = [f'<g transform="translate({x},{y})"><rect width="{w}" height="{h}" rx="6" fill="#0a1117" stroke="{DRAW}" stroke-width="2.5"/>']
    for a, b in ((0, 1), (1, 2), (0, 3), (3, 4), (4, 5), (1, 4)):
        if a < n and b < n:
            g.append(f'<path d="M{pts[a][0]},{pts[a][1]} L{pts[b][0]},{pts[b][1]}" stroke="#8fa3a8" stroke-width="1.6"/>')
    for i, (cx, cy) in enumerate(pts):
        g.append(f'<circle cx="{cx}" cy="{cy}" r="{7 if i % 2 == 0 else 5}" fill="{[THINK, READ, PINK, DRAW, STORE, CORAL][i]}" fill-opacity=".5" stroke="{[THINK, READ, PINK, DRAW, STORE, CORAL][i]}" stroke-width="2"/>')
    g.append("</g>")
    f.raw("".join(g), layer)


def build():
    f = Fig("aiblob maps the app AI edits")
    K = 4.6

    # ------------------------------------------------------------ membrane = own code
    f.membrane([(430, 560), (452, 400), (560, 292), (790, 254), (1040, 254), (1210, 300), (1284, 440), (1290, 600),
                (1290, 740), (1270, 960), (1180, 1110), (1000, 1176), (760, 1184), (590, 1150), (480, 1030), (440, 800)])
    f.mouth(430, 560, ang=180, gap=84)
    f.mouth(1290, 600, ang=0, gap=64)
    f.mouth(1290, 740, ang=0, gap=50)

    # ------------------------------------------------------------ foreign bodies (external)
    f.pic("🤖", 66, 462, 62)
    f.pic("💬", 128, 452, 36)
    f.foreign(0, 0, 0, pts=[(26, 510), (300, 496), (346, 540), (338, 676), (60, 690), (20, 646)])
    for i in range(3):
        f.pic("📜", 92 + i * 70, 568, 50)
    f.lit("~/.claude/projects/", 182, 646, size=19, fill=PAL["ink"])
    # tree-sitter on analyze.py
    f.foreign(800, 196, 40, seed=11, n=5, attach=(796, 334))
    f.pic("🌳", 800, 196, 36)
    f.name("tree-sitter", 852, 204, size=22, fill=PAL["ext"], anchor="start")
    # the local model on label.py
    f.foreign(1366, 840, 44, seed=6, n=6, attach=(1222, 606))
    f.pic("🦙", 1366, 840, 40)
    f.name("llama-server", 1366, 912, size=22, fill=PAL["ext"])
    # http.server hands the file to the browser, which runs the page (own code) and shows the map
    f.foreign(1395, 600, 38, seed=3, n=6)
    f.lit("http.server 8790", 1400, 536, size=18, fill=PAL["ext"])
    f.foreign(0, 0, 0, pts=[(1446, 250), (1894, 238), (1910, 300), (1906, 1002), (1466, 1018), (1438, 960)])
    f.pic("🌐", 1668, 256, 30)
    f.name("browser", 1690, 264, size=22, fill=PAL["ext"], anchor="start")

    # ------------------------------------------------------------ organs (area = lines of code, hue = kind of work)
    f.organ(585, 470, 1234, "replay", K, seed=5)
    f.pic("⏪", 585, 458, 36)
    f.name("replay.py", 585, 534, cls="fn", size=20, fill=READ)

    f.organ(790, 420, 6080, "an", K, seed=13)
    for i, (dx, dy) in enumerate(((-96, -40), (-70, -84), (86, -60), (98, -8))):   # lang_c / go / js / sh
        f.raw(f'<path d="{blob(790 + dx, 420 + dy, 13, seed=40 + i)}" fill="{THINK}" fill-opacity=".3" stroke="{THINK}" stroke-width="2.5"/>', "organ")
    f.pic("🔬", 790, 400, 54)
    f.name("analyze.py", 790, 462, cls="fn", fill=THINK)

    f.organ(975, 440, 1081, "an", K, seed=17)
    f.pic("✂️", 975, 438, 34)
    f.name("areas.py", 975, 500, cls="fn", size=20, fill=THINK)

    f.organ(1070, 384, 568, "out", K, seed=19)
    f.pic("🎞️", 1070, 384, 28)
    f.name("timeline.py", 1070, 338, cls="fn", size=20, fill=STORE)

    f.organ(1180, 566, 1605, "name", K, seed=23)
    f.pic("🏷️", 1196, 552, 40)
    f.raw(f'<circle cx="1158" cy="552" r="15" fill="{THINK}" fill-opacity=".35" stroke="{THINK}" stroke-width="3"/>', "pic")
    f.name("label.py", 1180, 600, cls="fn", size=20, fill=PINK)

    f.organ(990, 600, 672, "out", K, seed=27)
    f.pic("🗃️", 990, 600, 28)
    f.name("diffs.py", 990, 656, cls="fn", size=20, fill=STORE)

    f.organ(590, 690, 766, "replay", K, seed=29)
    f.pic("✍️", 590, 690, 30)
    f.name("live.py", 590, 742, cls="fn", size=20, fill=READ)

    f.organ(880, 716, 1773, "lserve", K, seed=31)
    f.pic("📡", 880, 706, 40)
    f.name("liveserve.py", 880, 752, cls="fn", size=20, fill=CORAL)

    # dormant lobe: tests and the uncommitted experiments
    f.organ(690, 990, 13398, "test", K, seed=41)
    f.pic("🧪", 660, 970, 60)
    f.pic("✅", 730, 972, 44)
    f.lit("tests/", 690, 1040, size=22, fill="#e4d8ff")
    d = blob(1030, 1010, 113, seed=43)
    f.raw(f'<path d="{d}" fill="{HUES["exp"]}" fill-opacity=".2" stroke="{HUES["exp"]}" stroke-width="3.5" stroke-dasharray="12 7"/>', "organ")
    f.pic("🧫", 1030, 1026, 52)
    f.name("experiments", 1030, 1084, size=22, fill=HUES["exp"])

    # the page: own code that lives inside the browser
    f.raw(f'<path d="{blob(1545, 350, 98, seed=8, jit=.05)}" fill="url(#cyto)" stroke="{PAL["skin"]}" stroke-width="4"/>', "body")
    f.organ(1545, 350, 4486, "page", K, seed=33)
    f.pic("🗺️", 1545, 334, 52)
    f.lit("web/index.html", 1545, 392, size=18, fill="#d6f5dd")

    # ------------------------------------------------------------ start cord: how to run it
    f.pic("🧑‍💻", 50, 136, 58)
    f.terminal(122, 136)
    f.vessel([(160, 136), (300, 136), (460, 136), (560, 132), (1000, 122), (1340, 128)], width=6, chevrons=False, glow=False)
    f.vessel([(1340, 128), (1392, 200), (1396, 400), (1396, 560)], width=6, chevrons=True, glow=False, step=70)
    f.vessel([(262, 152), (330, 262), (470, 380), (552, 444)], width=9, chevrons=True, glow=False, step=48)
    f.lit("make timeline", 262, 142)
    f.lit("make serve", 470, 142)

    # ------------------------------------------------------------ the run: transcripts in, a map out
    f.vessel([(585, 470), (790, 420), (975, 440), (1070, 384), (1150, 440), (1180, 566), (1290, 600), (1395, 600)], width=15)
    f.vessel([(1395, 600), (1452, 540), (1500, 430), (1545, 350)], width=12, step=56)
    f.vessel([(1545, 380), (1570, 480), (1600, 548)], width=12, step=44)
    # food: transcripts are pulled in by replay.py (batch) and by live.py (live)
    f.vessel([(344, 592), (430, 560), (500, 520), (536, 498)], width=11, color=READ, chevrons=False, dash="3 15")
    f.arrowhead(544, 493, -32, size=17, color=READ)
    f.vessel([(430, 572), (480, 640), (548, 676)], width=9, color=READ, chevrons=False, dash="3 15")
    f.arrowhead(556, 680, 24, size=15, color=READ)
    # the product: one file, then served
    f.raw(f'<ellipse cx="1150" cy="440" rx="22" ry="27" fill="{STORE}" fill-opacity=".8" stroke="{PAL["ink"]}" stroke-width="3"/>', "bone")
    f.pic("📄", 1150, 440, 26, layer="bone")
    f.lit("web/timeline.json", 1164, 494, size=18, fill=PAL["ink"])
    # diffs sidecar
    f.vessel([(1060, 410), (1030, 520), (1000, 580)], width=5, color=STORE, step=44, glow=False)
    # live lane
    f.vessel([(590, 690), (740, 716), (880, 716), (1100, 730), (1290, 740), (1400, 730), (1462, 716)], width=7, color=CORAL, step=58, dash="26 9", glow=False)

    # ------------------------------------------------------------ what comes out (real previews) and how it is driven
    f.thumb(SAMPLE, 1650, 284, 248, crop=(.47, .50, .68, .79), frame=DRAW)
    f.thumb(SAMPLE, 1462, 556, 436, crop=(0, .31, .44, .83), frame=DRAW)
    f.thumb(MAP, 1462, 886, 436, crop=(0, .855, .56, .98), frame=DRAW)
    f.lit("/?step=18", 1540, 984)
    f.pic("🖱️", 1640, 976, 30)
    f.lit("Space ← →", 1740, 984, size=19)
    f.pic("🧑‍💻", 1860, 974, 44)

    # ------------------------------------------------------------ rules = hard parts
    B = PAL["bone"]
    # blob = an entry point and what only it reaches; hub = reached from several blobs; orphan = reached by nothing
    def miniblob(cx, cy, r, n):
        g = f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{B}" fill-opacity=".12" stroke="{B}" stroke-width="4"/>'
        g += f'<path d="M{cx - r - 14},{cy - 9} L{cx - r + 4},{cy} L{cx - r - 14},{cy + 9} Z" fill="{B}" stroke="#05090c" stroke-width="1.5"/>'
        for j in range(n):
            px, py = cx - 4 + (j % 2) * 12, cy - 9 + j * 9
            g += f'<path d="M{cx - r + 4},{cy} L{px},{py}" stroke="{B}" stroke-width="2"/><circle cx="{px}" cy="{py}" r="4" fill="{B}"/>'
        return g
    f.raw(miniblob(672, 584, 26, 3) + miniblob(672, 520, 0, 0)[:0]
          + f'<path d="M698,584 L748,584" stroke="{B}" stroke-width="3"/><path d="M742,577 L754,584 L742,591 Z" fill="{B}"/>'
          + f'<path d="M772,566 L786,574 L786,592 L772,600 L758,592 L758,574 Z" fill="{B}" stroke="#05090c" stroke-width="1.5"/>'
          + f'<path d="M846,584 L796,584" stroke="{B}" stroke-width="3"/><path d="M802,577 L790,584 L802,591 Z" fill="{B}"/>'
          + miniblob(872, 584, 20, 2).replace(f'M{872 - 20 - 14},{584 - 9} L{872 - 20 + 4},{584} L{872 - 20 - 14},{584 + 9} Z', 'M863,548 L872,566 L881,548 Z')
          + f'<circle cx="772" cy="528" r="10" fill="none" stroke="{B}" stroke-width="3" stroke-dasharray="4 4"/>', "bone")
    f.name("blob", 672, 642, size=21, fill=B)
    f.name("hub", 772, 642, size=21, fill=B)
    f.name("orphan", 826, 536, size=21, fill=B, anchor="start")
    # a name is kept until a fifth of the blob changed; a live step is final after a minute

    # a name is kept until a fifth of the blob changed; a live step is final after a minute
    f.lit("--relabel-at 0.2", 1150, 660, size=18, fill=B)
    f.clock(716, 782, r=15, minutes=60)
    f.lit("--lag 60", 796, 790, size=18, fill=B)
    f.lit("make live", 520, 790, size=19)

    # ------------------------------------------------------------ wounds = breaks
    # analyze.py imports one uncommitted experiment file: remove it and the build dies
    f.raw(f'<path d="M984,912 Q930,800 936,650 Q930,560 866,490" fill="none" stroke="#05090c" stroke-width="9"/><path d="M984,912 Q930,800 936,650 Q930,560 866,490" fill="none" stroke="{B}" stroke-width="5"/>'
          f'<circle cx="866" cy="490" r="8" fill="{B}" stroke="#05090c" stroke-width="2"/>', "bone")
    f.lit("resource_facts.py", 1030, 950, size=18, fill=PAL["wound"])
    f.pic("🗑️", 1128, 936, 48)
    f.wound(1136, 984, size=24, ang=20)
    f.bleed([(1150, 990), (1230, 1060), (1300, 1100)], width=9, dash=None)
    f.aftermath(1296, 1040, 606, 140, [], seed=7)
    f.vessel([(1336, 1110), (1400, 1110), (1452, 1110)], width=13, layer="pic", step=40)
    f.cross(1484, 1110, 16, layer="pic", width=8)
    f.pic("💥", 1534, 1110, 44)
    f.lit("ModuleNotFoundError", 1718, 1117, size=19, fill=PAL["wound"])
    return f


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "aiblob.svg"
    build().save(out)
    print("wrote", out)
