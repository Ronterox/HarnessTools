"""Round 6: the Flask map presented as a walkthrough of frames. Facts: ../../../facts/flask.md only.

The map is round 5's (one organism, roads that never cross), re-spaced so each step fits one frame. Every drawn
element is wrapped in <g data-steps="..."> (the steps that light it); roads are cut into segments <g data-road="k">
(the step that traces them). <metadata id="frames"> lists the frames in order: step, title (<= 3 words), rect.
blind.py --view frames renders them; GRAMMAR.md says why this order.
"""
import base64
import io
import json
import os
import re
import sys

# Captures left out of the map: each removal held the score (LOG.md). FRAMES_DROP= (empty) puts them all back.
DEFAULT_DROP = "load_user,login_required,gate,token_required,helpers,to_dict,exitjson,create_app,init_app"
DROP = set(os.environ.get("FRAMES_DROP", DEFAULT_DROP).split(","))
from pathlib import Path

from PIL import Image, ImageDraw

from organism import Fig, PAL, HUES

SHOTS = Path("/tmp/claude-1000/s/176561046379/scratchpad/v5/shots")  # captures: ../../../v5/map/src/capture_v5.py, crops: photo_v6.py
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


def endpoint(f, x, y, method, path, codes=(), size=27, layer="label"):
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


def card(f, x, y, w, method, path, img, codes=(), maxh=None, frame=NOTES, size=27):
    endpoint(f, x + 4, y + 26, method, path, codes, size=size)
    hh = embed(f, img, x, y + 44, w, h=maxh, dim=True, frame=frame)
    return y + 44 + hh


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


def chip(f, s, x, y, size=28, fill=PAL["lit"], anchor="middle"):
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

# ---------------------------------------------------------------- steps: every drawn element knows its step(s)
class Tagged(list):
    """A layer whose appended elements are wrapped with the figure's current step tag."""
    def __init__(self, fig):
        super().__init__()
        self.fig = fig

    def append(self, s):
        if self.fig.road is not None:
            s = f'<g data-road="{self.fig.road}">{s}</g>'
        elif self.fig.steps:
            s = f'<g data-steps="{self.fig.steps}">{s}</g>'
        super().append(s)


class at:
    """with at(f, "5 8"): elements drawn inside light up in steps 5 and 8.  with at(f, road=5): a road traced in step 5."""
    def __init__(self, f, steps="", road=None):
        self.f, self.new = f, (str(steps), road)

    def __enter__(self):
        self.old = (self.f.steps, self.f.road)
        self.f.steps, self.f.road = self.new

    def __exit__(self, *a):
        self.f.steps, self.f.road = self.old


def legs(f, pts, cuts, color, width=26, step=110):
    """One road drawn as consecutive legs: cuts = [(index into pts where the leg ends, road step), ...]."""
    start = 0
    for end, k in cuts:
        with at(f, road=k):
            road(f, pts[start:end + 1], color, width=width, step=step, arrow=False)
        start = end


FRAMES = [  # step id (as tagged below), title (<= 3 words), rect in map coordinates; in frame order
    (1, "Run it", (0, 0, 2240, 1000)),
    (2, "Start up", (2440, 250, 2180, 840)),
    (3, "Server ready", (4440, 0, 2330, 1090)),
    (5, "Sign up", (20, 1180, 2420, 1500)),
    (6, "Write a note", (2280, 1140, 2420, 1190)),
    (10, "Notes stored", (5360, 2020, 2740, 1560)),
    (11, "Answer back", (7860, 1760, 1452, 2130)),
    (7, "Share a note", (3640, 900, 2140, 1360)),
    (8, "Script key", (0, 3250, 2250, 1058)),
    (9, "Script calls", (1240, 3250, 2520, 1058)),
    (12, "Errors", (2040, 2380, 2500, 1060)),
]
ORDER = {sid: i for i, (sid, _, _) in enumerate(FRAMES, 1)}  # step ids renumbered to frame order (the trace needs it)


def build():
    f = Fig("Private web notebook with share links", W, H)
    f.steps, f.road = "", None
    f.defs.append('<filter id="dim"><feComponentTransfer><feFuncR type="linear" slope=".74"/><feFuncG type="linear" slope=".77"/>'
                  '<feFuncB type="linear" slope=".81"/></feComponentTransfer></filter>')
    f.title_xy = (430, 120)
    f.title_size = 84
    f.layers = {k: Tagged(f) for k in ("bg", "ext", "body", "organ", "vessel", "bone", "wound", "pic", "label")}

    # ================================================= membrane = the running app's own code (always shown)
    f.membrane([(2600, 480), (4600, 470), (5560, 480), (5700, 600), (5760, 1000), (5950, 1110), (8000, 1110), (9180, 1130),
                (9270, 1500), (9280, 2860), (9270, 4200), (8000, 4270), (4600, 4280), (1200, 4275), (470, 4250), (445, 3200),
                (445, 1700), (470, 1160), (1200, 1110), (2300, 1100), (2460, 1000), (2470, 700)])
    crystal(f, 0, 0, 0, pts=[(398, 1150), (432, 1140), (438, 2700), (432, 4150), (398, 4160), (410, 2700)])
    grey(f, "Flask", 418, 1108, size=34)

    # ================================================= 1. run it: install, test, start
    with at(f, 1):
        f.terminal(110, 300, s=1.35)
        f.vessel([(160, 300), (2140, 300)], width=6, chevrons=False, glow=False, color=GOLD)
        chip(f, "cd aiblob/demo/app", 400, 310)
        chip(f, "pip3 install -r requirements.txt", 920, 310)
        chip(f, "python3 -m pytest -q", 1480, 310)
        chip(f, "flask --app app run", 1960, 310)
        chip(f, "python3 app.py", 2040, 430)
        f.vessel([(2165, 425), (2380, 420), (2560, 385)], width=5, chevrons=False, glow=False, color=GOLD)
        f.vessel([(760, 335), (760, 470)], width=5, chevrons=False, glow=False, color=GOLD)
        f.organ(760, 560, 0, "core", r=78, seed=4)
        f.pic("📄", 760, 556, 64)
        nm(f, "requirements.txt", 760, 700, size=38, fill=CORE)
        embed(f, term("req"), 870, 505, 210, frame="#5d6b78")
        f.vessel([(1480, 335), (1480, 520)], width=5, chevrons=False, glow=False, color=GOLD)
        f.organ(1480, 650, 0, "test", r=130, seed=41)
        f.dots(1480, 650, 100, 22, TEST, size=5)
        f.pic("✅", 1480, 650, 76)
        nm(f, "tests/", 1480, 840, size=46, fill=TEST)
        embed(f, term("tests"), 1650, 560, 220, frame="#4b3f6b")
        embed(f, term("pytest"), 1650, 660, 320, frame="#4b3f6b")

    # ================================================= 2-3. start up: the startup road
    YA = 650
    legs(f, [(2135, 300), (2400, 310), (2620, 420), (2760, 560), (2900, YA), (3300, YA), (3800, YA), (4200, YA), (4520, YA),
             (4900, YA), (5300, YA), (5600, YA), (5830, YA)], [(8, 2), (12, 3)], GOLD, width=24)
    with at(f, 2):
        if "create_app" not in DROP:
            embed(f, term("create_app"), 2780, 40, 930, frame="#8a8470")
        f.organ(3100, YA, 0, "core", r=120, seed=3, ring=True)
        f.pic("🚀", 3100, YA - 70, 54)
        station(f, 3100, YA, CORE)
        nm(f, "app.py", 3100, YA + 175, size=50, fill=CORE)
        chip(f, "create_app", 3100, YA + 95, size=30, fill=CORE)
        station(f, 3560, YA, CORE)
        f.pic("🔐", 3560, YA - 70, 50)
        chip(f, "SECRET_KEY", 3560, YA + 80, size=30, fill=CORE)
        station(f, 3880, YA, CORE)
        f.pic("📁", 3880, YA - 70, 50)
        chip(f, "instance/", 3880, YA + 80, size=30, fill=CORE)
        station(f, 4280, YA, DB)
        chip(f, "db.init_app", 4280, YA - 60, size=30, fill="#9dbcff")
        if "init_app" not in DROP:
            embed(f, term("init_app"), 4030, YA + 50, 440, frame="#2f4566")
        embed(f, term("ls"), 4050, YA + 200, 220, frame="#2f4566")
    with at(f, 3):
        station(f, 4720, YA, CORE)
        chip(f, "register_blueprint", 4720, YA - 60, size=30, fill=CORE)
        for i, (lab, col) in enumerate((("auth.bp", AUTH), ("notes.bp", NOTES), ("api.bp", API))):
            yy = YA + 85 + i * 62
            f.layers["bone"].append(f'<path d="M4720,{YA + 20} L4720,{yy} L4765,{yy}" fill="none" stroke="{col}" stroke-width="5"/>'
                                    f'<circle cx="4775" cy="{yy}" r="13" fill="{col}"/>')
            chip(f, lab, 4800, yy + 9, size=28, fill=col, anchor="start")
        station(f, 5150, YA, PINK)
        chip(f, "errors.register", 5150, YA - 60, size=30, fill=PINK)
        crystal(f, 5530, YA, 62, seed=9)
        grey(f, "Werkzeug", 5530, YA + 120, size=34)
        embed(f, term("server"), 5900, 300, 840, frame="#5d6b78")

    # ================================================= 4. who comes in (left edge)
    YB, YS, YD = 1760, 1270, 3780
    with at(f, 5):
        f.pic("🧑‍💻", 110, YB, 92)
    with at(f, 5):
        grey(f, "browser", 110, YB + 100, size=34)
        chip(f, "http://127.0.0.1:5000", 40, YB - 175, size=34, anchor="start")
        f.pic("🍪", 300, YB - 62, 46)
        grey(f, "signed cookie", 300, YB - 105, size=34)
    with at(f, 7):  # the link holder comes in from outside, right next to the note it was given
        f.pic("👤", 4440, 1010, 70)
        f.pic("🔗", 4520, 1010, 54)
    with at(f, 8):
        f.pic("🤖", 95, YD, 92)
        f.pic("🔑", 200, YD, 58)
        chip(f, "Authorization: Bearer <token>", 290, YD - 140, size=34, fill=API, anchor="start")
        chip(f, "X-API-Token", 290, YD - 80, size=34, fill=API, anchor="start")

    # ================================================= 5. sign in: auth.py, the cookie, the detour
    browser = [(190, YB), (440, YB), (620, YB), (780, YB), (1200, YB), (1500, YB), (1900, YB), (2200, YB), (2700, YB),
               (3260, YB), (3700, YB), (4300, YB), (4800, YB), (5180, YB), (5420, YB + 60), (5520, 2300), (5600, 2700),
               (5700, 2844)]
    legs(f, browser, [(7, 5), (12, 6), (17, 10)], CREAM)
    with at(f, 5):
        f.organ(1300, 2030, 0, "gate", r=360, seed=5, sx=2.35, sy=1.07)
        nm(f, "auth.py", 1300, 1430, size=52, fill=AUTH)
        station(f, 780, YB, AUTH)
        chip(f, "load_logged_in_user", 780, YB - 55, size=30, fill=AUTH)
        if "load_user" not in DROP:
            embed(f, term("load_user"), 520, 1470, 640, frame="#6b5a2a")
        station(f, 1450, YB, AUTH)
        chip(f, "login_required", 1450, YB - 55, size=30, fill=AUTH)
        if "login_required" not in DROP:
            embed(f, term("login_required"), 1200, 1550, 600, frame="#6b5a2a")
        side(f, [(1450, YB + 25), (1450, 1960), (1450, 2330), (1250, 2370), (700, 2370), (620, 2250), (620, 1900), (620, YB + 22)],
             AUTH, width=9)
        embed(f, term("redirect"), 1480, 1820, 420, frame="#6b5a2a")
        card(f, 1500, 1930, 320, "GET POST", "/auth/login", page("p-login", [(72, 252)]), codes=("401", "429"), maxh=170, frame=AUTH, size=29)
        card(f, 2010, 1930, 290, "GET POST", "/auth/register", page("p-register", [(72, 252)]), maxh=170, frame=AUTH, size=29)
        embed(f, term("const"), 1530, 2200, 330, frame="#6b5a2a")
        embed(f, term("attempts"), 1890, 2200, 330, frame="#6b5a2a")
        embed(f, term("cookie"), 660, 2240, 720, frame="#6b5a2a")
        f.pic("🍪", 620, 2120, 46)
        card(f, 700, 1880, 330, "POST", "/auth/logout", page("p-logout", [(22, 125)]), maxh=120, frame=AUTH, size=29)
        crystal(f, 520, 2470, 52, seed=7)
        grey(f, "hashlib hmac secrets", 560, 2585, size=30)
        embed(f, term("imports"), 610, 2410, 230, frame="#5d6b78")
    with at(f, "5 8"):
        f.pic("🔑", 2350, 2010, 40)
        chip(f, "api_token", 2360, 2070, size=30, fill=AUTH)

    # ================================================= 6. my notes: notes.py, the ownership gate
    with at(f, 6):
        f.organ(3500, 1760, 0, "page", r=480, seed=8, sx=2.75, sy=1.12)
        nm(f, "notes.py", 3500, 1215, size=52, fill=NOTES)
        MH = 150
        card(f, 2440, 1330, 360, "GET", "/", page("p-list", [(75, 200)]), maxh=MH)
        card(f, 2440, 1840, 360, "GET POST", "/notes/new", page("p-new", [(75, 224)]), maxh=MH)
        gate_bar(f, 3150, YB)
        chip(f, "get_owned_note", 3150, YB + 110, fill=NOTES)
        if "gate" not in DROP:
            embed(f, term("gate"), 2880, 1330, 520, frame="#2f5d3a")
        card(f, 3480, 1330, 360, "GET", "/notes/<id>", page("p-view", [(78, 122), (168, 252)]), codes=("403", "404"), maxh=MH)
        card(f, 3900, 1330, 360, "GET POST", "/notes/<id>/edit", page("p-edit", [(75, 200)]), maxh=MH)
        card(f, 3420, 1840, 360, "POST", "/notes/<id>/delete", page("p-deleted", [(70, 176)], hl=("flash",)), maxh=MH)
        card(f, 4240, 1840, 360, "POST", "/notes/<id>/unshare", page("p-unshared", [(78, 122), (222, 254)], hl=("share",)), maxh=MH)
    with at(f, "6 7"):
        card(f, 3830, 1840, 360, "POST", "/notes/<id>/share",
             page("p-shared-on", [(78, 122), (240, 300)], hl=("link",), mask=((104, 261, 70, 20),)), maxh=MH)
        f.pic("🔗", 4145, 1910, 40)

    # ================================================= 7. share a note: the share-link road, no login, no gate
    legs(f, [(4580, 1010), (4800, 1060), (5000, 1150), (5150, YS + 40), (5250, YS + 200), (5330, YB - 60), (5380, YB)],
         [(6, 7)], G, width=16)
    with at(f, 7):
        card(f, 4720, YS + 30, 360, "GET", "/share/<token>", page("p-share-page", [(24, 62), (78, 160)], hl=("small",)), maxh=150)

    # ================================================= 8-9. the script: its key, its calls (api.py)
    api = [(260, YD), (440, YD), (800, YD), (1250, YD), (1700, YD), (2600, YD), (3200, YD), (3800, YD), (4400, YD),
           (5000, YD), (5350, YD - 60), (5520, 3300), (5620, 3000), (5700, 2876)]
    legs(f, api, [(3, 8), (13, 9)], O)
    with at(f, "8 9"):
        f.organ(2300, 3800, 0, "api", r=420, seed=25, sx=4.2, sy=1.0)
        nm(f, "api.py", 1900, 3700, size=52, fill=API)
    with at(f, 8):
        station(f, 900, YD, API)
        chip(f, "token_required", 900, YD + 70, fill=API)
        if "token_required" not in DROP:
            embed(f, term("token_required"), 640, 3420, 540, frame="#6b3a2a")
        side(f, [(200, 3960), (200, 3860), (200, 3830)], AUTH, width=8, dash="6 8")
        card(f, 30, 3960, 380, "GET POST", "/auth/token", page("p-token", [(75, 234)], hl=("token",)), maxh=190, frame=AUTH)
    with at(f, "8 12"):
        side(f, [(920, YD - 30), (1300, 3560), (1550, 3330), (2500, 3150), (3150, 3040)], PINK, width=9)
    with at(f, 8):
        embed(f, term("json401"), 1680, 3390, 470, frame=PINK)
    with at(f, 9):
        card(f, 1300, 3830, int(term("getjson").width * .7), "GET", "/api/notes", term("getjson"), codes=("200",), maxh=330, frame=O)
        card(f, 2120, 3830, int(term("postjson").width * .7), "POST", "/api/notes", term("postjson"), codes=("201",), maxh=330, frame=O)
        card(f, 2940, 3830, int(term("del204").width * .7), "DELETE", "/api/notes/<id>", term("del204"), codes=("204", "403", "404"), maxh=330, frame=O)

    # ================================================= 10. notes stored: the core, both lanes side by side
    YC = 2860
    with at(f, 10):
        f.organ(6050, YC, 0, "data", r=420, seed=12, sx=1.25, sy=1.12)
        nm(f, "models.py", 6050, 2380, size=52, fill=MODELS)
        embed(f, term("note"), 5780, 2400, 470, frame="#2f5d66")
        embed(f, term("user"), 5780, 2960, 490, frame="#2f5d66")
        embed(f, term("create_user"), 6010, 2110, 640, frame="#2f5d66")
        f.organ(7050, YC, 0, "store", r=430, seed=15, sx=1.05, sy=1.25)
        nm(f, "db.py", 7050, 2390, size=52, fill="#9dbcff")
        if "helpers" not in DROP:
            embed(f, term("helpers"), 6740, 2530, 600, frame="#2f4566")
        embed(f, term("schema"), 6700, 2950, 760, frame="#2f4566")
        crystal(f, 7810, YC, 110, seed=21, sy=1.2)
        f.cylinder(7810, YC, w=90, h=100, color="#7e8a99")
        grey(f, "SQLite", 7810, YC - 160, size=34)
        f.pic("📁", 7810, YC + 150, 44)
        nm(f, "instance/notes.sqlite", 7810, YC + 225, size=36, fill="#9dbcff")
    with at(f, road=10):
        road(f, [(5700, YC - 16), (6050, YC - 16), (6600, YC - 16), (7050, YC - 16), (7810, YC - 16), (8050, YC - 16)],
             CREAM, width=22, step=110, arrow=False)
    with at(f, road=9):  # the API lane is traced with the script
        road(f, [(5700, YC + 16), (6050, YC + 16), (6600, YC + 16), (7050, YC + 16), (7810, YC + 16), (8050, YC + 16)],
             O, width=22, step=110, arrow=False)
    with at(f, 10):
        for x, col in ((6050, MODELS), (7050, DB)):
            station(f, x, YC, col, r=24)
        chip(f, "get_note", 6050, YC - 62, size=32, fill=MODELS)
        chip(f, "get_note_by_share_token", 6050, YC - 112, size=32, fill=G)
        chip(f, "list_notes", 6050, YC + 92, size=32, fill=MODELS)
        chip(f, "query", 7050, YC - 62, size=32, fill="#9dbcff")
        chip(f, "execute", 7050, YC + 92, size=32, fill="#9dbcff")

    # ================================================= 11. answer back: a page above, JSON below, then close_db
    YT, YJ = 2240, 3470
    with at(f, road=11):
        road(f, [(8050, YC - 16), (8130, 2700), (8200, YT + 20), (8400, YT), (8800, YT), (9050, YT + 40), (9160, 2500),
                 (9110, YC - 50)], CREAM, width=22, step=110, arrow=False)
    with at(f, road=9):
        road(f, [(8050, YC + 16), (8130, 3020), (8200, YJ - 20), (8400, YJ), (8800, YJ), (9050, YJ - 40), (9160, 3200),
                 (9110, YC + 50)], O, width=22, step=110, arrow=False)
    with at(f, 11):
        f.organ(8620, YT - 60, 0, "view", r=300, seed=21, sx=1.45, sy=1.0)
        nm(f, "templates/", 8620, YT - 400, size=50, fill=VIEW)
        embed(f, term("templates"), 8180, YT - 350, 700, frame="#5a6b2a")
        station(f, 8420, YT, VIEW)
        chip(f, "render_template", 8420, YT + 65, size=30, fill=VIEW)
        embed(f, page("p-view", [(78, 252)]), 8640, YT + 40, 330, frame=VIEW)
        crystal(f, 8040, 2420, 44, seed=33)
        grey(f, "Jinja", 8040, 2510, size=32)
    with at(f, 9):  # the JSON way out belongs to the script
        station(f, 8420, YJ, API)
        chip(f, "jsonify", 8420, YJ + 70, size=30, fill=API)
        if "to_dict" not in DROP:
            embed(f, term("to_dict"), 8240, YJ - 230, 600, frame=O)
        if "exitjson" not in DROP:
            embed(f, term("getfull"), 8540, YJ + 40, 660, frame=O, h=300)
    with at(f, 11):
        station(f, 9100, YC, DB, r=30)
        chip(f, "close_db", 8960, YC + 10, size=30, fill="#9dbcff", anchor="end")

    # ================================================= 12. errors: off to the side, HTML page or JSON
    with at(f, 12):
        f.organ(3300, 2960, 0, "err", r=120, seed=31, spiky=True)
        f.pic("⚠️", 3300, 2955, 76)
        nm(f, "errors.py", 3300, 3165, size=48, fill=PINK)
        side(f, [(3150, YB + 75), (3170, 2100), (3220, 2500), (3270, 2800)], PINK, width=9)
        if "errors" not in DROP:
            embed(f, term("errors"), 3480, 2440, 760, frame="#6b2f45")
        side(f, [(3190, 2920), (2900, 2840), (2650, 2780)], PINK, width=9)
        embed(f, page("p-403", [(70, 200)]), 2120, 2560, 500, frame=PINK)
        side(f, [(3420, 3020), (3700, 3120), (3900, 3180)], PINK, width=9)
        embed(f, term("json403"), 3920, 3040, 560, frame=PINK)

    off = set(os.environ.get("FRAMES_OFF", "").split(","))  # experiments: FRAMES_OFF=trace,title,highlight
    spec = {"extras": {k: k not in off for k in ("highlight", "title", "trace")}, "dim": 0.16, "faint": 0.14,
            "frames": [{"step": ORDER[n], "title": t, "rect": list(r)} for n, t, r in FRAMES]}
    f.defs.append('<metadata id="frames">' + json.dumps(spec) + '</metadata>')
    return f


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "flask.svg"
    svg = build().svg()
    renum = lambda m: m.group(1) + " ".join(str(ORDER[int(k)]) for k in m.group(2).split() if int(k) in ORDER) + '"'
    svg = re.sub(r'(data-steps=")([\d ]+)"', renum, svg)
    svg = re.sub(r'(data-road=")(\d+)"', renum, svg)
    Path(out).write_text(svg)
    print("wrote", out)
