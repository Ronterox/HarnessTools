"""react.py: the safe evaluator, rules, the frame loop and its safety stops, with fakes. No X needed."""
from dataclasses import dataclass

import pytest

from deskpilot import react


@dataclass
class Obj:
    name: str
    x: int
    y: int
    w: int = 10
    h: int = 10
    score: float = 1.0
    vx: float = 0
    vy: float = 0
    id: int = 0


def scene(*objs, t=0.0):
    return react.Scene(list(objs), t)


PLAYER = Obj("player", 100, 500)


# ---------------------------------------------------------------- evaluator

def ev(src, *objs, t=0.0):
    return react.Cond(src).eval(scene(*objs, t=t))


def test_attributes_dx_and_nearest_instance():
    far, near = Obj("enemy", 900, 500), Obj("enemy", 180, 490, vx=-300)
    assert ev("enemy.dx < 120 and enemy.dx > 0", PLAYER, far, near)
    assert ev("enemy.x == 180 and enemy.dy == -10 and enemy.vx < 0", PLAYER, far, near)
    assert ev("0 < enemy.dx < 100", PLAYER, near)
    assert not ev("0 < enemy.dx < 50", PLAYER, near)
    assert ev("enemy.x == 900", far, near)  # no player: the first instance


def test_functions_t_and_arithmetic():
    a, b = Obj("coin", 103, 504), Obj("coin", 10, 10)
    assert ev("count(coin) == 2 and count(enemy) == 0", PLAYER, a, b)
    assert ev("dist(coin, player) == 5", PLAYER, a, b)
    assert ev("abs(coin.dx - 10) == 7 and min(coin.x, 50) == 50 and max(1, 2, 3) == 3", PLAYER, a)
    assert ev("coin.x > player.x + 2 * 1 and coin.x / 103 == 1 and -coin.dx < 0", PLAYER, a)
    assert ev("t > 5 and not t > 6", t=5.5)
    assert ev("coin and player", PLAYER, a)  # a bare kind: it is there


def test_missing_kind_and_math_errors_are_false_never_raise():
    assert not ev("enemy.x > 0", PLAYER)
    assert not ev("enemy.dx > 0", Obj("enemy", 1, 1))  # dx needs a player
    assert not ev("not enemy", PLAYER)  # missing makes the whole condition false
    assert not ev("dist(enemy, player) < 5", PLAYER)
    assert not ev("player.x / 0 > 1", PLAYER)
    assert not ev("player > 3", PLAYER)  # an object compared to a number
    assert not ev("unknownkind.x > 0 or unknownkind.y < 0", PLAYER)


@pytest.mark.parametrize("src", [
    "__import__('os')", "__import__('os').system('id')", "eval('1')", "exec('x=1')", "open('/etc/passwd')",
    "getattr(player, 'x')", "player.__class__", "player.__class__.__bases__", "().__class__.__base__",
    "player.x.__class__", "(lambda: 1)()", "lambda: 1", "[x for x in player]", "player[0]", "'a' * 9",
    "player.x ** 99999", "x if t else y", "(y := 3)", "f'{player}'", "max(player.x, key=abs)",
    "max(*player)", "abs", "count(1)", "count(player.x)", "dist(player)", "t.x", "_secret.x",
    "player.score > 0", "player.id == 1", "{1: 2}", "None", "b'x'", "1 in [1]", "player is player",
    "player.x << 3", "~player.x", "any(enemy)", "any(1, t)", "any(t, t > 1)", "count(enemy, t, t)",
    "nearest(t)", "nearest(coin).__class__", "nearest(coin).score", "abs(coin).x", "nearest", "any",
    "nearest(coin.x)", "nearest(coin, key=1)", "", "1 > " + "(" * 300 + "1" + ")" * 300, "1" * 600,
])
def test_malicious_and_unsupported_inputs_are_rejected(src):
    with pytest.raises(ValueError):
        react.Cond(src)


def test_over_all_instances_count_any_nearest():
    e1, e2, e3 = Obj("enemy", 140, 450), Obj("enemy", 60, 495), Obj("enemy", 300, 100)
    objs = (PLAYER, e1, e2, e3)
    assert ev("count(enemy, enemy.dx > 0) == 2 and count(enemy, enemy.dy < -300) == 1", *objs)
    assert ev("any(enemy, abs(enemy.dx) < 50 and enemy.dy > -10)", *objs)  # e2, though e1 is nearest
    assert not ev("any(enemy, enemy.dx > 1000)", *objs)
    assert ev("not any(enemy, enemy.dx > 1000)", *objs)
    assert ev("nearest(enemy, enemy.dx > 100).x == 300 and nearest(enemy).x == 60", *objs)
    assert not ev("nearest(enemy, enemy.dx > 1000).x > 0", *objs)  # none matches: false
    assert ev("any(enemy, any(coin, dist(coin, enemy) < 5))", PLAYER, e1, Obj("coin", 142, 452))
    assert not ev("any(enemy, coin.x > 0)", *objs)  # a missing kind inside: that instance doesn't match
    assert ev("count(coin, coin.x > 0) == 0", PLAYER)
    # the bound instance doesn't leak: after count(enemy, ...) `enemy` is the nearest again
    assert ev("count(enemy, enemy.x == 300) == 1 and enemy.x == 60", *objs)


def test_explain_lists_the_values_read():
    c = react.Cond("enemy.dx < 120 and count(enemy) > 0")
    assert c.explain(scene(PLAYER, Obj("enemy", 196, 500))) == "enemy.dx=96 count(enemy)=1"
    c = react.Cond("nearest(enemy, enemy.dy < 0).dx > 0 and any(enemy, enemy.dx > 0)")
    assert c.explain(scene(PLAYER, Obj("enemy", 196, 400))) == "nearest(enemy).dx=96 any(enemy, …)=1"


# ---------------------------------------------------------------- rules

def test_parse_forms_and_cap():
    doc = {"rules": [{"if": "enemy.dx < 120", "tap": "space"}], "stop_if": "t > 5", "duration_s": 500, "fps": 30}
    r = react.parse(doc)
    assert r.duration_s == 120 and r.fps == 30 and r.stop_if.src == "t > 5"
    assert react.parse(__import__("json").dumps(doc), duration_s=3).duration_s == 3
    r = react.parse([{"if": "coin.x > player.x", "hold": "Right", "cooldown_ms": 0}, {"if": "t > 1", "click": "coin"}])
    assert [x.action for x in r.rules] == ["hold", "click"] and r.rules[0].cooldown == 0
    assert r.kinds == ["coin", "player"]


@pytest.mark.parametrize("bad", [
    [], [{"tap": "space"}], [{"if": "t > 1"}], [{"if": "t > 1", "tap": "a", "hold": "b"}],
    [{"if": "t > 1", "tap": "a", "boom": 1}], [{"if": "__import__('os')", "tap": "a"}],
    [{"if": "t > 1", "click": "a.b"}], [{"if": "t > 1", "tap": ""}], "not json", {"rules": [], "evil": 1},
    [{"if": "t > 1", "tap": "a", "cooldown_ms": -1}],
])
def test_parse_rejects(bad):
    with pytest.raises(ValueError):
        react.parse(bad)


# ---------------------------------------------------------------- loop

class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def sleep(self, dt):
        self.now += max(0.0, dt)


class Rig:
    """Fake grab/detect/send: grab costs 2 ms, detect 3 ms, each input 0.5 ms; world(t) gives objects."""

    def __init__(self, world, guard=None):
        self.clock, self.world, self.sent, self.released, self.guard = Clock(), world, [], 0, guard
        self.t0 = self.clock.now

    def grab(self):
        self.clock.now += 0.002
        return "frame"

    def detect(self, frame, t):
        self.clock.now += 0.003
        return self.world(t - self.t0)

    def send(self, action, arg):
        self.clock.now += 0.0005
        self.sent.append((round(self.clock.now - self.t0, 3), action, arg))

    def release_all(self):
        self.released += 1

    def run(self, rules, **kw):
        return react.run(react.parse(rules, **kw), grab=self.grab, detect=self.detect, send=self.send,
                         release_all=self.release_all, guard=self.guard, clock=self.clock, sleep=self.clock.sleep,
                         origin=(1000, 2000))


def acts(rig):
    return [(a, k) for _, a, k in rig.sent]


def test_tap_respects_cooldown_and_releases_after_tap_ms():
    rig = Rig(lambda t: [PLAYER, Obj("enemy", 150, 500)])
    res = rig.run([{"if": "enemy.dx < 120", "tap": "space", "cooldown_ms": 200, "tap_ms": 50}], duration_s=1, fps=100)
    downs = [t for t, a, _ in rig.sent if a == "keydown"]
    ups = [t for t, a, _ in rig.sent if a == "keyup"]
    assert len(downs) == 5 and len(ups) == 5  # 0, .2, .4, .6, .8
    assert all(0.19 <= b - a <= 0.22 for a, b in zip(downs, downs[1:]))
    assert all(0.05 <= u - d <= 0.07 for d, u in zip(downs, ups))
    assert res.reason == "duration 1s" and rig.released == 1
    assert res.events[0].startswith("t=0.00 tap space (enemy.dx=50)")


def test_hold_down_while_true_up_when_false():
    rig = Rig(lambda t: [PLAYER, Obj("coin", 300 if t < 0.5 else 50, 500)])
    res = rig.run([{"if": "coin.x > player.x + 10", "hold": "Right"},
                   {"if": "coin.x < player.x - 10", "hold": "Left"}], duration_s=1, fps=50)
    assert acts(rig) == [("keydown", "Right"), ("keyup", "Right"), ("keydown", "Left")]
    assert any("hold Right (coin.x=300 player.x=100)" in e for e in res.events)
    assert any("release Right" in e for e in res.events)
    assert rig.released == 1  # Left still down at the end: release_all lets go of it


def test_click_goes_to_the_object_on_screen():
    rig = Rig(lambda t: [PLAYER, Obj("coin", 40, 60)])
    rig.run([{"if": "count(coin) > 0", "click": "coin", "cooldown_ms": 10000}], duration_s=0.5)
    assert acts(rig) == [("click", (1040, 2060))]


def test_stop_if_duration_and_latency_bookkeeping():
    rig = Rig(lambda t: [PLAYER] + ([Obj("enemy", 150, 500)] if t < 0.3 else []))
    res = rig.run([{"if": "enemy.dx < 120", "tap": "space"}], stop_if="count(enemy) == 0 and t > 0.2", fps=50)
    assert res.reason.startswith("stop_if (count(enemy) == 0 and t > 0.2")
    assert 0.29 <= res.elapsed <= 0.33 and 14 <= res.frames <= 17 and 45 <= res.fps <= 55
    assert res.latencies_ms and all(abs(x - 5.5) < 1e-6 for x in res.latencies_ms)  # 2 grab + 3 detect + .5 send
    assert res.p50 == pytest.approx(5.5) and res.p95 == pytest.approx(5.5)


def test_group_first_true_rule_wins():
    # a dodge listed first overrides the coin chase while it is true, also while it is a tap on cooldown
    rig = Rig(lambda t: [PLAYER, Obj("coin", 300, 500)] + ([Obj("enemy", 130, 470)] if 0.2 <= t < 0.6 else []))
    res = rig.run([{"if": "any(enemy, enemy.dx > 0 and enemy.dx < 60)", "hold": "Left", "group": "move"},
                   {"if": "coin.dx > 10", "hold": "Right", "group": "move"},
                   {"if": "coin.dx > 10", "hold": "x"}], duration_s=1, fps=50)
    assert acts(rig) == [("keydown", "Right"), ("keydown", "x"), ("keyup", "Right"), ("keydown", "Left"),
                         ("keyup", "Left"), ("keydown", "Right")]
    rig = Rig(lambda t: [PLAYER, Obj("coin", 300, 500)])
    rig.run([{"if": "t >= 0", "tap": "space", "cooldown_ms": 10000, "group": "g"},
             {"if": "coin.dx > 10", "hold": "Right", "group": "g"}], duration_s=0.5)
    assert ("keydown", "Right") not in acts(rig) and acts(rig).count(("keydown", "space")) == 1
    with pytest.raises(ValueError):
        react.parse([{"if": "t > 1", "tap": "a", "group": ""}])


def test_percentile_and_event_log_cap():
    assert react.percentile([], 0.5) is None
    xs = list(range(1, 101))
    assert react.percentile(xs, 0.5) == 50 and react.percentile(xs, 0.95) == 95 and react.percentile([7], 0.95) == 7
    rig = Rig(lambda t: [PLAYER, Obj("enemy", 150, 500)])
    res = rig.run([{"if": "enemy.dx < 120", "tap": "space", "cooldown_ms": 0, "tap_ms": 1}], duration_s=2, fps=100)
    assert len(res.events) == react.MAX_EVENTS and "events skipped" in res.events[30]
    assert res.events[-1].startswith("t=2.") and "stop: duration" in res.events[-1]


def test_failures_stop_and_still_release():
    def boom(*a):
        raise RuntimeError("display gone")
    rig = Rig(lambda t: [PLAYER, Obj("enemy", 150, 500)])
    rig.send = boom
    res = rig.run([{"if": "enemy.dx < 120", "tap": "space"}], duration_s=1)
    assert res.reason.startswith("input failed") and rig.released == 1
    rig = Rig(lambda t: [])
    rig.grab = boom
    res = rig.run([{"if": "t > 0", "tap": "a"}], duration_s=1)
    assert res.reason.startswith("capture/detect failed") and rig.released == 1


# ---------------------------------------------------------------- safety guard

class Desk:
    """Fake desktop for Guard: focus, window rect, pointer, keymap. keycode = 10 + index of key name."""
    KEYS = ["space", "Right", "Left", "a"]

    def __init__(self):
        self.active, self.rect, self.ptr, self.buttons, self.pressed = 7, (0, 0, 640, 480), (5, 5), 0, set()
        self.events = []  # (at frame, fn): fn(self) runs when that frame's check happens
        self.frame = 0
        self.own = {99}

    def code(self, k):
        return 10 + self.KEYS.index(k)

    def keymap(self):
        km = bytearray(32)
        for c in self.pressed:
            km[c // 8] |= 1 << (c % 8)
        return bytes(km)

    def probe(self):
        return (*self.ptr, self.buttons, self.keymap())

    def get_rect(self):  # the first probe of start() and of every check
        self.frame += 1
        for at, fn in self.events:
            if at == self.frame:
                fn(self)
        if self.rect is None:
            raise RuntimeError("BadWindow")
        return self.rect

    def get_active(self):
        return self.active

    def guard(self, **kw):
        g = react.Guard(7, active=self.get_active, rect=self.get_rect, probe=self.probe,
                        own_terminal=lambda wid: wid in self.own, codes_of=lambda c: {self.code(c)}, **kw)
        g.start()
        return g


class DeskRig(Rig):
    """Our key_down/up and clicks also show up on the fake desktop, as XTEST input would."""

    def __init__(self, world, desk, **kw):
        self.desk = desk
        super().__init__(world, desk.guard(**kw))

    def send(self, action, arg):
        super().send(action, arg)
        if action == "keydown":
            self.desk.pressed.add(self.desk.code(arg))
        elif action == "keyup":
            self.desk.pressed.discard(self.desk.code(arg))
        else:
            self.desk.ptr = arg


def world(t):
    return [PLAYER, Obj("enemy", 150, 500), Obj("coin", 300, 500)]


RULES = [{"if": "enemy.dx < 120", "tap": "space"}, {"if": "coin.x > player.x", "hold": "Right"},
         {"if": "t > 0.3", "click": "coin", "cooldown_ms": 10000}]


def run_desk(event_at=None, fn=None, **kw):
    desk = Desk()
    if fn:
        desk.events.append((event_at, fn))
    rig = DeskRig(world, desk, **kw)
    res = rig.run(RULES, duration_s=1, fps=50)
    assert rig.released == 1
    return res, rig


def test_guard_quiet_run_ignores_our_own_keys_and_clicks():
    res, rig = run_desk()
    assert res.reason == "duration 1s", res.reason
    assert ("click", (1300, 2500)) in acts(rig)


@pytest.mark.parametrize("fn,why", [
    (lambda d: setattr(d, "active", 8), "lost focus"),
    (lambda d: setattr(d, "active", 99), "own terminal focused"),
    (lambda d: setattr(d, "rect", None), "window vanished"),
    (lambda d: setattr(d, "ptr", (6, 5)), "user input: pointer moved"),
    (lambda d: setattr(d, "buttons", 0x100), "user input: mouse button"),
    (lambda d: d.pressed.add(d.code("a")), "user input: key"),
    (lambda d: d.pressed.add(50), "user input: key"),
])
def test_guard_stops_at_once(fn, why):
    res, rig = run_desk(5, fn)
    assert res.reason.startswith(why), res.reason
    assert res.frames == 3  # check 4 (probe call 5, start() being 1) stops before its grab


def test_guard_ignore_codes_and_keys_held_before_start():
    desk = Desk()
    desk.pressed.add(60)  # held before play started: not the user's new input
    desk.events.append((5, lambda d: d.pressed.add(50)))
    rig = DeskRig(world, desk, ignore={50})
    assert rig.run(RULES, duration_s=0.5).reason == "duration 0.5s"
    desk = Desk()
    desk.pressed.add(60)
    desk.events += [(4, lambda d: d.pressed.discard(60)), (6, lambda d: d.pressed.add(60))]
    rig = DeskRig(world, desk)
    assert rig.run(RULES, duration_s=0.5).reason.startswith("user input: key (keycode 60)")


def test_guard_start_refuses():
    d = Desk()
    d.active = 99
    with pytest.raises(RuntimeError, match="terminal running Claude"):
        d.guard()
    d = Desk()
    d.active = 3
    with pytest.raises(RuntimeError, match="not focused"):
        d.guard()
    d = Desk()
    d.probe = lambda: (_ for _ in ()).throw(RuntimeError("no xlib"))
    with pytest.raises(RuntimeError, match="can't watch"):
        d.guard()


def test_window_move_is_followed():
    desk = Desk()
    desk.events.append((3, lambda d: setattr(d, "rect", (200, 100, 640, 480))))
    moved = []
    rig = DeskRig(lambda t: [PLAYER, Obj("coin", 40, 60)], desk)
    react.run(react.parse([{"if": "t > 0.1", "click": "coin", "cooldown_ms": 10000}], duration_s=0.3),
              grab=rig.grab, detect=rig.detect, send=rig.send, release_all=rig.release_all, guard=rig.guard,
              clock=rig.clock, sleep=rig.clock.sleep, move=moved.append)
    assert moved == [(200, 100, 640, 480)] and acts(rig) == [("click", (240, 160))]
