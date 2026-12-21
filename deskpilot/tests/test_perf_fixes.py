"""Unit tests for OSD no-op hide and Xlib fast paths in xutil (no real desktop input sent)."""
from __future__ import annotations

import time

from deskpilot import osd, xutil


def test_osd_hide_is_noop_when_already_hidden(monkeypatch):
    sent = []

    class FakeProc:
        def poll(self):
            return None

    monkeypatch.setattr(osd, "_proc", FakeProc())
    monkeypatch.setattr(osd, "_visible_until", 0.0)
    monkeypatch.setattr(osd, "_send", lambda msg: sent.append(msg))
    t0 = time.perf_counter()
    osd.hide()
    dt = time.perf_counter() - t0
    assert sent == [] and dt < 0.02


def test_osd_hide_sends_once_when_visible_then_noop(monkeypatch):
    sent = []
    slept = []

    class FakeProc:
        def poll(self):
            return None

    monkeypatch.setattr(osd, "_proc", FakeProc())
    monkeypatch.setattr(osd, "_visible_until", time.monotonic() + 5.0)
    monkeypatch.setattr(osd, "_send", lambda msg: sent.append(msg))
    monkeypatch.setattr(osd.time, "sleep", lambda s: slept.append(s))
    osd.hide()
    assert sent == [{"hide": True}] and len(slept) == 1
    osd.hide()
    assert sent == [{"hide": True}] and len(slept) == 1


def test_xutil_move_and_mouse_location_use_xlib(monkeypatch):
    events = []

    class FakeRoot:
        def query_pointer(self):
            return type("P", (), {"root_x": 123, "root_y": 456})()

        def warp_pointer(self, x, y):
            events.append(("warp", x, y))

    class FakeDisplay:
        def has_extension(self, name):
            return name == "XTEST"

        def xtest_fake_input(self, ev, x=0, y=0):
            events.append(("xtest", ev, x, y))

        def screen(self):
            return type("S", (), {"root": FakeRoot()})()

        def sync(self):
            events.append(("sync",))

    monkeypatch.setattr(xutil, "_x", lambda fn, display=xutil._CURRENT: fn(FakeDisplay()))
    monkeypatch.setattr(xutil, "run", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not spawn xdotool")))
    xutil.move(2320, 200)
    assert events == [("xtest", xutil.X.MotionNotify, 2320, 200), ("sync",)]
    assert xutil.mouse_location() == (123, 456)


def test_xutil_scroll_uses_xbutton(monkeypatch):
    calls = []
    monkeypatch.setattr(xutil, "_xbutton", lambda b, down: calls.append((b, down)) or True)
    monkeypatch.setattr(xutil, "run", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not spawn xdotool")))
    monkeypatch.setattr(xutil.time, "sleep", lambda s: None)
    xutil.scroll("down", amount=2)
    assert calls == [(5, True), (5, False), (5, True), (5, False)]
