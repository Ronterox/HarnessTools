"""On-screen pins and say bubbles: the separate process pins.py drives (`python -m deskpilot.overlay`).

GTK3 + cairo. Every window is override-redirect (never managed or focused) with WM_CLASS deskpilot-pin and an empty
input shape, so clicks and keys reach whatever is underneath. The one exception is the small ✕ that appears while
the pointer rests on a pin. With a compositor the windows are RGBA and antialiased; without one (the Xvfb sandbox)
each window is shaped to its drawn pixels, and the windows beneath get backing store, so unmapping ours restores
what was under it at once: a grab right after does not depend on the app underneath repainting (save-under is a
no-op on current X servers).

Protocol, JSON lines. In (stdin): {"op": "add" | "say" | "clear" | "hide" | "show", "seq": n, ...}; a request with
a "seq" is answered {"seq": n, "ok": bool, ...}; hide's answer has "settle": seconds to wait before a grab. Out (stdout), unasked: {"ev": "state", "id", "rect", "bbox",
"visible", "mapped"} whenever a pin moves, shows or hides; {"ev": "gone", "id", "why": "closed" | "window_gone" |
"expired"}. id 0 is the say bubble. hide unmaps everything intersecting its rect and keeps whatever comes to
intersect it hidden until show. Exits on stdin EOF (the server is gone: so are its marks).
"""
from __future__ import annotations

import json
import math
import queue
import sys
import threading
import time

import cairo
import gi
import numpy as np

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkX11", "3.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GdkX11, GLib, Gtk, Pango, PangoCairo  # noqa: E402,F401  (GdkX11: get_xid)
from Xlib import X, display as xdisplay, error as xerror  # noqa: E402
from Xlib.ext import shape  # noqa: E402

ACCENT, DARK, LIGHT = (0xd9 / 255, 0x77 / 255, 0x57 / 255), (0x1f / 255, 0x1e / 255, 0x1d / 255), \
    (0xf5 / 255, 0xf4 / 255, 0xef / 255)
STROKE = 4          # shape stroke; a 1 px dark outline on each side keeps it visible on any background
HEAD_LEN, HEAD_W, SHAFT = 24, 24, 6
NOTE_W, NOTE_FONT, NOTE_PAD = 380, 16, (12, 8)
SAY_W, SAY_FONT, SAY_PAD = 640, 21, (18, 12)
XBTN = 22
FADE_IN, FADE_OUT = 0.12, 0.3
HOVER_TICKS = 2     # the pointer must rest this many 50 ms polls on a pin before its ✕ shows (not on a fly-over)


# ---------------------------------------------------------------- geometry (screen px; boxes are x, y, w, h)

def _inter(a, b) -> bool:
    if b is None:
        return True
    return a[0] < b[0] + max(b[2], 1) and b[0] < a[0] + a[2] and a[1] < b[1] + max(b[3], 1) and b[1] < a[1] + a[3]


def _inside(box, px, py) -> bool:
    return box is not None and box[0] <= px < box[0] + box[2] and box[1] <= py < box[1] + box[3]


def _union(boxes):
    boxes = [b for b in boxes if b]
    x0 = min(b[0] for b in boxes)
    y0 = min(b[1] for b in boxes)
    x1 = max(b[0] + b[2] for b in boxes)
    y1 = max(b[1] + b[3] for b in boxes)
    return x0, y0, x1 - x0, y1 - y0


def _nearest(r, px, py):
    return min(max(px, r[0]), r[0] + r[2]), min(max(py, r[1]), r[1] + r[3])


def _clamp_box(x, y, w, h, mon):
    mx, my, mw, mh = mon
    return max(mx, min(x, mx + mw - w)), max(my, min(y, my + mh - h))


def _rooms(r, mon) -> dict:
    mx, my, mw, mh = mon
    return {"right": mx + mw - (r[0] + r[2]), "left": r[0] - mx, "below": my + mh - (r[1] + r[3]), "above": r[1] - my}


def _beside(r, w, h, mon, gap):
    """(x, y, side) for a w×h box next to r: the first side with room, else the roomiest; kept on the monitor."""
    rooms = _rooms(r, mon)
    need = {"right": w + gap, "left": w + gap, "below": h + gap, "above": h + gap}
    side = next((s for s in ("right", "left", "below", "above") if rooms[s] >= need[s]),
                max(rooms, key=lambda s: rooms[s] - need[s]))
    cx, cy = r[0] + r[2] / 2, r[1] + r[3] / 2
    x, y = {"right": (r[0] + r[2] + gap, cy - h / 2), "left": (r[0] - gap - w, cy - h / 2),
            "below": (cx - w / 2, r[1] + r[3] + gap), "above": (cx - w / 2, r[1] - gap - h)}[side]
    x, y = _clamp_box(x, y, w, h, mon)
    return x, y, side


def _op_box(op):
    k = op[0]
    if k == "ellipse":
        _, cx, cy, rx, ry = op
        return cx - rx - 4, cy - ry - 4, 2 * rx + 8, 2 * ry + 8
    if k == "rrect":
        _, x, y, w, h, _r = op
        return x - 4, y - 4, w + 8, h + 8
    if k in ("arrow", "leader"):
        x0, y0, x1, y1 = op[1:5]
        m = HEAD_W if k == "arrow" else 6
        return min(x0, x1) - m, min(y0, y1) - m, abs(x1 - x0) + 2 * m, abs(y1 - y0) + 2 * m
    if k == "path":
        xs, ys = [p[0] for p in op[1]], [p[1] for p in op[1]]
        m = HEAD_W if op[3] else 6
        return min(xs) - m, min(ys) - m, max(xs) - min(xs) + 2 * m, max(ys) - min(ys) + 2 * m
    if k == "callout":
        x, y, w, h = op[1:5]
        boxes = [(x - 2, y - 2, w + 4, h + 4)]
        if op[7]:
            xs, ys = [p[0] for p in op[7]], [p[1] for p in op[7]]
            boxes.append((min(xs) - 2, min(ys) - 2, max(xs) - min(xs) + 4, max(ys) - min(ys) + 4))
        return _union(boxes)
    raise ValueError(k)


def _overlaps(a, b) -> bool:
    return a[0] < b[0] + max(b[2], 1) and b[0] < a[0] + a[2] and a[1] < b[1] + max(b[3], 1) and b[1] < a[1] + a[3]


def callout_candidates(near, w, h, mon, gap):
    """[(x, y, distance)] for a w×h callout around the box near: the 4 sides (centred, and edge-aligned both ways)
    and 4 diagonals, at 3 distances, kept on the monitor."""
    nx, ny, nw, nh = near
    cx, cy = nx + nw / 2, ny + nh / 2
    out = []
    for d in (gap, gap + 36, gap + 96):
        e = d * 0.7
        for x, y in ((nx + nw + d, cy - h / 2), (nx - d - w, cy - h / 2), (cx - w / 2, ny + nh + d),
                     (cx - w / 2, ny - d - h), (nx + nw + e, ny + nh + e), (nx - e - w, ny + nh + e),
                     (nx + nw + e, ny - e - h), (nx - e - w, ny - e - h),
                     (nx, ny + nh + d), (nx + nw - w, ny + nh + d), (nx, ny - d - h), (nx + nw - w, ny - d - h),
                     (nx + nw + d, ny), (nx + nw + d, ny + nh - h), (nx - d - w, ny), (nx - d - w, ny + nh - h)):
            x, y = _clamp_box(x, y, w, h, mon)
            out.append((x, y, math.hypot(x + w / 2 - cx, y + h / 2 - cy)))
    return out


class Busyness:
    """How much is drawn under a box of a screen grab: the share of pixels on an edge (text, icons, controls) at half
    resolution. Flat background, even a smooth gradient, scores ~0."""
    STEP, EDGE = 2, 40

    def __init__(self, img, ox: int, oy: int):
        g = np.asarray(img)[::self.STEP, ::self.STEP, :3].astype(np.int16).sum(axis=2)
        e = np.zeros(g.shape, np.bool_)
        e[:, 1:] |= np.abs(np.diff(g, axis=1)) > self.EDGE
        e[1:, :] |= np.abs(np.diff(g, axis=0)) > self.EDGE
        self.ii = np.pad(e.astype(np.int32).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
        self.ox, self.oy = ox, oy

    def __call__(self, box) -> float:
        s, (hh, ww) = self.STEP, self.ii.shape
        x0 = min(max(int((box[0] - self.ox) // s), 0), ww - 1)
        y0 = min(max(int((box[1] - self.oy) // s), 0), hh - 1)
        x1 = min(max(int((box[0] + box[2] - self.ox) // s), 0), ww - 1)
        y1 = min(max(int((box[1] + box[3] - self.oy) // s), 0), hh - 1)
        if x1 <= x0 or y1 <= y0:
            return 0.0
        ii = self.ii
        return float(ii[y1, x1] - ii[y0, x1] - ii[y1, x0] + ii[y0, x0]) / ((x1 - x0) * (y1 - y0))


def pick_spot(cands, w, h, busy, reject):
    """The calmest candidate box not overlapping any of reject; near ones win ties (5 % buckets). None if all
    overlap."""
    best = None
    for x, y, dist in cands:
        box = (x, y, w, h)
        if any(_overlaps(box, r) for r in reject if r):
            continue
        key = (round(busy(box) * 20), dist)
        if best is None or key < best[0]:
            best = (key, x, y)
    return None if best is None else (best[1], best[2])


def _int_box(b):
    x0, y0 = math.floor(b[0]), math.floor(b[1])
    return x0, y0, max(1, math.ceil(b[0] + b[2]) - x0), max(1, math.ceil(b[1] + b[3]) - y0)


def _bezier(pts, closed):
    """Catmull-Rom through pts as cubic segments [(p1, c1, c2, p2)]; its control points stay near the points."""
    n = len(pts)
    segs = []
    for i in range(n if closed else n - 1):
        p0 = pts[(i - 1) % n] if closed or i > 0 else pts[i]
        p1, p2 = pts[i], pts[(i + 1) % n]
        p3 = pts[(i + 2) % n] if closed or i + 2 < n else p2
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        segs.append((p1, c1, c2, p2))
    return segs


def _path_op(pts, closed=False, head=False):
    """("path", control points, segments, head): the control points bound it (for its box)."""
    segs = _bezier(pts, closed)
    ctrl = [q for sg in segs for q in sg]
    return ("path", ctrl, segs, bool(head and not closed))


def _callout(x, y, size, layout, pad, tail=None):
    return ("callout", x, y, size[0], size[1], layout, pad, tail)


def layout_pin(shape, rect, start, text, mon, measure, points=None, closed=False, head=False, spot=None):
    """Drawing ops (screen coords) for a pin, and the box they cover. points (path only) are relative to rect's
    top-left. spot(near, w, h, gap, reject) -> (x, y) | None places a text callout (None: the side with most room)."""
    rx, ry, rw, rh = rect
    cx, cy = rx + rw / 2, ry + rh / 2
    ops = []
    target = None  # where a text callout's leader ends: a function from the callout centre to a point
    if shape == "circle":
        ex, ey = max(rw / 2 + 10, 14), max(rh / 2 + 10, 14)
        ops.append(("ellipse", cx, cy, ex, ey))
        outer = (cx - ex, cy - ey, 2 * ex, 2 * ey)

        def target(px, py):
            a = math.atan2((py - cy) / ey, (px - cx) / ex)
            return cx + ex * math.cos(a), cy + ey * math.sin(a)
    elif shape == "box":
        outer = (rx - 6, ry - 6, rw + 12, rh + 12)
        ops.append(("rrect", *outer, 8))

        def target(px, py):
            return _nearest(outer, px, py)
    elif shape == "arrow":
        if start is not None:
            tx, ty = start
        else:
            side = max(_rooms(rect, mon).items(), key=lambda kv: kv[1])[0]
            tx, ty = {"right": (rx + rw + 120, cy), "left": (rx - 120, cy),
                      "below": (cx, ry + rh + 120), "above": (cx, ry - 120)}[side]
        hx, hy = _nearest(rect, tx, ty)
        if math.hypot(tx - hx, ty - hy) < 16:  # the tail sits on the target: come from above instead
            tx, ty = cx, ry - 120
            hx, hy = _nearest(rect, tx, ty)
        ops.append(("arrow", tx, ty, hx, hy))
        outer = None
    elif shape == "underline":
        y = ry + rh + 3 + STROKE / 2
        x0, x1 = rx - 4, rx + rw + 4
        sag = min(2.0, (x1 - x0) / 60)  # a slight hand-drawn sag
        ops.append(_path_op([(x0, y), ((x0 + x1) / 2, y + sag), (x1, y)]))
        outer = (x0, y - STROKE / 2, x1 - x0, STROKE)

        def target(px, py):
            return _nearest(outer, px, py)
    elif shape == "path":
        pts = [(rx + dx, ry + dy) for dx, dy in points or ()]
        if len(pts) < 2:
            raise ValueError("a path needs at least 2 points")
        ops.append(_path_op(pts, closed, head))
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        outer = (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))

        def target(px, py):
            return min(pts, key=lambda q: (q[0] - px) ** 2 + (q[1] - py) ** 2)
    elif shape == "note":
        outer = None
    else:
        raise ValueError(shape)
    if text:
        size, lay = measure(text, NOTE_FONT, NOTE_W - 2 * NOTE_PAD[0], bold=True)
        w, h = size[0] + 2 * NOTE_PAD[0], size[1] + 2 * NOTE_PAD[1]
        if shape == "arrow":
            ux, uy = tx - hx, ty - hy
            n = math.hypot(ux, uy) or 1.0
            ux, uy = ux / n, uy / n
            bx, by = tx + ux * (w / 2 + 6) - w / 2, ty + uy * (h / 2 + 6) - h / 2
            bx, by = _clamp_box(bx, by, w, h, mon)
            ops.insert(0, _callout(bx, by, (w, h), lay, NOTE_PAD))
        else:
            near = outer or rect
            gap = 28 if shape == "note" else 18
            pos = spot(near, w, h, gap, [rect, outer]) if spot else None
            bx, by = pos if pos else _beside(near, w, h, mon, gap)[:2]
            ccx, ccy = bx + w / 2, by + h / 2
            px, py = target(ccx, ccy) if target else _nearest(rect, ccx, ccy)
            ax, ay = _nearest((bx, by, w, h), px, py)
            ops.insert(0, ("leader", ax, ay, px, py, shape == "note"))
            ops.insert(1, _callout(bx, by, (w, h), lay, NOTE_PAD))
    elif shape == "note":  # a note without text still marks its spot
        ops.append(("ellipse", cx, cy, max(rw / 2 + 10, 14), max(rh / 2 + 10, 14)))
    return ops, _int_box(_union([_op_box(o) for o in ops]))


def layout_say(text, rect, mon, measure):
    size, lay = measure(text, SAY_FONT, SAY_W - 2 * SAY_PAD[0], bold=True)
    w, h = size[0] + 2 * SAY_PAD[0], size[1] + 2 * SAY_PAD[1]
    tail = None
    if rect is None:
        x, y = mon[0] + (mon[2] - w) / 2, mon[1] + 56
    else:
        x, y, side = _beside(rect, w, h, mon, 16)
        cx, cy = rect[0] + rect[2] / 2, rect[1] + rect[3] / 2
        if side in ("right", "left"):
            ty = min(max(cy, y + 12), y + h - 12)
            ex = x if side == "right" else x + w
            tip = ex - 13 if side == "right" else ex + 13
            tail = ((ex, ty - 8), (tip, ty), (ex, ty + 8))
        else:
            tx = min(max(cx, x + 12), x + w - 12)
            ey = y if side == "below" else y + h
            tip = ey - 13 if side == "below" else ey + 13
            tail = ((tx - 8, ey), (tx, tip), (tx + 8, ey))
    ops = [_callout(x, y, (w, h), lay, SAY_PAD, tail)]
    return ops, _int_box(_union([_op_box(o) for o in ops]))


# ---------------------------------------------------------------- painting

def _rrect_path(cr, x, y, w, h, r):
    r = min(r, w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def _stroke2(cr, color, width):
    cr.set_source_rgb(*DARK)
    cr.set_line_width(width + 2)
    cr.stroke_preserve()
    cr.set_source_rgb(*color)
    cr.set_line_width(width)
    cr.stroke()


def paint(cr, ops, color):
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    for op in ops:
        k = op[0]
        if k == "ellipse":
            _, cx, cy, rx, ry = op
            cr.save()
            cr.translate(cx, cy)
            cr.scale(rx, ry)
            cr.arc(0, 0, 1, 0, 2 * math.pi)
            cr.restore()
            _stroke2(cr, color, STROKE)
        elif k == "rrect":
            _rrect_path(cr, *op[1:6])
            _stroke2(cr, color, STROKE)
        elif k == "arrow":
            _, tx, ty, hx, hy = op
            n = math.hypot(hx - tx, hy - ty) or 1.0
            ux, uy = (hx - tx) / n, (hy - ty) / n
            bx, by = hx - ux * HEAD_LEN, hy - uy * HEAD_LEN
            cr.move_to(tx, ty)
            cr.line_to(bx + ux * 2, by + uy * 2)
            _stroke2(cr, color, SHAFT)
            cr.move_to(hx, hy)
            cr.line_to(bx - uy * HEAD_W / 2, by + ux * HEAD_W / 2)
            cr.line_to(bx + uy * HEAD_W / 2, by - ux * HEAD_W / 2)
            cr.close_path()
            cr.set_source_rgb(*color)
            cr.fill_preserve()
            cr.set_source_rgb(*DARK)
            cr.set_line_width(1.5)
            cr.stroke()
        elif k == "path":
            _, _ctrl, segs, head = op
            if head:  # the head sits on the last point, along the curve's end tangent; the stroke stops at its base
                p1, c1, c2, p2 = segs[-1]
                ux, uy = p2[0] - c2[0], p2[1] - c2[1]
                if math.hypot(ux, uy) < 1e-6:
                    ux, uy = p2[0] - p1[0], p2[1] - p1[1]
                n = math.hypot(ux, uy) or 1.0
                ux, uy = ux / n, uy / n
                bx, by = p2[0] - ux * (HEAD_LEN - 2), p2[1] - uy * (HEAD_LEN - 2)
                segs = segs[:-1] + [(p1, c1, (c2[0] + bx - p2[0], c2[1] + by - p2[1]), (bx, by))]
            cr.move_to(*segs[0][0])
            for _p1, c1, c2, p2 in segs:
                cr.curve_to(*c1, *c2, *p2)
            if segs[0][0] == segs[-1][3] and len(segs) > 2:
                cr.close_path()
            _stroke2(cr, color, STROKE)
            if head:
                hx, hy = op[2][-1][3]
                bx, by = hx - ux * HEAD_LEN, hy - uy * HEAD_LEN
                cr.move_to(hx, hy)
                cr.line_to(bx - uy * HEAD_W / 2, by + ux * HEAD_W / 2)
                cr.line_to(bx + uy * HEAD_W / 2, by - ux * HEAD_W / 2)
                cr.close_path()
                cr.set_source_rgb(*color)
                cr.fill_preserve()
                cr.set_source_rgb(*DARK)
                cr.set_line_width(1.5)
                cr.stroke()
        elif k == "leader":
            _, ax, ay, px, py, dot = op
            cr.move_to(ax, ay)
            cr.line_to(px, py)
            _stroke2(cr, color, 2)
            if dot:
                cr.arc(px, py, 4, 0, 2 * math.pi)
                cr.set_source_rgb(*color)
                cr.fill_preserve()
                cr.set_source_rgb(*DARK)
                cr.set_line_width(1)
                cr.stroke()
        elif k == "callout":
            _, x, y, w, h, lay, pad, tail = op
            if tail:
                cr.move_to(*tail[0])
                for p in tail[1:]:
                    cr.line_to(*p)
                cr.close_path()
                cr.set_source_rgb(*DARK)
                cr.fill_preserve()
                cr.set_source_rgb(*color)
                cr.set_line_width(2)
                cr.stroke()
            _rrect_path(cr, x + 1, y + 1, w - 2, h - 2, 8)
            cr.set_source_rgba(*DARK, 0.95)
            cr.fill_preserve()
            cr.set_source_rgb(*color)
            cr.set_line_width(2)
            cr.stroke()
            cr.set_source_rgb(*LIGHT)
            cr.move_to(x + pad[0], y + pad[1])
            PangoCairo.update_layout(cr, lay)
            PangoCairo.show_layout(cr, lay)


def _color(name):
    if not name:
        return ACCENT
    c = Gdk.RGBA()
    return (c.red, c.green, c.blue) if c.parse(name) else ACCENT


_mctx = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))


def measure(text, px, wrap, bold=False):
    lay = PangoCairo.create_layout(_mctx)
    fd = Pango.FontDescription.from_string("Sans Bold" if bold else "Sans")
    fd.set_absolute_size(px * Pango.SCALE)
    lay.set_font_description(fd)
    lay.set_width(int(wrap * Pango.SCALE))
    lay.set_wrap(Pango.WrapMode.WORD_CHAR)
    lay.set_text(text, -1)
    _ink, logical = lay.get_pixel_extents()
    return (logical.width, logical.height), lay


# ---------------------------------------------------------------- the process

class Item:
    def __init__(self, iid, kind, rect, win, text, color):
        self.id, self.kind, self.rect, self.win, self.text, self.color = iid, kind, rect, win, text, _color(color)
        self.rel = self.start_rel = self.start = None
        self.ops, self.box, self.origin = [], (0, 0, 1, 1), (0, 0)
        self.visible, self.suppressed, self.mapped = True, False, False
        self.window = self.xid = None
        self.expires = self.fade_in = self.fade_out = None
        self.last = None

    def alpha(self, now):
        a = 1.0
        if self.fade_in is not None:
            a = min(a, (now - self.fade_in) / FADE_IN)
        if self.fade_out is not None:
            a = min(a, 1.0 - (now - self.fade_out) / FADE_OUT)
        return max(0.0, min(1.0, a))


class Overlay:
    def __init__(self):
        self.gdisp = Gdk.Display.get_default()
        screen = Gdk.Screen.get_default()
        self.composited = screen.is_composited()
        self.rgba = screen.get_rgba_visual() if self.composited else None
        self.x = xdisplay.Display()
        self.x.set_error_handler(lambda *a: None)  # async errors on windows that just went away
        self.root = self.x.screen().root
        self.atoms = {n: self.x.intern_atom(n) for n in (
            "_NET_CURRENT_DESKTOP", "_NET_WM_DESKTOP", "_NET_WM_STATE", "_NET_WM_STATE_HIDDEN")}
        self.items: dict[int, Item] = {}
        self.episode: list | None = None  # rects hidden since the last show
        self.xowner, self.xrect, self.hover = None, None, (None, 0)
        self.xbtn = self._make_xbtn()
        self.q: queue.Queue = queue.Queue()
        self.fading = False
        # no compositor: windows beneath ours get backing store (when the server has it), else a grab waits a little
        self.backing = not self.composited and self.x.screen().backing_store != X.NotUseful
        self.settle = 0.0 if self.composited or self.backing else 0.03
        self.bs_done: set[int] = set()
        GLib.timeout_add(50, self._pointer_tick)
        GLib.timeout_add(100, self._follow_tick)

    # ---- io

    def reader(self):
        for line in sys.stdin:
            try:
                self.q.put(json.loads(line))
            except ValueError:
                continue
            GLib.idle_add(self._drain, priority=GLib.PRIORITY_HIGH)
        GLib.idle_add(Gtk.main_quit)

    def emit(self, obj):
        try:
            sys.stdout.write(json.dumps(obj) + "\n")
            sys.stdout.flush()
        except (BrokenPipeError, OSError, ValueError):
            Gtk.main_quit()

    def _drain(self):
        while True:
            try:
                msg = self.q.get_nowait()
            except queue.Empty:
                return False
            seq = msg.get("seq")
            try:
                reply = getattr(self, "op_" + msg.get("op", ""))(msg)
            except Exception as e:
                reply = {"ok": False, "error": f"{type(e).__name__}: {e}"}
            if seq is not None:
                self.emit({"seq": seq, **(reply or {"ok": True})})

    # ---- ops

    def op_add(self, m):
        rect = tuple(m["rect"])
        it = Item(m["id"], m["shape"], rect, m.get("win"), m.get("text"), m.get("color"))
        start = tuple(m["start"]) if m.get("start") else None
        if it.win:
            try:
                ox, oy = self._origin(it.win)
            except xerror.XError:
                return {"ok": False, "error": f"window 0x{it.win:x} not found"}
            it.rel = (rect[0] - ox, rect[1] - oy)
            it.start_rel = (start[0] - ox, start[1] - oy) if start else None
        it.start = start
        mon = self._mon(rect[0] + rect[2] / 2, rect[1] + rect[3] / 2)
        ops, box = layout_pin(it.kind, rect, start, it.text, mon, measure, points=m.get("points"),
                              closed=bool(m.get("closed")), head=bool(m.get("head")), spot=self._spot(mon))
        self._place(it, ops, box)
        if it.win:
            self._follow([it], self.root.query_tree().children)
            if it.id not in self.items:
                return {"ok": False, "error": f"window 0x{it.win:x} not found"}
        else:
            self._apply(it)
        self.gdisp.sync()
        return {"ok": True, "rect": list(it.rect), "bbox": list(self._eff(it)), "visible": it.visible,
                "mapped": it.mapped}

    def op_say(self, m):
        old = self.items.get(0)
        if old:
            self._destroy(old)
        rect = tuple(m["rect"]) if m.get("rect") else None
        it = Item(0, "say", rect, None, m["text"], m.get("color"))
        if rect is not None:
            mon = self._mon(rect[0] + rect[2] / 2, rect[1] + rect[3] / 2)
        else:
            mon = None
            if m.get("win"):
                try:
                    g = self.x.create_resource_object("window", m["win"]).get_geometry()
                    ox, oy = self._origin(m["win"])
                    mon = self._mon(ox + g.width / 2, oy + g.height / 2)
                except xerror.XError:
                    pass
            if mon is None:
                p = self.root.query_pointer()
                mon = self._mon(p.root_x, p.root_y)
        ops, box = layout_say(it.text, rect, mon, measure)
        now = time.monotonic()
        it.expires = now + float(m.get("seconds") or 4.0)
        if self.composited:
            it.fade_in = now
        self._place(it, ops, box)
        self._apply(it)
        self.gdisp.sync()
        self._start_fading()
        return {"ok": True, "bbox": list(self._eff(it)), "mapped": it.mapped}

    def op_clear(self, m):
        ids = m.get("ids")
        gone = [i for i in (ids if ids is not None else sorted(self.items)) if i and i in self.items]
        for i in gone:
            self._destroy(self.items[i])
        self.gdisp.sync()
        return {"ok": True, "ids": gone}

    def op_hide(self, m):
        rect = tuple(m["rect"]) if m.get("rect") else None
        if rect is None or self.episode == [None] or len(self.episode or []) >= 32:
            self.episode = [None]
        else:
            self.episode = (self.episode or []) + [rect]
        for it in list(self.items.values()):
            if it.mapped and _inter(self._eff(it), rect):
                it.suppressed = True
            self._apply(it)
        self.gdisp.sync()  # the server has unmapped them (and, backing store, restored what was beneath) before the ack
        return {"ok": True, "settle": self.settle}

    def op_show(self, m):
        self.episode = None
        for it in list(self.items.values()):
            it.suppressed = False
            self._apply(it)
        self.gdisp.flush()
        return {"ok": True}

    # ---- windows

    def _spot(self, mon):
        """Callout placement for layout_pin: one grab of the candidates' neighbourhood, the calmest spot that covers
        neither the target, the shape, nor another pin's callout."""
        def spot(near, w, h, gap, reject):
            cands = callout_candidates(near, w, h, mon, gap)
            x0, y0, rw, rh = _int_box(_union([(x, y, w, h) for x, y, _d in cands]))
            x1, y1 = min(x0 + rw, mon[0] + mon[2]), min(y0 + rh, mon[1] + mon[3])
            x0, y0 = max(x0, mon[0]), max(y0, mon[1])
            if x1 - x0 < 2 or y1 - y0 < 2:
                return None
            try:
                img = self.root.get_image(x0, y0, x1 - x0, y1 - y0, X.ZPixmap, 0xFFFFFFFF)
                arr = np.frombuffer(img.data, np.uint8).reshape(y1 - y0, x1 - x0, 4)
            except Exception:  # an odd depth, a server error: the side with most room will do
                return None
            return pick_spot(cands, w, h, Busyness(arr, x0, y0), reject + self._callouts())
        return spot

    def _callouts(self):
        """Current boxes of the visible pins' and say bubble's callouts."""
        out = []
        for it in self.items.values():
            if not it.visible:
                continue
            dx, dy = it.box[0] - it.origin[0], it.box[1] - it.origin[1]
            out += [(op[1] + dx, op[2] + dy, op[3], op[4]) for op in it.ops if op[0] == "callout"]
        return out

    def _origin(self, win):
        t = self.root.translate_coords(self.x.create_resource_object("window", win), 0, 0)
        return t.x, t.y

    def _mon(self, x, y):
        g = self.gdisp.get_monitor_at_point(int(x), int(y)).get_geometry()
        return g.x, g.y, g.width, g.height

    def _new_window(self, w, h, draw, inputs: bool):
        win = Gtk.Window(type=Gtk.WindowType.POPUP)
        win.set_wmclass("deskpilot-pin", "deskpilot-pin")
        win.set_app_paintable(True)
        win.set_accept_focus(False)
        if self.rgba is not None:
            win.set_visual(self.rgba)
        win.set_default_size(w, h)
        win.resize(w, h)
        win.connect("draw", draw)
        win.realize()
        self.gdisp.sync()  # the X window exists before our own connection touches it
        xid = win.get_window().get_xid()
        xw = self.x.create_resource_object("window", xid)
        if not inputs:  # click-through: an empty input shape
            xw.shape_rectangles(shape.SO.Set, shape.SK.Input, X.YXBanded, 0, 0, [])
        self.x.sync()
        return win, xid

    def _shape(self, xid, w, h, fn):
        """No compositor: shape the window to its drawn pixels. Set on our own connection and synced, because GDK
        would only apply it after the map, showing the whole box for a moment."""
        if self.composited:
            return
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
        cr = cairo.Context(surf)
        cr.set_antialias(cairo.ANTIALIAS_NONE)
        fn(cr)
        reg = Gdk.cairo_region_create_from_surface(surf)
        rects = [(r.x, r.y, r.width, r.height) for r in (reg.get_rectangle(i) for i in range(reg.num_rectangles()))]
        self.x.create_resource_object("window", xid).shape_rectangles(
            shape.SO.Set, shape.SK.Bounding, X.YXBanded, 0, 0, rects)
        self.x.sync()

    def _place(self, it, ops, box):
        it.ops, it.box, it.origin = ops, box, (box[0], box[1])
        win, it.xid = self._new_window(box[2], box[3], lambda w, cr: self._draw(it, cr), inputs=False)
        win.move(box[0], box[1])

        def mask(cr):
            cr.translate(-box[0], -box[1])
            paint(cr, ops, it.color)
        self._shape(it.xid, box[2], box[3], mask)
        it.window = win
        self.items[it.id] = it

    def _draw(self, it, cr):
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        if not self.composited:
            cr.set_antialias(cairo.ANTIALIAS_NONE)  # matches the shape mask: no dark fringe
        cr.translate(-it.origin[0], -it.origin[1])
        a = it.alpha(time.monotonic()) if self.composited else 1.0
        if a < 1.0:
            cr.push_group()
            paint(cr, it.ops, it.color)
            cr.pop_group_to_source()
            cr.paint_with_alpha(a)
        else:
            paint(cr, it.ops, it.color)
        return True

    def _eff(self, it):
        return _union([it.box, self.xrect]) if self.xowner == it.id and self.xrect else it.box

    def _backing_store(self, children=None):
        """No compositor: give every window that ours may cover backing store (automatic redirection), so the server
        repaints it itself when ours unmap, instead of an Expose the app answers some ms later."""
        if not self.backing:
            return
        try:
            children = self.root.query_tree().children if children is None else children
        except xerror.XError:
            return
        ours = {it.xid for it in self.items.values()} | {self.xbtn.get_window().get_xid()}
        ids = {w.id for w in children}
        self.bs_done &= ids
        changed = False
        for w in children:
            if w.id in self.bs_done or w.id in ours:
                continue
            try:
                a = w.get_attributes()
                if a.win_class == X.InputOutput and a.backing_store == X.NotUseful:
                    w.change_attributes(backing_store=X.WhenMapped)
                    changed = True
                self.bs_done.add(w.id)
            except xerror.XError:
                pass
        if changed:
            self.x.sync()  # in effect before GDK maps ours on its own connection

    def _apply(self, it):
        want = it.visible and not it.suppressed and it.window is not None
        if want and self.episode and any(_inter(self._eff(it), r) for r in self.episode):
            it.suppressed, want = True, False  # came into a region being captured: stays hidden until show
        if want != it.mapped:
            if want:
                self._backing_store()
                it.window.show()
                it.window.get_window().raise_()
                if self.xowner is not None and self.xowner in self.items:
                    self.xbtn.get_window().raise_()
            else:
                if self.xowner == it.id:
                    self._xbtn_hide()
                it.window.hide()
            it.mapped = want
        self._state(it)

    def _state(self, it):
        s = (it.rect, self._eff(it), it.visible, it.mapped)
        if s != it.last:
            it.last = s
            self.emit({"ev": "state", "id": it.id, "rect": list(it.rect) if it.rect else None,
                       "bbox": list(s[1]), "visible": it.visible, "mapped": it.mapped})

    def _destroy(self, it):
        if self.xowner == it.id:
            self._xbtn_hide()
        self.items.pop(it.id, None)
        if it.window is not None:
            it.window.destroy()
            it.window = None

    def _gone(self, it, why):
        self._destroy(it)
        self.gdisp.flush()
        self.emit({"ev": "gone", "id": it.id, "why": why})

    # ---- ✕

    def _make_xbtn(self):
        def draw(w, cr):
            cr.set_operator(cairo.OPERATOR_SOURCE)
            cr.set_source_rgba(0, 0, 0, 0)
            cr.paint()
            cr.set_operator(cairo.OPERATOR_OVER)
            self._paint_x(cr)
            return True
        win, xid = self._new_window(XBTN, XBTN, draw, inputs=True)
        win.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        win.connect("button-press-event", self._xbtn_click)
        self._shape(xid, XBTN, XBTN, self._paint_x)
        return win

    def _paint_x(self, cr):
        c = XBTN / 2
        color = self.items[self.xowner].color if self.xowner in self.items else ACCENT
        cr.arc(c, c, c - 1, 0, 2 * math.pi)
        cr.set_source_rgb(*DARK)
        cr.fill_preserve()
        cr.set_source_rgb(*color)
        cr.set_line_width(2)
        cr.stroke()
        cr.set_source_rgb(*LIGHT)
        cr.set_line_width(2.2)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        d = 4.5
        cr.move_to(c - d, c - d)
        cr.line_to(c + d, c + d)
        cr.move_to(c + d, c - d)
        cr.line_to(c - d, c + d)
        cr.stroke()

    def _xbtn_show(self, it):
        bx, by, bw, bh = it.box
        mon = self._mon(bx + bw / 2, by + bh / 2)
        x, y = _clamp_box(bx + bw - 14, by - 8, XBTN, XBTN, mon)  # outside the corner: never over the target
        self.xowner, self.xrect = it.id, (int(x), int(y), XBTN, XBTN)
        self.xbtn.move(int(x), int(y))
        self.xbtn.show()
        self.xbtn.get_window().raise_()
        self.xbtn.queue_draw()
        self._state(it)

    def _xbtn_hide(self):
        owner = self.items.get(self.xowner)
        self.xowner, self.xrect = None, None
        self.xbtn.hide()
        if owner is not None:
            self._state(owner)

    def _xbtn_click(self, _w, ev):
        it = self.items.get(self.xowner)
        if it is not None and ev.button == 1:
            self._gone(it, "closed")
        return True

    # ---- polling

    def _pointer_tick(self):
        if not self.items:
            return True
        try:
            p = self.root.query_pointer()
        except Exception:
            return True
        px, py, now = p.root_x, p.root_y, time.monotonic()
        say = self.items.get(0)
        if say is not None:
            over = say.mapped and _inside(say.box, px, py)
            if say.fade_out is not None and over:
                say.fade_out, say.expires = None, now + 1.0  # hover brings it back
                say.window.queue_draw()
            elif say.fade_out is None and now >= say.expires and not over:
                if self.composited and say.mapped:
                    say.fade_out = now
                    self._start_fading()
                else:
                    self._gone(say, "expired")
        owner = self.items.get(self.xowner)
        if owner is not None and owner.mapped and (_inside(owner.box, px, py) or _inside(self.xrect, px, py)):
            return True
        if self.xowner is not None:
            self._xbtn_hide()
        cand = max((i for i in self.items.values() if i.id and i.mapped and _inside(i.box, px, py)),
                   key=lambda i: i.id, default=None)
        if cand is None:
            self.hover = (None, 0)
            return True
        n = self.hover[1] + 1 if self.hover[0] == cand.id else 1
        self.hover = (cand.id, n)
        if n >= HOVER_TICKS:
            self._xbtn_show(cand)
        return True

    def _start_fading(self):
        if self.composited and not self.fading:
            self.fading = True
            GLib.timeout_add(16, self._fade_tick)

    def _fade_tick(self):
        now, busy = time.monotonic(), False
        for it in list(self.items.values()):
            if it.fade_in is not None and now - it.fade_in >= FADE_IN:
                it.fade_in = None
                it.window.queue_draw()
            if it.fade_out is not None and now - it.fade_out >= FADE_OUT:
                self._gone(it, "expired")
                continue
            if it.fade_in is not None or it.fade_out is not None:
                busy = True
                it.window.queue_draw()
        self.fading = busy
        return busy

    def _follow_tick(self):
        if not self.items:
            return True
        try:
            children = self.root.query_tree().children
        except Exception:
            return True
        followed = [i for i in self.items.values() if i.win]
        if followed:
            self._follow(followed, children)
        self._backing_store(children)
        self._keep_on_top(children)
        self.gdisp.flush()
        return True

    def _card(self, w, name):
        try:
            p = w.get_full_property(self.atoms[name], X.AnyPropertyType)
        except xerror.XError:
            return None
        return int(p.value[0]) if p is not None and len(p.value) else None

    def _win_state(self, wid, order, desk):
        """(origin, shown, stack index of its frame) of a client window; XError when it is gone."""
        w = self.x.create_resource_object("window", wid)
        ox, oy = self._origin(wid)
        shown = w.get_attributes().map_state == X.IsViewable
        if shown:
            d = self._card(w, "_NET_WM_DESKTOP")
            if desk is not None and d is not None and d != 0xFFFFFFFF and d != desk:
                shown = False
        if shown:
            st = w.get_full_property(self.atoms["_NET_WM_STATE"], X.AnyPropertyType)
            if st is not None and self.atoms["_NET_WM_STATE_HIDDEN"] in st.value:
                shown = False
        f = w
        for _ in range(16):
            r = f.query_tree()
            if r.parent.id in (self.root.id, 0):
                break
            f = r.parent
        return (ox, oy), shown, order.get(f.id, -1)

    def _covered(self, px, py, above, cache):
        for w in above:
            key = ("g", w.id)
            if key not in cache:
                try:
                    a = w.get_attributes()
                    if a.map_state != X.IsViewable or a.override_redirect or a.win_class == X.InputOnly:
                        cache[key] = None
                    else:
                        g = w.get_geometry()
                        cache[key] = (g.x, g.y, g.width + 2 * g.border_width, g.height + 2 * g.border_width)
                except xerror.XError:
                    cache[key] = None
            if _inside(cache[key], px, py):
                return True
        return False

    def _follow(self, items, children):
        order = {w.id: n for n, w in enumerate(children)}
        desk = self._card(self.root, "_NET_CURRENT_DESKTOP")
        cache: dict = {}
        for it in items:
            try:
                if it.win not in cache:
                    cache[it.win] = self._win_state(it.win, order, desk)
                (ox, oy), shown, idx = cache[it.win]
            except xerror.XError:
                self._gone(it, "window_gone")
                continue
            nx, ny = ox + it.rel[0], oy + it.rel[1]
            dx, dy = nx - it.rect[0], ny - it.rect[1]
            if dx or dy:
                it.rect = (nx, ny, it.rect[2], it.rect[3])
                it.box = (it.box[0] + dx, it.box[1] + dy, it.box[2], it.box[3])
                if it.start:
                    it.start = (ox + it.start_rel[0], oy + it.start_rel[1])
                it.window.move(it.box[0], it.box[1])
                if self.xowner == it.id:
                    self._xbtn_hide()
            cx, cy = it.rect[0] + it.rect[2] / 2, it.rect[1] + it.rect[3] / 2
            above = children[idx + 1:] if idx >= 0 else []
            it.visible = shown and not self._covered(cx, cy, above, cache)
            self._apply(it)

    def _keep_on_top(self, children):
        """Raise our mapped windows again when something viewable got stacked above them."""
        ours = {it.xid for it in self.items.values() if it.mapped}
        low = next((n for n, w in enumerate(children) if w.id in ours), None)
        if low is None:
            return
        known = {it.xid for it in self.items.values()} | {self.xbtn.get_window().get_xid()}
        for w in children[low + 1:]:
            if w.id in known:
                continue
            try:
                a = w.get_attributes()
            except xerror.XError:
                continue
            if a.map_state == X.IsViewable and a.win_class == X.InputOutput:
                break
        else:
            return
        for it in sorted(self.items.values(), key=lambda i: i.id):
            if it.mapped:
                it.window.get_window().raise_()
        if self.xowner is not None:
            self.xbtn.get_window().raise_()


def main() -> None:
    ov = Overlay()
    threading.Thread(target=ov.reader, daemon=True).start()
    Gtk.main()


if __name__ == "__main__":
    main()
