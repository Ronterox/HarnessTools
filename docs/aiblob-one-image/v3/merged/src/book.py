"""Book kit: one static 1920x1200 figure per app, read like a page.

Grammar (same for every app; see ../KEY.md):
  page read in lines, left to right, top to bottom: the run, in order
  line 1  numbered strip of stripped real captures (what people see), actor above
  membrane   soft skin = the app's own code; blobs inside, area ~ lines of code
  tendril    a blob makes that capture (colour of the blob)
  octagon    a rule, sitting on the tendril where it bites; its refusal capture beside it
  band       one quiet row of foreign things, plain shapes, joined only where code hands off
  bottom     one card per break: lanes (one per way in), burst where it fails, tick / cross at the end
Hard constraint: nothing overlaps and no line crosses another. check() proves it on the geometry drawn.
"""
import base64
import io
import json
import math
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from shapely.geometry import LineString, Point, Polygon, box as sbox
from shapely.ops import unary_union

W, H = 1920, 1200
EMOJI_FONT = "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf"
SANS = "/usr/share/fonts/opentype/urw-base35/URWGothic-Demi.otf"
MONO = str(Path.home() / ".local/share/fonts/JetBrainsMono[wght].ttf")
HERE = Path(__file__).resolve().parent

P = dict(bg="#091015", bg2="#0c151b", skin="#5fe3cf", cyto="#0e262c", ink="#eaf2ef", dim="#8da2a8",
         lit="#ffe7a3", rule="#ffc53d", brk="#ff3b5c", ok="#3ddc84", ext="#9aa8ba", extfill="#131b24",
         band="#0d141b", paper="#e4e7eb", term="#0b0e13")


# ------------------------------------------------------------------ geometry helpers
def smooth(pts, closed=True, t=0.5):
    n = len(pts)
    d = f"M{pts[0][0]:.1f},{pts[0][1]:.1f}"
    rng = range(n) if closed else range(n - 1)
    for i in rng:
        p0 = pts[(i - 1) % n] if (closed or i > 0) else pts[0]
        p1, p2 = pts[i], pts[(i + 1) % n]
        p3 = pts[(i + 2) % n] if (closed or i + 2 < n) else pts[-1]
        c1 = (p1[0] + (p2[0] - p0[0]) * t / 3, p1[1] + (p2[1] - p0[1]) * t / 3)
        c2 = (p2[0] - (p3[0] - p1[0]) * t / 3, p2[1] - (p3[1] - p1[1]) * t / 3)
        d += f" C{c1[0]:.1f},{c1[1]:.1f} {c2[0]:.1f},{c2[1]:.1f} {p2[0]:.1f},{p2[1]:.1f}"
    return d + (" Z" if closed else "")


def sample(pts, closed=False, t=0.5, k=14):
    """Points along the same Catmull-Rom curve smooth() draws."""
    n = len(pts)
    out = []
    rng = range(n) if closed else range(n - 1)
    for i in rng:
        p0 = pts[(i - 1) % n] if (closed or i > 0) else pts[0]
        p1, p2 = pts[i], pts[(i + 1) % n]
        p3 = pts[(i + 2) % n] if (closed or i + 2 < n) else pts[-1]
        c1 = (p1[0] + (p2[0] - p0[0]) * t / 3, p1[1] + (p2[1] - p0[1]) * t / 3)
        c2 = (p2[0] - (p3[0] - p1[0]) * t / 3, p2[1] - (p3[1] - p1[1]) * t / 3)
        for j in range(k):
            s = j / k
            u = 1 - s
            out.append((u ** 3 * p1[0] + 3 * u * u * s * c1[0] + 3 * u * s * s * c2[0] + s ** 3 * p2[0],
                        u ** 3 * p1[1] + 3 * u * u * s * c1[1] + 3 * u * s * s * c2[1] + s ** 3 * p2[1]))
    if not closed:
        out.append(pts[-1])
    return out


def lighten(c, f):
    r, g, b = (int(c[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % tuple(round(v + (255 - v) * f) for v in (r, g, b))


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def b64png(img):
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


_fonts = {}


def font(kind, size):
    key = (kind, size)
    if key not in _fonts:
        f = ImageFont.truetype(SANS if kind == "sans" else MONO, size)
        if kind == "mono":
            try:
                f.set_variation_by_axes([500])
            except Exception:
                pass
        _fonts[key] = f
    return _fonts[key]


class Item:
    def __init__(self, iid, geom, kind, touch=(), width=0):
        self.id, self.geom, self.kind, self.touch, self.width = iid, geom, kind, set(touch), width


class Blob:
    def __init__(self, iid, cx, cy, r, color):
        self.id, self.cx, self.cy, self.r, self.color = iid, cx, cy, r, color

    def at(self, deg, f=1.0):
        a = math.radians(deg)
        return (self.cx + self.r * f * math.cos(a), self.cy - self.r * f * math.sin(a))


class Box:
    def __init__(self, iid, x, y, w, h):
        self.id, self.x, self.y, self.w, self.h = iid, x, y, w, h

    def side(self, s, t=0.5):
        return {"bottom": (self.x + self.w * t, self.y + self.h), "top": (self.x + self.w * t, self.y),
                "left": (self.x, self.y + self.h * t), "right": (self.x + self.w, self.y + self.h * t)}[s]


# ------------------------------------------------------------------ the figure
class Fig:
    def __init__(self, title):
        self.title = title
        self.defs, self.items, self.chars = [], [], {"sans": set(title), "mono": set()}
        self.L = {k: [] for k in ("bg", "skin", "line", "blob", "frame", "pic", "mark", "text")}
        self._emoji, self.n = {}, 0
        self.text(36, 62, title, 46, cls="title", iid="title", fill=P["ink"])

    def uid(self, p):
        self.n += 1
        return f"{p}{self.n}"

    def add(self, layer, s):
        self.L[layer].append(s)

    def reg(self, iid, geom, kind, touch=(), width=0):
        self.items.append(Item(iid, geom, kind, touch, width))

    # ---------------- text: every call is one label for the lint
    def text(self, x, y, s, size, cls="name", anchor="start", fill=None, iid=None, layer="text", halo=True):
        kind = "mono" if cls == "lit" else "sans"
        self.chars[kind] |= set(s)
        f = font(kind, size)
        x0, y0, x1, y1 = f.getbbox(s)
        w = f.getlength(s)
        ax = {"start": 0, "middle": w / 2, "end": w}[anchor]
        bx = (x - ax, y - size * 0.80, w, size * 1.02)
        fill = fill or (P["lit"] if cls == "lit" else P["ink"])
        h = (f' style="paint-order:stroke" stroke="{P["bg"]}" stroke-width="5" stroke-linejoin="round"' if halo else "")
        self.add(layer, f'<text x="{x:.1f}" y="{y:.1f}" class="{cls}" font-size="{size}" fill="{fill}" '
                        f'text-anchor="{anchor}"{h}>{esc(s)}</text>')
        self.reg(iid or self.uid("t"), sbox(bx[0], bx[1], bx[0] + bx[2], bx[1] + bx[3]), "text")
        return Box(iid, *bx)

    def name(self, x, y, s, size=24, **k):
        return self.text(x, y, s, size, cls="name", **k)

    def lit(self, x, y, s, size=20, **k):
        return self.text(x, y, s, size, cls="lit", **k)

    def chip(self, x, y, s, size=20, iid=None, color=None):
        """A literal as typed, in a dark chip. x,y = left, baseline."""
        f = font("mono", size)
        w = f.getlength(s)
        iid = iid or self.uid("chip")
        self.add("frame", f'<rect x="{x - 9:.1f}" y="{y - size * 0.95:.1f}" width="{w + 18:.1f}" height="{size * 1.38:.1f}" rx="7" '
                          f'fill="#121a20" stroke="{color or "#56656f"}" stroke-width="1.5"/>')
        self.text(x, y, s, size, cls="lit", iid=iid + "_t", halo=False)
        self.reg(iid, sbox(x - 9, y - size * 0.95, x + w + 9, y + size * 0.43), "box", touch=(iid + "_t",))
        # the text box sits inside its chip: let them touch
        self.items[-2].touch.add(iid)
        return Box(iid, x - 9, y - size * 0.95, w + 18, size * 1.38)

    # ---------------- pictograms (images, not labels)
    def emoji(self, ch, cx, cy, size, iid=None, layer="mark", reg=True, opacity=1):
        if ch not in self._emoji:
            f = ImageFont.truetype(EMOJI_FONT, 109)
            im = Image.new("RGBA", (160, 136), (0, 0, 0, 0))
            ImageDraw.Draw(im).text((8, 4), ch, font=f, embedded_color=True)
            im = im.crop(im.getbbox())
            sid = self.uid("e")
            self.defs.append(f'<image id="{sid}" width="{im.width}" height="{im.height}" href="{b64png(im)}"/>')
            self._emoji[ch] = (sid, im.width, im.height)
        sid, w, h = self._emoji[ch]
        k = size / max(w, h)
        self.add(layer, f'<use href="#{sid}" transform="translate({cx - w * k / 2:.1f},{cy - h * k / 2:.1f}) scale({k:.4f})" opacity="{opacity}"/>')
        if reg:
            self.reg(iid or self.uid("em"), sbox(cx - w * k / 2, cy - h * k / 2, cx + w * k / 2, cy + h * k / 2), "box")
        return Box(iid, cx - w * k / 2, cy - h * k / 2, w * k, h * k)

    # ---------------- own code
    def membrane(self, pts):
        d = smooth(pts)
        self.add("skin", f'<path d="{d}" fill="url(#cyto)" stroke="{P["skin"]}" stroke-width="10" stroke-opacity=".12"/>'
                         f'<path d="{d}" fill="none" stroke="{P["skin"]}" stroke-width="2.5" opacity=".85" filter="url(#glow)"/>')
        ring = LineString(sample(pts, closed=True) + [sample(pts, closed=True)[0]])
        self.reg("membrane", ring, "skin")
        self.membrane_poly = Polygon(sample(pts, closed=True))

    def blob(self, iid, cx, cy, lines, color, seed, K=36.0, hollow=False, icon=None, n=10, wob=0.11, squash=1.0):
        r = math.sqrt(K * lines / math.pi)
        rnd = random.Random(seed)
        ph = rnd.random() * 6.28
        pts = []
        for i in range(n):
            a = ph + 2 * math.pi * i / n
            rr = r * (1 + rnd.uniform(-wob, wob))
            pts.append((cx + rr * math.cos(a) * squash, cy + rr * math.sin(a) / squash))
        d = smooth(pts)
        gid = self.uid("g")
        self.defs.append(f'<radialGradient id="{gid}" cx="36%" cy="30%" r="80%"><stop offset="0" stop-color="{lighten(color, .38)}"/>'
                         f'<stop offset="1" stop-color="{color}"/></radialGradient>')
        if hollow:
            self.add("blob", f'<path d="{d}" fill="{color}" fill-opacity=".10" stroke="{color}" stroke-width="3" stroke-dasharray="10 7"/>')
        else:
            self.add("blob", f'<path d="{d}" fill="url(#{gid})" stroke="{lighten(color, .55)}" stroke-width="1.5" filter="url(#shadow)"/>')
        poly = Polygon(sample(pts, closed=True, k=6))
        if hollow:  # a hollow blob is a ring: its name may sit inside it
            self.reg(iid, poly.exterior, "skin")
        else:
            self.reg(iid, poly, "blob")
        if icon:
            self.emoji(icon, cx, cy, min(46, r * 1.05), reg=False)
        return Blob(iid, cx, cy, r, color)

    # ---------------- captures, stripped
    def capture(self, iid, path, x, y, scale, segs, frame="page", url=None, color="#cfd8e3", hl=(), before=False,
                after=False, gap=16, sw=2.5, hlcolor=None, url_size=18):
        """Genuine capture, cropped to the parts that matter. segs = [(cx, cy, cw, ch)] in CSS px of the capture.
        Between parts, and where cut at the top/bottom, a neutral band with three dots stands for what was removed.
        hl = [(seg_index, (x, y, w, h) CSS px of the capture)] outlines the bit that carries the meaning."""
        path = Path(path)
        meta_p = path.with_suffix(".json")
        meta = json.loads(meta_p.read_text()) if meta_p.exists() else {}
        im = Image.open(path).convert("RGB")
        dpr = im.width / meta["w"] if meta.get("w") else 2
        dark = frame == "term"
        bandfill = "#1a222c" if dark else "#d5dae0"
        dotfill = "#7d8896" if dark else "#7d8896"
        bar = 28 if frame == "page" else 0
        pad = 6 if dark else 0
        cw_max = max(s[2] for s in segs) * scale
        cur = y + bar + pad
        placed = []

        def band(yy):
            self.add("pic", f'<rect x="{x + pad:.1f}" y="{yy:.1f}" width="{cw_max:.1f}" height="{gap}" fill="{bandfill}"/>')
            for k in (-1, 0, 1):
                self.add("pic", f'<circle cx="{x + pad + cw_max / 2 + k * 11:.1f}" cy="{yy + gap / 2:.1f}" r="2.6" fill="{dotfill}"/>')

        if before:
            band(cur)
            cur += gap
        for i, (sx, sy, sw_, sh) in enumerate(segs):
            if i:
                band(cur)
                cur += gap
            crop = im.crop((round(sx * dpr), round(sy * dpr), round((sx + sw_) * dpr), round((sy + sh) * dpr)))
            w, h = sw_ * scale, sh * scale
            if crop.width > w * 2.2:
                crop = crop.resize((round(w * 2), round(h * 2)), Image.LANCZOS)
            self.add("pic", f'<image x="{x + pad:.1f}" y="{cur:.1f}" width="{w:.1f}" height="{h:.1f}" href="{b64png(crop)}" preserveAspectRatio="none"/>')
            placed.append((cur, sx, sy))
            cur += h
        if after:
            band(cur)
            cur += gap
        total_h = cur - y + pad
        fw = cw_max + 2 * pad
        if frame in ("page", "bare"):
            self.add("frame", f'<rect x="{x - 3:.1f}" y="{y - (0 if bar else 3):.1f}" width="{fw + 6:.1f}" height="{total_h + (3 if bar else 6):.1f}" rx="{9 if bar else 5}" fill="#243040" '
                              f'stroke="{color}" stroke-width="{sw}" filter="url(#shadow)"/>')
        if frame == "page":
            if url:
                self.add("frame", f'<rect x="{x + 3:.1f}" y="{y + 4:.1f}" width="{fw - 6:.1f}" height="{bar - 8}" rx="9" fill="#101820"/>')
                ub = self.text(x + 11, y + bar - 8.5, url, url_size, cls="lit", iid=iid + "_url", halo=False)
                assert ub.x + ub.w <= x + fw - 2, f"url too long for its card: {url}"
                self.items[-1].touch.add(iid)
        if frame == "term":
            self.add("frame", f'<rect x="{x:.1f}" y="{y:.1f}" width="{fw:.1f}" height="{total_h:.1f}" rx="8" fill="{P["term"]}" '
                              f'stroke="{color}" stroke-width="{sw}" filter="url(#shadow)"/>')
        hc = hlcolor or P["lit"]
        for si, (hx, hy, hw, hh) in hl:
            py, sx, sy = placed[si]
            rx, ry = x + pad + (hx - sx) * scale, py + (hy - sy) * scale
            self.add("mark", f'<rect x="{rx - 3:.1f}" y="{ry - 3:.1f}" width="{hw * scale + 6:.1f}" height="{hh * scale + 6:.1f}" rx="5" '
                             f'fill="{hc}" fill-opacity=".14" stroke="{hc}" stroke-width="2.5"/>')
        bx = Box(iid, x - 3, y - (0 if bar or dark else 3), fw + 6, total_h + (3 if bar or dark else 6))
        self.reg(iid, sbox(bx.x, bx.y, bx.x + bx.w, bx.y + bx.h), "box", touch=(iid + "_url",))
        return bx

    # ---------------- lines
    def tendril(self, iid, pts, color, a, b, w0=9, w1=3, opacity=.85, dash=None, layer="line", head=False):
        """Tapered smooth line through waypoints, thick at a (the maker), thin at b."""
        S = sample(pts, closed=False, k=16)
        if dash:
            d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in S)
            self.add(layer, f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{w0}" stroke-dasharray="{dash}" '
                            f'stroke-linecap="round" opacity="{opacity}"/>')
        else:
            Lp, Rp = [], []
            n = len(S) - 1
            for i, (x, y) in enumerate(S):
                j0, j1 = max(0, i - 1), min(n, i + 1)
                dx, dy = S[j1][0] - S[j0][0], S[j1][1] - S[j0][1]
                m = math.hypot(dx, dy) or 1
                w = (w0 + (w1 - w0) * (i / n) ** 0.8) / 2
                Lp.append((x - dy / m * w, y + dx / m * w))
                Rp.append((x + dy / m * w, y - dx / m * w))
            self.add(layer, '<path d="M' + " L".join(f"{x:.1f},{y:.1f}" for x, y in Lp + Rp[::-1]) + f' Z" fill="{color}" opacity="{opacity}"/>')
        if head:
            (x0, y0), (x1, y1) = S[-3], S[-1]
            d = math.hypot(x1 - x0, y1 - y0) or 1
            ux, uy = (x1 - x0) / d, (y1 - y0) / d
            hs = 11
            pa = (x1, y1)
            pb = (x1 - ux * hs - uy * hs * .6, y1 - uy * hs + ux * hs * .6)
            pc = (x1 - ux * hs + uy * hs * .6, y1 - uy * hs - ux * hs * .6)
            self.add(layer, f'<path d="M{pa[0]:.1f},{pa[1]:.1f} L{pb[0]:.1f},{pb[1]:.1f} L{pc[0]:.1f},{pc[1]:.1f} Z" fill="{color}" opacity="{opacity}"/>')
        self.reg(iid, LineString(S), "line", touch=(a, b), width=max(w0, w1))
        return S

    # ---------------- outside
    def band(self, y0, y1):
        self.add("bg", f'<rect x="0" y="{y0}" width="{W}" height="{y1 - y0}" fill="{P["band"]}"/>'
                       f'<line x1="0" y1="{y0}" x2="{W}" y2="{y0}" stroke="#223039" stroke-width="1.5"/>'
                       f'<line x1="0" y1="{y1}" x2="{W}" y2="{y1}" stroke="#223039" stroke-width="1.5"/>')

    def ext(self, iid, cx, cy, r, name=None, label_dy=None, sides=6, size=22, icon=None):
        pts = [(cx + r * math.cos(math.pi / 6 + 2 * math.pi * i / sides), cy + r * math.sin(math.pi / 6 + 2 * math.pi * i / sides)) for i in range(sides)]
        d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts) + " Z"
        self.add("blob", f'<path d="{d}" fill="{P["extfill"]}" stroke="{P["ext"]}" stroke-width="2" stroke-linejoin="round"/>')
        self.reg(iid, Polygon(pts), "blob")
        if icon:
            self.emoji(icon, cx, cy, r * 1.0, reg=False, opacity=.9)
        if name:
            self.name(cx + r + 8, cy + 8, name, size, fill=P["ext"], iid=iid + "_n")
        return Blob(iid, cx, cy, r, P["ext"])

    def cylinder(self, iid, cx, cy, w, h, color="#9aa8ba", fill="#1a2632"):
        ry = w * 0.17
        x0, x1, y0, y1 = cx - w / 2, cx + w / 2, cy - h / 2, cy + h / 2
        self.add("blob", f'<path d="M{x0},{y0} L{x0},{y1} A{w / 2},{ry} 0 0 0 {x1},{y1} L{x1},{y0}" fill="{fill}" stroke="{color}" stroke-width="2"/>'
                         f'<ellipse cx="{cx}" cy="{y0}" rx="{w / 2}" ry="{ry}" fill="#2a3a48" stroke="{color}" stroke-width="2"/>')
        self.reg(iid, sbox(x0, y0 - ry, x1, y1 + ry), "blob")
        return Blob(iid, cx, cy, w / 2, color)

    # ---------------- marks
    def dice(self, iid, cx, cy, n, size=30):
        h = size / 2
        self.add("mark", f'<rect x="{cx - h:.1f}" y="{cy - h:.1f}" width="{size}" height="{size}" rx="{size * .2:.1f}" fill="#f3efe2" stroke="{P["bg"]}" stroke-width="2"/>')
        o = size * 0.27
        spots = {1: [(0, 0)], 2: [(-o, -o), (o, o)], 3: [(-o, -o), (0, 0), (o, o)], 4: [(-o, -o), (o, -o), (-o, o), (o, o)],
                 5: [(-o, -o), (o, -o), (0, 0), (-o, o), (o, o)], 6: [(-o, -o), (o, -o), (-o, 0), (o, 0), (-o, o), (o, o)]}
        if n <= 6:
            sp = spots[n]
        else:  # 7..9: 3x3 grid filled row by row
            g = [(-o, -o), (0, -o), (o, -o), (-o, 0), (0, 0), (o, 0), (-o, o), (0, o), (o, o)]
            sp = g[:n]
        for dx, dy in sp:
            self.add("mark", f'<circle cx="{cx + dx:.1f}" cy="{cy + dy:.1f}" r="{size * .09:.1f}" fill="#0b1015"/>')
        self.reg(iid, sbox(cx - h, cy - h, cx + h, cy + h), "box")

    def chevron(self, iid, cx, cy, s=10, color="#5b6d78"):
        self.add("mark", f'<path d="M{cx - s * .5:.1f},{cy - s:.1f} L{cx + s * .5:.1f},{cy:.1f} L{cx - s * .5:.1f},{cy + s:.1f}" fill="none" '
                         f'stroke="{color}" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"/>')
        self.reg(iid, sbox(cx - s * .6, cy - s - 1, cx + s * .6, cy + s + 1), "box")

    def gate(self, iid, cx, cy, on=(), r=15):
        """Rule mark: amber octagon with a bar, sitting on the line where the rule bites."""
        pts = [(cx + r * math.cos(math.pi / 8 + i * math.pi / 4), cy + r * math.sin(math.pi / 8 + i * math.pi / 4)) for i in range(8)]
        d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts) + " Z"
        self.add("mark", f'<path d="{d}" fill="{P["rule"]}" stroke="{P["bg"]}" stroke-width="2.5"/>'
                         f'<rect x="{cx - r * .55:.1f}" y="{cy - r * .17:.1f}" width="{r * 1.1:.1f}" height="{r * .34:.1f}" rx="1.5" fill="{P["bg"]}"/>')
        self.reg(iid, Polygon(pts), "box", touch=on)
        for t in on:  # the line it sits on may pass through it
            for it in self.items:
                if it.id == t:
                    it.touch.add(iid)

    def burst(self, iid, cx, cy, r=17, on=()):
        pts = []
        for i in range(16):
            rr = r if i % 2 == 0 else r * 0.48
            a = math.pi * i / 8 + 0.2
            pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
        d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts) + " Z"
        self.add("mark", f'<path d="{d}" fill="{P["brk"]}" stroke="#fff" stroke-width="1.5" stroke-linejoin="round"/>')
        self.reg(iid, Polygon(pts), "box", touch=on)
        for t in on:
            for it in self.items:
                if it.id == t:
                    it.touch.add(iid)

    def tick(self, iid, cx, cy, r=13, on=()):
        self.add("mark", f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{P["ok"]}"/>'
                         f'<path d="M{cx - r * .45:.1f},{cy + r * .02:.1f} L{cx - r * .1:.1f},{cy + r * .38:.1f} L{cx + r * .5:.1f},{cy - r * .35:.1f}" '
                         f'fill="none" stroke="#062012" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>')
        self.reg(iid, Point(cx, cy).buffer(r), "box", touch=on)
        for t in on:
            for it in self.items:
                if it.id == t:
                    it.touch.add(iid)

    def cross(self, iid, cx, cy, r=13, on=()):
        self.add("mark", f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{P["brk"]}"/>'
                         f'<path d="M{cx - r * .4:.1f},{cy - r * .4:.1f} L{cx + r * .4:.1f},{cy + r * .4:.1f} M{cx + r * .4:.1f},{cy - r * .4:.1f} '
                         f'L{cx - r * .4:.1f},{cy + r * .4:.1f}" stroke="#fff" stroke-width="3.2" stroke-linecap="round"/>')
        self.reg(iid, Point(cx, cy).buffer(r), "box", touch=on)
        for t in on:
            for it in self.items:
                if it.id == t:
                    it.touch.add(iid)

    def half(self, iid, cx, cy, r=13, on=()):
        """Runs on, but part of what it shows is silently gone: a half-filled amber disc."""
        self.add("mark", f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="#121a22" stroke="#ffb020" stroke-width="3"/>'
                         f'<path d="M{cx},{cy - r + 1.5} A{r - 1.5},{r - 1.5} 0 0 0 {cx},{cy + r - 1.5} Z" fill="#ffb020"/>')
        self.reg(iid, Point(cx, cy).buffer(r), "box", touch=on)
        for t in on:
            for it in self.items:
                if it.id == t:
                    it.touch.add(iid)

    def card(self, iid, x, y, w, h, color=None):
        self.add("bg", f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="#10181f" stroke="{color or P["brk"]}" '
                          f'stroke-width="2" stroke-opacity=".75"/>')
        # a card is a container: its inside is not checked against its content, only its edge
        self.reg(iid, LineString([(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)]), "skin")

    def lane(self, iid, x0, x1, y, color="#7f8e99", a=None, b=None, dash=None):
        da = f' stroke-dasharray="{dash}"' if dash else ""
        self.add("line", f'<line x1="{x0}" y1="{y}" x2="{x1}" y2="{y}" stroke="{color}" stroke-width="4" stroke-linecap="round"{da}/>')
        self.reg(iid, LineString([(x0, y), (x1, y)]), "line", touch=tuple(t for t in (a, b) if t), width=4)

    def keycap(self, iid, cx, cy, key, size=20):
        """A key as pressed: a literal in a cap."""
        f = font("mono", size)
        w = max(34, f.getlength(key) + 20)
        self.add("mark", f'<rect x="{cx - w / 2:.1f}" y="{cy - 18}" width="{w:.1f}" height="36" rx="7" fill="#2a3446" stroke="#aab6c8" stroke-width="2"/>'
                         f'<rect x="{cx - w / 2 + 3:.1f}" y="{cy - 16}" width="{w - 6:.1f}" height="28" rx="5" fill="#3a465c"/>')
        self.text(cx, cy + 6, key, size, cls="lit", anchor="middle", fill="#ffffff", iid=iid + "_t", halo=False)
        self.items[-1].touch.add(iid)
        self.reg(iid, sbox(cx - w / 2, cy - 18, cx + w / 2, cy + 18), "box", touch=(iid + "_t",))
        return Box(iid, cx - w / 2, cy - 18, w, 36)

    def empty_window(self, iid, x, y, w, h, color):
        """A screen that was never captured: its frame, and only the dots that stand for what is missing."""
        self.add("frame", f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="9" fill="#121a22" stroke="{color}" stroke-width="2.5" '
                          f'stroke-dasharray="9 6"/>')
        for k in (-1, 0, 1):
            self.add("frame", f'<circle cx="{x + w / 2 + k * 16:.1f}" cy="{y + h / 2:.1f}" r="4" fill="#5d6b78"/>')
        self.reg(iid, LineString([(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)]), "skin")
        return Box(iid, x, y, w, h)

    def break_card(self, n, x0, y0, w, h, lanes, fails, culprit, evidence=None, ev_at="below", lane_end=None):
        """One break: burst + culprit on top, one lane per way in, burst where it fails, tick or cross at the end."""
        self.card(f"k{n}", x0, y0, w, h)
        self.burst(f"kb{n}", x0 + 32, y0 + 36, 18)
        culprit(x0 + 62, y0 + 36)
        end = lane_end or (w - 62)
        dy = 46 if ev_at == "below" else 58
        for i, ic in enumerate(lanes):
            y = y0 + 90 + i * dy
            self.emoji(ic, x0 + 32, y, 28, iid=f"kl{n}{i}")
            self.lane(f"kL{n}{i}", x0 + 56, x0 + end, y, color="#6f808c", b=f"ke{n}{i}")
            if fails[i] == 2:
                self.burst(f"kx{n}{i}", x0 + 150, y, 15, on=(f"kL{n}{i}",))
                self.half(f"ke{n}{i}", x0 + end + 16, y, 14, on=(f"kL{n}{i}",))
            elif fails[i]:
                self.burst(f"kx{n}{i}", x0 + 150, y, 15, on=(f"kL{n}{i}",))
                self.cross(f"ke{n}{i}", x0 + end + 16, y, 14, on=(f"kL{n}{i}",))
            else:
                self.tick(f"ke{n}{i}", x0 + end + 16, y, 14, on=(f"kL{n}{i}",))
        if evidence:
            if ev_at == "below":
                evidence(x0 + 24, y0 + 214)
            else:
                evidence(x0 + end + 50, y0 + 70)

    # ---------------- checks
    def check(self, verbose=True):
        """Every overlap of two things and every crossing of two lines, on the drawn geometry."""
        bad = []
        its = self.items
        for i in range(len(its)):
            A = its[i]
            for j in range(i + 1, len(its)):
                B = its[j]
                if B.id in A.touch or A.id in B.touch:
                    continue
                ka, kb = A.kind, B.kind
                if ka == "skin" and kb == "skin":
                    continue
                if ka == "line" and kb == "line":
                    if A.geom.intersects(B.geom):
                        # lines that leave the same thing may meet inside it
                        shared = (A.touch & B.touch)
                        ip = A.geom.intersection(B.geom)
                        ok = False
                        for s in shared:
                            g = next((it.geom for it in its if it.id == s), None)
                            if g is not None and g.buffer(6).contains(ip):
                                ok = True
                        if not ok:
                            bad.append(("cross", A.id, B.id))
                    continue
                if "skin" in (ka, kb):
                    other = B if ka == "skin" else A
                    if other.kind == "line":
                        continue  # lines pass through the skin: that is a hand-off
                    if other.geom.buffer(-1).intersects((A if ka == "skin" else B).geom):
                        bad.append(("on-skin", other.id, (A if ka == "skin" else B).id))
                    continue
                if "line" in (ka, kb):
                    L, O = (A, B) if ka == "line" else (B, A)
                    if L.geom.buffer(max(L.width / 2, 1.5)).intersects(O.geom.buffer(-1)):
                        bad.append(("line-over", L.id, O.id))
                    continue
                if A.geom.buffer(-1).intersects(B.geom.buffer(-1)):
                    bad.append(("overlap", A.id, B.id))
        for it in its:
            g = it.geom
            x0, y0, x1, y1 = g.bounds
            if x0 < 0 or y0 < 0 or x1 > W or y1 > H:
                bad.append(("off-canvas", it.id, f"{x0:.0f},{y0:.0f},{x1:.0f},{y1:.0f}"))
        if verbose:
            for b in bad:
                print("  CHECK", *b)
            print(f"check: {len(bad)} problems, {len(its)} items")
        return bad

    # ---------------- output
    def fonts_css(self):
        cache = HERE / "fonts"
        cache.mkdir(exist_ok=True)
        from fontTools import subset
        from fontTools.ttLib import TTFont
        css = []
        for fam, src, kind in (("BkSans", SANS, "sans"), ("BkMono", MONO, "mono")):
            text = "".join(sorted(self.chars[kind] | set(" .")))
            f = TTFont(src)
            if kind == "mono" and "fvar" in f:
                from fontTools.varLib import instancer
                f = instancer.instantiateVariableFont(f, {"wght": 500})
            opts = subset.Options()
            opts.flavor = "woff2"
            opts.layout_features = ["*"]
            sub = subset.Subsetter(opts)
            sub.populate(text=text)
            sub.subset(f)
            buf = io.BytesIO()
            f.flavor = "woff2"
            f.save(buf)
            css.append(f"@font-face{{font-family:'{fam}';src:url(data:font/woff2;base64,{base64.b64encode(buf.getvalue()).decode()}) format('woff2')}}")
        return "".join(css)

    def svg(self):
        out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
               "<style>" + self.fonts_css() +
               "text{font-family:'BkSans',sans-serif}.lit{font-family:'BkMono',monospace}"
               ".title{font-size:46px;letter-spacing:.3px}.name{font-size:24px}</style>",
               "<defs>",
               f'<radialGradient id="cyto" cx="50%" cy="45%" r="70%"><stop offset="0" stop-color="#113038"/><stop offset="1" stop-color="{P["cyto"]}"/></radialGradient>',
               '<filter id="shadow" x="-20%" y="-20%" width="140%" height="150%"><feDropShadow dx="0" dy="4" stdDeviation="6" flood-color="#000" flood-opacity=".55"/></filter>',
               '<filter id="glow" x="-5%" y="-5%" width="110%" height="110%"><feGaussianBlur stdDeviation="3" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>',
               *self.defs, "</defs>",
               f'<rect width="{W}" height="{H}" fill="{P["bg"]}"/>']
        for k in ("bg", "skin", "line", "blob", "frame", "pic", "mark", "text"):
            out += self.L[k]
        out.append("</svg>")
        return "\n".join(out)

    def save(self, path):
        Path(path).write_text(self.svg())
