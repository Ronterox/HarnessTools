"""say() bubbles and pin() marks on screen: the in-server client of the overlay process (overlay.py).

One overlay process per X display, spawned on first use and fed JSON lines; it exits when we do (stdin EOF), taking
its marks with it. The overlay reports every pin's on-screen box as it moves, shows and hides, so hidden() knows
without asking whether anything visible would be in a grab: the common case (nothing there, or already hidden) costs
no IPC. Any overlay failure is swallowed: marks are never worth breaking an action for.
Disable with env DESKPILOT_PINS=0.
"""
from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import threading
import time

from . import osd, xutil

Rect = tuple[int, int, int, int]
SHAPES = ("circle", "box", "arrow", "note", "underline", "path")
RESHOW_S = 0.3          # overlays come back this long after the last hidden() exit
SETTLE_S = 0.05         # a compositor shows an unmap at its next frame (real desktop only)
REQ_TIMEOUT = 5.0       # add/say/clear (the first one includes the overlay's GTK start-up)
HIDE_TIMEOUT = 1.0      # a hide unanswered this long: the overlay is wedged, kill it (its marks go too)

_lock = threading.RLock()
_cond = threading.Condition(_lock)
_overlays: dict[str | None, _Overlay] = {}
_pins: dict[int, dict] = {}       # id -> {id, shape, rect, win_id, text, visible, bbox, mapped, display}
_says: dict[str | None, dict] = {}  # display -> {bbox, mapped}
_events: list[dict] = []
_next_id = 1
_active = 0                       # hidden() blocks currently open
_last_exit = 0.0
_reshower: threading.Thread | None = None


def enabled() -> bool:
    return os.environ.get("DESKPILOT_PINS", "1") != "0"


def _spawn(display: str | None) -> subprocess.Popen:
    env = dict(os.environ, DISPLAY=display) if display else dict(os.environ)
    env.update(NO_AT_BRIDGE="1", GDK_BACKEND="x11", GDK_SCALE="1", GDK_DPI_SCALE="1")
    return subprocess.Popen([sys.executable, "-m", "deskpilot.overlay"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=env)


class _Overlay:
    def __init__(self, display: str | None):
        self.display = display
        self.proc = _spawn(display)
        self.dead = False
        self.suppressing = False  # a hide was sent and no show yet
        self.seq = 0
        self.replies: dict[int, dict] = {}
        threading.Thread(target=self._read, daemon=True, name="deskpilot-pins").start()

    def send(self, msg: dict) -> bool:
        """Write one line (caller holds _lock). False when the overlay is gone."""
        if self.dead:
            return False
        try:
            self.proc.stdin.write(json.dumps(msg) + "\n")
            self.proc.stdin.flush()
            return True
        except Exception:
            self.kill()
            return False

    def request(self, msg: dict, timeout: float) -> dict | None:
        """Send and wait for the reply (caller holds _lock, released while waiting). None on any failure."""
        self.seq += 1
        seq = self.seq
        if not self.send({**msg, "seq": seq}):
            return None
        deadline = time.monotonic() + timeout
        while seq not in self.replies and not self.dead:
            left = deadline - time.monotonic()
            if left <= 0:
                self.kill()
                return None
            _cond.wait(left)
        return self.replies.pop(seq, None)

    def kill(self, quiet: bool = False) -> None:
        if not self.dead:
            try:
                self.proc.kill()
            except Exception:
                pass
        self._forget(quiet)

    def _forget(self, quiet: bool = False) -> None:
        """The process is gone (died, or we killed it as wedged): so are its marks. Each pin lost that way is an
        overlay_lost event, so the user's pins never vanish without Claude being told. Once only: a late EOF must not
        touch the pins of a newer overlay on the same display."""
        if self.dead:
            return
        self.dead = True
        for i in [i for i, p in _pins.items() if p["display"] == self.display]:
            del _pins[i]
            if not quiet:
                _events.append({"id": i, "event": "overlay_lost"})
        _says.pop(self.display, None)
        if _overlays.get(self.display) is self:
            del _overlays[self.display]
        _cond.notify_all()

    def _read(self) -> None:
        try:
            for line in self.proc.stdout:
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                with _cond:
                    self._handle(msg)
                    _cond.notify_all()
        except Exception:
            pass
        with _cond:
            self._forget()

    def _handle(self, msg: dict) -> None:
        if "seq" in msg:
            self.replies[msg["seq"]] = msg
            return
        ev, iid = msg.get("ev"), msg.get("id")
        if iid == 0:  # the say bubble
            if ev == "gone":
                _says.pop(self.display, None)
            elif ev == "state" and self.display in _says:
                _says[self.display].update(bbox=tuple(msg["bbox"]), mapped=msg["mapped"])
            return
        p = _pins.get(iid)
        if p is None or p["display"] != self.display:
            return
        if ev == "state":
            p.update(rect=tuple(msg["rect"]), bbox=tuple(msg["bbox"]), visible=msg["visible"], mapped=msg["mapped"])
        elif ev == "gone":
            del _pins[iid]
            if msg.get("why") in ("closed", "window_gone"):
                _events.append({"id": iid, "event": msg["why"]})


def _overlay(spawn: bool = True) -> _Overlay | None:
    """The current display's overlay (caller holds _lock)."""
    disp = xutil.current_display()
    ov = _overlays.get(disp)
    if (ov is None or ov.dead) and spawn and enabled():
        try:
            ov = _overlays[disp] = _Overlay(disp)
        except Exception:
            return None
    return ov if ov is not None and not ov.dead else None


def _failed(r: dict | None) -> str:
    if r is None:
        return "the on-screen overlay did not answer"
    return r.get("error") or "the on-screen overlay failed"


def say(text: str, rect: Rect | None, *, win_id: int | None = None, seconds: float | None = None,
        color: str | None = None) -> dict:
    """One bubble at a time: a new say replaces the old one. Returns {"seconds", "at"} (at: the bubble's box);
    on an overlay failure at is None and "error" says why."""
    secs = float(seconds) if seconds is not None else min(12.0, max(3.0, 2.5 + 0.06 * len(text)))
    with _cond:
        ov = _overlay()
        if ov is None:
            return {"seconds": secs, "at": None, "error": "the on-screen overlay is not available"}
        r = ov.request({"op": "say", "text": text, "rect": list(rect) if rect else None, "win": win_id,
                        "seconds": secs, "color": color}, REQ_TIMEOUT)
        if not r or not r.get("ok"):
            return {"seconds": secs, "at": None, "error": _failed(r)}
        _says[ov.display] = {"bbox": tuple(r["bbox"]), "mapped": r["mapped"]}
        return {"seconds": secs, "at": tuple(r["bbox"])}


def add(shape: str, rect: Rect, *, win_id: int | None = None, text: str | None = None, color: str | None = None,
        start: tuple[int, int] | None = None, points: list[tuple[int, int]] | None = None, closed: bool = False,
        head: bool = False) -> dict:
    """Pin a mark that stays until cleared, closed by the user (✕) or its window closes. With win_id it follows
    that window. path: a smooth curve through points (relative to rect's x, y), closed= joins its ends, head= puts an
    arrowhead on the last point. On an overlay failure the result also has "error" and the pin is not kept."""
    global _next_id
    if shape not in SHAPES:
        raise ValueError(f"unknown shape {shape!r}: use one of {', '.join(SHAPES)}")
    if shape == "path":
        if not points or len(points) < 2:
            raise ValueError("a path needs points=: at least 2 (dx, dy) relative to rect's top-left")
        points = [[int(p[0]), int(p[1])] for p in points]
    elif points is not None:
        raise ValueError(f"points= is only for shape 'path', not {shape!r}")
    rect = tuple(int(v) for v in rect)
    with _cond:
        iid = _next_id
        _next_id += 1
        out = {"id": iid, "shape": shape, "rect": rect, "win_id": win_id, "text": text}
        ov = _overlay()
        if ov is None:
            return {**out, "error": "the on-screen overlay is not available"}
        r = ov.request({"op": "add", "id": iid, "shape": shape, "rect": list(rect), "win": win_id, "text": text,
                        "color": color, "start": list(start) if start else None, "points": points,
                        "closed": bool(closed), "head": bool(head)}, REQ_TIMEOUT)
        if not r or not r.get("ok"):
            return {**out, "error": _failed(r)}
        _pins[iid] = {**out, "rect": tuple(r["rect"]), "bbox": tuple(r["bbox"]), "visible": r["visible"],
                      "mapped": r["mapped"], "display": ov.display}
        return out


def clear(ids: list[int] | None = None) -> list[int]:
    """Remove pins (None = all); returns the ids actually removed."""
    with _cond:
        gone = sorted(_pins) if ids is None else [i for i in dict.fromkeys(ids) if i in _pins]
        by_disp: dict[str | None, list[int]] = {}
        for i in gone:
            by_disp.setdefault(_pins.pop(i)["display"], []).append(i)
        for disp, ids_ in by_disp.items():
            ov = _overlays.get(disp)
            if ov is not None and not ov.dead:
                ov.request({"op": "clear", "ids": ids_}, REQ_TIMEOUT)
        return gone


def listing() -> list[dict]:
    with _lock:
        return [{k: p[k] for k in ("id", "shape", "rect", "win_id", "text", "visible")}
                for _, p in sorted(_pins.items())]


def take_events() -> list[dict]:
    with _lock:
        out = list(_events)
        _events.clear()
        return out


def _inter(a, b) -> bool:
    if b is None:
        return True
    return a[0] < b[0] + max(b[2], 1) and b[0] < a[0] + a[2] and a[1] < b[1] + max(b[3], 1) and b[1] < a[1] + a[3]


def _shown_in(disp: str | None, rect) -> bool:
    if any(p["mapped"] and p["display"] == disp and _inter(p["bbox"], rect) for p in _pins.values()):
        return True
    s = _says.get(disp)
    return bool(s and s["mapped"] and _inter(s["bbox"], rect))


def visible_in(rect: Rect | None = None) -> bool:
    """Whether a pin, its ✕ or the say bubble on the current display covers part of rect (None = anywhere) and is on
    screen, or would be but for a hidden() block or its re-show delay. No IPC, µs: a recorder that would otherwise
    hide them on every frame can skip those frames instead."""
    if not (_pins or _says):
        return False
    disp = xutil.current_display()
    with _lock:
        if any(p["visible"] and p["display"] == disp and _inter(p["bbox"], rect) for p in _pins.values()):
            return True
        s = _says.get(disp)
        return bool(s and _inter(s["bbox"], rect))


@contextlib.contextmanager
def hidden(rect: Rect | None = None):
    """Keep pins, say bubbles and the action indicator out of a pixel read of rect (None = the whole screen).

    On entry everything visible that intersects rect is unmapped and the overlay has acked (plus a compositor settle
    on the real desktop, or the overlay's own when the X server can't restore what was beneath at once). Nothing visible there, or already hidden: no IPC, a few µs. Overlays come back RESHOW_S
    after the last hidden() exit, so a frame loop keeps them hidden while it runs."""
    global _active, _last_exit
    disp = xutil.current_display()
    with _cond:
        _active += 1
    try:
        hid, settle = False, 0.0
        if _pins or _says:
            with _cond:
                ov = _overlays.get(disp)
                if ov is not None and not ov.dead and _shown_in(disp, rect):
                    ov.suppressing = True
                    _ensure_reshower()
                    r = ov.request({"op": "hide", "rect": list(rect) if rect else None}, HIDE_TIMEOUT)
                    hid = r is not None
                    settle = float(r.get("settle") or 0.0) if r else 0.0
        osd_sleeps = osd._proc is not None and time.monotonic() < osd._visible_until  # osd.hide() waits itself
        osd.hide()
        if hid and disp is None:
            settle = max(settle, 0.0 if osd_sleeps else SETTLE_S)
        if settle > 0:
            time.sleep(settle)
        yield
    finally:
        with _cond:
            _active -= 1
            _last_exit = time.monotonic()
            _cond.notify_all()


def _ensure_reshower() -> None:
    global _reshower
    if _reshower is None or not _reshower.is_alive():
        _reshower = threading.Thread(target=_reshow_loop, daemon=True, name="deskpilot-pins-reshow")
        _reshower.start()


def _reshow_loop() -> None:
    with _cond:
        while True:
            pend = [ov for ov in _overlays.values() if ov.suppressing and not ov.dead]
            if not pend or _active:
                _cond.wait()
                continue
            left = _last_exit + RESHOW_S - time.monotonic()
            if left > 0:
                _cond.wait(left)
                continue
            for ov in pend:
                ov.suppressing = False
                if ov.send({"op": "show"}):
                    # until the overlay's state lines arrive, count them as back on screen: a grab meanwhile
                    # then hides them again instead of capturing them
                    for p in _pins.values():
                        if p["display"] == ov.display and p["visible"]:
                            p["mapped"] = True
                    if ov.display in _says:
                        _says[ov.display]["mapped"] = True


def _reset() -> None:
    """Tests: stop every overlay and forget all state."""
    global _next_id, _active, _last_exit
    with _cond:
        for ov in list(_overlays.values()):
            ov.kill(quiet=True)
        _overlays.clear()
        _pins.clear()
        _says.clear()
        _events.clear()
        _next_id, _active, _last_exit = 1, 0, 0.0
        _cond.notify_all()
