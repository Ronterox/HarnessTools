"""Per-frame object tracking for game mode: sprite templates, colour blobs and motion, pure numpy/cv2.

Detectors (one per kind name; registering a name again replaces it):
- learn(name, crop): template match (TM_CCOEFF_NORMED). Coarse pass in gray on a downscaled frame,
  local maxima + non-max suppression, then each candidate is re-scored in BGR at full resolution in a
  small window, so positions are exact and `threshold` applies to the full-res colour score. A flat
  crop (one solid colour, where normalised correlation is undefined) becomes a colour blob of that
  colour with a size filter instead.
- add_color(name, bgr, tol): pixels whose every BGR channel is within `tol` of `bgr` (box / Chebyshev
  distance, i.e. cv2.inRange), 8-connected blobs >= min_area px. Blobs are found on a half-res
  (nearest-neighbour) frame, so they must be >= 2 px across; each box is then re-measured at full res.
- add_motion(name): gray frame difference (> 25 levels) against the previous detect() frame, at half
  resolution, morphologically closed so a solid shape's leading and trailing edges join (gaps up to
  ~22 px); the box spans previous + current position, so its centre lags by half a frame's step.

Every detection is associated to the previous frame's tracks of its kind (greedy nearest neighbour to
the constant-velocity prediction, gated on distance), which gives a stable id and a velocity in px/s
(least-squares slope over the last ~0.3 s of positions). Coordinates are always full-frame pixels.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from itertools import count

import cv2
import numpy as np

_FLAT_STD = 6.0        # gray std below this = flat crop -> colour blob
_FLAT_TOL = 30         # colour tolerance used for flat crops
_COARSE_DROP = 0.3     # coarse (gray, downscaled) threshold = threshold - this
_MAX_CANDIDATES = 32   # per template per frame
_MOTION_DIFF = 25      # gray levels
_CLOSE = np.ones((11, 11), np.uint8)   # motion: bridges gaps up to ~22 full-res px
_HISTORY_S = 0.3       # velocity fit window
_HISTORY_N = 12
_KEEP_MISSING_S = 0.5  # a track survives this long unseen (keeps its id through brief misses)


@dataclass
class Obj:
    name: str
    x: int
    y: int
    w: int
    h: int
    score: float
    vx: float = 0
    vy: float = 0
    id: int = 0


@dataclass
class _Track:
    id: int
    x: float
    y: float
    t: float
    vx: float = 0.0
    vy: float = 0.0
    hist: list = field(default_factory=list)   # [(t, x, y)]


def _bgr3(frame: np.ndarray) -> np.ndarray:
    if frame.ndim == 3 and frame.shape[2] == 4:
        frame = frame[:, :, :3]
    return frame if frame.flags.c_contiguous else np.ascontiguousarray(frame)


def _blobs(mask: np.ndarray, min_area: int) -> list[tuple[int, int, int, int, int]]:
    """8-connected blobs of a uint8 mask -> [(left, top, w, h, set pixels in the box)].
    External contours: ~10x cheaper than connectedComponentsWithStats for a few blobs."""
    out = []
    for c in cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, w, h = cv2.boundingRect(c)
        if w * h >= min_area:
            area = cv2.countNonZero(mask[y:y + h, x:x + w])
            if area >= min_area:
                out.append((x, y, w, h, area))
    return out


def _level(gray: np.ndarray, pyr: dict, f: int) -> np.ndarray:
    """Gray frame downscaled by integer factor f (cached per frame); cropped to a multiple of f."""
    if f not in pyr:
        h, w = gray.shape[0] // f, gray.shape[1] // f
        pyr[f] = cv2.resize(gray[:h * f, :w * f], (w, h), interpolation=cv2.INTER_AREA)
    return pyr[f]


def _ncc(img: np.ndarray, tz: np.ndarray, tnorm: float, cache: dict) -> np.ndarray:
    """TM_CCOEFF_NORMED map via filter2D (direct small-kernel correlation, much cheaper than
    matchTemplate's DFT here). Window sums are cached per (level, size) for templates sharing them."""
    th, tw = tz.shape
    n = th * tw
    key = ("den", img.shape, th, tw)
    if key not in cache:
        imf = cache.setdefault(("f32", img.shape), img.astype(np.float32))
        box = dict(ddepth=cv2.CV_32F, ksize=(tw, th), anchor=(0, 0), normalize=False, borderType=cv2.BORDER_CONSTANT)
        s1 = cv2.boxFilter(imf, **box)
        s2 = cv2.sqrBoxFilter(imf, **box)
        var = cv2.subtract(s2, cv2.multiply(s1, s1, scale=1 / n))
        cache[key] = cv2.pow(cv2.max(var, float(n)), -0.5)      # flat windows (std < 1) score ~0
    num = cv2.filter2D(cache[("f32", img.shape)], -1, tz, anchor=(0, 0), borderType=cv2.BORDER_CONSTANT)
    cv2.multiply(num, cache[key], dst=num, scale=1 / tnorm ** 0.5)
    H, W = img.shape
    return num[:H - th + 1, :W - tw + 1]


class Tracker:
    def __init__(self):
        self._det: dict[str, tuple] = {}         # name -> ("tmpl"|"color"|"motion", params...)
        self._tracks: dict[str, list[_Track]] = {}
        self._ids = count(1)
        self._prev_gray = None                   # half-res gray of the last frame, for motion

    # -- registration --------------------------------------------------------------------------
    def learn(self, name: str, crop: np.ndarray, threshold: float = 0.8) -> None:
        crop = _bgr3(np.asarray(crop, dtype=np.uint8))
        th, tw = crop.shape[:2]
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        if float(gray.std()) < _FLAT_STD:
            bgr = tuple(int(v) for v in np.median(crop.reshape(-1, 3), axis=0))
            self._set(name, ("color", bgr, _FLAT_TOL, max(4, tw * th // 2), (tw, th)))
            return
        f = max(1, min(4, min(tw, th) // 8))     # keep >= 8 px of template after downscale
        small = cv2.resize(gray, (max(1, tw // f), max(1, th // f)), interpolation=cv2.INTER_AREA) if f > 1 else gray
        zero_mean = (small - small.mean()).astype(np.float32)
        self._set(name, ("tmpl", crop, gray, zero_mean, float((zero_mean * zero_mean).sum()), f, float(threshold)))

    def add_color(self, name: str, bgr: tuple[int, int, int], tol: int = 30, min_area: int = 20) -> None:
        self._set(name, ("color", tuple(int(v) for v in bgr), int(tol), int(min_area), None))

    def add_motion(self, name: str = "moving", min_area: int = 30) -> None:
        self._set(name, ("motion", int(min_area)))

    def forget(self, name: str) -> None:
        self._det.pop(name, None)
        self._tracks.pop(name, None)

    def kinds(self) -> list[str]:
        return list(self._det)

    def _set(self, name, spec):
        self._det[name] = spec
        self._tracks.pop(name, None)

    # -- per frame -----------------------------------------------------------------------------
    def detect(self, frame: np.ndarray, t: float) -> list[Obj]:
        frame = _bgr3(frame)
        specs = list(self._det.items())
        need_gray = any(s[0] in ("tmpl", "motion") for _, s in specs)
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if need_gray else None
        pyr: dict[int, np.ndarray] = {1: gray} if gray is not None else {}
        half_bgr = None
        out: list[Obj] = []
        for name, spec in specs:
            kind = spec[0]
            if kind == "tmpl":
                raw = self._match(frame, gray, pyr, spec)
            elif kind == "color":
                if half_bgr is None:     # nearest-neighbour: no colour mixing at edges
                    half_bgr = cv2.resize(frame, (frame.shape[1] // 2, frame.shape[0] // 2),
                                          interpolation=cv2.INTER_NEAREST)
                raw = self._color(frame, half_bgr, spec)
            else:
                raw = self._motion(gray, pyr, spec)
            out.extend(self._associate(name, raw, t))
        if gray is not None and any(s[0] == "motion" for _, s in specs):
            self._prev_gray = _level(gray, pyr, 2).copy()
        return out

    @staticmethod
    def _match(frame, gray, pyr, spec):
        _, crop, crop_gray, tz, tnorm, f, thr = spec
        th, tw = crop.shape[:2]
        H, W = gray.shape
        if th > H or tw > W:
            return []
        img = _level(gray, pyr, f)
        sh, sw = tz.shape
        if sh > img.shape[0] or sw > img.shape[1]:
            return []
        res = _ncc(img, tz, tnorm, pyr)
        floor = max(0.3, thr - _COARSE_DROP)
        cands = []
        ry, rx = max(1, sh - 1), max(1, sw - 1)         # one peak per template-sized area
        while len(cands) < _MAX_CANDIDATES:              # peak, suppress its neighbourhood, repeat
            _, best, _, (x, y) = cv2.minMaxLoc(res)
            if best < floor:
                break
            cands.append((x, y))
            res[max(0, y - ry):y + ry + 1, max(0, x - rx):x + rx + 1] = -1
        raw = []
        r = f + 1                                        # refine window radius (full-res px)
        for cx, cy in cands:
            x0, y0 = max(0, cx * f - r), max(0, cy * f - r)
            x1, y1 = min(W, cx * f + tw + r + f), min(H, cy * f + th + r + f)
            if y1 - y0 < th or x1 - x0 < tw:
                continue
            fine = cv2.matchTemplate(gray[y0:y1, x0:x1], crop_gray, cv2.TM_CCOEFF_NORMED)
            _, gscore, _, (lx, ly) = cv2.minMaxLoc(fine)
            if gscore < thr - 0.15:                      # clearly not it in gray: skip the BGR check
                continue
            lx, ly = x0 + lx, y0 + ly
            score = float(cv2.matchTemplate(frame[ly:ly + th, lx:lx + tw], crop, cv2.TM_CCOEFF_NORMED)[0, 0])
            if score >= thr:
                raw.append((lx + tw / 2, ly + th / 2, tw, th, score))
        raw.sort(key=lambda d: -d[4])                    # refined boxes may now coincide: NMS again
        keep = []
        for d in raw:
            if all(abs(d[0] - k[0]) >= tw / 2 or abs(d[1] - k[1]) >= th / 2 for k in keep):
                keep.append(d)
        return keep

    @staticmethod
    def _color(frame, half, spec):
        """Blobs found at half resolution, then each box re-measured at full resolution."""
        _, bgr, tol, min_area, size = spec
        lo = np.array([max(0, c - tol) for c in bgr], np.uint8)
        hi = np.array([min(255, c + tol) for c in bgr], np.uint8)
        H, W = frame.shape[:2]
        raw = []
        for x, y, w, h, _ in _blobs(cv2.inRange(half, lo, hi), max(1, min_area // 4)):
            x0, y0 = max(0, 2 * x - 2), max(0, 2 * y - 2)
            m = cv2.inRange(frame[y0:min(H, 2 * (y + h) + 2), x0:min(W, 2 * (x + w) + 2)], lo, hi)
            area = cv2.countNonZero(m)
            if area < min_area:
                continue
            bx, by, bw, bh = cv2.boundingRect(m)
            if size is not None and (bw < size[0] / 2 or bh < size[1] / 2):
                continue
            raw.append((x0 + bx + bw / 2, y0 + by + bh / 2, bw, bh, round(area / (bw * bh), 3)))
        return raw

    def _motion(self, gray, pyr, spec):
        _, min_area = spec
        half = _level(gray, pyr, 2)
        prev = self._prev_gray
        if prev is None or prev.shape != half.shape:
            return []
        _, mask = cv2.threshold(cv2.absdiff(half, prev), _MOTION_DIFF, 255, cv2.THRESH_BINARY)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, _CLOSE)    # join leading/trailing edges of solid shapes
        return [(2 * x + w, 2 * y + h, 2 * w, 2 * h, 1.0) for x, y, w, h, _ in _blobs(mask, max(1, min_area // 4))]

    # -- association ---------------------------------------------------------------------------
    def _associate(self, name, raw, t) -> list[Obj]:
        tracks = self._tracks.setdefault(name, [])
        pairs = []
        for ti, tr in enumerate(tracks):
            dt = t - tr.t
            px, py = tr.x + tr.vx * dt, tr.y + tr.vy * dt
            for di, (x, y, w, h, _) in enumerate(raw):
                d = ((x - px) ** 2 + (y - py) ** 2) ** 0.5
                if d <= max(30.0, 1.5 * max(w, h)):
                    pairs.append((d, ti, di))
        pairs.sort()
        used_t, match = set(), {}
        for _, ti, di in pairs:
            if ti not in used_t and di not in match:
                used_t.add(ti)
                match[di] = tracks[ti]
        out = []
        for di, (x, y, w, h, score) in enumerate(raw):
            tr = match.get(di)
            if tr is None:
                tr = _Track(next(self._ids), x, y, t)
                tracks.append(tr)
            tr.x, tr.y, tr.t = x, y, t
            tr.hist = [s for s in tr.hist if t - s[0] <= _HISTORY_S and s[0] < t][-(_HISTORY_N - 1):] + [(t, x, y)]
            k = len(tr.hist)
            if k >= 2:                                   # least-squares slope of x(t), y(t)
                mt = sum(s[0] for s in tr.hist) / k
                mx = sum(s[1] for s in tr.hist) / k
                my = sum(s[2] for s in tr.hist) / k
                den = sum((s[0] - mt) ** 2 for s in tr.hist)
                if den > 0:
                    tr.vx = sum((s[0] - mt) * (s[1] - mx) for s in tr.hist) / den
                    tr.vy = sum((s[0] - mt) * (s[2] - my) for s in tr.hist) / den
            out.append(Obj(name, int(round(x)), int(round(y)), int(w), int(h), float(score),
                           tr.vx, tr.vy, tr.id))
        self._tracks[name] = [tr for tr in tracks if t - tr.t <= _KEEP_MISSING_S]
        return out


def describe(objs: list[Obj], ox: int = 0, oy: int = 0) -> str:
    """'player#1 412,630 v=-120,0 | enemy#3 880,610 v=-300,0' in screen coords (frame + ox, oy)."""
    return " | ".join(f"{o.name}#{o.id} {o.x + ox},{o.y + oy} v={round(o.vx)},{round(o.vy)}" for o in objs)
