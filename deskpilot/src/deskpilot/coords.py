"""Coordinate prefixes: "w:640,210" is window-relative, "s:2560,210" is screen. Plain ints keep their
old meaning (screen px, or window px when coords='window'); handled by the caller."""
from __future__ import annotations


def _split(value: str) -> tuple[str, str]:
    v = value.strip().lower()
    if v[:2] not in ("w:", "s:"):
        raise RuntimeError(f"coordinate {value!r} needs a prefix: 'w:' (window-relative) or 's:' (screen), "
                           "e.g. 'w:640,210' / 's:2560,210'; or pass plain ints")
    return v[0], v[2:].replace(" ", "")


def _nums(body: str, n: int, value) -> list[int]:
    try:
        parts = [int(float(p)) for p in body.split(",")]
    except ValueError:
        parts = []
    if len(parts) != n:
        raise RuntimeError(f"bad coordinate {value!r}: expected {n} comma-separated number(s) after the prefix")
    return parts


def _need_win(kind: str, win, value):
    if kind == "w" and win is None:
        raise RuntimeError(f"coordinate {value!r} is window-relative ('w:') but there is no window; pass "
                           "window= or use 's:' screen coordinates")


def _inside(win, x: int | None, y: int | None, value) -> None:
    if (x is not None and not 0 <= x < win.w) or (y is not None and not 0 <= y < win.h):
        raise RuntimeError(f"coordinate {value!r} is outside the window ({win.w}x{win.h}, "
                           f"valid w:0..{win.w - 1},0..{win.h - 1})")


def parse_point(value: str, win) -> tuple[int, int]:
    """'w:x,y' | 's:x,y' -> screen (sx, sy)."""
    kind, body = _split(value)
    _need_win(kind, win, value)
    x, y = _nums(body, 2, value)
    if kind == "s":
        return x, y
    _inside(win, x, y, value)
    return win.x + x, win.y + y


def parse_axis(value: str, win, axis: str) -> int:
    """'w:640' | 's:2560' -> screen px on that axis ('x' or 'y')."""
    kind, body = _split(value)
    _need_win(kind, win, value)
    (v,) = _nums(body, 1, value)
    if kind == "s":
        return v
    _inside(win, v if axis == "x" else None, v if axis == "y" else None, value)
    return (win.x if axis == "x" else win.y) + v


def parse_region(value: str, win) -> tuple[int, int, int, int]:
    """'w:x,y,w,h' | 's:x,y,w,h' -> screen (x, y, w, h). A window-relative region is not clipped."""
    kind, body = _split(value)
    _need_win(kind, win, value)
    x, y, w, h = _nums(body, 4, value)
    if kind == "s":
        return x, y, w, h
    return win.x + x, win.y + y, w, h


def fmt(sx: int, sy: int, win=None) -> str:
    """'w:640,210 (s:2560,210)' when a window is known, else 'sx,sy'."""
    if win is None:
        return f"{sx},{sy}"
    return f"w:{sx - win.x},{sy - win.y} (s:{sx},{sy})"
