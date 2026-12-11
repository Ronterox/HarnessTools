"""Shared drawing grammar for the ORGANISM figures (one static 1920x1200 SVG per app).

Grammar (same for every app):
  membrane        soft glowing skin      = the app's own code
  organ           soft blob, area ~ lines of code, hue = kind of work
  foreign body    hatched grey crystal   = external thing, attached through the membrane by a strut
  mouth           flared gap in the skin = a way in
  vessel          bright tube + chevrons = one typical run, mouth -> organs -> out
  bone / teeth    ivory hard shapes      = a business rule
  wound           crimson jagged cut     = a break; grey hatched organs = what then stops
Pictograms are emoji rasterised once into <image> symbols (they are figure, not labels).
"""
import base64
import io
import math
import random
from pathlib import Path

W, H = 1920, 1200
EMOJI_FONT = "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf"
FONT_DIR = Path.home() / ".local/share/fonts"

PAL = dict(
    bg="#070c11", bg2="#0d161d", cyto="#0f2b33", cyto2="#0a1c22", skin="#5fe3cf",
    ink="#e9f1ee", dim="#8fa3a8", lit="#ffe9a8", vessel="#fff1c2",
    bone="#fff2d0", wound="#ff2f4f", dead="#59616b",
    ext="#9aa8bb", extfill="#151c26",
)
HUES = dict(  # kind of work -> organ colour
    core="#f3efe2", gate="#f6b73c", page="#6fdc8c", view="#c9e86a", data="#4fd1e8", store="#5b8def",
    err="#ff6b9a", api="#ff8a5c", test="#b594ff", draw="#6fdc8c", read="#f6b73c", think="#4fd1e8",
    serve="#ff8a5c", edit="#c9e86a", live="#ff8a5c", label="#f6b73c",
    stage="#ffe08a", struct="#c9e86a", ctx="#7cc7ff", shared="#6fdc8c",
)


def b64(path):
    return base64.b64encode(Path(path).read_bytes()).decode()


def smooth(points, closed=True, tension=0.5):
    """Catmull-Rom through points -> cubic bezier path string."""
    n = len(points)
    if n < 3:
        return "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in points)
    d = [f"M{points[0][0]:.1f},{points[0][1]:.1f}"]
    rng = range(n) if closed else range(n - 1)
    for i in rng:
        p0 = points[(i - 1) % n] if closed or i > 0 else points[0]
        p1 = points[i]
        p2 = points[(i + 1) % n]
        p3 = points[(i + 2) % n] if closed or i + 2 < n else points[-1]
        c1 = (p1[0] + (p2[0] - p0[0]) * tension / 3 * 2, p1[1] + (p2[1] - p0[1]) * tension / 3 * 2)
        c2 = (p2[0] - (p3[0] - p1[0]) * tension / 3 * 2, p2[1] - (p3[1] - p1[1]) * tension / 3 * 2)
        d.append(f"C{c1[0]:.1f},{c1[1]:.1f} {c2[0]:.1f},{c2[1]:.1f} {p2[0]:.1f},{p2[1]:.1f}")
    if closed:
        d.append("Z")
    return " ".join(d)


def blob_pts(cx, cy, r, seed=0, n=9, jit=0.13, sx=1.0, sy=1.0, rot=0.0):
    rnd = random.Random(seed)
    pts = []
    for i in range(n):
        a = rot + 2 * math.pi * i / n + rnd.uniform(-0.12, 0.12)
        rr = r * (1 + rnd.uniform(-jit, jit))
        pts.append((cx + math.cos(a) * rr * sx, cy + math.sin(a) * rr * sy))
    return pts


def blob(cx, cy, r, **kw):
    return smooth(blob_pts(cx, cy, r, **kw))


def crystal_pts(cx, cy, r, seed=0, n=6, sx=1.0, sy=1.0):
    rnd = random.Random(seed)
    pts = []
    for i in range(n):
        a = 2 * math.pi * i / n + rnd.uniform(-0.25, 0.25)
        rr = r * (1 + rnd.uniform(-0.18, 0.22))
        pts.append((cx + math.cos(a) * rr * sx, cy + math.sin(a) * rr * sy))
    return pts


def poly(pts):
    return "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts) + " Z"


def radius_for(lines, k):
    """Organ radius so that area = k * lines."""
    return math.sqrt(k * lines / math.pi)


class Fig:
    def __init__(self, title, w=W, h=H):
        self.title = title
        self.w, self.h = w, h
        self.defs = []
        self.layers = {k: [] for k in ("bg", "ext", "body", "vessel", "organ", "bone", "wound", "pic", "label")}
        self.emoji = {}
        self.images = {}

    # ---------------------------------------------------------------- assets
    def use_emoji(self, ch):
        if ch not in self.emoji:
            from PIL import Image, ImageDraw, ImageFont
            font = ImageFont.truetype(EMOJI_FONT, 109)
            im = Image.new("RGBA", (160, 140), (0, 0, 0, 0))
            ImageDraw.Draw(im).text((12, 6), ch, font=font, embedded_color=True)
            box = im.getbbox()
            im = im.crop(box)
            side = max(im.size)
            sq = Image.new("RGBA", (side, side), (0, 0, 0, 0))
            sq.paste(im, ((side - im.size[0]) // 2, (side - im.size[1]) // 2))
            buf = io.BytesIO()
            sq.save(buf, "PNG", optimize=True)
            eid = f"e{len(self.emoji)}"
            self.emoji[ch] = eid
            self.defs.append(f'<image id="{eid}" width="100" height="100" href="data:image/png;base64,'
                             f'{base64.b64encode(buf.getvalue()).decode()}"/>')
        return self.emoji[ch]

    def pic(self, ch, cx, cy, size=48, layer="pic", opacity=1.0, grey=False, rot=0):
        eid = self.use_emoji(ch)
        s = size / 100
        f = ' filter="url(#grey)"' if grey else ""
        r = f" rotate({rot})" if rot else ""
        self.layers[layer].append(
            f'<use href="#{eid}" transform="translate({cx - size / 2:.1f},{cy - size / 2:.1f}){r} scale({s:.3f})" '
            f'opacity="{opacity}"{f}/>')

    def thumb(self, path, x, y, w, h=None, rot=0, layer="pic", frame=PAL["ink"], grey=False, crop=None):
        """Embed a genuine screenshot as a small thumbnail. crop=(l,t,r,b) fractions of the source."""
        from PIL import Image
        im = Image.open(path).convert("RGB")
        if crop:
            l, t, r, b = crop
            im = im.crop((int(im.width * l), int(im.height * t), int(im.width * r), int(im.height * b)))
        if h is None:
            h = w * im.height / im.width
        elif abs(im.width / im.height - w / h) > .01:
            if im.width / im.height > w / h:
                im = im.crop((0, 0, int(im.height * w / h), im.height))
            else:
                im = im.crop((0, 0, im.width, int(im.width * h / w)))
        maxw = int(w * 2)
        if im.width > maxw:
            im = im.resize((maxw, int(im.height * maxw / im.width)), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "PNG", optimize=True)
        iid = f"t{len(self.images)}"
        self.images[iid] = 1
        f = ' filter="url(#grey)"' if grey else ""
        self.layers[layer].append(
            f'<g transform="rotate({rot} {x + w / 2:.0f} {y + h / 2:.0f})">'
            f'<rect x="{x - 3}" y="{y - 3}" width="{w + 6}" height="{h + 6}" rx="9" fill="#05090c" opacity=".7"/>'
            f'<clipPath id="c{iid}"><rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6"/></clipPath>'
            f'<image x="{x}" y="{y}" width="{w}" height="{h:.1f}" preserveAspectRatio="xMidYMin slice" clip-path="url(#c{iid})"{f} '
            f'href="data:image/png;base64,{base64.b64encode(buf.getvalue()).decode()}"/>'
            f'<rect x="{x}" y="{y}" width="{w}" height="{h:.1f}" rx="6" fill="none" stroke="{frame}" stroke-width="2.5"/></g>')
        return x, y, w, h

    # ---------------------------------------------------------------- text (every call = one lint label)
    def name(self, s, x, y, size=22, fill=PAL["ink"], anchor="middle", cls="nm", weight=600, rot=0, layer="label", halo=True):
        esc = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        t = f' transform="rotate({rot} {x} {y})"' if rot else ""
        h = ' class_halo="1"' if False else ""
        st = f'paint-order="stroke" stroke="{PAL["bg"]}" stroke-width="{5 if halo else 0}" stroke-linejoin="round"'
        self.layers[layer].append(
            f'<text class="{cls}" x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{fill}" '
            f'text-anchor="{anchor}" {st}{t}>{esc}</text>')

    def lit(self, s, x, y, size=20, fill=PAL["lit"], anchor="middle", rot=0, chip=True, layer="label"):
        """A literal exactly as typed or pressed: mono, on a dark chip."""
        esc = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        wpx = len(s) * size * 0.6 + 18
        x0 = x - wpx / 2 if anchor == "middle" else (x - 9 if anchor == "start" else x - wpx + 9)
        t = f' transform="rotate({rot} {x} {y})"' if rot else ""
        g = [f"<g{t}>"]
        if chip:
            g.append(f'<rect x="{x0:.1f}" y="{y - size * 1.02:.1f}" width="{wpx:.1f}" height="{size * 1.5:.1f}" rx="{size * 0.42:.1f}" '
                     f'fill="#05090c" fill-opacity=".86" stroke="{fill}" stroke-opacity=".55" stroke-width="1.3"/>')
        g.append(f'<text class="lit" x="{x}" y="{y}" font-size="{size}" fill="{fill}" text-anchor="{anchor}">{esc}</text></g>')
        self.layers[layer].append("".join(g))

    # ---------------------------------------------------------------- body
    def membrane(self, pts, mouths=()):
        d = smooth(pts)
        self.layers["body"].append(
            f'<path d="{d}" fill="url(#cyto)" stroke="none"/>'
            f'<path d="{d}" fill="url(#grain)" opacity=".5"/>'
            f'<path d="{d}" fill="none" stroke="{PAL["skin"]}" stroke-width="16" opacity=".16" filter="url(#soft)"/>'
            f'<path d="{d}" fill="none" stroke="{PAL["skin"]}" stroke-width="5" stroke-linejoin="round"/>'
            f'<path d="{d}" fill="none" stroke="{PAL["skin"]}" stroke-width="1.5" opacity=".5" transform="translate(0,0)" stroke-dasharray="2 9" />')
        self.membrane_d = d

    def mouth(self, x, y, ang=180, gap=74, depth=20, flare=9):
        """A flared opening in the membrane at (x,y), facing direction ang (degrees, 180 = facing left)."""
        a = math.radians(ang)
        ux, uy = math.cos(a), math.sin(a)          # outward
        px, py = -uy, ux                            # along the membrane
        g = gap / 2
        P = lambda du, dp: (x + ux * du + px * dp, y + uy * du + py * dp)
        ain, bin_ = P(-4, g), P(-4, -g)
        a2, b2 = P(depth, g + flare), P(depth, -g - flare)
        am, bm = P(depth * .35, g), P(depth * .35, -g)
        self.layers["body"].append(
            f'<path d="M{ain[0]:.0f},{ain[1]:.0f} Q{am[0]:.0f},{am[1]:.0f} {a2[0]:.0f},{a2[1]:.0f} L{b2[0]:.0f},{b2[1]:.0f} '
            f'Q{bm[0]:.0f},{bm[1]:.0f} {bin_[0]:.0f},{bin_[1]:.0f} Z" fill="{PAL["cyto2"]}"/>')
        for i0, m, o in ((ain, am, a2), (bin_, bm, b2)):
            self.layers["body"].append(
                f'<path d="M{i0[0]:.0f},{i0[1]:.0f} Q{m[0]:.0f},{m[1]:.0f} {o[0]:.0f},{o[1]:.0f}" fill="none" stroke="{PAL["skin"]}" '
                f'stroke-width="7" stroke-linecap="round"/>')

    def organ(self, cx, cy, lines, kind, k=150, seed=1, sx=1.0, sy=1.0, dead=False, ring=False, spiky=False, n=9, r=None):
        r = r or radius_for(lines, k)
        col = HUES[kind]
        if spiky:
            pts = []
            rnd = random.Random(seed)
            m = 14
            for i in range(m):
                a = 2 * math.pi * i / m
                rr = r * (1.18 if i % 2 == 0 else 0.8) * (1 + rnd.uniform(-.06, .06))
                pts.append((cx + math.cos(a) * rr * sx, cy + math.sin(a) * rr * sy))
            d = smooth(pts, tension=0.25)
        else:
            d = blob(cx, cy, r, seed=seed, sx=sx, sy=sy, n=n)
        if dead:
            self.layers["organ"].append(
                f'<path d="{d}" fill="#20262d" stroke="{PAL["dead"]}" stroke-width="3" stroke-dasharray="7 6"/>'
                f'<path d="{d}" fill="url(#deadhatch)" opacity=".8"/>')
        else:
            self.layers["organ"].append(
                f'<path d="{d}" fill="{col}" opacity=".18" filter="url(#soft)" transform="translate(0,0)"/>'
                f'<path d="{d}" fill="{col}" fill-opacity=".30" stroke="{col}" stroke-width="3.5"/>'
                f'<path d="{blob(cx - r * .18 * sx, cy - r * .2 * sy, r * .5, seed=seed + 7, sx=sx, sy=sy)}" fill="{col}" opacity=".16"/>')
            if ring:
                self.layers["organ"].append(
                    f'<path d="{blob(cx, cy, r * 1.28, seed=seed + 3, sx=sx, sy=sy, jit=.05)}" fill="none" stroke="{col}" '
                    f'stroke-width="1.6" stroke-dasharray="3 7" opacity=".8"/>')
        return r

    def dead_patch(self, cx, cy, r, seed=5, sx=1.0, sy=1.0):
        """A drained, grey, hatched lobe on top of an organ: this part stops working."""
        d = blob(cx, cy, r, seed=seed, sx=sx, sy=sy, jit=.1)
        self.layers["wound"].append(
            f'<path d="{d}" fill="#1b2026" fill-opacity=".93" stroke="{PAL["dead"]}" stroke-width="2.5" stroke-dasharray="6 5"/>'
            f'<path d="{d}" fill="url(#deadhatch)"/>')

    def foreign(self, cx, cy, r, seed=0, n=6, sx=1.0, sy=1.0, attach=None, pts=None):
        pts = pts or crystal_pts(cx, cy, r, seed=seed, n=n, sx=sx, sy=sy)
        d = poly(pts)
        if attach:
            ax, ay = attach
            self.layers["ext"].append(
                f'<path d="M{cx:.0f},{cy:.0f} L{ax:.0f},{ay:.0f}" stroke="{PAL["ext"]}" stroke-width="9" stroke-linecap="butt" '
                f'stroke-dasharray="3 5" opacity=".9"/>')
            self.layers["bone"].append(
                f'<rect x="{ax - 9:.0f}" y="{ay - 9:.0f}" width="18" height="18" fill="{PAL["extfill"]}" stroke="{PAL["ext"]}" '
                f'stroke-width="3" transform="rotate(45 {ax:.0f} {ay:.0f})"/>')
        self.layers["ext"].append(
            f'<path d="{d}" fill="{PAL["extfill"]}" stroke="{PAL["ext"]}" stroke-width="3" stroke-linejoin="miter"/>'
            f'<path d="{d}" fill="url(#exthatch)"/>')

    def vessel(self, pts, width=13, color=PAL["vessel"], chevrons=True, closed=False, opacity=1.0, step=64, dash=None, glow=True,
               layer="vessel", tension=0.5):
        d = smooth(pts, closed=closed, tension=tension)
        da = f' stroke-dasharray="{dash}"' if dash else ""
        out = []
        if glow:
            out.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width + 12}" opacity=".13" filter="url(#soft)" stroke-linecap="round"/>')
        out.append(f'<path d="{d}" fill="none" stroke="#05090c" stroke-width="{width + 5}" stroke-linecap="round" opacity=".85"/>')
        out.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linecap="round" opacity="{opacity}"{da}/>')
        self.layers[layer].append("".join(out))
        if chevrons:
            self._chevrons(pts, width, step, layer, tension)

    def _chevrons(self, pts, width, step, layer, tension):
        # sample the catmull-rom spline, drop a dark chevron every `step` px
        samp = []
        n = len(pts)
        for i in range(n - 1):
            p0 = pts[i - 1] if i > 0 else pts[0]
            p1, p2 = pts[i], pts[i + 1]
            p3 = pts[i + 2] if i + 2 < n else pts[-1]
            c1 = (p1[0] + (p2[0] - p0[0]) * tension / 3 * 2, p1[1] + (p2[1] - p0[1]) * tension / 3 * 2)
            c2 = (p2[0] - (p3[0] - p1[0]) * tension / 3 * 2, p2[1] - (p3[1] - p1[1]) * tension / 3 * 2)
            for j in range(24):
                t = j / 24
                mt = 1 - t
                x = mt ** 3 * p1[0] + 3 * mt * mt * t * c1[0] + 3 * mt * t * t * c2[0] + t ** 3 * p2[0]
                y = mt ** 3 * p1[1] + 3 * mt * mt * t * c1[1] + 3 * mt * t * t * c2[1] + t ** 3 * p2[1]
                samp.append((x, y))
        samp.append(pts[-1])
        acc = step * 0.55
        for (x0, y0), (x1, y1) in zip(samp, samp[1:]):
            seg = math.hypot(x1 - x0, y1 - y0)
            acc += seg
            if acc >= step:
                acc = 0
                ang = math.degrees(math.atan2(y1 - y0, x1 - x0))
                s = width * 0.62
                self.layers[layer].append(
                    f'<path d="M{-s:.1f},{-s:.1f} L{s * .7:.1f},0 L{-s:.1f},{s:.1f}" fill="none" stroke="#05090c" stroke-width="{max(2.6, width * .3):.1f}" '
                    f'stroke-linecap="round" stroke-linejoin="round" transform="translate({x1:.1f},{y1:.1f}) rotate({ang:.1f})"/>')

    def arrowhead(self, x, y, ang, size=20, color=PAL["vessel"], layer="vessel"):
        self.layers[layer].append(
            f'<path d="M{-size},{-size * .62} L{size * .55},0 L{-size},{size * .62} Z" fill="{color}" stroke="#05090c" stroke-width="2" '
            f'transform="translate({x},{y}) rotate({ang})"/>')

    # ---------------------------------------------------------------- hard parts and wounds
    def teeth(self, x, y, n=5, w=17, h=30, ang=0, bad_last=True, gap=4, layer="bone", crosses=False):
        """A row of n teeth; the last one is the fatal one. crosses: a crimson X over each tooth (one failed try each)."""
        out = [f'<g transform="translate({x},{y}) rotate({ang})">']
        tot = n * (w + gap)
        out.append(f'<rect x="{-6}" y="{-9}" width="{tot + 8}" height="11" rx="5" fill="{PAL["bone"]}"/>')
        for i in range(n):
            x0 = i * (w + gap)
            col = PAL["wound"] if (bad_last and i == n - 1) else PAL["bone"]
            out.append(f'<path d="M{x0},0 L{x0 + w},0 L{x0 + w / 2},{h} Z" fill="{col}" stroke="#05090c" stroke-width="1.5"/>')
            if crosses:
                cx, cy, c = x0 + w / 2, -26, w * .3
                out.append(f'<path d="M{cx - c},{cy - c} L{cx + c},{cy + c} M{cx + c},{cy - c} L{cx - c},{cy + c}" stroke="{PAL["wound"]}" stroke-width="5" stroke-linecap="round"/>')
        out.append("</g>")
        self.layers[layer].append("".join(out))

    def bone(self, d, layer="bone", width=0, fill=None):
        self.layers[layer].append(f'<path d="{d}" fill="{fill or PAL["bone"]}" stroke="#05090c" stroke-width="2" stroke-linejoin="miter"/>')

    def raw(self, s, layer="bone"):
        self.layers[layer].append(s)

    def wound(self, x, y, size=44, ang=0, layer="wound"):
        """A crimson jagged cut."""
        s = size
        zig = f"M{-s},{-s * .15} L{-s * .55},{s * .3} L{-s * .25},{-s * .32} L{s * .08},{s * .34} L{s * .4},{-s * .3} L{s * .7},{s * .28} L{s},{-s * .1}"
        self.layers[layer].append(
            f'<g transform="translate({x},{y}) rotate({ang})">'
            f'<path d="{zig}" fill="none" stroke="{PAL["wound"]}" stroke-width="{s * .5:.0f}" opacity=".28" filter="url(#soft)"/>'
            f'<path d="{zig}" fill="none" stroke="#05090c" stroke-width="{s * .34:.0f}" stroke-linejoin="miter"/>'
            f'<path d="{zig}" fill="none" stroke="{PAL["wound"]}" stroke-width="{s * .2:.0f}" stroke-linejoin="miter" stroke-linecap="round"/></g>')

    def bite(self, x, y, r=34, ang=0, layer="wound"):
        """A bite taken out of something: scalloped dark hole with a crimson rim."""
        pts = []
        for i in range(7):
            a = math.radians(ang) + math.pi * (i / 6 - 0.5) * 1.5
            rr = r * (1.0 if i % 2 == 0 else 0.72)
            pts.append((x + math.cos(a) * rr, y + math.sin(a) * rr))
        back = (x - math.cos(math.radians(ang)) * r * 0.9, y - math.sin(math.radians(ang)) * r * 0.9)
        d = smooth(pts + [back], tension=0.3)
        self.layers[layer].append(f'<path d="{d}" fill="{PAL["bg"]}" stroke="{PAL["wound"]}" stroke-width="4" stroke-linejoin="round"/>')

    def bleed(self, pts, layer="wound", width=4, dash="10 7"):
        """Crimson thread from a wound to what it drains."""
        d = smooth(pts, closed=False)
        da = f' stroke-dasharray="{dash}"' if dash else ""
        self.layers[layer].append(
            f'<path d="{d}" fill="none" stroke="#05090c" stroke-width="{width + 4}" stroke-linecap="round"/>'
            f'<path d="{d}" fill="none" stroke="{PAL["wound"]}" stroke-width="{width}"{da} stroke-linecap="round"/>')
        (x0, y0), (x1, y1) = pts[-2], pts[-1]
        ang = math.degrees(math.atan2(y1 - y0, x1 - x0))
        k = width / 5
        self.layers[layer].append(
            f'<path d="M{-18 * k:.0f},{-12 * k:.0f} L{6 * k:.0f},0 L{-18 * k:.0f},{12 * k:.0f} Z" fill="{PAL["wound"]}" stroke="#05090c" stroke-width="2" transform="translate({x1:.0f},{y1:.0f}) rotate({ang:.0f})"/>')

    def aftermath(self, x, y, w, h, items, seed=1, size=44, layer="pic", row=.5, x0=20):
        """A small wounded cell. items, left to right: ("cause", emoji) | ("cut",) | ("dead", emoji) = grey + skull |
        ("alive", emoji) = colour + check | ("shot", path, crop, width) = a real preview of the result."""
        d = blob(x + w / 2, y + h / 2, h / 2, seed=seed, sx=w / h, sy=1.0, jit=.05, n=12)
        self.layers["wound"].append(
            f'<path d="{d}" fill="#12080c" stroke="{PAL["wound"]}" stroke-width="3" stroke-dasharray="9 6"/>')
        cx, cy = x + x0, y + h * row
        for it in items:
            kind = it[0]
            if kind == "cause":
                self.pic(it[1], cx + size / 2, cy, size + 6, layer=layer)
                cx += size + 10
            elif kind == "cut":
                self.wound(cx + 8, cy, size=h * .25, ang=90)
                cx += 34
            elif kind in ("dead", "alive"):
                group = it[1] if isinstance(it[1], (list, tuple)) else [it[1]]
                gw = len(group) * size * .86 + size * .14
                if kind == "dead":
                    self.layers["wound"].append(
                        f'<rect x="{cx - 5}" y="{cy - size * .62:.1f}" width="{gw + 10:.1f}" height="{size * 1.24:.1f}" rx="{size * .6:.1f}" '
                        f'fill="url(#deadhatch)" stroke="{PAL["dead"]}" stroke-width="2" stroke-dasharray="5 4"/>')
                for j, ch in enumerate(group):
                    self.pic(ch, cx + size / 2 + j * size * .86, cy, size, layer=layer, grey=(kind == "dead"))
                if kind == "dead":
                    self.pic("💀", cx + gw, cy - size * .46, size * .66, layer=layer)
                else:
                    self.pic("✅", cx + gw, cy - size * .46, size * .54, layer=layer)
                cx += gw + size * .5
            elif kind == "shot":
                _, path, crop, tw = it
                _, _, _, th = self.thumb(path, cx, cy - 1, tw, crop=crop, frame=PAL["wound"], layer=layer)
                # re-centre vertically: thumb() drew at cy-1; shift by half its height
                self.layers[layer][-1] = self.layers[layer][-1].replace("<g transform=\"", f"<g transform=\"translate(0,{-th / 2:.1f}) ", 1)
                cx += tw + 16
            elif kind == "gap":
                cx += it[1]
        return cx

    # ---------------------------------------------------------------- output
    def fonts_css(self):
        css = []
        for fam, fn in (("OrgSans", "sans.woff2"), ("OrgMono", "mono.woff2")):
            p = Path(__file__).parent / "fonts" / fn
            if p.exists():
                css.append(f"@font-face{{font-family:'{fam}';src:url(data:font/woff2;base64,{b64(p)}) format('woff2')}}")
        return "".join(css)

    # ---------------------------------------------------------------- small vector pictograms (no text)
    def terminal(self, x, y, s=1.0, layer="pic"):
        self.layers[layer].append(
            f'<g transform="translate({x},{y}) scale({s})"><rect x="-34" y="-26" width="68" height="52" rx="8" fill="#05090c" stroke="{PAL["vessel"]}" stroke-width="3"/>'
            f'<path d="M-20,-10 L-8,0 L-20,10" fill="none" stroke="{PAL["vessel"]}" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>'
            f'<path d="M-2,12 L16,12" stroke="{PAL["vessel"]}" stroke-width="4" stroke-linecap="round"/></g>')

    def cylinder(self, x, y, w=60, h=62, color=None, layer="pic", dead=False):
        c = PAL["dead"] if dead else (color or HUES["store"])
        ry = w * 0.19
        if dead:  # a ghost outline: the thing is gone
            self.layers[layer].append(
                f'<g transform="translate({x},{y})" fill="none" stroke="{c}" stroke-width="3" stroke-dasharray="6 5">'
                f'<path d="M{-w / 2},{-h / 2} L{-w / 2},{h / 2} A{w / 2},{ry} 0 0 0 {w / 2},{h / 2} L{w / 2},{-h / 2}"/>'
                f'<ellipse cx="0" cy="{-h / 2}" rx="{w / 2}" ry="{ry}"/></g>')
            return
        self.layers[layer].append(
            f'<g transform="translate({x},{y})"><path d="M{-w / 2},{-h / 2} L{-w / 2},{h / 2} A{w / 2},{ry} 0 0 0 {w / 2},{h / 2} L{w / 2},{-h / 2}" fill="{c}" fill-opacity=".35" stroke="{c}" stroke-width="3"/>'
            f'<ellipse cx="0" cy="{-h / 2}" rx="{w / 2}" ry="{ry}" fill="{c}" fill-opacity=".6" stroke="{c}" stroke-width="3"/>'
            f'<path d="M{-w / 2},{-h / 6} A{w / 2},{ry} 0 0 0 {w / 2},{-h / 6} M{-w / 2},{h / 6} A{w / 2},{ry} 0 0 0 {w / 2},{h / 6}" fill="none" stroke="{c}" stroke-width="2"/></g>')

    def clock(self, x, y, r=22, minutes=10, layer="bone"):
        a = math.radians(minutes * 6 - 90)
        ex, ey = x + math.cos(a) * r, y + math.sin(a) * r
        self.layers[layer].append(
            f'<circle cx="{x}" cy="{y}" r="{r}" fill="#05090c" stroke="{PAL["bone"]}" stroke-width="3.5"/>'
            f'<path d="M{x},{y} L{x},{y - r} A{r},{r} 0 0 1 {ex:.1f},{ey:.1f} Z" fill="{PAL["wound"]}"/>'
            + "".join(f'<path d="M{x + math.cos(math.radians(i * 30)) * (r - 5):.1f},{y + math.sin(math.radians(i * 30)) * (r - 5):.1f} L{x + math.cos(math.radians(i * 30)) * (r - 1):.1f},{y + math.sin(math.radians(i * 30)) * (r - 1):.1f}" stroke="{PAL["bone"]}" stroke-width="1.6"/>' for i in range(12)))

    def valve(self, x, y, ang=0, s=1.0, layer="bone"):
        """Two ivory plates pinching a vessel."""
        self.layers[layer].append(
            f'<g transform="translate({x},{y}) rotate({ang}) scale({s})">'
            f'<path d="M-9,-34 L9,-34 L3,-5 L-3,-5 Z" fill="{PAL["bone"]}" stroke="#05090c" stroke-width="2"/>'
            f'<path d="M-9,34 L9,34 L3,5 L-3,5 Z" fill="{PAL["bone"]}" stroke="#05090c" stroke-width="2"/></g>')

    def keyhole(self, x, y, s=1.0, layer="bone", color=None):
        c = color or PAL["bone"]
        self.layers[layer].append(
            f'<g transform="translate({x},{y}) scale({s})"><path d="M-17,-22 L17,-22 L22,22 L-22,22 Z" fill="{c}" stroke="#05090c" stroke-width="2"/>'
            f'<circle cx="0" cy="-5" r="6.5" fill="#05090c"/><path d="M-4,-2 L4,-2 L6,14 L-6,14 Z" fill="#05090c"/></g>')

    def cross(self, x, y, s=14, layer="wound", width=6):
        self.layers[layer].append(
            f'<path d="M{x - s},{y - s} L{x + s},{y + s} M{x + s},{y - s} L{x - s},{y + s}" stroke="#05090c" stroke-width="{width + 4}" stroke-linecap="round"/>'
            f'<path d="M{x - s},{y - s} L{x + s},{y + s} M{x + s},{y - s} L{x - s},{y + s}" stroke="{PAL["wound"]}" stroke-width="{width}" stroke-linecap="round"/>')

    def pips(self, x, y, n, layer="bone", r=4.5, gap=13):
        """n ivory pips in a row on a dark pill: the n-th stop of the run."""
        w = (n - 1) * gap + 2 * r + 10
        out = [f'<rect x="{x - w / 2:.1f}" y="{y - r - 5}" width="{w:.1f}" height="{2 * r + 10}" rx="{r + 5}" fill="#05090c" stroke="{PAL["bone"]}" stroke-width="1.5"/>']
        for i in range(n):
            out.append(f'<circle cx="{x - (n - 1) * gap / 2 + i * gap:.1f}" cy="{y}" r="{r}" fill="{PAL["bone"]}"/>')
        self.layers[layer].append("".join(out))

    def dots(self, cx, cy, r, n, color, size=4, layer="organ", a0=-90, span=360):
        for i in range(n):
            a = math.radians(a0 + span * i / n)
            self.layers[layer].append(f'<circle cx="{cx + math.cos(a) * r:.1f}" cy="{cy + math.sin(a) * r:.1f}" r="{size}" fill="{color}"/>')

    def svg(self):
        P = PAL
        rnd = random.Random(11)
        W, H = self.w, self.h
        specks = "".join(
            f'<circle cx="{rnd.uniform(0, W):.0f}" cy="{rnd.uniform(0, H):.0f}" r="{rnd.choice([1, 1, 1.5, 2, 3]):g}" fill="{P["skin"]}" opacity="{rnd.uniform(.05, .22):.2f}"/>'
            for _ in range(int(170 * W * H / (1920 * 1200))))
        head = f'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{W}" height="{H}" viewBox="0 0 {W} {H}">
<style>{self.fonts_css()}
text{{font-family:'OrgSans','League Spartan','Fira Sans Condensed','DejaVu Sans',sans-serif}}
.lit{{font-family:'OrgMono','JetBrains Mono','DejaVu Sans Mono',monospace;font-weight:500}}
.fn{{font-family:'OrgMono','JetBrains Mono','DejaVu Sans Mono',monospace;font-weight:500}}
.title{{font-weight:700;letter-spacing:.5px}}
</style>
<defs>
<radialGradient id="bgg" cx="50%" cy="48%" r="75%"><stop offset="0" stop-color="{P["bg2"]}"/><stop offset="1" stop-color="{P["bg"]}"/></radialGradient>
<radialGradient id="cyto" cx="45%" cy="40%" r="70%"><stop offset="0" stop-color="{P["cyto"]}"/><stop offset="1" stop-color="{P["cyto2"]}"/></radialGradient>
<filter id="soft" x="-30%" y="-30%" width="160%" height="160%"><feGaussianBlur stdDeviation="9"/></filter>
<filter id="grey"><feColorMatrix type="saturate" values="0"/><feComponentTransfer><feFuncR type="linear" slope=".9"/><feFuncG type="linear" slope=".9"/><feFuncB type="linear" slope=".95"/></feComponentTransfer></filter>
<pattern id="exthatch" width="9" height="9" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="9" stroke="{P["ext"]}" stroke-width="1.6" opacity=".38"/></pattern>
<pattern id="deadhatch" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(-45)"><line x1="0" y1="0" x2="0" y2="8" stroke="{P["dead"]}" stroke-width="2" opacity=".8"/></pattern>
<pattern id="grain" width="46" height="46" patternUnits="userSpaceOnUse"><circle cx="9" cy="12" r="1.6" fill="{P["skin"]}" opacity=".16"/><circle cx="31" cy="33" r="1.1" fill="{P["skin"]}" opacity=".2"/><circle cx="38" cy="8" r=".9" fill="{P["skin"]}" opacity=".14"/></pattern>
{"".join(self.defs)}
</defs>
<rect width="{W}" height="{H}" fill="url(#bgg)"/>{specks}
'''
        body = "\n".join(f'<g id="L-{k}">' + "\n".join(v) + "</g>" for k, v in self.layers.items())
        esc = self.title.replace("&", "&amp;")
        title = f'<text class="title" x="{self.title_xy[0]}" y="{self.title_xy[1]}" font-size="{self.title_size}" fill="{P["ink"]}">{esc}</text>'
        return head + body + "\n" + title + "\n</svg>\n"

    title_xy = (44, 70)
    title_size = 46

    def save(self, path):
        Path(path).write_text(self.svg())
        return path
