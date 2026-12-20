"""track.Tracker on synthetic frames: sprites drawn at known positions moving at known velocities. No display."""
import time

import numpy as np
import pytest

from deskpilot.track import Obj, Tracker, describe

W, H, FPS = 640, 480, 60.0


def sprite(color, pattern, size=24):
    s = np.zeros((size, size, 3), np.uint8)
    s[:] = color
    s[:2, :] = s[-2:, :] = s[:, :2] = s[:, -2:] = 255
    if pattern == "cross":
        s[size // 2 - 2:size // 2 + 2, 4:-4] = 255
        s[4:-4, size // 2 - 2:size // 2 + 2] = 255
    elif pattern == "checker":
        for i in range(4, size - 4, 4):
            for j in range(4, size - 4, 4):
                if (i + j) // 4 % 2:
                    s[i:i + 4, j:j + 4] = 0
    elif pattern == "ring":
        yy, xx = np.mgrid[:size, :size] - (size - 1) / 2
        r = np.hypot(yy, xx)
        s[(r > 5) & (r < 8)] = 30
    return s


PLAYER = sprite((200, 80, 20), "cross")
ENEMY = sprite((30, 30, 210), "checker")
COIN = sprite((20, 200, 230), "ring")


def noise(rng, hi=80):
    return rng.integers(0, hi, (H, W, 3), dtype=np.uint8)


def draw(bg, things, t):
    """things: [(key, image_or_bgr, (x0, y0), (vx, vy), (w, h))] -> frame, {key: true center}."""
    f = bg.copy()
    truth = {}
    for key, img, (x0, y0), (vx, vy), (w, h) in things:
        x, y = x0 + vx * t, y0 + vy * t
        l, tp = int(round(x)), int(round(y))
        f[tp:tp + h, l:l + w] = img          # a sprite image or a solid BGR colour
        truth[key] = (x + w / 2, y + h / 2, vx, vy)
    return f, truth


def run(tr, things, bg_fn, frames=30):
    """Detect over `frames` frames; returns per-frame [(truth, obj)] and the leftover (unmatched) objects."""
    log, extra = [], []
    for i in range(frames):
        t = i / FPS
        frame, truth = draw(bg_fn(i), things, t)
        objs = tr.detect(frame, 100.0 + t)
        left = list(objs)
        pairs = {}
        for key, (x, y, vx, vy) in truth.items():
            best = min(left, key=lambda o: (o.x - x) ** 2 + (o.y - y) ** 2, default=None)
            assert best is not None, (i, key, objs)
            left.remove(best)
            pairs[key] = ((x, y, vx, vy), best)
        log.append(pairs)
        extra += left
    return log, extra


def check(log, extra, settle=8, pos_tol=2.0):
    assert extra == []
    pos_err, vel_err = 0.0, 0.0
    for key in log[0]:
        ids = {pairs[key][1].id for pairs in log}
        assert len(ids) == 1, (key, ids)                       # stable id across all frames
        for i, pairs in enumerate(log):
            (x, y, vx, vy), o = pairs[key]
            e = max(abs(o.x - x), abs(o.y - y))
            assert e <= pos_tol, (key, i, o, x, y)
            pos_err = max(pos_err, e)
            if i >= settle:
                speed = np.hypot(vx, vy)
                ve = np.hypot(o.vx - vx, o.vy - vy)
                assert ve <= 0.1 * speed, (key, i, o.vx, o.vy, vx, vy)
                vel_err = max(vel_err, ve / speed)
    ids = [pairs[k][1].id for pairs in log[:1] for k in pairs]
    assert len(set(ids)) == len(ids)                           # distinct instances, distinct ids
    return pos_err, vel_err


def test_templates_several_instances_positions_velocities_ids():
    tr = Tracker()
    tr.learn("player", PLAYER)
    tr.learn("enemy", ENEMY)
    tr.learn("coin", COIN)
    things = [("p", PLAYER, (300, 400), (120, 0), (24, 24)),
              ("e1", ENEMY, (500, 100), (-240, 60), (24, 24)),
              ("e2", ENEMY, (100, 250), (180, -90), (24, 24)),
              ("c", COIN, (50, 50), (0, 150), (24, 24))]
    bg = noise(np.random.default_rng(1))
    log, extra = run(tr, things, lambda i: bg)
    pe, ve = check(log, extra)
    assert {k: o.name for k, (_, o) in log[-1].items()} == {"p": "player", "e1": "enemy", "e2": "enemy", "c": "coin"}
    print(f"templates: max pos err {pe:.2f} px, max vel err {ve:.1%}")


def test_template_on_changing_noise():
    tr = Tracker()
    tr.learn("enemy", ENEMY)
    rng = np.random.default_rng(2)
    log, extra = run(tr, [("e", ENEMY, (200, 200), (-200, 100), (24, 24))], lambda i: noise(rng))
    check(log, extra)


def test_colors_positions_velocities_ids():
    tr = Tracker()
    tr.add_color("red", (30, 30, 220))
    tr.add_color("yellow", (20, 210, 230), tol=25)
    things = [("r1", (30, 30, 220), (100, 100), (200, 0), (20, 20)),
              ("r2", (40, 20, 230), (400, 300), (-150, -60), (30, 16)),
              ("y", (20, 210, 230), (300, 50), (0, 240), (12, 12))]
    rng = np.random.default_rng(3)
    pe, ve = check(*run(tr, things, lambda i: noise(rng)))
    print(f"colours: max pos err {pe:.2f} px, max vel err {ve:.1%}")


def test_flat_crop_learns_as_colour():
    tr = Tracker()
    tr.learn("block", np.full((20, 20, 3), (40, 40, 200), np.uint8))
    bg = noise(np.random.default_rng(4))
    check(*run(tr, [("b", (40, 40, 200), (200, 100), (120, 120), (20, 20))], lambda i: bg))


@pytest.mark.parametrize("img", [ENEMY, (40, 200, 40)], ids=["textured", "solid"])
def test_motion(img):
    tr = Tracker()
    tr.add_motion("moving")
    rng = np.random.default_rng(5)
    bg = noise(rng).astype(np.int16)
    jitter = lambda i: np.clip(bg + rng.integers(-8, 9, bg.shape), 0, 255).astype(np.uint8)  # noqa: E731
    things = [("m", img, (100, 200), (120, -60), (24, 24))]
    log, extra = [], []
    # first frame has no previous frame: nothing; from then on one moving object
    frame, _ = draw(jitter(0), things, 0)
    assert tr.detect(frame, 0.0) == []
    for i in range(1, 31):
        t = i / FPS
        frame, truth = draw(jitter(i), things, t)
        objs = tr.detect(frame, t)
        assert len(objs) == 1, (i, objs)
        log.append({"m": (truth["m"], objs[0])})
    # frame difference covers previous+current position: centre lags by half a step (1 px here)
    pe, ve = check(log, extra, pos_tol=2.0)
    print(f"motion: max pos err {pe:.2f} px, max vel err {ve:.1%}")


def test_no_false_positives_on_noise():
    tr = Tracker()
    tr.learn("player", PLAYER)
    tr.learn("enemy", ENEMY)
    tr.learn("coin", COIN)
    tr.add_color("red", (30, 30, 220))
    tr.add_color("yellow", (20, 210, 230))
    rng = np.random.default_rng(6)
    for i in range(30):
        assert tr.detect(noise(rng, hi=120), i / FPS) == []
    m = Tracker()
    m.add_motion()
    bg = noise(rng).astype(np.int16)
    for i in range(30):
        f = np.clip(bg + rng.integers(-10, 11, bg.shape), 0, 255).astype(np.uint8)
        assert m.detect(f, i / FPS) == []


def test_speed_640x480_three_templates_two_colours():
    tr = Tracker()
    tr.learn("player", PLAYER)
    tr.learn("enemy", ENEMY)
    tr.learn("coin", COIN)
    tr.add_color("red", (30, 30, 220))
    tr.add_color("yellow", (20, 210, 230))
    things = [("p", PLAYER, (300, 400), (120, 0), (24, 24)),
              ("e1", ENEMY, (500, 100), (-240, 60), (24, 24)),
              ("e2", ENEMY, (100, 250), (180, -90), (24, 24)),
              ("c", COIN, (50, 50), (0, 150), (24, 24)),
              ("r", (30, 30, 220), (100, 100), (200, 0), (20, 20)),
              ("y", (20, 210, 230), (300, 50), (0, 240), (12, 12))]
    bg = noise(np.random.default_rng(7))
    frames = [draw(bg, things, i / FPS)[0] for i in range(120)]
    for i in range(10):
        tr.detect(frames[i], i / FPS)
    ms = []
    for i, f in enumerate(frames[10:], 10):
        t0 = time.perf_counter()
        objs = tr.detect(f, i / FPS)
        ms.append((time.perf_counter() - t0) * 1000)
        assert len(objs) >= 6
    med = float(np.median(ms))
    print(f"detect 640x480, 3 templates + 2 colours: median {med:.2f} ms, p95 {np.percentile(ms, 95):.2f} ms")
    assert med <= 10.0       # target 5 ms; 2x headroom for a loaded machine


def test_kinds_forget_describe():
    tr = Tracker()
    tr.learn("player", PLAYER)
    tr.add_color("coin", (0, 255, 255))
    tr.add_motion()
    assert tr.kinds() == ["player", "coin", "moving"]
    tr.forget("coin")
    assert tr.kinds() == ["player", "moving"]
    objs = [Obj("player", 12, 30, 24, 24, 0.99, -120.4, 0.2, 1), Obj("enemy", 480, 10, 24, 24, 0.9, -300, 0, 3)]
    assert describe(objs, 400, 600) == "player#1 412,630 v=-120,0 | enemy#3 880,610 v=-300,0"
    assert describe([]) == ""
