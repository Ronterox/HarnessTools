"""Round 4: the Flask notes app as one organism, purpose first. Facts: ../../../facts/flask.md only.

Reading order: title -> run cord (cd, install, test branch -> tests/, run -> app.py) -> three doors on the left
(person, link holder, program) -> organs along the lanes -> what each endpoint produces (cards, right and bottom)
-> what a record looks like (bottom right). Captures come from capture_v4.py / photo_v4.py.
"""
import base64
import io
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw

from organism import Fig, PAL, HUES, W, H

SHOTS = Path("/tmp/claude-1000/s/176561046379/scratchpad/v4/shots")
G, O, PINK = HUES["page"], HUES["api"], HUES["err"]
CREAM = PAL["vessel"]
EXT = "#7d8a99"
METHOD = {"GET": "#6fe3d6", "POST": "#ffd479", "DELETE": "#ff7b8a"}
CODE = {"2": "#8fe39a", "4": "#ff8fb0"}
CARD_FRAME = "#33424d"
HL = (255, 212, 121)


# ---------------------------------------------------------------- captures
def page(name, bands, hl=(), x0=0, x1=380, mask=()):
    """Bands (CSS px, y0..y1) of a genuine page screenshot stacked; a dropped run between bands becomes a grey '…' strip.
    hl: region names (from the capture's json) outlined in amber."""
    im = Image.open(SHOTS / f"{name}.png").convert("RGB")
    meta = json.loads((SHOTS / f"{name}.json").read_text())
    k = im.width / meta["w"]
    parts, gap = [], int(16 * k)
    bands = [(y0, min(y1, meta["h"] - 2)) for (y0, y1) in bands]
    if mask:  # strip irrelevant text (e.g. the test server's port) to a visible '…'
        im = im.copy()
        dm = ImageDraw.Draw(im)
        for (mx, my, mw, mh) in mask:
            X0, Y0, X1, Y1 = int(mx * k), int(my * k), int((mx + mw) * k), int((my + mh) * k)
            dm.rectangle((X0, Y0, X1, Y1), fill=(226, 230, 234))
            cy = (Y0 + Y1) // 2
            for j in (-1, 0, 1):
                cx = (X0 + X1) // 2 + j * 12
                dm.ellipse((cx - 3, cy - 3, cx + 3, cy + 3), fill=(120, 130, 140))
    for (y0, y1) in bands:
        parts.append(im.crop((int(x0 * k), int(y0 * k), int(x1 * k), int(y1 * k))))
    hgt = sum(p.height for p in parts) + gap * (len(parts) - 1)
    out = Image.new("RGB", (parts[0].width, hgt), (255, 255, 255))
    d = ImageDraw.Draw(out)
    y, offs = 0, []
    for i, p in enumerate(parts):
        out.paste(p, (0, y))
        offs.append((bands[i][0], bands[i][1], y))
        y += p.height
        if i < len(parts) - 1:
            d.rectangle((0, y, out.width, y + gap), fill=(236, 239, 242))
            cx, cy = out.width // 2, y + gap // 2
            for j in (-1, 0, 1):
                d.ellipse((cx + j * 14 - 3, cy - 3, cx + j * 14 + 3, cy + 3), fill=(140, 150, 160))
            y += gap
    for r in hl:
        bx, by, bw, bh = meta["regions"][r]
        for (y0, y1, oy) in offs:
            if y0 <= by and by + bh <= y1 + 1:
                X0, Y0 = (bx - x0 - 3) * k, oy + (by - y0 - 3) * k
                d.rounded_rectangle((X0, Y0, X0 + (min(bw, x1 - bx) + 6) * k, Y0 + (bh + 6) * k), radius=8, outline=HL, width=6)
    return out


def term(name):
    return Image.open(SHOTS / f"ph-{name}.png").convert("RGB")


def vstack(*ims, gap=30):
    """Stack crops of one file; the skipped lines between them become a grey '…' row."""
    w = max(i.width for i in ims)
    out = Image.new("RGB", (w, sum(i.height for i in ims) + gap * (len(ims) - 1)), (11, 17, 23))
    d = ImageDraw.Draw(out)
    y = 0
    for n, i in enumerate(ims):
        out.paste(i, (0, y))
        y += i.height
        if n < len(ims) - 1:
            for j in range(3):
                cx, cy = 36 + j * 14, y + gap // 2
                d.ellipse((cx - 3, cy - 3, cx + 3, cy + 3), fill=(93, 107, 120))
            y += gap
    return out


def embed(f, im, x, y, w, frame=CARD_FRAME, layer="pic", h=None, dim=False):
    """Place a PIL image at width w (keeps aspect unless h given: then crop to h)."""
    sc = w / im.width
    hh = im.height * sc
    if h is not None and hh > h:
        im = im.crop((0, 0, im.width, int(h / sc)))
        hh = h
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    iid = f"t{len(f.images)}"
    f.images[iid] = 1
    flt = ' filter="url(#dim)"' if dim else ""
    f.layers[layer].append(
        f'<clipPath id="c{iid}"><rect x="{x}" y="{y}" width="{w}" height="{hh:.1f}" rx="6"/></clipPath>'
        f'<image x="{x}" y="{y}" width="{w}" height="{hh:.1f}" clip-path="url(#c{iid})"{flt} '
        f'href="data:image/png;base64,{base64.b64encode(buf.getvalue()).decode()}"/>'
        f'<rect x="{x}" y="{y}" width="{w}" height="{hh:.1f}" rx="6" fill="none" stroke="{frame}" stroke-width="3"/>')
    return hh


def endpoint(f, x, y, method, path, codes=(), size=17, layer="label"):
    """One label: METHOD path [codes], a literal. Codes get pills drawn behind them."""
    cw = size * 0.6
    parts = [(("" if i == 0 else " ") + m, METHOD[m]) for i, m in enumerate(method.split())] + [(" " + path, PAL["ink"])]
    s = method + " " + path
    pills = []
    for c in codes:
        start = len(s) + 1
        s += " " + c
        parts.append((" " + c, CODE[c[0]]))
        pills.append((start, c))
    tsp = "".join(f'<tspan fill="{col}">{t.replace("<", "&lt;").replace(">", "&gt;")}</tspan>' for t, col in parts)
    out = []
    for start, c in pills:
        px = x + start * cw
        out.append(f'<rect x="{px - 4:.1f}" y="{y - size * .92:.1f}" width="{len(c) * cw + 8:.1f}" height="{size * 1.24:.1f}" rx="5" '
                   f'fill="#05090c" stroke="{CODE[c[0]]}" stroke-width="1.6"/>')
    out.append(f'<text class="lit" x="{x}" y="{y}" font-size="{size}" xml:space="preserve">{tsp}</text>')
    f.layers[layer].append("".join(out))
    return len(s) * cw


def card(f, x, y, w, method, path, img, codes=(), maxh=None, frame=HUES["page"]):
    endpoint(f, x + 2, y + 17, method, path, codes)
    hh = embed(f, img, x, y + 28, w, h=maxh, dim=True, frame=frame)
    return y + 28 + hh


# ---------------------------------------------------------------- figure
def die(f, x, y, n, s=28, layer="label"):
    """A die face 1..9 (3x3 grid): the step number in the walk-through, without text."""
    grid = {1: [4], 2: [0, 8], 3: [0, 4, 8], 4: [0, 2, 6, 8], 5: [0, 2, 4, 6, 8], 6: [0, 2, 3, 5, 6, 8],
            7: [0, 2, 3, 4, 5, 6, 8], 8: [0, 1, 2, 3, 5, 6, 7, 8], 9: list(range(9))}[n]
    out = [f'<rect x="{x - s / 2}" y="{y - s / 2}" width="{s}" height="{s}" rx="{s * .2}" fill="{PAL["bone"]}" stroke="#05090c" stroke-width="2"/>']
    for i in grid:
        cx, cy = x + (i % 3 - 1) * s * .29, y + (i // 3 - 1) * s * .29
        out.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{s * .085:.1f}" fill="#05090c"/>')
    f.layers[layer].append("".join(out))


def build():
    f = Fig("Private web notebook with share links")
    f.defs.append('<filter id="dim"><feComponentTransfer><feFuncR type="linear" slope=".72"/><feFuncG type="linear" slope=".75"/>'
                  '<feFuncB type="linear" slope=".79"/></feComponentTransfer></filter>')
    f.title_xy = (40, 72)
    K = 80

    # ------------------------------------------------ membrane = own code
    f.membrane([(372, 300), (430, 262), (700, 250), (1000, 250), (1205, 262), (1258, 330), (1262, 560), (1258, 820),
                (1205, 895), (900, 906), (600, 906), (420, 895), (366, 830), (360, 560)])
    for (mx, my, a, g) in ((362, 470, 180, 60), (360, 690, 180, 54), (364, 830, 180, 54), (1261, 470, 0, 60),
                           (1258, 790, 0, 54), (600, 906, 90, 50), (884, 906, 90, 34), (1000, 250, -90, 40), (600, 252, -90, 40)):
        f.mouth(mx, my, ang=a, gap=g)

    # ------------------------------------------------ externals (quiet)
    f.foreign(0, 0, 0, pts=[(318, 300), (346, 290), (352, 560), (350, 850), (346, 900), (318, 890), (326, 560)])
    f.name("Flask", 334, 930, size=20, fill=EXT, weight=500)
    f.foreign(1188, 205, 30, seed=9, n=6, attach=(1206, 262))
    f.raw(f'<path d="M1206,262 L1140,505" stroke="{EXT}" stroke-width="5" stroke-dasharray="3 5" opacity=".8"/>', "ext")
    f.pic("⛩️", 1188, 205, 30, opacity=.85)
    f.name("Jinja", 1150, 212, size=20, fill=EXT, anchor="end", weight=500)
    f.foreign(0, 0, 0, pts=[(1012, 950), (1060, 932), (1140, 940), (1150, 1020), (1124, 1076), (1030, 1080), (1004, 1020)])
    f.raw(f'<path d="M1080,866 L1080,940" stroke="{EXT}" stroke-width="7" stroke-dasharray="3 5"/>', "ext")
    f.cylinder(1076, 1008, w=50, h=48, color="#6d87b8")
    embed(f, term("ls"), 1168, 934, 150, frame="#2f4566")

    # ------------------------------------------------ organs (area ~ lines of code)
    f.organ(580, 365, 305, "test", K, seed=41)
    f.dots(580, 365, 70, 22, HUES["test"], size=4.5)
    f.pic("✅", 580, 365, 56)
    embed(f, term("pytest"), 690, 330, 190, frame="#4b3f6b")

    f.organ(1000, 335, 37, "core", K, seed=3, ring=True)
    f.pic("🚀", 1000, 330, 36)
    f.name("app.py", 1000, 400, cls="fn", fill=HUES["core"], size=21)

    f.organ(560, 560, 170, "gate", K, seed=5)
    f.pic("🔐", 560, 545, 52)
    f.name("auth.py", 560, 607, cls="fn", fill=HUES["gate"])
    embed(f, vstack(term("imports"), term("const")), 680, 410, 190, frame="#6b5a2a")

    f.organ(840, 600, 104, "page", K, seed=8)
    f.pic("📝", 840, 602, 44)
    f.name("notes.py", 840, 560, cls="fn", fill=HUES["page"])

    f.organ(1110, 555, 114, "view", K, seed=21)
    f.pic("📄", 1110, 568, 42)
    f.name("templates/", 1110, 524, cls="fn", fill=HUES["view"])

    f.organ(1000, 708, 36, "err", K, seed=31, spiky=True)
    f.pic("⚠️", 1000, 703, 30)
    f.name("errors.py", 1000, 762, cls="fn", fill=PINK, size=20)

    f.organ(850, 785, 130, "data", K, seed=12)
    f.pic("👤", 828, 770, 34)
    f.pic("📝", 872, 770, 34)
    f.name("models.py", 850, 823, cls="fn", fill=HUES["data"])

    f.organ(1080, 822, 87, "store", K, seed=15)
    f.pic("🗄️", 1080, 809, 40)
    f.name("db.py", 1080, 859, cls="fn", fill="#9dbcff", size=21)

    f.organ(590, 815, 67, "api", K, seed=25)
    f.pic("🔑", 590, 818, 36)
    f.name("api.py", 590, 784, cls="fn", fill=HUES["api"], size=21)

    # ------------------------------------------------ run cord: how to start it
    f.terminal(52, 150)
    f.vessel([(88, 150), (400, 150), (800, 150), (1000, 150)], width=5, chevrons=False, glow=False)
    f.vessel([(800, 152), (800, 180), (800, 206)], width=4, chevrons=False, glow=False)
    f.vessel([(620, 232), (606, 262), (596, 282)], width=5, chevrons=False, glow=False)
    f.vessel([(1000, 166), (1000, 230), (1000, 298)], width=6, step=40, glow=False)
    f.lit("cd aiblob/demo/app", 230, 156)
    f.lit("pip3 install -r requirements.txt", 568, 156)
    f.lit("python3 -m pytest -q", 690, 222)
    f.lit("flask --app app run", 1000, 156)

    # ------------------------------------------------ the three doors (left)
    f.pic("🧑‍💻", 40, 226, 48)
    f.lit("http://127.0.0.1:5000", 80, 234, size=19, anchor="start")
    LS = 16
    endpoint(f, 18, 273, "GET POST", "/auth/login", ("401", "429"), size=LS)
    embed(f, page("p-login", [(72, 252)]), 16, 284, 284, dim=True, frame=HUES["gate"])
    die(f, 350, 230, 1)
    endpoint(f, 18, 465, "GET POST", "/auth/register", size=LS)
    embed(f, page("p-register", [(72, 252)]), 16, 476, 284, dim=True, frame=HUES["gate"])
    die(f, 288, 458, 2)
    f.pic("👤", 44, 690, 54)
    f.pic("🔗", 104, 692, 42)
    f.pic("🤖", 44, 830, 58)
    f.pic("🔑", 104, 832, 40)
    endpoint(f, 18, 925, "GET POST", "/auth/token", size=LS)
    f.pic("🧑‍💻", 262, 918, 30)
    embed(f, page("p-token", [(75, 234)], hl=("token",)), 16, 936, 284, dim=True, frame=HUES["gate"])
    f.vessel([(104, 904), (104, 880), (104, 860)], width=4, color=O, chevrons=False, glow=False, dash="2 7")
    f.arrowhead(104, 858, -90, size=10, color=O)

    # ------------------------------------------------ lanes
    # person: login -> auth.py -> notes.py -> templates/ -> pages
    f.vessel([(300, 436), (336, 452), (362, 470), (470, 520), (560, 560), (700, 590), (840, 600), (980, 568), (1110, 555),
              (1190, 500), (1262, 470), (1284, 470)], width=13)
    f.arrowhead(1288, 470, 0, size=16)
    # link holder: -> notes.py (no login) -> templates/ -> the shared page
    f.vessel([(140, 690), (250, 690), (360, 690), (560, 692), (720, 662), (800, 630), (840, 628), (970, 628), (1080, 602),
              (1170, 660), (1250, 800), (1290, 866)], width=8, color=G, step=58)
    f.arrowhead(1293, 872, 58, size=13, color=G)
    # program: token -> api.py -> models.py ; JSON back out the bottom
    f.vessel([(140, 830), (250, 830), (364, 830), (480, 826), (590, 815), (720, 798), (850, 785)], width=8, color=O, step=58)
    f.vessel([(590, 855), (596, 885), (600, 906), (600, 936)], width=8, color=O, step=40)
    f.arrowhead(600, 944, 90, size=13, color=O)
    # data: notes.py -> models.py -> db.py
    f.vessel([(842, 652), (846, 690), (850, 724)], width=6, chevrons=False, glow=False)
    f.vessel([(908, 798), (990, 810), (1036, 818)], width=6, chevrons=False, glow=False, color=HUES["data"])
    # models.py: the shape of the records
    f.vessel([(856, 843), (872, 880), (884, 906), (930, 950), (976, 1000), (978, 1060), (990, 1104), (1060, 1110), (1158, 1110)],
             width=5, color=HUES["data"], chevrons=False, glow=False)
    f.arrowhead(1162, 1110, 0, size=11, color=HUES["data"])
    # two keys, two doors: the cookie rides the person's lane; it does not open the API
    f.pic("🍪", 760, 596, 34)
    f.pic("🍪", 250, 786, 34)
    f.cross(272, 770, 9, width=5)
    # the person's manifold over the page cards
    f.raw(f'<path d="M1284,206 L1284,782" stroke="{CREAM}" stroke-width="5" stroke-linecap="round" opacity=".85"/>', "vessel")

    # ------------------------------------------------ what each browser endpoint produces (right)
    C1, C2, CW = 1300, 1610, 295
    rows = [198, 347, 496, 645, 794]
    MH = 112
    card(f, C1, rows[0], CW, "GET", "/", page("p-list", [(75, 200)]), maxh=MH)
    die(f, C1 + CW - 14, rows[0] + 12, 3)
    card(f, C2, rows[0], CW, "GET POST", "/notes/new", page("p-new", [(75, 224)]), maxh=MH)
    die(f, C2 + CW - 14, rows[0] + 12, 4)
    card(f, C1, rows[1], CW, "GET", "/notes/<id>", page("p-view", [(78, 122), (168, 252)]), codes=("403", "404"), maxh=MH)
    die(f, C1 + CW - 14, rows[1] + 12, 5)
    card(f, C2, rows[1], CW, "GET POST", "/notes/<id>/edit", page("p-edit", [(75, 200)]), maxh=MH)
    card(f, C1, rows[2], CW, "POST", "/notes/<id>/share",
         page("p-shared-on", [(78, 122), (240, 300)], hl=("link",), mask=((117.8, 261, 53.2, 19),)), maxh=MH)
    die(f, C1 + CW - 14, rows[2] + 12, 6)
    card(f, C2, rows[2], CW, "POST", "/notes/<id>/unshare", page("p-unshared", [(78, 122), (222, 254)], hl=("share",)), maxh=MH)
    card(f, C1, rows[3], CW, "POST", "/notes/<id>/delete", page("p-deleted", [(70, 176)], hl=("flash",)), maxh=MH)
    embed(f, term("attempts"), C2, rows[3] + 18, CW, frame=HUES["gate"])
    card(f, C2, rows[4], CW, "POST", "/auth/logout", page("p-logout", [(22, 125)]), maxh=MH, frame=HUES["gate"])
    die(f, C2 + CW - 14, rows[4] + 12, 8)
    card(f, C1, rows[4], CW, "GET", "/share/<token>", page("p-share-page", [(24, 62), (78, 160)], hl=("small",)), maxh=MH)
    die(f, C1 + CW - 14, rows[4] + 12, 7)


    # ------------------------------------------------ what the program's endpoints produce (bottom)
    endpoint(f, 330, 972, "GET POST", "/api/notes")
    embed(f, term("getfull"), 330, 984, 300, frame=O)
    hp = embed(f, term("postcrop"), 648, 984, 300, frame=O)
    endpoint(f, 648, 984 + hp + 26, "DELETE", "/api/notes/<id>")
    embed(f, term("delete"), 880, 984 + hp + 8, 46, frame=O)

    # ------------------------------------------------ what the records look like (bottom right)
    embed(f, term("note"), 1168, 1002, 326, frame="#2f5d66")
    embed(f, term("user"), 1530, 1002, 344, frame="#2f5d66")
    return f


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "flask.svg"
    build().save(out)
    print("wrote", out)
