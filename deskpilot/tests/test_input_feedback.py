"""Lane B input feedback: screen_change, the literal \\n note, the held-modifier poll, after= and the
focus notice. No X: grabs, windows and input are fakes."""
import sys
import types

import pytest
from PIL import Image as PILImage, ImageDraw

import deskpilot
from deskpilot import server, xutil

WIN = xutil.Win(0x7, 0, 4343, "app.App", "app", 100, 50, 800, 600)
TERM = xutil.Win(0x9, 0, 999, "gnome-terminal", "user@host: ~", 0, 0, 900, 700)


def page(caret_on=False, button=False, char=False, size=(800, 600)):
    img = PILImage.new("RGB", size, (245, 245, 245))
    d = ImageDraw.Draw(img)
    d.rectangle((20, 20, 300, 44), outline=(90, 90, 90))  # a text field
    if caret_on:
        d.rectangle((30, 24, 31, 40), fill=(0, 0, 0))  # 2x17 I-beam caret
    if char:
        d.rectangle((30, 24, 38, 40), fill=(20, 20, 20))  # a typed character
    if button:
        d.rectangle((400, 300, 520, 340), fill=(30, 120, 220))  # a button turned blue
    return img


# ---------------------------------------------------------------- screen_change

def test_identical_frames_are_no_change():
    assert server.screen_change(WIN, page(), page()) is None


def test_blinking_caret_is_no_change():
    assert server.screen_change(WIN, page(caret_on=False), page(caret_on=True)) is None
    assert server.screen_change(WIN, page(caret_on=True), page(caret_on=False)) is None


def test_single_pixel_specks_are_no_change():
    a, b = page(), page()
    b.putpixel((500, 500), (0, 0, 0))
    b.putpixel((600, 100), (0, 0, 0))
    assert server.screen_change(WIN, a, b) is None


def test_real_change_box_in_screen_px():
    ch = server.screen_change(WIN, page(), page(button=True))
    assert ch["box"] == [100 + 400, 50 + 300, 121, 41]
    assert 0 < ch["frac"] < 0.05


def test_caret_does_not_hide_a_change_elsewhere():
    ch = server.screen_change(WIN, page(caret_on=False), page(caret_on=True, button=True))
    assert ch["box"] == [500, 350, 121, 41]  # the caret is dropped, not merged into the box


def test_typed_character_next_to_caret_is_a_change():
    ch = server.screen_change(WIN, page(caret_on=True), page(char=True))
    assert ch is not None and ch["box"] == [132, 74, 7, 17]  # the glyph right of where the caret was


def test_resize_is_a_whole_window_change():
    ch = server.screen_change(WIN, page(), page(size=(700, 600)))
    assert ch == {"box": [100, 50, 800, 600], "frac": 1.0}


def test_change_line_formats():
    assert server._change_line(None) == "screen: no visible change"
    assert server._change_line({"box": [5, 6, 30, 20], "frac": 0.0005}) == "screen: changed 30x20 at 5,6 (<0.1% of window)"
    assert server._change_line({"box": [5, 6, 30, 20], "frac": 0.031}) == "screen: changed 30x20 at 5,6 (3.1% of window)"
    assert server._change_line({"box": [0, 0, 8, 6], "frac": 0.5}) == "screen: changed 8x6 at 0,0 (50% of window)"


# ---------------------------------------------------------------- fakes for input()/act()/wait()

@pytest.fixture
def env(monkeypatch):
    """One window WIN; grabs come from a list of frames; every X call is a no-op."""
    state = {"active": WIN.id, "frames": [page(), page()], "typed": [], "waits": []}
    wins = {WIN.id: WIN, TERM.id: TERM}
    monkeypatch.setattr(xutil, "resolve_window", lambda w: WIN)
    monkeypatch.setattr(xutil, "focus_window", lambda w: None)
    monkeypatch.setattr(xutil, "active_window_id", lambda: state["active"])
    monkeypatch.setattr(xutil, "is_own_terminal", lambda wid: False)
    monkeypatch.setattr(xutil, "window_at", lambda x, y: WIN)
    monkeypatch.setattr(xutil, "popup_rects", lambda w: [])
    monkeypatch.setattr(xutil, "key", lambda *a, **k: state["typed"].append(("key", a)))
    monkeypatch.setattr(xutil, "click", lambda *a, **k: state["typed"].append(("click", a)))
    monkeypatch.setattr(xutil, "type_text", lambda t: state["typed"].append(("type", t)))
    monkeypatch.setattr(server, "_clear_stuck_modifiers", lambda: None)
    monkeypatch.setattr(server.osd, "show", lambda *a, **k: None)
    monkeypatch.setattr(server.osd, "hide", lambda: None)
    monkeypatch.setattr(server, "_status", lambda: "status")
    monkeypatch.setattr(server, "_touch", lambda w: None)
    monkeypatch.setattr(server, "_win_of", lambda wid: wins[wid])
    monkeypatch.setattr(server.time, "sleep", lambda s: None)
    monkeypatch.setattr(server, "_wait", lambda *a, **k: state["waits"].append((a, k)) or "stable after 0.1s")
    monkeypatch.setattr(server.vision, "grab", lambda rect: state["frames"].pop(0))
    return state


def text_of(out):
    return out[0] if isinstance(out, list) else out


# ---------------------------------------------------------------- the literal \n note

def test_literal_backslash_n_is_typed_as_is_with_a_note(env):
    out = server.input("type", text="excalidraw.com\\n", window="app")
    assert ("type", "excalidraw.com\\n") in env["typed"]
    assert "note: text has a literal \\n (backslash, n), typed as 2 characters, not Enter" in out
    assert "use key 'Return'" in out


def test_real_newline_or_plain_text_gets_no_note(env):
    assert "note:" not in server.input("type", text="excalidraw.com\n", window="app")
    assert "note:" not in server.input("type", text="a\\nb\nc", window="app")  # has a real newline too
    assert "note:" not in server.input("type", text="hello", window="app")


def test_sequence_type_steps_get_the_note(env):
    out = server.sequence([{"do": "type", "text": "x\\n"}], window="app")
    assert "note: text has a literal \\n" in out[0]


def test_input_docstring_says_a_real_newline_is_enter():
    doc = server.input.__doc__
    assert "\\n = Enter" not in doc and "real newline in text presses Enter" in doc


# ---------------------------------------------------------------- held modifiers

def test_desktop_modifier_released_within_the_wait_goes_through(monkeypatch):
    calls = []
    monkeypatch.setattr(server, "_held_modifiers", lambda: calls.append(1) or (["Shift_L"] if len(calls) < 4 else []))
    monkeypatch.setattr(xutil, "current_display", lambda: None)
    monkeypatch.setattr(server.time, "sleep", lambda s: None)
    server._clear_stuck_modifiers()
    assert len(calls) == 4


def test_desktop_modifier_still_held_after_the_wait_is_refused(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(server, "_held_modifiers", lambda: ["Shift_L"])
    monkeypatch.setattr(xutil, "current_display", lambda: None)
    monkeypatch.setattr(server.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(server.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    with pytest.raises(RuntimeError, match="Shift_L is held down on the desktop"):
        server._clear_stuck_modifiers()
    assert 1.0 <= now[0] < 1.2  # polled for about MODIFIER_WAIT_S


def test_sandbox_modifier_is_released_at_once(monkeypatch):
    ran, slept = [], []
    monkeypatch.setattr(server, "_held_modifiers", lambda: ["Alt_L"])
    monkeypatch.setattr(xutil, "current_display", lambda: ":91")
    monkeypatch.setattr(xutil, "run", lambda *a, **k: ran.append(a))
    monkeypatch.setattr(server.time, "sleep", lambda s: slept.append(s))
    server._clear_stuck_modifiers()
    assert ran == [("xdotool", "key", "F24", "keyup", "Alt_L")] and slept == []


# ---------------------------------------------------------------- after=

def test_after_none_grabs_nothing_and_waits_for_nothing(env):
    env["frames"] = []  # a grab would fail
    out = server.input("key", keys="a", window="app")
    assert isinstance(out, str) and "screen:" not in out and env["waits"] == []


def test_after_change_reports_the_changed_box(env):
    env["frames"] = [page(), page(button=True)]
    out = server.input("click", x=520, y=370, window="app", after="change")
    assert isinstance(out, str)
    assert "screen: changed 121x41 at 500,350" in out and env["waits"]


def test_after_change_no_change(env):
    out = server.input("key", keys="a", window="app", after="change")
    assert out.splitlines()[1] == "screen: no visible change"


def test_after_shot_crops_the_change(env):
    env["frames"] = [page(), page(button=True)]
    out = server.input("click", x=520, y=370, window="app", after="shot")
    assert isinstance(out, list) and len(out) == 2 and isinstance(out[1], server.Image)
    assert "screen: changed 121x41" in out[0]
    assert "region x=460 y=310 w=201 h=121" in out[0]  # padded by AFTER_PAD on each side


def test_after_shot_without_change_is_the_window_at_640(env):
    out = server.input("key", keys="a", window="app", after="shot")
    assert "screen: no visible change" in out[0]
    assert "image 640x480" in out[0] and "region x=100 y=50 w=800 h=600" in out[0]


def test_after_map_uses_textmap(env, monkeypatch):
    seen = []
    stub = types.ModuleType("deskpilot.textmap")
    stub.text_map = lambda rect, *, img=None, **kw: seen.append((rect, img.size)) or "MAP"
    monkeypatch.setitem(sys.modules, "deskpilot.textmap", stub)
    monkeypatch.setattr(deskpilot, "textmap", stub, raising=False)
    out = server.input("key", keys="a", window="app", after="map")
    assert out.splitlines()[1:3] == ["screen: no visible change", "MAP"]
    assert seen == [((100, 50, 800, 600), (800, 600))]


def test_after_map_failure_does_not_fail_the_input(env, monkeypatch):
    stub = types.ModuleType("deskpilot.textmap")
    stub.text_map = lambda rect, **kw: 1 / 0
    monkeypatch.setitem(sys.modules, "deskpilot.textmap", stub)
    monkeypatch.setattr(deskpilot, "textmap", stub, raising=False)
    out = server.input("key", keys="a", window="app", after="map")
    assert "map: unavailable (ZeroDivisionError" in out and ("key", ("a", 1, xutil.HOLD_MS)) in env["typed"]


def test_after_bad_value_is_refused_before_sending(env):
    with pytest.raises(Exception, match="after must be"):
        server.input("key", keys="a", window="app", after="yes")
    assert env["typed"] == []


def test_after_without_window_is_refused_before_sending(env):
    with pytest.raises(Exception, match="after= needs window="):
        server.input("click", x=520, y=370, after="change")
    assert env["typed"] == []


def test_after_focuses_the_window_before_the_before_grab(env, monkeypatch):
    """The raise that focusing does must not count as the action's change."""
    events = []
    frames = [page(), page()]
    monkeypatch.setattr(xutil, "focus_window", lambda w: events.append("focus"))
    monkeypatch.setattr(server.vision, "grab", lambda rect: events.append("grab") or frames.pop(0))
    server.input("key", keys="a", window="app", after="change")
    assert events[:2] == ["focus", "grab"]
    events.clear()
    frames[:] = [page(), page()]
    monkeypatch.setattr(server, "_act_any", lambda *a, **k: "done")
    server.act(text="Go", window="app", after="change")
    assert events[:2] == ["focus", "grab"]


def test_act_after_change_adds_the_screen_line(env, monkeypatch):
    env["frames"] = [page(), page(button=True)]
    monkeypatch.setattr(server, "_act_any", lambda *a, **k: "OCR text 'Go': mouse leftx1 at 520,370\nAFTER 0.3s: title 'app'")
    out = server.act(text="Go", window="app", after="change")
    assert out.splitlines()[1] == "AFTER 0.3s: title 'app'"
    assert out.splitlines()[2].startswith("screen: changed 121x41 at 500,350")
    assert env["waits"] == []  # verify=True: AFTER already waited for the window to settle


def test_act_after_json_has_screen(env, monkeypatch):
    import json
    env["frames"] = [page(), page(button=True)]
    monkeypatch.setattr(server, "_act_any", lambda *a, **k: {"ok": True, "did": "click"})
    d = json.loads(server.act(text="Go", window="app", after="change", verify=False, format="json"))
    assert d["screen"]["box"] == [500, 350, 121, 41] and env["waits"]  # verify=False: we waited


# ---------------------------------------------------------------- focus notice

def test_focus_taken_by_another_app_is_reported(env, monkeypatch):
    # the user (or the WM) switches to their terminal once the text was sent
    monkeypatch.setattr(xutil, "type_text", lambda t: env.__setitem__("active", TERM.id))
    out = server.input("type", text="hi", window="app")
    # type_text doesn't recheck focus between keys: never claim nothing landed there
    assert ("focus is now on 'user@host: ~' (gnome-terminal), not on window=; if it moved during the "
            "input, keys may have landed there") in out
    assert "not by deskpilot" not in out and "nothing was typed" not in out


def test_focus_moved_by_our_own_click_is_not_blamed_on_others(env, monkeypatch):
    # a click on a link that opens another app: deskpilot's own input moved focus
    monkeypatch.setattr(xutil, "click", lambda *a, **k: env.__setitem__("active", TERM.id))
    out = server.input("click", x=200, y=200, window="app")
    assert out.splitlines()[0].endswith("focus is now on 'user@host: ~' (gnome-terminal), not on window=")
    assert "not by deskpilot" not in out


def test_own_dialog_taking_focus_is_not_reported(env, monkeypatch):
    dialog = xutil.Win(0xA, 0, WIN.pid, "app.App", "Save as", 120, 80, 300, 200)
    monkeypatch.setattr(server, "_win_of", lambda wid: {WIN.id: WIN, dialog.id: dialog}[wid])
    monkeypatch.setattr(xutil, "key", lambda *a, **k: env.__setitem__("active", dialog.id))
    assert "focus moved" not in server.input("key", keys="ctrl+s", window="app")


def test_no_notice_without_window_or_for_move(env):
    env["active"] = TERM.id
    assert "focus moved" not in server.input("move", x=200, y=200, window="app")


def test_wait_reports_focus_moving_away(env, monkeypatch):
    monkeypatch.setattr(server, "_wait", lambda *a: env.__setitem__("active", TERM.id) or "no change for 300ms after 0.4s")
    out = server.wait("stable", window="app")
    assert ("focus moved to 'user@host: ~' (gnome-terminal) during the wait (not by this wait: it sends "
            "no input)") in out


def test_wait_for_a_window_that_takes_focus_has_no_notice(env, monkeypatch):
    def appears(*a):
        env["active"] = TERM.id
        return f"window {TERM.hex} {TERM.title!r} after 0.2s"
    monkeypatch.setattr(server, "_wait", appears)
    assert "focus moved" not in server.wait("window", target="host", window="app")
    other = xutil.Win(0xB, 0, 555, "other.Other", "Other", 0, 0, 10, 10)
    env["active"] = WIN.id  # another app takes focus while we wait for 'Other': still news
    monkeypatch.setattr(server, "_wait", lambda *a: env.__setitem__("active", TERM.id)
                        or f"window {other.hex} 'Other' after 0.2s")
    assert "focus moved to 'user@host: ~'" in server.wait("window", target="Other", window="app")


def test_wait_without_focus_change_has_no_notice(env, monkeypatch):
    monkeypatch.setattr(server, "_wait", lambda *a: "no change for 300ms after 0.4s")
    assert "focus moved" not in server.wait("stable", window="app")
    env["active"] = TERM.id  # window= wasn't active to begin with: nothing moved during the wait
    assert "focus moved" not in server.wait("stable", window="app")


def test_unknown_action_lists_the_actions(env):
    with pytest.raises(Exception, match=r"unknown input action 'double_click' \(actions: key, type, click \(count=2"):
        server.input("double_click", x=200, y=200, window="app")
    assert env["typed"] == []


def test_read_screen_map_with_find_is_refused():
    with pytest.raises(Exception, match="map=True shows the whole layout; find="):
        server.read_screen(window="app", map=True, find="Save")
