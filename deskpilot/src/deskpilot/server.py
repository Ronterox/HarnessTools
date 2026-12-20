"""deskpilot MCP server: drive the whole Linux/X11 desktop with text-first, token-cheap tools."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import threading
import time

import contextlib
import functools

from mcp.server.mcpserver import Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from PIL import ImageChops

from . import a11y, osd, procs, react, vision, xutil

INSTRUCTIONS = """Control any app on this Linux (X11/GNOME) desktop. Cheapest first:
1. ui(window) -> accessibility tree as text with refs like [e12]; then act(ref, 'click'|'set_text'|...).
   Works for GTK/GNOME apps, Firefox, Qt (with a11y), LibreOffice. Use query= to search instead of dumping.
2. read_screen(window, find=) -> OCR text lines with screen coords; then input('click', x=, y=).
3. screenshot(window|region, grid=100) -> downscaled JPEG (~300-800 tokens). Use only when layout/visuals matter.
Coordinates are absolute screen pixels (input/sequence take coords='window' for window-relative).
Windows are targeted by id (0x...), 'pid:N' (a launched process), or title/app substring; omitted = active.
input() is raw keyboard/mouse (presses are held 60 ms so per-frame-polling apps see them);
input(click, find='text') clicks OCR'd text. sequence() runs timed steps + snapshots in one call;
wait() blocks until a window/text appears or goes, a title matches, or the window stops changing.
Prefer until= waits to fixed ms waits: after Enter in a browser, wait until="title" (text=) or
until="stable"; key/type already wait for focus. Testing your own GUI app? Launch it with
window(launch, display='sandbox'): a private X display, nothing touches the user's desktop.
FAST PATH: run(window, code) runs a Python script ONCE with api.frame()/ocr()/keys()/click()/wait_until()
/diff(): do a whole exploration in one call (press each key, diff frames, print what changed as text).
Prefer printed text to images (api.show() only if you must see it). What just moved: clip(window)
= the last 2 s as one strip + text (image=False: text only; after=True: the next seconds; save code
you resend with save_as= and fix it with patch=). Anything real-time: play(window,
policy="def step(ctx): ...", save_as="name") runs your code every frame; fix it with play(policy_name=
"name", policy_patch=[{"old": ..., "new": ...}]) instead of resending it. Simple reflexes on sprites
taught with track(learn, window, name=, region=|color=): play(rules=[{"if": "enemy.dx < 120", "tap": "space"}])
(.dx/.dy are relative to the kind named 'player', or pass ref=). Results end with '· t+N s' since start."""

mcp = MCPServer("deskpilot", instructions=INSTRUCTIONS, log_level="WARNING")


# Tool calls can arrive concurrently (each runs in a worker thread). There's one pointer, one focus
# and one current display, and a call that sends input checks them before acting (focus, own
# terminal), so those calls run one at a time (_CALL_LOCK): nothing can switch the display or focus
# between a call's check and its action. Look-only calls (screenshot, read_screen, windows, ui, wait,
# track look, a run() while play() runs) take no lock: X access is thread-safe below (xutil's lock,
# PIL's and the grabber's own connections), so you can watch your own play(). While play() or run()
# holds the lock, input calls fail at once instead of queueing behind it.
_CALL_LOCK = threading.RLock()
_BUSY: dict = {}                  # the play()/run() holding _CALL_LOCK: tool, window, ends, thread
_A11Y_LOCK = threading.RLock()    # ui() and act(): one AT-SPI user at a time
_TRACK_LOCK = threading.Lock()    # a Tracker keeps state between detect() calls: one caller at a time


def _busy_msg() -> str | None:
    b = dict(_BUSY)
    if not b or b.get("thread") == threading.get_ident():
        return None
    return f"{b['tool']}() is running on {b['window']}; it ends at t+{max(0.0, b['ends'] - time.monotonic()):.0f}s"


def _try_control() -> bool:
    """Take _CALL_LOCK (waiting for short input calls); False at once while play()/run() runs."""
    while True:
        if _busy_msg():
            return False
        if _CALL_LOCK.acquire(timeout=0.05):
            if _busy_msg():  # a session started while we waited
                _CALL_LOCK.release()
                return False
            return True


@contextlib.contextmanager
def _control():
    """Serialize a call that sends input or changes shared state; fail at once during play()/run()."""
    if not _try_control():
        raise ToolError(_busy_msg() or "another call is running")
    try:
        yield
    finally:
        _CALL_LOCK.release()


@contextlib.contextmanager
def _session(name: str, win: xutil.Win, seconds: float):
    """Mark a long call (holding _CALL_LOCK) so other input calls fail at once with when it ends."""
    _BUSY.update(tool=name, window=f"{win.hex} {win.title!r}", ends=time.monotonic() + seconds,
                 thread=threading.get_ident())
    try:
        yield
    finally:
        _BUSY.clear()


_T0: list = []  # when the server's first tool call came (monotonic)


def _clock() -> str:
    """'· t+73 s': time since the first call, on every result (models misjudge how long they played)."""
    if not _T0:
        _T0.append(time.monotonic())
    return f"· t+{time.monotonic() - _T0[0]:.0f} s"


def _stamp(out):
    c = _clock()
    if isinstance(out, str):
        return f"{out}\n{c}"
    if isinstance(out, list):
        for i, part in enumerate(out):
            if isinstance(part, str):
                return out[:i] + [f"{part}\n{c}"] + out[i + 1:]
        return out + [c]
    return out


def _register(fn, locked: bool):
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        _clock()  # the first call starts the clock
        try:
            if locked:
                with _control():
                    return _stamp(fn(*a, **kw))
            return _stamp(fn(*a, **kw))
        except ToolError as e:
            raise ToolError(f"{e} {_clock()}") from e
        except Exception as e:  # surface our own error messages to the model, not a generic one
            raise ToolError(f"{type(e).__name__}: {e} {_clock()}") from e
    return mcp.tool()(wrapper)


def tool(fn):
    """A tool that sends input or changes shared state: serialized, refused while play()/run() runs."""
    return _register(fn, True)


def look_tool(fn):
    """A look-only tool: runs alongside anything, including a play() in progress."""
    return _register(fn, False)


def _detect(tr):
    """tr.detect behind _TRACK_LOCK (a track look or run() may share the Tracker with a play())."""
    def detect(frame, t):
        with _TRACK_LOCK:
            return tr.detect(frame, t)
    return detect


# ---------------------------------------------------------------- motion clips

_RECORDERS: dict = {}   # (display, window id) -> capture.Recorder: the last seconds of that window
_REC_TRACK: dict = {}   # (display, window id) -> a private Tracker copy the recorder detects with
_REC_LOCK = threading.Lock()
REC_FPS, REC_SECONDS, REC_SIDE, REC_IDLE_S = 10, 10, 320, 60


def _watch(win: xutil.Win, *, fps: float = REC_FPS, seconds: float = REC_SECONDS, max_side: int = REC_SIDE,
           restart: bool = False):
    """Keep recording win in the background (started by the first input/play/run/track/clip on it);
    each call on it keeps the recorder alive. Returns the recorder, or None if it can't grab."""
    import copy
    from . import capture
    disp = xutil.current_display()
    key = (disp, win.id)
    with _REC_LOCK:
        rec = _RECORDERS.get(key)
        if rec is not None and rec.alive and not restart:
            rec.touch()
            return rec
        if rec is not None:
            rec.stop()
        try:
            grabber = capture.Grabber((win.x, win.y, win.w, win.h))
        except Exception:
            return None

        def rect():
            if xutil.current_display() != disp:
                raise RuntimeError("display switched")
            return xutil.geometry(win.id)

        def detect(frame, t):  # the recorder's own Tracker copy: play()'s velocities stay its own
            tr = _TRACKERS.get(key)
            if tr is None or not tr.kinds():
                return None
            with _TRACK_LOCK:
                mine = _REC_TRACK.get(key)
                if mine is None or mine[0] is not tr or mine[1] != tuple(tr.kinds()):
                    mine = _REC_TRACK[key] = (tr, tuple(tr.kinds()), copy.deepcopy(tr))
            return mine[2].detect(frame, t)
        rec = _RECORDERS[key] = capture.Recorder(grabber, rect, fps=fps, seconds=seconds, max_side=max_side,
                                                 detect=detect, idle_s=REC_IDLE_S)
        return rec


def _touch(win) -> None:
    rec = _RECORDERS.get((xutil.current_display(), win.id)) if win is not None else None
    if rec is not None:
        rec.touch()


def _pick(frames: list, n: int, t0: float, t1: float) -> list:
    """n frames as evenly spread over [t0, t1] as the buffer allows (no repeats, in time order)."""
    if not frames:
        return []
    n = max(1, min(n, len(frames)))
    want = [t0 + (t1 - t0) * i / max(1, n - 1) for i in range(n)] if n > 1 else [t1]
    used = set()
    for w in want:
        i = min((i for i in range(len(frames)) if i not in used), key=lambda i: abs(frames[i][0] - w), default=None)
        if i is not None:
            used.add(i)
    return [frames[i] for i in sorted(used)]


def motion_text(picked: list, ref_t: float, win_size, label: str = "") -> str:
    """Per frame pair: changed bbox (window px) and fraction; tracked objects' moves first -> last."""
    from . import policy as pol
    lines = [label] if label else []
    for (ta, fa, ka, _), (tb, fb, kb, _) in zip(picked, picked[1:]):
        span = f"{ta - ref_t:+.1f}→{tb - ref_t:+.1f} s"
        if fa.shape != fb.shape:
            lines.append(f"{span}: window resized")
            continue
        d = pol.diff(fa, fb)
        if d["bbox"] is None:
            lines.append(f"{span}: no change")
        else:
            x, y, w, h = (round(v / kb) for v in d["bbox"])
            lines.append(f"{span}: {d['fraction'] * 100:.1f}% changed, box x{x}-{x + w} y{y}-{y + h}")
    objs = [p[3] for p in picked if p[3] is not None]
    if len(objs) >= 2:
        first = {(o.name, o.id): o for o in objs[0]}
        last = {(o.name, o.id): o for o in objs[-1]}
        moves = []
        for k, o in last.items():
            a = first.get(k)
            if a is None:
                moves.append(f"{k[0]}#{k[1]} appeared at {o.x},{o.y}")
            elif (a.x, a.y) != (o.x, o.y):
                moves.append(f"{k[0]}#{k[1]} {a.x},{a.y}→{o.x},{o.y} ({o.x - a.x:+d},{o.y - a.y:+d})")
        moves += [f"{k[0]}#{k[1]} gone (was {a.x},{a.y})" for k, a in first.items() if k not in last]
        lines.append("objects: " + ("; ".join(moves[:20]) if moves else "none moved"))
    return "\n".join(lines)


def _clip_frames(win: xutil.Win, seconds: float, frames: int, since, after: bool):
    """(picked frames, reference time, label) for clip() and api.clip()."""
    rec = _watch(win)
    if rec is None:
        raise RuntimeError(f"can't record {win.hex}")
    seconds = max(0.1, min(float(seconds), rec.seconds if not after else 10.0))
    now = time.monotonic()
    if after:
        time.sleep(seconds + 1.5 / rec.fps)  # the next `seconds`, plus a frame to close the interval
        rec.touch()
        t0, t1, ref = now, now + seconds, now
    else:
        t0 = now - seconds if since is None else _T0[0] + float(since) if _T0 else now - seconds
        t1, ref = now, now
    got = rec.frames(t0 - 0.5 / rec.fps, t1 + 0.5 / rec.fps)
    if not got:
        raise RuntimeError(f"no frames of {win.hex} recorded in that interval yet (recording started "
                           f"{now - rec.started:.1f}s ago; use after=True to record the next seconds)")
    picked = _pick(got, frames, max(t0, got[0][0]), min(t1, got[-1][0]))
    return picked, ref, rec


@look_tool
def clip(window: str, seconds: float = 2, frames: int = 6, max_side: int = 900, since: float | None = None,
         after: bool = False, image: bool = True) -> list:
    """Motion clip: what the window did over the last `seconds` (default 2), as ONE strip of `frames`
    small frames labelled with their time offset (-1.6 s ...) plus a text motion summary (changed box
    and share per frame pair; tracked objects' moves if track() learned kinds). deskpilot records each
    window you drive (input/play/run/track) at ~10 fps for the last 10 s, so this costs no extra call.
    after=True: record the NEXT `seconds` instead (send keys, then clip(after=True) = what moved).
    since=N: from t+N s (the clock on every result) to now. image=False: the text only (cheapest)."""
    win = xutil.resolve_window(window)
    picked, ref, rec = _clip_frames(win, seconds, frames, since, after)
    span = f"{picked[0][0] - ref:+.1f}…{picked[-1][0] - ref:+.1f} s"
    text = motion_text(picked, ref, (win.w, win.h),
                       f"clip of {win.hex} {win.title!r}: {len(picked)} frames {span} (recorder "
                       f"{rec.fps:g} fps, {rec.cpu * 100:.1f}% CPU); window px")
    if not image:
        return [text]
    from PIL import Image as PILImage
    imgs = [PILImage.fromarray(f[:, :, ::-1]) for _, f, _, _ in picked]
    data, note = vision.strip(imgs, [f"{t - ref:+.1f} s" for t, _, _, _ in picked], max_side=max_side)
    return [text + "\n" + note, Image(data=data, format="jpeg")]


@look_tool
def record(window: str, seconds: float = 5, fps: float = 10, max_side: int = 320) -> str:
    """Start (or restart) the background recording clip() reads: the last `seconds` (max 30) of window=
    at `fps` (max 30), frames shrunk to max_side px. Input, play, run and track start one by themselves;
    it stops after 60 s without calls on the window."""
    if not (0 < seconds <= 30 and 0 < fps <= 30 and 32 <= max_side <= 1280):
        raise RuntimeError("seconds 0-30, fps 0-30, max_side 32-1280")
    win = xutil.resolve_window(window)
    rec = _watch(win, fps=fps, seconds=seconds, max_side=max_side, restart=True)
    if rec is None:
        raise RuntimeError(f"can't grab {win.hex}")
    return f"recording {win.hex} {win.title!r} at {fps:g} fps, keeping the last {seconds:g} s"


def _status() -> str:
    try:
        wid = xutil.active_window_id()
        return f"active window: {xutil.window_name(wid)!r} (0x{wid:08x})"
    except Exception:
        return "active window: ?"


def _rect(window: str | None, region: str | None) -> tuple[int, int, int, int]:
    if region:
        r = region.strip().lower()
        if r in ("screen", "all", "desktop"):
            mons = xutil.monitors()
            x1 = min(m[1] for m in mons); y1 = min(m[2] for m in mons)
            x2 = max(m[1] + m[3] for m in mons); y2 = max(m[2] + m[4] for m in mons)
            return x1, y1, x2 - x1, y2 - y1
        for name, x, y, w, h in xutil.monitors():
            if r == name.lower():
                return x, y, w, h
        parts = [int(float(p)) for p in r.replace(" ", "").split(",")]
        if len(parts) != 4:
            raise RuntimeError("region must be 'x,y,w,h', a monitor name, or 'screen'")
        return tuple(parts)  # type: ignore[return-value]
    w = xutil.resolve_window(window)
    _touch(w)
    return w.x, w.y, w.w, w.h


@look_tool
def windows() -> str:
    """List open windows (id, workspace, app, geometry, title) and monitors. '*' marks the active window."""
    aid = xutil.active_window_id()
    lines = ["monitors: " + ", ".join(f"{n} {w}x{h}+{x}+{y}" for n, x, y, w, h in xutil.monitors())]
    try:
        cur = xutil.run("xdotool", "get_desktop").strip()
        lines.append(f"current workspace: {cur}")
    except Exception:
        pass
    for w in xutil.list_windows():
        star = "*" if w.id == aid else " "
        lines.append(f"{star}{w.hex} ws{w.desktop} {w.app:<14} {w.w}x{w.h}+{w.x}+{w.y}  "
                     f"{w.title or '(untitled: likely a dialog)'}")
    return "\n".join(lines)


@tool
def window(action: str, target: str | None = None, x: int | None = None, y: int | None = None,
           w: int | None = None, h: int | None = None, cwd: str | None = None,
           env: dict[str, str] | None = None, display: str | None = None, timeout: float = 15) -> str:
    """Manage windows. action: focus | close | minimize | maximize | unmaximize | fullscreen | move | resize
    | launch. target: window id / 'pid:N' / title or app substring (default active). move uses x,y;
    resize uses w,h.
    launch: target is a shell command run detached (e.g. 'gnome-text-editor', 'firefox https://x.com');
      optional cwd, env (extra variables). Returns its pid and the window it opened (found by pid, so
      target it as 'pid:N' afterwards); stdout+stderr go to a log, see process(). display='sandbox' runs
      it on a private X display (started on demand, see display()) and switches all tools there;
      display='desktop' the real one. Default: whichever display is current. Sandbox launches get the
      sandbox's own D-Bus session bus (D-Bus single-instance apps such as gedit or nautilus can't hand
      off to a copy on the desktop), X11 forced, no portals, software GL, no input method, no HiDPI
      scaling. A plain 'firefox …', 'google-chrome …'/'chromium …' or 'soffice …'/'libreoffice …' gets
      a throwaway profile; other apps that hand off through a socket or lock (VS Code, Electron apps)
      still can: give them their own profile (e.g. code --user-data-dir /tmp/x). GSettings writes reach
      your real settings (env GSETTINGS_BACKEND=memory keeps them in the app). env overrides any of
      these defaults."""
    a = action.lower()
    if a == "launch":
        if not target:
            raise RuntimeError("launch needs target=<command>")
        if display:
            _switch_display(display)
        before = {w.id for w in xutil.list_windows()}
        p = procs.launch(target, cwd=cwd, env=env)
        where = (f" on sandbox {p.display}" if p.display else "") + (f" (warning: {p.warning})" if p.warning else "")
        deadline = time.time() + timeout
        while time.time() < deadline:
            time.sleep(0.05)
            try:
                win = xutil.resolve_window(f"pid:{p.pid}")
                try:  # let it finish mapping/painting
                    _wait("stable", window=win.hex, timeout=1, quiet_ms=100)
                except RuntimeError:
                    pass
                return (f"launched pid {p.pid}{where}; window {win.hex} {win.app} {win.title!r} "
                        f"{win.w}x{win.h}+{win.x}+{win.y}; log {p.log}")
            except RuntimeError:
                # Opened by another process (D-Bus activation, a launcher that hands off)?
                new = [w for w in xutil.list_windows() if w.id not in before]
                if new and time.time() - p.started > 2:
                    w0 = new[-1]
                    return (f"launched pid {p.pid}{where}; no window of its own yet, but a new window "
                            f"appeared, owned by another process (pid {w0.pid or '?'}), possibly opened for "
                            f"it (D-Bus activation, a launcher): {w0.hex} {w0.app} {w0.title!r}; log {p.log}")
                if p.popen.poll() is not None and not new:
                    return (f"launched pid {p.pid}{where}; it {p.status()} without a window. "
                            f"Log tail:\n{procs.tail(p.log, 20)}")
        return (f"launched pid {p.pid}{where}; no window of its own after {timeout:g}s (single-instance apps "
                f"hand off to an existing window; check windows()). log {p.log}")
    win = xutil.resolve_window(target)
    hx = win.hex
    if a in ("focus", "activate", "raise"):
        xutil.focus_window(win)
    elif a == "close":
        if xutil.has_wm():
            xutil.run("wmctrl", "-i", "-c", hx)
        elif not xutil.request_close(win.id):  # no WM: ask the app ourselves; if it can't be asked,
            mine = [p for p in procs.PROCS.values() if win.pid in xutil.descendants(p.pid)]
            if mine:  # end the process we launched, else destroy the window
                procs.kill(mine[0].pid)
            else:
                xutil.run("xdotool", "windowclose", str(win.id))
    elif not xutil.has_wm() and a in ("move", "resize"):  # sandbox: no WM, move it ourselves
        if x is not None or y is not None:
            xutil.run("xdotool", "windowmove", str(win.id), str(x if x is not None else win.x),
                      str(y if y is not None else win.y))
        if w is not None or h is not None:
            xutil.run("xdotool", "windowsize", str(win.id), str(w or win.w), str(h or win.h))
    elif not xutil.has_wm():
        raise RuntimeError(f"{a} needs a window manager; this display ({xutil.current_display()}) has none")
    elif a == "minimize":
        xutil.run("xdotool", "windowminimize", str(win.id))
    elif a == "maximize":
        xutil.run("wmctrl", "-i", "-r", hx, "-b", "add,maximized_vert,maximized_horz")
    elif a in ("unmaximize", "restore"):
        xutil.run("wmctrl", "-i", "-r", hx, "-b", "remove,maximized_vert,maximized_horz,fullscreen")
    elif a == "fullscreen":
        xutil.run("wmctrl", "-i", "-r", hx, "-b", "toggle,fullscreen")
    elif a in ("move", "resize"):
        xutil.run("wmctrl", "-i", "-r", hx, "-b", "remove,maximized_vert,maximized_horz")
        gx = x if x is not None else -1
        gy = y if y is not None else -1
        gw = w if w is not None else -1
        gh = h if h is not None else -1
        xutil.run("wmctrl", "-i", "-r", hx, "-e", f"0,{gx},{gy},{gw},{gh}")
    else:
        raise RuntimeError(f"unknown window action {action!r}")
    time.sleep(0.3)
    return f"{a} {hx} ok; " + _status()


@look_tool
def ui(window: str | None = None, query: str | None = None, root: str | None = None,
       interactive_only: bool = False, coords: bool = False, max_lines: int = 250,
       depth: int | None = None, text_limit: int = 120) -> str:
    """Accessibility-tree snapshot of a window as compact text. Lines: [ref] role "name" value=… (states).
    Plain lines are visible text; '# ' marks headings. Refs stay valid across calls while the element lives.
    query: case-insensitive search of names/text/roles -> flat matches with @x,y centers (cheapest way to
      locate one thing). root: a ref to expand only that subtree. interactive_only: just controls.
    coords: append @x,y element centers. If an app has no tree, use read_screen/screenshot instead."""
    with _A11Y_LOCK:
        return _ui(window, query, root, interactive_only, coords, max_lines, depth, text_limit)


def _ui(window, query, root, interactive_only, coords, max_lines, depth, text_limit) -> str:
    if root:
        acc, wid = a11y.REFS.get(root)
        if query:
            return a11y.search(acc, wid, query)
        return a11y.snapshot(acc, wid, max_lines=max_lines, depth=depth, interactive_only=interactive_only,
                             coords=coords, text_limit=text_limit)
    win = xutil.resolve_window(window)
    frame = a11y.find_frame(win)
    if frame is None:
        return (f"No accessibility tree for {win.app!r} window {win.title!r} ({win.hex}). Use "
                f"read_screen() (OCR) or screenshot(). Electron/Chromium apps expose a tree only if started "
                f"with --force-renderer-accessibility (or env ACCESSIBILITY_ENABLED=1).")
    modals = a11y.modal_dialogs(frame, win.id)
    roots = [frame] + modals + [p for p in a11y.popups(frame) if p not in modals]
    parts = []
    for i, r in enumerate(roots):
        if query:
            body = a11y.search(r, win.id, query)
            if i and body.startswith("no showing element"):
                continue
        else:
            body = a11y.snapshot(r, win.id, max_lines=max_lines, depth=depth,
                                 interactive_only=interactive_only, coords=coords, text_limit=text_limit)
        head = ("--- modal dialog (blocks the window) ---\n" if r in modals else "--- popup/menu window ---\n")
        parts.append((head if i else "") + body)
    if query and len(parts) > 1 and parts[0].startswith("no showing element"):
        parts = parts[1:]
    s = "\n".join(parts)
    if not query and len(roots) == 1 and s.count("\n") < 3:
        s += ("\n(note: tree is nearly empty — app may not expose accessibility. Electron/Chromium: relaunch "
              "with --force-renderer-accessibility. Otherwise use read_screen() or screenshot().)")
    return s


@tool
def act(ref: str | None = None, action: str = "click", text: str | None = None, value: str | None = None,
        role: str | None = None, window: str | None = None, mark: int | None = None, verify: bool = True) -> str:
    """Do something to ONE element, found by text= (its name/label), by mark= (a number from
    screenshot(marks=True)) or by ref= (from ui()). act(text='Login') clicks the control named Login:
    accessibility tree first (exact name, else a unique partial match; role='button'/'link'/'entry'/
    'menuitem'… narrows it), then OCR'd text; several matches = refused with the candidates, nothing done.
    window= the app window (default active); the search covers its menus, popups and dialogs too.
    action: click (default) | double_click | right_click | hover | focus | set_text (replace a field's
    contents with value=) | type (append value=) | toggle | check | uncheck | expand | collapse | select
    | scroll_into_view | read (full text) | actions | <native action name>. With ref=, text= is still
    taken as the value (old form act(ref, 'set_text', text)).
    It then waits for the window to settle (<= 3 s) and returns AFTER: the title, the focused element and
    the elements that appeared/disappeared, with refs. Check the result there instead of screenshotting.
    verify=False: return at once, no AFTER."""
    with _A11Y_LOCK:
        return _act_any(ref, action, text, value, role, window, mark, verify)


_LOOKS = ("read", "text", "actions")
_TYPES = ("set_text", "fill", "type")


def _act(ref: str, action: str, text: str | None) -> str:
    if action.lower() in _LOOKS:
        return a11y.act(ref, action, text)
    what, cx, cy = a11y.describe(ref)
    verb = {"set_text": "filling", "type": "typing into", "click": "clicking"}.get(action.lower(), action)
    osd.show(f"{verb} {what}", cx, cy)
    return a11y.act(ref, action, text)


def _elements(win: xutil.Win) -> list:
    """The window app's showing elements (frame, dialogs, popups); [] without a tree."""
    frame = a11y.find_frame(win)
    return a11y.elements(a11y.roots_of(frame, win.id), win.id) if frame is not None else []


def _win_of(wid: int) -> xutil.Win:
    try:
        return xutil.resolve_window(f"0x{wid:08x}")
    except RuntimeError:
        x, y, w, h = xutil.geometry(wid)
        return xutil.Win(wid, 0, 0, "", xutil.window_name(wid), x, y, w, h)


def _point_act(win: xutil.Win, x: int, y: int, a: str, value: str | None, what: str) -> str:
    """A mouse (and keyboard) action at screen x,y on win: for OCR'd text and marks without a tree."""
    if a in _TYPES and value is None:
        raise RuntimeError(f"{a} needs value=")
    if a not in ("click", "mouse_click", "left_click", "double_click", "right_click", "hover", "focus") + _TYPES:
        raise RuntimeError(f"{a} needs an accessibility element (ref= or a tree match); on OCR text and "
                           "marks: click, double_click, right_click, hover, focus, set_text, type")
    if xutil.is_own_terminal(win.id):
        raise RuntimeError("refusing: that window is the terminal running Claude itself")
    xutil.focus_window(win)
    under = xutil.window_at(x, y)  # None: an unmanaged popup (menus, extension panels) is there
    if under is not None and under.id != win.id:
        raise RuntimeError(f"point {x},{y} is covered by {under.title!r}; nothing sent")
    _clear_stuck_modifiers()
    osd.show(f"{'typing into' if a in _TYPES else a.replace('_', ' ')} {what}", x, y)
    if a == "hover":
        xutil.move(x, y)
        return f"mouse at {x},{y}"
    btn, n = ("right", 1) if a == "right_click" else ("left", 2 if a == "double_click" else 1)
    xutil.click(x, y, btn, n)
    if a in _TYPES:
        time.sleep(0.1)
        if xutil.is_own_terminal(xutil.active_window_id()):
            raise RuntimeError("refusing to type: focus moved to Claude's own terminal")
        if a != "type":
            xutil.key("ctrl+a")
            xutil.key("BackSpace")
        xutil.type_text(value)
        return f"clicked {x},{y} and typed {len(value)} chars"
    return f"mouse {btn}x{n} at {x},{y}"


def _act_any(ref, action, text, value, role, window, mark, verify, cap_s: float = 3.0) -> str:
    a = action.lower().replace("-", "_")
    if sum(v is not None for v in (ref, mark)) > 1 or (ref is None and mark is None and not text):
        raise RuntimeError("act needs one of text= (a name), mark= (screenshot(marks=True)) or ref= (ui())")
    content = value if value is not None else (text if ref is not None else None)
    before: list | None = None
    if ref is not None:
        if a in _LOOKS:
            return _act(ref, a, content)
        _, wid = a11y.REFS.get(ref)
        win = _win_of(wid)
        if verify:
            before = _elements(win)
        title0 = xutil.window_name(win.id)
        res = _act(ref, a, content)
    elif mark is not None:
        win, m = _mark(mark, window)
        if verify:
            before = _elements(win)
        title0 = xutil.window_name(win.id)
        live = m.get("ref") and _ref_alive(m["ref"])
        what = f"mark {mark} {m['role']} {m['name']!r}"
        if live:
            res = f"{what}: " + _act(m["ref"], a, content)
        elif a in _LOOKS:
            raise RuntimeError(f"mark {mark} has no accessibility element to {a}")
        else:
            x, y, w, h = m["box"]
            res = f"{what}: " + _point_act(win, x + w // 2, y + h // 2, a, content, what)
    else:
        win = xutil.resolve_window(window)
        _touch(win)
        before = _elements(win)
        title0 = xutil.window_name(win.id)
        el = a11y.resolve(before, text, role, editable=a in _TYPES) if before else None
        if el is not None:
            res = f"{el.short} {el.name[:60]!r}: " + _act(el.ref(), a, content)
            if a in _LOOKS:
                return res
        elif a in _LOOKS:
            raise RuntimeError(f"no accessibility element matches {text!r}" + (f" with role {role!r}" if role else ""))
        else:
            if role:
                raise RuntimeError(f"no {role!r} named {text!r} in the accessibility tree (OCR can't check "
                                   "roles: drop role= to click the text)")
            x, y, txt = _find_on(win, text, tree=False)
            res = f"OCR text {txt!r}: " + _point_act(win, x, y, a, content, repr(txt))
    if not verify:
        time.sleep(0.05)  # let the action land so _status() reports the window it leaves focused
        return f"{res}; {_status()}"
    return f"{res}\n{_after(win, before, title0, cap_s)}"


def _ref_alive(ref: str) -> bool:
    try:
        acc, _ = a11y.REFS.get(ref)
        st = acc.getState()
        return not st.contains(a11y.pyatspi.STATE_DEFUNCT)
    except Exception:
        return False


AFTER_LIMIT = 15


def _after(win: xutil.Win, before: list, title0: str, cap_s: float = 3.0) -> str:
    """Wait until win settles, then: title, focused element, what appeared/disappeared in the tree."""
    t0 = time.monotonic()
    after: list = []
    appeared = gone = []
    for attempt in range(2):  # an effect that starts late (a timer, a slow page) gets one more quiet period
        left = cap_s - (time.monotonic() - t0)
        if left <= 0.2:
            break
        try:
            _wait("stable", window=win.hex, timeout=left, quiet_ms=300)
        except RuntimeError:
            pass
        try:
            win = _win_of(win.id)
        except Exception:
            return f"AFTER {time.monotonic() - t0:.1f}s: window {win.hex} closed; {_status()}"
        after = _elements(win)
        appeared, gone = a11y.diff(before or [], after)
        if appeared or gone or xutil.window_name(win.id) != title0 or before is None:
            break
    title = xutil.window_name(win.id)
    lines = [f"AFTER {time.monotonic() - t0:.1f}s: title {title!r}" + (f" (was {title0!r})" if title != title0 else "")]
    focus = [e for e in after if e.focused]
    if focus:
        lines[0] += f"; focus {focus[-1].short} {focus[-1].name[:60]!r}"
    if xutil.active_window_id() != win.id:
        lines[0] += f"; {_status()}"
    if before is None:
        return lines[0]
    if not appeared and not gone:
        lines.append("no change in the accessibility tree")
    if appeared:
        lines.append(f"appeared ({len(appeared)}):")
        lines += ["  " + e.line(at=False) for e in appeared[:AFTER_LIMIT]]
        if len(appeared) > AFTER_LIMIT:
            lines.append(f"  … {len(appeared) - AFTER_LIMIT} more (ui(query=) to search them)")
    if gone:
        shown = ", ".join(f"{e.short} {e.name[:40]!r}" for e in gone[:10])
        lines.append(f"gone ({len(gone)}): {shown}" + (" …" if len(gone) > 10 else ""))
    return "\n".join(lines)


def _point(target: xutil.Win | None, x: int | None, y: int | None, coords: str) -> tuple[int | None, int | None]:
    """x,y in screen pixels; coords='window' means relative to target's top-left."""
    if x is None or y is None or coords == "screen":
        return x, y
    if coords != "window":
        raise RuntimeError("coords must be 'screen' or 'window'")
    if target is None:
        raise RuntimeError("coords='window' needs window=")
    return target.x + x, target.y + y


def _find_on(target: xutil.Win | None, find: str, tree: bool = True) -> tuple[int, int, str]:
    """Screen point of the element or text `find` in the window: its accessibility element first
    (exact name, else a unique partial match, as act(text=)), else OCR'd text (or the whole sandbox
    screen without a window). The window is raised and focused first, so what is read is the window
    itself, not something covering it."""
    if target is None and not xutil.current_display():
        raise RuntimeError("find= on the desktop needs window= (the whole screen includes Claude's own "
                           "terminal); nothing sent")
    if target is not None and tree:
        with _A11Y_LOCK:
            hit = _tree_point(target, find)
        if hit:
            return hit
    if target is not None:
        raised = xutil.active_window_id() != target.id
        xutil.focus_window(target)
        if raised:
            time.sleep(0.15)  # let it repaint once raised
    osd.hide()
    rect = (target.x, target.y, target.w, target.h) if target else _rect(None, "screen")
    return vision.locate(vision.ocr_lines(rect), find)


def _tree_point(win: xutil.Win, find: str) -> tuple[int, int, str] | None:
    """Where the tree puts `find` in win (None: no match or no usable position, use OCR). Of several
    matches, the single one on screen inside the window is taken; else refused with the candidates."""
    els = _elements(win)
    if not els:
        return None

    def inside(e):
        b = e.box
        return a11y.valid_box(b) and win.x <= b[0] + b[2] // 2 < win.x + win.w and win.y <= b[1] + b[3] // 2 < win.y + win.h
    try:
        el = a11y.resolve(els, find)
    except a11y.Ambiguous as e:
        on = [c for c in e.cands if inside(c)]
        if len(on) != 1:
            raise
        el = on[0]
    if el is None:
        return None
    if not inside(el):
        a11y._scroll_into_view(el.acc)
    c = a11y.locate_point(el.acc)
    if c is None or not (win.x <= c[0] < win.x + win.w and win.y <= c[1] < win.y + win.h):
        return None
    return c[0], c[1], f"{el.short} {el.name[:60]}"


_MODIFIERS = ("Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R", "Meta_L", "Meta_R",
              "Super_L", "Super_R", "ISO_Level3_Shift")


_XCONN: dict = {}  # display name -> python-xlib connection, for _held_modifiers()


def _held_modifiers() -> list[str]:
    """Modifier keys down on the current X display now. Ours are always released before an input
    call returns, so any held one is stuck or someone else's, and would turn our keys and clicks
    into shortcuts (ctrl+l + Alt = ctrl+alt+l: typed text lost)."""
    name = xutil.env().get("DISPLAY", "")
    try:
        from Xlib import XK, display as xdisplay
        d = _XCONN.get(name) or _XCONN.setdefault(name, xdisplay.Display(name))
        keys = d.query_keymap()
        codes = {n: d.keysym_to_keycode(XK.string_to_keysym(n)) for n in _MODIFIERS}
    except Exception:
        _XCONN.pop(name, None)  # no python-xlib, or the display went away: no check this time
        return []
    with xutil._held_lock:  # modifiers deskpilot holds itself (input keydown, play) aren't stuck
        ours = {k for d, k in xutil._held_codes if d == xutil.current_display()}
    return [n for n, c in codes.items() if c and c not in ours and keys[c // 8] >> (c % 8) & 1]


def _clear_stuck_modifiers() -> None:
    """Before sending input: a held modifier would turn it into a shortcut (Alt+p, ctrl+alt+l).
    On the desktop someone is holding it: refuse. On a sandbox no one is (Xephyr can pick one up
    from the host): release it, after an unbound key, since a lone Alt release opens menu bars."""
    stuck = _held_modifiers()
    if stuck and not xutil.current_display():
        raise RuntimeError(f"{'+'.join(stuck)} is held down on the desktop (it would turn this input "
                           "into a shortcut); nothing sent, try again")
    if stuck:
        xutil.run("xdotool", "key", "F24", *(w for k in stuck for w in ("keyup", k)))


def _do_input(a: str, *, keys=None, text=None, x=None, y=None, x2=None, y2=None, button="left",
              count=1, direction="down", amount=3, window=None, hold_ms=xutil.HOLD_MS,
              coords="screen", find=None, mark=None, win: xutil.Win | None = None) -> str:
    """One raw input action with every safety check; shared by input() and sequence().
    win: window= already resolved (sequence() resolves it once for all its steps)."""
    if a == "mouse":
        mx, my = xutil.mouse_location()
        return f"pointer at {mx},{my}; {_status()}"
    if a not in ("key", "type", "click", "move", "scroll", "drag", "keydown", "keyup"):
        raise RuntimeError(f"unknown input action {a!r}")
    if a == "keyup":  # releasing never types anything: no focus needed, works if the window is gone
        if not keys:
            raise RuntimeError("keyup needs keys=")
        for c in xutil.normalize_keys(keys):
            xutil.key_up(c)
        return f"keyup {keys} ok; still held: {', '.join(xutil.held_keys()) or 'nothing'}"

    pointer = a in ("click", "scroll", "drag", "move")
    if win is not None:
        target, window = win, window or win.hex
    else:
        target = xutil.resolve_window(window) if window else None
    if target is not None:
        _watch(target)
    found = ""
    if mark is not None:
        if a not in ("click", "move"):
            raise RuntimeError("mark= works with click and move")
        mw, m = _mark(mark, window)
        if target is None:
            target = mw
        bx, by, bw, bh = m["box"]
        x, y = bx + bw // 2, by + bh // 2
        found = f" on mark {mark} {m['role']} {m['name'][:40]!r}"
    elif find:
        if a not in ("click", "move"):
            raise RuntimeError("find= works with click and move")
        x, y, txt = _find_on(target, find)
        found = f" on {txt!r}"
    else:
        x, y = _point(target, x, y, coords)
        x2, y2 = _point(target, x2, y2, coords)
    if a in ("click", "drag") and (x is None or y is None):
        raise RuntimeError(f"{a} needs x and y (or find= / mark=)")
    if target is not None:
        if pointer and x is None:  # scroll/move without coords: middle of the target window
            x, y = target.x + target.w // 2, target.y + target.h // 2
    elif x is not None and y is not None:
        target = xutil.window_at(x, y)  # current workspace only; pass window= to be sure
    if target is not None and a != "move":
        xutil.focus_window(target)  # switches workspace if needed, verifies focus
    if (window or mark is not None) and pointer and target is not None:
        under = xutil.window_at(x, y)
        if under is None and any(p[0] <= x < p[0] + p[2] and p[1] <= y < p[1] + p[3]
                                 for p in xutil.popup_rects(target)):
            under = target  # one of its open menus/popups (unmanaged windows)
        if under is None or under.id != target.id:
            raise RuntimeError(f"point {x},{y} is not on {target.hex} ({target.title!r}) but on "
                               f"{under.title if under else 'nothing'!r}; nothing sent")
    if a in ("key", "type", "keydown"):
        aid = xutil.active_window_id()
        if xutil.is_own_terminal(aid):
            raise RuntimeError("refusing: the focused window is the terminal running Claude itself"
                               + ("" if window else "; pass window= to target the app you mean"))
    if a != "move":
        _clear_stuck_modifiers()

    px, py = (x, y) if x is not None else (target.x + target.w // 2, target.y) if target else (None, None)
    if a == "key":
        if not keys:
            raise RuntimeError("key needs keys=")
        osd.show(f"pressing {keys}", px, py)
        xutil.key(keys, count, hold_ms)
    elif a == "keydown":
        if not keys:
            raise RuntimeError("keydown needs keys=")
        osd.show(f"holding {keys}", px, py)
        for c in xutil.normalize_keys(keys):
            xutil.key_down(c)
        return f"keydown {keys} ok; held: {', '.join(xutil.held_keys())} (input keyup releases)"
    elif a == "type":
        if text is None:
            raise RuntimeError("type needs text=")
        preview = text if len(text) <= 40 else text[:37] + "…"
        osd.show(f"typing \"{preview}\"".replace("\n", "⏎"), px, py)
        xutil.type_text(text)
    elif a == "click":
        osd.show(f"{'double-' if count == 2 else ''}{button} click at {x},{y}{found}", px, py)
        xutil.click(x, y, button, count, hold_ms)
    elif a == "move":
        xutil.move(x, y)
    elif a == "scroll":
        osd.show(f"scrolling {direction} ×{amount}", px, py)
        xutil.scroll(direction, amount, x, y)
    elif a == "drag":
        if x2 is None or y2 is None:
            raise RuntimeError("drag needs x2 and y2")
        osd.show(f"dragging {x},{y} → {x2},{y2}", px, py)
        xutil.drag(x, y, x2, y2, button)
    went = f"; went to {target.title!r}" if target is not None and not window else ""
    at = f" at {x},{y}{found}" if a in ("click", "move") else ""
    return f"{a}{at} ok{went}"


@tool
def input(action: str, keys: str | None = None, text: str | None = None, x: int | None = None,
          y: int | None = None, x2: int | None = None, y2: int | None = None, button: str = "left",
          count: int = 1, direction: str = "down", amount: int = 3, window: str | None = None,
          hold_ms: int = xutil.HOLD_MS, coords: str = "screen", find: str | None = None,
          mark: int | None = None) -> str:
    """Raw keyboard/mouse. ALWAYS pass window= (id/'pid:N'/title): it is focused (switching workspace if
    needed) and verified before anything is sent, and pointer coords must lie on it. scroll/move without
    x,y use the window's center. Without window=, input goes to whatever is at x,y / focused now. Keys/text are refused if they would land in Claude's own terminal. action:
    key (keys='ctrl+l', 'enter', 'alt+tab', several space-separated; count repeats) |
    keydown / keyup (keys=; press and keep held until keyup, e.g. to walk right in a game) |
    type (text=; types literally, \\n = Enter) | click (x,y or find=; button left/right/middle; count=2
    double) | move (x,y or find=) | scroll (direction up/down/left/right, amount notches, optional x,y) |
    drag (x,y -> x2,y2) | mouse (report pointer position).
    hold_ms: how long keys/buttons stay down (default 60, so apps that poll input once per frame see
    them; 0 = instant). coords='window': x,y (and x2,y2) relative to window='s top-left.
    find='text': click/move on that text, located by OCR in window= (or the whole screen)."""
    out = _do_input(action.lower(), keys=keys, text=text, x=x, y=y, x2=x2, y2=y2, button=button,
                    count=count, direction=direction, amount=amount, window=window, hold_ms=hold_ms,
                    coords=coords, find=find, mark=mark)
    time.sleep(0.05)  # let the action land so _status() reports the window it leaves focused
    return f"{out}; {_status()}"


def _switch_display(display: str) -> str:
    d = display.lower()
    if d == "sandbox":
        sb = procs.start_sandbox()
        xutil.use_display(sb.display)
        return f"sandbox {sb.describe()}"
    if d in ("desktop", "real", "host"):
        xutil.use_display(None)
        return "desktop"
    raise RuntimeError("display must be 'sandbox' or 'desktop'")


@look_tool
def display(action: str = "status", size: str | None = None, visible: bool = False) -> str:
    """Which X display the tools drive. action:
    status | sandbox (start a private X display if needed and drive it: apps launched there and all
      input/OCR/screenshots stay off the user's desktop; size WxH, default 1600x900 or the running
      sandbox's; visible=True shows it as a window on the desktop, needs Xephyr) | desktop (back to the user's screen; the sandbox keeps running) |
      stop (kill the sandbox, its private D-Bus session bus and the apps launched in it).
    A sandbox has no window manager: windows get no frames, minimize/maximize aren't available. Apps
    launched there get their own D-Bus session bus and X11-only settings (see window(launch)); ui()/act()
    still work. The result says so if the private bus couldn't start."""
    a = action.lower()
    if a == "status":
        sb = procs.SANDBOX
        cur = xutil.current_display()
        return (f"driving {'sandbox ' + cur if cur else 'the desktop'}; sandbox: "
                + (sb.describe() if sb and sb.popen.poll() is None else "none"))
    with _control():  # switching displays under a running call would retarget its input
        return _display(a, action, size, visible)


def _display(a: str, action: str, size: str | None, visible: bool) -> str:
    if a == "stop":
        return procs.stop_sandbox()
    if a == "sandbox":
        sb = procs.SANDBOX
        if sb and sb.popen.poll() is None and ((size and sb.size != size.lower())
                                                 or (visible and sb.server != "Xephyr")):
            procs.stop_sandbox()  # asked for a different one: restart it
        sb = procs.start_sandbox(size or "1600x900", visible)
        xutil.use_display(sb.display)
        return f"driving sandbox {sb.describe()}; launch apps with window(launch, ...)"
    if a == "desktop":
        return "driving the " + _switch_display("desktop")
    raise RuntimeError(f"unknown display action {action!r}")


@look_tool
def process(action: str = "list", pid: int | None = None, lines: int = 40) -> str:
    """Processes started with window(launch). action:
    list | status (pid) | log (pid; last `lines` lines of its stdout+stderr) | kill (pid; its whole
    process group: SIGTERM, then SIGKILL)."""
    a = action.lower()
    if a == "list":
        if not procs.PROCS:
            return "no processes launched"
        return "\n".join(f"pid {p.pid}  {p.status():<20} {'sandbox ' + p.display if p.display else 'desktop'}  "
                         f"{p.command[:80]!r}  log {p.log}" for p in list(procs.PROCS.values()))
    if pid is None:
        raise RuntimeError(f"{a} needs pid=")
    p = procs.get(pid)
    if a == "status":
        return f"pid {pid} {p.status()}, up {time.time() - p.started:.0f}s; log {p.log}"
    if a == "log":
        return f"pid {pid} {p.status()}; {p.log}:\n{procs.tail(p.log, lines)}"
    if a == "kill":
        with _control():
            return f"pid {pid} {procs.kill(pid)}"
    raise RuntimeError(f"unknown process action {action!r}")


def _frame(window: str | None):
    """(rect, pixels) of window= now, or of the whole screen."""
    win = xutil.resolve_window(window) if window else None
    rect = (win.x, win.y, win.w, win.h) if win else _rect(None, "screen")
    return rect, vision.grab(rect)


def _changed_cells(a, b) -> int:
    """8x8-pixel cells that differ visibly between two reduced frames."""
    return ImageChops.difference(a, b).point(lambda p: 255 if p > 12 else 0).histogram()[255]


def _wait(until: str, target: str | None = None, text: str | None = None, window: str | None = None,
          timeout: float = 10, quiet_ms: float = 300) -> str:
    u = until.lower()
    if u in ("text", "no_text", "title") and not text:
        raise RuntimeError(f"until={u} needs text=")
    if u in ("window", "gone") and not target:
        raise RuntimeError(f"until={u} needs target=")
    if u not in ("window", "gone", "text", "no_text", "title", "stable"):
        raise RuntimeError("until must be window | gone | title | text | no_text | stable")
    if u in ("text", "no_text", "stable"):
        osd.hide()  # once: nothing shows it again while we wait (calls run one at a time)
    t0 = time.monotonic()
    deadline = t0 + timeout
    seen = None  # text: the last OCR'd frame (rect, digest); stable: (rect, reduced frame, since)
    while True:
        now = time.monotonic()
        got = None
        if u == "window":
            try:
                w = xutil.resolve_window(target)
                got = f"window {w.hex} {w.title!r}"
            except RuntimeError:
                pass
        elif u == "gone":
            p = procs.PROCS.get(int(target[4:])) if target.lower().startswith("pid:") else None
            if p and p.popen.poll() is not None:
                got = f"pid {p.pid} {p.status()}"
            else:
                try:
                    xutil.resolve_window(target)
                except RuntimeError:
                    got = f"no window matches {target!r}"
        elif u == "title":
            try:
                w = xutil.resolve_window(window or target)
                if text.lower() in w.title.lower():
                    got = f"title {w.title!r}"
            except RuntimeError:
                pass
        elif u in ("text", "no_text"):
            rect, img = _frame(window)
            sig = (rect, hashlib.blake2b(img.tobytes(), digest_size=16).digest())
            if sig != seen:  # unchanged pixels can't change the answer: OCR only new frames
                seen = sig
                hits = vision.match(vision.ocr_lines(rect, img=img), text)
                if u == "text" and hits:
                    got = f"{text!r} at {hits[0][0]},{hits[0][1]}"
                elif u == "no_text" and not hits:
                    got = f"{text!r} gone"
        else:  # stable: pixels within a small tolerance of where the quiet period began
            rect, img = _frame(window)
            small = img.convert("L").reduce(8)
            # A caret, spinner or small looping animation stays under the tolerance (0.25% of
            # the area, at least 8 cells of 8x8 px); anything bigger restarts the quiet period.
            if (seen is None or seen[0] != rect
                    or _changed_cells(seen[1], small) > max(8, small.width * small.height // 400)):
                seen = (rect, small, now)
            elif now - seen[2] >= quiet_ms / 1000:
                got = f"no change for {quiet_ms:g}ms"
        if got:
            return f"{got} after {now - t0:.2f}s"
        left = deadline - time.monotonic()
        if left <= 0:
            raise RuntimeError(f"timed out after {timeout:g}s waiting for {u} {target or text or ''!r}")
        time.sleep(min(0.02 if u in ("text", "no_text") else 0.03, left))


@look_tool
def wait(until: str, target: str | None = None, text: str | None = None, window: str | None = None,
         timeout: float = 10, quiet_ms: float = 300) -> str:
    """Block until a condition holds; returns as soon as it does (use instead of fixed sleeps). until:
    window (target: id/'pid:N'/title appears) | gone (target window closes, or 'pid:N' exits) |
    title (window='s title contains text=, any case: the fastest check that a browser page loaded) |
    stable (window='s pixels stop changing for quiet_ms, default 300; a caret/spinner doesn't count:
      page finished loading/rendering) |
    text (OCR finds text= in window=, or the whole screen) | no_text (it disappears).
    window/gone/title poll every ~30 ms, text/stable every new frame. Errors once timeout seconds pass."""
    return f"{_wait(until, target, text, window, timeout, quiet_ms)}; {_status()}"


_STEP_KEYS = {"keys", "text", "x", "y", "x2", "y2", "button", "count", "direction", "amount", "hold_ms",
              "find", "coords", "mark"}
_WAIT_KEYS = {"ms", "until", "target", "text", "timeout", "quiet_ms"}


@tool
def sequence(steps: list[dict], window: str | None = None, coords: str = "screen",
             max_side: int = 1400, shot_side: int = 640) -> list:
    """Run several steps in one call with exact timing, and get every snapshot back as ONE image strip
    (far cheaper than a screenshot per step). Stops at the first failing step and reports it.
    window= (id/'pid:N'/title) is the target of every step, focused and verified as in input();
    coords='window' makes x,y window-relative. Each step is a dict with "do" plus input() params:
      {"do": "click", "x": 200, "y": 300} | {"do": "click", "find": "Save"} |
      {"do": "key", "keys": "Escape"} | {"do": "type", "text": "hi"} | {"do": "scroll", ...} |
      {"do": "drag", ...} | {"do": "move", ...} |
      {"do": "wait", "until": "title", "text": "Results"} | {"do": "wait", "until": "stable"} |
      {"do": "wait", "until": "text", "text": "Done", "timeout": 5} | {"do": "wait", "ms": 500} |
      {"do": "shot", "label": "after click"} (snapshot of the window, or the screen) |
      {"do": "check"} (fail unless the window still exists, and is the same window).
    Prefer until= waits to fixed ms: they return the moment the condition holds (wait() lists them;
    after Enter in a browser: until "title" or "stable"). key/type steps already wait for focus.
    Returns the step log and the strip."""
    log, frames, labels = [], [], []
    failed = None
    win0 = xutil.resolve_window(window) if window else None
    wid = win0.hex if win0 else None  # waits and shots follow this exact window
    for i, st in enumerate(steps):
        do = str(st.get("do", "")).lower()
        t_step = time.perf_counter()
        try:
            if do == "wait":
                extra = set(st) - _WAIT_KEYS - {"do", "label"}
                if extra:
                    raise RuntimeError(f"unknown keys {sorted(extra)}")
                if "until" in st:
                    got = _wait(st["until"], st.get("target"), st.get("text"), wid, st.get("timeout", 10),
                                st.get("quiet_ms", 300))
                    log.append(f"{i}: wait {got}")
                else:
                    time.sleep(float(st.get("ms", 300)) / 1000)
                    log.append(f"{i}: wait {st.get('ms', 300)}ms")
            elif do == "shot":
                osd.hide()
                w = xutil.resolve_window(wid) if wid else None
                rect = (w.x, w.y, w.w, w.h) if w else _rect(None, "screen")
                img = vision.grab(rect)
                img.thumbnail((shot_side, shot_side))
                frames.append(img)
                labels.append(f"{i}: {st.get('label', 'shot')}")
                log.append(f"{i}: shot")
            elif do == "check":
                w = xutil.resolve_window(window)
                if win0 and w.id != win0.id:
                    raise RuntimeError(f"window changed: {win0.hex} -> {w.hex}")
                log.append(f"{i}: check ok, {w.hex} alive")
            else:
                extra = set(st) - _STEP_KEYS - {"do", "label"}
                if extra:
                    raise RuntimeError(f"unknown keys {sorted(extra)}")
                kw = {k: v for k, v in st.items() if k in _STEP_KEYS}
                kw.setdefault("coords", coords)
                log.append(f"{i}: " + _do_input(do, window=window, win=win0, **kw))
                time.sleep(0.02)  # let the app take the input before the next step
        except Exception as e:
            failed = f"{i}: {do} FAILED: {e}"
            log.append(failed)
            break
        log[-1] += f" [{(time.perf_counter() - t_step) * 1000:.0f} ms]"
    head = (f"stopped at step {failed}" if failed else f"all {len(steps)} steps ok") + "; " + _status()
    out: list = [head + "\n" + "\n".join(log)]
    if frames:
        data, note = vision.strip(frames, labels, max_side=max_side)
        out += [note, Image(data=data, format="jpeg")]
    return out


@look_tool
def read_screen(window: str | None = None, region: str | None = None, find: str | None = None) -> str:
    """OCR fallback for apps without an accessibility tree (games, Electron, canvas, remote desktops).
    Returns lines 'x,y  text' where x,y is the text's center in screen coords — clickable via input().
    window: id/title/app (default active). region: 'x,y,w,h' | monitor name | 'screen' (overrides window).
    find: only return lines containing this text."""
    osd.hide()
    return vision.ocr(_rect(window, region), find=find)


@look_tool
def screenshot(window: str | None = None, region: str | None = None, max_side: int = 1024,
               gray: bool = False, grid: int = 0, quality: int = 70, marks: bool = False) -> list:
    """Downscaled JPEG of a window/region: for what the tree can't show (layout, canvas, popups
    outside it). Prefer act()'s AFTER summary or ui() to check results.
    marks=True: numbered boxes on every clickable thing (tree controls, plus OCR'd text where the tree
    has nothing or bogus positions: extension popups, canvas) and a legend '12 button "Login"'; then
    act(mark=12) / input('click', mark=12), no coordinates. Marks last until the next marked
    screenshot of that window; the shot includes the app's open popups.
    Cost ≈ w*h/750 tokens (1024x576 ≈ 790; max_side=640 ≈ 300). Crop with region='x,y,w,h' to see
    detail cheaply. grid=100 overlays labeled lines every 100 screen px."""
    osd.hide()
    if marks:
        with _A11Y_LOCK:
            data, note = _marked_shot(window, region, max_side, gray, quality)
        return [note, Image(data=data, format="jpeg")]
    data, note = vision.screenshot(_rect(window, region), max_side=max_side, gray=gray, grid=grid,
                                   quality=quality)
    return [note, Image(data=data, format="jpeg")]


_MARKS: dict = {}       # (display, window id) -> the marks of its last marked screenshot
_LAST_MARKED: list = []  # [(display, window id)] of the last marked screenshot


def _make_marks(win: xutil.Win, region: str | None):
    """(rect, grabbed image, numbered marks) of win (plus its open popups) or region."""
    if region:
        rect = _rect(None, region)
    else:
        boxes = [(win.x, win.y, win.w, win.h)] + xutil.popup_rects(win)
        sx, sy, sw, sh = _rect(None, "screen")
        x1 = max(sx, min(b[0] for b in boxes)); y1 = max(sy, min(b[1] for b in boxes))
        x2 = min(sx + sw, max(b[0] + b[2] for b in boxes)); y2 = min(sy + sh, max(b[1] + b[3] for b in boxes))
        rect = (x1, y1, x2 - x1, y2 - y1)
    _touch(win)
    els = _elements(win)
    img = vision.grab(rect)
    labels = vision.ocr_labels(vision.ocr_lines(rect, img=img))
    items = [{"box": e.box, "role": e.short, "name": e.name, "ref": e.ref() if e.interactive else None,
              "interactive": e.interactive} for e in els]
    marks = vision.number_marks(items, labels, rect)
    key = (xutil.current_display(), win.id)
    _MARKS[key] = marks
    _LAST_MARKED[:] = [key]
    return rect, img, marks


def _legend(marks: list) -> str:
    return "\n".join(f"{m['n']} {m['role']} {m['name'][:50]!r}" for m in marks)


def _marked_shot(window, region, max_side, gray, quality) -> tuple[bytes, str]:
    win = xutil.resolve_window(window)
    rect, img, marks = _make_marks(win, region)
    data, note = vision.screenshot(rect, max_side=max_side, gray=gray, quality=quality, marks=marks, img=img)
    head = (f"{len(marks)} marks on {win.hex} {win.title!r} (act(mark=N) or input('click', mark=N); "
            f"pink = tree element, orange = OCR text):")
    return data, f"{head}\n{_legend(marks) or '(nothing clickable found)'}\n{note}"


def _mark(n: int, window: str | None) -> tuple[xutil.Win, dict]:
    """The window and mark n of its last marked screenshot (window=None: the last marked window)."""
    if window:
        win = xutil.resolve_window(window)
        key = (xutil.current_display(), win.id)
    else:
        if not _LAST_MARKED:
            raise RuntimeError("no marks yet: take screenshot(window, marks=True) first")
        key = _LAST_MARKED[0]
        if key[0] != xutil.current_display():
            raise RuntimeError("the marks are from another display; take screenshot(marks=True) again")
        win = _win_of(key[1])
    for m in _MARKS.get(key, ()):
        if m["n"] == int(n):
            return win, m
    have = len(_MARKS.get(key, ()))
    raise RuntimeError(f"no mark {n} on {win.hex} ({have} marks); take screenshot(marks=True) again")


@look_tool
def clipboard(text: str | None = None) -> str:
    """Get the clipboard (no args) or set it (text=). Paste with input('key', keys='ctrl+v')."""
    if text is None:
        c = xutil.clipboard_get()
        return c if len(c) < 20000 else c[:20000] + "\n… (truncated)"
    xutil.clipboard_set(text)
    return f"clipboard set ({len(text)} chars)"


# ---------------------------------------------------------------- game mode

_TRACKERS: dict = {}  # (display, window id) -> track.Tracker: what track(learn) taught for that window


def _tracker_of(win: xutil.Win):
    tr = _TRACKERS.get((xutil.current_display(), win.id))
    if tr is None or not tr.kinds():
        raise RuntimeError(f"nothing learned for {win.hex}; teach it first with track('learn', ...)")
    return tr


def _bgr(color: str) -> tuple[int, int, int]:
    """'#rrggbb' or 'r,g,b' (RGB, as colours are written) -> (b, g, r) as frames are."""
    c = color.strip()
    try:
        if c.startswith("#") and len(c) == 7:
            r, g, b = (int(c[i:i + 2], 16) for i in (1, 3, 5))
        else:
            r, g, b = (int(v) for v in c.split(","))
    except ValueError:
        raise RuntimeError(f"color must be '#rrggbb' or 'r,g,b', not {color!r}") from None
    if not all(0 <= v <= 255 for v in (r, g, b)):
        raise RuntimeError(f"color components must be 0-255: {color!r}")
    return b, g, r


@look_tool
def track(action: str, window: str, name: str | None = None, region: str | None = None,
          color: str | None = None, tol: int = 30, threshold: float = 0.8) -> str:
    """Game mode, step 1: teach what to find in window= every frame (then play() reacts to it). action:
    learn (name=, used in rules as name.x; plus region='x,y,w,h' in screen px tightly around one sprite
      = a template, matched at threshold=; or color='#rrggbb' or 'r,g,b' (RGB) with tol= = every blob of
      that colour. Learning a name again replaces it) |
    list | forget (name=, or everything) |
    look (one frame: objects as 'name#id x,y v=vx,vy' in screen px, and how long a frame takes)."""
    from . import capture, track as trk
    win = xutil.resolve_window(window)
    key = (xutil.current_display(), win.id)
    _watch(win)
    a = action.lower()
    if a in ("learn", "forget"):
        with _control(), _TRACK_LOCK:  # not while a play() uses the tracker
            return _track_change(a, win, key, name, region, color, tol, threshold)
    if a == "list":
        tr = _TRACKERS.get(key)
        return f"{win.hex} knows: {', '.join(tr.kinds()) if tr and tr.kinds() else 'nothing'}"
    if a != "look":
        raise RuntimeError(f"unknown track action {action!r}")
    tr = _tracker_of(win)
    osd.hide()
    with capture.Grabber((win.x, win.y, win.w, win.h)) as g:
        t0 = time.perf_counter()
        frame = g.grab()
        t1 = time.perf_counter()
        objs = _detect(tr)(frame, time.monotonic())
        t2 = time.perf_counter()
    note = ""
    if "player" not in tr.kinds():
        note = (f"\nnote: no kind is named 'player' (you have {', '.join(tr.kinds())}): play(rules=)'s .dx/.dy "
                "are relative to it and stay false without one; learn your player as 'player' or pass "
                "play(..., ref='<your kind>')")
    elif not any(o.name == "player" for o in objs):
        note = "\nnote: no 'player' in this frame: .dx/.dy conditions would be false now"
    return (f"{trk.describe(objs, win.x, win.y) or 'nothing found'}\n(grab {(t1 - t0) * 1000:.1f} ms + detect "
            f"{(t2 - t1) * 1000:.1f} ms: up to ~{1 / max(t2 - t0, 1e-4):.0f} fps){note}")


def _track_change(a, win, key, name, region, color, tol, threshold) -> str:
    from . import capture, track as trk
    if a == "learn":
        if not name or not name.isidentifier() or name.startswith("_") or name == "t" or name in react.FUNCS:
            raise RuntimeError("learn needs name= that is a plain identifier (rules say name.x), not t or a function")
        if (region is None) == (color is None):
            raise RuntimeError("learn needs region='x,y,w,h' (a template) or color='#rrggbb' (a colour), not both")
        tr = _TRACKERS.get(key) or _TRACKERS.setdefault(key, trk.Tracker())
        if region:
            rect = _rect(None, region)
            osd.hide()
            with capture.Grabber(rect) as g:
                crop = g.grab().copy()
            tr.learn(name, crop, threshold)
            what = f"template {rect[2]}x{rect[3]} from {rect[0]},{rect[1]}"
        else:
            b, g_, r = _bgr(color)
            tr.add_color(name, (b, g_, r), tol)
            what = f"colour #{r:02x}{g_:02x}{b:02x} tol {tol}"
        return f"learned {name}: {what}; {win.hex} knows {', '.join(tr.kinds())}"
    if a == "forget":
        tr = _TRACKERS.get(key)
        if tr is None:
            return f"{win.hex} knows nothing"
        if name:
            tr.forget(name)
        else:
            _TRACKERS.pop(key)
        return f"forgot {name or 'everything'}; {win.hex} knows: {', '.join(tr.kinds()) if name and tr.kinds() else 'nothing'}"
    raise RuntimeError(f"unknown track action {a!r}")


def _input_probe():
    """Pointer position, buttons down and the keymap of the current display: play() stops when they
    change in a way deskpilot didn't cause (the user taking over)."""
    def q(d):
        p = d.screen().root.query_pointer()
        return p.root_x, p.root_y, p.mask & 0x1F00, bytes(d.query_keymap())
    return xutil._x(q)


def _keycodes(combo: str) -> set[int]:
    """The keycodes xutil.key_down(combo) holds (shift included for a level-2 keysym)."""
    from Xlib import XK
    syms = [XK.string_to_keysym(xutil._XTEST_NAMES.get(p, p)) for p in combo.split("+")]
    return set(xutil._x(lambda d: xutil._xcodes(d, syms) or [d.keysym_to_keycode(s) for s in syms if s]))


def _modifier_codes() -> set[int]:
    from Xlib import XK
    return set(xutil._x(lambda d: [d.keysym_to_keycode(XK.string_to_keysym(n)) for n in _MODIFIERS]))


def _play_target(window: str) -> xutil.Win:
    win = xutil.resolve_window(window)
    if xutil.is_own_terminal(win.id):
        raise RuntimeError("refusing: that window is the terminal running Claude itself")
    return win


def _play_guard(win: xutil.Win):
    """Focus win, start play's safety guard; (guard, send) for react.run / run_policy."""
    xutil.focus_window(win)
    osd.hide()
    _clear_stuck_modifiers()  # play()/run() keys must not arrive as Alt+key
    guard = react.Guard(win.id, active=xutil.active_window_id, rect=lambda: xutil.geometry(win.id),
                        probe=_input_probe, own_terminal=xutil.is_own_terminal, codes_of=_keycodes,
                        # Xephyr can pick up modifiers from the host: not someone playing the sandbox
                        ignore=_modifier_codes() if xutil.current_display() else ())
    guard.start()

    def send(action, arg):
        if action != "keyup" and xutil.current_display():
            _clear_stuck_modifiers()  # the sandbox can pick one up mid-run (desktop: the guard stops)
        if action == "keydown":
            xutil.key_down(arg)
        elif action == "keyup":
            xutil.key_up(arg)
        else:
            x, y = arg
            under = xutil.window_at(x, y)
            if under is None or under.id != win.id:
                raise RuntimeError(f"click point {x},{y} is not on {win.hex}; not sent")
            xutil.click(x, y, "left", 1, 30)
    return guard, send


def _one_key(combo: str) -> str:
    combos = xutil.normalize_keys(combo)
    if len(combos) != 1:
        raise ValueError(f"one key combo expected, not {combo!r}")
    return combos[0]


def _ms(xs) -> str:
    return (f"p50 {react.percentile(xs, .5):.2f} / p95 {react.percentile(xs, .95):.2f} / max {max(xs):.2f} ms"
            if xs else "n/a")


def _play_policy(window, source, duration_s, fps, budget_ms, args, reset) -> str:
    from . import capture, policy as pol, track as trk
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            pass  # a plain string is a fine value too
    duration = min(float(duration_s or react.DEFAULT_DURATION_S), react.MAX_DURATION_S)
    rate = min(float(fps or react.DEFAULT_FPS), react.MAX_FPS)
    if not (duration > 0 and rate > 0 and 1 <= budget_ms <= 1000):
        raise RuntimeError("duration_s and fps must be positive, budget_ms 1-1000")
    win = _play_target(window)
    key = (xutil.current_display(), win.id)
    if reset:
        _POLICY_STATE.pop(key, None)
    tr = _TRACKERS.get(key)
    try:
        p = pol.Policy(source, args=args, state=_POLICY_STATE.get(key), budget_ms=budget_ms, cpu_s=duration + 20)
    except ValueError as e:
        raise RuntimeError(f"policy refused: {e}") from None
    out = []
    try:
        try:
            setup_logs = p.start()
        except pol.PolicyError as e:
            return f"stopped: policy {e.kind} in setup: {e.msg}" + (f"\n{e.tb}" if e.tb else "")
        guard, send = _play_guard(win)
        grabber = capture.Grabber(guard.rect)
        try:
            res = react.run_policy(p, duration_s=duration, fps=rate, grab=grabber.grab,
                                   detect=_detect(tr) if tr and tr.kinds() else None, send=send,
                                   release_all=xutil.release_all, guard=guard, origin=guard.rect[:2],
                                   move=grabber.move, norm=_one_key)
        finally:
            grabber.close()
    finally:
        state = p.finish()
        p.close()
    if state is not None:
        _POLICY_STATE[key] = state
    lat = (f"frame-to-input latency p50 {res.p50:.1f} ms, p95 {res.p95:.1f} ms ({len(res.latencies_ms)} reactions)"
           if res.latencies_ms else "no immediate inputs")
    out += [f"stopped: {res.reason}",
            f"{res.frames} frames in {res.elapsed:.1f}s = {res.fps:.0f} fps (asked {rate:g}); {res.inputs} inputs; {lat}",
            f"step {_ms(res.step_ms)}; frame->child->actions overhead {_ms(res.ipc_ms)}; "
            f"{res.over_budget} steps over budget_ms={budget_ms:g}",
            "ctx.state " + ("saved" if state is not None else f"NOT saved ({p.state_error or 'policy process gone'})")]
    if res.traceback:
        out += [res.traceback.rstrip()]
    out += ["policy log:"] + ((["  (setup) " + s for s in setup_logs] + res.logs) or ["  (none)"])
    out += ["events:"] + res.events
    if tr and tr.kinds():
        out.append("last frame: " + (trk.describe(res.objs, guard.rect[0], guard.rect[1]) or "nothing found"))
    return "\n".join(out) + f"\n{_status()}"


_POLICY_STATE: dict = {}  # (display, window id) -> ctx.state of the last policy run there
# Saved code, per kind: "policy" (play) and "script" (run). kind -> (display, window id) | "global" ->
# {name: source}; the global copies are also files, so they survive a restart.
_SAVED: dict = {"policy": {}, "script": {}}
_SAVE_DIRS = {"policy": os.path.expanduser("~/.cache/deskpilot/policies"),
              "script": os.path.expanduser("~/.cache/deskpilot/scripts")}
_ARGS = {"policy": ("policy", "policy_name", "policy_patch", "play"), "script": ("code", "script_name", "patch", "run")}


def _saved_file(kind: str, name: str) -> str:
    return os.path.join(_SAVE_DIRS[kind], name + ".py")


def _saved(kind: str, key, name: str) -> str:
    """The code saved under name: this window's, else the global copy (memory, then disk)."""
    store = _SAVED[kind]
    for where in (key, "global"):
        src = store.get(where, {}).get(name)
        if src is not None:
            return src
    try:
        with open(_saved_file(kind, name), encoding="utf-8") as f:
            return f.read()
    except OSError:
        pass
    d = _SAVE_DIRS[kind]
    names = sorted(set(store.get(key, {})) | set(store.get("global", {}))
                   | {f[:-3] for f in (os.listdir(d) if os.path.isdir(d) else ()) if f.endswith(".py")})
    code, _, _, tool_name = _ARGS[kind]
    raise RuntimeError(f"no saved {kind} {name!r}; saved: {', '.join(names) or 'none'} "
                       f"(save one with {tool_name}({code}=..., save_as=name))")


def _save(kind: str, key, name: str, src: str) -> None:
    store = _SAVED[kind]
    store.setdefault(key, {})[name] = src
    store.setdefault("global", {})[name] = src
    try:
        os.makedirs(_SAVE_DIRS[kind], exist_ok=True)
        tmp = _saved_file(kind, name) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(src)
        os.replace(tmp, _saved_file(kind, name))
    except OSError:
        pass  # the in-memory copies still work


def patch_source(src: str, patches, kind: str = "policy") -> str:
    """str_replace edits, in order: each {"old", "new"} with old occurring exactly once."""
    if not isinstance(patches, list) or not patches:
        raise ValueError(f"{_ARGS[kind][2]} must be a non-empty list of {{\"old\": ..., \"new\": ...}}")
    for i, p in enumerate(patches):
        if not isinstance(p, dict) or set(p) != {"old", "new"} or not all(isinstance(p[k], str) for k in p):
            raise ValueError(f"patch {i}: needs exactly the string keys old and new")
        if not p["old"]:
            raise ValueError(f"patch {i}: old is empty")
        n = src.count(p["old"])
        if n != 1:
            raise ValueError(f"patch {i}: old text occurs {n} times in the {kind} "
                             + ("(it must match exactly, whitespace included)" if n == 0
                                else "(it must be unique: include more surrounding lines)"))
        src = src.replace(p["old"], p["new"])
    return src


def _saved_source(kind: str, win: xutil.Win, code, name, patches, save_as) -> tuple[str, str]:
    """The source to run and a note on what was saved; nothing is saved unless the result checks."""
    from . import policy as pol
    code_arg, name_arg, patch_arg, _ = _ARGS[kind]
    key = (xutil.current_display(), win.id)
    for n in (name, save_as):
        if n is not None and (not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", n) or n in (".", "..")):
            raise RuntimeError(f"{kind} names are 1-64 of A-Z a-z 0-9 _ . - , not {n!r}")
    if code is not None and name is not None:
        raise RuntimeError(f"give {code_arg}= (new code) or {name_arg}= (a saved one), not both")
    if code is None and name is None:
        raise RuntimeError(f"needs {code_arg}= or {name_arg}=")
    if patches is not None and name is None:
        raise RuntimeError(f"{patch_arg} needs {name_arg}= (the saved {kind} to edit)")
    src = code if code is not None else _saved(kind, key, name)
    note = ""
    if patches is not None:
        try:
            src = patch_source(src, patches, kind)
        except ValueError as e:
            raise RuntimeError(f"{patch_arg} refused, nothing changed: {e}") from None
        note = f"patched {name!r} ({len(patches)} edit{'s' * (len(patches) > 1)})"
    target = save_as or (name if patches is not None else None)
    if target:
        try:
            pol.check(src, need_step=kind == "policy")
        except ValueError as e:
            raise RuntimeError(f"{kind} refused, not saved: {e}") from None
        _save(kind, key, target, src)
        note = (note + "; " if note else "") + f"saved as {target!r} ({len(src)} chars)"
    return src, note


def _policy_source(win: xutil.Win, policy, name, patches, save_as) -> tuple[str, str]:
    return _saved_source("policy", win, policy, name, patches, save_as)


@look_tool
def run(window: str, code: str | None = None, timeout_s: float = 10,
        args: dict | list | str | int | float | None = None, save_as: str | None = None,
        script_name: str | None = None, patch: list[dict] | None = None) -> list:
    """FAST PATH: run a Python script ONCE against window=, in one call, instead of one tool call per look
    or key. Explore a game or app this way: press each key, diff frames, print what changed AS TEXT.
    The script runs in the same sandbox as play() policies (same imports, no files/network/processes);
    every api call is done by deskpilot with play()'s guards (focus kept, refuses Claude's terminal,
    stops if the user touches mouse/keyboard; keys released at the end). Window coordinates throughout.
      api.frame() -> numpy (h, w, 3) uint8 BGR | api.grid(x, y, w, h, rows, cols[, frame]) -> mean BGR
      per cell | api.diff(a, b[, tol]) -> {"bbox": (x, y, w, h) or None, "fraction"} | api.ocr(region=
      (x, y, w, h), find=) -> [(x, y, text)] | api.title() | api.track_look() -> objects track() learned |
      api.keys("Left Left space", gap_ms=60) | api.tap(key, ms=60) | api.down(key) | api.up(key) |
      api.click(x, y) | api.wait(ms) | api.wait_until("change"|"stable"|"title"|"text", text=,
      timeout=5, quiet_ms=, threshold=, region=) -> {"ok", "ms", ...} | api.state: dict shared with this
      window's policies, kept across calls | api.args = args= | api.show(img, max_side=512): attach ONE
      small image (opt-in; text is cheaper).
    Example, learn the controls:
        base = api.frame()
        for k in ["Left", "Right", "Up", "Down", "space"]:
            api.tap(k); api.wait(150); f = api.frame(); d = api.diff(base, f)
            print(k, "->", d["bbox"], f"{d['fraction']:.3f}"); base = f
    api.clip(seconds=2, frames=6, after=False) -> (frames (n, h, w, 3) small BGR, times in s: negative =
      ago) from deskpilot's background recording; api.show(frames) shows them as one strip.
    SAVED SCRIPTS (a fix costs a few lines, not the whole script): code=..., save_as="name" saves it;
      script_name="name" runs the saved one; script_name= + patch=[{"old": ..., "new": ...}] applies
      exact-text edits first (each old must occur exactly once) and saves the result.
    Returns print() output (up to 4 KB), the value of a final expression, and the traceback on error.
    timeout_s (max 120) kills the script. While a play() runs, run() still works but only looks
    (frame/ocr/diff/wait...; its input calls fail): use it to watch your policy play."""
    from PIL import Image as PILImage
    import io
    from . import capture, policy as pol
    if not 0 < timeout_s <= 120:
        raise RuntimeError("timeout_s must be 0-120")
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            pass
    win = _play_target(window)
    key = (xutil.current_display(), win.id)
    code, saved_note = _saved_source("script", win, code, script_name, patch, save_as)
    try:
        sc = pol.Script(code, args=args, state=_POLICY_STATE.get(key), timeout_s=timeout_s)
    except ValueError as e:
        raise RuntimeError(f"code refused: {e}") from None
    _watch(win)
    with contextlib.ExitStack() as stack:
        if _try_control():  # full run(): it may send input, so it holds input like play() does
            stack.callback(_CALL_LOCK.release)
            stack.enter_context(_session("run", win, timeout_s + 1))
            guard, send = _play_guard(win)
            stack.callback(xutil.release_all)
            busy = None

            def rect():
                return guard.rect
        else:  # a play()/run() is going: this run() only looks (watch your own policy)
            guard, busy = None, _busy_msg() or "another call is running"

            def send(action, arg):
                raise RuntimeError(f"input refused: {busy}; this run() can only look")

            def rect():
                return xutil.geometry(win.id)
        grabber = capture.Grabber(rect())
        stack.callback(grabber.close)

        def grab():
            r = rect()
            if tuple(grabber.rect) != tuple(r):
                grabber.move(r)
            return grabber.grab()

        def ocr(region):
            r = rect()
            box = (r[0] + region[0], r[1] + region[1], region[2], region[3]) if region else tuple(r)
            if guard:
                osd.hide()
            return [(x - r[0], y - r[1], t) for x, y, t in vision.ocr_lines(box)]
        tr = _TRACKERS.get(key)
        def clip_fn(seconds, frames, after):
            picked, ref, _ = _clip_frames(win, seconds, frames, None, after)
            import numpy as np
            shapes = {f.shape for _, f, _, _ in picked}
            if len(shapes) != 1:
                picked = [p for p in picked if p[1].shape == picked[-1][1].shape]
            return np.stack([f for _, f, _, _ in picked]), [round(t - ref, 3) for t, _, _, _ in picked]
        def ui_fn(query):
            with _A11Y_LOCK:
                return _ui(win.hex, query, None, False, False, 250, None, 120)

        def act_fn(ref, text, mark, action, value, role, verify, timeout):
            if ref is not None and a11y.REFS.get(ref)[1] != win.id:
                raise ValueError(f"{ref} is not in run()'s window {win.hex}")
            with _A11Y_LOCK:
                out = _act_any(ref, action, text, value, role, None if ref else win.hex, mark, verify, timeout)
            guard.expect_pointer(*xutil.mouse_location())  # our own click moved it, not the user
            return out

        def marks_fn():
            import numpy as np
            with _A11Y_LOCK:
                rect, img, marks = _make_marks(win, None)
            data, _ = vision.screenshot(rect, max_side=1024, marks=marks, img=img)
            shot = np.asarray(PILImage.open(io.BytesIO(data)).convert("RGB"))[:, :, ::-1]
            return _legend(marks) or "(nothing clickable found)", np.ascontiguousarray(shot)
        api = react.ScriptApi(guard=guard, send=send, grab=grab, put_frame=sc.put_frame, ocr=ocr, clip=clip_fn,
                              ui=ui_fn, act=act_fn, marks=marks_fn,
                              wait_for=lambda cond, text, timeout, quiet_ms: _wait(cond, None, text, win.hex,
                                                                                    timeout, quiet_ms),
                              title=lambda: xutil.window_name(win.id), take_image=sc.take_image,
                              detect=_detect(tr) if tr and tr.kinds() else None, match=vision.match, norm=_one_key)
        t0 = time.monotonic()
        try:
            res = sc.run(api.handlers())
        finally:
            sc.close()
    if busy is None and isinstance(res.get("state"), dict):
        _POLICY_STATE[key] = res["state"]
    kind = res.get("kind", "done")
    head = {"done": "ok", "error": "error", "stopped": "stopped", "killed": "killed", "died": "died"}.get(kind, kind)
    out = ([saved_note] if saved_note else []) + [
           f"{head} in {time.monotonic() - t0:.2f}s" + (f": {res.get('msg')}" if kind != "done" else "")
           + f"; {api.inputs} inputs" + (f" (look-only: {busy}; api.state not saved)" if busy else "")]
    if res.get("state_error"):
        out.append(f"api.state not saved: {res['state_error']}")
    if res.get("output"):
        out.append("output:\n" + str(res["output"]).rstrip())
    if res.get("result") is not None:
        out.append(f"result: {res['result']}")
    if res.get("error"):
        out.append(str(res["error"]).rstrip())
    if kind not in ("done", "error"):
        out += ["events:"] + api.log.lines()
    text = "\n".join(out)
    if api.image is None:
        return [text]
    buf = io.BytesIO()
    PILImage.fromarray(api.image[:, :, ::-1]).save(buf, "JPEG", quality=70)
    h, w = api.image.shape[:2]
    return [text + f"\nimage: {w}x{h} (api.show)", Image(data=buf.getvalue(), format="jpeg")]


@tool
def play(window: str, rules: list[dict] | dict | str | None = None, policy: str | None = None,
         policy_name: str | None = None, policy_patch: list[dict] | None = None, save_as: str | None = None,
         stop_if: str | None = None, duration_s: float | None = None, fps: float | None = None,
         budget_ms: float = 50, args: dict | list | str | int | float | None = None, reset: bool = False,
         ref: str | None = None) -> str:
    """Game mode: act every frame for duration_s (default 20, max 120), with rules= OR a policy.
    Explore first with run() (one script), then write a policy for anything real-time.
    SAVED POLICIES (don't resend code): policy=..., save_as="name" saves it (for this window and globally);
      policy_name="name" runs the saved one; policy_name= + policy_patch=[{"old": "...", "new": "..."}]
      applies exact-text edits first (each old must occur exactly once) and saves the result: a fix
      costs a few lines, not the whole policy. args= tunes without any code change (ctx.args).
    POLICY (for games that need decisions): Python source, run in a sandboxed child process:
      def setup(ctx): ...            # optional, once per call
      def step(ctx):                 # every frame; returns a list of actions or None
          return [("keys", "Left Left Up space", 30)]
      ctx.frame numpy (h, w, 3) uint8 BGR of the window (window coords) | ctx.t, ctx.dt seconds |
      ctx.objs what track() learned, if anything (.name .x .y .w .h .vx .vy, window coords) |
      ctx.state dict kept across frames AND play() calls for this window (JSON-able; reset=True clears) |
      ctx.args = args= (tune without rewriting) | ctx.grid(x, y, w, h, rows, cols) -> (rows, cols, 3)
      mean BGR per cell | ctx.pending queued keys not yet sent | ctx.log(msg) / print -> policy log.
      Actions: ("tap", key[, ms]) | ("down", key) | ("up", key) | ("keys", "a b c"[, gap_ms=25]) (queued,
      sent one by one between frames; each held 60% of the gap, <= 50 ms) | ("click", x, y) window
      coords | ("stop", reason). Imports: math random itertools collections functools heapq bisect
      statistics numpy cv2 (image functions only). No files, network, processes or _private/dunder
      attributes. A step over budget_ms counts as over budget; over 4x budget_ms the policy is killed.
      Example: step away from red blocks falling onto a blue player (frame only, no track()):
        import numpy as np
        def step(ctx):
            f = ctx.frame.astype(int); h = f.shape[0]
            xs = np.nonzero((f[h - 120:, :, 0] > 180) & (f[h - 120:, :, 2] < 90))[1]  # blue: me
            if len(xs) == 0:
                return None
            px = int(xs.mean())
            red = ((f[:, :, 2] > 150) & (f[:, :, 1] < 90))[h - 300:].any(axis=0)  # red columns
            if not red[max(0, px - 40):px + 40].any():
                return [("up", "Left"), ("up", "Right")]
            go = "Left" if red[px:].sum() > red[:px].sum() else "Right"
            return [("up", "Right" if go == "Left" else "Left"), ("down", go)]
    RULES (reflexes on what track() learned):
    rules, e.g. shield while any obstacle is close, chase the nearest coin still above:
      [{"if": "any(enemy, abs(enemy.dx) < 60 and enemy.dy > -120 and enemy.dy < 40)", "tap": "space",
        "cooldown_ms": 120},
       {"if": "nearest(coin, coin.dy < 20 and coin.dy > -300).dx > 12", "hold": "Right", "group": "move"},
       {"if": "nearest(coin, coin.dy < 20 and coin.dy > -300).dx < -12", "hold": "Left", "group": "move"}]
      (or {"rules": [...], "stop_if": ..., "duration_s": ..., "fps": ...}). tap = press+release (tap_ms,
      default 50) at most once per cooldown_ms (default 150); hold = key down while true, up when false;
      click = click that object. group: of the rules sharing one, only the first true (in list order)
      acts, so list a dodge before a chase to override it.
    Conditions: kind names, X.x X.y X.vx X.vy X.w X.h (center, px/s), X.dx X.dy (X minus the reference
      kind: the one named 'player', or ref='me' for another name; without it they never hold),
      numbers, comparisons, and/or/not, + - * /, abs min max dist(A, B), t (seconds). X = the instance
      nearest to `player`; over all instances: count(X), count(X, cond), any(X, cond) and
      nearest(X, cond).<attr>, where X inside cond is each instance in turn. A kind that isn't there
      makes the condition false.
    Both stop at once on stop_if (rules), if the window loses focus or closes, or if anyone else moves the
    mouse or presses a key; every key is released at the end. Returns the stop reason, frames, fps,
    frame-to-input latency, an event log and the last frame's objects; with a policy also its log, step
    time and, if it raised, its traceback."""
    from . import capture, track as trk
    if (rules is None) == (policy is None and policy_name is None):
        raise RuntimeError("play needs rules=, policy= or policy_name= (rules can't be combined with a policy)")
    if policy is not None or policy_name is not None:
        win = _play_target(window)
        _watch(win)
        source, note = _policy_source(win, policy, policy_name, policy_patch, save_as)
        dur = min(float(duration_s or react.DEFAULT_DURATION_S), react.MAX_DURATION_S)
        with _session("play", win, dur + 1):
            out = _play_policy(window, source, duration_s, fps, budget_ms, args, reset)
        _touch(win)
        return f"{note}\n{out}" if note else out
    spec = react.parse(rules, stop_if, duration_s, fps, ref)
    for r in spec.rules:
        if r.action != "click":
            combos = xutil.normalize_keys(r.arg)
            if len(combos) != 1:
                raise RuntimeError(f"{r.action} takes one key combo, not {r.arg!r}")
            r.arg = combos[0]
    win = _play_target(window)
    _watch(win)
    tr = _tracker_of(win)
    unknown = [k for k in spec.kinds if k not in tr.kinds()]
    with _session("play", win, spec.duration_s + 1):
        guard, send = _play_guard(win)
        grabber = capture.Grabber(guard.rect)
        try:
            res = react.run(spec, grab=grabber.grab, detect=_detect(tr), send=send,
                            release_all=xutil.release_all, guard=guard, origin=guard.rect[:2], move=grabber.move)
        finally:
            grabber.close()
    lat = (f"frame-to-input latency p50 {res.p50:.1f} ms, p95 {res.p95:.1f} ms ({len(res.latencies_ms)} reactions)"
           if res.latencies_ms else "no reactions")
    out = [f"stopped: {res.reason}",
           f"{res.frames} frames in {res.elapsed:.1f}s = {res.fps:.0f} fps (asked {spec.fps:g}); "
           f"{res.inputs} inputs; {lat}"]
    _touch(win)
    if unknown:
        out.append(f"warning: never learned {', '.join(unknown)}: conditions on them stayed false")
    if spec.relative and not res.ref_seen:
        n = spec.relative
        why = ("it was never learned" if spec.ref not in tr.kinds() else "it was in no frame")
        out.append(f"WARNING: {n} condition{'s' * (n > 1)} use .dx/.dy but no {spec.ref!r} was seen ({why}; "
                   f"learned: {', '.join(tr.kinds())}), so they never held. Name your player {spec.ref!r} "
                   f"with track(learn) or pass ref='<the kind you control>'.")
    out += ["events:"] + res.events
    out.append("last frame: " + (trk.describe(res.objs, guard.rect[0], guard.rect[1]) or "nothing found"))
    return "\n".join(out) + f"\n{_status()}"


def _bootstrap_env() -> None:
    """MCP clients often start servers with a minimal env; recover the desktop session's variables."""
    uid = os.getuid()
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS") and os.path.exists(f"/run/user/{uid}/bus"):
        os.environ["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path=/run/user/{uid}/bus"
    if not os.environ.get("XAUTHORITY"):
        for p in (f"/run/user/{uid}/gdm/Xauthority", os.path.expanduser("~/.Xauthority")):
            if os.path.exists(p):
                os.environ["XAUTHORITY"] = p
                break
    if not os.environ.get("DISPLAY"):
        socks = sorted(f for f in os.listdir("/tmp/.X11-unix") if f.startswith("X")) \
            if os.path.isdir("/tmp/.X11-unix") else []
        for s in socks:
            disp = ":" + s[1:]
            try:
                r = subprocess.run(["xdotool", "getdisplaygeometry"], env={**os.environ, "DISPLAY": disp},
                                   capture_output=True, timeout=5)
            except (subprocess.TimeoutExpired, OSError):
                continue  # a hung or missing display must not stop the server from starting
            if r.returncode == 0:
                os.environ["DISPLAY"] = disp
                break


def main():
    procs.install_exit_cleanup()  # main thread: signal handlers can't be set from tool threads
    _bootstrap_env()
    a11y.ensure_enabled()
    vision.warm()  # OCR engines start in the background: the first OCR call does not wait for them
    mcp.run()


if __name__ == "__main__":
    main()
