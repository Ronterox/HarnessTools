"""Pixel fallbacks: OCR (text + click coords, cheap) and downscaled screenshots (images, pricier)."""
from __future__ import annotations

import atexit
import ctypes
import ctypes.util
import hashlib
import io
import os
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor

from PIL import Image, ImageDraw, ImageFont, ImageGrab, ImageOps

from . import capture, xutil

# Claude bills images at roughly (width * height) / 750 tokens.
TOKENS_PER_PIXEL = 1 / 750

_ORIG_IMAGEGRAB = ImageGrab.grab
_GRAB_LOCK = threading.Lock()
_GRABBERS: dict[str | None, capture.Grabber] = {}


def _close_grabbers() -> None:
    with _GRAB_LOCK:
        for g in _GRABBERS.values():
            try:
                g.close()
            except Exception:
                pass
        _GRABBERS.clear()


atexit.register(_close_grabbers)


def grab(rect: tuple[int, int, int, int]) -> Image.Image:
    """Grab screen rect (x, y, w, h) as an RGB PIL Image. Uses a pooled XCB MIT-SHM Grabber
    (~8 ms on 1080p) instead of PIL.ImageGrab (~45-85 ms), falling back to PIL.ImageGrab if
    SHM/XCB is unavailable or ImageGrab.grab has been monkeypatched. Pins/say bubbles on rect are
    hidden while it is read (pins.hidden)."""
    x, y, w, h = (int(v) for v in rect)
    with capture.pins_hidden((x, y, w, h)):
        return _grab(x, y, w, h)


def _grab(x: int, y: int, w: int, h: int) -> Image.Image:
    disp = xutil.current_display()
    if ImageGrab.grab is _ORIG_IMAGEGRAB and w > 0 and h > 0:
        with _GRAB_LOCK:
            g = _GRABBERS.get(disp)
            try:
                if g is None:  # hide_pins=False: grab() above already hid them
                    g = _GRABBERS[disp] = capture.Grabber((x, y, w, h), display=disp, hide_pins=False)
                elif tuple(g.rect) != (x, y, w, h):
                    g.move((x, y, w, h))
                bgr = g.grab()
                # frombytes copies contiguous BGR -> RGB in Pillow's C codec (~3 ms vs ~58 ms for ::-1 view).
                return Image.frombytes("RGB", (w, h), bgr, "raw", "BGR")
            except Exception:
                old = _GRABBERS.pop(disp, None)
                if old is not None:
                    try:
                        old.close()
                    except Exception:
                        pass
    return ImageGrab.grab(bbox=(x, y, x + w, y + h), xdisplay=disp).convert("RGB")


def _font(size: int):
    for path in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                 "/usr/share/fonts/truetype/ubuntu/Ubuntu-B.ttf"):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.load_default()


def screenshot(rect, *, max_side=1024, gray=False, grid=0, quality=70, marks=None, img=None) -> tuple[bytes, str]:
    """Returns (jpeg bytes, note). Grid lines/labels are in absolute SCREEN coordinates.
    marks: [{"n", "box": (x, y, w, h) screen, "src"}] drawn as numbered boxes. img: rect already grabbed."""
    x0, y0, w, h = rect
    img = img if img is not None else grab(rect)
    scale = min(1.0, max_side / max(w, h))
    if scale < 1:
        img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
    if gray:
        img = ImageOps.grayscale(img).convert("RGB")
    if grid:
        d = ImageDraw.Draw(img)
        f = _font(max(10, int(13 * max(scale, 0.75))))
        first_x = (x0 // grid + 1) * grid
        for gx in range(first_x, x0 + w, grid):
            px = int((gx - x0) * scale)
            d.line([(px, 0), (px, img.height)], fill=(255, 0, 255), width=1)
            d.text((px + 2, 2), str(gx), fill=(255, 0, 255), font=f, stroke_width=2, stroke_fill=(0, 0, 0))
        first_y = (y0 // grid + 1) * grid
        for gy in range(first_y, y0 + h, grid):
            py = int((gy - y0) * scale)
            d.line([(0, py), (img.width, py)], fill=(0, 255, 255), width=1)
            d.text((2, py + 2), str(gy), fill=(0, 255, 255), font=f, stroke_width=2, stroke_fill=(0, 0, 0))
    if marks:
        _draw_marks(img, marks, x0, y0, scale)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality, optimize=True)
    toks = int(img.width * img.height * TOKENS_PER_PIXEL)
    note = (f"image {img.width}x{img.height} (~{toks} tok) of screen region x={x0} y={y0} w={w} h={h}; "
            f"screen_x = {x0} + img_x / {scale:.3f}, screen_y = {y0} + img_y / {scale:.3f}")
    return buf.getvalue(), note


MARK_COLORS = {"a11y": (230, 0, 160), "ocr": (255, 120, 0)}


def _draw_marks(img: Image.Image, marks: list, x0: int, y0: int, scale: float) -> None:
    """Each mark's box outlined, its number on a filled tag at the top-left corner (inside the box
    when the box touches the image top)."""
    d = ImageDraw.Draw(img)
    f = _font(max(10, int(14 * max(scale, 0.7))))
    for m in marks:
        x, y, w, h = m["box"]
        col = MARK_COLORS.get(m.get("src", "a11y"), MARK_COLORS["a11y"])
        bx, by = (x - x0) * scale, (y - y0) * scale
        d.rectangle([bx, by, bx + max(2, w * scale), by + max(2, h * scale)], outline=col, width=2)
        tag = str(m["n"])
        tw, th = d.textbbox((0, 0), tag, font=f)[2:]
        ty = by - th - 2 if by - th - 2 >= 0 else by
        d.rectangle([bx, ty, bx + tw + 4, ty + th + 2], fill=col)
        d.text((bx + 2, ty), tag, fill=(255, 255, 255), font=f)


def number_marks(items: list, labels: list, rect, max_marks: int = 150) -> list[dict]:
    """Numbered click targets for screenshot(marks=True), in reading order.
    items: accessibility elements as dicts {"box", "role", "name", "ref", "interactive"} (box None or
      bogus allowed); labels: OCR labels [(x, y, w, h, text)] in screen px.
    Marks: every interactive element with a real box inside rect (one per box); an interactive element
    with a bogus box whose name OCR finds, at that label (ref kept); then each OCR label no named
    element's box covers (text the tree lacks: canvas, extension popups, apps without a tree)."""
    rx, ry, rw, rh = rect
    area = rw * rh

    def ok(b):
        return bool(b) and b[0] >= 0 and b[1] >= 0 and b[2] > 1 and b[3] > 1

    def inside(b):
        cx, cy = b[0] + b[2] / 2, b[1] + b[3] / 2
        return rx <= cx < rx + rw and ry <= cy < ry + rh

    def same(a, b):
        return all(abs(p - q) <= 3 for p, q in zip(a, b))
    out: list[dict] = []
    used: set[int] = set()
    for it in items:
        if not it.get("interactive"):
            continue
        b = it.get("box")
        if ok(b):
            if inside(b) and b[2] * b[3] <= area / 2 and not any(same(b, m["box"]) for m in out):
                out.append({**it, "box": tuple(b), "src": "a11y"})
        elif it.get("name"):
            want = " ".join(_norm(w) for w in it["name"].split() if _norm(w))
            for i, lab in enumerate(labels):
                if i not in used and " ".join(_norm(w) for w in lab[4].split() if _norm(w)) == want:
                    used.add(i)
                    out.append({**it, "box": tuple(int(v) for v in lab[:4]), "src": "a11y"})
                    break
    cover = [tuple(it["box"]) for it in items if ok(it.get("box")) and it["box"][2] * it["box"][3] <= area / 2]
    for i, (x, y, w, h, text) in enumerate(labels):
        if i in used or not any(ch.isalnum() for ch in text):
            continue
        cx, cy = x + w / 2, y + h / 2
        if not any(b[0] <= cx < b[0] + b[2] and b[1] <= cy < b[1] + b[3] for b in cover):
            out.append({"box": (int(x), int(y), int(w), int(h)), "role": "text", "name": text, "ref": None,
                        "src": "ocr"})
    out.sort(key=lambda m: (m["box"][1] // 10, m["box"][0]))
    out = out[:max_marks]
    for n, m in enumerate(out, 1):
        m["n"] = n
    return out


def ocr_labels(lines: list[tuple[int, int, str]]) -> list[tuple[float, float, float, float, str]]:
    """The labels (see _labels) of lines from the last ocr_lines(), as (x, y, w, h, text) screen boxes."""
    out = []
    for line in lines:
        for lab in _labels(_last_words.get(line) or []):
            x1 = min(w[0] for w in lab); y1 = min(w[1] for w in lab)
            x2 = max(w[0] + w[2] for w in lab); y2 = max(w[1] + w[3] for w in lab)
            out.append((x1, y1, x2 - x1, y2 - y1, " ".join(w[4] for w in lab)))
    return out


def ocr(rect, *, find: str | None = None, min_conf: int = 40, upscale: float = 2.0) -> str:
    """OCR a screen region with tesseract; returns lines as 'x,y  text' (x,y = line center, screen coords)."""
    out = ocr_lines(rect, min_conf=min_conf, upscale=upscale)
    if find:
        out = match(out, find)
        if not out:
            return f"no OCR text matching {find!r} (OCR can miss tiny/stylized text; try screenshot)"
    return "\n".join(f"{cx},{cy}  {text}" for cx, cy, text in out) or "(no text recognized)"


def match(lines: list[tuple[int, int, str]], find: str) -> list[tuple[int, int, str]]:
    """Lines containing find (case-insensitive), the closest to an exact match first. Only when none
    does: lines containing it up to OCR look-alikes (see _canon), for finds of 4+ characters."""
    fl = find.lower().strip()
    hits = [t for t in lines if fl in t[2].lower()]
    if not hits:
        cf = _canon(fl)
        if len(cf.replace(" ", "")) >= 4:
            hits = [t for t in lines if cf in _canon(t[2])]
    return sorted(hits, key=lambda t: (t[2].lower().strip() != fl, len(t[2])))


# Characters OCR confuses with each other, each class mapped to one member: l/1/I/i/|/!/t, O/0,
# S/5, B/8, Z/2 (after lowercasing). Different letters or digits never become equal.
_CONFUSE = str.maketrans("1i|!t0582", "lllllosbz")
_CONFUSE_SEQ = (("rn", "m"), ("cl", "d"), ("vv", "w"))


def _canon(s: str) -> str:
    """s with OCR look-alikes made equal ("C1ose" and "Close", "rnodule" and "module"), case and
    punctuation dropped, spaces kept."""
    s = s.lower().translate(_CONFUSE)
    for a, b in _CONFUSE_SEQ:
        s = s.replace(a, b)
    s = "".join(ch for ch in s if ch.isalnum() or ch == " ")
    return " ".join(s.split())


_WORKERS = min(8, os.cpu_count() or 4)  # each keeps a ~40 MB tesseract engine
_POOL = ThreadPoolExecutor(max_workers=_WORKERS, thread_name_prefix="ocr")
BAND_H = 180  # screen px of text per OCR band (bands are OCR'd in parallel)
BAND_OVERLAP = 40  # px each band reaches into its neighbours: lines up to 2x this tall are whole in one
_LIB_LOCK = threading.Lock()
_LIB = None  # libtesseract via ctypes; False = unavailable, use the CLI
_TLS = threading.local()  # one tesseract engine per OCR thread
_CACHE: dict = {}  # (band pixels digest, size, upscale) -> tesseract rows: unchanged bands aren't re-OCR'd
_CACHE_LOCK = threading.Lock()


def _lib():
    """libtesseract loaded in-process: a tesseract process spends ~130 ms starting and loading its
    model on every call; an engine kept per thread doesn't."""
    global _LIB
    with _LIB_LOCK:
        if _LIB is None:
            _LIB = False
            path = ctypes.util.find_library("tesseract")
            # One OpenMP thread per engine (read when libgomp loads): we run several engines at once.
            prev = os.environ.get("OMP_THREAD_LIMIT")
            os.environ["OMP_THREAD_LIMIT"] = "1"
            try:
                lib = ctypes.CDLL(path) if path else None
            except OSError:
                lib = None
            finally:
                if prev is None:
                    os.environ.pop("OMP_THREAD_LIMIT")
                else:
                    os.environ["OMP_THREAD_LIMIT"] = prev
            if lib is not None:
                vp, cp, i = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int
                lib.TessBaseAPICreate.restype = vp
                lib.TessBaseAPIInit3.argtypes = [vp, cp, cp]
                lib.TessBaseAPISetVariable.argtypes = [vp, cp, cp]
                lib.TessBaseAPISetPageSegMode.argtypes = [vp, i]
                lib.TessBaseAPISetImage.argtypes = [vp, cp, i, i, i, i]
                lib.TessBaseAPIGetTsvText.argtypes = [vp, i]
                lib.TessBaseAPIGetTsvText.restype = vp
                lib.TessDeleteText.argtypes = [vp]
                _LIB = lib
    return _LIB or None


def _engine(lib):
    """This thread's tesseract engine, created on first use (~0.15 s of CPU and ~35 MB each)."""
    api = getattr(_TLS, "api", None)
    if api is None:
        api = lib.TessBaseAPICreate()
        if lib.TessBaseAPIInit3(api, None, b"eng") != 0:
            raise RuntimeError("tesseract failed: could not load its 'eng' model")
        lib.TessBaseAPISetVariable(api, b"debug_file", b"/dev/null")  # no chatter on our stderr
        lib.TessBaseAPISetPageSegMode(api, 11)
        _TLS.api = api
    return api


def warm() -> None:
    """Create every OCR thread's engine in the background now (returns at once), so the first
    read_screen / wait(text) doesn't pay for them. Call once at server start."""
    gate = threading.Barrier(_WORKERS)  # all tasks wait here: each lands on its own pool thread

    def one():
        try:
            gate.wait(10)
        except threading.BrokenBarrierError:
            pass
        lib = _lib()
        if lib is not None:
            _engine(lib)
    for _ in range(_WORKERS):
        _POOL.submit(one)


def _tesseract(img: Image.Image) -> list[str]:
    """TSV rows of `tesseract --psm 11` (sparse text) on a grayscale image."""
    lib = _lib()
    if lib is None:
        buf = io.BytesIO()
        img.save(buf, "PPM")  # raw PGM: no compression cost
        r = subprocess.run(["tesseract", "stdin", "stdout", "--psm", "11", "tsv"], input=buf.getvalue(),
                           capture_output=True, timeout=60,
                           env={**os.environ, "OMP_THREAD_LIMIT": "1"})
        if r.returncode != 0:
            raise RuntimeError("tesseract failed: " + r.stderr.decode(errors="replace")[-300:])
        return r.stdout.decode(errors="replace").splitlines()
    api = _engine(lib)
    lib.TessBaseAPISetImage(api, img.tobytes(), img.width, img.height, 1, img.width)
    p = lib.TessBaseAPIGetTsvText(api, 0)
    if not p:
        raise RuntimeError("tesseract failed to recognize the image")
    try:
        return ctypes.string_at(p).decode(errors="replace").splitlines()
    finally:
        lib.TessDeleteText(p)


def _ocr_band(img: Image.Image, top: int, bottom: int, h: int, upscale: float, min_conf: int) -> list:
    """OCR rows top..bottom of img (+ overlap). Returns line groups [(gy1, gy2, words)] in upscaled
    whole-image coords, dropping lines cut by an inner band edge (the neighbour band has them whole)."""
    t, b = max(0, top - BAND_OVERLAP), min(h, bottom + BAND_OVERLAP)
    band = img.crop((0, t, img.width, b))
    digest = (hashlib.blake2b(band.tobytes(), digest_size=16).digest(), band.size, upscale)
    rows = _CACHE.get(digest)
    if rows is None:
        if upscale != 1:
            band = band.resize((int(img.width * upscale), int((b - t) * upscale)), Image.LANCZOS)
        rows = _tesseract(band)
        with _CACHE_LOCK:
            if len(_CACHE) >= 256:
                del _CACHE[next(iter(_CACHE))]
            _CACHE[digest] = rows
    off = int(t * upscale)
    lines: dict[tuple, list] = {}
    for row in rows:
        c = row.split("\t")
        if len(c) < 12 or not c[11].strip():
            continue
        try:
            conf = float(c[10])
        except ValueError:
            continue
        if conf < min_conf:
            continue
        key = (int(c[2]), int(c[3]), int(c[4]))  # block, paragraph, line
        lx, ly, lw, lh = (int(v) for v in c[6:10])
        lines.setdefault(key, []).append((lx, ly + off, lw, lh, c[11]))
    lo = off + 3 if t > 0 else -1  # inner edges, in upscaled whole-image coords
    hi = int(b * upscale) - 3 if b < h else 1 << 30
    out = []
    for words in lines.values():
        # Split a tesseract "line" where there are big horizontal gaps (separate UI elements).
        words.sort()
        groups, cur = [], [words[0]]
        for wd in words[1:]:
            prev = cur[-1]
            if wd[0] - (prev[0] + prev[2]) > 3 * max(prev[3], wd[3]):
                groups.append(cur); cur = [wd]
            else:
                cur.append(wd)
        groups.append(cur)
        for g in groups:
            gy1 = min(wd[1] for wd in g); gy2 = max(wd[1] + wd[3] for wd in g)
            if gy1 > lo and gy2 < hi:
                out.append((gy1, gy2, g))
    return out


def ocr_lines(rect, *, min_conf: int = 40, upscale: float = 2.0,
              img: Image.Image | None = None) -> list[tuple[int, int, str]]:
    """OCR'd text lines as (x, y, text), x,y = line center in screen coords, in reading order.
    img: an already grabbed frame of rect (else it is grabbed now). The region is cut into
    overlapping horizontal bands OCR'd in parallel; a line seen whole in two bands is kept once."""
    x0, y0, w, h = rect
    img = ImageOps.grayscale(img if img is not None else grab(rect))
    # Tesseract wants dark text on light background; invert dark themes.
    if sum(img.resize((32, 32)).getdata()) / 1024 < 110:
        img = ImageOps.invert(img)
    n = max(1, min(_WORKERS, round(h / BAND_H)))
    cuts = [h * i // n for i in range(n + 1)]
    jobs = [_POOL.submit(_ocr_band, img, cuts[i], cuts[i + 1], h, upscale, min_conf) for i in range(n)]
    kept: list = []  # (gy1, gy2, gx1, gx2, words)
    for k, job in enumerate(jobs):
        for gy1, gy2, g in job.result():
            gx1 = min(wd[0] for wd in g); gx2 = max(wd[0] + wd[2] for wd in g)
            # Seen whole in the previous band too (the overlap)? Keep the first copy.
            if k and any(min(gy2, y2) - max(gy1, y1) > 0.5 * min(gy2 - gy1, y2 - y1)
                         and min(gx2, x2) - max(gx1, x1) > 0.5 * min(gx2 - gx1, x2 - x1)
                         for y1, y2, x1, x2, _ in kept if y2 > gy1 and y1 < gy2):
                continue
            kept.append((gy1, gy2, gx1, gx2, g))
    out = []
    for gy1, gy2, gx1, gx2, g in kept:
        text = " ".join(wd[4] for wd in g)
        cx = x0 + int((gx1 + gx2) / 2 / upscale); cy = y0 + int((gy1 + gy2) / 2 / upscale)
        boxes = [(x0 + wd[0] / upscale, y0 + wd[1] / upscale, wd[2] / upscale, wd[3] / upscale, wd[4])
                 for wd in g]
        out.append((cy, cx, text, boxes))
    out.sort(key=lambda t: (t[0] // 8, t[1]))  # reading order, tolerant to small y jitter
    global _last_words
    _last_words = {(cx, cy, text): boxes for cy, cx, text, boxes in out}
    return [(cx, cy, text) for cy, cx, text, _ in out]


_last_words: dict = {}  # (x, y, text) of each line from the last ocr_lines() -> its word boxes


def _norm(w: str) -> str:
    return "".join(ch for ch in w.lower() if ch.isalnum())


def _labels(words: list) -> list[list]:
    """An OCR line split into labels: a gap wider than the text height starts a new one (a button
    row "Cancel   Don't Save   Save" is one OCR line but three labels)."""
    out, cur = [], []
    for w in words:
        if cur and w[0] - (cur[-1][0] + cur[-1][2]) > max(cur[-1][3], w[3]):
            out.append(cur)
            cur = []
        cur.append(w)
    return out + [cur] if cur else out


def _misread(a: str, b: str) -> bool:
    """b looks like an OCR misread of a: equal once OCR look-alikes are (see _canon): "gil status"
    for "git status", "5ave" for "save"; 4+ chars. "Delete" never matches "Deleted", "quokka2x" never
    "quokka1x"."""
    return len(a) >= 4 and a != b and _canon(a) == _canon(b)


def _hit(span: list) -> tuple[int, int, str]:
    return (int(sum(w[0] + w[2] / 2 for w in span) / len(span)),
            int(sum(w[1] + w[3] / 2 for w in span) / len(span)), " ".join(w[4] for w in span))


def locate(lines: list[tuple[int, int, str]], find: str) -> tuple[int, int, str]:
    """Where to click for `find` among OCR lines from the last ocr_lines(). Rules, safest first:
    - a label that IS the text (whole words, case/punctuation-insensitive): "Save" hits the Save
      button, never "Don't Save" or "Save As" (they're other labels);
    - a multi-word phrase inside a longer label ("git status" in "$ git status --short"), only
      when it occurs exactly once; a single word never matches inside a longer label;
    - an OCR misread of either (see _misread), only when it is the single candidate.
    The click point is the center of the matched words. Raises when nothing or several match."""
    want = [_norm(w) for w in find.split() if _norm(w)]
    if not want:
        raise RuntimeError("find= needs some letters or digits")
    n, phrase = len(want), " ".join(want)
    whole, part, fuzzy, inside = [], [], [], []
    for line in lines:
        for label in _labels(_last_words.get(line) or []):
            norms = [_norm(w[4]) for w in label]
            joined = " ".join(norms)
            if norms == want:
                whole.append(_hit(label))
            elif _misread(phrase, joined):
                fuzzy.append(_hit(label))
            else:
                for i in range(len(label) - n + 1):
                    got = norms[i:i + n]
                    if got == want:
                        (part if n >= 2 else inside).append((_hit(label[i:i + n]), " ".join(w[4] for w in label)))
                    elif n >= 2 and _misread(phrase, " ".join(got)):
                        fuzzy.append(_hit(label[i:i + n]))

    def many(kind, hits):
        return RuntimeError(f"{find!r} matches {len(hits)} {kind}: "
                            + ", ".join(f"{h[2]!r} at {h[0]},{h[1]}" for h in hits[:6])
                            + " — nothing sent; click the one you mean by x,y")
    if len(whole) == 1:
        return whole[0]
    if whole:
        raise many("labels", whole)
    if len(part) == 1:
        return part[0][0]
    if part:
        raise many("places", [p[0] for p in part])
    if len(fuzzy) == 1:
        return fuzzy[0]
    if fuzzy:
        raise many("near-matches (OCR misreads?)", fuzzy)
    if inside:
        raise RuntimeError(f"{find!r} only appears inside longer labels: "
                           + ", ".join(repr(lab) for _, lab in inside[:6])
                           + " — nothing sent; give the whole label or click by x,y")
    raise RuntimeError(f"no text matching {find!r} found by OCR; nothing sent — try read_screen")


def strip(images: list[Image.Image], labels: list[str], *, max_side: int = 1400,
          quality: int = 70) -> tuple[bytes, str]:
    """Several snapshots side by side (wrapping into rows) in one JPEG: one image's token cost for a
    whole sequence. Each frame is labeled with its step."""
    n = len(images)
    cols = n if n <= 4 else (3 if n <= 9 else 4)
    rows = (n + cols - 1) // cols
    fw = max(i.width for i in images); fh = max(i.height for i in images)
    gap, lab = 6, 22
    sheet = Image.new("RGB", (cols * fw + (cols - 1) * gap, rows * (fh + lab) + (rows - 1) * gap), (40, 40, 40))
    d = ImageDraw.Draw(sheet)
    font = _font(16)
    for k, (img, label) in enumerate(zip(images, labels)):
        cx, cy = (k % cols) * (fw + gap), (k // cols) * (fh + lab + gap)
        d.text((cx + 4, cy + 2), label, fill=(255, 220, 120), font=font)
        sheet.paste(img, (cx, cy + lab))
    scale = min(1.0, max_side / max(sheet.size))
    if scale < 1:
        sheet = sheet.resize((int(sheet.width * scale), int(sheet.height * scale)), Image.LANCZOS)
    buf = io.BytesIO()
    sheet.save(buf, "JPEG", quality=quality)
    tok = int(sheet.width * sheet.height * TOKENS_PER_PIXEL)
    return buf.getvalue(), f"{n} frames, {sheet.width}x{sheet.height} (~{tok} tokens), left to right, top to bottom"
