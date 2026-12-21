"""say() and pin(): the at= anchor grammar, results (text and json), pin events reaching the next result
of any tool, clear/list, pins.hidden() around every pixel read, DESKPILOT_PINS=0. No X: the conftest
FakePins stands in for pins.py."""
import contextlib
import json
import sys
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from deskpilot import a11y, capture, server, vision, xutil

GAME = xutil.Win(0x3a00007, 0, 4242, "firefox.Firefox", "Firefox", 100, 50, 800, 600)


def J(out):
    return json.loads(out[0] if isinstance(out, list) else out)


def el(role, name, box):
    return a11y.El(object(), GAME.id, role, name, role in a11y.INTERACTIVE, False, False, 3, box)


@pytest.fixture
def fake_x(monkeypatch):
    monkeypatch.setattr(xutil, "active_window_id", lambda: GAME.id)
    monkeypatch.setattr(xutil, "current_display", lambda: None)
    monkeypatch.setattr(xutil, "monitors", lambda: [("DP-1", 0, 0, 1920, 1080)])
    monkeypatch.setattr(xutil, "run", lambda *a, **k: "0\n")
    monkeypatch.setattr(xutil, "list_windows", lambda: [GAME])
    monkeypatch.setattr(xutil, "resolve_window", lambda w: GAME)
    monkeypatch.setattr(server, "_status", lambda: "active window: 'Firefox' (0x03a00007)")
    monkeypatch.setattr(server, "_elements", lambda win: [])
    monkeypatch.setattr(server.osd, "hide", lambda: None)
    monkeypatch.setattr(server, "_watch", lambda win, **kw: None)


def no_ocr(monkeypatch):
    monkeypatch.setattr(vision, "ocr_lines", lambda rect, **k: [])


# ---------------------------------------------------------------- the at= grammar

def test_screen_and_window_points_and_regions(fake_x):
    assert server._anchor("s:10,20", None) == ((10, 20, 0, 0), None, "")
    assert server._anchor("s:10,20,30,40", "firefox") == ((10, 20, 30, 40), None, "")  # s: never follows
    assert server._anchor("w:5,6", "firefox") == ((105, 56, 0, 0), GAME, "")
    assert server._anchor(" W:5,6,70,80 ", None) == ((105, 56, 70, 80), GAME, "")  # window omitted = active
    with pytest.raises(RuntimeError, match="outside the window"):
        server._anchor("w:900,6", "firefox")


def test_mark_anchor(fake_x, monkeypatch):
    key = (None, GAME.id)
    monkeypatch.setitem(server._MARKS, key, [{"n": 12, "box": (300, 200, 40, 20), "role": "button", "name": "Go"}])
    monkeypatch.setattr(server, "_LAST_MARKED", [key])
    assert server._anchor("mark:12", None) == ((300, 200, 40, 20), GAME, "mark 12 button 'Go'")
    with pytest.raises(RuntimeError, match="no mark 3"):
        server._anchor("mark:3", "firefox")
    with pytest.raises(RuntimeError, match="takes a number"):
        server._anchor("mark:x", None)


def test_ref_anchor(fake_x, monkeypatch):
    acc = object()
    ref = a11y.REFS.ref(acc, GAME.id)
    monkeypatch.setattr(a11y, "_extents", lambda a: (400, 300, 90, 24) if a is acc else None)
    monkeypatch.setattr(a11y, "describe", lambda r: ('button "Send"', 445, 312))
    assert server._anchor(ref, None) == ((400, 300, 90, 24), GAME, 'button "Send"')
    assert server._anchor(f"[{ref}]", None)[0] == (400, 300, 90, 24)


def test_name_from_tree_first(fake_x, monkeypatch):
    monkeypatch.setattr(server, "_elements", lambda win: [el("push button", "Submit", (640, 210, 80, 30))])
    monkeypatch.setattr(vision, "ocr_lines", lambda *a, **k: pytest.fail("OCR when the tree has it"))
    assert server._anchor("submit", "firefox") == ((640, 210, 80, 30), GAME, "'Submit'")


def test_tree_ambiguity_is_refused(fake_x, monkeypatch):
    monkeypatch.setattr(server, "_elements", lambda win: [el("push button", "Save", (10, 10, 50, 20)),
                                                          el("push button", "Save", (300, 10, 50, 20))])
    with pytest.raises(a11y.Ambiguous):
        server._anchor("Save", "firefox")


def test_name_by_ocr_gets_the_label_box(fake_x, monkeypatch):
    monkeypatch.setattr(vision, "ocr_lines", lambda rect, **k: [(500, 120, "Score 10")])
    monkeypatch.setattr(vision, "locate", lambda lines, find: (520, 120, "Score"))
    monkeypatch.setattr(vision, "ocr_labels", lambda lines: [(400, 100, 300, 40, "Score 10 big"),
                                                             (490, 110, 60, 20, "Score")])
    assert server._anchor("Score", "firefox") == ((490, 110, 60, 20), GAME, "'Score'")


def test_ocr_ambiguity_is_refused_not_passed_to_objects(fake_x, monkeypatch):
    no_ocr(monkeypatch)

    def many(lines, find):
        raise RuntimeError(f"{find!r} matches 2 labels: ...")
    monkeypatch.setattr(vision, "locate", many)
    monkeypatch.setattr(server, "_detect_objs", lambda *a, **k: pytest.fail("objects after an ambiguous OCR"))
    with pytest.raises(RuntimeError, match="matches 2 labels"):
        server._anchor("Save", "firefox")


def test_name_falls_back_to_objects(fake_x, monkeypatch):
    from deskpilot import objects as objlib
    no_ocr(monkeypatch)
    o = SimpleNamespace(id="o3", kind="shape", label="GAME LOOP", color="yellow", box=(150, 80, 120, 40))
    monkeypatch.setattr(server, "_detect_objs", lambda win, els=None, raise_=False: [o] if not raise_ else
                        pytest.fail("raised/focused the window"))
    monkeypatch.setattr(objlib, "choose", lambda objs, want, win: (objs[0], 0.9))
    assert server._anchor("yellow box", "firefox") == ((150, 80, 120, 40), GAME, 'o3 shape "GAME LOOP" yellow')

    def unsure(objs, want, win):
        raise RuntimeError("unsure: o3 0.41, o4 0.40")
    monkeypatch.setattr(objlib, "choose", unsure)
    with pytest.raises(RuntimeError, match="not in the accessibility tree or OCR'd text.*objects: unsure"):
        server._anchor("yellow box", "firefox")


def test_object_id_uses_the_last_objects(fake_x, monkeypatch):
    from deskpilot import objects as objlib
    o = SimpleNamespace(id="o7", kind="note", label="", color="pink", box=(1, 2, 3, 4))
    monkeypatch.setattr(objlib, "last", lambda win: [o])
    monkeypatch.setattr(objlib, "choose", lambda objs, want, win: (objs[0], 1.0))
    monkeypatch.setattr(server, "_elements", lambda win: pytest.fail("tree lookup for an object id"))
    assert server._anchor("o7", None)[0] == (1, 2, 3, 4)
    monkeypatch.setattr(objlib, "last", lambda win: None)
    with pytest.raises(RuntimeError, match="no objects"):
        server._anchor("o7", None)


# ---------------------------------------------------------------- results

def test_pin_add_text_and_call(fake_x, fake_pins, monkeypatch):
    monkeypatch.setattr(server, "_elements", lambda win: [el("push button", "Submit", (740, 260, 80, 30))])
    out = server.pin(at="Submit", window="firefox")
    body, clock = out.rsplit("\n", 1)
    assert body == ("pinned #1 circle around 'Submit' (w:640,210,80,30) in 0x03a00007 'Firefox' — stays until "
                    "pin('clear', id=1) or the user closes it")
    assert clock.startswith("· t+")
    assert fake_pins.calls == [("add", "circle", (740, 260, 80, 30), GAME.id, None, None, None)]


def test_pin_screen_arrow_with_start_and_json(fake_x, fake_pins):
    d = J(server.pin(shape="arrow", at="s:500,400", start="w:10,10", text="here", color="red", format="json"))
    assert d["ok"] is True and d["id"] == 1 and d["shape"] == "arrow" and d["win_id"] is None
    assert d["rect"] == [500, 400, 0, 0] and d["text"] == "here" and isinstance(d["t"], int)
    assert fake_pins.calls[-1] == ("add", "arrow", (500, 400, 0, 0), None, "here", "red", (110, 60))
    assert server.pin(shape="box", at="s:1,2,3,4").startswith("pinned #2 box around s:1,2,3,4 — stays until")


def test_pin_errors(fake_x, fake_pins):
    with pytest.raises(Exception, match="needs at="):
        server.pin()
    with pytest.raises(Exception, match="unknown shape 'star'"):
        server.pin(shape="star", at="s:1,1")
    with pytest.raises(Exception, match="action must be"):
        server.pin("remove")
    assert J(server.pin(shape="star", at="s:1,1", format="json"))["error"].startswith("ValueError: unknown shape")


def test_clear_and_list(fake_x, fake_pins):
    for _ in range(3):
        server.pin(shape="box", at="w:1,2,30,40")
    lines = server.pin("list").rsplit("\n", 1)[0].splitlines()
    assert lines == [f"#{i} box s:101,52,30,40 on 0x03a00007" for i in (1, 2, 3)]
    assert J(server.pin("list", format="json"))["pins"][0] == {"id": 1, "shape": "box", "rect": [101, 52, 30, 40],
                                                               "win_id": GAME.id, "text": None, "visible": True}
    assert server.pin("clear", id=2).startswith("cleared #2\n")
    assert server.pin("clear", id=[2, 3]).startswith("cleared #3; already gone: #2\n")
    assert server.pin("clear", id=9).startswith("no pin #9 (already gone)")
    assert J(server.pin("clear", format="json"))["cleared"] == [1]
    assert server.pin("clear").startswith("no pins to clear")
    assert server.pin("list").startswith("no pins\n")
    assert ("clear", None) in fake_pins.calls


def test_say_text_and_json(fake_x, fake_pins, monkeypatch):
    out = server.say("Click Save when you're done")
    assert out.startswith("said for 4.1 s at top-center\n")
    assert fake_pins.calls[-1] == ("say", "Click Save when you're done", None, None, None, None)
    server.say("hi", window="firefox", seconds=5)
    assert fake_pins.calls[-1] == ("say", "hi", None, GAME.id, 5, None)
    monkeypatch.setattr(server, "_elements", lambda win: [el("push button", "Save", (740, 260, 80, 30))])
    out = server.say("this one", at="Save", window="firefox", color="green")
    assert out.startswith("said for 3.0 s beside 'Save' (w:640,210,80,30)\n")
    assert fake_pins.calls[-1] == ("say", "this one", (740, 260, 80, 30), GAME.id, None, "green")
    d = J(server.say("hi", format="json"))
    assert d["ok"] is True and d["seconds"] == 3 and d["at"] == [100, 10, 200, 40]


def test_disabled_mode(fake_x, fake_pins):
    fake_pins.on = False
    assert server.say("hi").startswith(server._PINS_OFF + "\n")
    assert server.pin(at="s:1,1").startswith("on-screen messages are off (DESKPILOT_PINS=0)")
    assert server.pin("list").startswith(server._PINS_OFF)
    d = J(server.pin("clear", format="json"))
    assert d["ok"] is False and d["error"] == server._PINS_OFF
    assert fake_pins.calls == []


# ---------------------------------------------------------------- notices in the next result of any tool

def test_events_drain_into_the_next_result_of_any_tool(fake_x, fake_pins):
    fake_pins.events = [{"id": 3, "event": "closed"}, {"id": 4, "event": "window_gone"}]
    out = server.windows()
    tail = out.splitlines()[-3:]
    assert tail[:2] == ["· the user closed pin #3", "· pin #4 removed: its window closed"]
    assert tail[2].startswith("· t+")
    assert "pin #" not in server.windows()  # drained: told once

    fake_pins.events = [{"id": 5, "event": "closed"}]
    d = J(server.windows(format="json"))
    assert d["pin_events"] == [{"id": 5, "event": "closed"}] and d["ok"]
    assert "pin_events" not in J(server.windows(format="json"))


def test_events_reach_errors_and_image_results(fake_x, fake_pins, monkeypatch):
    fake_pins.events = [{"id": 1, "event": "closed"}]
    with pytest.raises(Exception, match=r"(?s)needs at=.*\n· the user closed pin #1 · t\+"):
        server.pin()
    fake_pins.events = [{"id": 2, "event": "window_gone"}]
    d = J(server.pin(format="json"))
    assert d["ok"] is False and d["pin_events"] == [{"id": 2, "event": "window_gone"}]
    assert server._stamp([1], ["· the user closed pin #9"])[-1].startswith("· the user closed pin #9\n· t+")


# ---------------------------------------------------------------- pins.hidden() around pixel reads

def test_vision_grab_hides_pins_on_its_rect_once(fake_pins, monkeypatch):
    made = []

    class FakeGrabber:
        def __init__(self, rect, display=None, hide_pins=True):
            made.append(hide_pins)
            self.rect = tuple(rect)

        def move(self, rect):
            self.rect = tuple(rect)

        def grab(self):
            assert fake_pins.hidden_rects == [(10, 20, 4, 3)], "pixels read outside pins.hidden()"
            return np.zeros((3, 4, 3), np.uint8)
    monkeypatch.setattr(xutil, "current_display", lambda: ":97")
    monkeypatch.setattr(capture, "Grabber", FakeGrabber)
    monkeypatch.setattr(vision, "_GRABBERS", {})
    assert vision.grab((10, 20, 4, 3)).size == (4, 3)
    assert made == [False]  # the pooled grabber doesn't hide a second time


def test_vision_grab_fallback_path_hides_too(fake_pins, monkeypatch):
    def fake_grab(bbox, xdisplay=None):
        assert fake_pins.hidden_rects == [(0, 0, 5, 5)]
        return Image.new("RGB", (5, 5))
    monkeypatch.setattr(vision.ImageGrab, "grab", fake_grab)
    vision.grab((0, 0, 5, 5))
    assert fake_pins.hidden_rects == [(0, 0, 5, 5)]


def _bare_grabber(rect, hide_pins=True, seen=None):
    g = object.__new__(capture.Grabber)
    g.hide_pins, g.rect, g._lock, g._at = hide_pins, rect, threading.Lock(), (0, 0)
    g._out = np.zeros((rect[3], rect[2], 3), np.uint8)

    def raw():
        if seen is not None:
            seen.append(list(sys.modules["deskpilot.pins"].hidden_rects))
        return None, None
    g._raw_bgrx = raw
    return g


def test_grabber_grab_and_grab_small_hide_pins_on_their_rect(fake_pins):
    seen = []
    g = _bare_grabber((30, 40, 400, 200), seen=seen)
    g.grab()
    assert seen == [[(30, 40, 400, 200)]]  # hidden before the read
    small, k = g.grab_small(100)
    assert small.shape == (50, 100, 3) and k == 0.25
    assert fake_pins.hidden_rects == [(30, 40, 400, 200)] * 2
    fake_pins.hidden_rects.clear()
    _bare_grabber((0, 0, 8, 8), hide_pins=False).grab()  # the sandbox viewer mirrors pins
    assert fake_pins.hidden_rects == []


def test_pixel_reads_work_without_pins_module(monkeypatch):
    import deskpilot
    monkeypatch.delattr(deskpilot, "pins", raising=False)
    monkeypatch.setitem(sys.modules, "deskpilot.pins", None)  # pins.py not there yet
    with capture.pins_hidden((0, 0, 1, 1)):
        pass
    assert server._pin_events() == []


def test_popup_rects_skip_pin_overlays(monkeypatch):
    attrs = SimpleNamespace(map_state=xutil.X.IsViewable, override_redirect=True)
    wins = [(1, {"WM_CLASS": b"deskpilot-pin\0deskpilot-pin\0", "_NET_WM_PID": [GAME.pid]}, (0, 0, 50, 50), attrs),
            (2, {"WM_CLASS": b"firefox\0Firefox\0", "_NET_WM_PID": [GAME.pid]}, (5, 5, 40, 40), attrs)]
    root = SimpleNamespace(query_tree=lambda: SimpleNamespace(children=[]))
    d = SimpleNamespace(screen=lambda: SimpleNamespace(root=root))
    monkeypatch.setattr(xutil, "_x", lambda q: q(d))
    monkeypatch.setattr(xutil, "_xscan", lambda d, wids, attrs=False: wins)
    assert xutil.popup_rects(GAME) == [(5, 5, 40, 40)]


# ---------------------------------------------------------------- overlay failures

def test_overlay_failure_is_reported_not_pinned(fake_x, fake_pins):
    fake_pins.error = "the on-screen overlay is not available"
    assert server.pin(at="s:1,2").startswith("not pinned: the on-screen overlay is not available\n· t+")
    d = J(server.pin(at="s:1,2", format="json"))
    assert d["ok"] is False and d["error"] == "the on-screen overlay is not available" and d["id"] == 2
    assert server.say("hi").startswith("not said: the on-screen overlay is not available\n")
    d = J(server.say("hi", format="json"))
    assert d["ok"] is False and d["at"] is None and d["error"]
    assert fake_pins.listing() == []


# ---------------------------------------------------------------- the background recorder and pins

class PinGrabber:
    """Records hide_pins at each grab (a real Grabber hides pins in grab() when it is True)."""

    def __init__(self):
        self.rect, self.hide_pins, self.seen = (0, 0, 200, 100), True, []

    def grab(self):
        self.seen.append(self.hide_pins)
        return np.zeros((100, 200, 3), np.uint8)

    def move(self, rect):
        self.rect = rect

    def close(self):
        pass


def _record(g, s=0.1, during=None):
    rec = capture.Recorder(g, lambda: (0, 0, 200, 100), fps=50, seconds=1, max_side=100, idle_s=10)
    if during is not None:
        with rec.capturing():
            time.sleep(s)
    else:
        time.sleep(s)
    rec.stop()
    rec.join()
    return rec


def test_passive_recorder_skips_frames_a_pin_covers(fake_pins):
    fake_pins.visible = True
    g = PinGrabber()
    rec = _record(g)
    assert g.seen == [] and rec.frames() == [] and rec.skipped() >= 3
    assert g.hide_pins is True


def test_passive_recorder_grabs_without_hidden_when_no_pin_is_there(fake_pins):
    g = PinGrabber()
    rec = _record(g)
    assert g.seen and set(g.seen) == {False}  # a hidden() per frame would keep pins off screen for good
    assert len(rec.frames()) == len(g.seen) and rec.skipped() == 0 and g.hide_pins is True


def test_capturing_recorder_grabs_with_pins_hidden(fake_pins):
    fake_pins.visible = True
    g = PinGrabber()
    rec = _record(g, during=True)
    # (the thread's first frame may come before capturing() is entered: skipped)
    assert len(g.seen) >= 3 and set(g.seen) == {True} and rec.skipped() <= 1 and len(rec.frames()) == len(g.seen)


def test_sessions_mark_the_recorder_capturing(monkeypatch):
    entered = []

    class Rec:
        @contextlib.contextmanager
        def capturing(self):
            entered.append("in")
            yield self
            entered.append("out")
    monkeypatch.setattr(server, "_watch", lambda win, **kw: Rec())
    with server._capturing(GAME):
        assert entered == ["in"]
    assert entered == ["in", "out"]
    monkeypatch.setattr(server, "_watch", lambda win, **kw: None)
    with server._capturing(GAME):
        pass


class SkipRec:
    fps, cpu, seconds, started = 10.0, 0.01, 10.0, 0.0

    def __init__(self, frames, skipped):
        self._f, self._s = frames, skipped

    def frames(self, a, b):
        return [f for f in self._f if a <= f[0] <= b]

    def skipped(self, a, b):
        return sum(a <= t <= b for t in self._s)


def test_clip_says_when_a_pin_cost_frames(fake_x, monkeypatch):
    f = np.zeros((50, 100, 3), np.uint8)
    monkeypatch.setattr(server.time, "monotonic", lambda: 102.0)
    monkeypatch.setattr(server, "_watch", lambda win, **kw: SkipRec(
        [(100.5 + i / 10, f, 0.5, None) for i in range(5)], [101.2, 101.3]))
    out = server.clip("firefox", seconds=2, image=False)
    assert "; 2 frames missing while a pin covered the window" in out[0]
    assert J(server.clip("firefox", seconds=2, image=False, format="json"))["skipped_for_pins"] == 2
    monkeypatch.setattr(server, "_watch", lambda win, **kw: SkipRec([], [101.2]))
    with pytest.raises(Exception, match="a pin covered the window"):
        server.clip("firefox", seconds=2)


# ---------------------------------------------------------------- round 3: underline and path

def test_underline_uses_at(fake_x, fake_pins, monkeypatch):
    monkeypatch.setattr(server, "_elements", lambda win: [el("push button", "Submit", (740, 260, 80, 30))])
    out = server.pin(shape="underline", at="Submit", window="firefox")
    assert out.startswith("pinned #1 underline under 'Submit' (w:640,210,80,30) in 0x03a00007 'Firefox' — stays")
    assert fake_pins.calls[-1][:3] == ("add", "underline", (740, 260, 80, 30)) and fake_pins.path == (None, False, False)


def test_path_points_mixed_prefixes_bbox_and_relative_points(fake_x, fake_pins):
    out = server.pin(shape="path", points="w:10,20 s:300,90;w:50,5", at="ignored", window="firefox")
    assert out.startswith("pinned #1 path (3 points) in 0x03a00007 'Firefox' — stays until pin('clear', id=1)")
    # screen points (110,70) (300,90) (150,55): bbox x 110..300, y 55..90
    assert fake_pins.calls[-1] == ("add", "path", (110, 55, 190, 35), GAME.id, None, None, None)
    assert fake_pins.path == ([(0, 15), (190, 35), (40, 0)], False, False)


def test_path_all_screen_points_is_fixed_and_list_form(fake_x, fake_pins):
    out = server.pin(shape="path", points=["s:5,5", "s:5,9", " s:5,7 "], closed=True, head=True)
    assert out.startswith("pinned #1 path (3 points, closed, arrowhead) at s:5,5,1,4 — stays")
    assert fake_pins.calls[-1][2:4] == ((5, 5, 1, 4), None)  # w >= 1 for a vertical line
    assert fake_pins.path == ([(0, 0), (0, 4), (0, 2)], True, True)
    d = J(server.pin(shape="path", points="s:1,1 s:9,9", format="json"))
    assert d["ok"] and d["shape"] == "path" and d["rect"] == [1, 1, 8, 8] and d["win_id"] is None


def test_path_errors(fake_x, fake_pins):
    with pytest.raises(Exception, match="needs points="):
        server.pin(shape="path", at="s:1,1")
    with pytest.raises(Exception, match="2 or more"):
        server.pin(shape="path", points="s:1,1")
    with pytest.raises(Exception, match="only for shape='path'"):
        server.pin(shape="circle", at="s:1,1", points="s:1,1 s:2,2")
    with pytest.raises(Exception, match="needs a prefix"):
        server.pin(shape="path", points="s:1,1 3,4")
    with pytest.raises(Exception, match="outside the window"):
        server.pin(shape="path", points="w:1,1 w:5000,4")
    assert fake_pins.calls == []
