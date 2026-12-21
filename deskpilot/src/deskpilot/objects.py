"""Named objects on a window, targeted in plain words: "yellow button top right", "GAME LOOP text", "o12".

detect() merges three sources into one list of Obj with ids o1, o2, ... in reading order:
  tree  accessibility elements with a real box (controls, links, named text);
  ocr   OCR'd text, words merged into lines and lines into blocks (text the tree lacks: canvas, games);
  ink   connected regions that differ from the window's background (shapes, sticky notes, images, icons).
Text inside a shape becomes that shape's label; text on a tree control becomes its label.
resolve() scores every object against a target (label, kind, colour, position words) and returns the
best with a confidence; choose() is the caller's form that refuses when unsure, listing candidates."""
from __future__ import annotations

import colorsys
import difflib
import re
import time
from dataclasses import dataclass, field

import numpy as np

from . import vision, xutil

CONFIDENT = 0.6     # resolve(): below this the caller refuses
MARGIN = 0.1        # ... and also when the runner-up scores within this of the best
INK_T = 40          # a pixel is ink when a colour channel differs this much from the background
MAX_LABEL_BLOCKS = 3  # a region holding more text blocks than this is a panel, not one labelled shape
GAP = 20            # px between objects for to='below X' and friends

COLORS = ("red", "orange", "yellow", "green", "cyan", "blue", "purple", "pink", "brown", "gray", "white",
          "black")
_COLOR_SYN = {"grey": "gray", "violet": "purple", "magenta": "pink", "teal": "cyan", "turquoise": "cyan",
              "gold": "yellow", "silver": "gray", "dark": None, "light": None}
_NEAR = {frozenset(p) for p in (("yellow", "orange"), ("orange", "red"), ("orange", "brown"), ("red", "pink"),
                                ("pink", "purple"), ("purple", "blue"), ("blue", "cyan"), ("cyan", "green"),
                                ("gray", "white"), ("gray", "black"), ("red", "brown"))}
# kind words in a target -> the kind they name
_KIND_WORDS = {"button": "button", "btn": "button", "field": "field", "input": "field", "textbox": "field",
               "entry": "field", "text": "text", "label": "text", "word": "text", "words": "text",
               "title": "text", "heading": "text", "shape": "shape", "box": "shape", "rectangle": "shape",
               "rect": "shape", "square": "shape", "circle": "shape", "ellipse": "shape", "oval": "shape",
               "diamond": "shape", "note": "shape", "sticky": "shape", "card": "shape", "frame": "shape",
               "image": "image", "picture": "image", "photo": "image", "icon": "icon", "link": "link",
               "menu": "menu", "tab": "tab", "checkbox": "checkbox", "check": "checkbox", "radio": "radio",
               "line": "line", "arrow": "line", "panel": "panel"}
# how well an object of kind (key) fits a target that asked for kind (inner key)
_KIND_FIT = {"button": {"shape": 0.6, "icon": 0.6, "image": 0.4, "link": 0.6, "tab": 0.6, "menu": 0.5,
                        "checkbox": 0.5, "radio": 0.5, "text": 0.4},
             "text": {"shape": 0.5, "button": 0.5, "link": 0.7, "field": 0.4, "menu": 0.5, "tab": 0.5},
             "shape": {"button": 0.6, "image": 0.5, "panel": 0.7, "icon": 0.4, "line": 0.4},
             "image": {"icon": 0.7, "shape": 0.5},
             "icon": {"image": 0.7, "button": 0.7, "shape": 0.4},
             "field": {"shape": 0.4}, "link": {"text": 0.7, "button": 0.6},
             "menu": {"button": 0.6, "text": 0.4}, "line": {"shape": 0.5}, "panel": {"shape": 0.7}}
_WHERE_WORDS = {"top": "top", "upper": "top", "bottom": "bottom", "lower": "bottom", "left": "left",
                "right": "right", "center": "center", "centre": "center", "middle": "center"}
_FILLER = {"the", "a", "an", "on", "at", "in", "of", "to", "click", "press", "drag", "move", "corner", "side",
           "one", "that", "says", "saying", "named", "called", "labelled", "labeled", "with", "and",
           "hand", "part", "area", "please"}
# tree roles (short names) -> object kinds
_TREE_KIND = {"button": "button", "toggle": "button", "menubutton": "button", "entry": "field",
              "password": "field", "spin": "field", "combo": "field", "textbox": "field", "link": "link",
              "menu": "menu", "menuitem": "menu", "tab": "tab", "checkbox": "checkbox", "radio": "radio",
              "image": "image", "icon": "icon", "heading": "text", "label": "text", "static": "text",
              "paragraph": "text", "caption": "text", "item": "item", "cell": "cell", "slider": "slider",
              "switch": "checkbox", "treeitem": "item"}


@dataclass
class Obj:
    id: str
    kind: str
    label: str
    color: str
    box: tuple          # screen px x, y, w, h
    where: str
    source: str         # "tree" | "ocr" | "ink"
    at: tuple | None = None       # where to click/grab it (screen px); None = the box centre
    ref: str | None = None        # the accessibility ref of a tree object
    label_box: tuple | None = field(default=None, repr=False)

    @property
    def point(self) -> tuple[int, int]:
        if self.at is not None:
            return self.at
        x, y, w, h = self.box
        return x + w // 2, y + h // 2


LAST: dict = {}   # (display, window id) -> the objects of its last detect(): ids stay valid until the next
LAST_MS: dict = {}  # (display, window id) -> {"ocr": ms, "ink": ms, "total": ms} of that detect()


def _key(win) -> tuple:
    return (xutil.current_display(), win.id)


def last(win) -> list | None:
    """The objects of win's last detect(), or None."""
    return LAST.get(_key(win))


def where_of(box, rect) -> str:
    """The box centre's cell in a 3x3 grid of rect: 'top left', 'top', ..., 'center', ..., 'bottom right'."""
    x0, y0, W, H = rect
    cx, cy = box[0] + box[2] / 2 - x0, box[1] + box[3] / 2 - y0
    col = "left" if cx < W / 3 else "right" if cx >= 2 * W / 3 else ""
    row = "top" if cy < H / 3 else "bottom" if cy >= 2 * H / 3 else ""
    return " ".join(p for p in (row, col) if p) or "center"


def color_name(rgb) -> str:
    """A plain colour name for an RGB triple (HSV buckets)."""
    r, g, b = (float(v) / 255 for v in rgb[:3])
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    if v < 0.22:
        return "black"
    if s < 0.18 or (v < 0.45 and s < 0.3):
        return "white" if v > 0.86 else "gray" if v > 0.22 else "black"
    deg = h * 360
    if deg < 15 or deg >= 345:
        name = "pink" if s < 0.5 and v > 0.75 else "red"
    elif deg < 40:
        name = "orange"
    elif deg < 70:
        name = "yellow"
    elif deg < 165:
        name = "green"
    elif deg < 200:
        name = "cyan"
    elif deg < 250:
        name = "blue"
    elif deg < 290:
        name = "purple"
    else:
        name = "pink"
    if name in ("orange", "red") and v < 0.6:
        name = "brown"
    return name


def _dominant(px: np.ndarray) -> tuple | None:
    """The mean colour of the most common colour (32 levels a channel) among pixels px (N x 3)."""
    if not len(px):
        return None
    if len(px) > 20000:
        px = px[:: len(px) // 20000 + 1]
    q = px.astype(np.int32) >> 3
    keys = q[:, 0] << 10 | q[:, 1] << 5 | q[:, 2]
    return tuple(px[keys == np.bincount(keys).argmax()].mean(axis=0))


def _background(a: np.ndarray) -> np.ndarray:
    """The most common colour (16 levels a channel, on every 4th pixel), as its members' mean."""
    s = a[::4, ::4].reshape(-1, 3).astype(np.int32)
    keys = (s[:, 0] >> 4) << 8 | (s[:, 1] >> 4) << 4 | (s[:, 2] >> 4)
    return s[keys == np.bincount(keys).argmax()].mean(axis=0)


def _inside(inner, outer, pad: float = 0) -> bool:
    return (inner[0] >= outer[0] - pad and inner[1] >= outer[1] - pad
            and inner[0] + inner[2] <= outer[0] + outer[2] + pad and inner[1] + inner[3] <= outer[1] + outer[3] + pad)


def _center_in(inner, outer) -> bool:
    cx, cy = inner[0] + inner[2] / 2, inner[1] + inner[3] / 2
    return outer[0] <= cx < outer[0] + outer[2] and outer[1] <= cy < outer[1] + outer[3]


def _grow(b, pad: float) -> tuple:
    return (b[0] - pad, b[1] - pad, b[2] + 2 * pad, b[3] + 2 * pad)


def _overlap(a, b) -> float:
    """Area of the intersection of boxes a and b."""
    return (max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
            * max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])))


def _iou(a, b) -> float:
    ix = max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    inter = ix * iy
    return inter / float(a[2] * a[3] + b[2] * b[3] - inter) if inter else 0.0


def _union(boxes) -> tuple:
    x1 = min(b[0] for b in boxes); y1 = min(b[1] for b in boxes)
    x2 = max(b[0] + b[2] for b in boxes); y2 = max(b[1] + b[3] for b in boxes)
    return (int(x1), int(y1), int(x2 - x1), int(y2 - y1))


def text_blocks(labels: list) -> list[tuple[tuple, str]]:
    """OCR labels [(x, y, w, h, text)] merged into blocks [(box, text)]: a label right under a block's
    last line (gap < 0.8 line height, similar height, overlapping or aligned horizontally) joins it."""
    blocks: list[list] = []   # [box, text, last line box]
    for x, y, w, h, text in sorted(labels, key=lambda t: (t[1], t[0])):
        if not any(ch.isalnum() for ch in text):
            continue
        box = (x, y, w, h)
        for b in blocks:
            lx, ly, lw, lh = b[2]
            gap = y - (ly + lh)
            overlap = min(x + w, lx + lw) - max(x, lx)
            aligned = abs(x - lx) < lh or abs((x + w / 2) - (lx + lw / 2)) < lh
            if -0.3 * lh < gap < 0.8 * max(lh, h) and 0.6 < h / lh < 1.6 and (overlap > 0 or aligned):
                b[0], b[1], b[2] = _union([b[0], box]), f"{b[1]} {text}", box
                break
        else:
            blocks.append([box, text, box])
    return [(tuple(int(round(v)) for v in b[0]), b[1]) for b in blocks]


def _tree_items(elements: list, rect) -> list[dict]:
    """Tree elements worth an object: a real box mostly in rect, not a whole area, nested copies once."""
    x0, y0, W, H = rect
    out = []
    for e in elements:
        b = getattr(e, "box", None)
        name = " ".join((getattr(e, "name", "") or "").split())
        inter = getattr(e, "interactive", False)
        if not (name or inter):
            continue
        ok = bool(b) and b[2] > 1 and b[3] > 1 and b[0] > -10 and b[1] > -10
        if ok and (b[2] * b[3] > W * H / 4 or not _center_in(b, rect)):
            continue
        out.append({"el": e, "box": tuple(int(v) for v in b) if ok else None, "name": name,
                    "kind": "field" if getattr(e, "editable", False) else
                    _TREE_KIND.get(getattr(e, "short", ""), getattr(e, "short", "") or "item"),
                    "interactive": inter})
    kept: list[dict] = []
    for it in sorted(out, key=lambda t: -(t["box"][2] * t["box"][3]) if t["box"] else 0):
        b = it["box"]
        if b and any(k["box"] and (all(abs(p - q) <= 3 for p, q in zip(b, k["box"]))
                                   or (_center_in(b, k["box"]) and it["name"] and
                                       _norm(it["name"]) in _norm(k["name"]) and not it["interactive"]))
                     for k in kept):
            continue   # the same control twice, or a control's own label text
        kept.append(it)
    # a named area holding other items (toolbar, landmark, tab strip) is not one thing to click
    return [it for it in kept if it["interactive"] or not it["box"]
            or sum(1 for k in kept if k is not it and k["box"] and _center_in(k["box"], it["box"])) < 2]


def _norm(s: str) -> str:
    return vision._canon(s or "")


def detect(win, *, img=None, elements: list | None = None, lines: list | None = None,
           labels: list | None = None) -> list[Obj]:
    """Objects on win (anything with x, y, w, h and id), ids o1.. in reading order; remembered as
    win's last detect() (LAST). img: win's pixels already grabbed. elements: a11y elements (else read
    from the tree now; [] = none). lines: vision.ocr_lines() of img; labels: OCR labels
    [(x, y, w, h, text)] (else OCR'd now: the one OCR pass)."""
    t0 = time.perf_counter()
    rect = (int(win.x), int(win.y), int(win.w), int(win.h))
    x0, y0, W, H = rect
    if W <= 0 or H <= 0:
        raise RuntimeError(f"window {getattr(win, 'hex', win)} has no area {W}x{H} (minimized?)")
    if img is None:
        img = vision.grab(rect)
    img = img.convert("RGB")
    if img.size != (W, H):
        img = img.resize((W, H))
    if elements is None:
        elements = _tree_elements(win)
    t_ocr = time.perf_counter()
    if labels is None:
        if lines is None:
            lines = vision.ocr_lines(rect, img=img)
        labels = vision.ocr_labels(lines)
    t_ink = time.perf_counter()
    a = np.asarray(img)
    bg = _background(a)
    import cv2
    lut = (np.abs(np.arange(256)[:, None] - bg[None, :]) > INK_T).astype(np.uint8).reshape(256, 1, 3)
    d = cv2.LUT(a, lut)   # per channel: 1 where it differs from the background's by more than INK_T
    ink = cv2.max(cv2.max(d[:, :, 0], d[:, :, 1]), d[:, :, 2]) > 0

    objs: list[dict] = []   # kind, label, box, source, color (rgb or None), at, ref, label_box
    trees = _tree_items(elements, rect)
    # a 1-3 character "word" over 48 px tall is OCR reading a curve ("CO" on an ellipse), not text
    labels = [lb for lb in labels if lb[3] <= 48 or sum(ch.isalnum() for ch in lb[4]) > 3]
    every = text_blocks(labels)                     # all OCR blocks: their glyphs never become shapes
    blocks = [b for b in every if _wordy(b[1])]     # those that read as words ("aa", "4 A", "x0," don't)
    used = [False] * len(blocks)
    for it in trees:   # OCR text on a tree element is its label; a bogus box is placed at its name's text
        b = it["box"]
        if b is None:
            want = _norm(it["name"])
            hit = next((i for i, (bb, t) in enumerate(blocks) if not used[i] and want and _norm(t) == want), None)
            if hit is None:
                continue
            used[hit] = True
            b = it["box"] = blocks[hit][0]
        for i, (bb, t) in enumerate(blocks):
            if not used[i] and _center_in(bb, b):
                used[i] = True
                if not it["name"]:
                    it["name"] = t
        objs.append({"kind": it["kind"], "label": it["name"], "box": b, "source": "tree",
                     "ref": it["el"].ref() if it["interactive"] and hasattr(it["el"], "ref") else None})

    comps = _ink_components(a, ink, x0, y0)
    tree_boxes = [o["box"] for o in objs]
    shapes = []
    for c in comps:
        b = c["box"]
        if any(_overlap(b, _grow(bb, 0.35 * bb[3])) >= 0.85 * b[2] * b[3] for bb, _ in every):
            continue   # glyphs of a text block
        if any(_inside(b, tb, 2) or _iou(b, tb) > 0.5 for tb in tree_boxes):
            continue   # part of a tree control's rendering
        if sum(_center_in(tb, b) for tb in tree_boxes) >= 2:
            continue   # a bar or panel the tree's controls sit on
        shapes.append(c)
    fills = [c["box"] for c in shapes if c["layer"] == "fill"]
    # thin bits inside a filled shape are its own rendering (the fill between white letters)
    shapes = [c for c in shapes if c["layer"] == "fill" or not any(_inside(c["box"], f, 2) for f in fills)]
    shapes, rows = _glyph_rows(shapes)
    shapes = [c for c in shapes if c["layer"] == "fill" or not any(_inside(c["box"], r["box"], 2) for r in rows)]
    # each free text block goes to the smallest shape that holds it
    holds: dict[int, list[int]] = {}
    for i in range(len(blocks)):
        if used[i]:
            continue
        bb = blocks[i][0]
        best = None
        for j, c in enumerate(shapes):
            b = c["box"]
            if _inside(bb, b, 2) and b[2] * b[3] > 1.3 * bb[2] * bb[3] and (
                    best is None or b[2] * b[3] < shapes[best]["box"][2] * shapes[best]["box"][3]):
                best = j
        if best is not None:
            holds.setdefault(best, []).append(i)
    # a second OCR pass over what the first read nothing on: filled shapes (dark text on a coloured fill,
    # coloured handwriting) and rows of glyphs, each crop cleaned against its own fill colour
    t_ocr2 = time.perf_counter()
    need = [j for j, c in enumerate(shapes) if j not in holds and c["layer"] == "fill" and c["kind"] == "shape"
            and c["box"][3] <= 400 and c["box"][2] * c["box"][3] <= 0.15 * W * H]
    read = _ocr_crops(a, x0, y0, [(shapes[j]["box"], shapes[j]["rgb"], 3) for j in need]
                      + [(r["box"], bg, -4) for r in rows])
    extra = {j: [b for b in text_blocks(labs) if _wordy(b[1])] for j, labs in zip(need, read)}
    ms_ocr2 = (time.perf_counter() - t_ocr2) * 1000
    for r, labs in zip(rows, read[len(need):]):
        bl = [b for b in text_blocks(labs) if _wordy(b[1])]
        objs.append({"kind": "text", "label": " ".join(t for _, t in bl), "box": r["box"],
                     "source": "ocr" if bl else "ink", "color": r["rgb"]})
    for j, c in enumerate(shapes):
        mine = holds.get(j, [])
        b = c["box"]
        label, lbox = "", None
        if mine and len(mine) <= MAX_LABEL_BLOCKS:
            for i in mine:
                used[i] = True
            mine.sort(key=lambda i: (blocks[i][0][1], blocks[i][0][0]))
            label = " ".join(blocks[i][1] for i in mine)
            lbox = _union([blocks[i][0] for i in mine])
        elif extra.get(j) and len(extra[j]) <= MAX_LABEL_BLOCKS:
            label = " ".join(t for _, t in extra[j])
            lbox = _union([bb for bb, _ in extra[j]])
        if label:
            kind = "button" if b[3] <= 60 and b[2] <= 400 else "shape"
        elif len(mine) > MAX_LABEL_BLOCKS:
            kind = "panel"
        else:
            kind = c["kind"]
        at = None
        if lbox is not None and c["layer"] == "fill":
            at = _fill_point(b, lbox)   # on the fill, off the text: the text may be a separate element on top
        elif lbox is not None:
            at = (lbox[0] + lbox[2] // 2, lbox[1] + lbox[3] // 2)   # an outline's label (inside is see-through)
        elif not c["solid"]:
            at = c["stroke"]   # an outline: grab it on its line, the inside may be click-through
        objs.append({"kind": kind, "label": label, "box": b, "source": "ink", "color": c["rgb"],
                     "at": at, "label_box": lbox})
    for i in range(len(blocks)):
        if not used[i]:
            objs.append({"kind": "text", "label": blocks[i][1], "box": blocks[i][0], "source": "ocr"})

    for o in objs:
        if o.get("color") is None:
            o["color"] = _box_color(a, ink, o["box"], x0, y0)
    objs.sort(key=lambda o: (o["box"][1] // 10, o["box"][0]))
    out = [Obj(f"o{n}", o["kind"], o["label"], color_name(o["color"]) if o["color"] is not None else "",
               tuple(int(v) for v in o["box"]), where_of(o["box"], rect), o["source"], o.get("at"),
               o.get("ref"), o.get("label_box")) for n, o in enumerate(objs, 1)]
    t1 = time.perf_counter()
    LAST[_key(win)] = out
    LAST_MS[_key(win)] = {"ocr": round((t_ink - t_ocr) * 1000), "ocr2": round(ms_ocr2),
                          "ink": round((t1 - t_ink) * 1000 - ms_ocr2), "total": round((t1 - t0) * 1000)}
    return out


def _fill_point(box, lbox) -> tuple[int, int]:
    """A point of a filled box clear of its label: midway between the label and the widest margin."""
    x, y, w, h = box
    lx, ly, lw, lh = lbox
    room = {"top": ly - y, "bottom": y + h - (ly + lh), "left": lx - x, "right": x + w - (lx + lw)}
    side = max(room, key=room.get)
    if room[side] < 8:
        return lx + lw // 2, ly + lh // 2
    cx, cy = x + w // 2, y + h // 2
    return {"top": (cx, y + room["top"] // 2), "bottom": (cx, ly + lh + room["bottom"] // 2),
            "left": (x + room["left"] // 2, cy), "right": (lx + lw + room["right"] // 2, cy)}[side]


def _wordy(text: str) -> bool:
    """OCR text that reads as words, not noise on icons and images ("aa", "i,", "moe", "4 A", "x0,"): 4+
    letters/digits making up most of it, or a capitalised word / number of 2+ ("OK", "No", "12")."""
    toks = re.findall(r"[^\W_]+", text)
    n = sum(map(len, toks))
    if n >= 4 and n >= 0.5 * len(text.replace(" ", "")) and any(len(t) >= 3 for t in toks):
        return True
    return any(len(t) >= 2 and ((t.isalpha() and (t.isupper() or t.istitle())) or t.isdigit()) for t in toks)


def _glyph_rows(comps: list) -> tuple[list, list]:
    """(the other comps, rows): thin ink pieces up to 60 px tall standing side by side (vertical overlap,
    gaps under their height) are text the first OCR pass missed: one row each, not a shape per glyph."""
    idx = [i for i, c in enumerate(comps) if c["layer"] == "thin" and 6 <= c["box"][3] <= 60
           and c["box"][2] <= 8 * c["box"][3]]   # not a long line or arrow
    parent = {i: i for i in idx}

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for p, i in enumerate(idx):
        a = comps[i]["box"]
        for j in idx[p + 1:]:
            b = comps[j]["box"]
            vov = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
            gap = max(a[0], b[0]) - min(a[0] + a[2], b[0] + b[2])
            if vov >= 0.4 * min(a[3], b[3]) and gap <= max(a[3], b[3]) and 0.4 < a[3] / b[3] < 2.5:
                parent[root(j)] = root(i)
    groups: dict[int, list[int]] = {}
    for i in idx:
        groups.setdefault(root(i), []).append(i)
    rows, taken = [], set()
    for g in groups.values():
        if len(g) < 2:
            continue
        taken.update(g)
        big = max(g, key=lambda i: comps[i]["box"][2] * comps[i]["box"][3])
        rows.append({"box": _union([comps[i]["box"] for i in g]), "rgb": comps[big]["rgb"], "n": len(g)})
    return [c for i, c in enumerate(comps) if i not in taken], rows


def _ocr_crops(a: np.ndarray, x0: int, y0: int, items: list, limit: int = 24, max_h: int = 2400) -> list[list]:
    """OCR labels (screen px) of each (box, reference rgb, inset px) crop, all in ONE OCR pass: each crop
    is cleaned (distance from its reference colour: text of any colour turns dark on white) and stacked
    into one image. vision's last-OCR state is left as it was (callers' ocr_labels() still work)."""
    from PIL import Image
    tiles, y = [], 8
    for k, (box, ref, inset) in enumerate(items):
        x, yy, w, h = (int(v) for v in box)
        sx, sy = max(0, x - x0 + inset), max(0, yy - y0 + inset)
        ex, ey = min(a.shape[1], x - x0 + w - inset), min(a.shape[0], yy - y0 + h - inset)
        cw, ch = ex - sx, ey - sy
        if k >= limit or ref is None or cw < 12 or ch < 10 or y + ch > max_h:
            tiles.append(None)
            continue
        dd = np.abs(a[sy:ey, sx:ex].astype(np.int16) - np.asarray(ref, np.float32).astype(np.int16)).max(axis=2)
        tiles.append(((255 - np.clip(dd * 2, 0, 255)).astype(np.uint8), y, sx, sy))
        y += ch + 16
    out: list[list] = [[] for _ in items]
    if not any(tiles):
        return out
    CW = max(t[0].shape[1] for t in tiles if t) + 16
    canvas = np.full((y, CW), 255, np.uint8)
    for t in tiles:
        if t:
            canvas[t[1]:t[1] + t[0].shape[0], 8:8 + t[0].shape[1]] = t[0]
    saved = vision._last_words
    try:
        labs = vision.ocr_labels(vision.ocr_lines((0, 0, CW, y), img=Image.fromarray(canvas).convert("RGB"),
                                                  min_conf=30))
    finally:
        vision._last_words = saved
    for lx, ly, lw, lh, text in labs:
        cy = ly + lh / 2
        for k, t in enumerate(tiles):
            if t and t[1] <= cy < t[1] + t[0].shape[0]:
                out[k].append((x0 + t[2] + lx - 8, y0 + t[3] + ly - t[1], lw, lh, text))
                break
    return out


def _tree_elements(win) -> list:
    from . import a11y
    try:
        frame = a11y.find_frame(win)
        return a11y.elements(a11y.roots_of(frame, win.id), win.id) if frame is not None else []
    except Exception:
        return []


def _box_color(a, ink, box, x0, y0):
    """The dominant ink colour inside box; its plain dominant colour when it has (almost) no ink."""
    x, y, w, h = (int(v) for v in box)
    sx, sy = max(0, x - x0), max(0, y - y0)
    ex, ey = min(a.shape[1], x - x0 + w), min(a.shape[0], y - y0 + h)
    if ex <= sx or ey <= sy:
        return None
    reg, m = a[sy:ey, sx:ex], ink[sy:ey, sx:ex]
    px = reg[m] if m.sum() >= 0.02 * m.size else reg.reshape(-1, 3)
    return _dominant(px)


def _ink_components(a: np.ndarray, ink: np.ndarray, x0: int, y0: int, limit: int = 300) -> list[dict]:
    """Connected ink regions as dicts: box (screen px), rgb (dominant colour of its own pixels), kind
    (shape/image/icon/line), layer, solid (filled at its centre), stroke (a point on its outline).
    Found at half resolution (a cell = any ink in its 2x2 px) in two layers: "fill", parts at least
    ~10 px thick (filled boxes, notes, images: two boxes joined by an arrow stay two), and "thin", the
    rest (outlines, lines, arrows, glyphs) after a 1 cell dilation that joins a glyph's pieces."""
    import cv2
    H, W = ink.shape
    h2, w2 = H // 2, W // 2
    q = ink[:2 * h2, :2 * w2]
    m = (q[0::2, 0::2] | q[1::2, 0::2] | q[0::2, 1::2] | q[1::2, 1::2]).astype(np.uint8)
    k3 = np.ones((3, 3), np.uint8)
    fill = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(fill, connectivity=8)
    small = np.nonzero((stats[:, 2] < 8) | (stats[:, 3] < 8))[0]
    fill[np.isin(lab, small[small > 0])] = 0   # under 16 px (an arrowhead, a dot): stays with its strokes
    thin = m & (1 - cv2.dilate(fill, k3))
    out = []
    for layer, mm in (("fill", fill), ("thin", cv2.dilate(thin, k3))):
        n, lab, stats, _ = cv2.connectedComponentsWithStats(mm, connectivity=8)
        area = stats[1:, 2].astype(np.int64) * stats[1:, 3]
        keep = np.nonzero((area >= 9) & ((stats[1:, 2] >= 2) | (stats[1:, 3] >= 2)) & (area <= 0.5 * w2 * h2))[0] + 1
        keep = sorted(keep.tolist(), key=lambda i: -int(stats[i, 2]) * int(stats[i, 3]))[:limit]
        for i in keep:
            x, y, w, h = (int(v) for v in stats[i, :4])
            own = (lab[y:y + h, x:x + w] == i) & ((m if layer == "fill" else thin)[y:y + h, x:x + w] > 0)
            ratio = own.sum() / float(w * h)
            cy, cx = h // 2, w // 2
            solid = bool(own[max(0, cy - 1):cy + 2, max(0, cx - 1):cx + 2].any())
            X, Y, Wf, Hf = 2 * x, 2 * y, 2 * w, 2 * h
            full = np.repeat(np.repeat(own, 2, 0), 2, 1)
            sub = ink[Y:Y + Hf, X:X + Wf]
            full = full[:sub.shape[0], :sub.shape[1]] & sub
            px = a[Y:Y + Hf, X:X + Wf][full]
            ys, xs = np.nonzero(full[:min(Hf, 8)])   # a point of its top edge, nearest the middle
            if len(xs):
                k = int(np.argmin(np.abs(xs - Wf // 2)))
                stroke = (x0 + X + int(xs[k]), y0 + Y + int(ys[k]))
            else:
                stroke = (x0 + X + Wf // 2, y0 + Y + Hf // 2)
            if layer == "thin" and (min(Wf, Hf) <= 6 or (ratio < 0.35 and _cells(own) <= 6
                                                        and (solid or max(Wf, Hf) >= 3 * min(Wf, Hf)))):
                kind = "line"
            elif Wf <= 48 and Hf <= 48:
                kind = "icon"
            elif layer == "fill" and _colourful(px):
                kind = "image"
            else:
                kind = "shape"
            g = 2 if layer == "thin" and min(Wf, Hf) > 8 else 0   # the dilation grew it by one cell a side
            out.append({"box": (x0 + X + g, y0 + Y + g, Wf - 2 * g, Hf - 2 * g), "solid": solid, "stroke": stroke,
                        "kind": kind, "layer": layer, "rgb": _dominant(px)})
    return out


def _colourful(px: np.ndarray) -> bool:
    """Pixels of a picture, not a flat fill with text: 12+ colours (8 levels a channel) to cover 90%."""
    if len(px) < 400:
        return False
    if len(px) > 6000:
        px = px[:: len(px) // 6000 + 1]
    q = px.astype(np.int32) >> 5
    c = np.sort(np.bincount(q[:, 0] << 6 | q[:, 1] << 3 | q[:, 2]))[::-1]
    return int(np.searchsorted(np.cumsum(c), 0.9 * len(px))) + 1 >= 12


def _cells(own: np.ndarray) -> int:
    """How many cells of a 3x3 split of the region hold ink: an outline has 8, a straight line 3-6."""
    h, w = own.shape
    ys, xs = [0, h // 3, 2 * h // 3, h], [0, w // 3, 2 * w // 3, w]
    return sum(bool(own[ys[r]:ys[r + 1], xs[c]:xs[c + 1]].any()) for r in range(3) for c in range(3))


# ---------------------------------------------------------------- resolve


def _tokens(s: str) -> list[str]:
    return re.findall(r"[\w'’-]+", s.lower())


def _label_score(q: str, label: str) -> float:
    q, L = _norm(q), _norm(label)
    if not q or not L:
        return 0.0
    if q == L:
        return 1.0
    qw, lw = q.split(), L.split()
    for i in range(len(lw) - len(qw) + 1):
        if lw[i:i + len(qw)] == qw:
            return 0.9 - 0.2 * (1 - len(qw) / len(lw))
    r = difflib.SequenceMatcher(None, q, L).ratio()
    if r >= 0.8:
        return 0.85 * r
    for i in range(len(qw) - len(lw) + 1):
        if qw[i:i + len(lw)] == lw:
            return 0.6 * len(lw) / len(qw)
    return 0.0


def _parse(target: str) -> dict:
    quoted = re.findall(r"[\"“']([^\"”']+)[\"”']", target)
    rest = re.sub(r"[\"“']([^\"”']+)[\"”']", " ", target) if quoted else target
    p = {"label": [], "kind": None, "color": None, "where": set(), "all": []}
    for t in _tokens(rest):
        if t in _FILLER:
            continue
        p["all"].append(t)
        c = _COLOR_SYN.get(t, t)
        if t in _COLOR_SYN and c is None:
            continue   # "light", "dark": no colour of their own
        if c in COLORS and p["color"] is None:
            p["color"] = c
        elif t in _KIND_WORDS and p["kind"] is None:
            p["kind"] = _KIND_WORDS[t]
        elif t in _WHERE_WORDS:
            p["where"].add(_WHERE_WORDS[t])
        else:
            p["label"].append(t)
    p["quoted"] = " ".join(quoted)
    return p


def _where_score(want: set, where: str) -> float:
    have = set(where.split())
    want = {w for w in want if w != "center"} or {"center"}
    if want == have:
        return 1.0
    if "center" in want:
        return 0.5 if len(have) == 1 else 0.0   # 'center' vs an edge cell: half
    hit = len(want & have)
    return 0.5 * hit / len(want) if hit else 0.0


def _score(p: dict, o: Obj, label: str | None, use_attrs: bool) -> float:
    parts = []   # (weight, score)
    if label:
        s = _label_score(label, o.label)
        if s == 0:
            return 0.0
        parts.append((3.0, s))
    if use_attrs:
        if p["kind"]:
            parts.append((1.0, 1.0 if o.kind == p["kind"] else _KIND_FIT.get(p["kind"], {}).get(o.kind, 0.2)))
        if p["color"]:
            parts.append((2.0, 1.0 if o.color == p["color"] else
                          0.5 if frozenset((o.color, p["color"])) in _NEAR else 0.0))
        if p["where"]:
            parts.append((1.5, _where_score(p["where"], o.where)))
    if not parts:
        return 0.0
    return sum(w * s for w, s in parts) / sum(w for w, _ in parts)


def resolve(objs: list, target: str) -> tuple[Obj | None, float, list]:
    """(best, confidence 0..1, runners-up) for target in plain words: "yellow button top right",
    "GAME LOOP text", "the Save button", "o12". Scores label match (3), colour (2), position (1.5) and
    kind (1); the words are also tried as one plain label. Runners-up: the next best (score > 0), not
    counting copies of best (same place)."""
    t = (target or "").strip()
    if not t:
        raise RuntimeError("target is empty")
    m = re.fullmatch(r"(?:the\s+)?(o\d+)", t.lower())
    if m:
        hit = [o for o in objs if o.id == m.group(1)]
        return (hit[0], 1.0, []) if hit else (None, 0.0, [])
    p = _parse(t)
    plain = p["quoted"] or " ".join(p["all"])
    label = p["quoted"] or " ".join(p["label"])
    scored = []
    for o in objs:
        s = max(_score(p, o, label, True),
                _score(p, o, plain, p["quoted"] != "") if plain and plain != label else 0.0)
        if s > 0:
            scored.append((s, o))
    if not scored:
        return None, 0.0, []
    scored.sort(key=lambda so: (-so[0], so[1].box[1], so[1].box[0]))
    best_s, best = scored[0]
    if p["where"]:   # among near-equal scores, the one furthest toward the named corner first
        tied = [so for so in scored if so[0] >= best_s - 1e-9]
        if len(tied) > 1:
            best_s, best = max(tied, key=lambda so: _toward(p["where"], so[1]))
    runners = [o for s, o in scored if o is not best and _iou(o.box, best.box) < 0.6
               and not (_inside(o.box, best.box) and _norm(o.label) == _norm(best.label))]
    return best, round(best_s, 3), runners[:6]


def _toward(want: set, o: Obj) -> float:
    x, y = o.point
    return (-y if "top" in want else y if "bottom" in want else 0) + (-x if "left" in want else x if "right" in want else 0)


def score_of(objs: list, target: str, o: Obj) -> float:
    """o's score for target (for listing candidates)."""
    p = _parse(target)
    plain = p["quoted"] or " ".join(p["all"])
    label = p["quoted"] or " ".join(p["label"])
    return round(max(_score(p, o, label, True), _score(p, o, plain, p["quoted"] != "") if plain else 0.0), 3)


def wpt(x, y, win) -> str:
    return f"w:{int(x) - win.x},{int(y) - win.y}"


def line(o: Obj, win) -> str:
    """One listing line: o3 text "GAME LOOP" yellow  w:640,210 120x40  center"""
    x, y = o.box[0] + o.box[2] // 2, o.box[1] + o.box[3] // 2
    lab = f' "{o.label[:50]}"' if o.label else ""
    return f"{o.id} {o.kind}{lab} {o.color}  {wpt(x, y, win)} {o.box[2]}x{o.box[3]}  {o.where}"


def choose(objs: list, target: str, win) -> tuple[Obj, float]:
    """resolve(), refusing (RuntimeError listing candidates with ids) below CONFIDENT or when the
    runner-up is within MARGIN."""
    best, conf, runners = resolve(objs, target)
    by_id = re.fullmatch(r"(?:the\s+)?o\d+", target.strip().lower())
    if best is not None and by_id:
        return best, conf
    if best is None:
        if by_id:
            raise RuntimeError(f"no object {target.strip()!r} in the last objects() of {win.hex} "
                               f"({len(objs)} objects); call objects(window) again")
        raise RuntimeError(f"no object matches {target!r} ({len(objs)} objects on {win.hex}); nothing done. "
                           "objects(window) lists them")
    close = [o for o in runners if score_of(objs, target, o) > conf - MARGIN]
    if conf < CONFIDENT or close:
        why = f"best {best.id} scores only {conf:.2f}" if conf < CONFIDENT else \
            f"{len(close) + 1} objects score within {MARGIN} of each other"
        cands = [best] + runners[:5]
        lst = "\n".join(f"  {score_of(objs, target, o):.2f} {line(o, win)}" for o in cands)
        raise RuntimeError(f"not sure which object {target!r} means ({why}); nothing done. Candidates:\n{lst}\n"
                           "Pass an id (target='o3') or add colour/kind/position words.")
    return best, conf


# ---------------------------------------------------------------- drag destinations

_DIR = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
_REL = re.compile(r"\s*(below|under|beneath|above|over|left of|right of|to the left of|to the right of)\s+(.+)",
                  re.I)


def parse_to(to: str, win, start: tuple[int, int], *, src: Obj | None = None, objs: list | None = None,
             find=None) -> tuple[int, int, str]:
    """The screen point a drag from start ends at, for to=:
    "down 300" / "left 200, up 50" (px from start) | "o7" (onto that object's centre) |
    "below|above|left of|right of <target>" (src's box placed 20 px off that object, centred on it) |
    a point "w:800,400" / "s:2700,400" (coords.parse_point). find(target) -> objs for word targets
    (re-detect). Refused when the end leaves the window. Returns (sx, sy, how)."""
    s = (to or "").strip()
    if not s:
        raise RuntimeError("to= is empty")
    sx, sy = start
    pairs = re.findall(r"(up|down|left|right)\s*(-?\d+)\s*(?:px)?", s, re.I)
    if pairs and not re.sub(r"(up|down|left|right)\s*(-?\d+)\s*(?:px)?|[,;\s]|and|then", "", s, flags=re.I):
        dx = sum(_DIR[d.lower()][0] * int(n) for d, n in pairs)
        dy = sum(_DIR[d.lower()][1] * int(n) for d, n in pairs)
        x, y, how = sx + dx, sy + dy, s
    elif re.fullmatch(r"o\d+", s.lower()):
        pool = objs if objs is not None else []
        hit = [o for o in pool if o.id == s.lower()]
        if not hit:
            raise RuntimeError(f"to={s!r}: no such object in the last objects() of {win.hex}")
        (x, y), how = hit[0].point, f"onto {line(hit[0], win)}"
    elif _REL.fullmatch(s):
        rel, what = _REL.fullmatch(s).groups()
        rel = rel.lower()
        pool = objs if objs or find is None else find(what)
        pool = [o for o in pool if src is None or _iou(o.box, src.box) < 0.6]
        ref, _ = choose(pool, what, win)
        rx, ry, rw, rh = ref.box
        bx, by, bw, bh = src.box if src is not None else (sx, sy, 0, 0)
        if rel in ("below", "under", "beneath"):
            nx, ny = rx + rw / 2 - bw / 2, ry + rh + GAP
        elif rel in ("above", "over"):
            nx, ny = rx + rw / 2 - bw / 2, ry - GAP - bh
        elif rel.endswith("left of"):
            nx, ny = rx - GAP - bw, ry + rh / 2 - bh / 2
        else:
            nx, ny = rx + rw + GAP, ry + rh / 2 - bh / 2
        x, y = int(sx + nx - bx), int(sy + ny - by)
        how = f"{rel} {ref.id} {ref.kind}" + (f' "{ref.label[:40]}"' if ref.label else "")
    else:
        try:
            from . import coords
        except ImportError as e:
            raise RuntimeError("to= points need deskpilot.coords (not installed)") from e
        try:
            x, y = coords.parse_point(s, win)
        except Exception as e:
            raise RuntimeError(f"to={s!r}: not 'down 300', 'o7', 'below <target>' or a point "
                               f"'w:800,400' / 's:2700,400' ({e})") from e
        how = s
    x, y = int(x), int(y)
    if not (win.x <= x < win.x + win.w and win.y <= y < win.y + win.h):
        raise RuntimeError(f"to={s!r} ends at {wpt(x, y, win)}, outside the window "
                           f"({win.w}x{win.h}); nothing sent")
    return x, y, how


def moved(win, o: Obj, dx: int, dy: int) -> None:
    """After dragging o by dx, dy: its remembered box follows, so its id keeps working."""
    o.box = (o.box[0] + dx, o.box[1] + dy, o.box[2], o.box[3])
    if o.at is not None:
        o.at = (o.at[0] + dx, o.at[1] + dy)
    if o.label_box is not None:
        lb = o.label_box
        o.label_box = (lb[0] + dx, lb[1] + dy, lb[2], lb[3])
    rect = (win.x, win.y, win.w, win.h)
    o.where = where_of(o.box, rect)
