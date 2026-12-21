"""Fast screen grabs for per-frame loops (game mode): MIT-SHM, else plain GetImage.

Uses libxcb through ctypes, on its own connection (not xutil's): unlike libX11, xcb reports a dead
X server as an error instead of exiting the process, and every reply is awaited with a deadline,
so a frozen server can't hang the loop either.
"""
from __future__ import annotations

import contextlib
import ctypes
import ctypes.util
import os
import select
import threading
import time

import numpy as np

from . import xutil

try:
    import cv2
except Exception:  # numpy fallback below
    cv2 = None

_TIMEOUT = 2.0  # s to wait for any reply
_ZPIXMAP = 2


def pins_hidden(rect):
    """pins.hidden(rect): deskpilot's on-screen pins and say bubbles off rect while it is read, so no
    pixel read ever contains them (no-op until pins.py is installed)."""
    try:
        from . import pins
    except ImportError:
        return contextlib.nullcontext()
    return pins.hidden(tuple(rect))


def pins_visible(rect) -> bool:
    """pins.visible_in(rect): a pin or say bubble is on screen over rect now (µs, no IPC)."""
    try:
        from . import pins
        return bool(pins.visible_in(tuple(rect)))
    except Exception:  # no pins.py: nothing is ever on screen
        return False


class _Screen(ctypes.Structure):
    _fields_ = [("root", ctypes.c_uint32), ("default_colormap", ctypes.c_uint32),
                ("white_pixel", ctypes.c_uint32), ("black_pixel", ctypes.c_uint32),
                ("current_input_masks", ctypes.c_uint32), ("width_in_pixels", ctypes.c_uint16),
                ("height_in_pixels", ctypes.c_uint16), ("width_in_mm", ctypes.c_uint16),
                ("height_in_mm", ctypes.c_uint16), ("min_installed_maps", ctypes.c_uint16),
                ("max_installed_maps", ctypes.c_uint16), ("root_visual", ctypes.c_uint32),
                ("backing_stores", ctypes.c_uint8), ("save_unders", ctypes.c_uint8),
                ("root_depth", ctypes.c_uint8), ("allowed_depths_len", ctypes.c_uint8)]


class _ScreenIter(ctypes.Structure):
    _fields_ = [("data", ctypes.POINTER(_Screen)), ("rem", ctypes.c_int), ("index", ctypes.c_int)]


class _Cookie(ctypes.Structure):
    _fields_ = [("sequence", ctypes.c_uint)]


class _GeomReply(ctypes.Structure):
    _fields_ = [("response_type", ctypes.c_uint8), ("depth", ctypes.c_uint8), ("sequence", ctypes.c_uint16),
                ("length", ctypes.c_uint32), ("root", ctypes.c_uint32), ("x", ctypes.c_int16),
                ("y", ctypes.c_int16), ("width", ctypes.c_uint16), ("height", ctypes.c_uint16),
                ("border_width", ctypes.c_uint16)]


class _ImageReply(ctypes.Structure):  # xcb_get_image_reply_t and xcb_shm_get_image_reply_t share this head
    _fields_ = [("response_type", ctypes.c_uint8), ("depth", ctypes.c_uint8), ("sequence", ctypes.c_uint16),
                ("length", ctypes.c_uint32), ("visual", ctypes.c_uint32), ("size", ctypes.c_uint32)]


_libs = None
_libs_lock = threading.Lock()


def _load():
    """libxcb, libxcb-shm (None if missing) and libc, with argument types, loaded once."""
    global _libs
    with _libs_lock:
        if _libs:
            return _libs
        xcb = ctypes.CDLL(ctypes.util.find_library("xcb") or "libxcb.so.1")
        try:
            shm = ctypes.CDLL(ctypes.util.find_library("xcb-shm") or "libxcb-shm.so.0")
        except OSError:
            shm = None
        libc = ctypes.CDLL(None, use_errno=True)
        P, U32, U16, I16, U8 = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint16, ctypes.c_int16, ctypes.c_uint8
        sig = {
            (xcb, "xcb_connect"): ([ctypes.c_char_p, ctypes.POINTER(ctypes.c_int)], P),
            (xcb, "xcb_connection_has_error"): ([P], ctypes.c_int),
            (xcb, "xcb_disconnect"): ([P], None),
            (xcb, "xcb_get_setup"): ([P], P),
            (xcb, "xcb_setup_roots_iterator"): ([P], _ScreenIter),
            (xcb, "xcb_get_file_descriptor"): ([P], ctypes.c_int),
            (xcb, "xcb_flush"): ([P], ctypes.c_int),
            (xcb, "xcb_generate_id"): ([P], U32),
            (xcb, "xcb_poll_for_reply"): ([P, ctypes.c_uint, ctypes.POINTER(P), ctypes.POINTER(P)], ctypes.c_int),
            (xcb, "xcb_poll_for_event"): ([P], P),
            (xcb, "xcb_get_geometry"): ([P, U32], _Cookie),
            (xcb, "xcb_get_image"): ([P, U8, U32, I16, I16, U16, U16, U32], _Cookie),
            (xcb, "xcb_get_image_data"): ([P], P),
            (xcb, "xcb_get_image_data_length"): ([P], ctypes.c_int),
            (libc, "shmget"): ([ctypes.c_int, ctypes.c_size_t, ctypes.c_int], ctypes.c_int),
            (libc, "shmat"): ([ctypes.c_int, P, ctypes.c_int], P),
            (libc, "shmdt"): ([P], ctypes.c_int),
            (libc, "shmctl"): ([ctypes.c_int, ctypes.c_int, P], ctypes.c_int),
            (libc, "free"): ([P], None),
        }
        if shm:
            sig.update({
                (shm, "xcb_shm_query_version"): ([P], _Cookie),
                (shm, "xcb_shm_attach"): ([P, U32, U32, U8], _Cookie),
                (shm, "xcb_shm_detach"): ([P, U32], _Cookie),
                (shm, "xcb_shm_get_image"): ([P, U32, I16, I16, U16, U16, U32, U8, U32, U32], _Cookie),
            })
        for (lib, name), (args, res) in sig.items():
            f = getattr(lib, name)
            f.argtypes, f.restype = args, res
        _libs = (xcb, shm, libc)
        return _libs


class Grabber:
    """Grabs one screen rectangle again and again. grab() returns a (h, w, 3) uint8 BGR array that
    is reused: valid until the next grab(). Parts of the rect off the screen come back black.
    hide_pins=False: grab pins too (the sandbox viewer mirrors them; callers that hide them themselves)."""

    def __init__(self, rect: tuple[int, int, int, int], display: str | None = None, hide_pins: bool = True):
        self.hide_pins = hide_pins
        self._xcb, self._shm_lib, self._libc = _load()
        self._lock = threading.RLock()  # grab_small calls grab() while holding it
        self._c = None
        self._shmid, self._addr, self._seg, self._shm_size = -1, None, 0, 0
        name = display or xutil.current_display() or os.environ.get("DISPLAY", "")
        c = self._xcb.xcb_connect(name.encode(), None)
        if not c or self._xcb.xcb_connection_has_error(c):
            if c:
                self._xcb.xcb_disconnect(c)
            raise RuntimeError(f"can't connect to X display {name!r}")
        self._c, self.display = c, name
        self._fd = self._xcb.xcb_get_file_descriptor(c)
        self._root = self._xcb.xcb_setup_roots_iterator(self._xcb.xcb_get_setup(c)).data.contents.root
        self._use_shm = self._shm_lib is not None and self._shm_query()
        self.rect = (0, 0, 0, 0)
        try:
            self.move(rect)
        except BaseException:
            self.close()
            raise

    # ------------------------------------------------------------ xcb plumbing

    def _reply(self, cookie: _Cookie):
        """The reply to a request (a malloc'd pointer, freed by the caller), within _TIMEOUT."""
        xcb, c = self._xcb, self._c
        xcb.xcb_flush(c)
        end = time.monotonic() + _TIMEOUT
        reply, err = ctypes.c_void_p(), ctypes.c_void_p()
        while True:
            if xcb.xcb_poll_for_reply(c, cookie.sequence, ctypes.byref(reply), ctypes.byref(err)):
                if err.value:
                    code = ctypes.cast(err, ctypes.POINTER(ctypes.c_uint8))[1]
                    self._libc.free(err)
                    raise RuntimeError(f"X request failed (error code {code})")
                if not reply.value:
                    raise RuntimeError("X connection lost")
                return reply.value
            if xcb.xcb_connection_has_error(c):
                raise RuntimeError("X connection lost")
            left = end - time.monotonic()
            if left <= 0:
                raise RuntimeError(f"X server {self.display} did not answer within {_TIMEOUT:g} s")
            select.select([self._fd], [], [], left)

    def _shm_query(self) -> bool:
        try:
            self._libc.free(self._reply(self._shm_lib.xcb_shm_query_version(self._c)))
            return True
        except RuntimeError:  # no MIT-SHM (remote display, or disabled)
            return False

    def _root_size(self) -> tuple[int, int]:
        r = self._reply(self._xcb.xcb_get_geometry(self._c, self._root))
        try:
            g = _GeomReply.from_address(r)
            return g.width, g.height
        finally:
            self._libc.free(r)

    def _shm_free(self) -> None:
        if self._seg:
            self._shm_lib.xcb_shm_detach(self._c, self._seg)
            self._xcb.xcb_flush(self._c)
            self._seg = 0
        if self._addr:
            self._libc.shmdt(self._addr)
            self._addr = None
        self._shm_size = 0

    def _shm_alloc(self, size: int) -> bool:
        """A shared segment of size bytes attached to us and the server; False if that fails."""
        shmid = self._libc.shmget(0, size, 0o1600)  # IPC_PRIVATE, IPC_CREAT | 0600
        if shmid < 0:
            return False
        addr = self._libc.shmat(shmid, None, 0)
        if addr in (None, ctypes.c_void_p(-1).value):
            self._libc.shmctl(shmid, 0, None)  # IPC_RMID
            return False
        seg = self._xcb.xcb_generate_id(self._c)
        seq = self._shm_lib.xcb_shm_attach(self._c, seg, shmid, 0).sequence
        try:
            self._root_size()  # a round trip: the server has attached (or failed) after it
            ok = True
        except RuntimeError:
            ok = False
        while ev := self._xcb.xcb_poll_for_event(self._c):  # an attach error lands here (unchecked)
            b = ctypes.cast(ev, ctypes.POINTER(ctypes.c_uint8))
            if b[0] == 0 and (b[2] | b[3] << 8) == seq & 0xFFFF:
                ok = False
            self._libc.free(ev)
        self._libc.shmctl(shmid, 0, None)  # freed once both sides detach, even if we crash
        self._addr, self._seg, self._shm_size = addr, seg, size
        if not ok:
            self._shm_free()
        return ok

    # ------------------------------------------------------------ public

    def move(self, rect) -> None:
        """Follow a moved/resized window: grab rect = (x, y, w, h) from now on."""
        x, y, w, h = (int(v) for v in rect)
        if w <= 0 or h <= 0:
            raise ValueError(f"empty grab rect {rect}")
        with self._lock:
            sw, sh = self._root_size()
            # The part of the rect on the screen, in screen and in output coordinates.
            x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + w, sw), min(y + h, sh)
            self._clip = (x0, y0, max(0, x1 - x0), max(0, y1 - y0))
            self._at = (x0 - x, y0 - y)
            if (w, h) != self.rect[2:]:
                self._out = np.zeros((h, w, 3), np.uint8)
            else:
                self._out[:] = 0
            size = w * h * 4
            if self._use_shm and size > self._shm_size:
                self._shm_free()
                if not self._shm_alloc(size):
                    self._use_shm = False
            self.rect = (x, y, w, h)

    def _to_bgr(self, bgrx: np.ndarray, dst: np.ndarray) -> None:
        """Convert 4-channel BGRX -> 3-channel BGR without waking OpenCV's full pthread pool.
        On 1080p, a single cv2.cvtColor call wakes all cores (~10x CPU for 1 ms wall); 32-row
        strips stay single-threaded (~1.5 ms wall, ~1.5 ms CPU)."""
        if cv2 is not None and dst.flags.c_contiguous:
            h = bgrx.shape[0]
            if h <= 32:
                cv2.cvtColor(bgrx, cv2.COLOR_BGRA2BGR, dst=dst)
            else:
                for y in range(0, h, 32):
                    cv2.cvtColor(bgrx[y:y + 32], cv2.COLOR_BGRA2BGR, dst=dst[y:y + 32])
        else:
            dst[:] = bgrx[:, :, :3]

    def _raw_bgrx(self):
        """Grab the clipped rect as a (ch, cw, 4) uint8 view plus an optional malloc reply to free.
        Caller must hold self._lock. Returns (None, None) when nothing is on screen."""
        if self._c is None:
            raise RuntimeError("grabber closed")
        cx, cy, cw, ch = self._clip
        if not cw or not ch:
            return None, None
        if self._use_shm:
            r = self._reply(self._shm_lib.xcb_shm_get_image(self._c, self._root, cx, cy, cw, ch,
                                                            0xFFFFFFFF, _ZPIXMAP, self._seg, 0))
            try:
                rep = _ImageReply.from_address(r)
                depth, size = rep.depth, rep.size
            finally:
                self._libc.free(r)
            data = (ctypes.c_uint8 * size).from_address(self._addr)
            r = None
        else:
            r = self._reply(self._xcb.xcb_get_image(self._c, _ZPIXMAP, self._root, cx, cy, cw, ch, 0xFFFFFFFF))
            depth = _ImageReply.from_address(r).depth
            size = self._xcb.xcb_get_image_data_length(r)
            data = (ctypes.c_uint8 * size).from_address(self._xcb.xcb_get_image_data(r))
        if size != cw * ch * 4 or depth not in (24, 32):
            if r is not None:
                self._libc.free(r)
            raise RuntimeError(f"unsupported screen format (depth {depth}, {size} bytes for {cw}x{ch})")
        return np.frombuffer(data, np.uint8, cw * ch * 4).reshape(ch, cw, 4), r

    def _pins_off(self):
        return pins_hidden(self.rect) if self.hide_pins else contextlib.nullcontext()

    def grab(self) -> np.ndarray:
        with self._pins_off(), self._lock:
            bgrx, r = self._raw_bgrx()
            if bgrx is None:
                return self._out
            try:
                ax, ay = self._at
                ch, cw = bgrx.shape[:2]
                self._to_bgr(bgrx, self._out[ay:ay + ch, ax:ax + cw])
            finally:
                if r is not None:
                    self._libc.free(r)
            return self._out

    def grab_small(self, max_side: int) -> tuple[np.ndarray, float]:
        """Grab directly into a downscaled BGR array (max(h, w) <= max_side), striding the raw
        4-channel SHM buffer before BGR conversion so a 1080p background recorder uses ~1% CPU."""
        with self._pins_off(), self._lock:
            _, _, w, h = self.rect
            k = min(1.0, max_side / max(h, w))
            if k >= 1.0:
                return self.grab().copy(), 1.0
            bgrx, r = self._raw_bgrx()
            ax, ay = self._at
            if bgrx is None:
                size = (max(1, round(w * k)), max(1, round(h * k)))
                return np.zeros((size[1], size[0], 3), np.uint8), k
            try:
                ch, cw = bgrx.shape[:2]
                if ax == 0 and ay == 0 and cw == w and ch == h:
                    step = max(1, int(1 / (2 * k))) if cv2 is not None else max(1, round(1 / k))
                    strided = bgrx[::step, ::step, :3]
                    if cv2 is not None:
                        size = (max(1, round(w * k)), max(1, round(h * k)))
                        return cv2.resize(np.ascontiguousarray(strided), size, interpolation=cv2.INTER_LINEAR), k
                    return strided.copy(), 1 / step
                # Partially off-screen: fall back to full grab + stride
                self._to_bgr(bgrx, self._out[ay:ay + ch, ax:ax + cw])
            finally:
                if r is not None:
                    self._libc.free(r)
            size = (max(1, round(w * k)), max(1, round(h * k)))
            if cv2 is not None:
                step = max(1, int(1 / (2 * k)))
                return cv2.resize(self._out[::step, ::step], size, interpolation=cv2.INTER_LINEAR), k
            step = max(1, round(1 / k))
            return self._out[::step, ::step].copy(), 1 / step

    def close(self) -> None:
        with self._lock:
            if self._c is None:
                return
            try:
                self._shm_free()
            finally:
                self._xcb.xcb_disconnect(self._c)
                self._c = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


class Recorder:
    """A ring buffer of the last `seconds` of one window: small frames grabbed at ~fps by a background
    thread with its own Grabber (own X connection), for motion clips. Stops itself after idle_s with
    no touch(), when rect() raises (window gone, display switched) or on stop().
    grabber: a Grabber (or anything with grab/move/close/rect) the thread then owns. rect() -> x, y,
    w, h of the window now. detect(frame, t) -> objects or None, on the full frame (optional).
    Pins: between captures (passive) a frame with a pin or say bubble over the window is skipped, not
    grabbed with the pins hidden (that would keep them off the screen for good); inside capturing()
    (play/run/clip(after=True) running) frames are grabbed with the pins hidden, like any other grab."""

    def __init__(self, grabber, rect, *, fps: float = 10, seconds: float = 10, max_side: int = 320,
                 detect=None, idle_s: float = 60, clock=time.monotonic, sleep=time.sleep):
        from collections import deque
        self.fps, self.seconds, self.max_side = float(fps), float(seconds), int(max_side)
        self.idle_s, self._clock, self._sleep = idle_s, clock, sleep
        self._grabber, self._rect, self._detect = grabber, rect, detect
        self._buf = deque(maxlen=max(2, int(self.seconds * self.fps) + 1))
        self._skipped = deque(maxlen=self._buf.maxlen)  # times of frames skipped for a visible pin
        self._capturing = 0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.last_touch = clock()
        self.why_stopped = ""
        self.cpu = 0.0  # share of one CPU the thread used (thread time / wall time)
        self.started = clock()
        self._thread = threading.Thread(target=self._loop, name="deskpilot-recorder", daemon=True)
        self._thread.start()

    @property
    def alive(self) -> bool:
        return self._thread.is_alive() and not self._stop.is_set()

    def touch(self) -> None:
        self.last_touch = self._clock()

    def stop(self, why: str = "stopped") -> None:
        if not self.why_stopped:
            self.why_stopped = why
        self._stop.set()

    def join(self, timeout: float = 2) -> None:
        self._thread.join(timeout)

    @contextlib.contextmanager
    def capturing(self):
        """A session captures this window now: grab every frame, pins hidden."""
        with self._lock:
            self._capturing += 1
        try:
            yield self
        finally:
            with self._lock:
                self._capturing -= 1

    def skipped(self, t_from: float = -1e18, t_to: float = 1e18) -> int:
        """How many frames in [t_from, t_to] were skipped because a pin covered the window."""
        with self._lock:
            return sum(t_from <= t <= t_to for t in self._skipped)

    def frames(self, t_from: float = -1e18, t_to: float = 1e18) -> list:
        """[(t, small frame (h, w, 3) BGR, scale = small/full, objs or None)] with t_from <= t <= t_to."""
        with self._lock:
            return [f for f in self._buf if t_from <= f[0] <= t_to]

    def _small(self, f):
        h, w = f.shape[:2]
        k = min(1.0, self.max_side / max(h, w))
        if k >= 1:
            return f.copy(), 1.0
        size = (max(1, round(w * k)), max(1, round(h * k)))
        if cv2 is not None:  # stride to <= 2x the target, then linear: ~0.1 ms where INTER_AREA takes ~2 ms
            step = max(1, int(1 / (2 * k)))
            return cv2.resize(f[::step, ::step], size, interpolation=cv2.INTER_LINEAR), k
        step = max(1, round(1 / k))
        return f[::step, ::step].copy(), 1 / step

    def _loop(self) -> None:
        wall0, cpu0 = self._clock(), time.thread_time()
        nxt = self._clock()
        try:
            while not self._stop.is_set():
                now = self._clock()
                if now - self.last_touch > self.idle_s:
                    self.stop(f"idle {self.idle_s:g}s")
                    break
                need_full = self._detect is not None and (
                    getattr(self._detect, "active", None) is None or self._detect.active()
                )
                passive = not self._capturing
                hide = getattr(self._grabber, "hide_pins", None)
                try:
                    r = tuple(int(v) for v in self._rect())
                    if r != tuple(self._grabber.rect):
                        self._grabber.move(r)
                    skip = passive and pins_visible(r)
                    if not skip:
                        if passive and hide:  # nothing to hide, and a hidden() would delay their re-show
                            self._grabber.hide_pins = False
                        try:
                            if not need_full and hasattr(self._grabber, "grab_small"):
                                small, k = self._grabber.grab_small(self.max_side)
                                full = None
                            else:
                                full = self._grabber.grab()
                        finally:
                            if passive and hide:
                                self._grabber.hide_pins = hide
                        skip = passive and pins_visible(r)  # one came back during the grab: drop it
                except Exception as e:
                    self.stop(f"window gone ({type(e).__name__}: {e})")
                    break
                if skip:
                    with self._lock:
                        self._skipped.append(now)
                elif full is not None:
                    small, k = self._small(full)
                objs = None
                if not skip and full is not None and self._detect is not None:
                    try:
                        objs = self._detect(full, now)
                    except Exception:
                        objs = None
                if not skip:
                    with self._lock:
                        self._buf.append((now, small, k, objs))
                wall = self._clock() - wall0
                if wall > 0:
                    self.cpu = (time.thread_time() - cpu0) / wall
                nxt += 1 / self.fps
                left = nxt - self._clock()
                if left > 0:
                    self._stop.wait(left) if self._sleep is time.sleep else self._sleep(left)
                else:
                    nxt = self._clock()  # fell behind: don't burst to catch up
        finally:
            try:
                self._grabber.close()
            except Exception:
                pass
