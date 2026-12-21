"""Lane C2: w:/s: coordinate prefixes. No X: window and input calls are fakes."""
import pytest

from deskpilot import coords, server, xutil

WIN = xutil.Win(0x7, 0, 4343, "app.App", "app", 100, 50, 800, 600)


def test_parse_point_prefixes():
    assert coords.parse_point("w:640,210", WIN) == (740, 260)
    assert coords.parse_point("s:2560, 210", WIN) == (2560, 210)
    assert coords.parse_point("s:5,6", None) == (5, 6)
    assert coords.parse_point("W:0,0", WIN) == (100, 50)


def test_parse_axis():
    assert coords.parse_axis("w:640", WIN, "x") == 740
    assert coords.parse_axis("w:10", WIN, "y") == 60
    assert coords.parse_axis("s:2560", None, "x") == 2560


def test_parse_region():
    assert coords.parse_region("w:0,0,800,600", WIN) == (100, 50, 800, 600)
    assert coords.parse_region("s:1,2,3,4", None) == (1, 2, 3, 4)


def test_fmt():
    assert coords.fmt(740, 260, WIN) == "w:640,210 (s:740,260)"
    assert coords.fmt(740, 260) == "740,260"


@pytest.mark.parametrize("bad", ["640,210", "x:1,2", "w:1", "w:a,b", "w:1,2,3"])
def test_bad_point_strings(bad):
    with pytest.raises(RuntimeError):
        coords.parse_point(bad, WIN)


def test_w_without_window_is_an_error():
    with pytest.raises(RuntimeError, match="no window"):
        coords.parse_point("w:1,2", None)
    with pytest.raises(RuntimeError, match="no window"):
        coords.parse_axis("w:1", None, "x")
    with pytest.raises(RuntimeError, match="no window"):
        coords.parse_region("w:0,0,5,5", None)


def test_w_outside_window_says_so():
    with pytest.raises(RuntimeError, match="outside the window"):
        coords.parse_point("w:900,10", WIN)
    with pytest.raises(RuntimeError, match="outside the window"):
        coords.parse_axis("w:-1", WIN, "x")
    assert coords.parse_point("s:9000,10", WIN) == (9000, 10)  # screen points are not checked here


def test_point_int_meanings_unchanged():
    assert server._point(WIN, 5, 6, "screen") == (5, 6)
    assert server._point(WIN, 5, 6, "window") == (105, 56)
    assert server._point(WIN, "w:5", 6, "screen") == (105, 6)  # per axis, strings win over coords
    assert server._point(WIN, "s:5", "w:6", "window") == (5, 56)
    assert server._point(WIN, "w:5,6", None, "screen") == (105, 56)
    assert server._point(None, "s:5", "s:6", "screen") == (5, 6)
    with pytest.raises(RuntimeError, match="needs window"):
        server._point(None, 5, 6, "window")


def test_rect_prefixes(monkeypatch):
    monkeypatch.setattr(xutil, "resolve_window", lambda w: WIN)
    monkeypatch.setattr(server, "_touch", lambda w: None)
    assert server._rect("app", "w:0,0,800,600") == (100, 50, 800, 600)
    assert server._rect(None, "s:1,2,30,40") == (1, 2, 30, 40)
    assert server._rect(None, "1,2,30,40") == (1, 2, 30, 40)
    with pytest.raises(RuntimeError, match="no window"):
        server._rect(None, "w:0,0,5,5")


@pytest.fixture
def env(monkeypatch):
    sent = []
    monkeypatch.setattr(xutil, "resolve_window", lambda w: WIN)
    monkeypatch.setattr(xutil, "focus_window", lambda w: None)
    monkeypatch.setattr(xutil, "active_window_id", lambda: WIN.id)
    monkeypatch.setattr(xutil, "is_own_terminal", lambda wid: False)
    monkeypatch.setattr(xutil, "window_at", lambda x, y: WIN)
    monkeypatch.setattr(xutil, "popup_rects", lambda w: [])
    monkeypatch.setattr(xutil, "click", lambda *a, **k: sent.append(("click", a)))
    monkeypatch.setattr(xutil, "move", lambda *a, **k: sent.append(("move", a)))
    monkeypatch.setattr(xutil, "drag", lambda *a, **k: sent.append(("drag", a)))
    monkeypatch.setattr(server, "_clear_stuck_modifiers", lambda: None)
    monkeypatch.setattr(server.osd, "show", lambda *a, **k: None)
    monkeypatch.setattr(server.osd, "hide", lambda: None)
    monkeypatch.setattr(server, "_status", lambda: "status")
    monkeypatch.setattr(server, "_touch", lambda w: None)
    monkeypatch.setattr(server.time, "sleep", lambda s: None)
    return sent


def test_click_window_prefix_and_result_format(env):
    out = server.input("click", x="w:640", y="w:210", window="app")
    assert env == [("click", (740, 260, "left", 1, xutil.HOLD_MS))]
    assert "click at w:640,210 (s:740,260) ok" in out


def test_click_screen_prefix_and_int_compat(env):
    out = server.input("click", x="s:740", y="s:260", window="app")
    assert "at w:640,210 (s:740,260)" in out
    out = server.input("click", x=640, y=210, window="app", coords="window")
    assert "at w:640,210 (s:740,260)" in out
    assert env[0][1][:2] == env[1][1][:2] == (740, 260)


def test_drag_result_and_sequence(env):
    out = server.input("drag", x="w:10", y="w:20", x2="w:30", y2="w:40", window="app")
    assert env == [("drag", (110, 70, 130, 90, "left"))]
    assert "drag w:10,20 (s:110,70) -> w:30,40 (s:130,90) ok" in out
    out = server.sequence([{"do": "click", "x": "w:1", "y": "w:2"}], window="app")
    assert "click at w:1,2 (s:101,52) ok" in out[0]


def test_outside_window_prefix_is_refused_before_sending(env):
    with pytest.raises(Exception, match="outside the window"):
        server.input("click", x="w:5000", y="w:5", window="app")
    assert env == []
    with pytest.raises(Exception, match="needs a prefix"):
        server.input("click", x="640", y="210", window="app")


def test_docstrings_mention_prefixes():
    for fn in (server.input, server.sequence, server.screenshot, server.read_screen):
        assert "w:" in fn.__doc__
