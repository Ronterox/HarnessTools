"""Figure kit shared by the three images: one grammar.

  strip of genuine previews (top, left to right = order of use, pips count the steps)
  organic blobs = the app's own code, area proportional to lines of code
  tendril       = this blob produces that region of the preview (same colour as the outline on the preview)
  ribbon        = a call, thick at the caller, thin at the callee
  waterline     = below it everything is foreign: grey angular crystals, cylinders for files
  red           = a break: a real captured failure, a red tendril to what causes it
"""
import base64
import io
import json
import math
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1920, 1200
EMOJI_FONT = "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf"
INK = "#e9eef6"
DIM = "#8fa3b8"
RED = "#ff4257"
BG_TOP, BG_BOT = "#0d131f", "#101a2a"
SEA_TOP, SEA_BOT = "#0b2a3a", "#061722"
FOREIGN, FOREIGN_FILL = "#6fa3b9", "#123445"


def b64(img, fmt="PNG"):
    buf = io.BytesIO()
    img.save(buf, fmt, optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


class Fig:
    def __init__(self, title, waterline=930):
        self.defs, self.layers = [], {k: [] for k in ("bg", "back", "ribbon", "blob", "tendril", "pic", "mark", "text")}
        self.title, self.water = title, waterline
        self._emoji = {}
        self.n = 0

    def add(self, layer, s):
        self.layers[layer].append(s)

    def uid(self, p="i"):
        self.n += 1
        return f"{p}{self.n}"

    # ---------- text (every call is one label for the lint) ----------
    def name(self, x, y, s, size=22, fill=INK, anchor="start", cls="name", weight=600, layer="text", halo="#0d131f"):
        self.add(layer, f'<text x="{x:.0f}" y="{y:.0f}" class="{cls}" font-size="{size}" fill="{fill}" '
                        f'text-anchor="{anchor}" font-weight="{weight}" style="paint-order:stroke" stroke="{halo}" stroke-width="5" '
                        f'stroke-linejoin="round">{esc(s)}</text>')

    def lit(self, x, y, s, size=18, fill="#ffd479", anchor="start", layer="text"):
        self.add(layer, f'<text x="{x:.0f}" y="{y:.0f}" class="lit" font-size="{size}" fill="{fill}" '
                        f'text-anchor="{anchor}">{esc(s)}</text>')

    # ---------- pictures ----------
    def emoji(self, ch, x, y, size, layer="mark", opacity=1):
        """Colour pictogram, drawn as an image (not text). x,y = centre."""
        if ch not in self._emoji:
            f = ImageFont.truetype(EMOJI_FONT, 109)
            im = Image.new("RGBA", (136, 128), (0, 0, 0, 0))
            ImageDraw.Draw(im).text((0, 0), ch, font=f, embedded_color=True)
            im = im.crop(im.getbbox())
            sid = self.uid("e")
            self.defs.append(f'<image id="{sid}" width="{im.width}" height="{im.height}" href="{b64(im)}"/>')
            self._emoji[ch] = (sid, im.width, im.height)
        sid, w, h = self._emoji[ch]
        k = size / max(w, h)
        self.add(layer, f'<use href="#{sid}" transform="translate({x - w * k / 2:.1f},{y - h * k / 2:.1f}) scale({k:.4f})" '
                        f'opacity="{opacity}"/>')

    def picture(self, path, x, y, scale, crop=None, layer="pic", radius=0):
        """Embed a genuine capture. crop = (x, y, w, h) in CSS px of the capture. Returns a Pic."""
        meta = json.loads(Path(str(path)[:-4] + ".json").read_text()) if Path(str(path)[:-4] + ".json").exists() else {}
        im = Image.open(path).convert("RGB")
        dpr = im.width / meta["w"] if meta.get("w") else 2
        cx, cy, cw, ch = crop or (0, 0, im.width / dpr, im.height / dpr)
        im = im.crop((round(cx * dpr), round(cy * dpr), round((cx + cw) * dpr), round((cy + ch) * dpr)))
        w, h = cw * scale, ch * scale
        if im.width > w * 2.2:   # never embed more than 2 pixels per canvas pixel
            im = im.resize((round(w * 2), round(h * 2)), Image.LANCZOS)
        cid = self.uid("c")
        if radius:
            self.defs.append(f'<clipPath id="{cid}"><rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{radius}"/></clipPath>')
        clip = f' clip-path="url(#{cid})"' if radius else ""
        self.add(layer, f'<image x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" href="{b64(im)}"{clip} '
                        f'preserveAspectRatio="none"/>')
        return Pic(x, y, w, h, scale, cx, cy, meta.get("regions", {}))

    # ---------- frames ----------
    def browser(self, pic, url=None, pips=0, color="#cfd8e3", sw=1.5):
        """A drawn browser frame around a page capture; the address is a literal."""
        bar = 30
        x, y, w, h = pic.x - 3, pic.y - bar, pic.w + 6, pic.h + bar + 3
        self.add("back", f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="9" fill="#243044" '
                         f'stroke="{color}" stroke-width="{sw}" filter="url(#shadow)"/>')
        for i, c in enumerate(("#ff6b6b", "#ffd166", "#6bdc8b")):
            self.add("back", f'<circle cx="{x + 14 + i * 13:.1f}" cy="{y + bar / 2:.1f}" r="4" fill="{c}"/>')
        if url:
            self.add("back", f'<rect x="{x + 56:.1f}" y="{y + 5:.1f}" width="{w - 64:.1f}" height="{bar - 10}" rx="10" fill="#111a28"/>')
            self.lit(x + 66, y + bar - 9, url, size=16)
        if pips:
            self.pips(x + 7 * pips + 7, y - 15, pips)
        return (x, y, w, h)

    def terminal(self, pic, pips=0, color="#5b6b82", broken=False):
        pad = 5
        x, y, w, h = pic.x - pad, pic.y - pad, pic.w + 2 * pad, pic.h + 2 * pad
        st = RED if broken else color
        sw = 3 if broken else 1.5
        self.add("back", f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="8" fill="#0b0e13" '
                         f'stroke="{st}" stroke-width="{sw}" filter="url(#shadow)"/>')
        if pips:
            self.pips(x + 7 * pips + 7, y - 15, pips)
        return (x, y, w, h)

    def stamp(self, pic, color=RED, sw=3):
        """A small pinned capture (an error answer)."""
        self.add("back", f'<rect x="{pic.x - 3:.1f}" y="{pic.y - 3:.1f}" width="{pic.w + 6:.1f}" height="{pic.h + 6:.1f}" rx="6" '
                         f'fill="#fff" stroke="{color}" stroke-width="{sw}" filter="url(#shadow)"/>')

    def pips(self, cx, cy, n):
        """Step counter: n dots in a pill."""
        w = 14 * n + 14
        self.add("mark", f'<rect x="{cx - w / 2:.1f}" y="{cy - 11:.1f}" width="{w}" height="22" rx="11" fill="#e9eef6"/>')
        for i in range(n):
            self.add("mark", f'<circle cx="{cx - w / 2 + 14 + i * 14:.1f}" cy="{cy:.1f}" r="4.6" fill="#0d131f"/>')

    # ---------- shapes ----------
    def blob(self, cx, cy, lines, color, seed, k=80.0, hollow=False, wobble=0.13, n=11, squash=1.0, layer="blob"):
        """Organic blob whose area is proportional to lines of code. Returns Blob."""
        r = math.sqrt(k * lines / math.pi)
        rnd = random.Random(seed)
        pts = []
        ph = rnd.random() * 6.28
        for i in range(n):
            a = ph + 2 * math.pi * i / n
            rr = r * (1 + rnd.uniform(-wobble, wobble))
            pts.append((cx + rr * math.cos(a) * squash, cy + rr * math.sin(a) / squash))
        d = smooth_closed(pts)
        gid = self.uid("g")
        self.defs.append(f'<radialGradient id="{gid}" cx="38%" cy="30%" r="80%"><stop offset="0" stop-color="{lighten(color, .35)}"/>'
                         f'<stop offset="1" stop-color="{color}"/></radialGradient>')
        if hollow:
            self.add(layer, f'<path d="{d}" fill="{color}" fill-opacity=".10" stroke="{color}" stroke-width="3" stroke-dasharray="9 7"/>')
        else:
            self.add(layer, f'<path d="{d}" fill="url(#{gid})" stroke="{lighten(color, .5)}" stroke-width="1.5" filter="url(#shadow)"/>')
        return Blob(cx, cy, r, color)

    def tendril(self, p0, p1, color, w0=10, w1=2.5, bend=0.5, opacity=.8, layer="tendril", dash=False, vertical=True):
        """Tapered curve from p0 (thick) to p1 (thin)."""
        (x0, y0), (x1, y1) = p0, p1
        if vertical:
            c1, c2 = (x0, y0 + (y1 - y0) * bend), (x1, y1 - (y1 - y0) * bend)
        else:
            c1, c2 = (x0 + (x1 - x0) * bend, y0), (x1 - (x1 - x0) * bend, y1)
        if dash:
            self.add(layer, f'<path d="M{x0:.1f},{y0:.1f} C{c1[0]:.1f},{c1[1]:.1f} {c2[0]:.1f},{c2[1]:.1f} {x1:.1f},{y1:.1f}" '
                            f'fill="none" stroke="{color}" stroke-width="{(w0 + w1) / 2:.1f}" stroke-dasharray="{dash}" '
                            f'stroke-linecap="round" opacity="{opacity}"/>')
            return
        L, R = [], []
        N = 28
        for i in range(N + 1):
            t = i / N
            x, y = bez(p0, c1, c2, p1, t)
            dx, dy = bezd(p0, c1, c2, p1, t)
            m = math.hypot(dx, dy) or 1
            w = (w0 + (w1 - w0) * t ** 0.8) / 2
            L.append((x - dy / m * w, y + dx / m * w))
            R.append((x + dy / m * w, y - dx / m * w))
        pts = L + R[::-1]
        self.add(layer, '<path d="M' + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts) + f' Z" fill="{color}" opacity="{opacity}"/>')

    def vine(self, pts, color, w0=10, w1=2.5, opacity=.8, layer="tendril", dash=None, tension=0.5):
        """Tapered smooth curve through waypoints (thick at the first)."""
        P = [pts[0]] + list(pts) + [pts[-1]]
        samples = []
        for i in range(1, len(P) - 2):
            p0, p1, p2, p3 = P[i - 1], P[i], P[i + 1], P[i + 2]
            c1 = (p1[0] + (p2[0] - p0[0]) * tension / 3, p1[1] + (p2[1] - p0[1]) * tension / 3)
            c2 = (p2[0] - (p3[0] - p1[0]) * tension / 3, p2[1] - (p3[1] - p1[1]) * tension / 3)
            for j in range(16):
                t = j / 16
                samples.append((bez(p1, c1, c2, p2, t), bezd(p1, c1, c2, p2, t)))
        samples.append((pts[-1], samples[-1][1]))
        if dash:
            d = "M" + " L".join(f"{x:.1f},{y:.1f}" for (x, y), _ in samples)
            self.add(layer, f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{w0}" stroke-dasharray="{dash}" '
                            f'stroke-linecap="round" stroke-linejoin="round" opacity="{opacity}"/>')
            return
        L, R = [], []
        n = len(samples) - 1
        for i, ((x, y), (dx, dy)) in enumerate(samples):
            m = math.hypot(dx, dy) or 1
            w = (w0 + (w1 - w0) * (i / n) ** 0.8) / 2
            L.append((x - dy / m * w, y + dx / m * w))
            R.append((x + dy / m * w, y - dx / m * w))
        self.add(layer, '<path d="M' + " L".join(f"{x:.1f},{y:.1f}" for x, y in L + R[::-1]) + f' Z" fill="{color}" opacity="{opacity}"/>')
        x, y = pts[-1]
        self.add(layer, f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{max(w1, 3.5) + 1.5:.1f}" fill="{color}"/>')

    def region(self, pic, key_or_box, color, pad=3, sw=2.5, layer="mark"):
        """Outline a region of a capture in the colour of the blob that makes it. Returns its canvas box."""
        x, y, w, h = pic.box(key_or_box)
        self.add(layer, f'<rect x="{x - pad:.1f}" y="{y - pad:.1f}" width="{w + 2 * pad:.1f}" height="{h + 2 * pad:.1f}" rx="5" '
                        f'fill="{color}" fill-opacity=".10" stroke="{color}" stroke-width="{sw}"/>')
        return (x - pad, y - pad, w + 2 * pad, h + 2 * pad)

    def crystal(self, cx, cy, r, seed=0, sides=6, layer="blob", squash=1.0):
        """A foreign thing: angular, grey, hatched."""
        rnd = random.Random(seed)
        ph = rnd.random()
        pts = [(cx + r * (1 + rnd.uniform(-.08, .08)) * math.cos(ph + 2 * math.pi * i / sides) * squash,
                cy + r * (1 + rnd.uniform(-.08, .08)) * math.sin(ph + 2 * math.pi * i / sides) / squash) for i in range(sides)]
        d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts) + " Z"
        self.add(layer, f'<path d="{d}" fill="url(#hatch)" stroke="{FOREIGN}" stroke-width="2" stroke-linejoin="miter"/>')
        return Blob(cx, cy, r, FOREIGN)

    def cylinder(self, cx, cy, w, h, layer="blob", color=FOREIGN, fill="url(#hatch)", top="#1a4558"):
        ry = w * 0.16
        x0, x1, y0, y1 = cx - w / 2, cx + w / 2, cy - h / 2, cy + h / 2
        self.add(layer, f'<path d="M{x0},{y0} L{x0},{y1} A{w / 2},{ry} 0 0 0 {x1},{y1} L{x1},{y0}" fill="{fill}" stroke="{color}" stroke-width="2"/>'
                        f'<ellipse cx="{cx}" cy="{y0}" rx="{w / 2}" ry="{ry}" fill="{top}" stroke="{color}" stroke-width="2"/>'
                        f'<path d="M{x0},{cy - h * .1} A{w / 2},{ry} 0 0 0 {x1},{cy - h * .1}" fill="none" stroke="{color}" stroke-width="1.2" opacity=".7"/>')
        return Blob(cx, cy, w / 2, color)

    def crack(self, cx, cy, size=22, layer="mark"):
        """A break mark: a red lightning crack."""
        s = size / 22
        pts = [(-4, -22), (8, -22), (1, -6), (11, -6), (-8, 22), (-2, 2), (-11, 2)]
        d = "M" + " L".join(f"{cx + x * s:.1f},{cy + y * s:.1f}" for x, y in pts) + " Z"
        self.add(layer, f'<path d="{d}" fill="{RED}" stroke="#fff" stroke-width="1.5" stroke-linejoin="round"/>')

    def cross(self, cx, cy, r=11, layer="mark", sw=5):
        self.add(layer, f'<path d="M{cx - r},{cy - r} L{cx + r},{cy + r} M{cx + r},{cy - r} L{cx - r},{cy + r}" stroke="{RED}" '
                        f'stroke-width="{sw}" stroke-linecap="round"/>')


    def keycap(self, cx, cy, key, size=20):
        """A key as pressed: a literal in a cap."""
        w = max(34, 14 + len(key) * size * 0.62)
        self.add("mark", f'<rect x="{cx - w / 2:.1f}" y="{cy - 17}" width="{w:.1f}" height="36" rx="7" fill="#2a3446" stroke="#aab6c8" stroke-width="2"/>'
                         f'<rect x="{cx - w / 2 + 3:.1f}" y="{cy - 15}" width="{w - 6:.1f}" height="28" rx="5" fill="#3a465c"/>')
        self.lit(cx, cy + 7, key, size=size, fill="#ffffff", anchor="middle")

    def shot(self, pic, color="#93a4ba", sw=2, pips=0):
        """Frame of a real screenshot."""
        self.add("back", f'<rect x="{pic.x - 3:.1f}" y="{pic.y - 3:.1f}" width="{pic.w + 6:.1f}" height="{pic.h + 6:.1f}" rx="5" '
                         f'fill="#0b0e13" stroke="{color}" stroke-width="{sw}" filter="url(#shadow)"/>')
        if pips:
            self.pips(pic.x + 7 * pips + 4, pic.y - 18, pips)

    def lens(self, src_pic, box, inset_pic, color="#ffd479"):
        """Mark a region of a screenshot and tie it to its enlarged inset."""
        x, y, w, h = src_pic.box(box)
        self.add("mark", f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" fill="none" stroke="{color}" stroke-width="2"/>')
        self.add("mark", f'<rect x="{inset_pic.x - 3:.1f}" y="{inset_pic.y - 3:.1f}" width="{inset_pic.w + 6:.1f}" height="{inset_pic.h + 6:.1f}" rx="4" fill="none" stroke="{color}" stroke-width="2.5"/>')

    def flow(self, pts, color="#ffd479", w=4.5, layer="mark", head=13):
        """The run path: a bright line with an arrowhead at its end."""
        self.vine(pts, color, w0=w, w1=w, opacity=.95, layer=layer, dash="10 7")
        (x0, y0), (x1, y1) = pts[-2], pts[-1]
        d = math.hypot(x1 - x0, y1 - y0) or 1
        ux, uy = (x1 - x0) / d, (y1 - y0) / d
        a = (x1 + ux * head * .6, y1 + uy * head * .6)
        b = (x1 - ux * head * .6 - uy * head * .6, y1 - uy * head * .6 + ux * head * .6)
        c = (x1 - ux * head * .6 + uy * head * .6, y1 - uy * head * .6 - ux * head * .6)
        self.add(layer, f'<path d="M{a[0]:.1f},{a[1]:.1f} L{b[0]:.1f},{b[1]:.1f} L{c[0]:.1f},{c[1]:.1f} Z" fill="{color}"/>')

    def dice(self, cx, cy, n, size=34, layer="mark"):
        """Step counter as a die face (1..6)."""
        h = size / 2
        self.add(layer, f'<rect x="{cx - h:.1f}" y="{cy - h:.1f}" width="{size}" height="{size}" rx="{size * .2:.1f}" fill="#ffd479" stroke="#0d131f" stroke-width="2"/>')
        o = size * 0.27
        spots = {1: [(0, 0)], 2: [(-o, -o), (o, o)], 3: [(-o, -o), (0, 0), (o, o)], 4: [(-o, -o), (o, -o), (-o, o), (o, o)],
                 5: [(-o, -o), (o, -o), (0, 0), (-o, o), (o, o)], 6: [(-o, -o), (o, -o), (-o, 0), (o, 0), (-o, o), (o, o)]}[n]
        for dx, dy in spots:
            self.add(layer, f'<circle cx="{cx + dx:.1f}" cy="{cy + dy:.1f}" r="{size * .095:.1f}" fill="#0d131f"/>')

    # ---------- output ----------
    def svg(self):
        wl = self.water
        wave = f"M0,{wl}" + "".join(f" q30,-12 60,0 t60,0" for _ in range(17)) + f" L{W},{H} L0,{H} Z"
        out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
               "<style>text{font-family:'URW Gothic','Lato',sans-serif}"
               ".lit{font-family:'JetBrains Mono','DejaVu Sans Mono',monospace;font-weight:500}"
               ".title{font-size:40px;font-weight:700;letter-spacing:.5px}.name{font-size:22px}</style>",
               "<defs>",
               f'<linearGradient id="sky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{BG_TOP}"/><stop offset="1" stop-color="{BG_BOT}"/></linearGradient>',
               f'<linearGradient id="sea" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{SEA_TOP}"/><stop offset="1" stop-color="{SEA_BOT}"/></linearGradient>',
               f'<pattern id="hatch" width="9" height="9" patternUnits="userSpaceOnUse" patternTransform="rotate(40)"><rect width="9" height="9" fill="{FOREIGN_FILL}"/><line x1="0" y1="0" x2="0" y2="9" stroke="{FOREIGN}" stroke-width="1.6" opacity=".55"/></pattern>',
               '<filter id="shadow" x="-20%" y="-20%" width="140%" height="150%"><feDropShadow dx="0" dy="5" stdDeviation="7" flood-color="#000" flood-opacity=".5"/></filter>',
               *self.defs, "</defs>",
               f'<rect width="{W}" height="{H}" fill="url(#sky)"/>',
               f'<path d="{wave}" fill="url(#sea)"/>',
               f'<path d="M0,{wl}' + "".join(" q30,-12 60,0 t60,0" for _ in range(17)) + f'" fill="none" stroke="#7fd4f0" stroke-width="3" opacity=".9"/>',
               f'<path d="M0,{wl + 16}' + "".join(" q30,-10 60,0 t60,0" for _ in range(17)) + '" fill="none" stroke="#7fd4f0" stroke-width="1.5" opacity=".35"/>',
               f'<text x="28" y="50" class="title" fill="{INK}">{esc(self.title)}</text>']
        for k in ("bg", "ribbon", "blob", "tendril", "back", "pic", "mark", "text"):
            out += self.layers[k]
        out.append("</svg>")
        return "\n".join(out)

    def save(self, path):
        Path(path).write_text(self.svg())


class Pic:
    def __init__(self, x, y, w, h, scale, cx, cy, regions):
        self.x, self.y, self.w, self.h, self.s, self.cx, self.cy, self.regions = x, y, w, h, scale, cx, cy, regions

    def box(self, key):
        bx, by, bw, bh = self.regions[key] if isinstance(key, str) else key
        return (self.x + (bx - self.cx) * self.s, self.y + (by - self.cy) * self.s, bw * self.s, bh * self.s)

    def line(self, first, last=None, x0=0, x1=None, lh=22.08, pad=12, cw=9.6, padx=14):
        """Box of terminal lines first..last (0-based), optionally columns x0..x1."""
        last = first if last is None else last
        w = (self.w / self.s) if x1 is None else None
        bx = padx + x0 * cw
        bw = (w - 2 * padx - x0 * cw) if x1 is None else (x1 - x0) * cw
        return (bx, pad + first * lh, bw, (last - first + 1) * lh)

    @property
    def bottom(self):
        return self.y + self.h

    @property
    def mid(self):
        return self.x + self.w / 2


class Blob:
    def __init__(self, cx, cy, r, color):
        self.cx, self.cy, self.r, self.color = cx, cy, r, color

    def at(self, deg, f=0.92):
        a = math.radians(deg)
        return (self.cx + self.r * f * math.cos(a), self.cy - self.r * f * math.sin(a))

    def toward(self, p, f=0.9):
        d = math.hypot(p[0] - self.cx, p[1] - self.cy) or 1
        return (self.cx + (p[0] - self.cx) / d * self.r * f, self.cy + (p[1] - self.cy) / d * self.r * f)


def anchor(box, side="bottom", t=0.5):
    x, y, w, h = box
    return {"bottom": (x + w * t, y + h), "top": (x + w * t, y), "left": (x, y + h * t), "right": (x + w, y + h * t)}[side]


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def lighten(c, f):
    r, g, b = (int(c[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % tuple(round(v + (255 - v) * f) for v in (r, g, b))


def bez(p0, p1, p2, p3, t):
    u = 1 - t
    return (u ** 3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
            u ** 3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t ** 3 * p3[1])


def bezd(p0, p1, p2, p3, t):
    u = 1 - t
    return (3 * u * u * (p1[0] - p0[0]) + 6 * u * t * (p2[0] - p1[0]) + 3 * t * t * (p3[0] - p2[0]),
            3 * u * u * (p1[1] - p0[1]) + 6 * u * t * (p2[1] - p1[1]) + 3 * t * t * (p3[1] - p2[1]))


def smooth_closed(pts, tension=0.5):
    n = len(pts)
    d = f"M{pts[0][0]:.1f},{pts[0][1]:.1f}"
    for i in range(n):
        p0, p1, p2, p3 = pts[(i - 1) % n], pts[i], pts[(i + 1) % n], pts[(i + 2) % n]
        c1 = (p1[0] + (p2[0] - p0[0]) * tension / 3, p1[1] + (p2[1] - p0[1]) * tension / 3)
        c2 = (p2[0] - (p3[0] - p1[0]) * tension / 3, p2[1] - (p3[1] - p1[1]) * tension / 3)
        d += f" C{c1[0]:.1f},{c1[1]:.1f} {c2[0]:.1f},{c2[1]:.1f} {p2[0]:.1f},{p2[1]:.1f}"
    return d + " Z"
