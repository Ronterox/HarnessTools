"""Round 5: the Flask notes app as one large map with a clear PATH. Facts: ../../../facts/flask.md only.

Reading order, like a book: title, then the command row (cd, install -> requirements.txt, test -> tests/, run), then
four bands read left to right, each a road:
  A  startup road      flask run -> create_app -> SECRET_KEY -> instance/ -> db.init_app -> blueprints -> errors -> server
  B  browser road      browser + cookie -> load_logged_in_user -> login_required (detour to login/sign-up and back)
                       -> notes.py routes -> get_owned_note gate -> (dives into the core)
     share-link road   link holder -> /share/<token> (no login, no gate) -> joins the browser road before the core
  C  core              both roads side by side: models.py (Note, User) -> db.py (SCHEMA, query/execute) -> SQLite
                       -> split: templates/ -> HTML page | jsonify -> JSON -> both end at close_db
     errors.py         off to the side between the browser and the API roads, answering an HTML page or JSON
  D  API road          script + API token -> token_required -> api.py routes -> (rises into the core)
No road crosses another. Captures come from capture_v5.py / photo_v5.py.
"""
import base64
import io
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw

from organism import Fig, PAL, HUES

SHOTS = Path("/tmp/claude-1000/s/176561046379/scratchpad/v5/shots")
W, H = 9312, 4308
G, O, PINK = HUES["page"], HUES["api"], HUES["err"]
CREAM = PAL["vessel"]
GOLD = "#ffcf5c"
EXT = "#8794a3"
METHOD = {"GET": "#6fe3d6", "POST": "#ffd479", "DELETE": "#ff7b8a"}
CODE = {"2": "#8fe39a", "3": "#9fc4ff", "4": "#ff8fb0"}
CARD_FRAME = "#33424d"
HL = (255, 212, 121)
AUTH, NOTES, API, DB, MODELS, VIEW, CORE, TEST = (HUES["gate"], HUES["page"], HUES["api"], HUES["store"], HUES["data"],
                                                   HUES["view"], HUES["core"], HUES["test"])


# ---------------------------------------------------------------- captures
def page(name, bands, hl=(), x0=0, x1=380, mask=()):
    """Bands (CSS px) of a genuine page screenshot stacked; a dropped run between bands becomes a grey '…' strip.
    mask: (x, y, w, h) CSS boxes of irrelevant text (the test server's port) shown as a grey '…'."""
    im = Image.open(SHOTS / f"{name}.png").convert("RGB")
    meta = json.loads((SHOTS / f"{name}.json").read_text())
    k = im.width / meta["w"]
    if mask:
        dm = ImageDraw.Draw(im)
        for (mx, my, mw, mh) in mask:
            X0, Y0, X1, Y1 = int(mx * k), int(my * k), int((mx + mw) * k), int((my + mh) * k)
            dm.rectangle((X0, Y0, X1, Y1), fill=(226, 230, 234))
            for j in (-1, 0, 1):
                cx, cy = (X0 + X1) // 2 + j * 12, (Y0 + Y1) // 2
                dm.ellipse((cx - 3, cy - 3, cx + 3, cy + 3), fill=(120, 130, 140))
    parts, gap = [], int(16 * k)
    bands = [(y0, min(y1, meta["h"] - 2)) for (y0, y1) in bands]
    for (y0, y1) in bands:
        parts.append(im.crop((int(x0 * k), int(y0 * k), int(x1 * k), int(y1 * k))))
    out = Image.new("RGB", (parts[0].width, sum(p.height for p in parts) + gap * (len(parts) - 1)), (255, 255, 255))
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


def embed(f, im, x, y, w, frame=CARD_FRAME, layer="pic", h=None, dim=False, sw=3):
    """Place a PIL image at width w (aspect kept; with h, cropped to h). Stored at 1.25x its drawn size."""
    sc = w / im.width
    hh = im.height * sc
    if h is not None and hh > h:
        im = im.crop((0, 0, im.width, int(h / sc)))
        hh = h
    tw = int(w * 1.25)
    if im.width > tw:
        im = im.resize((tw, max(1, int(im.height * tw / im.width))), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    iid = f"t{len(f.images)}"
    f.images[iid] = 1
    flt = ' filter="url(#dim)"' if dim else ""
    f.layers[layer].append(
        f'<clipPath id="c{iid}"><rect x="{x}" y="{y}" width="{w}" height="{hh:.1f}" rx="6"/></clipPath>'
        f'<image x="{x}" y="{y}" width="{w}" height="{hh:.1f}" preserveAspectRatio="none" clip-path="url(#c{iid})"{flt} '
        f'href="data:image/png;base64,{base64.b64encode(buf.getvalue()).decode()}"/>'
        f'<rect x="{x}" y="{y}" width="{w}" height="{hh:.1f}" rx="6" fill="none" stroke="{frame}" stroke-width="{sw}"/>')
    return hh


def endpoint(f, x, y, method, path, codes=(), size=22, layer="label"):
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
    out = [f'<rect x="{x - 8:.1f}" y="{y - size * 1.05:.1f}" width="{len(s) * cw + 16:.1f}" height="{size * 1.45:.1f}" rx="8" '
           f'fill="#05090c" fill-opacity=".88"/>']
    for start, c in pills:
        px = x + start * cw
        out.append(f'<rect x="{px - 4:.1f}" y="{y - size * .92:.1f}" width="{len(c) * cw + 8:.1f}" height="{size * 1.24:.1f}" rx="5" '
                   f'fill="#05090c" stroke="{CODE[c[0]]}" stroke-width="1.8"/>')
    out.append(f'<text class="lit" x="{x}" y="{y}" font-size="{size}" xml:space="preserve">{tsp}</text>')
    f.layers[layer].append("".join(out))
    return len(s) * cw


def card(f, x, y, w, method, path, img, codes=(), maxh=None, frame=NOTES):
    endpoint(f, x + 4, y + 22, method, path, codes)
    hh = embed(f, img, x, y + 38, w, h=maxh, dim=True, frame=frame)
    return y + 38 + hh


# ---------------------------------------------------------------- road grammar
def road(f, pts, color, width=26, step=90, tension=0.5, arrow=True, layer="vessel", glow=True):
    """One route of a run: a thick lit road with dark chevrons (direction) and an arrowhead at its end."""
    f.vessel(pts, width=width, color=color, step=step, tension=tension, layer=layer, glow=glow)
    if arrow:
        (x0, y0), (x1, y1) = pts[-2], pts[-1]
        import math
        f.arrowhead(x1, y1, math.degrees(math.atan2(y1 - y0, x1 - x0)), size=width * .9 + 6, color=color, layer=layer)


def side(f, pts, color, width=8, dash="14 10", arrow=True, layer="vessel"):
    """A side track (detour or branch): thinner, dashed."""
    road(f, pts, color, width=width, step=10 ** 6, arrow=arrow, layer=layer, glow=False)
    if dash:
        f.layers[layer][-2] = f.layers[layer][-2].replace(f'stroke-width="{width}" stroke-linecap="round"',
                                                          f'stroke-width="{width}" stroke-linecap="butt" stroke-dasharray="{dash}"')


def station(f, x, y, color, r=19, layer="bone"):
    """A stop on a road: a bright disc with a ring in the hue of the file it lives in."""
    f.layers[layer].append(
        f'<circle cx="{x}" cy="{y}" r="{r + 7}" fill="#05090c"/>'
        f'<circle cx="{x}" cy="{y}" r="{r}" fill="{PAL["bone"]}" stroke="{color}" stroke-width="7"/>')


def gate_bar(f, x, y, color=PINK, layer="bone"):
    """A toll barrier across the road: the ownership gate."""
    f.layers[layer].append(
        f'<rect x="{x - 9}" y="{y - 70}" width="18" height="140" rx="5" fill="{PAL["bone"]}" stroke="#05090c" stroke-width="3"/>'
        + "".join(f'<rect x="{x - 9}" y="{y - 70 + i * 28}" width="18" height="14" fill="{color}"/>' for i in range(5)))


def chip(f, s, x, y, size=26, fill=PAL["lit"], anchor="middle"):
    f.lit(s, x, y, size=size, fill=fill, anchor=anchor)


def nm(f, s, x, y, size=50, fill=PAL["ink"], anchor="middle", cls="fn"):
    f.name(s, x, y, size=size, fill=fill, anchor=anchor, cls=cls, weight=600)


def grey(f, s, x, y, size=30, anchor="middle"):
    f.name(s, x, y, size=size, fill=EXT, anchor=anchor, weight=500)


def crystal(f, cx, cy, r, seed=1, sx=1.0, sy=1.0, pts=None):
    """An external thing: a grey hatched crystal, drawn above the membrane's fill (under the roads)."""
    f.foreign(cx, cy, r, seed=seed, sx=sx, sy=sy, pts=pts)
    f.layers["organ"].append(f.layers["ext"].pop())


# ---------------------------------------------------------------- figure
def build():
    f = Fig("Private web notebook with share links", W, H)
    f.defs.append('<filter id="dim"><feComponentTransfer><feFuncR type="linear" slope=".74"/><feFuncG type="linear" slope=".77"/>'
                  '<feFuncB type="linear" slope=".81"/></feComponentTransfer></filter>')
    f.title_xy = (70, 120)
    f.title_size = 84
    f.layers = {k: f.layers[k] for k in ("bg", "ext", "body", "organ", "vessel", "bone", "wound", "pic", "label")}

    # ================================================= membrane = the running app's own code
    f.membrane([(2600, 480), (4600, 470), (6450, 480), (6560, 600), (6600, 1000), (6800, 1110), (8000, 1110), (9180, 1130),
                (9270, 1500), (9280, 2860), (9270, 4200), (8000, 4270), (4600, 4280), (1200, 4275), (470, 4250), (445, 3200),
                (445, 1700), (470, 1160), (1200, 1110), (2300, 1100), (2460, 1000), (2470, 700)])

    # ================================================= command row: how to install, test and start
    f.terminal(110, 300, s=1.35)
    f.vessel([(160, 300), (2140, 300)], width=6, chevrons=False, glow=False, color=GOLD)
    chip(f, "cd aiblob/demo/app", 400, 310, size=28)
    chip(f, "pip3 install -r requirements.txt", 920, 310, size=28)
    chip(f, "python3 -m pytest -q", 1480, 310, size=28)
    chip(f, "flask --app app run", 1960, 310, size=28)
    # the other way to start it
    chip(f, "python3 app.py", 2060, 430, size=26)
    f.vessel([(2185, 425), (2380, 420), (2560, 385)], width=5, chevrons=False, glow=False, color=GOLD)
    # install -> requirements.txt
    f.vessel([(760, 335), (760, 470)], width=5, chevrons=False, glow=False, color=GOLD)
    f.organ(760, 560, 0, "core", r=78, seed=4)
    f.pic("📄", 760, 556, 64)
    nm(f, "requirements.txt", 760, 700, size=38, fill=CORE)
    embed(f, term("req"), 870, 505, 210, frame="#5d6b78")
    # test -> tests/
    f.vessel([(1480, 335), (1480, 520)], width=5, chevrons=False, glow=False, color=GOLD)
    f.organ(1480, 650, 0, "test", r=130, seed=41)
    f.dots(1480, 650, 100, 22, TEST, size=5)
    f.pic("✅", 1480, 650, 76)
    nm(f, "tests/", 1480, 840, size=46, fill=TEST)
    embed(f, term("tests"), 1650, 560, 190, frame="#4b3f6b")
    embed(f, term("pytest"), 1650, 650, 300, frame="#4b3f6b")

    # ================================================= A. startup road
    YA = 650
    road(f, [(2135, 300), (2400, 310), (2620, 420), (2760, 560), (2900, YA), (3300, YA), (3800, YA), (4300, YA), (4800, YA),
             (5300, YA), (5800, YA), (6200, YA), (6480, YA), (6700, YA)], GOLD, width=24, step=110)
    embed(f, term("create_app"), 2620, 40, 930, frame="#8a8470")
    f.organ(3150, YA, 0, "core", r=120, seed=3, ring=True)
    f.pic("🚀", 3150, YA - 70, 54)
    station(f, 3150, YA, CORE)
    nm(f, "app.py", 3150, YA + 175, size=50, fill=CORE)
    chip(f, "create_app", 3150, YA + 95, size=30, fill=CORE)
    station(f, 3700, YA, CORE)
    f.pic("🔐", 3700, YA - 70, 50)
    chip(f, "SECRET_KEY", 3700, YA + 80, size=28, fill=CORE)
    station(f, 4150, YA, CORE)
    f.pic("📁", 4150, YA - 70, 50)
    chip(f, "instance/", 4150, YA + 80, size=28, fill=CORE)
    station(f, 4620, YA, DB)
    chip(f, "db.init_app", 4620, YA - 60, size=30, fill="#9dbcff")
    embed(f, term("init_app"), 4380, YA + 50, 400, frame="#2f4566")
    embed(f, term("ls"), 4400, YA + 190, 210, frame="#2f4566")
    station(f, 5180, YA, CORE)
    chip(f, "register_blueprint", 5180, YA - 60, size=28, fill=CORE)
    for i, (lab, col) in enumerate((("auth.bp", AUTH), ("notes.bp", NOTES), ("api.bp", API))):
        yy = YA + 85 + i * 62
        f.layers["bone"].append(f'<path d="M5180,{YA + 20} L5180,{yy} L5225,{yy}" fill="none" stroke="{col}" stroke-width="5"/>'
                                f'<circle cx="5235" cy="{yy}" r="13" fill="{col}"/>')
        chip(f, lab, 5260, yy + 9, size=26, fill=col, anchor="start")
    station(f, 5750, YA, PINK)
    chip(f, "errors.register", 5750, YA - 60, size=28, fill=PINK)
    # the server (external): Werkzeug listens
    crystal(f, 6330, YA, 62, seed=9)
    grey(f, "Werkzeug", 6330, YA + 120, size=34)
    embed(f, term("server"), 6760, 300, 780, frame="#5d6b78")

    # ================================================= B. the three ways in (left edge)
    YB, YS = 1760, 1270
    f.pic("🧑‍💻", 110, YB, 92)
    grey(f, "browser", 110, YB + 95, size=30)
    chip(f, "http://127.0.0.1:5000", 40, YB - 175, size=28, anchor="start")
    grey(f, "signed cookie", 300, YB - 105, size=26)
    f.pic("🍪", 300, YB - 62, 46)
    f.pic("👤", 85, YS, 70)
    f.pic("🔗", 165, YS, 54)
    f.pic("🤖", 95, 3780, 92)
    f.pic("🔑", 200, 3780, 58)

    # ---- browser road through auth.py
    f.organ(1300, 2030, 0, "gate", r=360, seed=5, sx=2.35, sy=1.07)
    nm(f, "auth.py", 1300, 1430, size=52, fill=AUTH)
    road(f, [(190, YB), (440, YB), (620, YB), (780, YB), (1200, YB), (1500, YB), (1900, YB), (2300, YB), (2700, YB),
             (3260, YB), (3700, YB), (4300, YB), (4800, YB), (5180, YB), (5420, YB + 60), (5520, 2300), (5600, 2700),
             (5700, 2850)], CREAM, width=26, step=110, arrow=False)
    station(f, 780, YB, AUTH)
    chip(f, "load_logged_in_user", 780, YB - 55, size=28, fill=AUTH)
    embed(f, term("load_user"), 520, 1480, 640, frame="#6b5a2a")
    station(f, 1450, YB, AUTH)
    chip(f, "login_required", 1450, YB - 55, size=28, fill=AUTH)
    embed(f, term("login_required"), 1200, 1560, 600, frame="#6b5a2a")
    # the detour: no user -> /auth/login?next= -> sign up or log in -> cookie -> back on the road
    side(f, [(1450, YB + 25), (1450, 1960), (1450, 2330), (1250, 2370), (700, 2370), (620, 2250), (620, 1900), (620, YB + 22)],
         AUTH, width=9)
    embed(f, term("redirect"), 1480, 1820, 420, frame="#6b5a2a")
    card(f, 1500, 1930, 320, "GET POST", "/auth/login", page("p-login", [(72, 252)]), codes=("401", "429"), maxh=170, frame=AUTH)
    card(f, 1930, 1930, 300, "GET POST", "/auth/register", page("p-register", [(72, 252)]), maxh=170, frame=AUTH)
    embed(f, term("const"), 1530, 2190, 330, frame="#6b5a2a")
    embed(f, term("attempts"), 1890, 2190, 330, frame="#6b5a2a")
    embed(f, term("cookie"), 660, 2240, 720, frame="#6b5a2a")
    f.pic("🍪", 620, 2120, 46)
    # borrowed for passwords and tokens (standard library)
    crystal(f, 640, 2560, 58, seed=7)
    grey(f, "hashlib hmac secrets", 640, 2680, size=28)
    embed(f, term("imports"), 740, 2490, 230, frame="#5d6b78")
    card(f, 700, 1880, 330, "POST", "/auth/logout", page("p-logout", [(22, 125)]), maxh=120, frame=AUTH)
    f.pic("🔑", 2305, 1975, 40)
    chip(f, "api_token", 2310, 2040, size=22, fill=AUTH)

    # ---- notes.py: the routes, the ownership gate
    f.organ(3500, 1760, 0, "page", r=480, seed=8, sx=2.75, sy=1.12)
    nm(f, "notes.py", 3500, 1215, size=52, fill=NOTES)
    MH = 150
    card(f, 2440, 1340, 360, "GET", "/", page("p-list", [(75, 200)]), maxh=MH)
    card(f, 2440, 1840, 360, "GET POST", "/notes/new", page("p-new", [(75, 224)]), maxh=MH)
    gate_bar(f, 3150, YB)
    chip(f, "get_owned_note", 3150, YB + 110, size=28, fill=NOTES)
    embed(f, term("gate"), 2880, 1330, 520, frame="#2f5d3a")
    card(f, 3480, 1340, 360, "GET", "/notes/<id>", page("p-view", [(78, 122), (168, 252)]), codes=("403", "404"), maxh=MH)
    card(f, 3880, 1340, 360, "GET POST", "/notes/<id>/edit", page("p-edit", [(75, 200)]), maxh=MH)
    card(f, 3420, 1840, 360, "POST", "/notes/<id>/delete", page("p-deleted", [(70, 176)], hl=("flash",)), maxh=MH)
    card(f, 3820, 1840, 360, "POST", "/notes/<id>/share",
         page("p-shared-on", [(78, 122), (240, 300)], hl=("link",), mask=((104, 261, 70, 20),)), maxh=MH)
    f.pic("🔗", 4135, 1905, 40)
    card(f, 4220, 1840, 360, "POST", "/notes/<id>/unshare", page("p-unshared", [(78, 122), (222, 254)], hl=("share",)), maxh=MH)

    # ---- the share-link road: no login, no gate
    road(f, [(220, YS), (440, YS), (1000, YS), (2000, YS), (3000, YS), (4000, YS), (4700, YS), (5050, YS + 20), (5250, YS + 200),
             (5330, YB - 60), (5380, YB)], G, width=16, step=110, arrow=False)
    card(f, 4720, YS + 30, 360, "GET", "/share/<token>", page("p-share-page", [(24, 62), (78, 160)], hl=("small",)), maxh=MH)

    # ================================================= C. the core: both roads side by side
    YC = 2860
    f.organ(6050, YC, 0, "data", r=420, seed=12, sx=1.25, sy=1.12)
    nm(f, "models.py", 6050, 2380, size=52, fill=MODELS)
    embed(f, term("note"), 5780, 2400, 470, frame="#2f5d66")
    embed(f, term("user"), 5780, 2960, 490, frame="#2f5d66")
    embed(f, term("create_user"), 5790, 2120, 640, frame="#2f5d66")
    f.organ(7050, YC, 0, "store", r=430, seed=15, sx=1.05, sy=1.25)
    nm(f, "db.py", 7050, 2390, size=52, fill="#9dbcff")
    embed(f, term("helpers"), 6740, 2530, 600, frame="#2f4566")
    embed(f, term("schema"), 6700, 2950, 760, frame="#2f4566")
    crystal(f, 7810, YC, 110, seed=21, sy=1.2)
    f.cylinder(7810, YC, w=90, h=100, color="#7e8a99")
    grey(f, "SQLite", 7810, YC - 160, size=34)
    f.pic("📁", 7810, YC + 150, 44)
    nm(f, "instance/notes.sqlite", 7810, YC + 225, size=36, fill="#9dbcff")
    # the two lanes: browser above, API below, through models -> db -> SQLite
    lane_b = [(5700, YC - 16), (6050, YC - 16), (6600, YC - 16), (7050, YC - 16), (7810, YC - 16), (8050, YC - 16)]
    lane_a = [(5700, YC + 16), (6050, YC + 16), (6600, YC + 16), (7050, YC + 16), (7810, YC + 16), (8050, YC + 16)]
    road(f, lane_b, CREAM, width=22, step=110, arrow=False)
    road(f, lane_a, O, width=22, step=110, arrow=False)
    for x, col in ((6050, MODELS), (7050, DB)):
        station(f, x, YC, col, r=24)
    chip(f, "get_note", 6050, YC - 62, size=26, fill=MODELS)
    chip(f, "get_note_by_share_token", 6050, YC - 112, size=24, fill=G)
    chip(f, "list_notes", 6050, YC + 88, size=26, fill=MODELS)
    chip(f, "query", 7050, YC - 62, size=26, fill="#9dbcff")
    chip(f, "execute", 7050, YC + 88, size=26, fill="#9dbcff")
    # split: the page goes out above (templates/), the JSON below (jsonify); both end at close_db
    YT, YJ = 1900, 3760
    road(f, [(8050, YC - 16), (8130, 2700), (8170, 2200), (8250, YT + 20), (8400, YT), (8800, YT), (9050, YT + 40), (9160, 2200),
             (9160, 2600), (9110, YC - 50)], CREAM, width=22, step=110, arrow=False)
    road(f, [(8050, YC + 16), (8130, 3020), (8170, 3500), (8250, YJ - 20), (8400, YJ), (8800, YJ), (9050, YJ - 40), (9160, 3500),
             (9160, 3100), (9110, YC + 50)], O, width=22, step=110, arrow=False)
    f.organ(8620, YT - 60, 0, "view", r=330, seed=21, sx=1.45, sy=1.0)
    nm(f, "templates/", 8620, 1500, size=50, fill=VIEW)
    embed(f, term("templates"), 8200, 1560, 700, frame="#5a6b2a")
    station(f, 8420, YT, VIEW)
    chip(f, "render_template", 8420, YT + 65, size=26, fill=VIEW)
    embed(f, page("p-view", [(78, 252)]), 8600, YT + 40, 330, frame=VIEW)
    crystal(f, 8260, 2250, 52, seed=33)
    grey(f, "Jinja", 8260, 2350, size=30)
    station(f, 8420, YJ, API)
    chip(f, "jsonify", 8420, YJ + 65, size=28, fill=API)
    embed(f, term("to_dict"), 8240, YJ - 240, 600, frame=O)
    embed(f, term("getfull"), 8560, YJ + 40, 660, frame=O, h=300)
    station(f, 9100, YC, DB, r=30)
    chip(f, "close_db", 8960, YC + 8, size=30, fill="#9dbcff", anchor="end")
    embed(f, term("close_db"), 8560, YC + 50, 380, frame="#2f4566")

    # ---- errors.py: off to the side, HTML page or JSON
    f.organ(3300, 2960, 0, "err", r=120, seed=31, spiky=True)
    f.pic("⚠️", 3300, 2955, 76)
    nm(f, "errors.py", 3300, 3165, size=48, fill=PINK)
    side(f, [(3150, YB + 75), (3170, 2100), (3220, 2500), (3270, 2800)], PINK, width=9)
    embed(f, term("errors"), 3480, 2440, 760, frame="#6b2f45")
    side(f, [(3190, 2900), (2900, 2780), (2650, 2700)], PINK, width=9)
    embed(f, page("p-403", [(70, 200)]), 2120, 2460, 500, frame=PINK)
    side(f, [(3420, 3020), (3700, 3120), (3900, 3180)], PINK, width=9)
    embed(f, term("json403"), 3920, 3040, 560, frame=PINK)

    # ================================================= D. the API road
    YD = 3780
    f.organ(2300, 3800, 0, "api", r=420, seed=25, sx=4.2, sy=1.0)
    nm(f, "api.py", 2300, 4170, size=52, fill=API)
    chip(f, "Authorization: Bearer <token>", 290, 3640, size=26, fill=API, anchor="start")
    chip(f, "X-API-Token", 290, 3690, size=26, fill=API, anchor="start")
    road(f, [(260, YD), (440, YD), (800, YD), (1400, YD), (2000, YD), (2600, YD), (3200, YD), (3800, YD), (4400, YD),
             (5000, YD), (5350, YD - 60), (5520, 3300), (5620, 3000), (5700, 2876)], O, width=26, step=110, arrow=False)
    station(f, 900, YD, API)
    chip(f, "token_required", 900, YD + 70, size=28, fill=API)
    embed(f, term("token_required"), 640, 3430, 540, frame="#6b3a2a")
    side(f, [(920, YD - 30), (1300, 3560), (1550, 3330), (2500, 3150), (3150, 3040)], PINK, width=9)
    embed(f, term("json401"), 1680, 3390, 470, frame=PINK)
    card(f, 1300, 3830, 760, "GET", "/api/notes", term("getfull"), codes=("200",), maxh=330, frame=O)
    card(f, 2120, 3830, 760, "POST", "/api/notes", term("post"), codes=("201",), maxh=330, frame=O)
    card(f, 2940, 3830, 760, "DELETE", "/api/notes/<id>", term("delete"), codes=("204", "403", "404"), maxh=330, frame=O)
    # where the token comes from: the token page (auth.py), minted at sign-up
    side(f, [(200, 3960), (200, 3860), (200, 3830)], AUTH, width=8, dash="6 8")
    card(f, 30, 3970, 360, "GET POST", "/auth/token", page("p-token", [(75, 234)], hl=("token",)), maxh=190, frame=AUTH)

    # ================================================= externals at the skin
    crystal(f, 0, 0, 0, pts=[(398, 1150), (432, 1140), (438, 2700), (432, 4150), (398, 4160), (410, 2700)])
    grey(f, "Flask", 418, 1110, size=34)
    return f


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "flask.svg"
    f = build()
    Path(out).write_text(f.svg())
    print("wrote", out)
