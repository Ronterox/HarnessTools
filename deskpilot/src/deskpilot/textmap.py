"""Text map of a screen region: where text, controls, shapes and empty space are, as one character
grid a model can read (and click from) without an image. Conventions follow the sketch tool's ASCII
mask (HarnessTools/sketch/README.md): 2:1 cells, text written literally on top of everything."""
from __future__ import annotations

import math
import time

import numpy as np
from PIL import Image, ImageChops

from . import vision

INK_T = 40           # a pixel is ink when a colour channel differs this much from the background
FILL_F = 0.5         # a cell at least this much ink is a fill/image (░); less is an edge/stroke (#)
MIN_CELL_PX = 8      # narrowest cell: a small window gets fewer columns, so its text fits literally
BUTTONS = {"button", "toggle", "menubutton", "checkbox", "radio", "tab", "menu", "menuitem", "combo"}
FIELDS = {"entry", "password", "spin"}
LEGEND = ("text literal, [button] _field_, # edge/stroke/icon, ░ fill/image, blank = background, "
          "… = empty rows")
# v2 (objects= or inputs= given): objects as boxes, deskpilot's own recent inputs, window-px rulers
BUDGET = 4800   # chars (~1.5k tokens): a v2 map over this drops loose strokes, then takes fewer columns
LEGEND2 = ("┌o12 label┐ object (┏━┓ focused), [o12 label] small one: target by id; text literal, "
           "[button] _field_, # stroke/icon, ░ fill/image, … empty rows, ⋮ same rows")
NEUTRAL = {"", "gray", "grey", "white", "black"}   # colours named only when they tell objects apart
ARROWS = "➜↘↓↙←↖↑↗"   # drag ends, by direction clockwise from right (y grows down)
INPUT_SYM = {"click": "✕", "drag": "●", "type": "⌨", "scroll": "⇕"}


def _ago(s: float) -> str:
    return f"{s:.0f}s ago" if s < 90 else f"{s / 60:.0f}min ago"


def _iou(a, b) -> float:
    iw = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    ih = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    i = max(0, iw) * max(0, ih)
    return i / (a[2] * a[3] + b[2] * b[3] - i or 1)


def _background(a: np.ndarray) -> np.ndarray:
    """The most common colour (16 levels a channel, on every 4th pixel), as its members' mean."""
    s = a[::4, ::4].reshape(-1, 3).astype(np.int32)
    keys = (s[:, 0] >> 4) << 8 | (s[:, 1] >> 4) << 4 | (s[:, 2] >> 4)
    return s[keys == np.bincount(keys).argmax()].mean(axis=0)


def text_map(rect, *, img: Image.Image | None = None, ocr_lines: list | None = None,
             elements: list | None = None, objects: list | None = None, inputs: list | None = None,
             cols: int = 120) -> str:
    """The map of screen rect (x, y, w, h). img: rect already grabbed (else grabbed now). ocr_lines:
    vision.ocr_lines() of it (else OCR'd now). elements: a11y elements (.short, .name, .box) whose
    buttons and fields are drawn as [Name] / _Name_. Numbers are screen px of cell centres.
    objects (objects.Obj: .id .kind .label .color .box (screen px)) are drawn as ┌o12 label┐ boxes,
    or [o12 label] when under 2 cells; inputs (server._RECENT dicts: t, kind, at, to, text) as ✕ click,
    ●·· drag ➜, ⌨ typed, ⇕ scroll, numbered newest first with their ages in the header. With either
    given, the rulers are window px (rect-relative), the header gives rect's screen offset."""
    x0, y0, W, H = (int(v) for v in rect)
    if W <= 0 or H <= 0:
        raise ValueError(f"empty region {W}x{H} at {x0},{y0} (a minimized or unmapped window?)")
    if img is None:
        img = vision.grab(rect)
    if img.size != (W, H):
        img = img.resize((W, H))
    if ocr_lines is None:
        ocr_lines = vision.ocr_lines(rect, img=img)
    cols = max(1, min(cols, W // MIN_CELL_PX or 1))
    cw = W / cols
    ch = 2 * cw
    rows = max(1, math.ceil(H / ch - 1e-9))

    img = img.convert("RGB")
    bg = tuple(int(v) for v in _background(np.asarray(img)))
    r_, g_, b_ = ImageChops.difference(img, Image.new("RGB", img.size, bg)).split()
    ink = (np.asarray(ImageChops.lighter(ImageChops.lighter(r_, g_), b_)) > INK_T).astype(np.uint16)
    xs = np.minimum(W, np.floor(np.arange(cols + 1) * cw).astype(int))
    ys = np.minimum(H, np.floor(np.arange(rows + 1) * ch).astype(int))
    counts = np.add.reduceat(np.add.reduceat(ink, ys[:-1], axis=0), xs[:-1], axis=1)
    area = np.outer(np.diff(ys), np.diff(xs))
    grid = np.where(counts >= FILL_F * area, "░", np.where(counts >= np.maximum(3, 0.02 * area), "#", " "))
    grid = grid.tolist()
    taken = [[False] * cols for _ in range(rows)]   # text and control cells: nothing overwrites them
    v2 = objects is not None or inputs is not None   # ("b" = an object's border: kept, but text may abut)
    objs = [o for o in objects or () if o.box and o.box[2] > 0 and o.box[3] > 0 and o.box[0] < x0 + W
            and o.box[1] < y0 + H and o.box[0] + o.box[2] > x0 and o.box[1] + o.box[3] > y0]

    def col(x):
        return min(cols - 1, max(0, int((x - x0) / cw)))

    def row(y):
        return min(rows - 1, max(0, int((y - y0) / ch)))

    def clear(box):
        bx, by, bw, bh = box
        for r in range(row(by), row(by + bh - 1) + 1):
            for c in range(col(bx), col(bx + bw - 1) + 1):
                if not taken[r][c]:
                    grid[r][c] = " "

    def free(r, c, n):
        return 0 <= r < rows and not any(taken[r][c:c + n]) and not (c and taken[r][c - 1] is True)

    def write(r, c, s):
        for i, chr_ in enumerate(s):
            if c + i >= cols or taken[r][c + i]:
                if i:
                    grid[r][c + i - 1] = "…"
                return
            grid[r][c + i], taken[r][c + i] = chr_, True
        if c + len(s) < cols and not taken[r][c + len(s)]:   # a gap, so the next label can't abut
            grid[r][c + len(s)], taken[r][c + len(s)] = " ", True

    def place(r, c, s):
        """At its cell, else the row below/above, else truncated there, else shifted right."""
        for rr in (r, r + 1, r - 1):
            if free(rr, c, len(s)):
                return write(rr, c, s)
        if free(r, c, 3):
            return write(r, c, s)
        for c2 in range(c + 1, cols - 2):
            if free(r, c2, 3):
                return write(r, c2, s)

    controls = []
    for e in elements or ():
        short, name = getattr(e, "short", ""), " ".join((getattr(e, "name", "") or "").split())[:40]
        field = getattr(e, "editable", False) or short in FIELDS
        if not (field or (short in BUTTONS and name)):
            continue
        box = e.box
        if not box or box[2] <= 0 or box[3] <= 0 or box[2] * box[3] > W * H / 4 \
                or box[0] >= x0 + W or box[1] >= y0 + H or box[0] + box[2] <= x0 or box[1] + box[3] <= y0 \
                or any(_iou(box, o.box) >= 0.5 for o in objs):   # drawn as that object instead
            continue
        controls.append(box)
        clear(box)
        n = col(box[0] + box[2] - 1) - col(box[0]) + 1
        label = f"_{name}_".ljust(min(n, 30), "_") if field else f"[{name}]"
        place(row(box[1] + box[3] / 2), col(box[0]), label)

    colours: dict = {}
    for o in objs:
        colours.setdefault(" ".join((o.label or "").split()).lower(), set()).add(o.color or "")
    named = []   # (box, label) of drawn objects: OCR text they already name isn't written again
    for o in sorted(objs, key=lambda o: -o.box[2] * o.box[3]):   # containers first, nested on top
        lab = " ".join((o.label or "").split())
        named.append((o.box, lab.lower()))
        show = o.color and (o.color not in NEUTRAL or len(colours[lab.lower()]) > 1)
        tag = f"{o.id} {lab or o.kind}" + (f" {o.color}" if show else "")
        bx, by, bw, bh = o.box
        c0, c1, r0, r1 = col(bx), col(bx + bw - 1), row(by), row(by + bh - 1)
        if c1 - c0 - 1 < len(o.id) + 2 or r1 == r0 or bh < 1.5 * ch:   # small (or no room for its id)
            clear(o.box)
            place(row(by + bh / 2), min(c0, max(0, cols - len(tag) - 2)), f"[{tag}]")   # not cut at the edge
            continue
        if bw * bh <= W * H / 4:   # the box stands for its ink; a big container keeps what's inside
            clear(o.box)
        hv, vt, tl, tr, bl, br = "━┃┏┓┗┛" if getattr(o, "focused", False) or getattr(o, "selected", False) \
            else "─│┌┐└┘"
        inner = c1 - c0 - 1
        top = tag if len(tag) <= inner else tag[:inner - 1] + "…"
        top = (top + hv * inner)[:inner]
        for r in range(r0, r1 + 1):
            edge = r in (r0, r1)
            for c in range(c0, c1 + 1):
                if not edge and c not in (c0, c1) or taken[r][c]:
                    continue
                if c in (c0, c1):
                    s = (tl if c == c0 else tr) if r == r0 else (bl if c == c0 else br) if r == r1 else vt
                else:
                    s = top[c - c0 - 1] if r == r0 else hv
                grid[r][c], taken[r][c] = s, (True if r == r0 and c0 < c < c1 and s != hv else "b")

    labels = []
    for line in ocr_lines:
        got = vision.ocr_labels([line])
        if not got:   # no word boxes (lines not from the last ocr_lines()): estimate one
            x, y, text = line
            w = 7 * len(text)
            got = [(x - w / 2, y - 8, w, 16, text)]
        labels += got
    for bx, by, bw, bh, text in sorted(labels, key=lambda b: (b[1], b[0])):
        cx, cy = bx + bw / 2, by + bh / 2
        if any(b[0] <= cx < b[0] + b[2] and b[1] <= cy < b[1] + b[3] for b in controls):
            continue   # the control's own label
        if any(b[0] <= cx < b[0] + b[2] and b[1] <= cy < b[1] + b[3] and " ".join(text.split()).lower() in lab
               for b, lab in named):
            continue   # the object's label, on its border already
        under = grid[row(cy)][col(bx):col(bx + bw - 1) + 1]
        if sum(map(str.isalnum, text)) < 4 and under.count("░") * 2 >= len(under):
            continue   # OCR noise on an image ("aa", "i,"): keep the shading
        clear((bx, by, bw, bh))
        place(row(cy), col(bx), text)

    def inside(p):
        return p is not None and x0 <= p[0] < x0 + W and y0 <= p[1] < y0 + H

    def mark(p, s):   # input marks go over everything: where it happened matters most
        r, c = row(p[1]), col(p[0])
        c = min(c, cols - len(s))
        for i, chr_ in enumerate(s):
            grid[r][c + i], taken[r][c + i] = chr_, True

    def w(p):
        return f"w:{p[0] - x0},{p[1] - y0}" if inside(p) else f"s:{p[0]},{p[1]} off map"

    done, now = [], time.time()
    recent = (inputs or [])[-8:]
    for n, e in zip(range(len(recent), 0, -1), recent):   # oldest drawn first, newest on top; 1 = newest
        kind, at, to = e.get("kind"), e.get("at"), e.get("to")
        sym = INPUT_SYM.get(kind, "")
        text = " ".join(str(e.get("text") or "").split())
        text = text if len(text) <= 24 else text[:23] + "…"
        if kind == "drag" and at and to:
            ra, ca, rb, cb = row(at[1]), col(at[0]), row(to[1]), col(to[0])
            steps = max(abs(rb - ra), abs(cb - ca))
            every = 2 if abs(cb - ca) > abs(rb - ra) else 1   # a dot every other column, every row
            for i in range(every, steps, every):
                r, c = round(ra + (rb - ra) * i / steps), round(ca + (cb - ca) * i / steps)
                if inside(at) and inside(to) and not taken[r][c]:
                    grid[r][c] = "·"
            arrow = ARROWS[round(math.atan2(to[1] - at[1], to[0] - at[0]) / (math.pi / 4)) % 8]
            if inside(to):
                mark(to, arrow)
            what = f"{sym}{n}{arrow} drag {w(at)}→{w(to)}"
        elif kind == "type":
            what = f"{sym}{n} typed {text!r}" + (f" {w(at)}" if at else "")
        elif kind == "key":
            what = f"{n} key {text}"
        else:
            what = f"{sym}{n} {kind}" + (f" {w(at)}" if at else "")
        if sym and inside(at):
            mark(at, f"{sym}{n}")
        done.append(f"{what} {_ago(now - e.get('t', now))}")

    L = len(str((H if v2 else y0 + H)))
    if v2:
        head = [f"text map of window {W}x{H} at s:{x0},{y0} (screen = w: + that), cell {cw:.3g}x{ch:.3g} "
                f"px, numbers = w: window px of cell centres; {LEGEND2}"]
        if done:
            head.append("deskpilot's inputs here (newest first): " + "; ".join(reversed(done)))
    else:
        head = [f"text map {W}x{H} at {x0},{y0}, 1 cell = {cw:.3g}x{ch:.3g} px, numbers = screen px of "
                f"cell centres; {LEGEND}"]
    ox, oy = (0, 0) if v2 else (x0, y0)
    ruler = [" "] * (cols + 8)
    for c in range(0, cols, 10):
        for i, chr_ in enumerate(f"|{ox + int((c + 0.5) * cw)}"):
            ruler[c + i] = chr_
    head.append(" " * (L + 1) + "".join(ruler).rstrip())
    out = "\n".join(head + _body(grid, rows, L, oy, ch, v2))
    if v2 and len(out) > BUDGET:   # loose strokes go first, then detail: fewer, bigger cells
        for r in range(rows):
            for c in range(cols):
                if not taken[r][c] and grid[r][c] == "#":
                    grid[r][c] = " "
        out = "\n".join(head + _body(grid, rows, L, oy, ch, v2))
        if len(out) > BUDGET and cols > 40:
            return text_map(rect, img=img, ocr_lines=ocr_lines, elements=elements, objects=objects,
                            inputs=inputs, cols=cols * 4 // 5)
    return out


def _body(grid, rows, L, oy, ch, v2) -> list[str]:
    """The map's rows, numbered by cell-centre y; empty runs (and, v2, repeated rows) collapsed."""
    body, run, same = [], [], []

    def flush():
        if len(run) == 1:
            body.append(f"{run[0]:>{L}}")
        elif run:
            body.append(f"{'…':>{L}} {run[0]}-{run[-1]} empty")
        run.clear()
        flush_same()

    def flush_same():
        if len(same) == 1:
            body.append(f"{same[0][0]:>{L}} {same[0][1]}")
        elif same:
            body.append(f"{'⋮':>{L}} {same[0][0]}-{same[-1][0]} same as above")
        same.clear()

    prev = None
    for r in range(rows):
        yc = oy + int((r + 0.5) * ch)
        line = "".join(grid[r]).rstrip()
        if v2 and line and line == prev:   # the inside of a tall box, a long stroke: one line
            same.append((yc, line))
        elif line:
            flush()
            body.append(f"{yc:>{L}} {line}")
        else:
            flush_same()
            run.append(yc)
        prev = line
    flush()
    return body
