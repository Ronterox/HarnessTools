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

from . import a11y, keylock, osd, procs, react, vision, xutil
from . import bgtasks
from . import coords as pointspec

INSTRUCTIONS = """Control any app on this Linux (X11/GNOME) desktop: GTK/GNOME, Firefox, Chrome, Qt, LibreOffice.
Everyday tasks, one call per step:
- act(text='Go To Dashboard', window='firefox') clicks by name: accessibility tree first (menus,
  popups, dialogs included), else OCR. Fields: act(text='Email', action='set_text', value='me@x.com').
  Ambiguous names are refused with candidates: add role='button'|'link'|'menuitem'... or pass ref=.
- Verify from act's AFTER summary (title, focus, what appeared/went, with refs), not screenshots.
- ui(window, query=) finds refs; read_screen() is OCR text with screen coords.
- screenshot(window, marks=True) numbers what the tree misses (extension popups, canvas) or places
  wrongly: then act(mark=12). Plain screenshots only for layout/visuals.
- Several steps in ONE call: run(window, code) with api.act('Login'), api.act('Email', 'set_text',
  'me@x.com'), api.ui(q), api.screenshot_marks(); or sequence() for raw timed input.
- input() is raw keys/mouse (input('key', keys='ctrl+l', window=...)); wait(until='title'|'stable'|
  'text') instead of sleeps. Windows: id (0x...), 'pid:N', or title/app substring; omitted = active.
  Test your own GUI apps on window(launch, display='sandbox').
- Canvas apps (Excalidraw, drawing; no tree): objects(window) lists what's on screen,
  'o3 shape "GAME LOOP" yellow w:640,210 120x40 center'. Target by id or in words, like a person:
  act(target='yellow button top right'); move with real drags, not arrow-key nudges:
  input('drag', window=, target='GAME LOOP text', to='down 300'|'below CHARACTERS'|'o7'|'w:800,400').
  Unsure matches are refused with candidate ids: pick one, don't guess pixels.
- See what an action did IN THE SAME CALL: input()/act()/sequence()/wait() after='change' ('screen: changed WxH at
  ...'), 'map' (text view: ┌o12 label┐ objects, ✕ ●··➜ ⌨ your own recent inputs) or 'shot' (JPEG of
  just the changed area). Don't follow an action with a separate screenshot/wait call;
  read_screen(window, map=True) is the same text view on demand. Screenshots: only for colours/visuals.
- Coordinates: ints are screen px; strings 'w:640,210' (window px) or 's:2560,210' (screen px), also
  for region=. Results print 'w:640,210 (s:2560,210)': copy them back with the prefix.
- Batch and plan fallbacks up front: ONE sequence() (or run()) for click + key + wait steps; a step's
  {"expect": "change"|"title:x"|"text:x", "else": [steps]} runs the fallback without a round trip.
  Paste: clipboard(text, paste=True, window=, x=, y=) clicks, pastes, checks the app read it, retries
  once (raw ctrl+v in Firefox can be eaten by Tridactyl); clipboard(text=) takes JSON as-is.
  type: a real newline = Enter, \\n is 2 characters.
- A call still running after 5 s (play/record at once) continues in the background: keep working or
  talking, don't repeat or poll it; its result arrives as a task notification. A cancel error after a
  mouse shake means the user took control back: stop and ask them.
- Talk to the user on screen (never by voice): say(text, at=) is a passing bubble that fades by itself;
  pin(shape='circle'|'box'|'arrow'|'note', at=, text=) stays until pin('clear', id=) or the user closes it:
  point at what they should look at or do. at= is 'w:x,y[,w,h]', 's:..', 'mark:12', a ref or a name.
  Clear pins you no longer need; a pin the user closed shows up in a later result ('· the user closed pin #3').
Games and real-time apps: run() also explores with api.frame()/keys()/diff()/ocr(); clip(window) shows
the last seconds of motion (play/run/track/record start its recorder; plain input doesn't); play(window,
policy="def step(ctx): ...", save_as=) acts every frame (fix with policy_name= + policy_patch=);
track(learn) + play(rules=[...]) for simple reflexes. Results end with '· t+N s' since start.
For results a program reads, pass format='json' (windows, ui, act, read_screen, track, clip, wait, run): compact JSON, "t" = seconds since start."""

# Calls that outlast their grace run on as MCP tasks: Claude keeps working and is told when they end
mcp = MCPServer("deskpilot", instructions=INSTRUCTIONS, log_level="WARNING", extensions=[bgtasks.Tasks()])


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
        # On the desktop the user's keyboard is off while an input call runs (keylock.py)
        with keylock.held(getattr(_TOOL, "name", None) not in _NO_KEYLOCK):
            yield
    finally:
        _CALL_LOCK.release()


_TOOL = threading.local()  # the tool this thread runs now (set by _register's wrapper)
_NO_KEYLOCK = {"window", "display", "process", "track"}  # hold _CALL_LOCK but send no input


@contextlib.contextmanager
def _session(name: str, win: xutil.Win, seconds: float):
    """Mark a long call (holding _CALL_LOCK) so other input calls fail at once with when it ends."""
    _BUSY.update(tool=name, window=f"{win.hex} {win.title!r}", ends=time.monotonic() + seconds,
                 thread=threading.get_ident())
    keylock.extend(seconds)  # the keyboard stays off for the whole session, not just CAP_S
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


def _stamp(out, notes: list[str] = ()):
    c = "\n".join([*notes, _clock()])
    if isinstance(out, str):
        return f"{out}\n{c}"
    if isinstance(out, list):
        for i, part in enumerate(out):
            if isinstance(part, str):
                return out[:i] + [f"{part}\n{c}"] + out[i + 1:]
        return out + [c]
    return out


def _secs() -> int:
    _clock()
    return round(time.monotonic() - _T0[0])


def _json(d: dict) -> str:
    return json.dumps({**d, "t": _secs()}, separators=(",", ":"), ensure_ascii=False, default=str)


def _stamp_json(out, events: list[dict] = ()):
    """format='json': compact JSON with stable keys and the clock as "t"; an image stays a second part.
    events: pin events (pins.take_events()) as "pin_events"."""
    ev = {"pin_events": list(events)} if events else {}
    if isinstance(out, dict):
        return _json({**out, **ev})
    if isinstance(out, list) and out and isinstance(out[0], dict):
        return [_json({**out[0], **ev})] + out[1:]
    if isinstance(out, list) and out and isinstance(out[0], str):
        return [_json({"ok": True, "text": out[0], **ev})] + out[1:]
    return _json({"ok": True, "text": out if isinstance(out, str) else str(out), **ev})


def _pin_events() -> list[dict]:
    """What the user did to pins since the last result (closed one, its window went): drained."""
    try:
        from . import pins
        return pins.take_events()
    except Exception:  # no pins.py, or the overlay failed: never break a result
        return []


def _pin_notes(events: list[dict]) -> list[str]:
    out = []
    for e in events:
        if e.get("event") == "closed":
            out.append(f"· the user closed pin #{e.get('id')}")
        elif e.get("event") == "window_gone":
            out.append(f"· pin #{e.get('id')} removed: its window closed")
        elif e.get("event") == "overlay_lost":
            out.append(f"· pin #{e.get('id')} gone: the on-screen overlay restarted")
        else:
            out.append(f"· pin #{e.get('id')}: {e.get('event')}")
    return out


_PRIMED = [False]  # the windows() overview went out with the first look/act text result (tests reset it)
_PRIMER_TOOLS = {"act", "ui", "read_screen", "screenshot"}
_PRIME_LOCK = threading.Lock()  # look tools run in parallel: only one of them gets the overview


def _prime(out, name: str):
    """Append the windows() overview once, to the first text part of a look/act tool's result."""
    if _PRIMED[0] or name not in _PRIMER_TOOLS:
        return out
    parts = out if isinstance(out, list) else [out]
    i = next((k for k, p in enumerate(parts) if isinstance(p, str)), None)
    if i is None:
        return out  # image-only: wait for a text result
    with _PRIME_LOCK:
        if _PRIMED[0]:
            return out
        _PRIMED[0] = True
    try:
        over = windows.__wrapped__()
    except Exception:
        return out
    parts = parts[:i] + [f"{parts[i]}\n--- desktop overview (once) ---\n{over}"] + parts[i + 1:]
    return parts if isinstance(out, list) else parts[0]


def _register(fn, locked: bool):
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        _TOOL.name = fn.__name__
        keylock.begin_call()  # issued now: a mouse shake just before refuses it
        _clock()  # the first call starts the clock
        js = kw.get("format") == "json"
        try:
            if kw.get("format", "text") not in ("text", "json"):
                raise RuntimeError("format must be 'text' or 'json'")
            if locked:
                with _control():
                    out = fn(*a, **kw)
            else:
                out = fn(*a, **kw)
            ev = _pin_events()  # the user's ✕ on a pin reaches Claude in whatever result comes next
            return _stamp_json(out, ev) if js else _stamp(_prime(out, fn.__name__), _pin_notes(ev))
        except ToolError as e:
            ev = _pin_events()
            if js:
                return _json({"ok": False, "error": str(e), **({"pin_events": ev} if ev else {})})
            raise ToolError("\n".join([str(e), *_pin_notes(ev)]) + f" {_clock()}") from e
        except Exception as e:  # surface our own error messages to the model, not a generic one
            ev = _pin_events()
            if js:
                return _json({"ok": False, "error": f"{type(e).__name__}: {e}", **({"pin_events": ev} if ev else {})})
            raise ToolError("\n".join([f"{type(e).__name__}: {e}", *_pin_notes(ev)]) + f" {_clock()}") from e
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
    """Keep recording win in the background (started by the first play/run/track/clip/record on it;
    plain input()/sequence() only keep an already-running one alive, see _touch). Returns the
    recorder, or None if it can't grab."""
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

        detect.active = lambda: bool((tr := _TRACKERS.get(key)) and tr.kinds())
        rec = _RECORDERS[key] = capture.Recorder(grabber, rect, fps=fps, seconds=seconds, max_side=max_side,
                                                 detect=detect, idle_s=REC_IDLE_S)
        return rec


def _capturing(win: xutil.Win):
    """While a session (play, run, clip(after=True)) captures win: its recorder grabs every frame with
    pins hidden. Between sessions it skips frames a pin covers instead, so pins stay on screen."""
    rec = _watch(win)
    return rec.capturing() if hasattr(rec, "capturing") else contextlib.nullcontext()


def _touch(win) -> None:
    """Keep win's recorder alive if one is running; never starts one (a 10 fps grab costs CPU)."""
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


def motion_data(picked: list, ref_t: float) -> dict:
    """Per frame pair: changed box (window px) and share; tracked objects first -> last frame."""
    from . import policy as pol
    pairs = []
    for (ta, fa, ka, _), (tb, fb, kb, _) in zip(picked, picked[1:]):
        p = {"from": round(ta - ref_t, 2), "to": round(tb - ref_t, 2)}
        if fa.shape != fb.shape:
            pairs.append({**p, "resized": True, "fraction": None, "box": None})
            continue
        d = pol.diff(fa, fb)
        box = None if d["bbox"] is None else [round(v / kb) for v in d["bbox"]]
        pairs.append({**p, "resized": False, "fraction": d["fraction"], "box": box})
    objs = [p[3] for p in picked if p[3] is not None]
    moves = None
    if len(objs) >= 2:
        first = {(o.name, o.id): o for o in objs[0]}
        last = {(o.name, o.id): o for o in objs[-1]}
        moves = [{"name": k[0], "id": k[1], "from": [first[k].x, first[k].y] if k in first else None,
                  "to": [o.x, o.y]} for k, o in last.items()]
        moves += [{"name": k[0], "id": k[1], "from": [a.x, a.y], "to": None} for k, a in first.items() if k not in last]
    return {"frames": [round(t - ref_t, 2) for t, *_ in picked], "pairs": pairs, "objects": moves}


def motion_text(picked: list, ref_t: float, win_size, label: str = "") -> str:
    """Per frame pair: changed bbox (window px) and fraction; tracked objects' moves first -> last."""
    d = motion_data(picked, ref_t)
    lines = [label] if label else []
    for p in d["pairs"]:
        span = f"{p['from']:+.1f}→{p['to']:+.1f} s"
        if p["resized"]:
            lines.append(f"{span}: window resized")
        elif p["box"] is None:
            lines.append(f"{span}: no change")
        else:
            x, y, w, h = p["box"]
            lines.append(f"{span}: {p['fraction'] * 100:.1f}% changed, box x{x}-{x + w} y{y}-{y + h}")
    if d["objects"] is not None:
        moves = []
        for m in d["objects"]:
            tag = f"{m['name']}#{m['id']}"
            if m["from"] is None:
                moves.append(f"{tag} appeared at {m['to'][0]},{m['to'][1]}")
            elif m["to"] is None:
                moves.append(f"{tag} gone (was {m['from'][0]},{m['from'][1]})")
            elif m["from"] != m["to"]:
                (ax, ay), (bx, by) = m["from"], m["to"]
                moves.append(f"{tag} {ax},{ay}→{bx},{by} ({bx - ax:+d},{by - ay:+d})")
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
        with rec.capturing() if hasattr(rec, "capturing") else contextlib.nullcontext():
            time.sleep(seconds + 1.5 / rec.fps)  # the next `seconds`, plus a frame to close the interval
        rec.touch()
        t0, t1, ref = now, now + seconds, now
    else:
        t0 = now - seconds if since is None else _T0[0] + float(since) if _T0 else now - seconds
        t1, ref = now, now
    got = rec.frames(t0 - 0.5 / rec.fps, t1 + 0.5 / rec.fps)
    skipped = rec.skipped(t0 - 0.5 / rec.fps, t1 + 0.5 / rec.fps) if hasattr(rec, "skipped") else 0
    if not got and skipped:
        raise RuntimeError(f"no frames of {win.hex} in that interval: a pin covered the window (pins are never "
                           "recorded; clip(after=True) records the next seconds with them hidden)")
    if not got:
        raise RuntimeError(f"no frames of {win.hex} recorded in that interval yet (recording started "
                           f"{now - rec.started:.1f}s ago; use after=True to record the next seconds)")
    picked = _pick(got, frames, max(t0, got[0][0]), min(t1, got[-1][0]))
    return picked, ref, rec, skipped


@look_tool
def clip(window: str, seconds: float = 2, frames: int = 6, max_side: int = 900, since: float | None = None,
         after: bool = False, image: bool = True, format: str = "text") -> list:
    """Motion clip: what the window did over the last `seconds` (default 2), as ONE strip of `frames`
    small frames labelled with their time offset (-1.6 s ...) plus a text motion summary (changed box
    and share per frame pair; tracked objects' moves if track() learned kinds). deskpilot records each
    window you play/run/track/clip/record at ~10 fps for the last 10 s (plain input()/sequence() keep
    a running recorder alive but don't start one), so this costs no extra call. The first clip() of a
    window starts its recorder: use after=True there, or record() beforehand. after=True: record the NEXT `seconds` instead (send keys, then clip(after=True) = what moved).
    since=N: from t+N s (the clock on every result) to now. image=False: the text only (cheapest).
    format='json': {"frames": [offsets], "pairs": [{from, to, fraction, box}], "objects": [{name, id,
    from, to}]} (window px), the image (if any) as a second part."""
    win = xutil.resolve_window(window)
    picked, ref, rec, skipped = _clip_frames(win, seconds, frames, since, after)
    span = f"{picked[0][0] - ref:+.1f}…{picked[-1][0] - ref:+.1f} s"
    if format == "json":
        text = {"ok": True, "window": win.hex, "fps": rec.fps, "recorder_cpu": round(rec.cpu, 4),
                **motion_data(picked, ref), **({"skipped_for_pins": skipped} if skipped else {})}
    else:
        text = motion_text(picked, ref, (win.w, win.h),
                       f"clip of {win.hex} {win.title!r}: {len(picked)} frames {span} (recorder "
                       f"{rec.fps:g} fps, {rec.cpu * 100:.1f}% CPU); window px"
                       + (f"; {skipped} frames missing while a pin covered the window" if skipped else ""))
    if not image:
        return [text]
    from PIL import Image as PILImage
    imgs = [PILImage.fromarray(f[:, :, ::-1]) for _, f, _, _ in picked]
    data, note = vision.strip(imgs, [f"{t - ref:+.1f} s" for t, _, _, _ in picked], max_side=max_side)
    if isinstance(text, dict):
        return [{**text, "image": note}, Image(data=data, format="jpeg")]
    return [text + "\n" + note, Image(data=data, format="jpeg")]


@look_tool
def record(window: str, seconds: float = 5, fps: float = 10, max_side: int = 320) -> str:
    """Start (or restart) the background recording clip() reads: the last `seconds` (max 30) of window=
    at `fps` (max 30), frames shrunk to max_side px. play, run, track and clip start one by themselves
    (plain input/sequence don't, they only keep it alive); it stops after 60 s without calls on the window."""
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
        if r[:2] in ("w:", "s:"):
            return pointspec.parse_region(r, xutil.resolve_window(window) if window else None)
        parts = [int(float(p)) for p in r.replace(" ", "").split(",")]
        if len(parts) != 4:
            raise RuntimeError("region must be 'x,y,w,h' (or 'w:x,y,w,h' window-relative, 's:x,y,w,h' "
                               "screen), a monitor name, or 'screen'")
        return tuple(parts)  # type: ignore[return-value]
    w = xutil.resolve_window(window)
    _touch(w)
    return w.x, w.y, w.w, w.h


@look_tool
def windows(format: str = "text") -> str:
    """List open windows (id, workspace, app, geometry, title) and monitors. '*' marks the active window.
    format='json': {"monitors": [...], "workspace", "active", "windows": [{id, app, title, x, y, w, h, ...}]}."""
    aid = xutil.active_window_id()
    mons = xutil.monitors()
    lines = ["monitors: " + ", ".join(f"{n} {w}x{h}+{x}+{y}" for n, x, y, w, h in mons)]
    cur = None
    try:
        cur = xutil.run("xdotool", "get_desktop").strip()
        lines.append(f"current workspace: {cur}")
    except Exception:
        pass
    if format == "json":
        return {"ok": True, "display": xutil.current_display() or "desktop",
                "monitors": [{"name": n, "x": x, "y": y, "w": w, "h": h} for n, x, y, w, h in mons],
                "workspace": int(cur) if cur and cur.lstrip("-").isdigit() else None,
                "active": f"0x{aid:08x}" if aid else None,
                "windows": [{"id": w.hex, "workspace": w.desktop, "app": w.app, "title": w.title, "pid": w.pid,
                             "x": w.x, "y": w.y, "w": w.w, "h": w.h, "active": w.id == aid}
                            for w in xutil.list_windows()]}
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
    _refuse_viewer(win)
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
       depth: int | None = None, text_limit: int = 120, format: str = "text") -> str:
    """Accessibility tree of a window (and its app's open popups/menus/dialogs) as compact text:
    [ref] role "name" value=… (states); plain lines are text, '# ' headings. Refs last while the element does.
    query: case-insensitive search -> flat matches with @x,y centers (@? = no real position). root: a ref
    to expand only that subtree. interactive_only: just controls. coords: append @x,y. To click by
    name, act(text=) is one call; no tree (games, canvas): read_screen / screenshot(marks=True).
    format='json' with query=: {"matches": [{ref, role, name, x, y, states, in, where}]}; without query:
    {"tree": <the text>}."""
    with _A11Y_LOCK:
        if format == "json" and query:
            return _ui_matches(window, query, root)
        out = _ui(window, query, root, interactive_only, coords, max_lines, depth, text_limit)
        return {"ok": True, "tree": out} if format == "json" else out


def _ui_matches(window, query, root) -> dict:
    if root:
        acc, wid = a11y.REFS.get(root)
        return {"ok": True, "matches": [{**m, "where": "subtree"} for m in a11y.search(acc, wid, query, items=True)]}
    win = xutil.resolve_window(window)
    frame = a11y.find_frame(win)
    if frame is None:
        return {"ok": False, "error": f"no accessibility tree for {win.app!r} window {win.title!r} ({win.hex}); "
                                      "use read_screen() or screenshot(marks=True)", "window": win.hex}
    modals = a11y.modal_dialogs(frame, win.id)
    roots = [frame] + modals + [p for p in a11y.popups(frame) if p not in modals]
    out = []
    for i, r in enumerate(roots):
        where = "window" if i == 0 else "dialog" if r in modals else "popup"
        out += [{**m, "where": where} for m in a11y.search(r, win.id, query, items=True)]
    return {"ok": True, "window": win.hex, "matches": out}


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
        role: str | None = None, window: str | None = None, mark: int | None = None, verify: bool = True,
        format: str = "text", after: str | None = None, target: str | None = None) -> str | list[str | Image]:
    """Do something to ONE element, found by text= (its name/label), by mark= (a number from
    screenshot(marks=True)), by ref= (from ui()) or by target= (an object from objects(), in plain
    words: target='yellow button top right', 'GAME LOOP text', 'o12'; unsure = refused with candidates). act(text='Login') clicks the control named Login:
    accessibility tree first (exact name, else a unique partial match; role='button'/'link'/'entry'/
    'menuitem'… narrows it), then OCR'd text; several matches = refused with the candidates, nothing done.
    window= the app window (default active); the search covers its menus, popups and dialogs too.
    action: click (default) | double_click | right_click | hover | focus | set_text (replace a field's
    contents with value=) | type (append value=) | toggle | check | uncheck | expand | collapse | select
    | scroll_into_view | read (full text) | actions | <native action name>. With ref=, text= is still
    taken as the value (old form act(ref, 'set_text', text)).
    It then waits for the window to settle (<= 3 s) and returns AFTER: the title, the focused element and
    the elements that appeared/disappeared, with refs. Check the result there instead of screenshotting.
    verify=False: return at once, no AFTER. format='json': {"ok", "did", "title", "title_was", "focused",
    "appeared": [{ref, role, name}], "gone": [...], "after_s"}.
    after='change'|'shot'|'map' as in input(): adds a 'screen: ...' pixel-change line (the check for
    windows without a tree), plus a JPEG of the changed area or a text map of the window."""
    if after not in _AFTER_MODES:
        raise RuntimeError("after must be 'change', 'shot' or 'map'")
    js = format == "json"
    with _A11Y_LOCK:
        if not after:
            return _act_any(ref, action, text, value, role, window, mark, verify, js=js, target=target)
        look = (_win_of(a11y.REFS.get(ref)[1]) if ref is not None else _mark(mark, window)[0] if mark is not None
                else xutil.resolve_window(window))
        _refuse_viewer(look)
        xutil.focus_window(look)  # raised now, so the raise doesn't count as the action's change
        before = _grab_win(look)
        out = _act_any(ref, action, text, value, role, window, mark, verify, js=js, target=target)
    ch, line, mp, shot = _screen_after(look, before, after, settle=not verify)  # AFTER already waited
    if js:
        out = {**out, "screen": ch, **({"map": mp} if mp else {}), **({"shot": shot[0]} if shot else {})}
    else:
        out = "\n".join([out, line] + ([mp] if mp else []) + ([shot[0]] if shot else []))
    return [out, shot[1]] if shot else out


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
    _refuse_viewer(win)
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


def _act_any(ref, action, text, value, role, window, mark, verify, cap_s: float = 3.0, js: bool = False,
             target: str | None = None):
    a = action.lower().replace("-", "_")
    if sum(v is not None for v in (ref, mark, target)) > 1 or (ref is None and mark is None and target is None
                                                               and not text):
        raise RuntimeError("act needs one of text= (a name), target= (objects()), mark= (screenshot(marks=True)) "
                           "or ref= (ui())")
    content = value if value is not None else (text if ref is not None or target is not None else None)
    before: list | None = None
    if target is not None:
        win = xutil.resolve_window(window)
        _touch(win)
        before = _elements(win)
        title0 = xutil.window_name(win.id)
        o, conf = _target_obj(win, target, before)
        what = _obj_what(o, win)
        if o.ref and _ref_alive(o.ref):
            _refuse_viewer(win)
            res = f"{what} ({conf:.2f}): " + _act(o.ref, a, content)
            if a in _LOOKS:
                return {"ok": True, "did": a, "result": res} if js else res
        elif a in _LOOKS:
            raise RuntimeError(f"{what} has no accessibility element to {a}")
        else:
            res = f"{what} ({conf:.2f}): " + _point_act(win, *o.point, a, content, what)
    elif ref is not None:
        if a in _LOOKS:
            res = _act(ref, a, content)
            return {"ok": True, "did": a, "result": res} if js else res
        _, wid = a11y.REFS.get(ref)
        win = _win_of(wid)
        if verify:
            before = _elements(win)
        title0 = xutil.window_name(win.id)
        _refuse_viewer(win)
        res = _act(ref, a, content)
    elif mark is not None:
        win, m = _mark(mark, window)
        if verify:
            before = _elements(win)
        title0 = xutil.window_name(win.id)
        live = m.get("ref") and _ref_alive(m["ref"])
        what = f"mark {mark} {m['role']} {m['name']!r}"
        if live:
            _refuse_viewer(win)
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
            _refuse_viewer(win)
            res = f"{el.short} {el.name[:60]!r}: " + _act(el.ref(), a, content)
            if a in _LOOKS:
                return {"ok": True, "did": a, "result": res} if js else res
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
        return {"ok": True, "did": res, "status": _status()} if js else f"{res}; {_status()}"
    d = _after_data(win, before, title0, cap_s)
    return _after_json(res, d) if js else f"{res}\n{_after_text(d)}"


def _ref_alive(ref: str) -> bool:
    try:
        acc, _ = a11y.REFS.get(ref)
        st = acc.getState()
        return not st.contains(a11y.pyatspi.STATE_DEFUNCT)
    except Exception:
        return False


AFTER_LIMIT = 15


def _after_data(win: xutil.Win, before: list, title0: str, cap_s: float = 3.0) -> dict:
    """Wait until win settles, then: title, focused element, what appeared/disappeared in the tree."""
    t0 = time.monotonic()
    after: list = []
    appeared = gone = []
    tree = before is not None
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
            return {"after_s": round(time.monotonic() - t0, 1), "closed": True, "window": win.hex,
                    "status": _status()}
        after = _elements(win)
        appeared, gone = a11y.diff(before or [], after)
        if appeared or gone or xutil.window_name(win.id) != title0 or before is None:
            break
        if not before and not after and a11y.find_frame(win) is None:
            tree = False  # no accessibility tree (canvas, games, Electron): no tree change will
            break         # ever show, so a second quiet period only costs time
    focus = [e for e in after if e.focused]
    d = {"after_s": round(time.monotonic() - t0, 1), "closed": False, "title": xutil.window_name(win.id),
         "title_was": title0,
         "focused": ({"ref": focus[-1].ref(), "role": focus[-1].short, "name": focus[-1].name[:60]} if focus else None),
         "status": _status() if xutil.active_window_id() != win.id else None, "tree": tree}
    if before is not None:
        d["appeared"] = [{"ref": e.ref(), "role": e.short, "name": e.name[:60], "line": e.line(at=False)}
                         for e in appeared]
        d["gone"] = [{"role": e.short, "name": e.name[:40]} for e in gone]
    return d


def _after_text(d: dict) -> str:
    if d["closed"]:
        return f"AFTER {d['after_s']:.1f}s: window {d['window']} closed; {d['status']}"
    title, title0 = d["title"], d["title_was"]
    lines = [f"AFTER {d['after_s']:.1f}s: title {title!r}" + (f" (was {title0!r})" if title != title0 else "")]
    if d["focused"]:
        lines[0] += f"; focus {d['focused']['role']} {d['focused']['name']!r}"
    if d["status"]:
        lines[0] += f"; {d['status']}"
    if not d["tree"]:
        return lines[0]
    appeared, gone = d["appeared"], d["gone"]
    if not appeared and not gone:
        lines.append("no change in the accessibility tree")
    if appeared:
        lines.append(f"appeared ({len(appeared)}):")
        lines += ["  " + e["line"] for e in appeared[:AFTER_LIMIT]]
        if len(appeared) > AFTER_LIMIT:
            lines.append(f"  … {len(appeared) - AFTER_LIMIT} more (ui(query=) to search them)")
    if gone:
        shown = ", ".join(f"{e['role']} {e['name']!r}" for e in gone[:10])
        lines.append(f"gone ({len(gone)}): {shown}" + (" …" if len(gone) > 10 else ""))
    return "\n".join(lines)


def _after(win: xutil.Win, before: list, title0: str, cap_s: float = 3.0) -> str:
    return _after_text(_after_data(win, before, title0, cap_s))


def _after_json(did: str, d: dict) -> dict:
    out = {"ok": True, "did": did, **{k: v for k, v in d.items() if k != "tree"}}
    for e in out.get("appeared", []):
        e.pop("line", None)
    return out


def _point(target: xutil.Win | None, x: int | str | None, y: int | str | None,
           coords: str) -> tuple[int | None, int | None]:
    """x,y in screen pixels; coords='window' means relative to target's top-left. Per axis, a
    'w:'/'s:' string ('w:640') wins over coords; x='w:640,210' alone is a whole point."""
    if isinstance(x, str) and y is None and "," in x:
        return pointspec.parse_point(x, target)
    if x is None or y is None:
        return x, y
    if coords not in ("screen", "window") and not (isinstance(x, str) and isinstance(y, str)):
        raise RuntimeError("coords must be 'screen' or 'window'")

    def axis(v, ax):
        if isinstance(v, str):
            return pointspec.parse_axis(v, target, ax)
        if coords == "screen":
            return v
        if target is None:
            raise RuntimeError("coords='window' needs window=")
        return (target.x if ax == "x" else target.y) + v
    return axis(x, "x"), axis(y, "y")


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
MODIFIER_WAIT_S = 1.0  # how long input waits for a modifier held on the desktop to be released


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
    from the host): release it, after an unbound key, since a lone Alt release opens menu bars.
    The desktop gets up to MODIFIER_WAIT_S for the key to come up first (usually a shortcut ending)."""
    stuck = _held_modifiers()
    if stuck and not xutil.current_display():
        end = time.monotonic() + MODIFIER_WAIT_S
        while stuck and time.monotonic() < end:
            time.sleep(0.05)
            stuck = _held_modifiers()
    if stuck and not xutil.current_display():
        raise RuntimeError(f"{'+'.join(stuck)} is held down on the desktop (it would turn this input "
                           "into a shortcut); nothing sent, try again")
    if stuck:
        xutil.run("xdotool", "key", "F24", *(w for k in stuck for w in ("keyup", k)))


_RECENT: dict = {}  # window id -> deskpilot's last inputs there, drawn on the text map (textmap inputs=)


def _remember(win, kind, x, y, x2=None, y2=None, text=None) -> None:
    """Note a sent click/drag/type/key/scroll on win; typing lands where the last click was."""
    if win is None or kind not in ("click", "drag", "type", "key", "scroll"):
        return
    ring = _RECENT.setdefault(win.id, [])
    at = (x, y) if x is not None and y is not None else None
    if kind == "type" and at is None:
        at = next((e["at"] for e in reversed(ring) if e["kind"] == "click"), None)
    ring.append({"t": time.time(), "kind": kind, "at": None if kind == "key" else at,
                 "to": (x2, y2) if kind == "drag" else None, "text": text})
    del ring[:-8]


def _do_input(a: str, *, keys=None, text=None, x=None, y=None, x2=None, y2=None, button="left",
              count=1, direction="down", amount=3, window=None, hold_ms=xutil.HOLD_MS,
              coords="screen", find=None, mark=None, win: xutil.Win | None = None, target=None,
              to=None) -> str:
    """One raw input action with every safety check; shared by input() and sequence().
    win: window= already resolved (sequence() resolves it once for all its steps).
    target: an object (objects(), in words or 'o3'); to: where a drag ends (objects.parse_to)."""
    want = target  # below, `target` is the window
    if a == "mouse":
        mx, my = xutil.mouse_location()
        return f"pointer at {mx},{my}; {_status()}"
    if a not in ("key", "type", "click", "move", "scroll", "drag", "keydown", "keyup"):
        raise RuntimeError(f"unknown input action {a!r} (actions: key, type, click (count=2: double, "
                           "button='right'), move, scroll, drag, keydown, keyup, mouse)")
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
        _touch(target)  # keep a running recorder alive; plain input never starts a 10 fps one
    found = ""
    obj = None
    if want is not None:
        if a not in ("click", "move", "drag"):
            raise RuntimeError("target= works with click, move and drag")
        if target is None:
            raise RuntimeError("target= needs window= (the window the object is on); nothing sent")
        obj, conf = _target_obj(target, want)
        x, y = obj.point
        found = f" on {_obj_what(obj, target)} ({conf:.2f})"
    elif mark is not None:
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
    if to is not None:
        if a != "drag":
            raise RuntimeError("to= is where a drag ends: input('drag', target=..., to='down 300')")
        if target is None or x is None or y is None:
            raise RuntimeError("to= needs window= and a start (target= or x,y)")
        from . import objects as objlib
        x2, y2, _how = objlib.parse_to(to, target, (x, y), src=obj, objs=objlib.last(target),
                                       find=lambda q: _detect_objs(target))
    if a in ("click", "drag") and (x is None or y is None):
        raise RuntimeError(f"{a} needs x and y (or find= / mark=)")
    if target is not None:
        if pointer and x is None:  # scroll/move without coords: middle of the target window
            x, y = target.x + target.w // 2, target.y + target.h // 2
    elif x is not None and y is not None:
        target = xutil.window_at(x, y)  # current workspace only; pass window= to be sure
    _refuse_viewer(target)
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
    note = ""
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
        if "\\n" in text and "\n" not in text:  # typed as-is, but models often mean Enter by it
            note = ("; note: text has a literal \\n (backslash, n), typed as 2 characters, not Enter; for "
                    "Enter put a real newline in text or use key 'Return'")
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
    _remember(target, a, x, y, x2, y2, text if a == "type" else keys)
    went = f"; went to {target.title!r}" if target is not None and not window else ""
    at = f" at {pointspec.fmt(x, y, target)}{found}" if a in ("click", "move") else ""
    if a == "drag":
        at = f" {pointspec.fmt(x, y, target)} -> {pointspec.fmt(x2, y2, target)}"
        if obj is not None:  # its remembered box follows it, so its id keeps working
            from . import objects as objlib
            objlib.moved(target, obj, x2 - x, y2 - y)
            at = f"{found}{at}"
    return f"{a}{at} ok{went}{note}"


@tool
def input(action: str, keys: str | None = None, text: str | None = None, x: int | str | None = None,
          y: int | str | None = None, x2: int | str | None = None, y2: int | str | None = None,
          button: str = "left",
          count: int = 1, direction: str = "down", amount: int = 3, window: str | None = None,
          hold_ms: int = xutil.HOLD_MS, coords: str = "screen", find: str | None = None,
          mark: int | None = None, after: str | None = None, target: str | None = None,
          to: str | None = None) -> str | list[str | Image]:
    """Raw keyboard/mouse (to click a control by name, act(text=) is simpler). ALWAYS pass window=
    (id/'pid:N'/title): it is focused and verified before anything is sent, and pointer coords must lie
    on it. Keys/text are refused if they would land in Claude's own terminal. action:
    key (keys='ctrl+l', 'enter', several space-separated; count repeats) | keydown / keyup (held until
    keyup) | type (text=; a real newline in text presses Enter, a backslash followed by n is typed as
    those 2 characters) | click (x,y, find= or mark=; button left/right/middle; count=2
    double) | move | scroll (direction up/down/left/right, amount notches, optional x,y) | drag (x,y ->
    x2,y2) | mouse (report pointer position).
    find='Save': the element of that name in the tree (as act(text=)), else OCR'd text. mark=12: a
    number from screenshot(marks=True). target= (click, move, drag): an object from objects() in plain
    words or by id: target='yellow button top right' | 'GAME LOOP text' | 'o3' (unsure = refused with
    candidates, nothing sent). to= where a drag ends (a real mouse drag, grabbed at the object's
    centre or its label): 'down 300' | 'left 200, up 50' (px) | 'o7' | 'below CHARACTERS' |
    'right of o5' | 'w:800,400' | 's:2700,400'. The result echoes what was hit.
    hold_ms: how long keys/buttons stay down (default 60, for apps
    that poll per frame). coords='window': int x,y relative to window='s top-left. x/y/x2/y2 also take
    prefixed strings that never get confused: x='w:640', y='w:210' (window px) or 's:2560' (screen px);
    results print points as 'w:640,210 (s:2560,210)'.
    after='change' (needs window=): wait for the window to settle (<= 3 s), then add 'screen: no visible change' or
    'screen: changed WxH at X,Y (N% of window)' | 'shot': that plus a small JPEG of just the changed
    area | 'map': that plus a text map of the window (instead of a screenshot to check the result)."""
    a = action.lower()
    if after not in _AFTER_MODES:
        raise RuntimeError("after must be 'change', 'shot' or 'map'")
    win = xutil.resolve_window(window) if window and a not in ("mouse", "keyup") else None
    look = before = None
    if after and a not in ("mouse", "keyup"):
        if win is None:
            raise RuntimeError("after= needs window= (the window to watch); nothing sent")
        look = win
        if a != "move":  # raised now (_do_input would anyway), so the raise isn't the change
            _refuse_viewer(look)
            xutil.focus_window(look)
        before = _grab_win(look)
    out = _do_input(a, keys=keys, text=text, x=x, y=y, x2=x2, y2=y2, button=button,
                    count=count, direction=direction, amount=amount, window=window, hold_ms=hold_ms,
                    coords=coords, find=find, mark=mark, win=win, target=target, to=to)
    time.sleep(0.02)  # let the action land so _status() reports the window it leaves focused
    lines = []
    shot = None
    if look is not None:
        _, line, mp, shot = _screen_after(look, before, after)
        lines = [line] + ([mp] if mp else []) + ([shot[0]] if shot else [])
    # window= was focused and verified before anything was sent (move doesn't focus it)
    notice = _focus_notice(win, a) if win is not None and a != "move" else ""
    text_out = "\n".join([f"{out}; {_status()}{notice}"] + lines)
    return [text_out, shot[1]] if shot else text_out


_VIEWER: list = []  # the open viewer.Viewer, if any
_VIEWER_LOCK = threading.Lock()


def _refuse_viewer(win) -> None:
    """deskpilot never drives its own live view window."""
    if win is None:
        return
    v = _VIEWER[0] if _VIEWER else None
    title = getattr(win, "title", "") or ""
    if (v is not None and win.pid and win.pid == v.pid) or (title.startswith("deskpilot sandbox :")
                                                            and title.endswith("(view only)")):
        raise RuntimeError("refusing: that is deskpilot's view-only mirror of the sandbox; target the app "
                           "itself (on the sandbox display)")


def _viewer_show(view_display: str | None = None) -> str:
    from . import viewer
    sb = procs.SANDBOX
    if sb is None or sb.popen.poll() is not None:
        raise RuntimeError("no sandbox is running: display(action='sandbox') first")
    with _VIEWER_LOCK:
        v = _VIEWER[0] if _VIEWER else None
        if v is not None and v.alive and v.src == sb.display:
            return f"the live view of {sb.display} is already open ({v.frames} frames shown)"
        if v is not None:
            v.stop("replaced")
        w, h = (int(n) for n in sb.size.split("x"))
        desk = view_display or os.environ.get("DISPLAY", "")
        v = viewer.Viewer(sb.display, (w, h), view_display=desk)
        _VIEWER[:] = [v]
    return (f"live view of sandbox {sb.display} open on your desktop as {viewer.TITLE.format(disp=sb.display)!r}: "
            f"{v.out[0]}x{v.out[1]} at ~{v.fps:g} fps, view only (it never takes focus; deskpilot never "
            "drives it). display(action='hide') closes it.")


def _viewer_hide(why: str) -> str:
    with _VIEWER_LOCK:
        v = _VIEWER.pop() if _VIEWER else None
    if v is None:
        return "no live view open"
    c = v.cpu()
    v.stop(why)
    return (f"live view closed after {v.frames} frames; it used {c['total'] * 100:.0f}% of one core "
            f"(grab {c['grab_thread'] * 100:.0f}%, window {c['viewer_process'] * 100:.0f}%)")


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
    show: a small view-only window on your real desktop mirroring the sandbox live (~12 fps, <= 960 px
      wide; it never takes focus and deskpilot never sends it input); works mid-play/run | hide: close it
      (it also closes when the sandbox stops).
    A sandbox has no window manager: windows get no frames, minimize/maximize aren't available. Apps
    launched there get their own D-Bus session bus and X11-only settings (see window(launch)); ui()/act()
    still work. The result says so if the private bus couldn't start."""
    a = action.lower()
    if a == "status":
        sb = procs.SANDBOX
        cur = xutil.current_display()
        v = _VIEWER[0] if _VIEWER and _VIEWER[0].alive else None
        return (f"driving {'sandbox ' + cur if cur else 'the desktop'}; sandbox: "
                + (sb.describe() if sb and sb.popen.poll() is None else "none")
                + (f"; live view open ({v.frames} frames)" if v else ""))
    if a == "show":  # look-only: fine mid-play/run
        return _viewer_show()
    if a == "hide":
        return _viewer_hide("hidden")
    with _control():  # switching displays under a running call would retarget its input
        return _display(a, action, size, visible)


def _display(a: str, action: str, size: str | None, visible: bool) -> str:
    if a == "stop":
        _viewer_hide("sandbox stopped")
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


def _framer(window: str | None):
    """frame() -> (rect, pixels) of window= now (or the whole screen), for polling loops: the window is
    resolved once (a full window-list scan) and then followed by id with one cheap geometry query per
    frame; if that fails (window closed or replaced) it is resolved again, which raises if it's gone."""
    if not window:
        return lambda: _frame(None)
    win = [xutil.resolve_window(window)]

    def frame():
        try:
            rect = tuple(xutil.geometry(win[0].id))
        except Exception:
            win[0] = xutil.resolve_window(window)
            rect = (win[0].x, win[0].y, win[0].w, win[0].h)
        return rect, vision.grab(rect)
    return frame


def _changed_cells(a, b) -> int:
    """8x8-pixel cells that differ visibly between two reduced frames."""
    return ImageChops.difference(a, b).point(lambda p: 255 if p > 12 else 0).histogram()[255]


STABLE_HOT_TICKS = 3     # a cell that changed between this many frame pairs is a looping animation
STABLE_HOT_SHARE = 0.10  # ... ignored by until=stable while such cells cover at most this share


class _Stable:
    """until=stable on 8x8-cell grayscale frames: quiet once no more than a small tolerance (0.25% of
    the cells, at least 8: a caret, a spinner) differs from the frame where the quiet period began.
    Cells that keep changing frame after frame (a playing video, a ticking timer, a PiP overlay) are
    a persistent animation: once a cell changed in STABLE_HOT_TICKS frame pairs, and while all such
    cells together cover <= STABLE_HOT_SHARE of the window, they no longer restart the quiet period.
    Any change elsewhere (a page load, a dialog) still does, as does a big area that keeps changing."""

    def __init__(self):
        self.rect = self.base = self.prev = self.hot = None
        self.since = 0.0

    def update(self, rect, img, now: float) -> float:
        """Feed a frame; returns how long (s) the window has been quiet."""
        import numpy as np
        small = np.asarray(img.convert("L").reduce(8), np.int16)
        if self.rect != rect or self.base is None or self.base.shape != small.shape:
            self.rect, self.base, self.prev, self.since = rect, small, small, now
            self.hot = np.zeros(small.shape, np.uint16)
            return 0.0
        self.hot += np.abs(small - self.prev) > 12  # per cell: frame pairs it changed in
        self.prev = small
        changed = np.abs(small - self.base) > 12
        hot = self.hot >= STABLE_HOT_TICKS
        if hot.sum() <= small.size * STABLE_HOT_SHARE:
            changed &= ~hot
        if int(changed.sum()) > max(8, small.size // 400):
            self.base, self.since = small, now
        return now - self.since


CHANGE_DIFF = 24  # screen_change: a pixel changed when a channel moved by more than this
CHANGE_CELL = 16  # ... changed pixels are grouped by touching CHANGE_CELL-px cells


def screen_change(win, before_img, after_img) -> dict | None:
    """What changed in win between two grabs of it (before/after an action): {"box": [x, y, w, h] in
    screen px around all of it, "frac": share of the window's 16x16-px cells that changed}, or None
    for no visible change. Noise is no change: a blinking text caret (a patch <= 4 px thin and <= 40 px
    long, far below 0.05% of a window) and specks of <= 4 pixels. Grabs of different sizes (the
    window was resized) are a change of the whole window."""
    import numpy as np
    if before_img.size != after_img.size:
        return {"box": [win.x, win.y, win.w, win.h], "frac": 1.0}
    diff = np.abs(np.asarray(before_img.convert("RGB"), np.int16) - np.asarray(after_img.convert("RGB"), np.int16))
    mask = diff.max(axis=2) > CHANGE_DIFF
    if not mask.any():
        return None
    h, w = mask.shape
    c = CHANGE_CELL
    gh, gw = -(-h // c), -(-w // c)
    full = np.zeros((gh * c, gw * c), bool)
    full[:h, :w] = mask
    cells = full.reshape(gh, c, gw, c).any(axis=(1, 3))
    seen = np.zeros_like(cells)
    keep = np.zeros_like(cells)
    for r0, q0 in zip(*np.nonzero(cells)):  # each group of touching changed cells
        if seen[r0, q0]:
            continue
        seen[r0, q0] = True
        group, stack = [], [(r0, q0)]
        while stack:
            r, q = stack.pop()
            group.append((r, q))
            for rr in range(max(0, r - 1), min(gh, r + 2)):
                for qq in range(max(0, q - 1), min(gw, q + 2)):
                    if cells[rr, qq] and not seen[rr, qq]:
                        seen[rr, qq] = True
                        stack.append((rr, qq))
        rs, qs = [g[0] for g in group], [g[1] for g in group]
        ys, xs = np.nonzero(full[min(rs) * c:(max(rs) + 1) * c, min(qs) * c:(max(qs) + 1) * c])
        bw, bh = int(xs.max() - xs.min()) + 1, int(ys.max() - ys.min()) + 1
        if len(xs) <= 4 or (min(bw, bh) <= 4 and max(bw, bh) <= 40):
            continue  # a speck or a caret
        for g in group:
            keep[g] = True
    if not keep.any():
        return None
    ys, xs = np.nonzero((full & np.repeat(np.repeat(keep, c, 0), c, 1))[:h, :w])
    x0, y0 = int(xs.min()), int(ys.min())
    return {"box": [win.x + x0, win.y + y0, int(xs.max()) - x0 + 1, int(ys.max()) - y0 + 1],
            "frac": round(float(keep.sum()) / cells.size, 4)}


def _change_line(ch: dict | None) -> str:
    if ch is None:
        return "screen: no visible change"
    x, y, w, h = ch["box"]
    p = ch["frac"] * 100
    pct = f"{p:.0f}" if p >= 10 else f"{p:.1f}" if p >= 0.1 else "<0.1"
    return f"screen: changed {w}x{h} at {x},{y} ({pct}% of window)"


_AFTER_MODES = (None, "change", "shot", "map")
AFTER_PAD = 40  # after='shot': px of context around the changed box


def _grab_win(win: xutil.Win):
    osd.hide()  # the indicator must not count as a change
    return vision.grab((win.x, win.y, win.w, win.h))


def _map_objects(win: xutil.Win, img) -> tuple[list | None, list | None]:
    """(objects.detect() of win, the OCR lines it used) for the text map, so it OCRs once; (None, None)
    if that module is missing or fails."""
    try:
        from . import objects
    except ImportError:
        return None, None
    try:
        lines = vision.ocr_lines((win.x, win.y, win.w, win.h), img=img)
        with _A11Y_LOCK:
            return objects.detect(win, img=img, lines=lines), lines
    except Exception:
        return None, None


def _screen_after(win: xutil.Win, before, after: str, settle: bool = True):
    """after= of input()/act(): once win settled (<= 3 s), (change, 'screen: ...' line, text map or None,
    (note, JPEG Image) or None) for after='change' | 'shot' | 'map'."""
    if settle:
        try:
            _wait("stable", window=win.hex, timeout=3, quiet_ms=300)
        except RuntimeError:
            pass
    try:
        win = _win_of(win.id)
    except Exception:
        return None, "screen: the window closed", None, None
    img = _grab_win(win)
    ch = screen_change(win, before, img)
    line, mp, shot = _change_line(ch), None, None
    if after == "map":
        try:
            from . import textmap
            objs, lines = _map_objects(win, img)
            mp = textmap.text_map((win.x, win.y, win.w, win.h), img=img, ocr_lines=lines, objects=objs,
                                  inputs=list(_RECENT.get(win.id, ())))
        except Exception as e:  # the input was sent: report, don't fail the call
            mp = f"map: unavailable ({type(e).__name__}: {e})"
    elif after == "shot":
        rect = (win.x, win.y, win.w, win.h)
        if ch is not None and ch["box"][2] * ch["box"][3] <= 0.6 * win.w * win.h:
            bx, by, bw, bh = ch["box"]
            x0, y0 = max(win.x, bx - AFTER_PAD), max(win.y, by - AFTER_PAD)
            x1, y1 = min(win.x + win.w, bx + bw + AFTER_PAD), min(win.y + win.h, by + bh + AFTER_PAD)
            rect = (x0, y0, x1 - x0, y1 - y0)
            img = img.crop((x0 - win.x, y0 - win.y, x1 - win.x, y1 - win.y))
        data, note = vision.screenshot(rect, max_side=640, img=img)
        shot = (note, Image(data=data, format="jpeg"))
    return ch, line, mp, shot


def _focus_elsewhere(win: xutil.Win, also: int | None = None) -> xutil.Win | None:
    """Another app's window that has focus instead of win (win's own dialogs and new windows, and
    window id `also`, don't count: the status line shows them), else None."""
    try:
        aid = xutil.active_window_id()
        if not aid or aid in (win.id, also):
            return None
        w = _win_of(aid)
    except Exception:
        return None
    if (w.pid == win.pid) if (w.pid and win.pid) else (bool(w.wm_class) and w.wm_class == win.wm_class):
        return None
    return w


def _focus_notice(win: xutil.Win, a: str) -> str:
    """input(): where focus is when it ended up on another app. Nothing says when it moved (type_text
    doesn't recheck focus between keys, and our own key or click may have moved it: alt+tab, a link
    opening another app, a file chooser), so the notice claims neither."""
    w = _focus_elsewhere(win)
    if w is None:
        return ""
    keys = ("; if it moved during the input, keys may have landed there"
            if a in ("key", "type", "keydown") else "")
    return f"; focus is now on {w.title!r} ({w.wm_class or '?'}), not on window={keys}"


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
    seen = None  # text: the last OCR'd frame (rect, digest)
    frame = _framer(window) if u in ("text", "no_text", "stable") else None
    stable = _Stable()
    while True:
        keylock.check()  # a mouse shake cancels the call waiting here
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
            rect, img = frame()
            sig = (rect, hashlib.blake2b(img.tobytes(), digest_size=16).digest())
            if sig != seen:  # unchanged pixels can't change the answer: OCR only new frames
                seen = sig
                hits = vision.match(vision.ocr_lines(rect, img=img), text)
                if u == "text" and hits:
                    got = f"{text!r} at {hits[0][0]},{hits[0][1]}"
                elif u == "no_text" and not hits:
                    got = f"{text!r} gone"
        else:  # stable: see _Stable (carets, spinners and small looping animations don't count)
            rect, img = frame()
            if stable.update(rect, img, now) >= quiet_ms / 1000:
                got = f"no change for {quiet_ms:g}ms"
        if got:
            return f"{got} after {now - t0:.2f}s"
        left = deadline - time.monotonic()
        if left <= 0:
            raise RuntimeError(f"timed out after {timeout:g}s waiting for {u} {target or text or ''!r}")
        time.sleep(min(0.02 if u in ("text", "no_text") else 0.03, left))


@look_tool
def wait(until: str, target: str | None = None, text: str | None = None, window: str | None = None,
         timeout: float = 10, quiet_ms: float = 300, format: str = "text",
         after: str | None = None) -> str | list[str | Image]:
    """Block until a condition holds; returns as soon as it does (use instead of fixed sleeps). until:
    window (target: id/'pid:N'/title appears) | gone (target window closes, or 'pid:N' exits) |
    title (window='s title contains text=, any case: the fastest check that a browser page loaded) |
    stable (window='s pixels stop changing for quiet_ms, default 300; a caret/spinner doesn't count:
      page finished loading/rendering) |
    text (OCR finds text= in window=, or the whole screen) | no_text (it disappears).
    window/gone/title poll every ~30 ms, text/stable every new frame. Errors once timeout seconds pass.
    format='json': {"ok", "until", "what", "after_s"} ({"ok": false, "error"} on timeout).
    after='change'|'shot'|'map' (needs window=): as in input(), compared to when wait() started."""
    if after not in _AFTER_MODES:
        raise RuntimeError("after must be 'change', 'shot' or 'map'")
    look = before = None
    if after:
        if not window:
            raise RuntimeError("after= needs window= (the window to watch); nothing sent")
        look = xutil.resolve_window(window)
        before = _grab_win(look)
    win = None
    if window and format != "json":  # window= active now: say so if another app takes focus meanwhile
        try:
            win = xutil.resolve_window(window)
            win = win if xutil.active_window_id() == win.id else None
        except Exception:
            win = None  # _wait reports a missing window itself
    got = _wait(until, target, text, window, timeout, quiet_ms)
    ch, line, mp, shot = (_screen_after(look, before, after, settle=until.lower() != "stable")
                          if look is not None else (None, None, None, None))
    if format == "json":
        what, _, secs = got.rpartition(" after ")
        out = {"ok": True, "until": until.lower(), "what": what, "after_s": float(secs.rstrip("s") or 0)}
        return {**out, "screen": ch, **({"map": mp} if mp else {})} if look is not None else out
    # until=window: the window it waited for taking focus is the expected outcome, not news
    also = int(got.split()[1], 16) if until.lower() == "window" else None
    w = _focus_elsewhere(win, also) if win is not None else None
    # wait() sends nothing; an input call running alongside reports where its own keys went
    notice = (f"; focus moved to {w.title!r} ({w.wm_class or '?'}) during the wait (not by this wait: "
              "it sends no input)") if w else ""
    lines = ([line] + ([mp] if mp else []) + ([shot[0]] if shot else [])) if look is not None else []
    text_out = "\n".join([f"{got}; {_status()}{notice}"] + lines)
    return [text_out, shot[1]] if shot else text_out


def _expect_before(expect: str, wid: str | None, focus: bool = False):
    """What a sequence step's expect needs captured before the step (the window pixels for 'change').
    focus: the step will focus the window: do it first, so its raise isn't counted as the change."""
    kind = str(expect).split(":", 1)[0]
    if kind not in ("change", "title", "text") or (kind != "change" and ":" not in str(expect)):
        raise RuntimeError("expect must be 'change' | 'title:<text>' | 'text:<text>'")
    if kind == "change":
        if not wid:
            raise RuntimeError("expect 'change' needs window=")
        w = xutil.resolve_window(wid)
        if focus:
            _refuse_viewer(w)
            xutil.focus_window(w)
        return _grab_win(w)  # without deskpilot's own indicator (osd), which the step shows
    return None


def _expect_check(expect: str, wid: str | None, before) -> tuple[bool, str]:
    """(met, what) for a sequence step's expect, after the step ran."""
    kind, _, arg = str(expect).partition(":")
    if kind == "change":
        try:
            _wait("stable", window=wid, timeout=3)
        except RuntimeError:
            pass  # still moving after 3 s: compare what is there
        w = xutil.resolve_window(wid)
        ch = screen_change(w, before, _grab_win(w))
        if not ch:
            return False, "none"
        bx, by, bw, bh = ch["box"]
        return True, f"changed {bw}x{bh} at {bx},{by}"
    if kind == "title":
        t = xutil.resolve_window(wid).title
        return arg.lower() in t.lower(), f"title {t!r}"
    w = xutil.resolve_window(wid) if wid else None
    rect = (w.x, w.y, w.w, w.h) if w else _rect(None, "screen")
    osd.hide()  # its "typing ..." text must not match
    hits = vision.match(vision.ocr_lines(rect), arg)
    return bool(hits), f"{arg!r} at {hits[0][0]},{hits[0][1]}" if hits else f"{arg!r} not found"


_STEP_KEYS = {"keys", "text", "x", "y", "x2", "y2", "button", "count", "direction", "amount", "hold_ms",
              "find", "coords", "mark", "target", "to"}
_WAIT_KEYS = {"ms", "until", "target", "text", "timeout", "quiet_ms"}


@tool
def sequence(steps: list[dict], window: str | None = None, coords: str = "screen",
             max_side: int = 1400, shot_side: int = 640, after: str | None = None) -> list:
    """Run several steps in one call with exact timing, and get every snapshot back as ONE image strip
    (far cheaper than a screenshot per step). Stops at the first failing step and reports it.
    window= (id/'pid:N'/title) is the target of every step, focused and verified as in input();
    coords='window' makes int x,y window-relative; x/y/x2/y2 also take 'w:640' (window px) or 's:2560'
    (screen px). Each step is a dict with "do" plus input() params:
      {"do": "click", "x": 200, "y": 300} | {"do": "click", "find": "Save"} | {"do": "click", "mark": 12} |
      {"do": "key", "keys": "Escape"} | {"do": "type", "text": "hi"} | {"do": "scroll", ...} |
      {"do": "drag", ...} | {"do": "move", ...} | {"do": "drag", "target": "GAME LOOP text", "to": "down 300"} |
      {"do": "wait", "until": "title", "text": "Results"} | {"do": "wait", "until": "stable"} |
      {"do": "wait", "until": "text", "text": "Done", "timeout": 5} | {"do": "wait", "ms": 500} |
      {"do": "shot", "label": "after click"} (snapshot of the window, or the screen) |
      {"do": "check"} (fail unless the window still exists, and is the same window).
    Fallbacks: any step may carry "expect": "change" (the window's pixels changed) | "title:<text>" |
    "text:<text>" (OCR finds it), and "else": [plain steps]. If the expectation fails after the step,
    the else steps run once and expect is checked again; still failing stops the sequence. Plan them up
    front instead of a screenshot to find out. A paste with a fallback click+paste:
      {"do": "key", "keys": "ctrl+v", "expect": "change",
       "else": [{"do": "click", "x": 640, "y": 400}, {"do": "key", "keys": "ctrl+v"}]}
    Prefer until= waits to fixed ms: they return the moment the condition holds (wait() lists them;
    after Enter in a browser: until "title" or "stable"). key/type steps already wait for focus.
    after='change'|'shot'|'map' (needs window=): as in input(), once at the end, even after a failed step.
    Returns the step log and the strip."""
    if after not in _AFTER_MODES:
        raise RuntimeError("after must be 'change', 'shot' or 'map'")
    log, frames, labels = [], [], []
    failed = None
    win0 = xutil.resolve_window(window) if window else None
    wid = win0.hex if win0 else None  # waits and shots follow this exact window
    before = None
    if after:
        if win0 is None:
            raise RuntimeError("after= needs window= (the window to watch); nothing sent")
        _refuse_viewer(win0)
        xutil.focus_window(win0)  # raised now, so the raise doesn't count as the change
        before = _grab_win(win0)

    def one(i, st, do) -> str:
        """Run one plain step; its log line."""
        if do == "wait":
            extra = set(st) - _WAIT_KEYS - {"do", "label"}
            if extra:
                raise RuntimeError(f"unknown keys {sorted(extra)}")
            if "until" in st:
                got = _wait(st["until"], st.get("target"), st.get("text"), wid, st.get("timeout", 10),
                            st.get("quiet_ms", 300))
                return f"{i}: wait {got}"
            keylock.sleep(float(st.get("ms", 300)) / 1000)  # a mouse shake cuts it short
            return f"{i}: wait {st.get('ms', 300)}ms"
        if do == "shot":
            osd.hide()
            w = xutil.resolve_window(wid) if wid else None
            rect = (w.x, w.y, w.w, w.h) if w else _rect(None, "screen")
            img = vision.grab(rect)
            img.thumbnail((shot_side, shot_side))
            frames.append(img)
            labels.append(f"{i}: {st.get('label', 'shot')}")
            return f"{i}: shot"
        if do == "check":
            w = xutil.resolve_window(window)
            if win0 and w.id != win0.id:
                raise RuntimeError(f"window changed: {win0.hex} -> {w.hex}")
            return f"{i}: check ok, {w.hex} alive"
        extra = set(st) - _STEP_KEYS - {"do", "label"}
        if extra:
            raise RuntimeError(f"unknown keys {sorted(extra)}")
        kw = {k: v for k, v in st.items() if k in _STEP_KEYS}
        kw.setdefault("coords", coords)
        line = f"{i}: " + _do_input(do, window=window, win=win0, **kw)
        time.sleep(0.02)  # let the app take the input before the next step
        return line

    for i, st in enumerate(steps):
        keylock.check()  # a mouse shake: no further steps
        do = str(st.get("do", "")).lower()
        t_step = time.perf_counter()
        try:
            expect, alt = st.get("expect"), st.get("else")
            if alt is not None and not expect:
                raise RuntimeError("'else' needs 'expect'")
            if expect is None:
                log.append(one(i, st, do))
            else:
                if any(k in e for e in (alt or []) for k in ("expect", "else")):
                    raise RuntimeError("'else' steps are plain steps: no nested expect/else")
                plain = {k: v for k, v in st.items() if k not in ("expect", "else")}
                before = _expect_before(expect, wid, focus=do not in ("wait", "shot", "check", "move"))
                line = one(i, plain, do)
                ok, what = _expect_check(expect, wid, before)
                line += f"; expect {expect}: {what}"
                if not ok and alt:
                    for j, e in enumerate(alt):
                        one(f"{i}.{j}", e, str(e.get("do", "")).lower())
                    ok, what = _expect_check(expect, wid, before)
                    line += f" → else ({len(alt)} steps) → {what}"
                log.append(line)
                if not ok:
                    raise RuntimeError(f"expect {expect} not met" + (" after else" if alt else ""))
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
    if before is not None:
        _, line, mp, shot = _screen_after(win0, before, after)
        out[0] += "\n" + "\n".join([line] + ([mp] if mp else []) + ([shot[0]] if shot else []))
        if shot:
            out.append(shot[1])
    return out


@look_tool
def read_screen(window: str | None = None, region: str | None = None, find: str | None = None,
                format: str = "text", map: bool = False) -> str:
    """OCR fallback for apps without an accessibility tree (games, Electron, canvas, remote desktops).
    Returns lines 'x,y  text' where x,y is the text's center in SCREEN px — clickable via input(); with
    window= a first line '# screen px; window origin X,Y (w:x = x-X, w:y = y-Y)' gives the window mapping.
    window: id/title/app (default active). region: 'x,y,w,h' | 'w:x,y,w,h' (window px) | 's:x,y,w,h' |
    monitor name | 'screen' (overrides window).
    find: only return lines containing this text. format='json': {"lines": [{"x", "y", "text"}], "region"}.
    map=True: instead a ~120-column text map of the layout (text where it is, [buttons] _fields_,
    # strokes/icons, ░ fills/images, blank = empty background): where things and free space are,
    without a screenshot. Of a window: objects as ┌o12 label┐ boxes, deskpilot's recent inputs there
    (✕ click, ●··➜ drag, ⌨ typed), window-px (w:) rulers; of a region: screen-px rulers.
    format='json': {"map", "region"}."""
    if map and find:
        raise RuntimeError("map=True shows the whole layout; find= is for the lines (pick one)")
    osd.hide()
    rect = _rect(window, region)
    if map:
        from . import textmap
        els = img = objs = lines = recent = win = None
        if not region:
            with contextlib.suppress(Exception):
                win = xutil.resolve_window(window)
        if win is not None:   # a window: its objects as boxes, deskpilot's inputs there, window-px rulers
            img = vision.grab(rect)
            (objs, lines), recent = _map_objects(win, img), list(_RECENT.get(win.id, ()))
            if objs is None:
                with _A11Y_LOCK:
                    with contextlib.suppress(Exception):
                        els = _elements(win)
        text = textmap.text_map(rect, img=img, ocr_lines=lines, elements=els, objects=objs, inputs=recent)
        return {"ok": True, "region": list(rect), "map": text} if format == "json" else text
    if format == "json":
        lines = vision.ocr_lines(rect)
        if find:
            lines = vision.match(lines, find)
        return {"ok": True, "region": list(rect), "lines": [{"x": x, "y": y, "text": t} for x, y, t in lines]}
    out = vision.ocr(rect, find=find)
    if window and not region:  # text keeps 'x,y  text' (screen px); a comment line gives the window mapping
        out = f"# screen px; window origin {rect[0]},{rect[1]} (w:x = x-{rect[0]}, w:y = y-{rect[1]})\n" + out
    return out


@look_tool
def screenshot(window: str | None = None, region: str | None = None, max_side: int = 1024,
               gray: bool = False, grid: int = 0, quality: int = 70, marks: bool = False) -> list:
    """Downscaled JPEG of a window/region: for what the tree can't show (layout, canvas, popups
    outside it). To see what an input/act did, pass after='change'|'map'|'shot' on THAT call instead
    of calling this afterwards; objects(window) / read_screen(map=True) show the layout as text.
    marks=True: numbered boxes on every clickable thing (tree controls, plus OCR'd text where the tree
    has nothing or bogus positions: extension popups, canvas) and a legend '12 button "Login"'; then
    act(mark=12) / input('click', mark=12), no coordinates. Marks last until the next marked
    screenshot of that window; the shot includes the app's open popups.
    Cost ≈ w*h/750 tokens (1024x576 ≈ 790; max_side=640 ≈ 300). Crop with region='x,y,w,h' to see
    detail cheaply (region='w:x,y,w,h' is window-relative, 's:x,y,w,h' or plain = screen). grid=100 overlays labeled lines every 100 screen px."""
    osd.hide()
    if marks:
        with _A11Y_LOCK:
            data, note = _marked_shot(window, region, max_side, gray, quality)
        return [note, Image(data=data, format="jpeg")]
    rect = _rect(window, region)
    data, note = vision.screenshot(rect, max_side=max_side, gray=gray, grid=grid, quality=quality)
    if window and not region:
        note += (f"; window origin {rect[0]},{rect[1]}: w:x = screen_x - {rect[0]}, "
                 f"w:y = screen_y - {rect[1]} (pass 'w:..' or 's:..' strings to input)")
    return [note, Image(data=data, format="jpeg")]


OBJECTS_LIMIT = 150  # objects() lines listed (query= finds the rest)


@look_tool
def objects(window: str | None = None, query: str | None = None, format: str = "text") -> str:
    """Everything on a window as named objects, one line each:
    'o3 shape "GAME LOOP" yellow  w:640,210 120x40  center' (id, kind, label, colour, centre in window
    px, size, where in a 3x3 grid of the window). Merges the accessibility tree, OCR'd text blocks and
    ink (shapes, notes, images, icons: what differs from the background); text inside a shape is its
    label. Then act(target='o3') or input('drag', window=..., target='o3', to='down 300'); targets also
    work in plain words without this call: target='yellow button top right', 'GAME LOOP text'.
    Ids last until the window's next objects() (or a target= given in words, which detects afresh).
    query='yellow button top right': how that target resolves (best + candidates with scores; under
    0.6, or a runner-up within 0.1, a target= is refused). format='json': {"objects": [{id, kind, label,
    color, box (screen px), at (w: point), where, source}]}."""
    from . import objects as objlib
    win = xutil.resolve_window(window)
    t0 = time.perf_counter()
    objs = _detect_objs(win)
    ms = objlib.LAST_MS.get((xutil.current_display(), win.id), {})
    ms = {**ms, "total": round((time.perf_counter() - t0) * 1000)}
    hits = None
    if query:
        best, conf, runners = objlib.resolve(objs, query)
        hits = [(conf, best)] + [(objlib.score_of(objs, query, o), o) for o in runners] if best else []
    if format == "json":
        def one(o, s=None):
            return {"id": o.id, "kind": o.kind, "label": o.label, "color": o.color, "box": list(o.box),
                    "at": objlib.wpt(*o.point, win), "where": o.where, "source": o.source,
                    **({"score": s} if s is not None else {})}
        return {"ok": True, "window": win.hex, "ms": ms,
                "objects": [one(o, s) for s, o in hits] if hits is not None else [one(o) for o in objs]}
    head = (f"{len(objs)} objects on {win.hex} {win.title!r} ({ms['total']} ms, OCR {ms.get('ocr', '?')}"
            f"+{ms.get('ocr2', '?')}): "
            f"act(target='o3') / input('drag', window=..., target='o3', to='down 300'); ids last until the "
            "next objects() of this window")
    if hits is not None:
        if not hits:
            return f"{head}\nno object matches {query!r}"
        try:
            objlib.choose(objs, query, win)
            verdict = f"target={query!r} -> {hits[0][1].id}"
        except RuntimeError:
            verdict = f"target={query!r} would be refused (unsure): pass an id or more words"
        return "\n".join([head, verdict] + [f"{s:.2f} {objlib.line(o, win)}" for s, o in hits])
    lines = [objlib.line(o, win) for o in objs[:OBJECTS_LIMIT]]
    if len(objs) > OBJECTS_LIMIT:
        lines.append(f"… {len(objs) - OBJECTS_LIMIT} more (query= finds them)")
    return "\n".join([head] + (lines or ["(nothing found)"]))


def _detect_objs(win: xutil.Win, els: list | None = None, raise_: bool = False) -> list:
    """objects.detect() of win now (one OCR pass). raise_: raise and focus it first, so what is read is
    the window itself, not something covering it (before acting on what is found)."""
    from . import objects as objlib
    if raise_:
        _refuse_viewer(win)
        raised = xutil.active_window_id() != win.id
        xutil.focus_window(win)
        if raised:
            time.sleep(0.15)  # let it repaint once raised
    with _A11Y_LOCK:
        if els is None:
            els = _elements(win)
        return objlib.detect(win, img=_grab_win(win), elements=els)


def _target_obj(win: xutil.Win, want: str, els: list | None = None):
    """(object, confidence) target= means on win; refused (RuntimeError with candidates) when unsure.
    An id ('o3') is from win's last objects(); words detect afresh."""
    from . import objects as objlib
    if re.fullmatch(r"(?:the\s+)?o\d+", want.strip().lower()):
        objs = objlib.last(win)
        if objs is None:
            raise RuntimeError(f"no objects() of {win.hex} yet: call objects(window) first, or name the object "
                               "in words (target='yellow button top right'); nothing sent")
        if xutil.active_window_id() != win.id:
            xutil.focus_window(win)
        return objlib.choose(objs, want, win)
    return objlib.choose(_detect_objs(win, els, raise_=True), want, win)


def _obj_what(o, win: xutil.Win) -> str:
    """'o3 shape "GAME LOOP" yellow': what a target hit, for results."""
    return f"{o.id} {o.kind}" + (f' "{o.label[:50]}"' if o.label else "") + f" {o.color}"


_MARKS: dict = {}       # (display, window id) -> the marks of its last marked screenshot
_LAST_MARKED: list = []  # [(display, window id)] of the last marked screenshot


def _make_marks(win: xutil.Win, region: str | None):
    """(rect, grabbed image, numbered marks) of win (plus its open popups) or region."""
    if region:
        rect = _rect(win.hex, region)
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


# ---------------------------------------------------------------- talking to the user on screen

_PINS_OFF = "on-screen messages are off (DESKPILOT_PINS=0)"
_REF_RE = re.compile(r"\[?@?e\d+\]?")


def _anchor(at: str, window: str | None) -> tuple[tuple[int, int, int, int], xutil.Win | None, str]:
    """(rect in screen px, the window it follows or None = fixed on the screen, what it is) of an at=:
    'w:x,y' / 's:x,y' a point (w=h=0), 'w:x,y,w,h' / 's:x,y,w,h' a region, 'mark:12' (screenshot marks),
    an accessibility ref ('e12'), else a name: the tree as act(text=), then OCR'd text, then objects as
    act(target=). Nothing is focused or raised: it points at what the user sees now."""
    a = at.strip()
    low = a.lower()
    if low[:2] in ("w:", "s:"):
        win = xutil.resolve_window(window) if low[0] == "w" else None
        if low.count(",") == 3:
            return pointspec.parse_region(a, win), win, ""
        return (*pointspec.parse_point(a, win), 0, 0), win, ""
    if low.startswith("mark:"):
        n = low[5:].strip()
        if not n.isdigit():
            raise RuntimeError(f"bad anchor {at!r}: 'mark:12' takes a number from screenshot(marks=True)")
        win, m = _mark(int(n), window)
        return tuple(m["box"]), win, f"mark {n} {m['role']} {m['name'][:50]!r}"
    if _REF_RE.fullmatch(low) and low.strip("[@]") in a11y.REFS.by_ref:
        acc, wid = a11y.REFS.get(low)
        box = a11y._extents(acc)
        if not a11y.valid_box(box):
            raise RuntimeError(f"{a} has no position on screen; take a fresh ui()")
        return tuple(box), _win_of(wid), a11y.describe(low)[0]
    from . import objects as objlib
    win = xutil.resolve_window(window)
    _touch(win)
    if re.fullmatch(r"(?:the\s+)?o\d+", low):  # an id from win's last objects()
        objs = objlib.last(win)
        if objs is None:
            raise RuntimeError(f"no objects() of {win.hex} yet: call objects(window) first, or name it in words")
    else:
        with _A11Y_LOCK:
            els = _elements(win)
            el = a11y.resolve(els, a) if els else None  # several matches: refused with the candidates
            if el is not None and a11y.valid_box(el.box):
                return tuple(el.box), win, repr(el.name[:60])
        lines = vision.ocr_lines((win.x, win.y, win.w, win.h))
        try:
            x, y, txt = vision.locate(lines, a)
        except RuntimeError as e:
            if f"{a!r} matches" in str(e):  # several OCR matches: refused like act(text=)
                raise
        else:  # the smallest OCR label box around the hit, else the point itself
            boxes = [b for b in vision.ocr_labels(lines) if b[0] <= x <= b[0] + b[2] and b[1] <= y <= b[1] + b[3]]
            b = min(boxes, key=lambda b: b[2] * b[3]) if boxes else (x, y, 0, 0)
            return tuple(int(v) for v in b[:4]), win, repr(txt[:60])
        objs = _detect_objs(win, els)
    try:
        o, _ = objlib.choose(objs, a, win)
    except RuntimeError as e:
        raise RuntimeError(f"{a!r} is not in the accessibility tree or OCR'd text of {win.hex}; objects: {e}") from e
    return tuple(o.box), win, _obj_what(o, win)


def _path_points(points: list[str] | str, window: str | None):
    """(bbox rect in screen px, the window it follows or None, points relative to the bbox's x,y) of a
    path: 'w:x,y' / 's:x,y' strings, a list or one string split by spaces or ';'; prefixes may mix.
    Any 'w:' point makes the path follow that window (window=, else the active one)."""
    items = (re.split(r"[;\s]+", re.sub(r"\s*([,:])\s*", r"\1", points.strip())) if isinstance(points, str)
             else [str(p) for p in points])
    items = [p for p in items if p.strip()]
    if len(items) < 2:
        raise RuntimeError("shape='path' needs points= with 2 or more 'w:x,y' / 's:x,y' points")
    win = xutil.resolve_window(window) if any(p.strip().lower().startswith("w:") for p in items) else None
    pts = [pointspec.parse_point(p, win) for p in items]
    x0, y0 = min(x for x, _ in pts), min(y for _, y in pts)
    rect = (x0, y0, max(1, max(x for x, _ in pts) - x0), max(1, max(y for _, y in pts) - y0))
    return rect, win, [(x - x0, y - y0) for x, y in pts]


def _rect_text(r, win: xutil.Win | None) -> str:
    """'w:640,210,80,30' relative to win (the window a pin follows), else 's:...'; a point is 'w:640,210'."""
    x, y, w, h = r
    p, (x, y) = ("w", (x - win.x, y - win.y)) if win is not None else ("s", (x, y))
    return f"{p}:{x},{y}" + (f",{w},{h}" if w or h else "")


def _where(r, win: xutil.Win | None, what: str) -> str:
    return f"{what} ({_rect_text(r, win)})" if what else _rect_text(r, win)


@look_tool
def say(text: str, at: str | None = None, window: str | None = None, seconds: float | None = None,
        color: str | None = None, format: str = "text") -> str:
    """Tell the user something on screen: a speech bubble that fades by itself (default 2.5 s + 0.06 s
    per character, 3..12 s; hovering keeps it up). One at a time: a new say() replaces the last.
    at= puts it beside a thing (same forms as pin's at=), else it shows top-center of window's monitor
    (default: the pointer's). For something that must stay until dealt with, pin(). color= 'red' or
    '#rrggbb' (default accent). Your own screenshots/OCR never contain it. format='json': {"seconds", "at"}."""
    from . import pins
    if not pins.enabled():
        return {"ok": False, "error": _PINS_OFF} if format == "json" else _PINS_OFF
    rect, win, what = _anchor(at, window) if at else (None, xutil.resolve_window(window) if window else None, "")
    d = pins.say(text, rect, win_id=win.id if win else None, seconds=seconds, color=color)
    if d.get("error"):
        return {"ok": False, **d} if format == "json" else f"not said: {d['error']}"
    if format == "json":
        return {"ok": True, **d}
    return f"said for {d['seconds']:.1f} s " + ("at top-center" if rect is None else f"beside {_where(rect, win, what)}")


@look_tool
def pin(action: str = "add", shape: str = "circle", at: str | None = None, text: str | None = None,
        window: str | None = None, start: str | None = None, color: str | None = None,
        id: int | list[int] | None = None, points: list[str] | str | None = None, closed: bool = False,
        head: bool = False, format: str = "text") -> str:
    """Mark something on screen for the user; it STAYS until pin('clear', id=) or the user closes it (✕ on
    hover; you're told in a later result), so point at what they should look at or do. Click-through:
    never blocks them or you, and your own screenshots/OCR never contain it.
    action: add | clear (id= one or a list; none = all) | list.
    shape: circle | box (around at) | underline (a stroke under at, e.g. a word) | arrow (pointing at it;
    start= its tail, a 'w:x,y'/'s:x,y' point) | note (a callout with text= beside it; text= on the other
    shapes adds one too) | path (freehand: a smooth curve through points=, no at=; closed=True loops it
    without filling, head=True ends it in an arrowhead).
    points: for path, 'w:x,y' / 's:x,y' points as a list or one string ('w:10,20 w:80,25; s:900,300'),
    prefixes may mix; it follows the window if any point is 'w:', else stays fixed on the screen.
    at: 'w:x,y' / 's:x,y' a point, 'w:x,y,w,h' / 's:x,y,w,h' a region, 'mark:12' (screenshot(marks=True)),
    a ref from ui() ('e12'), or a name ('Submit': tree, else OCR'd text, else objects like act(target=)).
    All but 's:' follow the window: move with it, hide while it's covered or minimized, go when it
    closes. color= 'red' or '#rrggbb'. format='json': {"id", "shape", "rect", "win_id", "text"};
    list: {"pins": [... "visible"]}; clear: {"cleared": [ids]}."""
    from . import pins
    js = format == "json"
    if not pins.enabled():
        return {"ok": False, "error": _PINS_OFF} if js else _PINS_OFF
    a = action.lower()
    if a == "add":
        rel = None
        if shape == "path":
            if not points:
                raise RuntimeError("shape='path' needs points= ('w:x,y' / 's:x,y' points, 2 or more)")
            rect, win, rel = _path_points(points, window)
            what = ""
        elif points:
            raise RuntimeError("points= is only for shape='path'")
        elif not at:
            raise RuntimeError("pin('add') needs at= (what to point at: 'w:x,y', 'mark:12', a ref or a name)")
        else:
            rect, win, what = _anchor(at, window)
        st = None
        if start:
            st = pointspec.parse_point(start, win or (xutil.resolve_window(window)
                                                      if start.strip().lower().startswith("w:") else None))
        d = pins.add(shape, rect, win_id=win.id if win else None, text=text, color=color, start=st, points=rel,
                     closed=closed, head=head)
        if d.get("error"):
            return {"ok": False, **d} if js else f"not pinned: {d['error']}"
        if js:
            return {"ok": True, **d}
        if rel is not None:
            body = (f"path ({len(rel)} points" + (", closed" if closed else "") + (", arrowhead" if head else "")
                    + ")" + ("" if win else f" at {_rect_text(rect, None)}"))
        else:
            verb = {"arrow": "pointing at", "note": "beside", "underline": "under"}.get(d["shape"], "around")
            body = f"{d['shape']} {verb} {_where(rect, win, what)}"
        return (f"pinned #{d['id']} {body}"
                + (f" in {win.hex} {win.title!r}" if win else "")
                + f" — stays until pin('clear', id={d['id']}) or the user closes it")
    if a == "clear":
        ids = None if id is None else [int(id)] if isinstance(id, (int, str)) else [int(i) for i in id]
        gone = pins.clear(ids)
        if js:
            return {"ok": True, "cleared": gone}
        missing = [i for i in ids or () if i not in gone]
        if not gone:
            return "no pins to clear" if ids is None else f"no pin {', '.join(f'#{i}' for i in missing)} (already gone)"
        return f"cleared {', '.join(f'#{i}' for i in gone)}" + (
            f"; already gone: {', '.join(f'#{i}' for i in missing)}" if missing else "")
    if a == "list":
        ps = pins.listing()
        if js:
            return {"ok": True, "pins": ps}
        return "\n".join(
            f"#{p['id']} {p['shape']} s:{','.join(str(v) for v in p['rect'])}"
            + (f" on 0x{p['win_id']:08x}" if p.get("win_id") else " (fixed on the screen)")
            + (f" {p['text'][:60]!r}" if p.get("text") else "")
            + ("" if p.get("visible", True) else " (not visible now: its window is covered or not shown)")
            for p in ps) or "no pins"
    raise RuntimeError("action must be 'add', 'clear' or 'list'")


@look_tool
def clipboard(text: str | dict | list | int | float | bool | None = None, paste: bool = False,
              window: str | None = None, x: int | str | None = None, y: int | str | None = None,
              coords: str = "screen") -> str:
    """Get the clipboard (no args) or set it (text=). A JSON object/list (e.g. Excalidraw clipboard
    JSON) can be passed as-is: it is stored as JSON text.
    paste=True pastes text= in one call: sets it, focuses window= (default: the active one), clicks
    x,y first if given (coords='window': relative to window='s top-left), presses ctrl+v, then checks
    that the app read the clipboard and what changed on screen. Not read: tried once more (some apps
    and browser extensions, e.g. Firefox's Tridactyl, swallow the first ctrl+v). Never types it instead."""
    if text is not None and not isinstance(text, str):  # clients parse JSON-looking strings into objects
        text = json.dumps(text, ensure_ascii=False)
    if paste:
        if text is None:
            raise RuntimeError("paste=True needs text= (what to paste)")
        with _control(), _CLIP_LOCK:
            return _paste(text, window, x, y, coords)
    if window is not None or x is not None or y is not None:
        raise RuntimeError("window=, x and y are for paste=True")
    with _CLIP_LOCK:
        if text is None:
            c = xutil.clipboard_get()
            return c if len(c) < 20000 else c[:20000] + "\n… (truncated)"
        xutil.clipboard_set(text)
    return f"clipboard set ({len(text)} chars)"


PASTE_READ_S = 1.5  # clipboard(paste=True): how long the app gets to read the clipboard after ctrl+v
# A paste counts the app's reads of the xclip it set: a get (a read too) or a set (a new xclip) from a
# parallel clipboard() call would fake or hide them, so clipboard() calls take turns.
_CLIP_LOCK = threading.Lock()


def _paste(text: str, window: str | None, x: int | str | None, y: int | str | None, coords: str) -> str:
    """clipboard(paste=True). Proof of a paste: the app read the clipboard (xutil.clipboard_reads),
    or, when that can't be known (another client owns the clipboard now), a visible change."""
    if (x is None) != (y is None):
        raise RuntimeError("paste: give both x and y (where to click first), or neither")
    if window:
        win = xutil.resolve_window(window)
    else:
        aid = xutil.active_window_id()
        if not aid:
            raise RuntimeError("paste: no window has focus; pass window=; nothing pasted")
        win = _win_of(aid)
    if x is None:  # raised now, so the raise isn't counted as the paste (a click focuses it anyway)
        _refuse_viewer(win)
        xutil.focus_window(win)

    def nl(s: str) -> str:  # xclip -o is read in text mode
        return re.sub(r"\r\n?", "\n", s)
    first = None
    for n in (1, 2):
        xutil.clipboard_set(text)
        if nl(xutil.clipboard_get()) != nl(text):
            raise RuntimeError("paste: the clipboard didn't read back what was set; nothing pasted")
        if x is not None:
            _do_input("click", x=x, y=y, coords=coords, window=win.hex)
            try:  # what the click itself changes (a deselect) is not the paste
                _wait("stable", window=win.hex, timeout=1, quiet_ms=150)
            except RuntimeError:
                pass
        base = xutil.clipboard_reads()
        before = _grab_win(win)
        _do_input("key", keys="ctrl+v", window=win.hex)
        reads, end = base, time.monotonic() + PASTE_READ_S
        while base is not None and time.monotonic() < end:
            reads = xutil.clipboard_reads()
            if reads is None or reads > base:
                break
            time.sleep(0.02)
        ch, line, _, _ = _screen_after(win, before, "change")
        read = None if reads is None or base is None else reads > base
        if read or (read is None and ch is not None):
            how = ("the app read the clipboard" if read else
                   "the clipboard changed owner, so whether the app read it is unknown")
            again = f"; on try 2 ({first})" if n == 2 else ""
            what = line.removeprefix("screen: ") if ch is not None else "no visible change (maybe off-screen)"
            return f"pasted: {what}; {len(text)} chars, {how}{again}; {_status()}"
        first = ("the app didn't read the clipboard after the first ctrl+v: something swallowed it, "
                 "e.g. Tridactyl's <C-v>" if read is False else "no visible change after the first ctrl+v")
    why = ("the app never read the clipboard: ctrl+v reached no paste target; click where the text "
           "goes, or check window=" if read is False else "the clipboard changed owner meanwhile")
    seen = f"; {line}" if ch is not None else ""
    lead = "paste: no visible change after 2 tries" if ch is None else "paste: not pasted after 2 tries"
    return f"{lead} ({why}{seen}); the text is still on the clipboard; {_status()}"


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
          color: str | None = None, tol: int = 30, threshold: float = 0.8, format: str = "text") -> str:
    """Game mode, step 1: teach what to find in window= every frame (then play() reacts to it). action:
    learn (name=, used in rules as name.x; plus region='x,y,w,h' in screen px tightly around one sprite
      = a template, matched at threshold=; or color='#rrggbb' or 'r,g,b' (RGB) with tol= = every blob of
      that colour. Learning a name again replaces it) |
    list | forget (name=, or everything) |
    look (one frame: objects as 'name#id x,y v=vx,vy' in screen px, and how long a frame takes;
      format='json': {"objects": [{name, id, x, y, w, h, vx, vy}], "grab_ms", "detect_ms", "note"})."""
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
    if format == "json":
        return {"ok": True, "window": win.hex, "coords": "screen",
                "objects": [{"name": o.name, "id": o.id, "x": o.x + win.x, "y": o.y + win.y, "w": o.w, "h": o.h,
                             "vx": round(o.vx, 1), "vy": round(o.vy, 1)} for o in objs],
                "grab_ms": round((t1 - t0) * 1000, 2), "detect_ms": round((t2 - t1) * 1000, 2),
                "note": note.strip() or None}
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
    _refuse_viewer(win)
    if xutil.is_own_terminal(win.id):
        raise RuntimeError("refusing: that window is the terminal running Claude itself")
    return win


def _play_guard(win: xutil.Win):
    """Focus win, start play's safety guard; (guard, send) for react.run / run_policy."""
    xutil.focus_window(win)
    osd.hide()
    _clear_stuck_modifiers()  # play()/run() keys must not arrive as Alt+key
    guard = react.Guard(win.id, active=xutil.active_window_id, rect=lambda: xutil.geometry(win.id),
                        # checked: a mouse shake stops the frame loop / script api at once
                        probe=keylock.checked(_input_probe), own_terminal=xutil.is_own_terminal, codes_of=_keycodes,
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
        script_name: str | None = None, patch: list[dict] | None = None, format: str = "text") -> list:
    """FAST PATH: run a Python script ONCE against window=, in one call, instead of one tool call per step.
    A whole form or web flow: api.act("Email", "set_text", "me@x.com"); api.act("Login"); print(api.act(
    "Profile")) (raises if a name is missing or ambiguous). Games: press keys, diff frames, print AS TEXT.
    The script runs in the same sandbox as play() policies (same imports, no files/network/processes);
    every api call is done by deskpilot with play()'s guards (focus kept, refuses Claude's terminal,
    stops if the user touches mouse/keyboard; keys released at the end). Window coordinates throughout.
      api.frame() -> numpy (h, w, 3) uint8 BGR | api.grid(x, y, w, h, rows, cols[, frame]) -> mean BGR
      per cell | api.diff(a, b[, tol]) -> {"bbox": (x, y, w, h) or None, "fraction"} | api.ocr(region=
      (x, y, w, h), find=) -> [(x, y, text)] | api.title() | api.track_look() -> objects track() learned |
      api.keys("Left Left space", gap_ms=60) | api.tap(key, ms=60) | api.down(key) | api.up(key) |
      api.click(x, y) | api.act(ref|mark|text, action="click", text=None) -> act()'s result with AFTER |
      api.ui(query) | api.screenshot_marks(show=False) -> legend | api.wait(ms) |
      api.wait_until("change"|"stable"|"title"|"text", text=,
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
    format='json': {"ok", "kind" (done|error|stopped|killed|died), "output", "result" (parsed if JSON),
    "error", "inputs", "elapsed_s", "saved", "look_only"}.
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
    with contextlib.ExitStack() as stack:
        stack.enter_context(_capturing(win))
        if _try_control():  # full run(): it may send input, so it holds input like play() does
            stack.callback(_CALL_LOCK.release)
            stack.enter_context(keylock.held())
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
            picked, ref, _, _ = _clip_frames(win, seconds, frames, None, after)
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
    if format == "json":
        result = res.get("result")
        if result is not None:
            try:
                result = json.loads(result)
            except (TypeError, ValueError):
                pass
        d = {"ok": kind == "done", "kind": kind, "msg": res.get("msg") if kind != "done" else None,
             "output": res.get("output") or "", "result": result, "error": res.get("error"),
             "inputs": api.inputs, "elapsed_s": round(time.monotonic() - t0, 2), "saved": saved_note or None,
             "look_only": busy, "state_error": res.get("state_error")}
        if api.image is None:
            return [d]
        buf = io.BytesIO()
        PILImage.fromarray(api.image[:, :, ::-1]).save(buf, "JPEG", quality=70)
        return [{**d, "image": list(api.image.shape[1::-1])}, Image(data=buf.getvalue(), format="jpeg")]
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
        with _capturing(win), _session("play", win, dur + 1):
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
    with _capturing(win), _session("play", win, spec.duration_s + 1):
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
    keylock.recover()  # a deskpilot that died with the keyboard off: switch it back on
    _bootstrap_env()
    a11y.ensure_enabled()
    vision.warm()  # OCR engines start in the background: the first OCR call does not wait for them
    mcp.run()


if __name__ == "__main__":
    main()
