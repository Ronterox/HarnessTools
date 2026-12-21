"""X11 helpers: window listing/management and raw input via wmctrl + xdotool.

Queries (windows, geometry, focus, properties) go over one persistent python-xlib connection per
display, a ~0.1 ms round trip instead of a ~5 ms tool spawn; the tools remain the fallback when
python-xlib is missing or can't connect. Input always goes through xdotool."""
from __future__ import annotations

import atexit
import ctypes
import ctypes.util
import os
import re
import select
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass

try:  # pure Python: a dead X server raises here instead of exiting the process (libX11 would)
    from Xlib import X, XK, display as _xdisplay, error as _xerror
    from Xlib.protocol import display as _xproto, request as _xreq
    for _g in ("xf86", "xkb", "latin2", "latin3", "latin4", "greek", "cyrillic", "technical", "special", "publishing"):
        XK.load_keysym_group(_g)  # key names beyond latin1/miscellany (XF86AudioPlay, ISO_Level3_Shift...)
except Exception:  # no python-xlib: every query uses the X tools instead
    _xdisplay = None


# The X display every command targets: None = the user's desktop ($DISPLAY), else e.g. ":91" (a
# sandbox from procs.py). Switched for the whole server, so all tools agree on one display.
_display: str | None = None
_has_wm: dict[str | None, bool] = {}


def use_display(display: str | None) -> None:
    global _display
    _display = display
    with _xlock:  # keep the desktop's connection and the new display's; drop a left sandbox's
        for name in [n for n in _xconns if n not in (_xname_of(None), _xname_of(display))]:
            _xdrop(name)


def current_display() -> str | None:
    return _display


def env() -> dict[str, str]:
    """Environment for X clients aimed at the current display."""
    e = dict(os.environ)
    if _display:
        e["DISPLAY"] = _display
    return e


def run(*args: str, input: str | None = None, timeout: float = 15) -> str:
    r = subprocess.run(args, capture_output=True, text=True, input=input, timeout=timeout, env=env())
    if r.returncode != 0:
        raise RuntimeError(f"{args[0]} failed: {r.stderr.strip() or r.returncode}")
    return r.stdout


# ---------------------------------------------------------------- persistent X connection

_xlock = threading.RLock()  # one request/reply exchange at a time on a connection
_xconns: dict[str, object] = {}  # display name -> Xlib Display


class _NoXlib(Exception):
    """python-xlib can't be used for this display: take the subprocess path."""


# A frozen (not dead) X server must not hang us: python-xlib waits in select() with no timeout, so
# its module gets a select() that gives up at _x's deadline. Outside _x (no deadline) it is plain.
_X_TIMEOUT = 5.0
_xdeadline: float | None = None


class _XTimeout(Exception):
    pass


class _BoundedSelect:
    error = select.error

    @staticmethod
    def select(r, w, x, timeout=None):
        if _xdeadline is None:
            return select.select(r, w, x, timeout)
        left = max(0.0, _xdeadline - time.monotonic())
        res = select.select(r, w, x, left if timeout is None else min(timeout, left))
        if not any(res) and (timeout is None or timeout > left):
            raise _XTimeout
        return res


if _xdisplay is not None:
    _xproto.select = _BoundedSelect


def _xname_of(display: str | None) -> str:
    return display or os.environ.get("DISPLAY", "")


def _xdrop(name: str) -> None:
    d = _xconns.pop(name, None)
    if d is not None:
        try:
            d.display.close_internal("client")  # no flush: the server may be frozen
        except Exception:
            pass


_CURRENT = object()


def _x(fn, display=_CURRENT):
    """fn(d) on the current display's (or the given display's) persistent connection. Raises _NoXlib when python-xlib is
    missing or can't connect (callers then run the X tools); an X error (say, a window that just
    vanished) is a RuntimeError, as a failing tool would be. A connection whose server went away (a
    stopped sandbox, maybe since restarted on the same number) is reopened once. A server that
    doesn't answer within _X_TIMEOUT s (frozen) costs the connection and is a RuntimeError; the
    next call connects afresh."""
    global _xdeadline
    if _xdisplay is None:
        raise _NoXlib
    name = _xname_of(_display if display is _CURRENT else display)
    with _xlock:
        _xdeadline = time.monotonic() + _X_TIMEOUT
        try:
            for _ in range(2):
                d = _xconns.get(name)
                if d is None:
                    try:
                        d = _xconns[name] = _xdisplay.Display(name)
                    except _XTimeout:
                        raise
                    except Exception as e:
                        raise _NoXlib from e
                try:
                    _xdrain(d)
                    return fn(d)
                except _xerror.XError as e:
                    raise RuntimeError(f"X request failed: {e}") from e
                except (_xerror.ConnectionClosedError, OSError):
                    _xdrop(name)
            raise _NoXlib
        except _XTimeout:
            _xdrop(name)
            raise RuntimeError(f"X server {name} did not answer within {_X_TIMEOUT:g} s") from None
        finally:
            _xdeadline = None


def _xdrain(d) -> None:
    """Read queued events. We select none, but MappingNotify reaches every client (xdotool remaps a
    key for each non-ASCII character it types): keeps the keymap cache current, the queue short."""
    while d.pending_events():
        e = d.next_event()
        if e.type == X.MappingNotify and e.request == X.MappingKeyboard:
            d.refresh_keyboard_mapping(e)


def _xprop_req(d, wid: int, name: str):
    """A GetProperty request sent without waiting: many are answered in one round trip."""
    return _xreq.GetProperty(display=d.display, defer=1, delete=0, window=wid, property=d.get_atom(name),
                             type=X.AnyPropertyType, long_offset=0, long_length=1 << 24)


def _xval(r):
    """A property request's value (bytes for 8-bit data, an int array else); None when unset.
    Raises the request's X error."""
    r.reply()
    return r.value[1] if r.property_type else None


def _xget(d, wid: int, name: str):
    return _xval(_xprop_req(d, wid, name))


def _card(v) -> int | None:
    """First CARDINAL of a property value, signed like wmctrl prints it (0xFFFFFFFF = -1)."""
    if not v:
        return None
    return v[0] - (1 << 32) if v[0] >= 1 << 31 else v[0]


def _title(net, wm) -> str | None:
    """_NET_WM_NAME, else WM_NAME (as xdotool and wmctrl read them); None when neither is set."""
    if net:
        return net.decode("utf-8", "replace")
    if wm is not None:
        return wm.decode("latin-1")
    return None if net is None else ""


def _wm_class(v) -> str | None:
    """WM_CLASS as 'instance.class' (wmctrl -x); None when unset."""
    if v is None:
        return None
    return ".".join(p.decode("utf-8", "replace") for p in v.rstrip(b"\0").split(b"\0")[:2])


def _xtitle(d, wid: int) -> str | None:
    net = _xget(d, wid, "_NET_WM_NAME")
    return _title(net, None if net else _xget(d, wid, "WM_NAME"))


def _xgeom(d, wid: int) -> tuple[int, int, int, int]:
    """As xwininfo reports it: the outer corner (inside any border) translated to the root, and the
    window's own size."""
    w = d.create_resource_object("window", wid)
    g = w.get_geometry()
    t = g.root.translate_coords(w, -g.border_width, -g.border_width)
    return t.x, t.y, g.width, g.height


_SCAN_PROPS = ("_NET_WM_DESKTOP", "_NET_WM_PID", "WM_CLASS", "_NET_WM_NAME")


def _xscan(d, wids, attrs: bool = False) -> list[tuple[int, dict, tuple | None, object]]:
    """Properties, geometry (as _xgeom) and optionally attributes of many windows in two round
    trips: deferred requests go out together, then their replies are read. The props dict has
    _SCAN_PROPS, plus the fallbacks the first answers call for: WM_NAME (no _NET_WM_NAME),
    _WIN_WORKSPACE (no _NET_WM_DESKTOP), _NET_WM_WINDOW_TYPE (on all desktops: maybe a desktop or
    dock). Windows gone meanwhile are left out; geometry is None when only it failed."""
    root = _xroot(d)
    sent = [(wid, [_xprop_req(d, wid, n) for n in _SCAN_PROPS],
             _xreq.GetGeometry(display=d.display, defer=1, drawable=wid),
             _xreq.GetWindowAttributes(display=d.display, defer=1, window=wid) if attrs else None)
            for wid in wids]
    got = []
    for wid, props, g, a in sent:
        try:
            vals = {n: _xval(r) for n, r in zip(_SCAN_PROPS, props)}
            if a is not None:
                a.reply()
        except _xerror.XError:
            continue
        more = {n: None for n in ("WM_NAME", "_WIN_WORKSPACE", "_NET_WM_WINDOW_TYPE")}
        if not vals["_NET_WM_NAME"]:
            more["WM_NAME"] = _xprop_req(d, wid, "WM_NAME")
        if vals["_NET_WM_DESKTOP"] is None:
            more["_WIN_WORKSPACE"] = _xprop_req(d, wid, "_WIN_WORKSPACE")
        elif _card(vals["_NET_WM_DESKTOP"]) == -1:
            more["_NET_WM_WINDOW_TYPE"] = _xprop_req(d, wid, "_NET_WM_WINDOW_TYPE")
        try:
            g.reply()
            t = _xreq.TranslateCoords(display=d.display, defer=1, src_wid=wid, dst_wid=root,
                                      src_x=-g.border_width, src_y=-g.border_width)
        except _xerror.XError:
            g = t = None
        got.append((wid, vals, more, (g, t), a))
    out = []
    for wid, vals, more, (g, t), a in got:
        try:
            vals.update({n: r and _xval(r) for n, r in more.items()})
        except _xerror.XError:
            continue
        geom = None
        if t is not None:
            try:
                t.reply()
                geom = (t.x, t.y, g.width, g.height)
            except _xerror.XError:
                pass
        out.append((wid, vals, geom, a))
    return out


def _xtoplevel(d, wid: int) -> int | None:
    """The child of the root that holds wid; None for the root itself."""
    for _ in range(32):
        t = d.create_resource_object("window", wid).query_tree()
        if not t.parent or t.parent.id == 0:
            return None
        if t.parent.id == t.root.id:
            return wid
        wid = t.parent.id
    return wid


def _xroot(d) -> int:
    return d.screen().root.id


@dataclass
class Win:
    id: int
    desktop: int
    pid: int
    wm_class: str
    title: str
    x: int = 0
    y: int = 0
    w: int = 0
    h: int = 0

    @property
    def hex(self) -> str:
        return f"0x{self.id:08x}"

    @property
    def app(self) -> str:
        return self.wm_class.rsplit(".", 1)[-1]


def has_wm() -> bool:
    """Is an EWMH window manager running on the current display? (A sandbox usually has none, and
    then wmctrl and _NET_* properties don't work: windows are found and focused with plain X calls.)
    Always True for the user's desktop: a slow or failing wmctrl there must never switch on the
    WM-less paths (frame windows would then defeat the own-terminal check)."""
    if _display is None:
        return True
    if _display not in _has_wm:
        try:
            run("wmctrl", "-m", timeout=5)
            _has_wm[_display] = True
        except Exception:
            _has_wm[_display] = False
    return _has_wm[_display]


def active_window_id() -> int | None:
    wm = has_wm()

    def q(d):
        if wm:
            return _card(_xget(d, _xroot(d), "_NET_ACTIVE_WINDOW"))
        f = d.get_input_focus().focus  # an int for None/PointerRoot
        if isinstance(f, int) or f.id == _xroot(d):
            return None
        return _xtoplevel(d, f.id)
    try:
        return _x(q)
    except _NoXlib:
        pass
    except Exception:
        return None
    try:
        if not wm:
            return _toplevel_of(int(run("xdotool", "getwindowfocus", "-f").strip()))
        return int(run("xdotool", "getactivewindow").strip())
    except Exception:
        return None


def geometry(wid: int) -> tuple[int, int, int, int]:
    """Absolute client-area geometry (x, y, w, h) of a window."""
    try:
        return _x(lambda d: _xgeom(d, wid))
    except _NoXlib:
        pass
    out = run("xwininfo", "-id", str(wid))
    get = lambda k: int(re.search(rf"{k}:\s+(-?\d+)", out).group(1))
    return get("Absolute upper-left X"), get("Absolute upper-left Y"), get("Width"), get("Height")


def _is_desktop_or_dock(wid: int) -> bool:
    try:
        return _x(lambda d: bool({d.get_atom("_NET_WM_WINDOW_TYPE_DESKTOP"), d.get_atom("_NET_WM_WINDOW_TYPE_DOCK")}
                                 & set(_xget(d, wid, "_NET_WM_WINDOW_TYPE") or ())))
    except _NoXlib:
        pass
    except Exception:
        return False
    try:
        t = run("xprop", "-id", str(wid), "_NET_WM_WINDOW_TYPE")
    except Exception:
        return False
    return "DESKTOP" in t or "DOCK" in t


def _toplevel_of(wid: int) -> int:
    """Without a WM, focus can sit on a subwindow: climb to the child of the root."""
    try:
        top = _x(lambda d: _xtoplevel(d, wid))
        if top is None:
            raise RuntimeError(f"0x{wid:x} is the root window")
        return top
    except _NoXlib:
        pass
    root = None
    for _ in range(32):
        out = run("xwininfo", "-children", "-id", str(wid))
        m_root = re.search(r"Root window id: (0x[0-9a-f]+)", out)
        m_par = re.search(r"Parent window id: (0x[0-9a-f]+)", out)
        if not m_root or not m_par:
            return wid
        root = int(m_root.group(1), 16)
        parent = int(m_par.group(1), 16)
        if parent == root:
            return wid
        wid = parent
    return wid


class _XResSpec(ctypes.Structure):
    _fields_ = [("client", ctypes.c_ulong), ("mask", ctypes.c_uint)]


class _XResValue(ctypes.Structure):
    _fields_ = [("spec", _XResSpec), ("length", ctypes.c_long), ("value", ctypes.c_void_p)]


_xlibs = None


def _xres_libs():
    """libX11 + libXRes, set up once. Connections are opened per query instead of cached: a cached
    one to a sandbox that has since stopped would make Xlib's I/O error handler exit the server."""
    global _xlibs
    if _xlibs is not None:
        return _xlibs
    x11 = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
    xres = ctypes.CDLL(ctypes.util.find_library("XRes") or "libXRes.so.1")
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    # A window that vanished between listing and asking must not kill the server (Xlib's default
    # error handler exits the process): ignore X protocol errors. Note this handler is process-wide
    # for libX11 (nothing else in deskpilot uses libX11 through ctypes; PIL and python-xlib don't).
    handler = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)(lambda d, e: 0)
    x11.XSetErrorHandler(handler)
    x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
    xres.XResQueryClientIds.argtypes = [ctypes.c_void_p, ctypes.c_long, ctypes.POINTER(_XResSpec),
                                        ctypes.POINTER(ctypes.c_long), ctypes.POINTER(ctypes.POINTER(_XResValue))]
    xres.XResGetClientPid.argtypes = [ctypes.POINTER(_XResValue)]
    xres.XResGetClientPid.restype = ctypes.c_int
    xres.XResClientIdsDestroy.argtypes = [ctypes.c_long, ctypes.POINTER(_XResValue)]
    _xlibs = (x11, xres, handler)
    return _xlibs


def xres_pid(wid: int, display: str | None = None) -> int:
    """Pid of the X client that owns wid, asked of the X server itself (XRes extension). Works for
    toolkits that don't set _NET_WM_PID (Tk, Xephyr, many games); 0 when unknown or remote.
    display: which X server to ask (default: the current one)."""
    try:
        x11, xres, _ = _xres_libs()
        dpy = x11.XOpenDisplay((display or _display or os.environ.get("DISPLAY", "")).encode())
        if not dpy:
            return 0
    except Exception:
        return 0
    try:
        spec = _XResSpec(wid, 2)  # XRES_CLIENT_ID_PID_MASK
        n = ctypes.c_long(0)
        vals = ctypes.POINTER(_XResValue)()
        if xres.XResQueryClientIds(dpy, 1, ctypes.byref(spec), ctypes.byref(n), ctypes.byref(vals)) != 0:
            return 0  # returns X's Success (0) when it worked
        pid = 0
        for i in range(n.value):
            p = xres.XResGetClientPid(ctypes.byref(vals[i]))
            if p > 0:
                pid = p
        xres.XResClientIdsDestroy(n, vals)
        return pid
    except Exception:
        return 0
    finally:
        x11.XCloseDisplay(dpy)


def request_close(wid: int) -> bool:
    """Ask a window to close the way a WM would (WM_DELETE_WINDOW), so the app can still ask about
    unsaved changes. False when the window doesn't take part in that protocol."""
    if "WM_DELETE_WINDOW" not in _prop(wid, "WM_PROTOCOLS"):
        return False
    from Xlib import X, display as xdisplay, protocol  # pure Python: a dead server can't exit us
    d = xdisplay.Display(_display or os.environ.get("DISPLAY"))
    try:
        w = d.create_resource_object("window", wid)
        ev = protocol.event.ClientMessage(window=w, client_type=d.intern_atom("WM_PROTOCOLS"),
                                          data=(32, [d.intern_atom("WM_DELETE_WINDOW"), X.CurrentTime, 0, 0, 0]))
        w.send_event(ev, event_mask=X.NoEventMask)
        d.flush()
    finally:
        d.close()
    return True


def _prop(wid: int, name: str) -> str:
    try:
        return run("xprop", "-id", str(wid), name, timeout=5)
    except Exception:
        return ""


def _list_windows_plain() -> list[Win]:
    """Viewable top-level windows straight from the X server (no WM), in stacking order bottom->top."""
    def q(d):
        wins = []
        for wid, v, geom, a in _xscan(d, [c.id for c in d.screen().root.query_tree().children], attrs=True):
            if a.map_state != X.IsViewable or a.override_redirect:
                continue
            pid = _card(v["_NET_WM_PID"])
            w = Win(wid, 0, pid if pid else xres_pid(wid), _wm_class(v["WM_CLASS"]) or "",
                    _title(v["_NET_WM_NAME"], v["WM_NAME"]) or "")
            if geom:
                w.x, w.y, w.w, w.h = geom
            if w.w > 1 and w.h > 1:
                wins.append(w)
        return wins
    try:
        return _x(q)
    except _NoXlib:
        pass
    wins = []
    out = run("xwininfo", "-root", "-children")
    for m in re.finditer(r"^\s+(0x[0-9a-f]+) (?:\"(.*?)\"|\(has no name\))", out, re.M):
        wid = int(m.group(1), 16)
        try:
            info = run("xwininfo", "-id", str(wid), timeout=5)
        except Exception:
            continue
        if "IsViewable" not in info or "Override Redirect State: yes" in info:
            continue
        pm = re.search(r"= (\d+)", _prop(wid, "_NET_WM_PID"))
        cm = re.findall(r'"([^"]*)"', _prop(wid, "WM_CLASS"))
        w = Win(wid, 0, int(pm.group(1)) if pm else xres_pid(wid), ".".join(cm), m.group(2) or "")
        try:
            w.x, w.y, w.w, w.h = geometry(wid)
        except Exception:
            pass
        if w.w > 1 and w.h > 1:
            wins.append(w)
    return wins


def _xlist_windows(d) -> list[Win]:
    """wmctrl -lpx's view: _NET_CLIENT_LIST with each window's desktop, pid, class and title."""
    root = _xroot(d)
    ids = _xget(d, root, "_NET_CLIENT_LIST")
    if ids is None:
        ids = _xget(d, root, "_WIN_CLIENT_LIST")
    if ids is None:
        raise RuntimeError("wmctrl failed: Cannot get client list properties.")
    skip = {d.get_atom("_NET_WM_WINDOW_TYPE_DESKTOP"), d.get_atom("_NET_WM_WINDOW_TYPE_DOCK")}
    wins = []
    for wid, v, geom, _ in _xscan(d, list(ids)):
        desk = _card(v["_NET_WM_DESKTOP"])
        if desk is None:
            desk = _card(v["_WIN_WORKSPACE"]) or 0
        if desk == -1 and skip & set(v["_NET_WM_WINDOW_TYPE"] or ()):
            continue
        pid, t = _card(v["_NET_WM_PID"]), _title(v["_NET_WM_NAME"], v["WM_NAME"])
        w = Win(wid, desk, pid if pid else xres_pid(wid), _wm_class(v["WM_CLASS"]) or "N/A", "N/A" if t is None else t)
        if geom:
            w.x, w.y, w.w, w.h = geom
        wins.append(w)
    return wins


def list_windows() -> list[Win]:
    if not has_wm():
        return _list_windows_plain()
    try:
        return _x(_xlist_windows)
    except _NoXlib:
        pass
    wins = []
    # WM_CLASS may contain spaces, so anchor on the client-machine column (hostname or N/A).
    host = re.escape(socket.gethostname())
    pat = re.compile(rf"^(0x[0-9a-f]+)\s+(-?\d+)\s+(\d+)\s+(.*?)\s+(?:{host}|N/A)(?: (.*))?$")
    for line in run("wmctrl", "-lpx").splitlines():
        m = pat.match(line)
        if not m:
            continue
        wid, desk, pid, wm_class, title = m.groups()
        w = Win(int(wid, 16), int(desk), int(pid) or xres_pid(int(wid, 16)), wm_class, title or "")
        if w.desktop == -1 and _is_desktop_or_dock(w.id):
            continue
        try:
            w.x, w.y, w.w, w.h = geometry(w.id)
        except Exception:
            pass
        wins.append(w)
    return wins


def resolve_window(target: str | None) -> Win:
    """None/'' -> active window; '0x..'/digits -> id; otherwise substring of title or app class."""
    wins = list_windows()
    if not target:
        aid = active_window_id()
        for w in wins:
            if w.id == aid:
                return w
        if aid:
            # Active window not managed by wmctrl (e.g. a popup); synthesize one.
            x, y, ww, hh = geometry(aid)
            return Win(aid, 0, 0, "", window_name(aid), x, y, ww, hh)
        raise RuntimeError("no active window")
    t = target.strip()
    if t.lower().startswith("pid:"):  # a process we (or anyone) started: its window or its children's
        pids = descendants(int(t[4:]))
        hits = [w for w in wins if w.pid in pids]
        if not hits:
            raise RuntimeError(f"no window belongs to {t} (or its child processes) yet")
        aid = active_window_id()
        return next((w for w in hits if w.id == aid), hits[-1])
    if re.fullmatch(r"0x[0-9a-fA-F]+|\d+", t):
        n = int(t, 16) if t.lower().startswith("0x") else int(t)
        for w in wins:
            if w.id == n:
                return w
    tl = t.lower()
    for key in (lambda w: w.title.lower() == tl, lambda w: tl in w.title.lower(), lambda w: tl in w.wm_class.lower()):
        hits = [w for w in wins if key(w)]
        if hits:
            aid = active_window_id()
            return next((w for w in hits if w.id == aid), hits[0])
    raise RuntimeError(f"no window matches {target!r}; call windows() to list them")


def transients_of(wid: int) -> list[tuple[int, int, int, int]]:
    """Geometries of mapped windows whose WM_TRANSIENT_FOR is wid (its dialogs)."""
    out = []
    try:
        ids = run("xdotool", "search", "--onlyvisible", "--pid", str(_pid_of(wid)), "--name", ".*").split()
    except Exception:
        return out
    for i in ids:
        try:
            t = run("xprop", "-id", i, "WM_TRANSIENT_FOR")
        except Exception:
            continue
        m = re.search(r"window id # (0x[0-9a-f]+)", t)
        if m and int(m.group(1), 16) == wid:
            try:
                out.append(geometry(int(i)))
            except Exception:
                pass
    return out


def popup_rects(win: Win) -> list[tuple[int, int, int, int]]:
    """Screen boxes of the mapped override-redirect windows of win's process: open menus, dropdowns
    and panels (extension popups) drawn outside the window itself. [] without python-xlib."""
    if not win.pid:
        return []

    def q(d):
        out = []
        for wid, v, geom, a in _xscan(d, [c.id for c in d.screen().root.query_tree().children], attrs=True):
            if a.map_state != X.IsViewable or not a.override_redirect or not geom or geom[2] < 8 or geom[3] < 8:
                continue
            if "deskpilot-pin" in (_wm_class(v["WM_CLASS"]) or ""):  # deskpilot's own pins (pins.py)
                continue
            if (_card(v["_NET_WM_PID"]) or xres_pid(wid)) == win.pid:
                out.append(geom)
        return out
    try:
        return _x(q)
    except Exception:
        return []


def window_name(wid: int) -> str:
    """The window's title (xdotool getwindowname, stripped)."""
    try:
        return (_x(lambda d: _xtitle(d, wid)) or "").strip()
    except _NoXlib:
        return run("xdotool", "getwindowname", str(wid)).strip()


def _pid_of(wid: int) -> int:
    """_NET_WM_PID; raises when the window doesn't set it."""
    try:
        pid = _x(lambda d: _card(_xget(d, wid, "_NET_WM_PID")))
    except _NoXlib:
        return int(run("xdotool", "getwindowpid", str(wid)).strip())
    if pid is None:
        raise RuntimeError(f"window 0x{wid:x} has no _NET_WM_PID")
    return pid


# The desktop's monitor layout (xrandr takes ~60 ms and the OSD asks on every action): kept for
# _MON_TTL seconds, and only while the root window keeps its size.
_MON_TTL = 10.0
_mon_cache: tuple[object, float, list] | None = None


def _root_size(d) -> tuple[int, int]:
    g = d.screen().root.get_geometry()  # a round trip: the setup block's size is stale after xrandr
    return g.width, g.height


def monitors() -> list[tuple[str, int, int, int, int]]:
    global _mon_cache
    if _display:  # a sandbox: one screen, xrandr may not be there
        try:
            w, h = _x(_root_size)
        except _NoXlib:
            w, h = (int(v) for v in run("xdotool", "getdisplaygeometry").split())
        return [("sandbox", 0, 0, w, h)]
    try:
        size = _x(_root_size)
    except Exception:
        size = None
    now = time.monotonic()
    if size is not None and _mon_cache and _mon_cache[0] == size and now - _mon_cache[1] < _MON_TTL:
        return list(_mon_cache[2])
    mons = []
    for line in run("xrandr", "--listmonitors").splitlines()[1:]:
        m = re.search(r"(\d+)/\d+x(\d+)/\d+\+(-?\d+)\+(-?\d+)\s+(\S+)", line)
        if m:
            w, h, x, y, name = m.groups()
            mons.append((name, int(x), int(y), int(w), int(h)))
    _mon_cache = (size, now, list(mons)) if mons and size is not None else None
    return mons


def descendants(pid: int) -> set[int]:
    """pid and every process below it (a shell command's real app is usually a child)."""
    kids: dict[int, list[int]] = {}
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            with open(f"/proc/{d}/stat") as f:
                ppid = int(f.read().rsplit(")", 1)[1].split()[1])
        except (OSError, IndexError, ValueError):
            continue
        kids.setdefault(ppid, []).append(int(d))
    out, todo = set(), [pid]
    while todo:
        p = todo.pop()
        if p not in out:
            out.add(p)
            todo += kids.get(p, [])
    return out


# Pause after a focus change before input is sent, so the app has handled its focus-in.
FOCUS_SETTLE = 0.03


def focus_window(w: Win) -> None:
    """Activate w (switching workspace if needed) and verify it really got focus; raise otherwise."""
    if active_window_id() == w.id:
        return
    if not has_wm():  # no WM to ask: raise it and set the X input focus ourselves
        def q(d):  # what xdotool windowraise + windowfocus --sync do, without two spawns
            win, err = d.create_resource_object("window", w.id), _xerror.CatchError()
            win.configure(stack_mode=X.Above, onerror=err)
            win.set_input_focus(X.RevertToParent, X.CurrentTime, onerror=err)
            d.sync()
            if err.get_error():
                raise RuntimeError(f"could not focus {w.hex}: {err.get_error()}")
        try:
            _x(q)
        except _NoXlib:
            run("xdotool", "windowraise", str(w.id))
            run("xdotool", "windowfocus", "--sync", str(w.id))
        if active_window_id() != w.id:
            raise RuntimeError(f"could not focus {w.hex} ({w.title!r}); input not sent")
        time.sleep(FOCUS_SETTLE)
        return
    for attempt in range(3):
        if attempt == 0:
            run("wmctrl", "-i", "-a", w.hex)
        else:
            run("xdotool", "windowactivate", str(w.id))
        for _ in range(50):
            time.sleep(0.01)
            if active_window_id() == w.id:
                time.sleep(FOCUS_SETTLE)  # let the app process the focus-in before input arrives
                return
    raise RuntimeError(f"could not focus {w.hex} ({w.title!r}); input not sent")


def window_at(x: int, y: int) -> Win | None:
    """Topmost managed window containing screen point (x, y) on the current workspace."""
    if not has_wm():
        for w in reversed(_list_windows_plain()):  # top of stack first
            if w.x <= x < w.x + w.w and w.y <= y < w.y + w.h:
                return w
        return None
    try:
        def q(d):
            st, cd = (_xprop_req(d, _xroot(d), n) for n in ("_NET_CLIENT_LIST_STACKING", "_NET_CURRENT_DESKTOP"))
            return list(_xval(st)), _card(_xval(cd))
        order, cur = _x(q)
        if cur is None:
            return None
    except _NoXlib:
        try:
            stack = run("xprop", "-root", "_NET_CLIENT_LIST_STACKING").split("#", 1)[1]
            order = [int(t.strip(), 16) for t in stack.split(",") if t.strip()]
            cur = int(run("xdotool", "get_desktop").strip())
        except Exception:
            return None
    except Exception:
        return None
    wins = {w.id: w for w in list_windows()}
    for wid in reversed(order):  # top of stack first
        w = wins.get(wid)
        if w and w.desktop in (cur, -1) and w.x <= x < w.x + w.w and w.y <= y < w.y + w.h:
            return w
    return None


def _ancestors(pid: int) -> set[int]:
    pids = set()
    while pid > 1:
        pids.add(pid)
        try:
            with open(f"/proc/{pid}/stat") as f:
                pid = int(f.read().rsplit(")", 1)[1].split()[1])
        except OSError:
            break
    return pids


_tmux_clients: tuple[float, list[int]] = (-1e9, [])  # (when asked, client pids): tmux is ~20 ms


def _own_pids() -> set[int]:
    """Pids whose windows show this Claude session: our ancestors, plus (under tmux) the ancestors of
    every tmux client attached to our session, since the tmux server is not a child of the terminal."""
    global _tmux_clients
    pids = _ancestors(os.getpid())
    if os.environ.get("TMUX"):
        if time.monotonic() - _tmux_clients[0] > 2:  # clients come and go: ask again every 2 s
            try:
                sess = run("tmux", "display", "-p", "#{session_name}").strip()
                _tmux_clients = (time.monotonic(),
                                 [int(p) for p in run("tmux", "list-clients", "-t", sess, "-F", "#{client_pid}").split()])
            except Exception:
                _tmux_clients = (-1e9, [])
        for p in _tmux_clients[1]:
            pids |= _ancestors(p)
    return pids


def is_own_terminal(wid: int | None) -> bool:
    """True if wid belongs to the terminal hosting this Claude session (typing there = typing to Claude)."""
    if _display:  # a sandbox display can't hold our terminal
        return False
    if wid is None:
        return True  # can't tell what has focus: don't type blind
    try:
        pid = _pid_of(wid)
    except Exception:
        pid = xres_pid(wid)
    if not pid:
        return True  # unknown owner: fail closed rather than maybe type into Claude
    return pid in _own_pids()


# ---------------------------------------------------------------- input

_KEY_ALIASES = {
    "enter": "Return", "return": "Return", "esc": "Escape", "escape": "Escape", "tab": "Tab",
    "backspace": "BackSpace", "bksp": "BackSpace", "del": "Delete", "delete": "Delete", "ins": "Insert",
    "insert": "Insert", "space": "space", "up": "Up", "down": "Down", "left": "Left", "right": "Right",
    "pageup": "Prior", "pgup": "Prior", "pagedown": "Next", "pgdn": "Next", "home": "Home", "end": "End",
    "win": "super", "meta": "super", "cmd": "super", "super": "super", "ctrl": "ctrl", "control": "ctrl",
    "alt": "alt", "shift": "shift", "menu": "Menu", "printscreen": "Print",
}


def normalize_keys(keys: str) -> list[str]:
    """'ctrl+L enter' -> ['ctrl+l', 'Return'] in xdotool keysym syntax."""
    combos = []
    for combo in keys.split():
        parts = combo.split("+")
        out = []
        for p in parts:
            pl = p.lower()
            if pl in _KEY_ALIASES:
                out.append(_KEY_ALIASES[pl])
            elif re.fullmatch(r"f\d{1,2}", pl):
                out.append(pl.upper())
            elif len(p) == 1 and len(parts) > 1:
                out.append(p.lower())  # ctrl+L should be ctrl+l, not ctrl+shift+l
            else:
                out.append(p)
        combos.append("+".join(out))
    return combos


# How long a key or button stays down. Apps that poll input once per frame (games, raylib/GLFW/SDL,
# canvas UIs) never see a press and release that land within one frame, as plain `xdotool click`
# and `xdotool key` do; 60 ms spans several frames even at 30 fps.
HOLD_MS = 60


# Keys and plain ASCII text go as XTEST events over the persistent connection (~0.1 ms) instead of
# an xdotool process (~50 ms to start). Only what XTEST sends exactly as xdotool would: keysyms on
# level 1 or 2 (shift) of some keycode in the first group. Anything else goes to xdotool as before.
_XTEST_NAMES = {"ctrl": "Control_L", "control": "Control_L", "alt": "Alt_L", "shift": "Shift_L",
                "super": "Super_L", "meta": "Meta_L"}  # xdotool's own aliases


def _keysym(name: str) -> int:
    """Keysym of an xdotool key name; 0 when unknown. python-xlib spells XF86AudioPlay XF86_AudioPlay."""
    name = _XTEST_NAMES.get(name, name)
    sym = XK.string_to_keysym(name)
    if not sym and name.startswith("XF86"):
        sym = XK.string_to_keysym("XF86_" + name[4:])
    return sym


def _xtest_ok(d, lock_ok: bool) -> bool:
    """XTEST there, keyboard in its first group (else level-1/2 keycodes give the other layout's
    symbols), and Caps Lock off unless lock_ok (xdotool --clearmodifiers would switch it off)."""
    if not d.has_extension("XTEST"):
        return False
    mask = d.screen().root.query_pointer().mask
    return not (mask >> 13) & 3 and (lock_ok or not mask & X.LockMask)


def _xcodes(d, syms) -> list[int] | None:
    """Keycodes to press, in order, to get keysyms syms held together (shift added before a
    keysym on level 2); None if one isn't on level 1/2 of any keycode."""
    shift = d.keysym_to_keycode(XK.XK_Shift_L)
    codes: list[int] = []
    for sym in syms:
        hit = next(((c, i) for c, i in d.keysym_to_keycodes(sym) if i in (0, 1)), None) if sym else None
        if hit is None or (hit[1] and not shift):
            return None
        for c in ([shift] if hit[1] else []) + [hit[0]]:
            if c not in codes:
                codes.append(c)
    return codes


def _gate() -> None:
    """Before every press, click, motion and typed piece (never a release): a user takeover (a mouse
    shake, keylock.py) cancels the running call, so it sends nothing more (raises StoppedByUser)."""
    from . import keylock
    keylock.check()


def _xpress(codes: list[int], hold: float) -> None:
    """Press codes in order, hold, release in reverse; released whatever happens. A hold is
    reported to the keyguard, so a SIGKILL during it can't leave the key down."""
    _gate()
    down: list[int] = []
    guarded: list[int] = []
    disp = _display

    def press(d):
        if hold > 0:
            keys = d.query_keymap()  # keys already down aren't ours to release
            guarded[:] = [c for c in codes if not keys[c // 8] >> (c % 8) & 1]
            _guard_note("d", disp, guarded)
        for c in codes:
            down.append(c)
            d.xtest_fake_input(X.KeyPress, c)
        d.sync()

    def release(d):
        for c in reversed(down):
            d.xtest_fake_input(X.KeyRelease, c)
        d.sync()
    try:
        _x(press)
        if hold > 0:
            time.sleep(hold)
    finally:
        if down:
            _x(release)
            _guard_note("u", disp, guarded)


def key(keys: str, repeat: int = 1, hold_ms: int = HOLD_MS) -> None:
    combos = normalize_keys(keys)
    try:  # with hold_ms <= 0 xdotool ran with --clearmodifiers: Caps Lock on then = its path
        plan = _x(lambda d: [_xcodes(d, [_keysym(p) for p in c.split("+")])
                             for c in combos] if _xtest_ok(d, lock_ok=hold_ms > 0) else None)
    except _NoXlib:
        plan = None
    for r in range(max(1, repeat)):
        for i, c in enumerate(combos):
            if r or i:
                time.sleep(0.01)
            _gate()
            if plan and plan[i]:
                _xpress(plan[i], hold_ms / 1000)
            elif hold_ms <= 0:
                run("xdotool", "key", "--clearmodifiers", c)
            else:
                # Down, hold, up in ONE xdotool process, without --clearmodifiers: on keyup it would
                # "restore" the modifier our own keydown pressed, leaving e.g. Ctrl stuck down.
                try:
                    run("xdotool", "keydown", c, "sleep", f"{hold_ms / 1000:.3f}", "keyup", c)
                except Exception:
                    try:
                        run("xdotool", "keyup", c)  # never leave a key held
                    except Exception:
                        pass  # display gone: keep the original error
                    raise


# ---------------------------------------------------------------- held keys (game mode)

# combo -> (display it was pressed on, its XTEST keycodes). Keycodes are
# reference-counted per display, so shift+a and shift+b held together share one Shift press.
_held: dict[str, tuple[str | None, list[int]]] = {}
_held_codes: dict[tuple[str | None, int], int] = {}
_held_lock = threading.RLock()

# The X server keeps an XTEST key down after its client is gone, so a SIGKILLed server would leave
# it held: keyguard.py, a child started on the first key_down, releases what we report still held
# once our end of its pipe closes (which the kernel does on any death). Own session: a signal to
# our process group doesn't take it down with us.
_guard: subprocess.Popen | None = None
_guarded: dict[tuple[str, int, str], None] = {}  # (op of the press, code, display) held, in press order
_guard_lock = threading.Lock()


def _guard_note(op: str, disp: str | None, codes: list[int]) -> None:
    """Tell the keyguard about keycodes pressed ("d") or released ("u"), or mouse buttons ("bd",
    "bu"); best effort, never raises."""
    if codes:
        with _guard_lock:
            _guard_send(op, _xname_of(disp), codes)


def _guard_send(op: str, name: str, codes: list[int]) -> None:
    global _guard
    down = op[:-1] + "d"
    for k in codes:
        if op == down:
            _guarded[(down, k, name)] = None
        else:
            _guarded.pop((down, k, name), None)
    try:
        if _guard is None or _guard.poll() is not None:
            if op != down and _guard is None:
                return
            _guard = subprocess.Popen(
                [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "keyguard.py"),
                 str(os.getpid())], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
            lines = [f"{o} {k} {n}" for o, k, n in _guarded]  # a fresh guard learns everything held
        else:
            lines = [f"{op} {k} {name}" for k in codes]
        if lines:
            _guard.stdin.write(("\n".join(lines) + "\n").encode())
            _guard.stdin.flush()
    except Exception:
        _guard = None  # restarted with the full state on the next press


def _one_combo(combo: str) -> str:
    combos = normalize_keys(combo)
    if len(combos) != 1:
        raise ValueError(f"one key combo expected, got {combo!r}")
    return combos[0]


def key_down(combo: str) -> None:
    """Press combo (e.g. "Right", "shift+a") and keep it down until key_up/release_all, via XTEST,
    reported to the keyguard. Pressing a held combo again does nothing. Refused (RuntimeError) for a
    key XTEST can't press as is: not on level 1/2 of the keymap's first layout, or no python-xlib.
    (xdotool would hold it on a keycode it remaps for the moment and restores on exit, so nothing
    could reliably release it later.)"""
    c = _one_combo(combo)
    _gate()
    with _held_lock:
        if c in _held:
            return
        disp = _display
        try:
            codes = _x(lambda d: _xcodes(d, [_keysym(p) for p in c.split("+")])
                       if _xtest_ok(d, lock_ok=True) else None)
        except _NoXlib:
            raise RuntimeError("key_down needs python-xlib and the XTEST extension") from None
        if codes is None:
            raise RuntimeError(f"can't hold {c!r}: not a key name on this keyboard map's first two levels "
                               "(or the keyboard is in a second layout); use key() for a press")
        _held[c] = (disp, codes)  # before pressing: if that fails halfway, release_all still tries
        new = [k for k in codes if not _held_codes.get((disp, k))]
        for k in codes:
            _held_codes[(disp, k)] = _held_codes.get((disp, k), 0) + 1

        def press(d):
            keys = d.query_keymap()
            # Guard only what we press now; a key already down is the user's (or someone else's).
            _guard_note("d", disp, [k for k in new if not keys[k // 8] >> (k % 8) & 1])
            for k in new:
                d.xtest_fake_input(X.KeyPress, k)
            d.sync()
        _x(press)


def key_up(combo: str) -> None:
    """Release a combo held by key_down (keys another held combo shares stay down)."""
    c = _one_combo(combo)
    with _held_lock:
        _release_held(c)


def _release_held(c: str) -> None:
    entry = _held.pop(c, None)
    if entry is None:
        return
    disp, codes = entry
    up = []
    for k in codes:
        n = _held_codes.get((disp, k), 0) - 1
        if n > 0:
            _held_codes[(disp, k)] = n
        else:
            _held_codes.pop((disp, k), None)
            up.append(k)

    def release(d):
        for k in reversed(up):
            d.xtest_fake_input(X.KeyRelease, k)
        d.sync()
    _x(release, disp)
    _guard_note("u", disp, up)


def held_keys() -> list[str]:
    """Combos deskpilot holds down now, oldest first."""
    with _held_lock:
        return list(_held)


def release_all() -> None:
    """Release everything key_down holds. Never raises (also runs at exit)."""
    locked = _held_lock.acquire(timeout=6)  # a loop thread stuck on a frozen server: go on anyway
    try:
        for c in reversed(list(_held)):
            try:
                _release_held(c)
            except Exception:
                pass
        _held.clear()
        _held_codes.clear()
    except Exception:
        pass
    finally:
        if locked:
            _held_lock.release()


atexit.register(release_all)


# Per-keystroke delay of xdotool type, in ms. A character the keymap lacks (é, —, ✓ on a US map)
# is typed by remapping a spare keycode first; with less than ~6 ms the app may read the key before
# it sees the new mapping and drop it. Keymap characters go via XTEST, TYPE_GAP_S apart.
TYPE_DELAY_MS, TYPE_DELAY_MS_NON_ASCII = 2, 6
TYPE_GAP_S = 0.001


def _xdotool_type(piece: str, delay: int) -> None:
    for i in range(0, len(piece), 200):  # chunk to avoid dropped characters on long strings
        _gate()
        run("xdotool", "type", "--clearmodifiers", "--delay", str(delay), "--", piece[i:i + 200], timeout=120)


def type_text(text: str) -> None:
    lines = text.split("\n")
    chars = {ch for ch in text if "\x20" <= ch <= "\x7e" or ch == "\t"}

    def plan(d):
        if not _xtest_ok(d, lock_ok=False):
            return {}
        out = {ch: _xcodes(d, [XK.XK_Tab if ch == "\t" else ord(ch)]) for ch in chars}
        out["\n"] = _xcodes(d, [XK.XK_Return])
        return {ch: c for ch, c in out.items() if c}
    try:
        codes = _x(plan)
    except _NoXlib:
        codes = {}

    def xtest(piece):
        for n, ch in enumerate(piece):
            if n:
                time.sleep(TYPE_GAP_S)
            _xpress(codes[ch], 0)

    # xdotool's own newline handling is unreliable, so press Return between lines explicitly.
    for n, line in enumerate(lines):
        _gate()
        if n:
            if "\n" in codes:
                xtest("\n")
            else:
                run("xdotool", "key", "--clearmodifiers", "Return")
        # Alternating pieces: odd ones are ASCII runs long enough to repay their own xdotool call (~5 ms).
        for k, piece in enumerate(re.split(r"([\t\x20-\x7e]{8,})", line)):
            if piece and all(ch in codes for ch in piece):
                xtest(piece)
            elif k % 2:
                _xdotool_type(piece, TYPE_DELAY_MS)
            else:  # non-ASCII, or short ASCII between it: exactly as before
                _xdotool_type(piece, TYPE_DELAY_MS_NON_ASCII)


_BUTTONS = {"left": "1", "middle": "2", "right": "3"}


def click(x: int, y: int, button: str = "left", count: int = 1, hold_ms: int = HOLD_MS) -> None:
    move(x, y)
    b = _BUTTONS.get(button, button)
    if hold_ms <= 0:
        run("xdotool", "click", "--repeat", str(max(1, count)), "--delay", "80", b)
        return
    # Hold capped at 80 ms and presses 60 ms apart for a double-click: inside even a short
    # double-click interval.
    hold = (min(hold_ms, 80) if count > 1 else hold_ms) / 1000
    if b.isdigit() and _xbutton(int(b), True) is not None:  # pressed the first time already
        for i in range(max(1, count)):
            if i:
                time.sleep(0.06)
                _xbutton(int(b), True)
            try:
                time.sleep(hold)
            finally:
                _xbutton(int(b), False)
        return
    chain: list[str] = []
    for i in range(max(1, count)):
        chain += (["sleep", "0.06"] if i else []) + ["mousedown", b, "sleep", f"{hold:.3f}", "mouseup", b]
    _gate()
    try:
        run("xdotool", *chain)
    except Exception:
        try:
            run("xdotool", "mouseup", b)  # never leave a button held
        except Exception:
            pass  # display gone: keep the original error
        raise


def move(x: int, y: int) -> None:
    """Move pointer to root coordinates (x, y) via XTEST/warp_pointer (~0.2 ms), else xdotool."""
    _gate()
    ix, iy = int(x), int(y)

    def q(d):
        if d.has_extension("XTEST"):
            d.xtest_fake_input(X.MotionNotify, x=ix, y=iy)
        else:
            d.screen().root.warp_pointer(ix, iy)
        d.sync()
    try:
        _x(q)
        return
    except _NoXlib:
        pass
    # Not --sync: it waits for a motion event, which never comes if the pointer is already there.
    run("xdotool", "mousemove", str(ix), str(iy))
    time.sleep(0.02)


def scroll(direction: str, amount: int = 3, x: int | None = None, y: int | None = None) -> None:
    btn = {"up": "4", "down": "5", "left": "6", "right": "7"}[direction]
    if x is not None and y is not None:
        move(x, y)
    _gate()
    n = max(1, amount)
    if _xbutton(int(btn), True) is not None:
        _xbutton(int(btn), False)
        for _ in range(n - 1):
            time.sleep(0.02)
            _xbutton(int(btn), True)
            _xbutton(int(btn), False)
        return
    run("xdotool", "click", "--repeat", str(n), "--delay", "30", btn)


def _xbutton(b: int, down: bool) -> bool | None:
    """XTEST press or release of mouse button b; a press is reported to the keyguard unless the
    button was already down (then it isn't ours to release). None when XTEST can't be used."""
    if down:
        _gate()  # each press of a click, a double-click, a scroll notch
    disp = _display

    def q(d):
        if not d.has_extension("XTEST"):
            return None
        if down:
            if 1 <= b <= 5 and not d.screen().root.query_pointer().mask & (X.Button1Mask << (b - 1)):
                _guard_note("bd", disp, [b])
            d.xtest_fake_input(X.ButtonPress, b)
        else:
            d.xtest_fake_input(X.ButtonRelease, b)
        d.sync()
        return True
    try:
        ok = _x(q)
    except _NoXlib:
        return None
    if not down:
        _guard_note("bu", disp, [b])
    return ok


def drag(x1: int, y1: int, x2: int, y2: int, button: str = "left") -> None:
    b = _BUTTONS.get(button, button)
    move(x1, y1)
    xt = b.isdigit() and _xbutton(int(b), True) is not None
    if not xt:
        run("xdotool", "mousedown", b)
    try:
        for i in range(1, 11):  # intermediate motion so apps register a drag
            move(x1 + (x2 - x1) * i // 10, y1 + (y2 - y1) * i // 10)
            time.sleep(0.015)
    finally:
        if xt:
            _xbutton(int(b), False)
        else:
            run("xdotool", "mouseup", b)


def mouse_location() -> tuple[int, int]:
    try:
        def q(d):
            p = d.screen().root.query_pointer()
            return int(p.root_x), int(p.root_y)
        return _x(q)
    except _NoXlib:
        pass
    out = run("xdotool", "getmouselocation", "--shell")
    vals = dict(l.split("=", 1) for l in out.split())
    return int(vals["X"]), int(vals["Y"])


def clipboard_get() -> str:
    try:
        return run("xclip", "-selection", "clipboard", "-o", timeout=5)
    except RuntimeError:
        return ""


# The CLIPBOARD owner deskpilot started last: [(xclip Popen, its log, display)]. With -verbose xclip
# stays in the foreground (own session: it outlives us, as the forking default did), serves the text
# until another client takes the clipboard, then exits, and logs "request number N" once N-1 data
# transfers are done (TARGETS queries don't count): clipboard_reads() tells whether an app really
# read the text. A ctrl+v that an extension swallows (Tridactyl's <C-v>) reads nothing.
_clip: list = []


def _clip_log(path: str) -> str:
    try:
        with open(path, errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def clipboard_set(text: str, timeout: float = 5) -> None:
    """Own the clipboard with text; returns once xclip serves it."""
    import tempfile
    from . import procs  # procs imports xutil
    procs.private_dir(procs.LOG_DIR)
    fd, log = tempfile.mkstemp(prefix="clip-", suffix=".log", dir=procs.LOG_DIR)
    with os.fdopen(fd, "w") as f:
        p = subprocess.Popen(["xclip", "-selection", "clipboard", "-i", "-verbose"], stdin=subprocess.PIPE,
                             stdout=f, stderr=f, env=env(), start_new_session=True)
    try:
        p.stdin.write(text.encode())
        p.stdin.close()
        deadline = time.monotonic() + timeout
        while "request number 1" not in _clip_log(log):  # printed after it took the selection
            if p.poll() is not None:
                raise RuntimeError(f"xclip failed: {_clip_log(log).strip()[-200:] or p.returncode}")
            if time.monotonic() > deadline:
                raise RuntimeError(f"xclip did not take the clipboard within {timeout:g}s")
            time.sleep(0.005)
    except BaseException:
        try:
            p.stdin.close()  # a failed write left it open
        except OSError:
            pass
        if p.poll() is None:
            p.kill()
        p.wait()
        os.unlink(log)
        raise
    old, _clip[:] = _clip[:], [(p, log, _display)]
    for op, olog, _ in old:
        op.poll()  # reaped once it has lost the selection (to the new owner, just now)
        try:
            os.unlink(olog)
        except OSError:
            pass


@atexit.register
def _clip_unlink() -> None:
    """Only we read the log: gone with us (xclip keeps serving, writing to the unlinked file)."""
    for _, log, _ in _clip:
        try:
            os.unlink(log)
        except OSError:
            pass


def clipboard_reads() -> int | None:
    """Data transfers (pastes, read-backs) served from the last clipboard_set's text; None when
    unknown: nothing set on this display yet, or another client owns the clipboard now."""
    if not _clip or _clip[0][2] != _display or _clip[0][0].poll() is not None:
        return None
    n = re.findall(r"request number (\d+)", _clip_log(_clip[0][1]))
    return int(n[-1]) - 1 if n else 0
