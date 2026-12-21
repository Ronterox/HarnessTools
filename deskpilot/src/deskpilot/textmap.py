"""Text map of a screen region: where text, controls, shapes and empty space are, as one character
grid a model can read (and click from) without an image. Conventions follow the sketch tool's ASCII
mask (HarnessTools/sketch/README.md): 2:1 cells, text written literally on top of everything."""
from __future__ import annotations

import math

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


def _background(a: np.ndarray) -> np.ndarray:
    """The most common colour (16 levels a channel, on every 4th pixel), as its members' mean."""
    s = a[::4, ::4].reshape(-1, 3).astype(np.int32)
    keys = (s[:, 0] >> 4) << 8 | (s[:, 1] >> 4) << 4 | (s[:, 2] >> 4)
    return s[keys == np.bincount(keys).argmax()].mean(axis=0)


def text_map(rect, *, img: Image.Image | None = None, ocr_lines: list | None = None,
             elements: list | None = None, cols: int = 120) -> str:
    """The map of screen rect (x, y, w, h). img: rect already grabbed (else grabbed now). ocr_lines:
    vision.ocr_lines() of it (else OCR'd now). elements: a11y elements (.short, .name, .box) whose
    buttons and fields are drawn as [Name] / _Name_. Numbers are screen px of cell centres."""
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
        return 0 <= r < rows and not any(taken[r][c:c + n]) and not (c and taken[r][c - 1])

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
                or box[0] >= x0 + W or box[1] >= y0 + H or box[0] + box[2] <= x0 or box[1] + box[3] <= y0:
            continue
        controls.append(box)
        clear(box)
        n = col(box[0] + box[2] - 1) - col(box[0]) + 1
        label = f"_{name}_".ljust(min(n, 30), "_") if field else f"[{name}]"
        place(row(box[1] + box[3] / 2), col(box[0]), label)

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
        under = grid[row(cy)][col(bx):col(bx + bw - 1) + 1]
        if sum(map(str.isalnum, text)) < 4 and under.count("░") * 2 >= len(under):
            continue   # OCR noise on an image ("aa", "i,"): keep the shading
        clear((bx, by, bw, bh))
        place(row(cy), col(bx), text)

    L = len(str(y0 + H))
    head = [f"text map {W}x{H} at {x0},{y0}, 1 cell = {cw:.3g}x{ch:.3g} px, numbers = screen px of "
            f"cell centres; {LEGEND}"]
    ruler = [" "] * (cols + 8)
    for c in range(0, cols, 10):
        for i, chr_ in enumerate(f"|{x0 + int((c + 0.5) * cw)}"):
            ruler[c + i] = chr_
    head.append(" " * (L + 1) + "".join(ruler).rstrip())
    body, run = [], []

    def flush():
        if len(run) == 1:
            body.append(f"{run[0]:>{L}}")
        elif run:
            body.append(f"{'…':>{L}} {run[0]}-{run[-1]} empty")
        run.clear()

    for r in range(rows):
        yc = y0 + int((r + 0.5) * ch)
        line = "".join(grid[r]).rstrip()
        if line:
            flush()
            body.append(f"{yc:>{L}} {line}")
        else:
            run.append(yc)
    flush()
    return "\n".join(head + body)
