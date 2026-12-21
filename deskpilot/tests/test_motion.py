"""Motion clips (capture.Recorder, server.clip), the rules reference kind, the result clock, saved
run() scripts and the atomic sandbox display claim. No X: fakes throughout."""
import multiprocessing
import os
import threading
import time

import numpy as np
import pytest

from deskpilot import capture, procs, react, server


# ---------------------------------------------------------------- recorder

class FakeGrabber:
    """A 200x100 window whose red square moves 10 px right per grab."""

    def __init__(self):
        self.rect, self.n, self.closed, self.moves = (0, 0, 200, 100), 0, False, []

    def grab(self):
        f = np.zeros((100, 200, 3), np.uint8)
        x = 10 * self.n % 180
        f[40:60, x:x + 20] = (0, 0, 255)
        self.n += 1
        return f

    def move(self, rect):
        self.moves.append(rect)
        self.rect = rect

    def close(self):
        self.closed = True


def test_recorder_keeps_a_small_ring_and_stops_when_idle():
    g = FakeGrabber()
    rec = capture.Recorder(g, lambda: (0, 0, 200, 100), fps=50, seconds=0.2, max_side=100, idle_s=0.4)
    time.sleep(0.25)
    fr = rec.frames()
    assert 8 <= len(fr) <= 11  # 0.2 s at 50 fps (+1)
    t, small, k, objs = fr[-1]
    assert small.shape == (50, 100, 3) and k == 0.5 and objs is None
    assert all(b[0] > a[0] for a, b in zip(fr, fr[1:]))
    rec.join(2)
    assert not rec.alive and rec.why_stopped.startswith("idle") and g.closed
    assert 0 <= rec.cpu < 0.5


def test_recorder_follows_moves_and_stops_when_the_window_goes():
    g, rects = FakeGrabber(), [(5, 5, 200, 100)]

    def rect():
        if not rects:
            raise RuntimeError("BadWindow")
        return rects[0]
    rec = capture.Recorder(g, rect, fps=50, seconds=1, idle_s=10)
    time.sleep(0.1)
    rects.clear()
    rec.join(2)
    assert g.moves == [(5, 5, 200, 100)] and rec.why_stopped.startswith("window gone") and g.closed


def test_recorder_detects_on_full_frames():
    seen = []
    rec = capture.Recorder(FakeGrabber(), lambda: (0, 0, 200, 100), fps=50, seconds=1, max_side=50, idle_s=10,
                           detect=lambda f, t: seen.append(f.shape) or ["obj"])
    time.sleep(0.1)
    rec.stop()
    rec.join()
    assert seen[0] == (100, 200, 3) and rec.frames()[0][3] == ["obj"]


# ---------------------------------------------------------------- clip

class Obj:
    def __init__(self, name, id, x, y):
        self.name, self.id, self.x, self.y = name, id, x, y


def frames(n=21, dt=0.1):
    """Recorded frames 0..2 s: a red square moving right; objects: player moves, enemy appears."""
    g, out = FakeGrabber(), []
    for i in range(n):
        objs = [Obj("player", 1, 10 * i, 50)] + ([Obj("enemy", 2, 150, 5 * i)] if i >= 10 else [])
        f = g.grab()
        out.append((100.0 + i * dt, f[::2, ::2].copy(), 0.5, objs))
    return out


def test_pick_spreads_frames_evenly():
    fr = frames()
    got = server._pick(fr, 6, fr[0][0], fr[-1][0])
    assert [round(t - 100, 1) for t, *_ in got] == [0.0, 0.4, 0.8, 1.2, 1.6, 2.0]
    assert len(server._pick(fr[:3], 6, 100, 100.2)) == 3


def test_motion_text_reports_boxes_and_object_moves():
    fr = frames()
    got = server._pick(fr, 3, fr[0][0], fr[-1][0])
    txt = server.motion_text(got, 102.0, (200, 100), "clip")
    lines = txt.splitlines()
    assert lines[0] == "clip"
    assert lines[1].startswith("-2.0→-1.0 s: ") and "box x0-120 y40-60" in lines[1]
    assert "player#1 0,50→200,50 (+200,+0)" in lines[-1] and "enemy#2 appeared at 150,100" in lines[-1]


class FakeRec:
    fps, seconds, cpu, started, alive = 10, 10, 0.012, 0.0, True

    def __init__(self, fr):
        self.fr = fr

    def frames(self, a, b):
        return [f for f in self.fr if a <= f[0] <= b]

    def touch(self):
        pass


@pytest.fixture
def clip_env(monkeypatch):
    fr = frames()
    now = [fr[-1][0]]

    class Win:
        id, hex, title, x, y, w, h = 0x5, "0x00000005", "game", 0, 0, 200, 100
    monkeypatch.setattr(server.xutil, "resolve_window", lambda w: Win)
    monkeypatch.setattr(server, "_watch", lambda win, **kw: FakeRec(fr))
    monkeypatch.setattr(server.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(server.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    return fr, now


def test_clip_image_is_one_strip_with_offsets(clip_env):
    out = server.clip("game", seconds=1.6, frames=5)
    assert len(out) == 2 and out[1].data[:2] == b"\xff\xd8"  # one JPEG
    text = out[0]
    assert "5 frames -1.6…+0.0 s" in text and "1.2% CPU" in text and "· t+" in text


def test_clip_text_only_and_since(clip_env, monkeypatch):
    fr, now = clip_env
    monkeypatch.setattr(server, "_T0", [100.0])
    out = server.clip("game", frames=3, since=1.0, image=False)
    assert len(out) == 1 and "3 frames -1.0…+0.0 s" in out[0]


def test_clip_after_records_the_next_seconds(clip_env):
    fr, now = clip_env
    now[0] = 101.0  # the frames from 101 to 102 are "the future" until clip sleeps through them
    out = server.clip("game", seconds=1, frames=3, after=True, image=False)
    assert "3 frames +0.0…+1.0 s" in out[0]


# ---------------------------------------------------------------- who starts a recorder

@pytest.fixture
def input_env(monkeypatch):
    """server.input() on fakes: one window, every X call recorded or a no-op."""
    from deskpilot import xutil
    win = xutil.Win(0x7, 0, 4343, "app.App", "app", 0, 0, 400, 300)
    sent, watched = [], []
    monkeypatch.setattr(xutil, "resolve_window", lambda w: win)
    monkeypatch.setattr(xutil, "focus_window", lambda w: None)
    monkeypatch.setattr(xutil, "active_window_id", lambda: win.id)
    monkeypatch.setattr(xutil, "is_own_terminal", lambda wid: False)
    monkeypatch.setattr(xutil, "key", lambda *a, **k: sent.append(a))
    monkeypatch.setattr(server, "_clear_stuck_modifiers", lambda: None)
    monkeypatch.setattr(server.osd, "show", lambda *a, **k: None)
    monkeypatch.setattr(server, "_status", lambda: "status")
    monkeypatch.setattr(server, "_watch", lambda w, **kw: watched.append(w))
    monkeypatch.setattr(server, "_RECORDERS", {})
    return win, sent, watched


def test_plain_input_never_starts_a_recorder(input_env):
    win, sent, watched = input_env
    assert "key ok" in server.input("key", keys="a", window="app")
    server.sequence([{"do": "key", "keys": "b"}, {"do": "key", "keys": "c"}], window="app")
    assert len(sent) == 3 and watched == []  # no 10 fps grab burning CPU behind a normal app


def test_plain_input_keeps_a_running_recorder_alive(input_env):
    win, sent, watched = input_env
    touched = []
    rec = type("Rec", (), {"touch": lambda s: touched.append(1)})()
    server._RECORDERS[(server.xutil.current_display(), win.id)] = rec
    server.input("key", keys="a", window="app")
    assert touched and watched == []


# ---------------------------------------------------------------- until="stable"

class Screen:
    """A 400x300 window on a fake clock. pip: an 80x48 corner overlay flipping every frame (a video);
    big: the left 60% of the window flipping every frame (a long repaint); change_at: the main content
    changes once at that time (a page load); caret: a 8x16 caret blinking every 0.1 s."""

    def __init__(self, now, pip=False, big=False, change_at=None, caret=False):
        self.now, self.pip, self.big, self.change_at, self.caret, self.n = now, pip, big, change_at, caret, 0

    def grab(self, rect):
        from PIL import Image
        assert rect == (0, 0, 400, 300)
        a = np.full((300, 400), 30, np.uint8)
        flip = self.n % 2
        self.n += 1
        if self.change_at is not None and self.now[0] >= self.change_at:
            a[96:296, 0:320] = 220
        if self.pip:
            a[0:48, 320:400] = 200 if flip else 0
        if self.big:
            a[:, 0:240] = 200 if flip else 0
        if self.caret and int(self.now[0] * 10) % 2:
            a[200:216, 8:16] = 255
        return Image.fromarray(a).convert("RGB")


@pytest.fixture
def stable_env(monkeypatch):
    from deskpilot import xutil
    win = xutil.Win(0x8, 0, 1, "browser.Firefox", "page", 0, 0, 400, 300)
    now, resolved = [100.0], []
    monkeypatch.setattr(server.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(server.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    monkeypatch.setattr(server.osd, "hide", lambda: None)
    monkeypatch.setattr(xutil, "resolve_window", lambda w: resolved.append(w) or win)
    monkeypatch.setattr(xutil, "geometry", lambda wid: (0, 0, 400, 300))

    def screen(**kw):
        s = Screen(now, **kw)
        monkeypatch.setattr(server.vision, "grab", s.grab)
        return s
    return screen, resolved


def after_s(got):
    return float(got.rpartition(" after ")[2].rstrip("s"))


def test_stable_on_a_static_window_resolves_it_once(stable_env):
    screen, resolved = stable_env
    screen()
    got = server._wait("stable", window="page", timeout=5, quiet_ms=300)
    assert 0.3 <= after_s(got) < 0.4 and resolved == ["page"]  # then geometry by id, no list scans


def test_stable_ignores_a_caret(stable_env):
    screen, _ = stable_env
    screen(caret=True)
    assert 0.3 <= after_s(server._wait("stable", window="page", timeout=5, quiet_ms=300)) < 0.4


def test_stable_ignores_a_playing_corner_video_but_waits_for_the_page(stable_env):
    screen, resolved = stable_env
    screen(pip=True)  # 60 cells flip every frame: far above the 8-cell tolerance on their own
    assert 0.3 <= after_s(server._wait("stable", window="page", timeout=5, quiet_ms=300)) < 0.5
    screen(pip=True, change_at=server.time.monotonic() + 0.2)  # page changes 0.2 s in (during quiet window)
    got = server._wait("stable", window="page", timeout=5, quiet_ms=300)
    assert 0.48 <= after_s(got) < 0.65, got  # the one-time page change 0.2 s in restarted the quiet period


def test_stable_still_waits_for_a_big_repaint(stable_env):
    screen, _ = stable_env
    screen(big=True)  # 60% of the window flipping every frame is not a corner widget
    with pytest.raises(RuntimeError, match="timed out after 1s waiting for stable"):
        server._wait("stable", window="page", timeout=1, quiet_ms=300)


def test_stable_resolves_again_when_the_window_is_replaced(stable_env, monkeypatch):
    screen, resolved = stable_env
    screen()

    def gone(wid):
        raise RuntimeError("BadWindow")
    monkeypatch.setattr(server.xutil, "geometry", gone)
    server._wait("stable", window="page", timeout=5, quiet_ms=100)
    assert len(resolved) > 1  # geometry by id failed: looked up by name again (raises once it's gone)


# ---------------------------------------------------------------- the reference kind

class O:
    def __init__(self, name, x, y):
        self.name, self.x, self.y, self.w, self.h, self.vx, self.vy, self.id = name, x, y, 10, 10, 0, 0, 1


def test_ref_kind_drives_dx_and_nearest():
    s = react.Scene([O("me", 100, 500), O("enemy", 900, 500), O("enemy", 150, 480)], 0, ref="me")
    c = react.Cond("enemy.dx == 50 and enemy.dy == -20")
    assert c.eval(s) and not c.eval(react.Scene(s_objs := [O("me", 100, 500), O("enemy", 150, 480)], 0))
    assert c.relative and not react.Cond("enemy.x > 0").relative and s_objs


def test_parse_ref_and_relative_count():
    r = react.parse([{"if": "enemy.dx < 50", "tap": "space"}, {"if": "coin.x > 3", "tap": "a"}], ref="me")
    assert r.ref == "me" and r.relative == 1
    assert react.parse({"rules": [{"if": "t > 1", "tap": "a"}], "ref": "hero"}).ref == "hero"
    with pytest.raises(ValueError):
        react.parse([{"if": "t > 1", "tap": "a"}], ref="count")


@pytest.fixture
def rules_play(monkeypatch):
    """server.play(rules=) on fakes: a tracker that only knows 'me' and 'enemy'."""
    class Win:
        id, hex, title, x, y, w, h = 0x6, "0x00000006", "game", 0, 0, 64, 48

    class Tr:
        def kinds(self):
            return ["me", "enemy"]

        def detect(self, f, t):
            return [O("me", 30, 40), O("enemy", 40, 10)]

    class G:
        rect = (0, 0, 64, 48)

        def check(self, held):
            return None

        def expect_pointer(self, x, y):
            pass
    sent = []
    monkeypatch.setattr(server, "_play_target", lambda w: Win)
    monkeypatch.setattr(server, "_tracker_of", lambda w: Tr())
    monkeypatch.setattr(server, "_play_guard", lambda w: (G(), lambda a, k: sent.append((a, k))))
    monkeypatch.setattr(server, "_watch", lambda win, **kw: None)
    monkeypatch.setattr(server, "_status", lambda: "status")
    monkeypatch.setattr(capture, "Grabber", lambda rect: type("Gr", (), {"grab": lambda s: np.zeros((48, 64, 3), np.uint8),
                                                                        "move": lambda s, r: None,
                                                                        "close": lambda s: None})())
    return sent


def test_rules_without_player_warn_plainly(rules_play):
    out = server.play("game", rules=[{"if": "enemy.dx < 50", "tap": "space"}], duration_s=0.2)
    assert "WARNING: 1 condition use .dx/.dy but no 'player' was seen (it was never learned" in out
    assert "pass ref='<the kind you control>'" in out and rules_play == []


def test_rules_with_ref_work(rules_play):
    out = server.play("game", rules=[{"if": "enemy.dx < 50", "tap": "space", "cooldown_ms": 10000}],
                      duration_s=0.2, ref="me")
    assert "WARNING" not in out and ("keydown", "space") in rules_play


# ---------------------------------------------------------------- clock

def test_every_result_gets_the_clock(monkeypatch):
    monkeypatch.setattr(server, "_T0", [time.monotonic() - 73.2])
    assert server._stamp("ok") == "ok\n· t+73 s"
    assert server._stamp(["a", 1]) == ["a\n· t+73 s", 1]
    assert server._stamp([1]) == [1, "· t+73 s"]
    with pytest.raises(Exception, match=r"· t\+73 s"):
        server.clip("no such window at all, surely 0x0")


# ---------------------------------------------------------------- saved run() scripts

class Win:
    id = 0x42


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "_SAVE_DIRS", {"policy": str(tmp_path / "p"), "script": str(tmp_path / "s")})
    monkeypatch.setattr(server, "_SAVED", {"policy": {}, "script": {}})
    return tmp_path


SCRIPT = "x = 1\nprint('speed', x)\n"


def test_scripts_save_run_by_name_and_patch(store):
    src, note = server._saved_source("script", Win, SCRIPT, None, None, "explore")
    assert "saved as 'explore'" in note and (store / "s" / "explore.py").read_text() == SCRIPT
    src, note = server._saved_source("script", Win, None, "explore", [{"old": "x = 1", "new": "x = 2"}], None)
    assert "x = 2" in src and "patched 'explore'" in note
    assert server._saved_source("script", Win, None, "explore", None, None)[0] == src
    assert not (store / "p").exists()  # scripts and policies are kept apart


@pytest.mark.parametrize("args,msg", [
    ((None, "ghost", None, None), "no saved script 'ghost'.*run\\(code=..., save_as=name\\)"),
    ((None, "explore", [{"old": "x", "new": "y"}], None), "patch refused, nothing changed: patch 0: old text occurs 2 times in the script"),
    ((None, "explore", [{"old": "nope", "new": "y"}], None), "occurs 0 times"),
    ((SCRIPT, "explore", None, None), "not both"),
    ((SCRIPT, None, [{"old": "a", "new": "b"}], None), "patch needs script_name"),
    ((None, None, None, None), "needs code= or script_name="),
    (("import os\n", None, None, "bad"), "script refused, not saved"),
])
def test_script_save_errors(store, args, msg):
    server._saved_source("script", Win, SCRIPT, None, None, "explore")
    with pytest.raises(RuntimeError, match=msg):
        server._saved_source("script", Win, *args)
    assert server._saved_source("script", Win, None, "explore", None, None)[0] == SCRIPT


# ---------------------------------------------------------------- atomic sandbox display claim

@pytest.fixture
def xdir(tmp_path, monkeypatch):
    socks = tmp_path / "X11-unix"
    socks.mkdir()
    monkeypatch.setattr(procs, "_X_SOCKS", str(socks))
    monkeypatch.setattr(procs, "_X_LOCK", str(tmp_path / ".X{n}-lock"))
    return tmp_path, socks


def _claim_in_child(q, start_evt):
    start_evt.wait()
    disp, path = procs._claim_display()
    q.put(disp)
    time.sleep(0.5)  # hold the claim while the other one claims


def test_two_concurrent_claims_get_different_displays(xdir):
    ctx = multiprocessing.get_context("fork")
    q, go = ctx.Queue(), ctx.Event()
    ps = [ctx.Process(target=_claim_in_child, args=(q, go)) for _ in range(4)]
    for p in ps:
        p.start()
    go.set()
    got = sorted(q.get(timeout=10) for _ in ps)
    for p in ps:
        p.join(10)
    assert len(set(got)) == 4, got
    # threads in one process too
    res = []
    ts = [threading.Thread(target=lambda: res.append(procs._claim_display()[0])) for _ in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len(set(res)) == 8
    for path in list(procs._CLAIMS):
        procs._release_claim(path)


def test_claims_skip_running_servers_and_reclaim_stale_ones(xdir):
    tmp, socks = xdir
    (socks / "X91").touch()                       # a server already on :91
    (tmp / ".X92-lock").write_text("12345\n")     # one starting on :92
    (socks / ".deskpilot-X93.claim").write_text("999999999\n")  # left by a dead deskpilot: no lock held
    disp, path = procs._claim_display()
    assert disp == ":93" and open(path).read().split()[0] == str(os.getpid())
    assert procs._claim_display()[0] == ":94"  # :93 is held now
    procs._release_claim(path)
    assert not os.path.exists(path)


def test_start_sandbox_retries_when_another_server_wins(xdir, monkeypatch):
    calls = []

    def fake_start(disp, claim, w, h, visible):
        calls.append(disp)
        assert os.path.exists(claim)
        if len(calls) == 1:
            raise procs._DisplayLost(disp)
        return procs.Sandbox(disp, "Xvfb", f"{w}x{h}", popen=None, claim=claim)
    monkeypatch.setattr(procs, "_start_server", fake_start)
    monkeypatch.setattr(procs, "_sweep_stale", lambda: None)
    monkeypatch.setattr(procs, "SANDBOX", None)
    monkeypatch.setattr(procs, "LOG_DIR", str(xdir[0] / "logs"))
    sb = procs.start_sandbox("100x100")
    assert calls == [":91", ":92"] and sb.display == ":92"
    assert not os.path.exists(os.path.join(xdir[1], ".deskpilot-X91.claim"))  # the lost claim is gone
    procs.SANDBOX = None


def test_x_lock_pid(xdir):
    (xdir[0] / ".X95-lock").write_text("      4242\n")
    assert procs._x_lock_pid(":95") == 4242 and procs._x_lock_pid(":96") is None
