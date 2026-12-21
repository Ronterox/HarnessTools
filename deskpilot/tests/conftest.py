import contextlib
import sys

import pytest


@pytest.fixture(autouse=True)
def _no_keylock(monkeypatch):
    """Tool calls in tests must never switch off the real keyboard (test_keylock.py opts back in
    with a fake xinput and a fake display)."""
    monkeypatch.setenv("DESKPILOT_NO_KEYLOCK", "1")


@pytest.fixture(autouse=True)
def _no_primer(monkeypatch):
    """Tool results get the windows() overview once per process; tests assert exact results without it."""
    from deskpilot import server
    monkeypatch.setattr(server, "_PRIMED", [True])


class FakePins:
    """pins.py's API (see .omc/plans/deskpilot-pins.md) without an overlay: records the calls."""

    SHAPES = ("circle", "box", "arrow", "note", "underline", "path")

    def __init__(self):
        self.on = True
        self.error = None         # set: say()/add() fail as an overlay failure does (an "error" key)
        self.visible = False      # what visible_in() answers
        self.calls: list = []     # ("say"|"add"|"clear", args...)
        self.hidden_rects: list = []
        self.events: list = []    # queued for take_events()
        self.pins: dict = {}
        self.path = None          # (points, closed, head) of the last add()
        self._n = 0

    def enabled(self) -> bool:
        return self.on

    def say(self, text, rect, *, win_id=None, seconds=None, color=None):
        self.calls.append(("say", text, rect, win_id, seconds, color))
        s = seconds if seconds is not None else min(12, max(3, 2.5 + 0.06 * len(text)))
        if self.error:
            return {"seconds": s, "at": None, "error": self.error}
        return {"seconds": s, "at": (100, 10, 200, 40)}

    def add(self, shape, rect, *, win_id=None, text=None, color=None, start=None, points=None, closed=False,
            head=False):
        if shape not in self.SHAPES:
            raise ValueError(f"unknown shape {shape!r}: {', '.join(self.SHAPES)}")
        if (points is not None) != (shape == "path") or (points is not None and len(points) < 2):
            raise ValueError("points (2 or more) are for shape 'path' only")
        self.calls.append(("add", shape, tuple(rect), win_id, text, color, start))
        self.path = (points, closed, head)
        self._n += 1
        if self.error:
            return {"id": self._n, "shape": shape, "rect": tuple(rect), "win_id": win_id, "text": text,
                    "error": self.error}
        self.pins[self._n] = {"id": self._n, "shape": shape, "rect": tuple(rect), "win_id": win_id, "text": text}
        return dict(self.pins[self._n])

    def clear(self, ids=None):
        self.calls.append(("clear", ids))
        gone = [i for i in (list(self.pins) if ids is None else ids) if i in self.pins]
        for i in gone:
            del self.pins[i]
        return gone

    def listing(self):
        return [{**p, "visible": True} for p in self.pins.values()]

    def take_events(self):
        out, self.events = self.events, []
        return out

    def visible_in(self, rect=None) -> bool:
        return self.visible

    @contextlib.contextmanager
    def hidden(self, rect=None):
        self.hidden_rects.append(None if rect is None else tuple(rect))
        yield


@pytest.fixture(autouse=True)
def fake_pins(request, monkeypatch):
    """No test ever draws on the real desktop: DESKPILOT_PINS=0, and deskpilot.pins is a FakePins
    (except in test_pins.py, which tests the real client against its own fake overlay process)."""
    if request.module.__name__.rsplit(".", 1)[-1] == "test_pins":
        yield None
        return
    import deskpilot
    monkeypatch.setenv("DESKPILOT_PINS", "0")
    fake = FakePins()
    monkeypatch.setitem(sys.modules, "deskpilot.pins", fake)
    monkeypatch.setattr(deskpilot, "pins", fake, raising=False)
    yield fake
