"""Keyboard lock while deskpilot drives the real desktop, and the mouse shake that cancels the call.

While a tool call that sends input runs on the user's desktop (never a sandbox display), the
physical keyboards are switched off with `xinput disable`, so the user's keystrokes can't mix with
deskpilot's. deskpilot types through the "Virtual core XTEST keyboard", which X refuses to disable
(BadAccess), so its own input keeps working. Between calls the keyboard is on. ACPI pseudo
keyboards (Power Button, Sleep Button, Video Bus: power and brightness keys) stay on: they can't
type into the window being driven. A key the user holds at that moment doesn't stick: X sends its
release when the device is disabled (DisableDevice -> ReleaseButtonsAndKeys), so autorepeat stops.

Taking over: shake the mouse, SHAKE_REVERSALS sharp reversals (>= 135 degrees), each after a
stroke of >= SHAKE_MIN_STROKE px, within SHAKE_WINDOW_S. Only physical pointers count: XI2 raw
motion names its source device, and deskpilot's XTest moves come from the XTEST pointer (warps
make no raw events). A shake cancels the running call, not the server: keyboard on at once, keys and
buttons deskpilot holds released, and check() (called by xutil before every press, click, motion
and typed piece, by _wait's poll loop, between sequence steps, by play()'s and run()'s guard) raises
StoppedByUser in that call, which fails with the reason. Calls issued before the shake or up to
CANCEL_HOLD_S after it (queued behind it, or fired off by the model at once) are refused the same
way; the first one issued later runs normally and locks again. On the desktop the shake replaces
play()'s keypress takeover (disabled keyboards don't reach the keymap it reads); any pointer move
still stops play() as before.

Watched while a locked call runs, and GRACE_S after it only if a shake was under way as it ended
(say play() stopping on the first move). Not between calls: the keyboard works then, and a
misread wiggle while you work would refuse the model's next call for nothing. No raw motion
(python-xlib, XInput >= 2.1): no lock either, never a lock without its way out.

The keyboard comes back however deskpilot ends, and a device counts as back only once `xinput list`
shows it attached again (a failed or hung `xinput enable` stays pending and is retried, never
forgotten): the call's own finally; the monitor thread, every RETRY_S while something is pending, and
CAP_S (or a long call's duration + MARGIN_S) after the lock at most; the watchdog, `python keylock.py
<server pid> <state file>` in its own session, which re-enables what is still off once its stdin
reaches EOF (the kernel closes the pipe on any death, SIGKILL included), its parent changes, or the
lock outlives its cap; and recover(), at server start and at each lock, for state files of dead
servers. Off with DESKPILOT_NO_KEYLOCK=1. By hand: `xinput list`, then `xinput enable <id>` for each
"floating slave" keyboard.

Stopping one call without a shake: cancel(call) (bgtasks, when the model stops a background task with
TaskStop) makes check() and held() raise StoppedByUser in that call only (a Call bound to its context,
which reaches its worker thread), restores the keyboard and releases what deskpilot holds if that call
is the input call running now. No hold for later calls, and it works without the keyboard lock too
(sandbox, DESKPILOT_NO_KEYLOCK=1).

No deskpilot imports at module level: the watchdog runs this file as a script.
"""
from __future__ import annotations

import contextlib
import contextvars
import json
import math
import os
import queue
import re
import select
import signal
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

SHAKE_REVERSALS = 5      # direction reversals ...
SHAKE_MIN_STROKE = 250   # ... each ending a stroke of at least this many px ...
SHAKE_WINDOW_S = 1.5     # ... all within this many seconds
SHAKE_LOOKBACK = 60      # px back from a stroke's far point before a turn is judged
ABS_GAP_S = 0.05         # an absolute device (pen, touch) silent this long: a new touch, no jump
GRACE_S = 1.5            # still watched after a call that ended mid-shake
SETTLE_S = 1.0           # a call's end waits this long at most for a shake in progress
CANCEL_HOLD_S = 1.0      # calls issued up to this long after a shake are refused too
CAP_S = 120.0            # longest lock for one call ...
MARGIN_S = 30.0          # ... or a long call's own duration + this (play/run, see extend)
SWITCH_TIMEOUT_S = 5.0   # one shared deadline for a round of parallel xinput enable/disable
RETRY_S = 1.0            # a device not confirmed back on: tried again this often
GIVE_UP_S = 600.0        # the watchdog stops retrying after this (the display is likely gone)

STATE_DIR = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "deskpilot" / "keylock"
_PSEUDO = re.compile(r"(power button|sleep button|video bus)", re.I)
_TREE = "[\\s\u23a1\u239c\u23a3\u21b3\u223c~]*"
_LINE = re.compile(_TREE + r"(?P<name>.+?)\s+id=(?P<id>\d+)\s+\[(?P<kind>[^\]]*)\]")


class StoppedByUser(RuntimeError):
    """The user shook the mouse: the running call (and calls queued behind it) fail with this."""


# ---------------------------------------------------------------- pure parts (unit tested)

def _devices(xinput_list: str) -> dict[int, tuple[str, str]]:
    """id -> (name, "slave  keyboard (3)" | "floating slave" | ...) from `xinput list`."""
    out = {}
    for line in xinput_list.splitlines():
        m = _LINE.match(line)
        if m:
            out[int(m["id"])] = (m["name"].strip(), m["kind"])
    return out


def keyboards(xinput_list: str) -> list[tuple[int, str]]:
    """(id, name) of the enabled physical keyboards in `xinput list` output: attached slave
    keyboards except XTEST and the ACPI pseudo keyboards. Disabled ones show as "floating slave"
    and are left alone (the user may have switched them off)."""
    return [(i, n) for i, (n, kind) in _devices(xinput_list).items()
            if re.match(r"slave\s+keyboard", kind) and "XTEST" not in n.upper() and not _PSEUDO.fullmatch(n)]


def parse_raw(data: bytes) -> tuple[int, int, int, dict[int, float]]:
    """An XI2 raw event's payload (after the GenericEvent's 10-byte header) -> (deviceid, sourceid,
    time ms, {axis: value}); values are the transformed ones (px for a mouse/touchpad)."""
    devid, tm, _detail, src, nmask, _flags = struct.unpack_from("=HIIHHI", data, 0)
    masks = struct.unpack_from(f"={nmask}I", data, 22)
    axes = [i for i in range(32 * nmask) if masks[i // 32] >> (i % 32) & 1]
    off, vals = 22 + 4 * nmask, {}
    for k, a in enumerate(axes):
        whole, frac = struct.unpack_from("=iI", data, off + 8 * k)
        vals[a] = whole + frac / 4294967296
    return devid, src, tm, vals


class Sources:
    """Raw motion -> (dx, dy) px of the physical pointers; None for deskpilot's own XTEST pointer
    and for devices that can't be identified (never count what might be our own input).
    info(src) -> (name, {axis: (absolute, lo, hi)}); screen: (w, h) to scale absolute devices."""

    def __init__(self, info, screen=(1920, 1080)):
        self._info, self._screen = info, screen
        self._kind: dict[int, dict | None] = {}
        self._last: dict[int, tuple[float, dict[int, float]]] = {}

    def clear(self) -> None:
        self._kind.clear()
        self._last.clear()

    def delta(self, src: int, vals: dict[int, float], t: float = 0.0):
        if src not in self._kind:
            try:
                name, axes = self._info(src)
                self._kind[src] = None if "XTEST" in name.upper() else axes
            except Exception:
                self._kind[src] = None
        axes = self._kind[src]
        if axes is None:
            return None
        t_last, last = self._last.get(src, (None, {}))
        if t_last is None or t - t_last > ABS_GAP_S:
            last = {}  # an absolute device lifted and touched elsewhere: no jump across
        self._last[src] = (t, last)
        d = [0.0, 0.0]
        for i in (0, 1):
            if i not in vals:
                continue
            absolute, lo, hi = axes.get(i, (False, 0, 0))
            if absolute:  # tablet / touchscreen: a position in device units
                prev, last[i] = last.get(i), vals[i]
                if prev is not None and hi > lo:
                    d[i] = (vals[i] - prev) * self._screen[i] / (hi - lo)
            else:
                d[i] = vals[i]
        return d[0], d[1]


class Shake:
    """Mouse-shake detector: feed(t, dx, dy) per physical motion event -> reason or None.

    Motion is cut into strokes. A stroke runs from its start A towards its far point E (the point
    farthest along its own direction u, which follows gentle curves). Once the pointer is
    SHAKE_LOOKBACK px from E without getting farther along u, the stroke ends at E: a reversal when
    the way back is within 45 degrees of -u, else a turn. A circle ends its strokes in turns (the
    path leaves E sideways); a back-and-forth ends them in reversals. A shake = `reversals`
    consecutive reversals, each after a stroke of >= min_stroke px, within `window` s; a turn or a
    short stroke starts the count again."""

    def __init__(self, reversals=SHAKE_REVERSALS, min_stroke=SHAKE_MIN_STROKE, lookback=SHAKE_LOOKBACK,
                 window=SHAKE_WINDOW_S):
        self.reversals, self.min_stroke, self.lookback, self.window = reversals, min_stroke, lookback, window
        self.reset()

    def reset(self) -> None:
        self.x = self.y = self.ax = self.ay = self.ex = self.ey = 0.0
        self.u: tuple[float, float] | None = None
        self.chain: list[float] = []  # times of the reversals counted so far

    def pending(self) -> int:
        """Reversals counted towards a shake right now."""
        return len(self.chain)

    def feed(self, t: float, dx: float, dy: float) -> str | None:
        self.x += dx
        self.y += dy
        x, y = self.x, self.y
        if self.u is None:
            n = math.hypot(x - self.ax, y - self.ay)
            if n >= self.lookback:
                self.u, self.ex, self.ey = ((x - self.ax) / n, (y - self.ay) / n), x, y
            return None
        ux, uy = self.u
        if (x - self.ax) * ux + (y - self.ay) * uy > (self.ex - self.ax) * ux + (self.ey - self.ay) * uy:
            self.ex, self.ey = x, y  # still going: farther along the stroke
            n = math.hypot(x - self.ax, y - self.ay)
            self.u = ((x - self.ax) / n, (y - self.ay) / n)
            return None
        wx, wy = x - self.ex, y - self.ey
        w = math.hypot(wx, wy)
        if w < self.lookback:
            return None
        back = -(wx * ux + wy * uy)
        if back >= abs(wx * uy - wy * ux) and math.hypot(self.ex - self.ax, self.ey - self.ay) >= self.min_stroke:
            self.chain = [c for c in self.chain if t - c <= self.window] + [t]
        else:
            self.chain = []
        self.ax, self.ay, self.ex, self.ey = self.ex, self.ey, x, y  # the next stroke starts at E
        self.u = (wx / w, wy / w)
        if len(self.chain) >= self.reversals:
            span = self.chain[-1] - self.chain[-self.reversals]
            self.chain = []
            return f"mouse shake ({self.reversals} direction changes in {span:.1f} s)"
        return None


# ---------------------------------------------------------------- xinput, shared by server and watchdog

_WATCHDOG = False   # this process is the watchdog (logs go straight out, no logger thread)
_logq: queue.SimpleQueue | None = None
_inflight: dict[tuple[str, int], tuple[str, subprocess.Popen]] = {}  # (display, id) -> (op, xinput)


def _xinput(disp: str, *args: str, timeout: float = SWITCH_TIMEOUT_S) -> str:
    r = subprocess.run(["xinput", *args], capture_output=True, text=True, timeout=timeout,
                       env={**os.environ, "DISPLAY": disp})
    if r.returncode:
        raise RuntimeError(f"xinput {' '.join(args)}: {r.stderr.strip() or r.returncode}")
    return r.stdout


def _switch(disp: str, op: str, ids, timeout: float = SWITCH_TIMEOUT_S) -> list[int]:
    """xinput <op> <id> for all ids in parallel (~4 ms each on the desktop), one shared deadline;
    the ids not done OK. One still running at the deadline is never killed (a frozen X server may
    still carry it out, possibly after a later one): it stays in _inflight and the next round
    waits on it instead of starting another."""
    deadline = time.monotonic() + timeout
    for i in ids:
        cur = _inflight.get((disp, i))
        if cur and cur[1].poll() is None:
            continue
        try:
            _inflight[(disp, i)] = (op, subprocess.Popen(["xinput", op, str(i)], env={**os.environ, "DISPLAY": disp},
                                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        except OSError:
            _inflight.pop((disp, i), None)
    bad = []
    for i in ids:
        cur = _inflight.get((disp, i))
        if cur is None:
            bad.append(i)
            continue
        try:
            rc = cur[1].wait(timeout=max(0.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            bad.append(i)
            continue
        del _inflight[(disp, i)]
        if rc or cur[0] != op:  # failed, or that was the other op finishing: this one is still to do
            bad.append(i)
    return bad


def _enable(disp: str, devices) -> list[tuple[int, str]]:
    """Enable the devices we disabled; the ones NOT confirmed back on. Back on = `xinput list` shows
    the id attached, or no longer under that name (unplugged: nothing left to restore), and no
    disable of it still running. Can't list: nothing is confirmed."""
    devices = [tuple(d) for d in devices]
    try:
        now = _devices(_xinput(disp, "list"))
    except Exception:
        now = None
    todo = [d for d in devices if now is None or now.get(d[0], ("",))[0] == d[1]]
    if todo:
        _switch(disp, "enable", [i for i, _ in todo])
    try:
        after = _devices(_xinput(disp, "list"))
    except Exception:
        return todo
    return [d for d in todo
            if after.get(d[0]) == (d[1], "floating slave")
            or (_inflight.get((disp, d[0])) or ("",))[0] == "disable"]


def _write_out(line: str, stderr: bool) -> None:
    if stderr:
        with contextlib.suppress(Exception):
            print(f"deskpilot keylock: {line.split('] ', 1)[-1]}", file=sys.stderr, flush=True)


def _logger() -> None:
    while True:
        line = _logq.get()
        _write_out(line, True)


def _log(msg: str, stderr: bool = True) -> None:
    """To the log file now, and to stderr: straight in the watchdog, via a thread in the server
    (a full stderr pipe must never block whoever holds _lock)."""
    global _logq
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} [{os.getpid()}] {msg}"
    with contextlib.suppress(Exception):
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        with open(STATE_DIR / "keylock.log", "a") as f:
            f.write(line + "\n")
    if not stderr:
        return
    if _WATCHDOG:
        _write_out(line, True)
        return
    if _logq is None:
        _logq = queue.SimpleQueue()
        threading.Thread(target=_logger, name="keylock-log", daemon=True).start()
    _logq.put(line)


def _start_time(pid: int) -> str | None:
    """The kernel's start time of pid (a reused pid has another)."""
    try:
        with open(f"/proc/{pid}/stat") as f:
            s = f.read()
        return s[s.rfind(")") + 2:].split()[19]
    except (OSError, IndexError):
        return None


def _alive(pid: int, start: str | None) -> bool:
    """pid is still the process that wrote the state file."""
    now = _start_time(pid)
    return now is not None and (start is None or now == start)


def _write_state(path: Path, pid: int, start: str | None, disp: str, devices) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"pid": pid, "start": start, "display": disp, "devices": devices, "since": time.time()}))
    tmp.replace(path)


def recover() -> None:
    """Re-enable keyboards a dead deskpilot left off (its state file); kept while not all are
    confirmed back on. At server start and at each lock. Never raises."""
    try:
        files = list(STATE_DIR.glob("*.json"))
    except Exception:
        return
    for f in files:
        try:
            st = json.loads(f.read_text())
            if st["pid"] == os.getpid() or _alive(st["pid"], st.get("start")):
                continue
            left = _enable(st["display"], st["devices"])
            if left:
                _write_state(f, st["pid"], st.get("start"), st["display"], left)
                _log(f"keyboard left off by deskpilot pid {st['pid']}: re-enabling {left} FAILED; "
                     "run xinput enable <id>")
            else:
                f.unlink()
                _log(f"keyboard re-enabled (left off by deskpilot pid {st['pid']}): ids {[d[0] for d in st['devices']]}")
        except Exception:
            pass


# ---------------------------------------------------------------- the lock in the server

_lock = threading.RLock()
_depth = 0                                # nested held() of the running call
_engaged = False                          # this call is watched for a shake
_want_off = False                         # the lock is meant to be on now
_off: list[tuple[int, str]] = []          # devices we switched off and haven't confirmed back on
_disp = ""
_since = 0.0
_deadline = 0.0
_entered_at = 0.0                         # when the running locked call took the lock
_grace_until = 0.0
_next_retry = 0.0
_cancel_at: float | None = None           # the last shake, until a call issued after the hold runs
_cancel_reason = ""
_call = threading.local()                 # .t0: when this thread's tool call was issued (begin_call)
_wd: subprocess.Popen | None = None
_monitor = None
_warned: set[str] = set()


def enabled() -> bool:
    """Lock this call? Only on the real desktop, unless DESKPILOT_NO_KEYLOCK=1."""
    if os.environ.get("DESKPILOT_NO_KEYLOCK") == "1" or not os.environ.get("DISPLAY"):
        return False
    from . import xutil
    return not xutil.current_display()


def begin_call() -> None:
    """A tool call starts on this thread (the server's wrapper): when it was issued decides
    whether a shake just before refuses it."""
    _call.t0 = time.monotonic()


def _state_path() -> Path:
    return STATE_DIR / f"{os.getpid()}.json"


def _warn_once(key: str, msg: str) -> None:
    if key not in _warned:
        _warned.add(key)
        _log(msg)


def _wd_sync() -> bool:
    """Tell the watchdog what is off now (all of it, so a respawned one learns the whole lock)."""
    global _wd
    if _off:
        cap = max(0.0, _deadline - time.monotonic()) if _want_off else 0.0  # releasing: retry at once
        msg = {"op": "lock", "display": _disp, "devices": _off, "cap": cap}
    else:
        msg = {"op": "unlock"}
    try:
        if _wd is None or _wd.poll() is not None:
            if not _off:
                return True
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            _wd = subprocess.Popen([sys.executable, os.path.abspath(__file__), str(os.getpid()), str(_state_path())],
                                   stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, start_new_session=True,
                                   close_fds=True)
        _wd.stdin.write((json.dumps(msg) + "\n").encode())
        _wd.stdin.flush()
        return True
    except Exception:
        _wd = None
        return False


def _save() -> None:
    if _off:
        _write_state(_state_path(), os.getpid(), _start_time(os.getpid()), _disp, _off)
    else:
        with contextlib.suppress(OSError):
            _state_path().unlink()


def _engage() -> None:
    """Switch the keyboards off (under _lock). Any failure: no lock for this call, logged once."""
    global _off, _disp, _since, _deadline, _engaged, _want_off
    disp = os.environ["DISPLAY"]
    if not _monitor_ok(disp):
        return
    recover()  # another session's deskpilot died with the keyboard off
    try:
        devs = keyboards(_xinput(disp, "list"))
    except Exception as e:
        _warn_once("list", f"no keyboard lock: {e}")
        return
    _engaged = True  # watched for a shake even with nothing to switch off
    if not devs:
        return
    prev = list(_off)
    _off = prev + [d for d in devs if d not in prev]  # still-pending ones from before stay listed
    _disp, _since, _want_off = disp, time.monotonic(), True
    _deadline = _since + CAP_S
    try:
        if not _wd_sync():
            raise RuntimeError("can't start its watchdog")
        _save()
    except Exception as e:
        _off, _want_off = prev, False
        _wd_sync()
        _warn_once("engage", f"no keyboard lock: {e}")
        return
    bad = _switch(disp, "disable", [i for i, _ in devs])
    if bad:
        _warn_once("disable", f"xinput disable failed for {bad}")


def _release(why: str = "") -> None:
    """Keyboards back on (under _lock). What isn't confirmed back on stays in _off, in the state file
    and with the watchdog, and the monitor retries it every RETRY_S."""
    global _off, _want_off, _next_retry
    _want_off = False
    if not _off:
        return
    left = _enable(_disp, _off)
    done = [d for d in _off if d not in left]
    _off = left
    _next_retry = time.monotonic() + RETRY_S
    _wd_sync()
    with contextlib.suppress(Exception):
        _save()
    if left:
        _warn_once(f"left{left}", f"keyboard re-enable not confirmed for {left}{f' ({why})' if why else ''}; "
                   f"retrying every {RETRY_S:g} s (by hand: xinput enable <id>)")
    elif why:
        _log(f"keyboard re-enabled ({why}): ids {[d[0] for d in done]}")


def extend(seconds: float) -> None:
    """A long call (play/run) runs `seconds`: keep its lock until then + MARGIN_S, not CAP_S."""
    global _deadline
    with _lock:
        if _want_off:
            _deadline = max(_deadline, _since + max(CAP_S, seconds + MARGIN_S))
            _wd_sync()


def _check_cap(now: float | None = None) -> None:
    """Every monitor turn: the cap, and retries of devices not yet confirmed back on."""
    global _engaged
    now = time.monotonic() if now is None else now
    with _lock:
        if _want_off and now > _deadline:
            _engaged = False  # stop watching too: the call is hung, the keyboard works again
            _release(f"cap: still locked {_deadline - _since:.0f} s after the call started; the call goes on")
        elif _off and not _want_off and now >= _next_retry:
            _release("retry")


def _armed() -> bool:
    return _engaged or time.monotonic() < _grace_until


def _cancelled() -> bool:
    return _cancel_at is not None and _cancel_at >= _entered_at


def _cancel_message() -> str:
    return (f"cancelled by the user: {_cancel_reason}; keyboard restored. The user took control back: "
            "stop and ask them before continuing")


MODEL_CANCEL = "cancelled by the model (TaskStop)"


class Call:
    """One tool call's own stop switch, bound to its context with bind() (contextvars follow it into
    the worker thread). Independent of the keyboard lock."""

    def __init__(self) -> None:
        self.reason: str | None = None
        self.sending = 0  # inside held(active=True): the input call running now (one at a time)


_CALL: contextvars.ContextVar[Call | None] = contextvars.ContextVar("deskpilot_call", default=None)


def bind(call: Call) -> None:
    """This context (an asyncio task, and the worker threads it starts) runs `call`."""
    _CALL.set(call)


def _check_call() -> None:
    c = _CALL.get()
    if c is not None and c.reason:
        raise StoppedByUser(f"{c.reason}: the call stopped; keyboard restored, held keys and buttons released")


def cancel(call: Call, reason: str = MODEL_CANCEL) -> None:
    """Stop `call` at its next check() (no shake, no hold for later calls); if it is the input call
    running now: keyboard back on and deskpilot's held keys/buttons released at once."""
    with _lock:
        if call.reason:
            return
        call.reason = reason
        sending = call.sending > 0
        if sending:
            _release(reason)
    if sending:
        _release_ours()
    _log(f"{reason}{': keyboard restored, held keys and buttons released' if sending else ''}")


def check() -> None:
    """Raise StoppedByUser in the running locked call once a shake cancelled it, or in a call that
    cancel() stopped (free otherwise)."""
    _check_call()
    if _cancel_at is not None and _depth and _cancel_at >= _entered_at:
        raise StoppedByUser(_cancel_message())


def sleep(seconds: float) -> None:
    """time.sleep that a shake cuts short (raises StoppedByUser)."""
    end = time.monotonic() + seconds
    while True:
        check()
        left = end - time.monotonic()
        if left <= 0:
            return
        time.sleep(min(0.05, left))


def checked(fn):
    """fn() after check(): e.g. play()'s input probe, so its frame loop stops on a shake."""
    def wrapped(*a, **kw):
        check()
        return fn(*a, **kw)
    return wrapped


@contextlib.contextmanager
def held(active: bool = True):
    """Around a call that sends input: the keyboard is off inside (outermost entry), on after; the
    call fails with StoppedByUser if a shake cancelled it, or was issued before CANCEL_HOLD_S after one,
    or if cancel() stopped it (also with the lock off: active=False, sandbox, DESKPILOT_NO_KEYLOCK)."""
    _check_call()
    call = _CALL.get() if active else None
    if call is not None:
        with _lock:
            call.sending += 1
    try:
        with _held(active):
            yield
    finally:
        if call is not None:
            with _lock:
                call.sending -= 1


@contextlib.contextmanager
def _held(active: bool):
    global _depth, _engaged, _grace_until, _entered_at, _cancel_at
    if not active or not enabled():
        yield
        return
    now = time.monotonic()
    with _lock:
        if _cancel_at is not None:
            if _depth or getattr(_call, "t0", now) <= _cancel_at + CANCEL_HOLD_S:
                raise StoppedByUser(_cancel_message())
            _cancel_at = None  # a call issued after the hold: back to normal
        _depth += 1
        if _depth == 1:
            _entered_at = now
            try:
                _engage()
            except Exception as e:  # never let the lock break a call
                _warn_once("engage-x", f"no keyboard lock: {type(e).__name__}: {e}")
    try:
        yield
    finally:
        if _depth == 1:
            _settle()
        with _lock:
            _depth -= 1
            cancelled = _cancelled()
            if _depth == 0:
                m = _monitor
                if _engaged and m is not None and m.shake.pending():
                    _grace_until = time.monotonic() + GRACE_S
                _engaged = False
                _release()
        if cancelled:
            raise StoppedByUser(_cancel_message())


def _settle() -> None:
    """A shake in progress as the call ends: wait (keyboard still off) for it to finish or fade."""
    m = _monitor
    end = time.monotonic() + SETTLE_S
    while m is not None and not _cancelled() and time.monotonic() < min(end, m.partial_until):
        time.sleep(0.02)


def _release_ours() -> None:
    """Keys and mouse buttons deskpilot holds on the desktop: up."""
    from . import xutil
    with contextlib.suppress(Exception):
        xutil.release_all()
    name = xutil._xname_of(None)
    for op, b, n in list(xutil._guarded):
        if op == "bd" and n == name:
            with contextlib.suppress(Exception):
                xutil._xbutton(b, False)


def _notice(msg: str) -> None:
    with contextlib.suppress(Exception):
        subprocess.Popen(["notify-send", "-a", "deskpilot", "deskpilot: call cancelled", msg],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def trip(reason: str) -> None:
    """The user shook the mouse: keyboard on, our holds released, the running call cancelled."""
    global _cancel_at, _cancel_reason
    with _lock:
        _cancel_at, _cancel_reason = time.monotonic(), reason
        _release("mouse shake")
    _release_ours()
    msg = f"cancelled by the user: {reason}; keyboard restored"
    _log(msg)
    _notice(msg)


# ---------------------------------------------------------------- raw motion monitor

class _Monitor(threading.Thread):
    """Own X connection: XI2 raw motion (selected only while armed) -> Shake -> trip(); also the
    server-side cap and re-enable retries. ready is set once it watches (error says why not)."""

    def __init__(self, disp: str):
        super().__init__(name="keylock-monitor", daemon=True)
        self.disp, self.ready, self.error = disp, threading.Event(), None
        self.shake = Shake()
        self.partial_until = 0.0  # a shake is under way until then (see _settle)

    def run(self) -> None:
        errs: list = []
        try:
            from Xlib import display as xdisplay
            from Xlib.ext import xinput
            d = xdisplay.Display(self.disp)
            d.set_error_handler(lambda err, *a: errs.append(err))
            if not d.has_extension(xinput.extname):
                raise RuntimeError("no XInputExtension")
            v = xinput.XIQueryVersion(display=d.display, opcode=d.display.get_extension_major(xinput.extname),
                                      major_version=2, minor_version=2)
            if (v.major_version, v.minor_version) < (2, 1):  # 2.0: no raw events during grabs
                raise RuntimeError(f"XInput {v.major_version}.{v.minor_version} < 2.1")
            root = d.screen().root
            root.xinput_select_events([(xinput.AllDevices, xinput.HierarchyChangedMask)])
            d.sync()
            if errs:
                raise RuntimeError(f"XISelectEvents: {errs[0]}")
            sources = Sources(lambda src: _device_info(d, src),
                              (d.screen().width_in_pixels, d.screen().height_in_pixels))
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"
            self.ready.set()
            return
        self.ready.set()
        selected = False
        while True:
            try:
                armed = _armed()
                if armed != selected:
                    root.xinput_select_events([(xinput.AllMasterDevices, xinput.RawMotionMask if armed else 0)])
                    d.sync()
                    if errs:
                        raise RuntimeError(f"XISelectEvents: {errs[0]}")
                    selected = armed
                    self.shake.reset()
                    self.partial_until = 0.0
                _check_cap()
                select.select([d.fileno()], [], [], 0.1)
                while d.pending_events():
                    ev = d.next_event()
                    if getattr(ev, "evtype", None) == xinput.HierarchyChanged:
                        sources.clear()
                    elif getattr(ev, "evtype", None) == xinput.RawMotion and selected:
                        data = ev.data if isinstance(ev.data, bytes) else bytes(ev.data, "latin1")
                        _, src, tm, vals = parse_raw(data)
                        dxy = sources.delta(src, vals, tm / 1000)
                        if dxy is None:
                            continue
                        reason = self.shake.feed(tm / 1000, *dxy)
                        if self.shake.pending() >= 2:
                            self.partial_until = time.monotonic() + SHAKE_WINDOW_S
                        if reason:
                            self.partial_until = 0.0
                            trip(reason)
            except Exception as e:
                if type(e).__name__ == "_XTimeout":  # xutil's deadline for another thread's request
                    selected = None
                    continue
                self.error = f"{type(e).__name__}: {e}"  # the connection died: no shakes, so no more locks
                with _lock:
                    _engaged_off()
                _log(f"shake watcher stopped ({self.error}); no keyboard lock from now on")
                return


def _engaged_off() -> None:
    global _engaged
    _engaged = False
    _release("shake watcher stopped")


def _device_info(d, src: int):
    from Xlib.ext import xinput

    def num(v):
        return v[0] + v[1] / 4294967296 if isinstance(v, tuple) else float(v)
    dev = d.xinput_query_device(src).devices[0]
    name = dev.name.decode(errors="replace") if isinstance(dev.name, bytes) else str(dev.name)
    axes = {c.number: (c.mode == xinput.ModeAbsolute, num(c.min), num(c.max))
            for c in dev.classes if c.type == xinput.ValuatorClass}
    return name, axes


def _monitor_ok(disp: str) -> bool:
    """The shake watcher runs (started on first use): no lock without the way out of it."""
    global _monitor
    if _monitor is None:
        _monitor = _Monitor(disp)
        _monitor.start()
    if not _monitor.ready.wait(2) or _monitor.error or not _monitor.is_alive():
        _warn_once("monitor", f"no keyboard lock: can't watch the mouse for a shake ({_monitor.error or 'not ready'})")
        return False
    return True


def _at_exit() -> None:
    with contextlib.suppress(Exception):
        with _lock:
            _release("deskpilot exits")


if __name__ != "__main__":
    import atexit
    atexit.register(_at_exit)


# ---------------------------------------------------------------- watchdog process

def _watchdog_main(parent: int, state: str) -> None:
    """Re-enable what the server left off: on stdin EOF or a new parent (it died), on SIGTERM/HUP,
    or once a lock outlives its cap (a hung server). Retries every RETRY_S until each device is
    confirmed back on (GIVE_UP_S at most; the state file then stays for recover()). Lines:
    {"op": "lock", "display", "devices", "cap"} (the whole current lock) | {"op": "unlock"}."""
    global _WATCHDOG
    _WATCHDOG = True
    stop = []
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # only EOF, the parent's death or TERM/HUP end us
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda *_: stop.append(1))
    locked: dict | None = None
    buf = b""
    ending = False
    why = f"deskpilot pid {parent} ended with the keyboard off"
    while True:
        if not ending:
            try:
                r, _, _ = select.select([0], [], [], 0.1)
            except InterruptedError:
                r = []
            if r:
                chunk = os.read(0, 65536)
                if not chunk:
                    ending = True
                buf += chunk
                *lines, buf = buf.split(b"\n")
                for line in lines:
                    try:
                        m = json.loads(line)
                    except ValueError:
                        continue
                    if m.get("op") == "lock":
                        locked = {"display": m["display"], "devices": [tuple(d) for d in m["devices"]],
                                  "due": time.monotonic() + float(m.get("cap", CAP_S)), "first": None}
                    elif m.get("op") == "unlock":
                        locked = None
            elif os.getppid() != parent:  # only once the pipe is drained: a lock sent just before dying counts
                ending = True
            if stop:
                ending, why = True, f"watchdog of deskpilot pid {parent} terminated"
        now = time.monotonic()
        if locked and (ending or now >= locked["due"]):
            first = locked["first"] = locked["first"] or now
            left = _enable(locked["display"], locked["devices"])
            done = [d for d in locked["devices"] if d not in left]
            reason = why if ending else f"watchdog cap: deskpilot pid {parent} still holds it"
            if done:
                _log(f"keyboard re-enabled ({reason}): ids {[d[0] for d in done]}")
            if left and now - first > GIVE_UP_S:
                _log(f"giving up re-enabling {left}: run xinput enable <id> (state kept in {state})")
                with contextlib.suppress(Exception):
                    start = None
                    with contextlib.suppress(Exception):
                        start = json.loads(Path(state).read_text()).get("start")
                    _write_state(Path(state), parent, start, locked["display"], left)
                return
            if left:
                if locked["devices"] != left or now == first:
                    _log(f"re-enable not confirmed for {left}; retrying every {RETRY_S:g} s")
                locked.update(devices=left, due=now + RETRY_S)
            else:
                locked = None
        if ending and not locked:
            break
        if ending:
            time.sleep(RETRY_S)
    with contextlib.suppress(Exception):
        p = Path(state)
        if json.loads(p.read_text()).get("pid") == parent:
            p.unlink()


if __name__ == "__main__":
    _watchdog_main(int(sys.argv[1]), sys.argv[2])
