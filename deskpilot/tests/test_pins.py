"""pins.py (the in-server client) against a fake overlay process: protocol, state, events, hidden() fast path and
debounced re-show, failures swallowed. No display is touched."""
import json
import queue
import threading
import time

import pytest

from deskpilot import osd, pins, xutil


class FakeOverlay:
    """Speaks overlay.py's protocol from inside the test: answers requests, reports state lines like the real one."""

    def __init__(self, display=None, answer=True):
        self.display, self.answer = display, answer
        self.ops: list[dict] = []
        self.items: dict[int, dict] = {}
        self.out: queue.Queue = queue.Queue()
        self.stdin = self.stdout = self
        self.killed = False
        self.settle = 0.0

    # the Popen surface pins.py uses
    def write(self, s):
        for line in s.splitlines():
            self._handle(json.loads(line))

    def flush(self):
        pass

    def __iter__(self):
        return self

    def __next__(self):
        line = self.out.get()
        if line is None:
            raise StopIteration
        return line

    def poll(self):
        return -9 if self.killed else None

    def kill(self):
        self.killed = True
        self.out.put(None)

    # the overlay
    def emit(self, obj):
        self.out.put(json.dumps(obj) + "\n")

    def _state(self, i):
        it = self.items[i]
        self.emit({"ev": "state", "id": i, "rect": it["rect"], "bbox": it["bbox"], "visible": True,
                   "mapped": it["mapped"]})

    def _handle(self, m):
        self.ops.append(m)
        if not self.answer:
            return
        op, reply = m["op"], {"ok": True}
        if op == "add":
            x, y, w, h = m["rect"]
            self.items[m["id"]] = {"rect": m["rect"], "bbox": [x - 10, y - 10, w + 20, h + 20], "mapped": True}
            self._state(m["id"])
            reply.update(rect=m["rect"], bbox=self.items[m["id"]]["bbox"], visible=True, mapped=True)
        elif op == "say":
            self.items[0] = {"rect": None, "bbox": [500, 50, 200, 40], "mapped": True}
            reply.update(bbox=[500, 50, 200, 40], mapped=True)
        elif op == "hide":
            reply["settle"] = self.settle
            for i, it in self.items.items():
                if it["mapped"] and pins._inter(it["bbox"], m["rect"]):
                    it["mapped"] = False
                    self._state(i)
        elif op == "show":
            for i, it in self.items.items():
                if not it["mapped"]:
                    it["mapped"] = True
                    self._state(i)
        elif op == "clear":
            ids = [i for i in (m["ids"] or list(self.items)) if i and i in self.items]
            for i in ids:
                del self.items[i]
            reply["ids"] = ids
        if "seq" in m:
            self.emit({"seq": m["seq"], **reply})

    def count(self, op):
        return sum(1 for m in self.ops if m["op"] == op)


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setenv("DESKPILOT_PINS", "1")
    monkeypatch.setattr(xutil, "_display", ":99")  # a sandbox: no compositor settle
    procs: dict = {}

    def spawn(display):
        procs[display] = FakeOverlay(display)
        return procs[display]
    monkeypatch.setattr(pins, "_spawn", spawn)
    monkeypatch.setattr(osd, "hide", lambda: None)
    pins._reset()
    yield procs
    pins._reset()


def _wait(cond, timeout=2.0):
    end = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.005)


def test_enabled(monkeypatch):
    monkeypatch.setenv("DESKPILOT_PINS", "0")
    assert not pins.enabled()
    monkeypatch.setenv("DESKPILOT_PINS", "1")
    assert pins.enabled()
    monkeypatch.delenv("DESKPILOT_PINS")
    assert pins.enabled()


def test_add_ids_count_up_and_list(fake):
    a = pins.add("circle", (10, 20, 30, 40))
    b = pins.add("note", (100, 100, 0, 0), win_id=0x3a00007, text="hi", color="red")
    assert a == {"id": 1, "shape": "circle", "rect": (10, 20, 30, 40), "win_id": None, "text": None}
    assert b["id"] == 2 and b["win_id"] == 0x3a00007 and b["text"] == "hi"
    sent = [m for m in fake[":99"].ops if m["op"] == "add"]
    assert sent[1]["win"] == 0x3a00007 and sent[1]["color"] == "red" and sent[1]["shape"] == "note"
    assert pins.listing() == [
        {"id": 1, "shape": "circle", "rect": (10, 20, 30, 40), "win_id": None, "text": None, "visible": True},
        {"id": 2, "shape": "note", "rect": (100, 100, 0, 0), "win_id": 0x3a00007, "text": "hi", "visible": True}]


def test_unknown_shape_lists_the_shapes(fake):
    with pytest.raises(ValueError) as e:
        pins.add("star", (0, 0, 1, 1))
    assert all(s in str(e.value) for s in ("circle", "box", "arrow", "note"))
    assert not fake  # no overlay spawned for a bad call


def test_arrow_start_is_sent(fake):
    pins.add("arrow", (300, 300, 50, 20), start=(100, 120))
    assert fake[":99"].ops[-1]["start"] == [100, 120]


def test_clear_returns_removed_ids(fake):
    for _ in range(3):
        pins.add("box", (0, 0, 10, 10))
    assert pins.clear([2, 7]) == [2]
    assert [p["id"] for p in pins.listing()] == [1, 3]
    assert pins.clear() == [1, 3]
    assert pins.listing() == [] and pins.clear() == []
    assert fake[":99"].items == {}


def test_state_lines_update_listing(fake):
    pins.add("circle", (10, 10, 10, 10), win_id=5)
    fake[":99"].emit({"ev": "state", "id": 1, "rect": [50, 60, 10, 10], "bbox": [40, 50, 30, 30],
                      "visible": False, "mapped": False})
    _wait(lambda: pins.listing()[0]["rect"] == (50, 60, 10, 10))
    assert pins.listing()[0]["visible"] is False


def test_user_close_and_window_gone_become_events(fake):
    for _ in range(3):
        pins.add("circle", (0, 0, 10, 10), win_id=9)
    ov = fake[":99"]
    ov.emit({"ev": "gone", "id": 1, "why": "closed"})
    ov.emit({"ev": "gone", "id": 3, "why": "window_gone"})
    _wait(lambda: len(pins.listing()) == 1)
    assert pins.take_events() == [{"id": 1, "event": "closed"}, {"id": 3, "event": "window_gone"}]
    assert pins.take_events() == []  # drained
    assert [p["id"] for p in pins.listing()] == [2]


def test_say_default_seconds_and_box(fake):
    r = pins.say("hello", None)
    assert r == {"seconds": 3.0, "at": (500, 50, 200, 40)}
    assert pins.say("x" * 400, (1, 2, 3, 4))["seconds"] == 12.0
    assert pins.say("x" * 50, None)["seconds"] == pytest.approx(5.5)
    assert pins.say("hi", None, seconds=7, color="green", win_id=4)["seconds"] == 7.0
    m = fake[":99"].ops[-1]
    assert m["op"] == "say" and m["win"] == 4 and m["color"] == "green" and m["seconds"] == 7.0
    assert fake[":99"].ops[1]["rect"] == [1, 2, 3, 4]
    assert pins.listing() == []  # the bubble is not a pin


def test_hidden_without_overlay_or_pins_costs_no_ipc(fake):
    with pins.hidden((0, 0, 100, 100)):
        pass
    assert not fake  # nothing spawned by hidden()
    pins.add("circle", (500, 500, 10, 10))
    with pins.hidden((0, 0, 100, 100)):  # nothing visible there
        pass
    assert fake[":99"].count("hide") == 0


def test_hidden_hides_before_yield_and_reshows_after_debounce(fake):
    pins.add("circle", (50, 50, 10, 10))
    ov = fake[":99"]
    with pins.hidden((0, 0, 100, 100)):
        assert ov.count("hide") == 1 and not ov.items[1]["mapped"]  # acked before the body runs
        assert pins._pins[1]["mapped"] is False
    assert ov.ops[-1] == {"op": "hide", "rect": [0, 0, 100, 100], "seq": ov.ops[-1]["seq"]}
    t_exit = time.monotonic()
    # a 60 fps loop: already hidden, so no more IPC; no re-show while it runs
    for _ in range(30):
        with pins.hidden((0, 0, 100, 100)):
            pass
        time.sleep(1 / 60)
        assert ov.count("show") == 0
    last = time.monotonic()
    assert ov.count("hide") == 1
    _wait(lambda: ov.count("show") == 1)
    assert time.monotonic() - last >= pins.RESHOW_S - 0.02 and time.monotonic() - t_exit > pins.RESHOW_S
    _wait(lambda: pins._pins[1]["mapped"])


def test_hidden_none_hides_everything_including_say(fake):
    pins.say("hi", None)
    ov = fake[":99"]
    with pins.hidden((520, 60, 5, 5)):  # only the bubble is there
        assert ov.count("hide") == 1
    with pins.hidden(None):
        pass
    assert ov.count("hide") == 1  # the bubble is already hidden: nothing else is visible


def test_hidden_fast_path_is_cheap(fake):
    pins.add("circle", (900, 900, 10, 10))
    pins.add("box", (50, 50, 10, 10))
    with pins.hidden((0, 0, 200, 200)):
        pass
    n = 2000
    t = time.perf_counter()
    for _ in range(n):
        with pins.hidden((0, 0, 200, 200)):  # already hidden
            pass
    per = (time.perf_counter() - t) / n
    assert per < 200e-6, f"{per * 1e6:.0f} µs per hidden()"
    assert fake[":99"].count("hide") == 1


def test_hidden_calls_osd_hide(fake, monkeypatch):
    calls = []
    monkeypatch.setattr(osd, "hide", lambda: calls.append(1))
    with pins.hidden((0, 0, 1, 1)):
        pass
    assert calls == [1]


def test_compositor_settle_on_real_desktop_only(fake, monkeypatch):
    pins.add("circle", (50, 50, 10, 10))
    t = time.perf_counter()
    with pins.hidden(None):
        pass
    assert time.perf_counter() - t < pins.SETTLE_S  # sandbox: no settle
    monkeypatch.setattr(xutil, "_display", None)
    pins.add("circle", (50, 50, 10, 10))
    t = time.perf_counter()
    with pins.hidden(None):
        pass
    assert time.perf_counter() - t >= pins.SETTLE_S
    assert fake[None].count("hide") == 1


def test_one_overlay_per_display_and_hidden_targets_current(fake, monkeypatch):
    pins.add("circle", (50, 50, 10, 10))                 # on :99
    monkeypatch.setattr(xutil, "_display", ":98")
    pins.add("circle", (50, 50, 10, 10))                 # on :98
    assert set(fake) == {":99", ":98"}
    with pins.hidden(None):
        pass
    assert fake[":98"].count("hide") == 1 and fake[":99"].count("hide") == 0
    assert [p["id"] for p in pins.listing()] == [1, 2]
    assert pins.clear() == [1, 2]
    assert fake[":99"].items == {} and fake[":98"].items == {}


def test_overlay_that_never_answers_is_swallowed(fake, monkeypatch):
    monkeypatch.setattr(pins, "_spawn", lambda d: fake.setdefault(d, FakeOverlay(d, answer=False)))
    monkeypatch.setattr(pins, "REQ_TIMEOUT", 0.1)
    r = pins.add("circle", (0, 0, 10, 10))
    assert r["id"] == 1 and "error" in r
    assert pins.listing() == [] and fake[":99"].killed
    r = pins.say("hi", None)
    assert r["at"] is None and "error" in r
    with pins.hidden(None):  # nothing known visible: no IPC, no raise
        pass


def test_spawn_failure_is_swallowed(fake, monkeypatch):
    def boom(display):
        raise OSError("no python")
    monkeypatch.setattr(pins, "_spawn", boom)
    assert "error" in pins.add("box", (0, 0, 1, 1))
    assert "error" in pins.say("hi", None)
    assert pins.clear() == [] and pins.listing() == []


def test_overlay_exit_drops_its_pins(fake):
    pins.add("circle", (0, 0, 10, 10))
    pins.say("hi", None)
    fake[":99"].kill()  # stdout EOF: the overlay process died
    _wait(lambda: not pins.listing() and not pins._says)
    assert pins.take_events() == [{"id": 1, "event": "overlay_lost"}]  # Claude is told; the bubble needs no notice
    assert pins.add("circle", (0, 0, 10, 10))["id"] == 2  # a fresh overlay is spawned, ids keep counting
    assert "error" not in pins.listing()[0]


def test_hide_timeout_kills_a_wedged_overlay(fake, monkeypatch):
    pins.add("circle", (0, 0, 10, 10))
    fake[":99"].answer = False
    monkeypatch.setattr(pins, "HIDE_TIMEOUT", 0.05)
    t = time.perf_counter()
    with pins.hidden(None):
        pass
    assert time.perf_counter() - t < 0.5
    assert fake[":99"].killed and pins.listing() == []


def test_hidden_is_thread_safe(fake):
    pins.add("circle", (0, 0, 10, 10))
    errors = []

    def loop():
        try:
            for _ in range(300):
                with pins.hidden((0, 0, 50, 50)):
                    pass
        except Exception as e:  # pragma: no cover
            errors.append(e)
    ts = [threading.Thread(target=loop) for _ in range(4)]
    for t in ts:
        t.start()
    pins.add("box", (5, 5, 5, 5))
    for t in ts:
        t.join()
    assert not errors and pins._active == 0


def test_overlay_settle_is_honoured_on_the_sandbox(fake):
    pins.add("circle", (50, 50, 10, 10))
    fake[":99"].settle = 0.04  # no backing store on that X server: wait for the app beneath to repaint
    t = time.perf_counter()
    with pins.hidden(None):
        pass
    assert time.perf_counter() - t >= 0.04
    t = time.perf_counter()
    with pins.hidden(None):  # already hidden: fast path, no settle
        pass
    assert time.perf_counter() - t < 0.01


def test_visible_in(fake, monkeypatch):
    assert not pins.visible_in(None)
    pins.add("circle", (50, 50, 10, 10))  # bbox (40, 40, 30, 30)
    assert pins.visible_in(None) and pins.visible_in((0, 0, 45, 45)) and not pins.visible_in((100, 100, 50, 50))
    with pins.hidden(None):  # hidden for a grab, and in the re-show delay after: still counts
        assert pins.visible_in((60, 60, 5, 5))
    assert pins.visible_in((60, 60, 5, 5))
    fake[":99"].emit({"ev": "state", "id": 1, "rect": [50, 50, 10, 10], "bbox": [40, 40, 30, 30],
                      "visible": False, "mapped": False})  # its window got covered
    _wait(lambda: not pins.listing()[0]["visible"])
    assert not pins.visible_in(None)
    pins.say("hi", None)  # bubble (500, 50, 200, 40)
    assert pins.visible_in((600, 60, 1, 1)) and not pins.visible_in((0, 0, 30, 30))
    monkeypatch.setattr(xutil, "_display", ":98")  # another display: nothing of ours there
    assert not pins.visible_in(None)
    n = 5000
    monkeypatch.setattr(xutil, "_display", ":99")
    t = time.perf_counter()
    for _ in range(n):
        pins.visible_in((0, 0, 30, 30))
    assert (time.perf_counter() - t) / n < 100e-6


def test_underline_and_path_shapes(fake):
    u = pins.add("underline", (10, 20, 100, 16), text="this")
    assert u["shape"] == "underline" and fake[":99"].ops[-1]["points"] is None
    p = pins.add("path", (100, 100, 50, 40), points=[(0, 0), (50.4, 10), (20, 40)], closed=True, head=True)
    m = fake[":99"].ops[-1]
    assert p["shape"] == "path" and m["points"] == [[0, 0], [50, 10], [20, 40]] and m["closed"] and m["head"]
    assert [q["shape"] for q in pins.listing()] == ["underline", "path"]
    with pytest.raises(ValueError, match="at least 2"):
        pins.add("path", (0, 0, 1, 1), points=[(0, 0)])
    with pytest.raises(ValueError, match="at least 2"):
        pins.add("path", (0, 0, 1, 1))
    with pytest.raises(ValueError, match="only for shape 'path'"):
        pins.add("circle", (0, 0, 1, 1), points=[(0, 0), (1, 1)])
    with pytest.raises(ValueError) as e:
        pins.add("star", (0, 0, 1, 1))
    assert "underline" in str(e.value) and "path" in str(e.value)


_LAYOUT = r"""
import json
from deskpilot import overlay as o
mon = (0, 0, 1000, 700)
meas = lambda text, px, wrap, bold=False: ((60, 18), None)
out = {}
ops, box = o.layout_pin("underline", (100, 100, 80, 20), None, None, mon, meas)
out["underline"] = [ops[0][0], box]
ops, box = o.layout_pin("underline", (100, 100, 80, 20), None, "here", mon, meas)
out["underline_text"] = [[op[0] for op in ops], box]
pts = [(0, 0), (60, 30), (120, 0)]
for closed, head in ((False, False), (True, False), (False, True)):
    ops, box = o.layout_pin("path", (200, 200, 120, 30), None, None, mon, meas, points=pts, closed=closed, head=head)
    out[f"path_{closed}_{head}"] = [len(ops[0][2]), ops[0][3], ops[0][2][0][0], ops[0][2][-1][3], box]
try:
    o.layout_pin("path", (0, 0, 1, 1), None, None, mon, meas, points=[(0, 0)])
except ValueError as e:
    out["err"] = str(e)
print(json.dumps(out))
"""


def test_overlay_layout_underline_and_path():
    """overlay.py's pure geometry, in a child without DISPLAY (importing GTK here must not touch a real screen)."""
    import os
    import subprocess
    import sys
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
    r = subprocess.run([sys.executable, "-c", _LAYOUT], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-2000:]
    out = json.loads(r.stdout.strip().splitlines()[-1])
    kind, (bx, by, bw, bh) = out["underline"]
    assert kind == "path"
    assert bx <= 96 - 4 and bx + bw >= 184 + 4  # rect.x-4 .. rect.x+w+4, plus the stroke
    assert by <= 123 <= by + bh and by > 110  # 3 px under the rect's bottom (120), not over the text
    assert out["underline_text"][0] == ["leader", "callout", "path"]
    n, head, first, last, box = out["path_False_False"]
    assert n == 2 and not head and first == [200, 200] and last == [320, 200]
    assert box[0] <= 200 and box[0] + box[2] >= 320 and box[1] <= 200 and box[1] + box[3] >= 230
    n, head, first, last, _ = out["path_True_False"]
    assert n == 3 and first == last == [200, 200]  # closed: back to the start
    n, head, _, last, box = out["path_False_True"]
    assert head and last == [320, 200] and box[0] + box[2] >= 320 + 24  # room for the head
    assert "at least 2" in out["err"]


def test_overlay_lost_events(fake, monkeypatch):
    pins.add("circle", (0, 0, 10, 10))
    pins.add("box", (0, 0, 10, 10))
    monkeypatch.setattr(xutil, "_display", ":98")
    pins.add("note", (0, 0, 10, 10), text="elsewhere")
    fake[":99"].kill()  # dies unexpectedly
    _wait(lambda: len(pins.listing()) == 1)
    assert pins.take_events() == [{"id": 1, "event": "overlay_lost"}, {"id": 2, "event": "overlay_lost"}]
    fake[":98"].answer = False  # wedged: hidden() kills it after HIDE_TIMEOUT, its pin is lost too
    monkeypatch.setattr(pins, "HIDE_TIMEOUT", 0.05)
    with pins.hidden(None):
        pass
    assert pins.take_events() == [{"id": 3, "event": "overlay_lost"}]
    pins.add("circle", (0, 0, 10, 10))  # a fresh overlay on :98
    pins._reset()  # our own shutdown: no notices
    assert pins.take_events() == []


_SCORER = r"""
import json
import numpy as np
from deskpilot import overlay as o
out = {}
flat = np.full((300, 600, 4), 200, np.uint8)
out["flat"] = o.Busyness(flat, 0, 0)((0, 0, 600, 300))
grad = flat.copy(); grad[:, :, :3] = np.linspace(0, 255, 600, dtype=np.uint8)[None, :, None]
out["gradient"] = o.Busyness(grad, 0, 0)((0, 0, 600, 300))
busy = flat.copy(); busy[:, 330:, :3][:, ::4] = 0  # dark lines every 4 px right of the target: text-like
b = o.Busyness(busy, 100, 50)  # the image sits at screen (100, 50)
out["busy_right"], out["calm_left"] = b((450, 50, 200, 300)), b((100, 50, 200, 300))
near, mon = (380, 180, 40, 40), (100, 50, 600, 300)
cands = o.callout_candidates(near, 80, 30, mon, 18)
out["n"] = len(cands)
out["pick_busy_right"] = o.pick_spot(cands, 80, 30, b, [near])
mirror = flat.copy(); mirror[:, :270, :3][:, ::4] = 0
out["pick_busy_left"] = o.pick_spot(cands, 80, 30, o.Busyness(mirror, 100, 50), [near])
out["pick_flat"] = o.pick_spot(cands, 80, 30, o.Busyness(flat, 100, 50), [near])
out["nearest"] = min((c for c in cands if not o._overlaps((c[0], c[1], 80, 30), near)), key=lambda c: c[2])[:2]
out["all_rejected"] = o.pick_spot(cands, 80, 30, b, [mon])
ops, _ = o.layout_pin("note", (380, 180, 40, 40), None, "hi", mon, lambda t, px, wr, bold=False: ((50, 14), None),
                      spot=lambda near, w, h, gap, reject: (111, 222))
out["spot_used"] = [op[1:3] for op in ops if op[0] == "callout"][0]
print(json.dumps(out))
"""


def test_callout_goes_to_the_calm_side():
    """overlay.py's callout scorer on synthetic screens (child without DISPLAY: no real screen is touched)."""
    import os
    import subprocess
    import sys
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
    r = subprocess.run([sys.executable, "-c", _SCORER], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-2000:]
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out["flat"] == 0 and out["gradient"] < 0.01  # flat and smooth backgrounds are calm
    assert out["busy_right"] > 0.2 and out["calm_left"] == 0
    assert out["n"] == 48
    x, y = out["pick_busy_right"]
    assert x + 80 <= 430  # clear of the busy stripe (screen x >= 430)
    x, y = out["pick_busy_left"]
    assert x >= 370  # mirrored: clear of the stripe left of screen x 370
    assert out["pick_flat"] == out["nearest"]  # all calm: the nearest wins
    assert out["all_rejected"] is None
    assert out["spot_used"] == [111, 222]
