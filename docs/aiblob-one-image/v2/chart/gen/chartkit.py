"""Toolkit for the one-image app charts: organic blobs, ribbons, pictograms, small multiples.

Grammar (same for every app):
  x            order of a run, entry (left) to exit (right)
  y            distance from the user; the thick ground line separates own code (above) from external (below)
  blob area    lines of code (r = K * sqrt(lines))
  blob shape   soft blob = own code, hatched rock = external library/program, cylinder = stored data
  ribbon       one way through; width = number of paths using it; colour = who came in
  ring/mark    a rule, drawn where it applies
  red          a break: burst = what fails, red = what then stops working (small multiples at the bottom)
"""
import base64
import html
import math
import random
from pathlib import Path

W, H = 1920, 1200
INK = "#121927"
BG = "#F2F4F8"
HULL = "#E3E9F5"
GROUND = "#D3D9E4"
HATCH = "#AEB8C8"
RED = "#E3222B"
K = 5.5  # px of radius per sqrt(line)

MONO = "'JetBrains Mono','Fira Mono','DejaVu Sans Mono',monospace"
DISPLAY = "'League Spartan','Fira Sans Condensed','DejaVu Sans',sans-serif"

CSS = f"""
text{{font-family:{MONO};fill:{INK};font-size:20px}}
.title{{font-family:{DISPLAY};font-weight:800;font-size:46px;letter-spacing:-0.5px}}
.axis{{font-family:{DISPLAY};font-weight:700;font-size:24px;letter-spacing:3px;text-transform:uppercase}}
.n{{font-weight:800;font-size:21px}}
.nw{{font-weight:800;font-size:18px;fill:#fff}}
.r{{font-weight:700;font-size:19px;font-style:italic}}
.x{{font-weight:700;font-size:20px;fill:#3C4658}}
.lit{{font-weight:600;font-size:19px}}
.term{{font-weight:600;font-size:19px;fill:#E9F0FF}}
.red{{fill:{RED}}}
"""


def esc(s):
    return html.escape(s, quote=False)


def rad(r_lines):
    return K * math.sqrt(r_lines)


def smooth_closed(pts):
    n = len(pts)
    d = [f"M{pts[0][0]:.1f},{pts[0][1]:.1f}"]
    for i in range(n):
        p0, p1, p2, p3 = pts[i - 1], pts[i], pts[(i + 1) % n], pts[(i + 2) % n]
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        d.append(f"C{c1[0]:.1f},{c1[1]:.1f} {c2[0]:.1f},{c2[1]:.1f} {p2[0]:.1f},{p2[1]:.1f}")
    return " ".join(d) + "Z"


def blob_path(cx, cy, r, seed, wob=0.085, n=40):
    """Organic closed curve whose AREA equals pi*r^2 (so area stays the data)."""
    rnd = random.Random(str(seed))
    comps = [(k, rnd.uniform(0.45, 1.0) * wob / math.sqrt(k - 1), rnd.uniform(0, 6.283)) for k in (2, 3, 4, 5)]
    pts = []
    for i in range(n):
        t = 2 * math.pi * i / n
        rr = 1 + sum(a * math.sin(k * t + p) for k, a, p in comps)
        pts.append((rr * math.cos(t), rr * math.sin(t)))
    area = abs(sum(pts[i][0] * pts[(i + 1) % n][1] - pts[(i + 1) % n][0] * pts[i][1] for i in range(n))) / 2
    s = math.sqrt(math.pi / area) * r
    return smooth_closed([(cx + x * s, cy + y * s) for x, y in pts])


def rock_path(cx, cy, r, seed, n=9):
    rnd = random.Random(str(seed))
    pts = []
    for i in range(n):
        t = 2 * math.pi * (i + rnd.uniform(-0.25, 0.25)) / n
        rr = r * rnd.uniform(0.82, 1.12)
        pts.append((cx + rr * math.cos(t) * 1.15, cy + rr * math.sin(t) * 0.9))
    return "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts) + "Z"


def bez(p0, c1, c2, p1, t):
    u = 1 - t
    x = u**3 * p0[0] + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t**3 * p1[0]
    y = u**3 * p0[1] + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t**3 * p1[1]
    dx = 3 * u * u * (c1[0] - p0[0]) + 6 * u * t * (c2[0] - c1[0]) + 3 * t * t * (p1[0] - c2[0])
    dy = 3 * u * u * (c1[1] - p0[1]) + 6 * u * t * (c2[1] - c1[1]) + 3 * t * t * (p1[1] - c2[1])
    return x, y, math.degrees(math.atan2(dy, dx))


def ribbon_geom(p0, p1, a0=0, a1=0, k=0.42, off=0.0):
    d = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
    t0 = (math.cos(math.radians(a0)), math.sin(math.radians(a0)))
    t1 = (math.cos(math.radians(a1)), math.sin(math.radians(a1)))
    n0, n1 = (-t0[1], t0[0]), (-t1[1], t1[0])
    q0 = (p0[0] + n0[0] * off, p0[1] + n0[1] * off)
    q1 = (p1[0] + n1[0] * off, p1[1] + n1[1] * off)
    c1 = (q0[0] + t0[0] * d * k, q0[1] + t0[1] * d * k)
    c2 = (q1[0] - t1[0] * d * k, q1[1] - t1[1] * d * k)
    return q0, c1, c2, q1


def path_of(g):
    q0, c1, c2, q1 = g
    return f"M{q0[0]:.1f},{q0[1]:.1f} C{c1[0]:.1f},{c1[1]:.1f} {c2[0]:.1f},{c2[1]:.1f} {q1[0]:.1f},{q1[1]:.1f}"


# ------------------------------------------------------------------ pictograms (48-unit box, centred)

def _g(body, x, y, size, rot=0):
    s = size / 48
    r = f" rotate({rot})" if rot else ""
    return f'<g transform="translate({x:.1f},{y:.1f}) scale({s:.3f}){r}">{body}</g>'


def icon(name, x, y, size, c="#fff", bg=INK, sw=4.2, rot=0):
    st = f'fill="none" stroke="{c}" stroke-width="{sw}" stroke-linecap="round" stroke-linejoin="round"'
    b = {
        "lock": f'<rect x="-14" y="-3" width="28" height="22" rx="4" fill="{c}"/><path d="M-8.5 -3 v-7 a8.5 8.5 0 0 1 17 0 v7" {st}/>'
                f'<circle cx="0" cy="7" r="3.2" fill="{bg}"/>',
        "note": f'<path d="M-14 -20 h18 l10 10 v30 h-28 z" {st}/><path d="M-7 -3 h14 M-7 5 h14 M-7 13 h8" {st}/>',
        "braces": f'<path d="M-7 -19 q-8 0 -8 7 v5 q0 7 -6 7 q6 0 6 7 v5 q0 7 8 7 M7 -19 q8 0 8 7 v5 q0 7 6 7 q-6 0 -6 7 v5 q0 7 -8 7" {st}/>'
                  f'<circle cx="-3" cy="0" r="2.4" fill="{c}"/><circle cx="4" cy="0" r="2.4" fill="{c}"/>',
        "cards": f'<rect x="-22" y="-17" width="24" height="30" rx="4" {st}/><circle cx="-10" cy="-6" r="4.2" fill="{c}"/>'
                 f'<path d="M-17 7 a7 6 0 0 1 14 0" {st}/>'
                 f'<rect x="4" y="-9" width="19" height="27" rx="3" fill="{c}"/><path d="M8 -1 h11 M8 6 h11 M8 12 h6" stroke="{bg}" stroke-width="2.6" stroke-linecap="round"/>',
        "grid": f'<rect x="-19" y="-16" width="38" height="32" rx="4" {st}/><path d="M-19 -5 h38 M-19 5 h38 M-6 -5 v21 M7 -5 v21" {st}/>'
                f'<rect x="-19" y="-16" width="38" height="11" rx="3" fill="{c}"/>',
        "power": f'<path d="M-11 -11 a16 16 0 1 0 22 0" {st}/><path d="M0 -20 v17" {st}/>',
        "warn": f'<path d="M0 -19 L21 17 H-21 Z" {st}/><path d="M0 -6 v10" {st}/><circle cx="0" cy="11" r="2.6" fill="{c}"/>',
        "pages9": "".join(f'<rect x="{-20 + 15 * i}" y="{-22 + 16 * j}" width="10" height="12" rx="1.5" fill="{c}"/>'
                          for j in range(3) for i in range(3)),
        "person": f'<circle cx="0" cy="-10" r="9" fill="{c}"/><path d="M-17 20 a17 16 0 0 1 34 0 z" fill="{c}"/>',
        "ghost": f'<circle cx="0" cy="-10" r="8" fill="none" stroke="{c}" stroke-width="3.6" stroke-dasharray="4 4"/>'
                 f'<path d="M-16 19 a16 15 0 0 1 32 0 z" fill="none" stroke="{c}" stroke-width="3.6" stroke-dasharray="4 4" stroke-linejoin="round"/>',
        "robot": f'<rect x="-17" y="-9" width="34" height="27" rx="6" fill="{c}"/><circle cx="-7" cy="3" r="4" fill="{bg}"/><circle cx="7" cy="3" r="4" fill="{bg}"/>'
                 f'<path d="M0 -9 v-8" {st}/><circle cx="0" cy="-19" r="3.4" fill="{c}"/><path d="M-21 2 v8 M21 2 v8" {st}/>',
        "link": f'<g transform="rotate(-40)"><rect x="-21" y="-7" width="24" height="14" rx="7" {st}/><rect x="-3" y="-7" width="24" height="14" rx="7" {st}/></g>',
        "key": f'<circle cx="-11" cy="0" r="8" {st}/><path d="M-3 0 h23 M12 0 v8 M19 0 v6" {st}/>',
        "cookie": f'<path d="M0 -17 a17 17 0 1 0 17 17 a8 8 0 0 1 -9 -8 a8 8 0 0 1 -8 -9z" fill="{c}"/>'
                  f'<circle cx="-6" cy="-3" r="2.6" fill="{bg}"/><circle cx="3" cy="7" r="2.6" fill="{bg}"/><circle cx="-7" cy="8" r="2.2" fill="{bg}"/>',
        "eye": f'<path d="M-20 0 q20 -19 40 0 q-20 19 -40 0 z" {st}/><circle cx="0" cy="0" r="5.5" fill="{c}"/>',
        "clock10": f'<circle cx="0" cy="0" r="17" fill="{bg}" stroke="{c}" stroke-width="3.4"/><path d="M0 0 L0 -17 A17 17 0 0 1 14.7 -8.5 Z" fill="{c}"/>'
                   + "".join(f'<circle cx="{13 * math.sin(math.radians(a)):.1f}" cy="{-13 * math.cos(math.radians(a)):.1f}" r="1.1" fill="{c}"/>' for a in range(60, 360, 30)),
        "flask": f'<path d="M-7 -19 h14 M-4 -19 v12 l-14 23 a3 3 0 0 0 3 4 h30 a3 3 0 0 0 3 -4 l-14 -23 v-12" {st}/><path d="M-11 8 h22" {st}/>',
        "torii": f'<path d="M-20 -13 q20 -7 40 0 M-15 -4 h30 M-10 -11 v30 M10 -11 v30" {st}/>',
        "hash": f'<path d="M-6 -17 l-5 34 M9 -17 l-5 34 M-16 -6 h34 M-18 7 h34" {st}/>',
        "dice": f'<rect x="-16" y="-16" width="32" height="32" rx="6" {st}/><circle cx="-7" cy="-7" r="2.8" fill="{c}"/><circle cx="7" cy="7" r="2.8" fill="{c}"/><circle cx="0" cy="0" r="2.8" fill="{c}"/>',
        "restart": f'<path d="M14 -9 a17 17 0 1 0 3 12" {st}/><path d="M16 -20 v12 h-12" {st}/>',
        "check": f'<path d="M-9 1 l6 7 l12 -15" {st}/>',
        "cross": f'<path d="M-9 -9 L9 9 M9 -9 L-9 9" {st}/>',
        "tally5": "".join(f'<path d="M{-40 + 20 * i - 6} -6 l12 12 m0 -12 l-12 12" {st}/>' for i in range(5)),
        "badkey": f'<circle cx="-11" cy="0" r="8" {st}/><path d="M-3 0 h23 M12 0 v8 M19 0 v6" {st}/><path d="M-20 16 L22 -16" stroke="{bg}" stroke-width="9" stroke-linecap="round"/><path d="M-20 16 L22 -16" {st}/>',
        "tally": f'<path d="M-15 -15 v30 M-5 -15 v30 M5 -15 v30 M15 -15 v30 M-23 12 L23 -12" {st}/>',
        "treemap": f'<rect x="-19" y="-16" width="38" height="32" rx="3" {st}/><path d="M-2 -16 v32 M-2 -1 h21 M8 -1 v17" {st}/><rect x="-19" y="-16" width="17" height="32" rx="2" fill="{c}"/>',
        "exit": f'<path d="M2 -17 h-17 v34 h17" {st}/><path d="M-3 0 h23 M12 -8 l8 8 l-8 8" {st}/>',
        "sizes": f'<circle cx="-15" cy="4" r="3.5" fill="{c}"/><circle cx="-3" cy="2" r="6" fill="{c}"/><circle cx="13" cy="-1" r="9.5" fill="{c}"/>',
        "editor": f'<rect x="-20" y="-16" width="40" height="32" rx="4" {st}/><path d="M-9 -16 v32" {st}/><path d="M-2 -7 h14 M-2 1 h10 M-2 9 h14" {st}/>',
        "blobtag": f'<path d="M-9 -19 q14 -3 17 9 q3 13 -9 17 q-14 3 -17 -9 q-2 -13 9 -17z" {st}/><path d="M1 1 h12 l9 9 l-9 9 l-12 -12 z" fill="{c}" stroke="{bg}" stroke-width="2.5" stroke-linejoin="round"/><circle cx="6" cy="6" r="2" fill="{bg}"/>',
        "bubble": f'<path d="M-18 -15 h36 v24 h-20 l-9 9 v-9 h-7 z" {st}/>',
        "stop": f'<rect x="-13" y="-13" width="26" height="26" rx="4" fill="{c}"/>',
        "film": f'<rect x="-20" y="-15" width="40" height="30" rx="4" {st}/><path d="M-6 -7 v14 l13 -7 z" fill="{c}"/>',
        "tree": f'<path d="M-16 -16 h10 M-11 -16 v30 M-11 -2 h12 M-11 14 h12" {st}/><rect x="3" y="-7" width="15" height="10" rx="2" fill="{c}"/><rect x="3" y="9" width="15" height="10" rx="2" fill="{c}"/>',
        "lines": f'<path d="M-18 -14 h36 M-18 -5 h26 M-18 4 h36 M-18 13 h20" {st}/>',
        "windows": f'<rect x="-21" y="-17" width="26" height="20" rx="3" {st}/><rect x="-4" y="-3" width="26" height="20" rx="3" fill="{bg}" stroke="{c}" stroke-width="{sw}"/>',
        "socket": f'<circle cx="0" cy="0" r="17" {st}/><circle cx="-6" cy="-2" r="3" fill="{c}"/><circle cx="6" cy="-2" r="3" fill="{c}"/><path d="M-4 9 h8" {st}/>',
        "pen": f'<path d="M-17 17 l4 -13 l22 -22 l9 9 l-22 22 z" {st}/><path d="M5 -14 l9 9" {st}/>',
        "magnify": f'<circle cx="-4" cy="-4" r="12" {st}/><path d="M5 5 l13 13" {st}/>',
        "gear": f'<circle cx="0" cy="0" r="7" {st}/>' + "".join(
            f'<path d="M{11 * math.cos(math.radians(a)):.1f} {11 * math.sin(math.radians(a)):.1f} L{18 * math.cos(math.radians(a)):.1f} {18 * math.sin(math.radians(a)):.1f}" {st}/>'
            for a in range(0, 360, 45)),
        "flame": f'<path d="M0 -20 q14 12 12 24 a12 13 0 0 1 -24 0 q0 -8 6 -12 q1 6 4 6 q-2 -9 2 -18z" fill="{c}"/>',
        "tag": f'<path d="M-18 -14 h18 l18 18 l-14 14 l-18 -18 z" {st}/><circle cx="-9" cy="-5" r="3" fill="{c}"/>',
        "brain": f'<path d="M-3 -17 a9 9 0 0 0 -15 7 a9 9 0 0 0 0 15 a9 9 0 0 0 15 7 z M3 -17 a9 9 0 0 1 15 7 a9 9 0 0 1 0 15 a9 9 0 0 1 -15 7 z" {st}/>',
        "branch": f'<circle cx="-10" cy="-14" r="4.5" {st}/><circle cx="-10" cy="14" r="4.5" {st}/><circle cx="12" cy="-4" r="4.5" {st}/><path d="M-10 -9 v18 M-10 6 q0 -10 18 -9" {st}/>',
        "monitor": f'<rect x="-21" y="-17" width="42" height="28" rx="4" {st}/><path d="M-9 19 h18 M0 11 v8" {st}/>',
        "transcript": f'<path d="M-15 -20 h30 v40 h-30 z" {st}/><path d="M-9 -11 h6 M1 -11 h8 M-9 -3 h18 M-9 5 h6 M1 5 h8 M-9 13 h14" {st}/>',
        "folder": f'<path d="M-20 -13 h14 l5 6 h21 v23 h-40 z" {st}/>',
        "stack": f'<path d="M0 -18 l20 9 l-20 9 l-20 -9 z" fill="{c}"/><path d="M-20 2 l20 9 l20 -9 M-20 11 l20 9 l20 -9" {st}/>',
        "play": f'<path d="M-10 -15 v30 l24 -15 z" fill="{c}"/>',
        "clockarrow": f'<circle cx="0" cy="0" r="17" {st}/><path d="M0 -10 v10 l7 5" {st}/>',
        "merge": f'<path d="M-18 -14 q14 0 18 14 q4 -14 18 -14 M0 0 v17" {st}/>',
        "scissors": f'<circle cx="-12" cy="-11" r="5.5" {st}/><circle cx="-12" cy="11" r="5.5" {st}/><path d="M-7 -8 L19 10 M-7 8 L19 -10" {st}/>',
    }[name]
    return _g(b, x, y, size, rot)


def burst(x, y, r, fill=RED, n=12, inner=0.62):
    pts = []
    for i in range(2 * n):
        rr = r if i % 2 == 0 else r * inner
        a = math.pi * i / n - math.pi / 2
        pts.append(f"{x + rr * math.cos(a):.1f},{y + rr * math.sin(a):.1f}")
    return f'<polygon points="{" ".join(pts)}" fill="{fill}"/>'


def cylinder(x, y, w, h, fill, stroke, sw=3):
    ry = w * 0.16
    return (f'<path d="M{x - w / 2},{y - h / 2} v{h} a{w / 2},{ry} 0 0 0 {w},0 v{-h} a{w / 2},{ry} 0 0 0 {-w},0z" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>'
            f'<ellipse cx="{x}" cy="{y - h / 2}" rx="{w / 2}" ry="{ry}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>'
            f'<path d="M{x - w / 2},{y - h / 6} a{w / 2},{ry} 0 0 0 {w},0 M{x - w / 2},{y + h / 6} a{w / 2},{ry} 0 0 0 {w},0" fill="none" stroke="{stroke}" stroke-width="{sw * 0.7}"/>')


def data_uri(path, max_w=None):
    from PIL import Image
    import io
    im = Image.open(path).convert("RGB")
    if max_w and im.width > max_w:
        im = im.resize((max_w, round(im.height * max_w / im.width)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode(), im.width, im.height


# ------------------------------------------------------------------ figure

class Fig:
    LAYERS = ["bg", "hull", "roots", "ribbons", "marks", "blobs", "ext", "actors", "thumbs", "labels", "minis", "top"]

    def __init__(self, baseline, strip_top):
        self.baseline, self.strip_top = baseline, strip_top
        self.layers = {k: [] for k in self.LAYERS}
        self.reg = []  # entities for the small multiples: (id, kind, data)
        self.hull_d = None
        self._bg()

    def add(self, layer, s):
        self.layers[layer].append(s)

    def _bg(self):
        b = self.baseline
        self.add("bg", f'<rect width="{W}" height="{H}" fill="{BG}"/>')
        self.add("bg", f'<rect x="0" y="{b}" width="{W}" height="{self.strip_top - b}" fill="{GROUND}"/>'
                       f'<rect x="0" y="{b}" width="{W}" height="{self.strip_top - b}" fill="url(#hatch)"/>'
                       f'<rect x="0" y="{b - 3}" width="{W}" height="6" fill="{INK}"/>'
                       f'<rect x="0" y="{self.strip_top}" width="{W}" height="{H - self.strip_top}" fill="#FFFFFF"/>'
                       f'<rect x="0" y="{self.strip_top - 2}" width="{W}" height="4" fill="{INK}"/>')

    # ---- text
    def text(self, x, y, s, cls="n", anchor="middle", layer="labels", rot=None, extra=""):
        tr = f' transform="rotate({rot} {x} {y})"' if rot is not None else ""
        self.add(layer, f'<text class="{cls}" x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}"{tr}{extra}>{esc(s)}</text>')

    def chip(self, x, y, s, anchor="start", size=19, fill="#FFFFFF", stroke=INK, cls="lit", layer="labels", pad=9):
        w = len(s) * size * 0.6 + 2 * pad
        x0 = x if anchor == "start" else (x - w / 2 if anchor == "middle" else x - w)
        self.add(layer, f'<rect x="{x0:.1f}" y="{y - size - 5:.1f}" width="{w:.1f}" height="{size + 13}" rx="7" fill="{INK}" opacity="0.9" transform="translate(2.5,3)"/>'
                        f'<rect x="{x0:.1f}" y="{y - size - 5:.1f}" width="{w:.1f}" height="{size + 13}" rx="7" fill="{fill}" stroke="{stroke}" stroke-width="2"/>'
                        f'<text class="{cls}" x="{x0 + pad:.1f}" y="{y:.1f}" text-anchor="start">{esc(s)}</text>')
        return x0, w

    def keycap(self, x, y, s, layer="labels"):
        """A key you press: drawn as a physical key cap, centred on (x, y)."""
        w = max(38, len(s) * 11.4 + 22)
        self.add(layer, f'<rect x="{x - w / 2:.1f}" y="{y - 19}" width="{w:.1f}" height="44" rx="9" fill="{INK}"/>'
                        f'<rect x="{x - w / 2:.1f}" y="{y - 19}" width="{w:.1f}" height="37" rx="9" fill="#fff" stroke="{INK}" stroke-width="2.5"/>'
                        f'<text class="lit" x="{x:.1f}" y="{y + 6}" text-anchor="middle" style="font-weight:800">{esc(s)}</text>')

    def terminal(self, x, y, lines, size=19, pad=16, lh=36, extras=None):
        w = max(len(s) for s in lines) * size * 0.6 + 2 * pad
        h = len(lines) * lh + 2 * pad + 14
        o = [f'<rect x="{x}" y="{y}" width="{w:.0f}" height="{h}" rx="12" fill="{INK}"/>',
             f'<circle cx="{x + 18}" cy="{y + 14}" r="4.5" fill="#FF6159"/><circle cx="{x + 33}" cy="{y + 14}" r="4.5" fill="#FFBD2E"/><circle cx="{x + 48}" cy="{y + 14}" r="4.5" fill="#28C941"/>']
        ys = []
        for i, s in enumerate(lines):
            yy = y + 26 + pad + i * lh + size * 0.35
            ys.append(yy)
            o.append(f'<text class="lit term" x="{x + pad}" y="{yy:.1f}" text-anchor="start">{esc(s)}</text>')
        self.add("labels", "".join(o))
        return w, h, ys

    # ---- shapes
    def hull(self, pts, name="hull"):
        self.hull_d = smooth_closed(pts)
        self.add("hull", f'<path d="{self.hull_d}" fill="{HULL}" stroke="{INK}" stroke-width="3" stroke-dasharray="1 9" stroke-linecap="round"/>')

    def blob(self, id, x, y, lines, fill, ic, name=None, name_at="in", icon_size=None, r=None, dashed=False):
        r = r or rad(lines)
        d = blob_path(x, y, r, id)
        if dashed:
            self.add("blobs", f'<path d="{d}" fill="{BG}" stroke="{fill}" stroke-width="3.5" stroke-dasharray="9 7"/>')
        else:
            self.add("blobs", f'<path d="{d}" fill="{fill}"/>')
        inside = name and name_at == "in"
        isz = icon_size or min(r * (0.95 if inside else 1.15), 74)
        if ic:
            self.add("blobs", icon(ic, x, y - (r * 0.2 if inside else 0), isz, c="#fff" if not dashed else fill, bg=fill))
        if name:
            if inside:
                self.text(x, y + r * 0.56, name, "nw")
            else:
                dx, dy, anc = {"below": (0, r + 26, "middle"), "above": (0, -r - 12, "middle"),
                               "right": (r + 10, 7, "start"), "left": (-r - 10, 7, "end")}[name_at]
                self.text(x + dx, y + dy, name, "n", anc)
        self.reg.append((id, "blob", dict(d=d, x=x, y=y, r=r, ic=ic, fill=fill)))
        return r

    def rock(self, id, x, y, r, ic, name, name_at="below", shape="rock", cls="x", w=None, h=None):
        if shape == "cyl":
            w, h = w or r * 1.9, h or r * 1.5
            self.add("ext", cylinder(x, y, w, h, "#EEF1F6", INK))
            self.add("ext", cylinder(x, y, w, h, "url(#hatch2)", INK))
            d = None
        else:
            d = rock_path(x, y, r, id)
            self.add("ext", f'<path d="{d}" fill="#EEF1F6" stroke="{INK}" stroke-width="3" stroke-linejoin="round"/>'
                            f'<path d="{d}" fill="url(#hatch2)"/>')
            if ic:
                self.add("ext", icon(ic, x, y, r * 1.05, c=INK, bg="#EEF1F6", sw=4.6))
        if name:
            if cls == "lit":
                self.chip(x, y + (h / 2 if shape == "cyl" else r) + 38, name, anchor="middle")
            else:
                dx, dy, anc = {"below": (0, r + 27, "middle"), "right": (r * 1.2 + 10, 7, "start"), "left": (-r * 1.2 - 10, 7, "end")}[name_at]
                self.text(x + dx, y + dy, name, cls, anc)
        self.reg.append((id, "cyl" if shape == "cyl" else "rock", dict(d=d, x=x, y=y, r=r or 50, w=w, h=h, ic=ic)))

    def store(self, id, x, y, w, h, fill, stroke, name=None, name_x=None, name_y=None):
        """Stored data the app itself makes: a cylinder, plain (own), not hatched."""
        self.add("ext", cylinder(x, y, w, h, fill, stroke, 3.5))
        if name:
            self.chip(name_x if name_x is not None else x, name_y if name_y is not None else y + h / 2 + 40, name, anchor="middle")
        self.reg.append((id, "cyl", dict(d=None, x=x, y=y, r=w / 2, w=w, h=h, ic=None, fill=fill)))

    def root(self, id, p0, p1, a0=90, a1=90):
        g = ribbon_geom(p0, p1, a0, a1)
        self.add("roots", f'<path d="{path_of(g)}" fill="none" stroke="{INK}" stroke-width="6" stroke-linecap="round" stroke-dasharray="0.1 11" opacity="0.75"/>')
        self.reg.append((id, "root", dict(d=path_of(g))))

    def ribbon(self, id, p0, p1, strands, a0=0, a1=0, k=0.42, chev=(0.5,), opacity=0.78, dash=None):
        total = sum(w for _, w in strands)
        cum = -total / 2
        for col, w in strands:
            g = ribbon_geom(p0, p1, a0, a1, k, cum + w / 2)
            da = f' stroke-dasharray="{dash}"' if dash else ""
            self.add("ribbons", f'<path d="{path_of(g)}" fill="none" stroke="{col}" stroke-width="{w}" opacity="{opacity}"{da}/>')
            cum += w
        g = ribbon_geom(p0, p1, a0, a1, k)
        for t in chev:
            x, y, a = bez(*g, t)
            s = max(5, min(total * 0.32, 11))
            self.add("ribbons", f'<path d="M{-s * 0.6:.1f},{-s:.1f} L{s * 0.6:.1f},0 L{-s * 0.6:.1f},{s:.1f}" transform="translate({x:.1f},{y:.1f}) rotate({a:.1f})" '
                                f'fill="none" stroke="{"#fff" if total >= 12 else INK}" stroke-width="{2.6 if total >= 12 else 2.2}" stroke-linecap="round" stroke-linejoin="round"/>')
        self.reg.append((id, "ribbon", dict(d=path_of(g), w=total, col=max(strands, key=lambda t: t[1])[0])))
        return g

    def ring(self, x, y, ic, r=22, name=None, name_dx=0, name_dy=-34, anchor="middle"):
        self.add("marks", f'<circle cx="{x}" cy="{y}" r="{r}" fill="{INK}" stroke="#fff" stroke-width="3.5"/>' + icon(ic, x, y, r * 1.35, c="#FFD23F", bg=INK, sw=4.6))
        if name:
            self.text(x + name_dx, y + name_dy, name, "r", anchor)

    def actor(self, id, x, y, ic, col, size=74):
        self.add("actors", f'<circle cx="{x}" cy="{y}" r="{size * 0.62:.0f}" fill="#fff" stroke="{col}" stroke-width="4"/>' + icon(ic, x, y, size * 0.8, c=col, bg="#fff"))
        self.reg.append((id, "actor", dict(x=x, y=y, col=col, ic=ic)))

    def thumb(self, id, x, y, w, path, col, who=None):
        uri, iw, ih = data_uri(path, max_w=int(w * 2))
        h = w * ih / iw
        self.add("thumbs", f'<rect x="{x - 4}" y="{y - 4}" width="{w + 8}" height="{h + 8:.1f}" rx="9" fill="{INK}" opacity="0.25" transform="translate(4,5)"/>'
                           f'<rect x="{x - 4}" y="{y - 4}" width="{w + 8}" height="{h + 8:.1f}" rx="9" fill="{col}"/>'
                           f'<image href="{uri}" x="{x}" y="{y}" width="{w}" height="{h:.1f}" preserveAspectRatio="none"/>')
        if who:  # whose answer this is: the same pictogram as the way in
            self.add("thumbs", f'<circle cx="{x - 22}" cy="{y + 12}" r="19" fill="#fff" stroke="{col}" stroke-width="3.5"/>' + icon(who, x - 22, y + 12, 25, c=col, bg="#fff"))
        self.reg.append((id, "thumb", dict(x=x, y=y, w=w, h=h, col=col, who=who)))
        return h

    def panel(self, id, x, y, w, h, col, ic, who=None, name=None):
        self.add("thumbs", f'<rect x="{x - 4}" y="{y - 4}" width="{w + 8}" height="{h + 8}" rx="9" fill="{INK}" opacity="0.25" transform="translate(4,5)"/>'
                           f'<rect x="{x - 4}" y="{y - 4}" width="{w + 8}" height="{h + 8}" rx="9" fill="{col}"/>'
                           f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="5" fill="#fff"/>' + (ic(x, y, w, h) if callable(ic) else icon(ic, x + (w / 2 if not name else h / 2 + 6), y + h / 2, h * 0.7, c=col, bg="#fff")))
        if name:
            self.text(x + h + 14, y + h / 2 + 8, name, "n", "start", layer="thumbs")
        if who:
            self.add("thumbs", f'<circle cx="{x - 22}" cy="{y + 12}" r="19" fill="#fff" stroke="{col}" stroke-width="3.5"/>' + icon(who, x - 22, y + 12, 25, c=col, bg="#fff"))
        self.reg.append((id, "thumb", dict(x=x, y=y, w=w, h=h, col=col, who=who)))

    # ---- small multiples: the same figure, wounded
    def mini(self, x, y, s, src, culprit, dead, culprit_ic=None, gone=False):
        """src = (x0, y0, w, h) region of the main figure; dead = set of ids that stop working."""
        x0, y0, w, h = src
        o = [f'<g transform="translate({x:.1f},{y:.1f}) scale({s}) translate({-x0},{-y0})">']
        b = self.baseline
        o.append(f'<rect x="{x0}" y="{b}" width="{w}" height="{y0 + h - b}" fill="{GROUND}"/><rect x="{x0}" y="{b}" width="{w}" height="{y0 + h - b}" fill="url(#hatch)"/>'
                 f'<rect x="{x0}" y="{b - 4}" width="{w}" height="8" fill="{INK}"/>')
        if self.hull_d:
            o.append(f'<path d="{self.hull_d}" fill="{HULL}" stroke="#9AA6BA" stroke-width="4" stroke-dasharray="2 12" stroke-linecap="round"/>')
        glow, rib, body, cul = [], [], [], []
        for id, kind, d in self.reg:
            is_dead = id in dead
            is_c = id == culprit
            if kind == "ribbon":
                wd = max(d["w"], 20)
                if is_dead:
                    rib.append(f'<path d="{d["d"]}" fill="none" stroke="{RED}" stroke-width="{wd}" stroke-dasharray="14 9"/>')
                    glow.append(f'<path d="{d["d"]}" fill="none" stroke="{RED}" stroke-width="{wd + 46}" stroke-linecap="round"/>')
                else:
                    rib.append(f'<path d="{d["d"]}" fill="none" stroke="{d["col"]}" stroke-width="{wd}"/>')
            elif kind == "root":
                rib.append(f'<path d="{d["d"]}" fill="none" stroke="{RED if is_dead else "#5D6B84"}" stroke-width="7" stroke-dasharray="0.1 15" stroke-linecap="round"/>')
            elif kind == "blob":
                if is_c and gone:
                    body.append(f'<path d="{d["d"]}" fill="#fff" stroke="{RED}" stroke-width="9" stroke-dasharray="16 11"/>')
                    if d["ic"]:
                        body.append(icon(d["ic"], d["x"], d["y"], min(d["r"] * 1.1, 74), c=RED, bg="#fff", sw=5))
                else:
                    f_ = RED if is_dead else d["fill"]
                    body.append(f'<path d="{d["d"]}" fill="{f_}"/>')
                    if d["ic"] and not is_c:
                        body.append(icon(d["ic"], d["x"], d["y"], min(d["r"] * 1.1, 74), c="#fff", bg=f_, sw=5))
                if is_dead or is_c:
                    glow.append(f'<circle cx="{d["x"]}" cy="{d["y"]}" r="{d["r"] + 30}" fill="{RED}"/>')
            elif kind in ("rock", "cyl"):
                fill = RED if is_dead else d.get("fill", "#F4F6FA")
                if kind == "cyl":
                    body.append(cylinder(d["x"], d["y"], d["w"], d["h"], fill, INK, 5))
                else:
                    body.append(f'<path d="{d["d"]}" fill="{fill}" stroke="{INK}" stroke-width="5" stroke-linejoin="round"/>')
                    if d["ic"] and not is_c:
                        body.append(icon(d["ic"], d["x"], d["y"], d["r"] * 1.05, c="#fff" if is_dead else INK, bg=fill, sw=5))
                if is_dead or is_c:
                    glow.append(f'<circle cx="{d["x"]}" cy="{d["y"]}" r="{d["r"] + 30}" fill="{RED}"/>')
            elif kind == "actor":
                body.append(f'<circle cx="{d["x"]}" cy="{d["y"]}" r="44" fill="#fff" stroke="{d["col"]}" stroke-width="6"/>' + icon(d["ic"], d["x"], d["y"], 58, c=d["col"], bg="#fff"))
            elif kind == "thumb":
                cy_ = d["y"] + d["h"] / 2
                ax_, cx_ = d["x"] + d["w"] * 0.27, d["x"] + d["w"] * 0.7
                k_ = 24
                col_ = RED if is_dead else d["col"]
                if is_dead:
                    glow.append(f'<rect x="{d["x"] - 26}" y="{d["y"] - 26}" width="{d["w"] + 52}" height="{d["h"] + 52}" rx="30" fill="{RED}"/>')
                body.append(f'<rect x="{d["x"]}" y="{d["y"]}" width="{d["w"]}" height="{d["h"]}" rx="10" fill="{"#FFD9DA" if is_dead else "#fff"}" stroke="{col_}" stroke-width="9"/>')
                if d.get("who"):
                    body.append(icon(d["who"], ax_, cy_, 66, c=d["col"], bg="#fff"))
                if is_dead:
                    body.append(f'<circle cx="{cx_}" cy="{cy_}" r="38" fill="{RED}"/>'
                                f'<path d="M{cx_ - k_ * 0.8},{cy_ - k_ * 0.8} l{1.6 * k_},{1.6 * k_} m0,{-1.6 * k_} l{-1.6 * k_},{1.6 * k_}" stroke="#fff" stroke-width="13" stroke-linecap="round"/>')
                else:
                    body.append(f'<circle cx="{cx_}" cy="{cy_}" r="38" fill="#12A150"/>'
                                f'<path d="M{cx_ - k_ * 0.85},{cy_ + 2} l{k_ * 0.6},{k_ * 0.65} l{k_ * 1.1},{-k_ * 1.3}" fill="none" stroke="#fff" stroke-width="13" stroke-linecap="round" stroke-linejoin="round"/>')
            if is_c:
                cul.append((d["x"], d["y"], d.get("r") or 50))
        o.append(f'<g opacity="0.3" filter="url(#soft)">{"".join(glow)}</g>')
        o.extend(rib)
        o.extend(body)
        for cx, cy, r in cul:
            if not gone:
                o.append(burst(cx, cy, max(r * 1.5, 105), RED))
                o.append(f'<circle cx="{cx}" cy="{cy}" r="{max(r * 0.8, 58)}" fill="#fff"/>')
                if culprit_ic:
                    o.append(icon(culprit_ic, cx, cy, max(r * 1.1, 80), c=RED, bg="#fff", sw=7))
        o.append("</g>")
        self.add("minis", "".join(o))

    # ---- breaks as lanes: each way in runs left to right to its answer; the burst sits where it fails,
    #      everything after it on the lanes it cuts is red and ends in a cross
    def lane_card(self, x, y, w, h, lanes, nodes, culprit, cut, label=None, label_at=None, term=False, link=None, lane_gap=None, top=44, dim=None, rr=23):
        dim = dim or {}
        AMB = "#E89A00"
        o = [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="#fff" stroke="{RED}" stroke-width="3.5"/>']
        gap = lane_gap or (h - 96) / max(len(lanes) - 1, 1)
        xa, xb = x + 66, x + w - 66
        ly = lambda r: y + top + r * gap
        fx = lambda t: xa + t * (xb - xa)
        # lanes
        for i, ln in enumerate(lanes):
            yy, c = ly(i), cut.get(i)
            wd = ln.get("wd", 10)
            if c is None and i in dim:  # still answers, but with less: thinner, amber
                o.append(f'<path d="M{xa},{yy} H{fx(dim[i]):.0f}" stroke="{ln["col"]}" stroke-width="{wd}" fill="none"/>')
                o.append(f'<path d="M{fx(dim[i]):.0f},{yy} H{xb}" stroke="{AMB}" stroke-width="{wd + 12}" opacity="0.25" stroke-linecap="round" fill="none"/>')
                o.append(f'<path d="M{fx(dim[i]):.0f},{yy} H{xb}" stroke="{ln["col"]}" stroke-width="{max(wd * 0.35, 3):.0f}" fill="none"/>')
            elif c is None:
                o.append(f'<path d="M{xa},{yy} H{xb}" stroke="{ln["col"]}" stroke-width="{wd}" fill="none"/>')
            else:
                o.append(f'<path d="M{xa},{yy} H{fx(c):.0f}" stroke="{ln["col"]}" stroke-width="{wd}" fill="none"/>')
                o.append(f'<path d="M{fx(c):.0f},{yy} H{xb}" stroke="{RED}" stroke-width="{wd + 14}" opacity="0.22" stroke-linecap="round" fill="none"/>')
                o.append(f'<path d="M{fx(c):.0f},{yy} H{xb}" stroke="{RED}" stroke-width="{max(wd * 0.7, 5):.0f}" stroke-dasharray="5 6" fill="none"/>')
        # nodes
        for nd in nodes:
            r0, r1 = nd["rows"]
            cx_, cy_ = fx(nd["fx"]), (ly(r0) + ly(r1)) / 2
            ry = (rr - 2) + (ly(r1) - ly(r0)) / 2
            is_c = culprit.get("node") == nd["id"]
            dead = nd["id"] in culprit.get("dead_nodes", ())
            fill = RED if dead else nd["fill"]
            if is_c and culprit.get("gone"):
                o.append(f'<rect x="{cx_ - 23:.0f}" y="{cy_ - ry - 2:.0f}" width="46" height="{2 * ry + 4:.0f}" rx="23" fill="#fff" stroke="{RED}" stroke-width="3.5" stroke-dasharray="6 5"/>')
                o.append(icon(nd["ic"], cx_, cy_, 26, c=RED, bg="#fff", sw=5))
            elif is_c and nd.get("shape") == "cyl":
                o.append(burst(cx_, cy_, 52, RED))
                o.append(cylinder(cx_, cy_, 40, 2 * ry - 6, "#FFB3B6", RED, 3.5))
                o.append(f'<circle cx="{cx_:.0f}" cy="{cy_:.0f}" r="17" fill="#fff"/>' + icon(culprit.get("ic") or "cross", cx_, cy_, 24, c=RED, bg="#fff", sw=6))
            elif is_c:
                o.append(burst(cx_, cy_, 40 if ry < 30 else 46, RED))
                if ry >= 30:
                    o.append(f'<rect x="{cx_ - 24:.0f}" y="{cy_ - ry - 6:.0f}" width="48" height="{2 * ry + 12:.0f}" rx="24" fill="{RED}"/>')
                o.append(f'<circle cx="{cx_:.0f}" cy="{cy_:.0f}" r="20" fill="#fff"/>' + icon(culprit.get("ic") or nd["ic"], cx_, cy_, 27, c=RED, bg="#fff", sw=6))
            elif nd.get("shape") == "cyl":
                o.append(cylinder(cx_, cy_, 40, 2 * ry - 6, fill, INK if not dead else RED, 2.5))
            else:
                o.append(f'<rect x="{cx_ - 21:.0f}" y="{cy_ - ry:.0f}" width="42" height="{2 * ry:.0f}" rx="21" fill="{fill}"/>' + icon(nd["ic"], cx_, cy_, 25, c="#fff", bg=fill, sw=5))
        # a culprit that is not a node: a burst on the lanes it cuts
        if culprit.get("node") is None:
            r0, r1 = culprit["rows"]
            cx_, cy_ = fx(culprit["fx"]), (ly(r0) + ly(r1)) / 2
            if r1 == r0 and culprit.get("shape") == "cyl":
                o.append(burst(cx_, cy_, 44, RED) + cylinder(cx_, cy_, 40, 30, "#FFB3B6", RED, 3.5))
            elif r1 > r0 and culprit.get("shape") == "cyl":
                o.append(burst(cx_, cy_, 50, RED) + cylinder(cx_, cy_, 40, ly(r1) - ly(r0) + 2 * rr - 10, "#FFB3B6", RED, 3.5))
            elif r1 > r0:
                o.append(f'<rect x="{cx_ - 22:.0f}" y="{ly(r0) - rr - 4:.0f}" width="44" height="{ly(r1) - ly(r0) + 2 * rr + 8:.0f}" rx="22" fill="{RED}"/>')
            if r1 == r0 and culprit.get("shape") == "cyl":
                pass
            else:
              o.append((burst(cx_, cy_, 40, RED) if culprit.get("shape") != "cyl" else "") + f'<circle cx="{cx_:.0f}" cy="{cy_:.0f}" r="21" fill="#fff"/>' + icon(culprit["ic"], cx_, cy_, 30, c=RED, bg="#fff", sw=6))
        if link:  # the wound travels: dotted red from the culprit to where the lane is cut
            (t0, r0), (t1, r1) = link
            o.append(f'<path d="M{fx(t0):.0f},{ly(r0):.0f} L{fx(t1):.0f},{ly(r1):.0f}" stroke="{RED}" stroke-width="4" stroke-dasharray="2 7" stroke-linecap="round" fill="none"/>'
                     f'<circle cx="{fx(t1):.0f}" cy="{ly(r1):.0f}" r="9" fill="{RED}"/>')
        # ends: who (left), verdict (right)
        for i, ln in enumerate(lanes):
            yy = ly(i)
            q = rr / 23
            o.append(f'<circle cx="{x + 38}" cy="{yy}" r="{rr}" fill="#fff" stroke="{ln["col"]}" stroke-width="3.5"/>' + icon(ln["ic"], x + 38, yy, 30 * q, c=ln["col"], bg="#fff"))
            vx = x + w - 38
            if i in cut:
                o.append(f'<circle cx="{vx}" cy="{yy}" r="{rr}" fill="{RED}"/><path d="M{vx - 10 * q},{yy - 10 * q} l{20 * q},{20 * q} m0,{-20 * q} l{-20 * q},{20 * q}" stroke="#fff" stroke-width="{6 * q:.1f}" stroke-linecap="round"/>')
            elif i in dim:  # half: something is silently missing
                o.append(f'<circle cx="{vx}" cy="{yy}" r="{rr}" fill="#fff" stroke="{AMB}" stroke-width="4"/><path d="M{vx},{yy - rr} a{rr},{rr} 0 0 0 0,{2 * rr} z" fill="{AMB}"/>')
            else:
                o.append(f'<circle cx="{vx}" cy="{yy}" r="{rr}" fill="#12A150"/><path d="M{vx - 11 * q},{yy + 1} l{8 * q},{8 * q} l{14 * q},{-17 * q}" fill="none" stroke="#fff" stroke-width="{6 * q:.1f}" stroke-linecap="round" stroke-linejoin="round"/>')
        self.add("minis", "".join(o))
        if label:
            lx, ly_, anc = label_at
            if term:
                wd_ = len(label) * 19 * 0.6 + 18
                x0 = lx if anc == "start" else lx - wd_
                self.add("top", f'<rect x="{x0:.0f}" y="{ly_ - 24}" width="{wd_:.0f}" height="32" rx="7" fill="{INK}"/>'
                                f'<text class="lit term" x="{x0 + 9:.0f}" y="{ly_}" text-anchor="start">{esc(label)}</text>')
            else:
                self.chip(lx, ly_, label, anchor=anc, fill="#FFF1F1", stroke=RED, layer="top")

    def render(self):
        defs = (f'<pattern id="hatch" width="14" height="14" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="14" height="14" fill="none"/><path d="M0 0 V14" stroke="{HATCH}" stroke-width="3"/></pattern>'
                f'<pattern id="hatch2" width="9" height="9" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><path d="M0 0 V9" stroke="#8D98AB" stroke-width="2.2"/></pattern>'
                f'<filter id="soft" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="22"/></filter>')
        body = "\n".join("\n".join(self.layers[k]) for k in self.LAYERS)
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">\n'
                f'<style>{CSS}</style>\n<defs>{defs}</defs>\n{body}\n</svg>\n')

    def save(self, path):
        Path(path).write_text(self.render())
