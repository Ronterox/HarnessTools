"""run() scripts (policy.Script + react.ScriptApi) and saved/patched policies. No X: fakes for the display."""
import os
import textwrap
import time

import numpy as np
import pytest

from deskpilot import policy, react, server


class Guard:
    """Fake play guard: trips with `why` once `trip_after` checks have passed (None = never)."""

    def __init__(self, trip_after=None, why="user input: key (keycode 38)"):
        self.rect, self.n, self.trip_after, self.why, self.ptr = (100, 50, 64, 48), 0, trip_after, why, None

    def check(self, held):
        self.n += 1
        return self.why if self.trip_after is not None and self.n > self.trip_after else None

    def expect_pointer(self, x, y):
        self.ptr = (x, y)


class Desk:
    """A fake window: the frame turns white once 'space' has been pressed; Left/Right shift a block."""

    def __init__(self):
        self.sent, self.x, self.lit = [], 20, False

    def send(self, action, arg):
        self.sent.append((action, arg))
        if action == "keydown":
            self.x += {"Left": -5, "Right": 5}.get(arg, 0)
            self.lit = self.lit or arg == "space"

    def grab(self):
        f = np.full((48, 64, 3), 255 if self.lit else 0, np.uint8)
        f[10:20, self.x:self.x + 8] = (0, 0, 255)
        return f


def run(code, guard=None, desk=None, timeout_s=10, state=None, args=None, ocr=None):
    desk = desk or Desk()
    guard = guard or Guard()
    sc = policy.Script(textwrap.dedent(code), state=state, args=args, timeout_s=timeout_s)
    api = react.ScriptApi(guard=guard, send=desk.send, grab=desk.grab, put_frame=sc.put_frame,
                          ocr=ocr or (lambda region: [(30, 12, "Score 10"), (30, 40, "Press space")]),
                          wait_for=lambda c, t, to, q: (_ for _ in ()).throw(RuntimeError("timed out")) if t == "never"
                          else f"{c} ok", title=lambda: "My Game", take_image=sc.take_image, norm=str)
    try:
        res = sc.run(api.handlers())
    finally:
        sc.close()
    assert sc.proc is None or sc.proc.poll() is not None  # the child never outlives run()
    return res, api, desk


# ---------------------------------------------------------------- the fast path works

def test_explore_by_keys_and_diffs_prints_text():
    res, api, desk = run("""
        base = api.frame()
        for k in ["Left", "Right", "space"]:
            api.tap(k, 20)
            f = api.frame()
            d = api.diff(base, f)
            print(k, d["bbox"], round(d["fraction"], 3))
            base = f
        {"title": api.title(), "ocr": api.ocr(find="space"), "grid": api.grid(0, 0, 64, 48, 1, 2).astype(int).tolist()}
    """)
    assert res["kind"] == "done", res
    lines = res["output"].splitlines()
    assert lines[0].startswith("Left (15, 10, 13, 10)") and lines[1].startswith("Right (15, 10, 13, 10)")
    assert lines[2] == "space (0, 0, 64, 48) 0.974"
    assert '"title": "My Game"' in res["result"] and '[[30, 40, "Press space"]]' in res["result"]
    assert [a for a, _ in desk.sent] == ["keydown", "keyup"] * 3 and api.inputs == 3


def test_wait_until_change_and_text_and_timeouts():
    desk = Desk()
    res, api, _ = run("""
        r1 = api.wait_until("change", timeout=0.3)
        api.tap("space", 10)
        r2 = api.wait_until("text", text="Go")
        r3 = api.wait_until("text", text="never", timeout=0.2)
        print(r1["ok"], r2["ok"], r3["ok"])
    """, desk=desk)
    assert res["output"].strip() == "False True False", res


def test_click_is_window_coords_and_checked():
    res, api, desk = run("api.click(10, 20)\napi.click(500, 5)\n")
    assert desk.sent == [("click", (110, 70))] and res["kind"] == "error"
    assert "outside the window" in res["error"]


def test_state_and_args_persist_across_runs():
    res, _, _ = run("api.state['n'] = api.state.get('n', 0) + api.args['k']", args={"k": 2})
    res2, _, _ = run("api.state['n'] += 1\napi.state['n']", state=res["state"], args={})
    assert res["state"] == {"n": 2} and res2["state"] == {"n": 3} and res2["result"] == "3"


# ---------------------------------------------------------------- guards, timeouts, caps, images

def test_guard_stops_api_input_at_once():
    desk = Desk()
    res, api, _ = run("api.keys('Right Right Right Right', 30)\nprint('not reached')", guard=Guard(trip_after=3),
                      desk=desk)
    assert res["kind"] == "stopped" and res["msg"].startswith("user input")
    downs = [k for a, k in desk.sent if a == "keydown"]
    ups = [k for a, k in desk.sent if a == "keyup"]
    assert len(downs) < 4 and len(ups) == len(downs)  # every press released before the stop
    assert "not reached" not in res.get("output", "")


def test_guard_also_stops_reads_and_waits():
    res, _, _ = run("api.wait(5000)", guard=Guard(trip_after=10, why="lost focus"))
    assert res["kind"] == "stopped" and res["msg"] == "lost focus"


def test_runaway_script_is_killed_at_timeout():
    t0 = time.monotonic()
    res, _, _ = run("while True:\n    pass\n", timeout_s=1)
    assert res["kind"] == "killed" and "timed out" in res["msg"]
    assert time.monotonic() - t0 < 3


def test_long_api_wait_is_cut_at_timeout():
    t0 = time.monotonic()
    res, _, _ = run("api.wait(60000)", timeout_s=1)
    assert res["kind"] in ("stopped", "killed") and "timed out" in res["msg"]
    assert time.monotonic() - t0 < 3


def test_printed_output_is_capped():
    res, _, _ = run("for i in range(2000):\n    print('line', i)\n")
    assert len(res["output"]) <= policy.OUTPUT_MAX + 100
    assert res["output"].startswith("line 0\nline 1\n") and "output capped at 4096 chars" in res["output"]


def test_show_is_opt_in_once_and_small():
    res, api, _ = run("api.frame()")
    assert api.image is None
    res, api, _ = run("api.show(api.frame(), max_side=32)")
    assert res["kind"] == "done" and api.image.shape == (24, 32, 3) and api.image[7, 12, 2] == 255 and api.image[20, 30, 2] == 0
    res, api, _ = run("f = api.frame()\napi.show(f)\napi.show(f)")
    assert res["kind"] == "error" and "once per run" in res["error"]


def test_traceback_and_api_errors_reach_the_result():
    res, _, _ = run("def f(v):\n    return 1 / v\n\nf(0)\n")
    assert res["kind"] == "error" and "line 2, in f" in res["error"] and "ZeroDivisionError" in res["error"]
    res, _, _ = run("try:\n    api.wait_until('bogus')\nexcept RuntimeError as e:\n    print('caught', e)\n")
    assert res["output"].startswith("caught ValueError: wait_until cond must be")


# ---------------------------------------------------------------- escapes: exactly as for policies

@pytest.mark.parametrize("src", [
    "import os", "import subprocess", "import socket", "import ctypes", "__import__('os')",
    "().__class__.__bases__", "api._call('frame')", "api.frame.__globals__", "g = (i for i in [1])\ng.gi_frame",
])
def test_script_static_check_refuses(src):
    with pytest.raises(ValueError):
        policy.Script(src)


@pytest.mark.parametrize("body", [
    "open({path!r}, 'w').write('x')", "eval('1')", "exec('x = 1')", "getattr(api, '_call')('frame')",
    "getattr((), '__class__')", "np.os.environ['HOME']", "np.save({path!r}, api.frame())",
    "cv2.imwrite({path!r} + '.png', api.frame())", "cv2.os.system('touch ' + {path!r})", "random.os.environ",
])
def test_script_runtime_escapes_fail_with_no_effect(body, tmp_path):
    path = str(tmp_path / "pwned")
    res, _, _ = run(f"import numpy as np\nimport cv2\nimport random\nprint({body.format(path=path)})\n")
    assert res["kind"] == "error" and res["error"], res
    assert os.listdir(tmp_path) == []


# ---------------------------------------------------------------- saved and patched policies

class Win:
    id = 0x42


POL = "def step(ctx):\n    speed = 3\n    return [('tap', 'space')]\n"


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "_SAVE_DIRS", {"policy": str(tmp_path), "script": str(tmp_path / "scripts")})
    monkeypatch.setattr(server, "_SAVED", {"policy": {}, "script": {}})
    return tmp_path


def test_save_run_by_name_and_patch(store):
    src, note = server._policy_source(Win, POL, None, None, "dodge")
    assert src == POL and "saved as 'dodge'" in note and (store / "dodge.py").read_text() == POL
    src, _ = server._policy_source(Win, None, "dodge", None, None)
    assert src == POL
    src, note = server._policy_source(Win, None, "dodge", [{"old": "speed = 3", "new": "speed = 5"}], None)
    assert "speed = 5" in src and "patched 'dodge' (1 edit)" in note
    assert server._policy_source(Win, None, "dodge", None, None)[0] == src  # the patch was saved

    class Other:
        id = 0x99
    assert server._policy_source(Other, None, "dodge", None, None)[0] == src  # the global copy
    server._SAVED["policy"].clear()
    assert server._policy_source(Other, None, "dodge", None, None)[0] == src  # from disk


@pytest.mark.parametrize("patch,msg", [
    ([{"old": "nope", "new": "x"}], "occurs 0 times"),
    ([{"old": "t", "new": "x"}], "must be unique"),
    ([{"old": "speed = 3"}], "exactly the string keys"),
    ([], "non-empty list"),
    ([{"old": "def step(ctx):", "new": "def stop(ctx):"}], "not saved"),  # result fails the check
])
def test_patch_errors_change_nothing(store, patch, msg):
    server._policy_source(Win, POL, None, None, "dodge")
    with pytest.raises(RuntimeError, match=msg):
        server._policy_source(Win, None, "dodge", patch, None)
    assert server._policy_source(Win, None, "dodge", None, None)[0] == POL


def test_policy_name_errors(store):
    with pytest.raises(RuntimeError, match="no saved policy 'ghost'"):
        server._policy_source(Win, None, "ghost", None, None)
    with pytest.raises(RuntimeError, match="names are"):
        server._policy_source(Win, POL, None, None, "../evil")
    with pytest.raises(RuntimeError, match="not both"):
        server._policy_source(Win, POL, "dodge", None, None)
    with pytest.raises(RuntimeError, match="needs policy_name"):
        server._policy_source(Win, POL, None, [{"old": "a", "new": "b"}], None)
    with pytest.raises(RuntimeError, match="not saved"):
        server._policy_source(Win, "import os\ndef step(ctx): pass", None, None, "bad")
    assert not (store / "bad.py").exists()


# ---------------------------------------------------------------- concurrency: look while play() runs

class PlayWin:
    id, hex, title, x, y, w, h = 0x77, "0x00000077", "game", 0, 0, 64, 48


@pytest.fixture
def slow_play(monkeypatch):
    """server.play() with its display work faked: it runs 1.5 s, holding input like the real one."""
    import threading
    monkeypatch.setattr(server, "_play_target", lambda window: PlayWin)
    monkeypatch.setattr(server, "_policy_source", lambda *a: ("def step(ctx): pass", ""))
    monkeypatch.setattr(server, "_play_policy", lambda *a: time.sleep(1.5) or "stopped: duration")
    monkeypatch.setattr(server.vision, "screenshot", lambda rect, **kw: (b"jpeg", "note"))
    monkeypatch.setattr(server, "_rect", lambda window, region: (0, 0, 64, 48))
    monkeypatch.setattr(server.osd, "hide", lambda: None)
    monkeypatch.setattr(server, "_watch", lambda win, **kw: None)  # no background recording in tests
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("play", server.play("game", policy="x", duration_s=1.5)))
    t.start()
    deadline = time.monotonic() + 2
    while not server._BUSY and time.monotonic() < deadline:
        time.sleep(0.005)
    assert server._BUSY, "play() never started"
    yield out
    t.join()
    assert out["play"].startswith("stopped: duration\n· t+") and not server._BUSY


def test_screenshot_returns_fast_while_play_runs(slow_play):
    t0 = time.monotonic()
    res = server.screenshot(region="0,0,64,48")
    assert time.monotonic() - t0 < 0.5 and server._BUSY  # play() still going
    assert res[0].startswith("note\n· t+")


def test_input_fails_at_once_while_play_runs(slow_play):
    for call in (lambda: server.input("key", keys="space", window="game"),
                 lambda: server.play("game", policy="x"),
                 lambda: server.sequence([{"do": "key", "keys": "a"}]),
                 lambda: server.display("desktop")):
        t0 = time.monotonic()
        with pytest.raises(Exception, match=r"play\(\) is running on 0x00000077 'game'; it ends at t\+\d+s"):
            call()
        assert time.monotonic() - t0 < 0.3


def test_input_lock_is_free_again_after_play(slow_play):
    while server._BUSY:
        time.sleep(0.02)
    time.sleep(0.05)
    assert server._try_control()  # what the next input call takes
    server._CALL_LOCK.release()
