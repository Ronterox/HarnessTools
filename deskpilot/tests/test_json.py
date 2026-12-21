"""format='json' results: stable keys, errors as JSON, the clock as "t". No X: fakes."""
import json
import time

import numpy as np
import pytest

from deskpilot import a11y, capture, server, xutil


def J(out):
    """The JSON text part of a tool result."""
    return json.loads(out[0] if isinstance(out, list) else out)




GAME = xutil.Win(0x5, 0, 4242, "game.Tk", "game", 10, 20, 200, 100)


@pytest.fixture
def fake_x(monkeypatch):
    monkeypatch.setattr(xutil, "active_window_id", lambda: 0x5)
    monkeypatch.setattr(xutil, "monitors", lambda: [("sandbox", 0, 0, 800, 600)])
    monkeypatch.setattr(xutil, "run", lambda *a, **k: "0\n")
    monkeypatch.setattr(xutil, "list_windows", lambda: [GAME])
    monkeypatch.setattr(xutil, "resolve_window", lambda w: GAME)
    monkeypatch.setattr(server, "_status", lambda: "active window: 'game' (0x00000005)")
    monkeypatch.setattr(server.osd, "hide", lambda: None)
    monkeypatch.setattr(server, "_watch", lambda win, **kw: None)


def test_windows_json(fake_x):
    d = J(server.windows(format="json"))
    assert d["ok"] and d["active"] == "0x00000005" and d["workspace"] == 0 and isinstance(d["t"], int)
    assert d["monitors"] == [{"name": "sandbox", "x": 0, "y": 0, "w": 800, "h": 600}]
    assert d["windows"] == [{"id": "0x00000005", "workspace": 0, "app": "Tk", "title": "game", "pid": 4242,
                             "x": 10, "y": 20, "w": 200, "h": 100, "active": True}]
    assert "· t+" in server.windows()  # text mode unchanged, clock appended


def test_read_screen_json(fake_x, monkeypatch):
    monkeypatch.setattr(server.vision, "ocr_lines", lambda rect: [(30, 40, "Score 10"), (60, 80, "Press space")])
    d = J(server.read_screen(window="game", find="space", format="json"))
    assert d["lines"] == [{"x": 60, "y": 80, "text": "Press space"}] and d["region"] == [10, 20, 200, 100]


def test_wait_json_and_errors_are_json(fake_x, monkeypatch):
    monkeypatch.setattr(server, "_wait", lambda *a: "title 'Results' after 0.12s")
    d = J(server.wait("title", text="Results", window="game", format="json"))
    assert d == {"ok": True, "until": "title", "what": "title 'Results'", "after_s": 0.12, "t": d["t"]}

    def boom(*a):
        raise RuntimeError("timed out after 1s waiting for title 'x'")
    monkeypatch.setattr(server, "_wait", boom)
    d = J(server.wait("title", text="x", window="game", timeout=1, format="json"))
    assert d["ok"] is False and d["error"].startswith("RuntimeError: timed out") and "t" in d
    with pytest.raises(Exception, match="timed out"):  # text mode still raises
        server.wait("title", text="x", window="game", timeout=1)
    with pytest.raises(Exception, match="format must be"):
        server.wait("title", text="x", format="yaml")


def test_busy_refusal_is_json(fake_x, monkeypatch):
    monkeypatch.setattr(server, "_BUSY", {"tool": "play", "window": "0x00000005 'game'", "ends": time.monotonic() + 9,
                                          "thread": -1})
    d = J(server.act(text="Start", window="game", format="json"))
    assert d["ok"] is False and "play() is running on 0x00000005 'game'; it ends at t+" in d["error"]


def el(role, name, focused=False):
    return a11y.El(object(), 5, role, name, role in a11y.INTERACTIVE, False, focused, 3, (10, 10, 80, 20))


def test_act_json_after_summary(fake_x, monkeypatch):
    start, field = el("push button", "Start"), el("entry", "Name", focused=True)
    pages = [[start], [field]]
    titles = iter(["game", "game - started", "game - started", "game - started"])
    monkeypatch.setattr(server, "_elements", lambda win: pages.pop(0) if len(pages) > 1 else pages[0])
    monkeypatch.setattr(server, "_act", lambda ref, a, content: "clicked")
    monkeypatch.setattr(server, "_wait", lambda *a, **k: "stable")
    monkeypatch.setattr(server, "_win_of", lambda wid: GAME)
    monkeypatch.setattr(xutil, "window_name", lambda wid: next(titles))
    d = J(server.act(text="Start", window="game", format="json"))
    assert d["ok"] and d["did"] == "button 'Start': clicked" and d["title"] == "game - started"
    assert d["title_was"] == "game" and d["focused"]["name"] == "Name" and d["focused"]["role"] == "entry"
    assert [(e["role"], e["name"]) for e in d["appeared"]] == [("entry", "Name")] and set(d["appeared"][0]) == {
        "ref", "role", "name"}
    assert d["gone"] == [{"role": "button", "name": "Start"}] and d["closed"] is False


def test_after_text_is_unchanged_by_the_refactor():
    d = {"after_s": 0.4, "closed": False, "title": "B", "title_was": "A", "status": None, "tree": True,
         "focused": {"ref": "e2", "role": "entry", "name": "Name"},
         "appeared": [{"ref": "e2", "role": "entry", "name": "Name", "line": '[e2] entry "Name"'}],
         "gone": [{"role": "button", "name": "Start"}]}
    assert server._after_text(d) == ("AFTER 0.4s: title 'B' (was 'A'); focus entry 'Name'\nappeared (1):\n"
                                     "  [e2] entry \"Name\"\ngone (1): button 'Start'")


def test_ui_query_json(fake_x, monkeypatch):
    monkeypatch.setattr(a11y, "find_frame", lambda win: "frame")
    monkeypatch.setattr(a11y, "modal_dialogs", lambda f, wid: ["dlg"])
    monkeypatch.setattr(a11y, "popups", lambda f: [])
    hits = {"frame": [{"ref": "e1", "role": "button", "name": "OK", "x": 5, "y": 6, "states": "", "in": None}],
            "dlg": [{"ref": "e9", "role": "button", "name": "OK", "x": 50, "y": 60, "states": "focused", "in": "Save?"}]}
    monkeypatch.setattr(a11y, "search", lambda r, wid, q, items=False: hits[r] if items else "")
    d = J(server.ui(window="game", query="ok", format="json"))
    assert [(m["ref"], m["where"]) for m in d["matches"]] == [("e1", "window"), ("e9", "dialog")]


def test_track_look_json(fake_x, monkeypatch):
    class O:
        name, id, x, y, w, h, vx, vy = "player", 1, 50, 60, 10, 10, 12.345, 0

    class Tr:
        def kinds(self):
            return ["player"]

        def detect(self, f, t):
            return [O()]
    monkeypatch.setattr(server, "_tracker_of", lambda win: Tr())
    monkeypatch.setattr(capture, "Grabber", lambda rect: type("G", (), {
        "grab": lambda s: np.zeros((100, 200, 3), np.uint8), "__enter__": lambda s: s, "__exit__": lambda s, *a: None})())
    d = J(server.track("look", "game", format="json"))
    assert d["objects"] == [{"name": "player", "id": 1, "x": 60, "y": 80, "w": 10, "h": 10, "vx": 12.3, "vy": 0}]
    assert d["coords"] == "screen" and d["note"] is None and d["grab_ms"] >= 0


def test_clipboard_takes_json_objects_lists_and_text(monkeypatch):
    got = []
    monkeypatch.setattr(xutil, "clipboard_set", got.append)
    doc = {"type": "excalidraw/clipboard", "elements": [], "note": "café"}
    assert server.clipboard(doc).startswith(f"clipboard set ({len(json.dumps(doc, ensure_ascii=False))} chars)")
    assert server.clipboard([1, 2]).startswith("clipboard set (6 chars)")
    assert server.clipboard("plain").startswith("clipboard set (5 chars)")
    assert server.clipboard(True).startswith("clipboard set (4 chars)")
    assert json.loads(got[0]) == doc and "café" in got[0] and got[1:] == ["[1, 2]", "plain", "true"]
    # Claude Code turns a JSON-looking string into an object before calling: the schema must accept it
    props = {t.name: t for t in server.mcp._tool_manager.list_tools()}["clipboard"].parameters["properties"]
    kinds = {a.get("type") for a in props["text"]["anyOf"]}
    assert {"string", "object", "array", "null"} <= kinds


def test_clip_json(fake_x, monkeypatch):
    from test_motion import frames, FakeRec
    fr = frames()
    now = [fr[-1][0]]
    monkeypatch.setattr(server, "_watch", lambda win, **kw: FakeRec(fr))
    monkeypatch.setattr(server.time, "monotonic", lambda: now[0])
    out = server.clip("game", seconds=1, frames=3, format="json")
    d = J(out)
    assert d["frames"] == [-1.0, -0.5, 0.0] and len(d["pairs"]) == 2 and len(out) == 2  # + the image
    assert d["pairs"][0]["box"] == [100, 40, 70, 20] and 0 < d["pairs"][0]["fraction"] < 0.1
    assert {"name": "enemy", "id": 2, "from": [150, 50], "to": [150, 100]} in d["objects"]
    assert len(server.clip("game", seconds=1, frames=3, image=False, format="json")) == 1


def test_run_json(fake_x, monkeypatch):
    monkeypatch.setattr(server, "_try_control", lambda: False)  # look-only run: no guard, no focus
    monkeypatch.setattr(server, "_BUSY", {})
    monkeypatch.setattr(xutil, "geometry", lambda wid: (10, 20, 200, 100))
    monkeypatch.setattr(server, "_TRACKERS", {})
    monkeypatch.setattr(capture, "Grabber", lambda rect, **kw: type("G", (), {
        "rect": rect, "grab": lambda s: np.zeros((100, 200, 3), np.uint8), "move": lambda s, r: None,
        "close": lambda s: None})())
    d = J(server.run("game", code="print('hi')\n{'a': [1, 2]}", format="json"))
    assert d["ok"] and d["kind"] == "done" and d["output"] == "hi\n" and d["result"] == {"a": [1, 2]}
    assert d["error"] is None and d["inputs"] == 0 and "t" in d
    d = J(server.run("game", code="1/0", format="json"))
    assert d["ok"] is False and d["kind"] == "error" and "ZeroDivisionError" in d["error"]
