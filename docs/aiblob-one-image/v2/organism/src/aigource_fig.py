"""aigource as one organism. Facts: ../../../facts/aigource.md only."""
import sys
from pathlib import Path

from organism import Fig, PAL, HUES, blob

REPO = Path("/home/rontero/Documents/Projects/AIProjects/HarnessTools")
STRUCT = REPO / "aigource/tests/out/search-shot.png"
CTX = REPO / "aigource/tests/out/context-shot.png"
GOLD, LIME, SKY, ORANGE = PAL["vessel"], "#c9e86a", "#7cc7ff", "#ff8a5c"
READ, STATE, DRAW, TALK = "#f6b73c", "#4fd1e8", "#6fdc8c", "#ff8a5c"


def stage_sketch(f, x, y, w=300, h=160):
    """The stage screen has no capture: a wordless sketch of it (tree, agents, beams, rings, timeline)."""
    g = [f'<g transform="translate({x},{y})"><rect width="{w}" height="{h}" rx="8" fill="#0a1117" stroke="{GOLD}" stroke-width="2.5"/>']
    root = (60, 62)
    files = [(118, 30), (136, 64), (120, 100), (176, 44), (188, 86), (232, 60), (240, 104)]
    for (a, b) in [(root, files[0]), (root, files[1]), (root, files[2]), (files[0], files[3]), (files[1], files[4]), (files[3], files[5]), (files[4], files[6])]:
        g.append(f'<path d="M{a[0]},{a[1]} L{b[0]},{b[1]}" stroke="#5c6b78" stroke-width="2"/>')
    g.append(f'<circle cx="{root[0]}" cy="{root[1]}" r="9" fill="#5c6b78"/>')
    for i, (cx, cy) in enumerate(files):
        g.append(f'<circle cx="{cx}" cy="{cy}" r="6" fill="{[DRAW, STATE, READ][i % 3]}"/>')
    g.append(f'<path d="M30,112 L{files[2][0]},{files[2][1]}" stroke="{GOLD}" stroke-width="3"/><path d="M270,26 L{files[5][0]},{files[5][1]}" stroke="{GOLD}" stroke-width="3"/>')
    g.append(f'<circle cx="{files[2][0]}" cy="{files[2][1]}" r="13" fill="none" stroke="{GOLD}" stroke-width="2"/><circle cx="{files[5][0]}" cy="{files[5][1]}" r="15" fill="none" stroke="{GOLD}" stroke-width="2"/>')
    g.append(f'<rect x="14" y="{h - 26}" width="{w - 28}" height="14" rx="4" fill="#16212b"/>')
    for i in range(11):
        g.append(f'<rect x="{22 + i * 24}" y="{h - 23}" width="12" height="8" rx="2" fill="{DRAW if i % 3 else READ}" opacity="{.9 if i < 7 else .3}"/>')
    g.append(f'<path d="M190,{h - 32} L190,{h - 8}" stroke="{PAL["ink"]}" stroke-width="2.5"/></g>')
    f.raw("".join(g), "pic")
    f.pic("🤖", x + 26, y + 116, 30)
    f.pic("🤖", x + 274, y + 24, 30)


def gutter(f, x, y, n=5, w=70, layer="pic", scale=1.0):
    """Lines of code, each tagged with the colour of the turn that wrote it (AI blame)."""
    cols = [READ, READ, SKY, DRAW, SKY, READ, DRAW]
    g = [f'<g transform="translate({x},{y}) scale({scale})">']
    for i in range(n):
        g.append(f'<rect x="0" y="{i * 13}" width="9" height="9" rx="2" fill="{cols[i % 7]}"/>'
                 f'<rect x="15" y="{i * 13 + 1.5}" width="{[w, w * .7, w * .85, w * .5, w * .78][i % 5]:.0f}" height="6" rx="3" fill="{PAL["bone"]}"/>')
    g.append("</g>")
    f.raw("".join(g), layer)


def build():
    f = Fig("aigource replays Claude Code edits live")
    K = 4.6

    # ------------------------------------------------------------ membrane = own code (src/)
    f.membrane([(432, 620), (455, 440), (560, 300), (800, 252), (1100, 250), (1260, 268), (1385, 360), (1428, 620),
                (1400, 840), (1310, 975), (1180, 1100), (1010, 1172), (800, 1186), (620, 1168), (510, 1080), (486, 900)])
    f.mouth(432, 620, ang=180, gap=84)
    f.mouth(1428, 620, ang=0, gap=90)
    f.mouth(1100, 250, ang=-90, gap=54)
    # tests + draft: own code that is not shipped, a separate bubble with the same skin
    f.raw(f'<path d="M500,1010 Q800,960 1270,1010" fill="none" stroke="{PAL["skin"]}" stroke-width="2.5" stroke-dasharray="4 10" opacity=".8"/>', "body")
    f.organ(820, 1084, 12027, "test", K, seed=41, sx=1.42, sy=.5)
    f.pic("🧪", 700, 1084, 44)
    f.pic("✅", 940, 1084, 38)
    f.lit("tests/ draft/", 820, 1091, size=20, fill="#e4d8ff")

    # ------------------------------------------------------------ foreign bodies (external)
    # Claude Code writes the transcripts the organism eats
    f.pic("🤖", 66, 512, 68)
    f.pic("💬", 132, 500, 40)
    f.foreign(0, 0, 0, pts=[(26, 570), (300, 556), (346, 600), (340, 786), (60, 800), (20, 756)])
    for i in range(3):
        f.pic("📜", 92 + i * 70, 626, 50)
    f.lit("~/.claude/projects/", 182, 700, size=19, fill=PAL["ink"])

    # git on analysis.c
    f.foreign(832, 176, 44, seed=6, n=6, attach=(846, 372))
    f.pic("📁", 832, 176, 38)
    f.name("git", 832, 118, size=22, fill=PAL["ext"])
    # Neovim: asks serve.c, is driven by nvim.c
    f.foreign(1196, 150, 66, seed=2, n=6, sx=1.15)
    f.raw(f'<path d="M1180,206 L1130,326" stroke="{PAL["ext"]}" stroke-width="7" stroke-dasharray="3 5"/>', "ext")
    gutter(f, 1170, 124, n=5, w=62)
    f.pic("🧩", 1140, 150, 34)
    f.name("Neovim", 1196, 74, size=22, fill=PAL["ext"])
    # tree-sitter on ui.c (grammars come from Neovim)
    f.foreign(1450, 190, 46, seed=11, n=5, attach=(1312, 572))
    f.pic("🌳", 1450, 190, 40)
    f.name("tree-sitter", 1450, 130, size=22, fill=PAL["ext"])
    # raylib collar and the display behind it: every screen leaves through them
    f.foreign(0, 0, 0, pts=[(1446, 480), (1484, 462), (1496, 560), (1492, 690), (1484, 786), (1446, 768), (1438, 620)])
    f.foreign(0, 0, 0, pts=[(1508, 436), (1546, 424), (1552, 822), (1512, 814)])
    f.name("raylib", 1466, 446, size=22, fill=PAL["ext"])
    f.name("X11 + OpenGL", 1574, 408, size=22, fill=PAL["ext"], anchor="end")

    # ------------------------------------------------------------ organs (area = lines of code, hue = kind of work)
    f.organ(585, 328, 989, "core", K, seed=3, ring=True)
    f.pic("🎛️", 585, 326, 38)
    f.name("main.c", 585, 402, cls="fn", fill=HUES["core"])

    f.organ(600, 600, 3123, "read", K, seed=5)
    f.pic("📜", 590, 586, 46)
    f.pic("🧵", 646, 584, 26)
    f.name("transcript.c", 600, 640, cls="fn", size=20, fill=READ)

    f.organ(820, 640, 988, "think", K, seed=7)
    f.pic("🎭", 820, 638, 36)
    f.name("model.c", 820, 700, cls="fn", fill=STATE)

    f.organ(1010, 680, 1893, "stage", K, seed=9)
    f.pic("🎬", 1004, 668, 42)
    f.pic("🔁", 1054, 660, 26)
    f.name("render.c", 1010, 712, cls="fn", size=20, fill=HUES["stage"])

    f.organ(840, 440, 3996, "think", K, seed=13)
    f.pic("🔬", 840, 424, 50)
    f.name("analysis.c", 840, 482, cls="fn", fill=STATE)

    f.organ(1080, 500, 5093, "struct", K, seed=17)
    f.pic("🗺️", 1080, 482, 54)
    f.name("sview.c", 1080, 544, cls="fn", fill=LIME)

    f.organ(690, 850, 5281, "read", K, seed=19)
    f.pic("🧠", 690, 830, 56)
    f.name("context.c", 690, 892, cls="fn", fill=READ)

    f.organ(1010, 870, 2992, "ctx", K, seed=23)
    f.pic("🪟", 1010, 856, 46)
    f.name("cview.c", 1010, 910, cls="fn", fill=SKY)

    f.organ(1280, 622, 2296, "draw", K, seed=27)
    f.pic("🔤", 1280, 608, 42)
    f.name("ui.c", 1280, 660, cls="fn", fill=DRAW)

    f.organ(1010, 335, 976, "serve", K, seed=29)
    f.pic("🔌", 1010, 333, 34)


    f.organ(1122, 350, 564, "serve", K, seed=31)
    f.pic("✏️", 1122, 350, 28)
    f.lit("serve.c nvim.c", 1070, 404, size=19, fill=TALK, chip=False)

    # ------------------------------------------------------------ start cord: how to run it
    f.pic("🧑‍💻", 50, 136, 58)
    f.terminal(122, 136)
    f.vessel([(160, 136), (300, 136), (600, 136), (700, 138)], width=7, chevrons=False, glow=False)
    f.vessel([(700, 152), (650, 220), (600, 284)], width=9, chevrons=True, glow=False, step=44)
    f.vessel([(588, 372), (590, 450), (596, 536)], width=12, chevrons=True, step=50)
    f.lit("make", 208, 142)
    f.lit("cd your-repo && /path/to/build/aigource", 530, 142)

    # ------------------------------------------------------------ the run: transcripts in, three screens out through one window
    f.vessel([(600, 600), (820, 640), (1010, 680), (1150, 668), (1280, 628), (1428, 620), (1530, 520), (1580, 340)], width=16)
    # food: transcripts are pulled in, by transcript.c and (on its own) by context.c
    f.vessel([(344, 650), (432, 622), (540, 606)], width=11, color=READ, chevrons=False, dash="3 15")
    f.arrowhead(548, 605, -6, size=17, color=READ)
    f.vessel([(432, 636), (470, 760), (560, 838), (612, 848)], width=9, color=READ, chevrons=False, dash="3 15")
    f.arrowhead(620, 849, 4, size=15, color=READ)
    f.vessel([(600, 596), (700, 520), (840, 440), (1080, 500), (1200, 566), (1280, 606), (1428, 610), (1530, 600), (1580, 620)], width=6, color=LIME, step=58, dash="26 9", glow=False)
    f.vessel([(690, 850), (1010, 870), (1170, 780), (1280, 644), (1428, 632), (1540, 760), (1584, 810)], width=6, color=SKY, step=58, dash="26 9", glow=False)
    f.vessel([(840, 436), (930, 380), (1010, 335), (1070, 292), (1100, 250), (1150, 196)], width=7, color=ORANGE, step=50)
    f.vessel([(1128, 160), (1100, 158), (1010, 158)], width=5, chevrons=False, glow=False)
    f.vessel([(930, 172), (800, 238), (640, 296)], width=5, chevrons=True, glow=False, step=50)
    f.lit("aigource --serve", 1010, 162, size=19)

    # ------------------------------------------------------------ what comes out: one window, three screens
    stage_sketch(f, 1584, 250)
    f.raw(f'<text x="1590" y="440" font-size="24" fill="{GOLD}" paint-order="stroke" stroke="{PAL["bg"]}" stroke-width="5">Stage'
          f'<tspan class="lit" font-size="19" fill="{PAL["lit"]}" dx="74">space ← →</tspan></text>', "label")
    f.raw(f'<rect x="1722" y="418" width="128" height="30" rx="8" fill="none" stroke="{PAL["lit"]}" stroke-width="1.4"/>', "label")
    f.pic("🖱️", 1694, 432, 30)
    f.thumb(STRUCT, 1584, 462, 300, crop=(.7375, .098, 1, .512), frame=LIME)
    f.thumb(CTX, 1584, 780, 300, frame=SKY)
    # the key that opens each side lane sits where the lane starts
    def keyname(x, y, key, name, col):
        f.raw(f'<text x="{x + 7}" y="{y}" font-size="23" fill="{col}" paint-order="stroke" stroke="{PAL["bg"]}" stroke-width="5">'
              f'<tspan class="lit" fill="{PAL["lit"]}">{key}</tspan> {name}</text>', "label")
        f.raw(f'<rect x="{x}" y="{y - 23}" width="26" height="30" rx="6" fill="#05090c" fill-opacity=".8" stroke="{PAL["lit"]}" stroke-width="1.8"/>', "bone")
    keyname(1586, 758, "S", "Structure", LIME)
    keyname(1586, 984, "X", "Context", SKY)

    # ------------------------------------------------------------ rules = hard parts
    # AI blame: every line carries the turn that wrote it
    gutter(f, 690, 306, n=5, w=78, layer="bone", scale=1.15)
    f.name("AI blame", 742, 294, size=22, fill=PAL["bone"])
    for i, col in enumerate((READ, SKY, DRAW)):
        f.pic("💬", 650, 314 + i * 28, 24, layer="bone")
        f.raw(f'<rect x="664" y="{306 + i * 28}" width="12" height="12" rx="3" fill="{col}" stroke="#05090c" stroke-width="1.5"/>', "bone")
    # how big a change is: three rings
    for cx, r in ((772, 7), (830, 13), (906, 21)):
        f.raw(f'<circle cx="{cx}" cy="752" r="{r}" fill="none" stroke="{PAL["bone"]}" stroke-width="4"/>', "bone")
    f.raw(f'<text x="840" y="800" font-size="20" fill="{PAL["bone"]}" text-anchor="middle" word-spacing="14" paint-order="stroke" stroke="{PAL["bg"]}" stroke-width="5">minor notable major</text>', "label")

    # ------------------------------------------------------------ wounds = breaks
    # no display: the window route crashes before any window exists
    f.bite(1540, 800, r=30, ang=70)
    f.aftermath(1396, 828, 172, 250, [], seed=7)
    f.lit("DISPLAY", 1482, 872, size=19, fill=PAL["wound"])
    f.raw(f'<path d="M1426,880 L1538,852" stroke="{PAL["wound"]}" stroke-width="3"/>', "label")
    f.vessel([(1482, 896), (1482, 916), (1482, 934)], width=12, layer="pic", step=26)
    f.cross(1482, 958, 15, layer="pic", width=8)
    f.pic("💥", 1482, 1000, 44)
    f.lit("exit 139", 1482, 1048, size=19, fill=PAL["wound"])
    # a transcript field renamed: command-made changes vanish, silently
    f.lit("bashEditDiff", 182, 754, size=19, fill=PAL["wound"])
    f.wound(182, 786, size=26, ang=6)
    f.bleed([(182, 806), (182, 830), (182, 852)], width=9, dash=None)
    f.aftermath(14, 846, 452, 158, [], seed=9)
    f.vessel([(50, 912), (160, 912), (296, 912)], width=22, layer="pic", chevrons=False)
    for i, ghost in enumerate((0, 0, 1, 0, 1, 0)):
        cx = 64 + i * 44
        if ghost:
            f.raw(f'<circle cx="{cx}" cy="912" r="17" fill="#12080c" stroke="{PAL["wound"]}" stroke-width="3" stroke-dasharray="4 3"/>', "pic")
            f.pic("🐚", cx, 912, 22, grey=True, opacity=.75)
        else:
            f.pic("✏️", cx, 912, 24)
    f.arrowhead(312, 912, 0, size=18, layer="pic")
    # ...and the stage still plays
    f.raw(f'<g transform="translate(334,884)"><rect width="96" height="56" rx="6" fill="#0a1117" stroke="{GOLD}" stroke-width="2.5"/>'
          f'<path d="M18,22 L40,14 M18,22 L42,32 M42,32 L68,24" stroke="#5c6b78" stroke-width="2"/>'
          f'<circle cx="18" cy="22" r="5" fill="#5c6b78"/><circle cx="40" cy="14" r="4" fill="{DRAW}"/><circle cx="42" cy="32" r="4" fill="{STATE}"/><circle cx="68" cy="24" r="4" fill="{READ}"/>'
          f'<circle cx="68" cy="24" r="9" fill="none" stroke="{GOLD}" stroke-width="2"/><rect x="8" y="42" width="80" height="7" rx="3" fill="#16212b"/><rect x="10" y="43" width="44" height="5" rx="2" fill="{DRAW}"/></g>', "pic")
    f.lit("exit 0", 382, 972, size=19)
    return f


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "aigource.svg"
    build().save(out)
    print("wrote", out)
