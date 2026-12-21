"""keylock: shake detector, device filtering, per-call lifecycle, cancellation, watchdog, recovery, cap.

Never touches a real keyboard: a fake xinput on PATH (stateful: disabled ids list as floating) logs
its calls, DISPLAY is a made-up name and the raw-motion monitor is stubbed out."""
import contextlib
import json
import math
import os
import signal
import struct
import subprocess
import sys
import textwrap
import threading
import time
import types

import pytest

from deskpilot import keylock, react, server, xutil

SAMPLE = """\
⎡ Virtual core pointer                    \tid=2\t[master pointer  (3)]
⎜   ↳ Virtual core XTEST pointer              \tid=4\t[slave  pointer  (2)]
⎜   ↳ ITE Tech. Inc. ITE Device(8910) Keyboard\tid=11\t[slave  pointer  (2)]
⎜   ↳ MSFT0001:01 04F3:309E Touchpad          \tid=13\t[slave  pointer  (2)]
⎣ Virtual core keyboard                   \tid=3\t[master keyboard (2)]
    ↳ Virtual core XTEST keyboard             \tid=5\t[slave  keyboard (3)]
    ↳ Video Bus                               \tid=6\t[slave  keyboard (3)]
    ↳ Power Button                            \tid=8\t[slave  keyboard (3)]
    ↳ Sleep Button                            \tid=9\t[slave  keyboard (3)]
    ↳ AT Translated Set 2 keyboard            \tid=15\t[slave  keyboard (3)]
    ↳ ITE Tech. Inc. ITE Device(8910) Keyboard\tid=17\t[slave  keyboard (3)]
    ↳ HTLTEK Usb Keyboard                     \tid=20\t[slave  keyboard (3)]
∼ Lenovo Keyboard                         \tid=22\t[floating slave]
"""
PHYSICAL = [(15, "AT Translated Set 2 keyboard"), (17, "ITE Tech. Inc. ITE Device(8910) Keyboard"),
            (20, "HTLTEK Usb Keyboard")]

FAKE_XINPUT = '''#!{py}
import fcntl, os, re, sys
d = os.environ["XINPUT_DIR"]
_lk = open(os.path.join(d, "lock"), "w")
fcntl.flock(_lk, fcntl.LOCK_EX)  # held until exit
with open(os.path.join(d, "xinput.log"), "a") as f:
    f.write(os.environ.get("DISPLAY", "") + " " + " ".join(sys.argv[1:]) + "\\n")
off_path = os.path.join(d, "off")
off = set(open(off_path).read().split()) if os.path.exists(off_path) else set()
op = sys.argv[1]
if op == "list":
    for line in open(os.path.join(d, "list.txt")):
        m = re.search(r"^.*?([^\\s↳⎜⎣⎡∼].*?)\\s+id=(\\d+)", line)
        if m and m.group(2) in off and "slave  keyboard" in line:
            line = "∼ " + m.group(1) + "\\tid=" + m.group(2) + "\\t[floating slave]\\n"
        sys.stdout.write(line)
    sys.exit(0)
if op == "enable" and os.path.exists(os.path.join(d, "fail_enable")):
    sys.exit(1)
(off.add if op == "disable" else off.discard)(sys.argv[2])
open(off_path, "w").write(" ".join(sorted(off)))
'''


# ---------------------------------------------------------------- motion streams

def _line(points, seconds_each, hz=250, t0=0.0):
    """(t, dx, dy) events along straight segments between points, seconds_each per segment."""
    out, t = [], t0
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        n = max(1, round(seconds_each * hz))
        px, py = x1, y1
        for i in range(1, n + 1):
            x, y = x1 + (x2 - x1) * i / n, y1 + (y2 - y1) * i / n
            t += 1 / hz
            out.append((t, x - px, y - py))
            px, py = x, y
    return out


def _curve(f, seconds, hz=250):
    """Events along a parametric path f(s), s from 0 to 1 over `seconds`."""
    out, (px, py) = [], f(0)
    n = round(seconds * hz)
    for i in range(1, n + 1):
        x, y = f(i / n)
        out.append((i / hz, x - px, y - py))
        px, py = x, y
    return out


def _run(events, shake=None):
    shake = shake or keylock.Shake()
    return [r for t, dx, dy in events if (r := shake.feed(t, dx, dy))]


def _zigzag(a, b, n, each):
    return _line([(0, 0)] + [(a, b) if i % 2 == 0 else (0, 0) for i in range(n)], each)


def test_shake_left_right_fires():
    got = _run(_zigzag(320, 0, 7, 0.15))  # 7 strokes = 6 reversals, 0.15 s each
    assert got and got[0].startswith("mouse shake (5 direction changes in")


def test_shake_up_down_and_diagonal_fire():
    assert _run(_zigzag(0, 300, 7, 0.15))
    assert _run(_zigzag(220, 220, 7, 0.15))


def test_shake_with_wobble_fires():
    """A real hand: a flat ellipse (320 x 60 px), 5 strokes a second."""
    assert _run(_curve(lambda s: (160 * math.cos(2 * math.pi * 4 * s), 30 * math.sin(2 * math.pi * 4 * s)), 1.6))


def test_too_few_reversals_do_not_fire():
    assert not _run(_zigzag(320, 0, 5, 0.15))  # 4 reversals


def test_slow_back_and_forth_does_not_fire():
    """Same strokes, half a second each (drawing, scrubbing a slider): not within SHAKE_WINDOW_S."""
    assert not _run(_zigzag(320, 0, 10, 0.5))


def test_wiggle_to_find_the_cursor_does_not_fire():
    """Fast but small: +-100 px wiggles, 8 a second, for 2 s."""
    assert not _run(_zigzag(200, 0, 16, 0.125))
    assert not _run(_zigzag(120, 0, 30, 0.06))


def test_small_jiggle_does_not_fire():
    assert not _run(_zigzag(80, 0, 12, 0.05))


def test_monitor_flicks_do_not_fire():
    # to the other monitor with an overshoot and a correction, back, and again
    pts = [(0, 0), (1900, 40), (1820, 40), (1840, 45), (100, 0), (20, 0), (40, 0), (1900, 30), (1830, 30)]
    assert not _run(_line(pts, 0.12))


def test_circles_do_not_fire():
    for r, per_s in ((100, 3), (60, 4), (300, 2), (25, 6)):
        ev = _curve(lambda s, r=r, k=per_s * 2: (r * math.cos(2 * math.pi * k * s), r * math.sin(2 * math.pi * k * s)),
                    2.0)
        assert not _run(ev), (r, per_s)


def test_slow_drawing_does_not_fire():
    """A signature-like scribble at drawing speed."""
    ev = _curve(lambda s: (400 * s + 40 * math.sin(2 * math.pi * 6 * s), 60 * math.sin(2 * math.pi * 3 * s)), 3.0)
    assert not _run(ev)


def test_turns_reset_the_count():
    """A square traced fast: four 90-degree corners, no reversals."""
    sq = [(0, 0), (300, 0), (300, 300), (0, 300), (0, 0)] * 3
    assert not _run(_line(sq, 0.08))


# ---------------------------------------------------------------- sources, raw parsing

def _info(src):
    return {4: ("Virtual core XTEST pointer", {}), 12: ("MSFT0001:01 04F3:309E Mouse", {}),
            30: ("Wacom tablet", {0: (True, 0, 32767), 1: (True, 0, 32767)})}[src]


def _through(sources, src, events, shake):
    got = []
    for t, dx, dy in events:
        d = sources.delta(src, {0: dx, 1: dy}, t)
        if d is not None and (r := shake.feed(t, *d)):
            got.append(r)
    return got


def test_deskpilot_own_drags_are_ignored():
    """deskpilot's XTest moves/drags (source = XTEST pointer) never count, the mouse's do."""
    zz = _zigzag(400, 0, 10, 0.05)
    sh = keylock.Shake()
    assert not _through(keylock.Sources(_info), 4, zz, sh)
    assert _through(keylock.Sources(_info), 12, zz, sh)


def test_unknown_source_is_ignored():
    def info(src):
        raise RuntimeError("BadDevice")
    assert keylock.Sources(info).delta(99, {0: 10.0, 1: 0.0}) is None


def test_absolute_source_is_scaled_and_lifts_reset():
    s = keylock.Sources(_info, screen=(3200, 1800))
    assert s.delta(30, {0: 1000.0, 1: 1000.0}, 0.0) == (0.0, 0.0)  # first position: no delta yet
    dx, dy = s.delta(30, {0: 1000.0 + 32767 / 10, 1: 1000.0}, 0.01)
    assert round(dx) == 320 and dy == 0
    assert s.delta(30, {0: 30000.0, 1: 30000.0}, 0.5) == (0.0, 0.0)  # pen lifted, put down elsewhere


def test_parse_raw():
    payload = struct.pack("=HIIHHI4x", 2, 123456, 0, 12, 1, 0) + struct.pack("=I", 0b11)
    payload += struct.pack("=iI", -3, 1 << 31) + struct.pack("=iI", 7, 0)  # -2.5, 7.0
    payload += struct.pack("=iI", -3, 0) + struct.pack("=iI", 7, 0)        # raw values (ignored)
    assert keylock.parse_raw(payload) == (2, 12, 123456, {0: -2.5, 1: 7.0})


def test_keyboards_filter():
    assert keylock.keyboards(SAMPLE) == PHYSICAL  # no XTEST, no pseudo keys, no disabled (floating)
    assert keylock.keyboards("") == []


# ---------------------------------------------------------------- lifecycle with a fake xinput

@pytest.fixture
def fake(tmp_path, monkeypatch):
    """Fake xinput on PATH, fake display, state in tmp, no X monitor."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (tmp_path / "list.txt").write_text(SAMPLE)
    (bin_ / "xinput").write_text(FAKE_XINPUT.format(py=sys.executable))
    (bin_ / "xinput").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_}:{os.environ['PATH']}")
    monkeypatch.setenv("XINPUT_DIR", str(tmp_path))
    monkeypatch.setenv("DISPLAY", ":fake")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.delenv("DESKPILOT_NO_KEYLOCK", raising=False)
    monkeypatch.setattr(keylock, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(keylock, "_monitor_ok", lambda disp: True)
    monkeypatch.setattr(keylock, "_monitor", None)
    monkeypatch.setattr(keylock, "_release_ours", lambda: None)
    monkeypatch.setattr(keylock, "_notice", lambda msg: None)
    monkeypatch.setattr(keylock, "_log", lambda msg, stderr=True: logs.append(msg))
    logs: list[str] = []
    for k, v in dict(_depth=0, _engaged=False, _want_off=False, _off=[], _cancel_at=None, _grace_until=0.0,
                     _warned=set(), _inflight={}, _entered_at=0.0, _wd=None).items():
        monkeypatch.setattr(keylock, k, v)
    monkeypatch.setattr(keylock, "_call", threading.local())
    monkeypatch.setattr(xutil, "_display", None)

    class F:
        path, state = tmp_path, tmp_path / "state"
        log = logs

        @staticmethod
        def calls():
            p = tmp_path / "xinput.log"
            return p.read_text().splitlines() if p.exists() else []

        @staticmethod
        def ops(op):
            return sorted(int(c.split()[2]) for c in F.calls() if c.split()[1] == op)

        @staticmethod
        def off():
            p = tmp_path / "off"
            return sorted(int(i) for i in p.read_text().split()) if p.exists() else []

        @staticmethod
        def fail_enable(on=True):
            p = tmp_path / "fail_enable"
            p.touch() if on else p.unlink()
    yield F
    wd = keylock._wd
    if wd is not None:
        with contextlib.suppress(Exception):
            wd.stdin.close()
        wd.wait(10)


def _state(fake):
    p = fake.state / f"{os.getpid()}.json"
    return json.loads(p.read_text()) if p.exists() else None


def test_held_disables_during_call_and_enables_after(fake):
    with keylock.held():
        assert fake.off() == [15, 17, 20]
        st = _state(fake)
        assert st["display"] == ":fake" and [tuple(d) for d in st["devices"]] == PHYSICAL
        with keylock.held():  # nested (run() calling act): no second lock
            pass
        assert fake.off() == [15, 17, 20]
    assert fake.off() == []
    assert fake.ops("disable") == [15, 17, 20]
    assert _state(fake) is None
    assert all(c.startswith(":fake ") for c in fake.calls())


def test_held_enables_after_an_exception(fake):
    with pytest.raises(ValueError):
        with keylock.held():
            raise ValueError("boom")
    assert fake.off() == []


def test_no_lock_when_off_sandbox_or_inactive(fake, monkeypatch):
    with keylock.held(active=False):
        pass
    monkeypatch.setenv("DESKPILOT_NO_KEYLOCK", "1")
    with keylock.held():
        pass
    monkeypatch.delenv("DESKPILOT_NO_KEYLOCK")
    monkeypatch.setattr(xutil, "_display", ":91")  # driving a sandbox: its keyboard isn't the user's
    with keylock.held():
        pass
    assert fake.calls() == []


def test_no_lock_without_shake_watcher(fake, monkeypatch):
    monkeypatch.setattr(keylock, "_monitor_ok", lambda disp: False)
    with keylock.held():
        assert fake.ops("disable") == []


def test_failed_enable_is_kept_pending_and_retried(fake):
    """xinput enable fails: never forgotten (state file, _off, watchdog lock), retried until it works."""
    fake.fail_enable()
    with keylock.held():
        pass
    assert fake.off() == [15, 17, 20]
    assert keylock._off == PHYSICAL and _state(fake) is not None
    keylock._check_cap(now=time.monotonic() + keylock.RETRY_S + 0.1)  # the monitor's retry: still failing
    assert fake.off() == [15, 17, 20] and _state(fake) is not None
    fake.fail_enable(False)
    keylock._check_cap(now=time.monotonic() + keylock.RETRY_S + 0.1)
    assert fake.off() == [] and keylock._off == [] and _state(fake) is None


def test_failed_enable_then_server_killed_watchdog_retries(fake):
    """The server dies while enable fails: the watchdog keeps retrying, then succeeds and cleans up."""
    fake.fail_enable()
    with keylock.held():
        pass
    wd = keylock._wd
    assert wd is not None and wd.poll() is None
    wd.stdin.close()  # = the server died
    time.sleep(1.5)
    assert wd.poll() is None and fake.off() == [15, 17, 20]  # still trying
    fake.fail_enable(False)
    wd.wait(10)
    assert fake.off() == []
    assert _state(fake) is None
    keylock._wd = None


def test_respawned_watchdog_learns_the_lock(fake):
    with keylock.held():
        keylock._wd.kill()
        keylock._wd.wait(5)
        keylock.extend(60)  # any change re-sends the whole lock, to a new watchdog
        wd = keylock._wd
        assert wd.poll() is None
        keylock._wd = None  # forget it, as a SIGKILLed server would
        wd.stdin.close()
        wd.wait(10)
        assert fake.off() == []  # the new watchdog re-enabled them
        keylock._off = []  # (the server never saw them come back; don't re-enable at exit)


# ---------------------------------------------------------------- cancellation

def _shake_soon(delay=0.15):
    t = threading.Timer(delay, keylock.trip, ("mouse shake (5 direction changes in 0.8 s)",))
    t.start()
    return t


def test_shake_cancels_mid_type(fake, monkeypatch):
    sent = []
    monkeypatch.setattr(xutil, "_x", lambda fn, *a: (_ for _ in ()).throw(xutil._NoXlib()))

    def run(*args, **kw):
        sent.append(args)
        if len(sent) == 1:
            keylock.trip("mouse shake (5 direction changes in 0.8 s)")
    monkeypatch.setattr(xutil, "run", run)
    with pytest.raises(keylock.StoppedByUser, match="cancelled by the user: mouse shake .*keyboard restored.*ask them"):
        with keylock.held():
            xutil.type_text("first line of text\nsecond line of text\nthird")
    assert len(sent) == 1  # nothing typed after the shake
    assert fake.off() == []


def test_shake_cancels_mid_wait(fake, monkeypatch):
    monkeypatch.setattr(server.xutil, "resolve_window", lambda t=None: (_ for _ in ()).throw(RuntimeError("no")))
    _shake_soon()
    t0 = time.monotonic()
    with pytest.raises(keylock.StoppedByUser):
        with keylock.held():
            server._wait("window", "never-appears", None, None, 10, 300)
    assert time.monotonic() - t0 < 0.6


def test_shake_cancels_mid_sequence(fake, monkeypatch):
    sent = []
    monkeypatch.setattr(server.xutil, "resolve_window",
                        lambda t=None: types.SimpleNamespace(id=1, hex="0x1", x=0, y=0, w=40, h=30, title="t"))
    monkeypatch.setattr(server.xutil, "focus_window", lambda w: None)
    monkeypatch.setattr(server.osd, "hide", lambda: None)
    monkeypatch.setattr(server, "_status", lambda: "ok")
    monkeypatch.setattr(server, "_do_input", lambda do, **kw: sent.append(kw.get("keys")) or f"{do} ok")
    monkeypatch.setattr(server, "_TOOL", types.SimpleNamespace(name="sequence"))
    _shake_soon()
    t0 = time.monotonic()
    with pytest.raises(keylock.StoppedByUser):
        with server._control():
            server.sequence.__wrapped__([{"do": "key", "keys": "a"}, {"do": "wait", "ms": 3000},
                                         {"do": "key", "keys": "never"}], window="0x1")
    assert time.monotonic() - t0 < 0.6 and sent == ["a"]


def test_shake_stops_play_frame_loop(fake):
    """play()'s guard probes through keylock.checked: the frame after a shake stops the loop."""
    g = react.Guard(1, active=lambda: 1, rect=lambda: (0, 0, 10, 10),
                    probe=keylock.checked(lambda: (5, 5, 0, bytes(32))))
    with pytest.raises(keylock.StoppedByUser):
        with keylock.held():
            g.start()
            _shake_soon(0.1)
            t0 = time.monotonic()
            why = None
            while not why and time.monotonic() - t0 < 3:  # the frame loop: guard.check() every frame
                time.sleep(1 / 30)
                why = g.check()
            assert "StoppedByUser" in why and time.monotonic() - t0 < 0.3


def test_queued_and_immediate_calls_are_refused_then_normal(fake, monkeypatch):
    monkeypatch.setattr(keylock, "CANCEL_HOLD_S", 0.3)
    keylock.begin_call()  # issued before the shake, queued behind the cancelled call
    with pytest.raises(keylock.StoppedByUser):
        with keylock.held():
            keylock.trip("mouse shake (5 direction changes in 0.8 s)")
    with pytest.raises(keylock.StoppedByUser):  # the queued one
        with keylock.held():
            pytest.fail("must not run")
    keylock.begin_call()  # issued right after the shake
    with pytest.raises(keylock.StoppedByUser):
        with keylock.held():
            pytest.fail("must not run")
    time.sleep(0.35)
    keylock.begin_call()  # issued after the hold: runs normally and locks again
    with keylock.held():
        keylock.check()
        assert fake.off() == [15, 17, 20]
    assert fake.off() == []


def _in_call(fn, call):
    """fn() in a fresh context bound to `call`, like a bgtasks job (its own asyncio task)."""
    import contextvars

    def run():
        keylock.bind(call)
        return fn()
    return contextvars.copy_context().run(run)


def test_model_cancel_restores_keyboard_and_stops_only_its_call(fake, monkeypatch):
    released = []
    monkeypatch.setattr(keylock, "_release_ours", lambda: released.append(1))
    call = keylock.Call()

    def body():
        with pytest.raises(keylock.StoppedByUser, match=r"cancelled by the model \(TaskStop\): the call stopped"):
            with keylock.held():
                assert fake.off() == [15, 17, 20]
                keylock.cancel(call)
                assert fake.off() == [] and released == [1]  # at once, not when the call ends
                _in_call(keylock.check, keylock.Call())  # another call's context: unaffected
                keylock.check()
        with pytest.raises(keylock.StoppedByUser):  # the same call trying to lock again
            with keylock.held():
                pytest.fail("must not run")
    _in_call(body, call)
    keylock.cancel(call)  # twice: nothing more
    assert released == [1]
    keylock.begin_call()  # no hold: the next call, issued at once, runs and locks
    with keylock.held():
        keylock.check()
        assert fake.off() == [15, 17, 20]
    assert fake.off() == []


def test_model_cancel_of_a_look_call_keeps_the_input_calls_keys(fake, monkeypatch):
    released = []
    monkeypatch.setattr(keylock, "_release_ours", lambda: released.append(1))
    look = keylock.Call()
    with keylock.held():  # an input call runs (no Call: a foreground call) beside a background look call
        keylock.cancel(look)
        assert fake.off() == [15, 17, 20] and released == []
        keylock.check()
    with pytest.raises(keylock.StoppedByUser):
        _in_call(keylock.check, look)


def test_model_cancel_works_without_the_keyboard_lock(monkeypatch):
    """DESKPILOT_NO_KEYLOCK=1 (conftest) / a sandbox: the cancel flag is independent of the lock."""
    monkeypatch.setattr(keylock, "_release_ours", lambda: None)
    monkeypatch.setattr(server.xutil, "resolve_window", lambda t=None: (_ for _ in ()).throw(RuntimeError("no")))
    call = keylock.Call()
    threading.Timer(0.15, keylock.cancel, (call,)).start()
    t0 = time.monotonic()

    def body():
        with pytest.raises(keylock.StoppedByUser):
            with keylock.held():
                server._wait("window", "never-appears", None, None, 10, 300)
    _in_call(body, call)
    assert time.monotonic() - t0 < 0.6


def test_shake_between_calls_refuses_only_the_immediate_next(fake, monkeypatch):
    monkeypatch.setattr(keylock, "CANCEL_HOLD_S", 0.2)
    keylock.trip("mouse shake (5 direction changes in 0.8 s)")  # during the grace, no call running
    keylock.check()  # no locked call: nothing to cancel, look-only work goes on
    keylock.begin_call()
    with pytest.raises(keylock.StoppedByUser):
        with keylock.held():
            pass
    time.sleep(0.25)
    keylock.begin_call()
    with keylock.held():
        pass


def test_server_keeps_serving_after_a_shake(fake, monkeypatch):
    """Through the real tool wrapper: the cancelled call fails with the reason, the next one works."""
    monkeypatch.setattr(keylock, "CANCEL_HOLD_S", 0.1)
    monkeypatch.setattr(server, "_do_input", lambda a, **kw: (keylock.trip("mouse shake (5 direction changes "
                                                                            "in 0.8 s)"), keylock.check()))
    monkeypatch.setattr(server.xutil, "resolve_window",
                        lambda t=None: types.SimpleNamespace(id=1, hex="0x1", x=0, y=0, w=40, h=30, title="t"))
    with pytest.raises(Exception, match="cancelled by the user: mouse shake"):
        server.input(action="key", keys="a")
    time.sleep(0.15)
    monkeypatch.setattr(server, "_do_input", lambda a, **kw: f"{a} ok ({fake.off()})")
    out = server.input(action="key", keys="a")
    assert "ok ([15, 17, 20])" in out  # locked again, ran normally
    assert fake.off() == []


def test_cap_reenables_a_hung_call(fake):
    with keylock.held():
        keylock._check_cap(now=time.monotonic() + keylock.CAP_S - 1)
        assert fake.off() == [15, 17, 20]
        keylock._check_cap(now=time.monotonic() + keylock.CAP_S + 1)
        assert fake.off() == [] and not keylock._armed()  # and no more shake watching
    assert fake.ops("enable") == [15, 17, 20]  # not twice
    assert any("cap" in m for m in fake.log)


def test_extend_for_long_calls(fake):
    with keylock.held():
        keylock.extend(100)  # play(duration_s=100): 100 + MARGIN_S
        keylock._check_cap(now=keylock._since + keylock.CAP_S + 5)
        assert fake.off() == [15, 17, 20]
        keylock._check_cap(now=keylock._since + 100 + keylock.MARGIN_S + 1)
        assert fake.off() == []


def test_stale_state_recovery(fake):
    fake.state.mkdir(parents=True)
    (fake.path / "off").write_text("15 17 20")
    p = subprocess.Popen(["true"])
    p.wait()  # a pid that is surely dead now
    devs = PHYSICAL + [(23, "Gone Keyboard")]  # 23: replugged since, not in the list: nothing to do
    (fake.state / f"{p.pid}.json").write_text(json.dumps({"pid": p.pid, "display": ":fake", "devices": devs}))
    # a live pid whose start time doesn't match: a reused pid, so the file is stale too
    (fake.state / "1.json").write_text(json.dumps({"pid": 1, "start": "0", "display": ":fake", "devices": []}))
    (fake.state / f"{os.getpid()}.json").write_text(json.dumps({"pid": os.getpid(), "display": ":fake",
                                                                 "devices": PHYSICAL}))
    keylock.recover()
    assert fake.off() == []
    assert not (fake.state / f"{p.pid}.json").exists() and not (fake.state / "1.json").exists()
    assert (fake.state / f"{os.getpid()}.json").exists()  # ours: not touched


def test_stale_state_kept_while_enable_fails(fake):
    fake.state.mkdir(parents=True)
    (fake.path / "off").write_text("15")
    fake.fail_enable()
    (fake.state / "999999999.json").write_text(json.dumps({"pid": 999999999, "display": ":fake",
                                                           "devices": PHYSICAL[:1]}))
    keylock.recover()
    assert (fake.state / "999999999.json").exists()


def _wait_for(cond, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_watchdog_reenables_after_parent_sigkill(fake):
    """A server SIGKILLed right after locking: its watchdog (own session) switches the keyboard back on."""
    child = textwrap.dedent(f"""
        import sys, time
        sys.path.insert(0, {os.path.dirname(os.path.dirname(keylock.__file__))!r})
        from deskpilot import keylock
        from pathlib import Path
        keylock.STATE_DIR = Path({str(fake.state)!r})
        keylock._monitor_ok = lambda disp: True
        keylock._engage()
        print("locked", keylock._wd.pid, flush=True)
        time.sleep(60)
    """)
    p = subprocess.Popen([sys.executable, "-c", child], stdout=subprocess.PIPE, text=True)
    try:
        line = p.stdout.readline().split()
        assert line[0] == "locked", line
        assert fake.off() == [15, 17, 20]
        os.kill(p.pid, signal.SIGKILL)
        p.wait(5)
        assert _wait_for(lambda: fake.off() == []), fake.calls()
        assert _wait_for(lambda: not (fake.state / f"{p.pid}.json").exists())
    finally:
        if p.poll() is None:
            p.kill()


def test_watchdog_cap(fake):
    """A hung server that never unlocks: the watchdog's own cap switches the keyboard back on."""
    fake.state.mkdir(parents=True)
    (fake.path / "off").write_text("15 17 20")
    wd = subprocess.Popen([sys.executable, keylock.__file__, str(os.getpid()), str(fake.state / "x.json")],
                          stdin=subprocess.PIPE, start_new_session=True)
    try:
        wd.stdin.write((json.dumps({"op": "lock", "display": ":fake", "devices": PHYSICAL, "cap": 0.3}) + "\n").encode())
        wd.stdin.flush()
        assert _wait_for(lambda: fake.off() == [], 5)
        assert wd.poll() is None  # still watching
        wd.stdin.write(b'{"op": "unlock"}\n')
        wd.stdin.flush()
    finally:
        wd.stdin.close()
        wd.wait(5)
    assert fake.ops("enable") == [15, 17, 20]  # EOF after unlock: nothing more to enable


# ---------------------------------------------------------------- server hook

def test_server_control_locks_input_tools_only(monkeypatch):
    seen = []

    @contextlib.contextmanager
    def held(active=True):
        seen.append(active)
        yield
    monkeypatch.setattr(server.keylock, "held", held)
    for name in ("input", "act", "sequence", "play", "clipboard", "window", "display", "process", "track"):
        server._TOOL.name = name
        with server._control():
            pass
    server._TOOL.name = None
    assert seen == [True] * 5 + [False] * 4
