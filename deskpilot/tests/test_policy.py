"""policy.py + react.run_policy: the sandboxed policy child, its escapes and limits, and the loop. No X."""
import os
import signal
import subprocess
import sys
import textwrap
import time

import numpy as np
import pytest

from deskpilot import policy, react

SRC = os.path.join(os.path.dirname(__file__), "..", "src")
FRAME = np.zeros((40, 60, 3), np.uint8)


def run1(src, frame=FRAME, objs=(), **kw):
    """Start a policy, one step; (actions, logs, ms). Always kills the child."""
    p = policy.Policy(textwrap.dedent(src), **kw)
    try:
        p.start()
        return p.step(frame, 0.5, 0.016, list(objs), 0)
    finally:
        p.close()
        assert p.proc is None or p.proc.poll() is not None


# ---------------------------------------------------------------- static check

@pytest.mark.parametrize("src", [
    "import os\ndef step(ctx): pass",
    "import subprocess\ndef step(ctx): pass",
    "import socket\ndef step(ctx): pass",
    "import ctypes\ndef step(ctx): pass",
    "from ctypes import CDLL\ndef step(ctx): pass",
    "import numpy.ctypeslib\ndef step(ctx): pass",
    "from . import x\ndef step(ctx): pass",
    "from numpy import *\ndef step(ctx): pass",
    "def step(ctx):\n    __import__('os')",
    "def step(ctx):\n    return ().__class__.__bases__[0].__subclasses__()",
    "def step(ctx):\n    return ctx.__class__",
    "def step(ctx):\n    return ctx._logs",
    "def step(ctx):\n    g = (i for i in [1])\n    return g.gi_frame.f_back.f_globals",
    "def step(ctx):\n    return __builtins__",
    "def step(ctx):\n    match ctx:\n        case object(__class__=c): return c",
    "def step(ctx):\n    ctx.frame.tofile('x')",
    "def setup(ctx): pass",  # no step
    "def step(ctx) pass",     # syntax
])
def test_static_check_refuses(src):
    with pytest.raises(ValueError):
        policy.Policy(src)


# ---------------------------------------------------------------- runtime escapes (real child)

@pytest.mark.parametrize("body", [
    "open({path!r}, 'w').write('x')",
    "eval('1')",
    "exec('x = 1')",
    "compile('1', 'f', 'eval')",
    "getattr((), '__class__')",
    "getattr(type(ctx), 'mro')()",
    "setattr(ctx, '_logs', None)",
    "np.os.environ['HOME']",
    "np.lib.stride_tricks.as_strided(ctx.frame, (10 ** 6,), (8,))",
    "np.save({path!r}, ctx.frame)",
    "np.ctypeslib",
    "cv2.os.system('touch ' + {path!r})",
    "cv2.imwrite({path!r} + '.png', ctx.frame)",
    "statistics.random.os",
    "random.os.environ",
    "collections.abc.sys",
])
def test_runtime_escapes_fail_with_no_effect(body, tmp_path):
    path = str(tmp_path / "pwned")
    src = (f"import numpy as np\nimport cv2\nimport statistics, random, collections.abc\n"
           f"def step(ctx):\n    return [('stop', str({body.format(path=path)}))]\n")
    with pytest.raises(policy.PolicyError) as ei:
        run1(src)
    assert ei.value.kind == "error" and ei.value.tb, ei.value
    assert os.listdir(tmp_path) == []


def test_import_inside_step_of_a_hidden_module_fails():
    with pytest.raises(policy.PolicyError) as ei:
        run1("def step(ctx):\n    from numpy import load\n    return None\n")
    assert "ImportError" in ei.value.tb


def test_os_layer_refuses_files_processes_signals_sockets(tmp_path):
    """Below the namespace: after _lockdown even real os/socket calls fail (seccomp + rlimits)."""
    victim = tmp_path / "victim"
    victim.write_text("keep")
    code = textwrap.dedent(f"""
        import os, socket
        from deskpilot import policy
        policy._lockdown(30)
        out = []
        for name, fn in [("open", lambda: open("/etc/hostname").read()),
                         ("create", lambda: open({str(tmp_path / 'new')!r}, "w")),
                         ("unlink", lambda: os.unlink({str(victim)!r})),
                         ("kill", lambda: os.kill(os.getppid(), 0)),
                         ("socket", lambda: socket.socket()),
                         ("fork", lambda: os.fork()),
                         ("environ", lambda: os.environ["HOME"])]:
            try:
                fn()
                out.append(name + "=ALLOWED")
            except Exception as e:
                out.append(name + "=" + type(e).__name__)
        print(" ".join(out))
    """)
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30,
                       env={"PYTHONPATH": SRC, "OPENBLAS_NUM_THREADS": "1"})
    assert r.returncode == 0, r.stderr
    got = dict(kv.split("=") for kv in r.stdout.split())
    assert got == {"open": "PermissionError", "create": "PermissionError", "unlink": "PermissionError",
                   "kill": "PermissionError", "socket": "PermissionError", "fork": "PermissionError",
                   "environ": "KeyError"}, got  # the child is started with an empty environment
    assert victim.read_text() == "keep" and not (tmp_path / "new").exists()


def test_child_environment_and_cwd_are_empty():
    acts, _, _ = run1("import numpy as np\ndef step(ctx):\n    return [('stop', 'ok')]\n")
    assert acts == [["stop", "ok"]]
    p = policy.Policy("def step(ctx): pass")
    try:
        p.start()
        with open(f"/proc/{p.pid}/environ", "rb") as f:
            env = dict(kv.split(b"=", 1) for kv in f.read().split(b"\0") if kv)
        assert not {b"DISPLAY", b"XAUTHORITY", b"DBUS_SESSION_BUS_ADDRESS", b"HOME"} & set(env)
        assert os.readlink(f"/proc/{p.pid}/cwd").startswith(os.path.join(os.path.realpath("/tmp"), "deskpilot-policy-")) \
            or "deskpilot-policy-" in os.readlink(f"/proc/{p.pid}/cwd")
    finally:
        p.close()


# ---------------------------------------------------------------- limits

def test_runaway_loop_is_killed_and_reported():
    p = policy.Policy("def step(ctx):\n    while True:\n        pass\n", budget_ms=50)
    p.start()
    t0 = time.monotonic()
    with pytest.raises(policy.PolicyError) as ei:
        p.step(FRAME, 0, 0, [], 0)
    assert ei.value.kind == "killed" and "200 ms" in ei.value.msg
    assert time.monotonic() - t0 < 1.0
    assert p.proc.poll() is not None  # killed, not left spinning
    p.close()


def test_runaway_setup_is_killed():
    p = policy.Policy("def setup(ctx):\n    while True:\n        pass\ndef step(ctx): pass\n")
    with pytest.raises(policy.PolicyError) as ei:
        p.start()
    assert ei.value.kind == "killed"
    assert p.proc.poll() is not None
    p.close()


@pytest.mark.parametrize("bomb", ["bytearray(4 << 30)", "[0] * (2 ** 31)",
                                  "x = []\n    while True:\n        x.append(bytearray(50 << 20))"])
def test_memory_bombs_are_stopped_and_reported(bomb):
    with pytest.raises(policy.PolicyError) as ei:
        run1(f"def step(ctx):\n    {bomb}\n", budget_ms=1000)
    assert ei.value.kind in ("error", "killed", "died")
    assert "MemoryError" in ei.value.tb or ei.value.kind != "error", ei.value.tb


def test_traceback_reaches_the_result():
    src = "def helper(v):\n    return 10 / v\n\ndef step(ctx):\n    return helper(0)\n"
    with pytest.raises(policy.PolicyError) as ei:
        run1(src)
    tb = ei.value.tb
    assert ei.value.kind == "error" and "ZeroDivisionError" in tb
    assert 'line 2, in helper' in tb and "return 10 / v" in tb and "line 5, in step" in tb
    assert "deskpilot" not in tb  # only the policy's own frames


def test_bad_actions_are_errors():
    with pytest.raises(policy.PolicyError) as ei:
        run1("def step(ctx):\n    return [('rm', '-rf')]\n")
    assert "bad action" in ei.value.tb


# ---------------------------------------------------------------- ctx

def test_ctx_frame_grid_objs_args_and_logs():
    f = np.zeros((40, 60, 3), np.uint8)
    f[:20, :30] = (255, 0, 0)  # top-left quarter blue (BGR)
    f[20:, 30:] = (0, 0, 200)
    src = """
        import numpy as np
        def setup(ctx):
            ctx.log("setup sees args", ctx.args["k"])
        def step(ctx):
            g = ctx.grid(0, 0, 60, 40, 2, 2)
            print("shape", ctx.frame.shape, "objs", [(o.name, o.x) for o in ctx.objs], "t", ctx.t)
            return [("stop", repr(g.astype(int).tolist()))]
    """

    class O:
        name, x, y, w, h, vx, vy, score, id = "coin", 7, 8, 3, 3, 1.5, 0, 0.9, 4
    p = policy.Policy(textwrap.dedent(src), args={"k": 3})
    try:
        assert p.start() == ["setup sees args 3"]
        acts, logs, ms = p.step(f, 0.5, 0.016, [O()], 0)
    finally:
        p.close()
    assert acts == [["stop", "[[[255, 0, 0], [0, 0, 0]], [[0, 0, 0], [0, 0, 200]]]"]]
    assert logs == ["shape (40, 60, 3) objs [('coin', 7)] t 0.5"] and ms >= 0


def test_ctx_frame_is_a_copy_and_buffer_grows():
    src = """
        def step(ctx):
            ctx.state.setdefault("seen", []).append(int(ctx.frame.sum()) + ctx.frame.shape[0] * 1000)
            return None
    """
    p = policy.Policy(textwrap.dedent(src))
    try:
        p.start()
        p.step(np.ones((10, 10, 3), np.uint8), 0, 0, [], 0)
        p.step(np.full((800, 700, 3), 2, np.uint8), 0, 0, [], 0)  # bigger than the first buffer
        st = p.finish()
    finally:
        p.close()
    assert st == {"seen": [300 + 10000, 800 * 700 * 3 * 2 + 800000]}


def test_state_persists_across_play_calls_and_numpy_is_kept_as_lists():
    src = """
        import numpy as np
        def setup(ctx):
            ctx.state["runs"] = ctx.state.get("runs", 0) + 1
        def step(ctx):
            ctx.state["last"] = np.array([1, 2])
            return None
    """
    state = None
    for want in (1, 2, 3):
        p = policy.Policy(textwrap.dedent(src), state=state)
        p.start()
        p.step(FRAME, 0, 0, [], 0)
        state = p.finish()
        assert state == {"runs": want, "last": [1, 2]}
    p = policy.Policy("def step(ctx):\n    ctx.state['f'] = step\n")
    p.start()
    p.step(FRAME, 0, 0, [], 0)
    assert p.finish() is None and "function" in p.state_error


def test_child_dies_with_the_parent():
    code = textwrap.dedent("""
        import sys, time
        from deskpilot import policy
        p = policy.Policy("def step(ctx): pass")
        p.start()
        print(p.pid, flush=True)
        time.sleep(60)
    """)
    parent = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True,
                              env={**os.environ, "PYTHONPATH": SRC})
    try:
        child = int(parent.stdout.readline())
        assert os.path.exists(f"/proc/{child}")
        parent.send_signal(signal.SIGKILL)
        parent.wait()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            try:
                with open(f"/proc/{child}/stat") as f:
                    if f.read().rsplit(")", 1)[1].split()[0] == "Z":
                        break
            except FileNotFoundError:
                break
            time.sleep(0.02)
        else:
            os.kill(child, signal.SIGKILL)
            pytest.fail("policy child outlived its parent")
    finally:
        if parent.poll() is None:
            parent.kill()


# ---------------------------------------------------------------- the loop (fake policy, fake clock)

class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now

    def sleep(self, dt):
        self.now += max(0.0, dt)


class FakePolicy:
    """step() returns script(t, pending) and costs 1 ms of fake time."""

    def __init__(self, clock, script, budget_ms=50, ms=1.0):
        self.clock, self.script, self.budget_ms, self.ms, self.seen = clock, script, budget_ms, ms, []

    def step(self, frame, t, dt, objs, pending):
        self.clock.now += self.ms / 1000
        self.seen.append((round(t, 3), pending))
        return self.script(t, pending), [], self.ms


def loop(pol, clock, duration=1.0, fps=50, guard=None):
    sent = []

    def send(a, arg):
        sent.append((round(clock.now - 100, 4), a, arg))
    released = []
    res = react.run_policy(pol, duration_s=duration, fps=fps, grab=lambda: FRAME, detect=None, send=send,
                           release_all=lambda: released.append(1), guard=guard, origin=(500, 300),
                           norm=lambda c: c.capitalize() if c == "left" else c, clock=clock, sleep=clock.sleep)
    assert released == [1]
    return res, sent


def test_keys_are_queued_without_blocking_frames():
    c = Clock()
    pol = FakePolicy(c, lambda t, pending: [("keys", "a b c d", 100)] if t == 0 else [])
    res, sent = loop(pol, c)
    downs = [(t, k) for t, a, k in sent if a == "keydown"]
    ups = [(t, k) for t, a, k in sent if a == "keyup"]
    assert [k for _, k in downs] == ["a", "b", "c", "d"]
    assert [round(b[0] - a[0], 3) for a, b in zip(downs, downs[1:])] == [0.1, 0.1, 0.1]  # on time, between frames
    assert all(0.049 <= u[0] - d[0] <= 0.052 for d, u in zip(downs, ups))  # each held min(50 ms, 60% of gap)
    assert 48 <= res.frames <= 51  # 50 fps kept while the keys went out
    assert [p for t, p in pol.seen[:7]] == [0, 3, 3, 3, 3, 3, 2]  # ctx.pending counts down (a went at once)


def test_actions_tap_down_up_click_stop_and_latency():
    c = Clock()

    def script(t, pending):
        if t < 0.01:
            return [("tap", "space", 40), ("down", "left"), ("click", 10, 20)]
        if 0.2 < t < 0.23:
            return [("up", "left")]
        if t > 0.5:
            return [("stop", "done")]
        return []
    res, sent = loop(FakePolicy(c, script), c)
    assert [(a, k) for _, a, k in sent] == [("keydown", "space"), ("keydown", "Left"), ("click", (510, 320)),
                                           ("keyup", "space"), ("keyup", "Left")]
    assert res.reason == "policy stop: done" and res.inputs == 4
    assert res.latencies_ms[0] == pytest.approx(1.0) and res.step_ms[0] == 1.0


def test_policy_errors_and_bad_actions_stop_with_traceback():
    c = Clock()

    class Boom(FakePolicy):
        def step(self, *a):
            raise policy.PolicyError("error", "ZeroDivisionError: x", "Traceback (policy frames):\n  line 3")
    res, _ = loop(Boom(c, None), c)
    assert res.reason == "policy error: ZeroDivisionError: x" and "line 3" in res.traceback
    res, sent = loop(FakePolicy(c, lambda t, p: [("click", 999, 5)]), c)
    assert res.reason.startswith("policy error: bad action: click 999,5 is outside") and sent == []


def test_over_budget_steps_are_counted():
    c = Clock()
    res, _ = loop(FakePolicy(c, lambda t, p: [], budget_ms=5, ms=8), c, duration=0.2)
    assert res.over_budget == res.frames > 0 and res.step_ms[0] == 8


def test_guard_stops_policy_and_checks_before_queued_keys():
    c = Clock()

    class G:
        rect = (500, 300, 60, 40)
        calls = 0

        def check(self, held):
            G.calls += 1
            return "user input: key (keycode 38)" if c.now - 100 > 0.15 else None

        def expect_pointer(self, x, y):
            pass
    res, sent = loop(FakePolicy(c, lambda t, p: [("keys", "a b c d", 100)] if t == 0 else []), c, guard=G())
    assert res.reason.startswith("user input")
    assert [k for _, a, k in sent if a == "keydown"] == ["a", "b"]  # c (at 0.2 s) refused by the guard


def test_real_child_in_the_loop():
    src = """
        def step(ctx):
            if not ctx.state.get("sent"):
                ctx.state["sent"] = True
                return [("keys", "x y", 30)]
            if ctx.pending == 0 and ctx.t > 0.1:
                return [("stop", "keys sent")]
    """
    p = policy.Policy(textwrap.dedent(src))
    p.start()
    sent = []
    try:
        res = react.run_policy(p, duration_s=2, fps=60, grab=lambda: FRAME, detect=None,
                               send=lambda a, k: sent.append((a, k)), release_all=lambda: None)
    finally:
        p.close()
    assert res.reason == "policy stop: keys sent", res.reason
    assert [k for a, k in sent if a == "keydown"] == ["x", "y"]
    assert res.ipc_ms and react.percentile(res.ipc_ms, 0.5) < 5
