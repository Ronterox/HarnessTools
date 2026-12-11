"""The Flask notes app as one organism. Facts: ../../../facts/flask.md only."""
import sys
from pathlib import Path

from organism import Fig, PAL, HUES

SHOTS = Path("/tmp/claude-1000/s/176561046379/scratchpad/organism/shots")
PINK = HUES["err"]


def build():
    f = Fig("Private web notebook with a lock")
    K = 150
    G, O = HUES["page"], HUES["api"]

    # ------------------------------------------------------------ membrane = own code
    f.membrane([(450, 585), (480, 420), (600, 300), (860, 250), (1150, 250), (1380, 272), (1472, 410), (1470, 620),
                (1450, 830), (1340, 960), (1120, 1010), (860, 1010), (690, 1002), (604, 972), (530, 930), (445, 760)])
    f.mouth(450, 585, ang=180)
    f.mouth(445, 760, ang=180, gap=60)
    f.mouth(530, 930, ang=150, gap=60)
    f.mouth(1470, 620, ang=0, gap=70)
    f.mouth(1450, 830, ang=10, gap=54)
    f.mouth(604, 972, ang=112, gap=50)

    # ------------------------------------------------------------ foreign bodies (external)
    # Flask + Werkzeug: the collar every request passes before it reaches own code
    f.foreign(0, 0, 0, pts=[(366, 500), (402, 486), (412, 600), (398, 700), (404, 800), (436, 892), (466, 968), (434, 984),
                            (384, 900), (348, 810), (334, 700), (354, 610)])
    f.name("Flask", 326, 684, size=24, fill=PAL["ext"], anchor="end")
    # the browser: holds the page and the cookie
    f.foreign(0, 0, 0, pts=[(22, 288), (300, 274), (338, 306), (330, 572), (40, 584), (14, 546)])
    f.pic("🧑‍💻", 62, 268, 64)
    f.thumb(SHOTS / "login.png", 40, 322, 262)
    f.lit("http://127.0.0.1:5000", 176, 548, size=19)
    # hashlib on auth.py
    f.foreign(424, 352, 40, seed=4, n=5, attach=(566, 548))
    f.pic("#️⃣", 424, 352, 36)
    f.name("hashlib", 424, 296, size=22, fill=PAL["ext"])
    # Jinja on templates/
    f.foreign(1548, 610, 56, seed=9, n=6)
    f.pic("⛩️", 1548, 652, 34)
    f.name("Jinja", 1548, 700, size=22, fill=PAL["ext"])
    # SQLite under db.py, holding the data file
    f.foreign(0, 0, 0, pts=[(1010, 1066), (1090, 1040), (1330, 1046), (1392, 1096), (1360, 1178), (1060, 1186), (1000, 1142)])
    f.raw(f'<path d="M1200,905 L1205,1050" stroke="{PAL["ext"]}" stroke-width="9" stroke-dasharray="3 5"/>', "ext")
    f.name("SQLite", 1070, 1094, size=24, fill=PAL["ext"])
    f.cylinder(1322, 1090, w=58, h=56)
    f.bite(1346, 1080, r=24, ang=-30)
    f.lit("instance/notes.sqlite", 1160, 1156, size=19, fill=PAL["ink"])

    # ------------------------------------------------------------ organs (area = lines of code)
    f.organ(1215, 335, 37, "core", K, seed=3, ring=True)
    f.pic("🚀", 1215, 333, 40)
    f.name("app.py", 1215, 412, cls="fn", fill=HUES["core"])

    f.organ(625, 610, 170, "gate", K, seed=5)
    f.pic("🔐", 632, 596, 56)
    f.name("auth.py", 632, 664, cls="fn", fill=HUES["gate"])

    f.organ(890, 690, 104, "page", K, seed=8)
    f.pic("📝", 895, 672, 48)
    f.name("notes.py", 895, 732, cls="fn", fill=HUES["page"])

    f.organ(1030, 830, 130, "data", K, seed=12)
    f.pic("👤", 1005, 815, 38)
    f.pic("📝", 1055, 815, 38)
    f.name("models.py", 1030, 871, cls="fn", fill=HUES["data"])

    f.organ(1200, 905, 87, "store", K, seed=15)
    f.pic("🗄️", 1200, 888, 44)
    f.name("db.py", 1200, 942, cls="fn", fill="#9dbcff")

    f.organ(1320, 660, 114, "view", K, seed=21)
    f.pic("📄", 1320, 642, 46)
    f.name("templates/", 1320, 702, cls="fn", fill=HUES["view"])

    f.organ(710, 895, 67, "api", K, seed=25)
    f.pic("🔑", 715, 879, 40)
    f.name("api.py", 715, 929, cls="fn", fill=HUES["api"])

    f.organ(1345, 850, 36, "err", K, seed=31, spiky=True)
    f.pic("⚠️", 1345, 848, 36)
    f.name("errors.py", 1318, 918, cls="fn", fill=PINK)

    # tests: own code, off the run path, 22 checks
    f.organ(1020, 402, 305, "test", K, seed=41)
    f.dots(1020, 402, 96, 22, HUES["test"], size=5)
    f.pic("✅", 1020, 382, 50)
    f.lit("tests/test_app.py", 1020, 446, size=19, fill="#e4d8ff")

    # ------------------------------------------------------------ start cord: how to run it
    f.terminal(62, 136)
    f.vessel([(100, 136), (300, 136), (700, 136), (1215, 136)], width=5, chevrons=False, glow=False)
    f.vessel([(770, 138), (800, 170), (850, 196)], width=3, chevrons=False, glow=False)
    f.vessel([(960, 214), (990, 250), (1006, 286)], width=3, chevrons=False, glow=False)
    f.vessel([(1215, 152), (1216, 220), (1215, 288)], width=5, chevrons=True, glow=False, step=44)
    f.lit("cd aiblob/demo/app", 222, 142)
    f.lit("pip3 install --user flask pytest", 556, 142)
    f.lit("python3 -m pytest -q", 900, 208, size=19)
    f.lit("flask --app app run", 1215, 142)

    # ------------------------------------------------------------ the run: one vessel, mouth -> out
    f.vessel([(304, 470), (385, 545), (450, 585), (625, 610), (765, 652), (890, 690), (965, 765), (1030, 830), (1115, 890),
              (1200, 905), (1290, 820), (1320, 660), (1400, 622), (1470, 620), (1548, 610)], width=14)
    f.vessel([(1548, 610), (1590, 420), (1640, 350)], width=9, step=50)
    f.vessel([(1548, 610), (1600, 580), (1640, 560)], width=9, chevrons=False)
    # share link: straight to notes.py, past auth.py
    f.vessel([(215, 760), (330, 764), (445, 760), (620, 770), (780, 735), (890, 690)], width=8, color=G, step=58)
    f.vessel([(1548, 616), (1590, 720), (1640, 770)], width=8, color=G, chevrons=False)
    # API: robot -> api.py -> models.py, JSON straight back out
    f.vessel([(250, 932), (400, 945), (530, 930), (710, 895), (880, 880), (1030, 830)], width=8, color=O, step=58)
    f.vessel([(700, 905), (650, 945), (604, 972), (590, 1040)], width=8, color=O, step=40)
    # refusals leave through errors.py
    f.vessel([(1345, 850), (1400, 836), (1450, 830), (1560, 900), (1640, 960)], width=7, color=PINK, step=52)

    # ------------------------------------------------------------ who feeds it
    f.pic("👤", 80, 750, 60)
    f.pic("🔗", 160, 752, 50)
    f.lit("/share/<token>", 170, 822)
    f.pic("🤖", 86, 922, 66)
    f.pic("🔑", 178, 926, 46)
    f.lit("GET POST DELETE /api/notes", 22, 1002, size=19, anchor="start")
    f.lit("Authorization: Bearer <token>", 22, 1046, size=18, anchor="start")

    # ------------------------------------------------------------ what comes out (real previews)
    f.thumb(SHOTS / "list.png", 1640, 252, 262)
    f.thumb(SHOTS / "view.png", 1640, 444, 262, crop=(0, 0, 1, .885))
    f.thumb(SHOTS / "shared.png", 1640, 694, 262, frame=G)
    f.thumb(SHOTS / "403.png", 1640, 886, 262, frame=PINK)
    f.thumb(SHOTS / "json.png", 470, 1050, 240, h=140, frame=O, crop=(0, .1, .86, .78))

    # ------------------------------------------------------------ rules = hard parts
    # five strikes: five teeth over the login, then locked for ten minutes
    f.teeth(556, 452, n=5, w=30, h=42, gap=8, ang=-5, crosses=True)
    f.pic("🥷", 520, 404, 46)
    f.pic("🔒", 800, 420, 54)
    f.pic("🧑‍💻", 800, 472, 40)
    f.lit("429", 862, 398, fill=PINK)
    f.clock(856, 448, r=19, minutes=10)
    f.name("10 min", 856, 496, size=20, fill=PAL["bone"])
    # two keys, two doors
    f.pic("🍪", 372, 520, 48)
    f.pic("✅", 400, 496, 26)
    f.pic("🔑", 496, 712, 42)
    f.pic("❌", 522, 690, 28)
    f.keyhole(604, 916, s=.9)
    f.pic("🍪", 584, 866, 48)
    f.pic("❌", 612, 842, 30)
    f.lit("401", 668, 834, fill=PINK)
    # not logged in: bounced back to the login page
    f.vessel([(560, 642), (505, 660), (455, 628), (400, 580), (336, 556)], width=6, step=46, glow=False)
    f.arrowhead(334, 555, 200, size=15)
    f.lit("302", 512, 628)
    f.pic("✅", 214, 902, 26)
    # mine only: a valve before the notes, someone else is turned away
    f.valve(765, 652, ang=18)
    f.pic("👤", 762, 578, 46, grey=True)
    f.pic("❌", 790, 556, 28)
    # share: one link, eyes only
    f.pic("👁️", 560, 764, 40)
    f.pic("✏️", 690, 800, 32)
    f.pic("❌", 708, 786, 20)

    # ------------------------------------------------------------ wounds = breaks
    # restart without SECRET_KEY: the browser route is cut (back to Log in); token and link routes still enter
    f.lit("SECRET_KEY", 1334, 372, size=19, fill=PAL["bone"])
    f.wound(1420, 318, size=34, ang=58)
    f.bleed([(1428, 296), (1448, 262), (1462, 240)], width=9, dash=None)
    f.aftermath(1376, 22, 536, 212, [], seed=3)
    f.raw(f'<path d="M1800,44 Q1766,128 1800,212 L1880,196 Q1904,128 1880,56 Z" fill="{PAL["cyto"]}" opacity=".9"/>'
          f'<path d="M1800,44 Q1766,128 1800,212" fill="none" stroke="{PAL["skin"]}" stroke-width="5" stroke-linecap="round"/>', "pic")
    f.pic("🧑‍💻", 1436, 78, 44)
    f.pic("🍪", 1484, 80, 38)
    f.vessel([(1512, 80), (1560, 80), (1612, 80)], width=10, layer="pic", step=40)
    f.cross(1640, 80, 17, layer="pic", width=8)
    f.thumb(SHOTS / "login.png", 1670, 62, 104, crop=(0, .3, .5, .53), frame=PAL["wound"])
    f.pic("🤖", 1436, 134, 44)
    f.pic("🔑", 1484, 136, 36)
    f.vessel([(1512, 136), (1650, 136), (1832, 136)], width=9, color=O, layer="pic", step=52)
    f.arrowhead(1840, 136, 0, size=15, color=O, layer="pic")
    f.pic("👤", 1436, 188, 42)
    f.pic("🔗", 1484, 190, 36)
    f.vessel([(1512, 190), (1650, 190), (1826, 186)], width=9, color=G, layer="pic", step=52)
    f.arrowhead(1834, 186, -2, size=15, color=G, layer="pic")
    f.pic("🔄", 1850, 62, 38)
    f.name("restart", 1850, 104, size=23, fill=PAL["wound"])
    # the data file deleted: all three routes end in 500
    f.bite(1346, 1080, r=24, ang=-30)
    f.wound(1396, 1112, size=22, ang=30)
    f.bleed([(1400, 1102), (1420, 1114), (1442, 1124)], width=9, dash=None)
    f.aftermath(1434, 1064, 478, 132, [], seed=5)
    f.pic("🗑️", 1476, 1130, 50)
    for (ch, col, yy) in (("🧑‍💻", PAL["vessel"], 1096), ("👤", G, 1130), ("🤖", O, 1164)):
        f.pic(ch, 1536, yy, 30)
        f.vessel([(1558, yy), (1610, yy), (1664, yy)], width=7, color=col, layer="pic", step=40)
    f.wound(1690, 1130, size=40, ang=90, layer="pic")
    f.thumb(SHOTS / "500.png", 1722, 1098, 172, crop=(0, .33, 1, .75), frame=PAL["wound"])
    return f


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "flask.svg"
    build().save(out)
    print("wrote", out)
