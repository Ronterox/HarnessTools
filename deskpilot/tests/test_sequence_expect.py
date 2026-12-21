"""sequence() expect/else fallbacks and the once-only desktop overview. No X: fakes for window, grabs, input."""
import types

import pytest
from PIL import Image, ImageDraw

from deskpilot import server

WIN = types.SimpleNamespace(id=1, hex="0x1", x=0, y=0, w=40, h=30, title="Editor - notes", app="app", desktop=0, pid=1)


@pytest.fixture
def desk(monkeypatch):
    d = types.SimpleNamespace(sent=[], changes=[], texts=[], title="Editor - notes")
    monkeypatch.setattr(server.xutil, "resolve_window", lambda t=None: WIN)
    monkeypatch.setattr(server.xutil, "focus_window", lambda w: d.sent.append(("focus", None, None)))
    monkeypatch.setattr(server.vision, "grab", lambda rect: Image.new("RGB", (40, 30)))
    monkeypatch.setattr(server.osd, "hide", lambda: None)
    monkeypatch.setattr(server, "_status", lambda: "ok")
    monkeypatch.setattr(server, "_wait", lambda *a, **k: "no change after 0.1s")
    monkeypatch.setattr(server, "_do_input", lambda do, **kw: d.sent.append((do, kw.get("keys"), kw.get("x"))) or f"{do} ok")
    monkeypatch.setattr(server, "screen_change",
                        lambda win, b, a: d.changes.pop(0) if d.changes else None, raising=False)
    monkeypatch.setattr(server.vision, "ocr_lines", lambda rect, **k: d.texts)
    return d


CHG = {"box": [5, 6, 10, 12], "frac": 0.1}
PASTE_ELSE = [{"do": "click", "x": 9, "y": 9}, {"do": "key", "keys": "ctrl+v"}]


def seq(steps):
    return server.sequence(steps, window="0x1")[0]


def test_expect_change_pass_skips_else(desk):
    desk.changes = [CHG]
    out = seq([{"do": "key", "keys": "ctrl+v", "expect": "change", "else": PASTE_ELSE}])
    assert "all 1 steps ok" in out and "expect change: changed 10x12 at 5,6" in out
    # focused before the before-grab, so the raise isn't counted as the change
    assert desk.sent == [("focus", None, None), ("key", "ctrl+v", None)]


def test_expect_change_fail_runs_else_once_then_passes(desk):
    desk.changes = [None, CHG]
    out = seq([{"do": "key", "keys": "ctrl+v", "expect": "change", "else": PASTE_ELSE}])
    assert "all 1 steps ok" in out and "expect change: none → else (2 steps) → changed 10x12" in out
    assert desk.sent == [("focus", None, None), ("key", "ctrl+v", None), ("click", None, 9), ("key", "ctrl+v", None)]


def test_still_failing_after_else_stops_sequence(desk):
    out = seq([{"do": "key", "keys": "a", "expect": "change", "else": [{"do": "key", "keys": "b"}]},
               {"do": "key", "keys": "never"}])
    assert out.startswith("stopped at step 0: key FAILED: expect change not met after else")
    assert [s[1] for s in desk.sent if s[0] == "key"] == ["a", "b"]  # else ran once; step 1 never ran


def test_expect_without_else_fails(desk):
    assert "FAILED: expect change not met" in seq([{"do": "key", "keys": "a", "expect": "change"}])


def test_expect_title(desk):
    assert "all 1 steps ok" in seq([{"do": "key", "keys": "a", "expect": "title:EDITOR"}])
    assert "FAILED" in seq([{"do": "key", "keys": "a", "expect": "title:Browser"}])


def test_expect_text(desk):
    desk.texts = [(10, 20, "Saved ok")]
    assert "expect text:saved: 'saved' at 10,20" in seq([{"do": "key", "keys": "a", "expect": "text:saved"}])
    assert "FAILED" in seq([{"do": "key", "keys": "a", "expect": "text:missing"}])


def test_bad_specs(desk):
    assert "else' needs 'expect'" in seq([{"do": "key", "keys": "a", "else": []}])
    assert "must be" in seq([{"do": "key", "keys": "a", "expect": "nope"}])
    nested = [{"do": "key", "keys": "b", "expect": "change"}]
    assert "no nested" in seq([{"do": "key", "keys": "a", "expect": "change", "else": nested}])


BIG = types.SimpleNamespace(id=2, hex="0x2", x=0, y=0, w=400, h=300, title="Editor", app="app", desktop=0, pid=2)


@pytest.fixture
def overlay(monkeypatch):
    """deskpilot's own indicator: osd.show paints 'Claude: pressing ...' into the window (it sits 70 px
    above the monitor's bottom edge, inside a maximized window) and OCR reads it; osd.hide removes it.
    The app itself never changes."""
    o = types.SimpleNamespace(text=None, sent=[])

    def grab(rect):
        img = Image.new("RGB", (rect[2], rect[3]), (250, 250, 250))
        if o.text:
            ImageDraw.Draw(img).rectangle((120, 220, 280, 250), fill=(31, 30, 29))
        return img

    def do_input(do, **kw):
        o.sent.append((do, kw.get("keys") or kw.get("text")))
        server.osd.show(f"pressing {kw['keys']}" if do == "key" else f'typing "{kw.get("text")}"')
        return f"{do} ok"

    monkeypatch.setattr(server.xutil, "resolve_window", lambda t=None: BIG)
    monkeypatch.setattr(server.xutil, "focus_window", lambda w: None)
    monkeypatch.setattr(server.osd, "show", lambda text, *a, **k: setattr(o, "text", text))
    monkeypatch.setattr(server.osd, "hide", lambda: setattr(o, "text", None))
    monkeypatch.setattr(server.vision, "grab", grab)
    monkeypatch.setattr(server.vision, "ocr_lines",
                        lambda rect, **k: [(200, 235, f"Claude: {o.text}")] if o.text else [])
    monkeypatch.setattr(server, "_status", lambda: "ok")
    monkeypatch.setattr(server, "_wait", lambda *a, **k: "no change after 0.1s")  # leaves the osd up
    monkeypatch.setattr(server, "_do_input", do_input)
    return o


def test_expect_change_ignores_our_own_indicator(overlay):
    """The step changed nothing; only the 'pressing ctrl+v' indicator appeared: else must run."""
    out = server.sequence([{"do": "key", "keys": "ctrl+v", "expect": "change",
                            "else": [{"do": "key", "keys": "ctrl+v"}]}], window="0x2")[0]
    assert "expect change: none → else (1 steps) → none" in out and "FAILED" in out
    assert overlay.sent == [("key", "ctrl+v"), ("key", "ctrl+v")]


def test_expect_text_ignores_our_own_indicator(overlay):
    """'typing "hello"' on the indicator is not the app showing hello."""
    out = server.sequence([{"do": "type", "text": "hello", "expect": "text:hello"}], window="0x2")[0]
    assert "expect text:hello: 'hello' not found" in out and "FAILED" in out


# ---------------------------------------------------------------- primer

@pytest.fixture
def primer(monkeypatch):
    server._PRIMED[0] = False
    monkeypatch.setattr(server.xutil, "active_window_id", lambda: 1)
    monkeypatch.setattr(server.xutil, "monitors", lambda: [("DP-1", 0, 0, 1920, 1080)])
    monkeypatch.setattr(server.xutil, "list_windows", lambda: [WIN])
    monkeypatch.setattr(server.xutil, "run", lambda *a: "0")
    yield
    server._PRIMED[0] = False


def test_primer_once_on_first_text_result(primer):
    first = server._prime("hello", "read_screen")
    assert "monitors: DP-1 1920x1080+0+0" in first and "0x1" in first
    assert server._prime("again", "read_screen") == "again"


def test_primer_skips_json_image_only_and_other_tools(primer):
    img = types.SimpleNamespace()
    assert server._prime([img], "screenshot") == [img] and not server._PRIMED[0]
    assert server._prime("x", "input") == "x" and not server._PRIMED[0]

    def act(format="text"):
        return "done"
    wrapped = server._register(act, False)
    assert "monitors" not in wrapped(format="json") and not server._PRIMED[0]
    assert "monitors:" in wrapped() and server._PRIMED[0]


def test_primer_list_result_appends_to_first_text(primer):
    img = types.SimpleNamespace()
    out = server._prime([img, "note"], "screenshot")
    assert out[0] is img and "monitors:" in out[1]
