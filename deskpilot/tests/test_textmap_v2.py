"""Lane V: text_map(objects=, inputs=): object boxes and ids, deskpilot's recent inputs, window-px
rulers, the token budget; server._RECENT and the map wiring. Synthetic frames, no X."""
import os
import random
import re
import sys
import time
import types
from types import SimpleNamespace as NS

from PIL import Image, ImageDraw

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import deskpilot  # noqa: E402
from deskpilot import server, textmap, xutil  # noqa: E402

RECT = (100, 50, 1920, 1080)   # window at s:100,50; cells are 16x32 px
LIGHT = (250, 250, 250)


def obj(id, box, label="", kind="shape", color="gray", **kw):
    return NS(id=id, kind=kind, label=label, color=color, box=box, where="", source="ink", **kw)


def parse(text):
    """(header lines, {window x of a ruler mark: column}, {window row y: content})."""
    lines = text.split("\n")
    i = next(i for i, ln in enumerate(lines) if ln.lstrip().startswith("|"))
    ruler = lines[i]
    off = len(ruler) - len(ruler.lstrip())
    marks = {int(m.group(1)): m.start() - off for m in re.finditer(r"\|(\d+)", ruler)}
    body = {int(ln[:off - 1]): ln[off:] for ln in lines[i + 1:] if ln[:off - 1].strip().isdigit()}
    return lines[:i], marks, body


def blank():
    img = Image.new("RGB", RECT[2:], LIGHT)
    return img, ImageDraw.Draw(img)


def test_no_new_args_is_the_old_map():
    img, d = blank()
    d.rectangle((400, 300, 800, 600), outline=(60, 60, 60), width=2)
    old = textmap.text_map(RECT, img=img, ocr_lines=[(600, 450, "hello")])
    assert old.startswith("text map 1920x1080 at 100,50") and "|108 " in old and "┌" not in old
    assert textmap.text_map(RECT, img=img, ocr_lines=[(600, 450, "hello")], cols=120) == old


def test_rulers_are_window_px_and_header_has_screen_offset():
    img, _ = blank()
    head, marks, body = parse(textmap.text_map(RECT, img=img, ocr_lines=[], objects=[]))
    assert "s:100,50" in head[0] and "w: window px" in head[0]
    assert marks[8] == 0 and marks[168] == 10 and marks[1768] == 110
    assert body == {}


def test_box_drawn_at_its_cells_with_id_and_label_on_top():
    img, d = blank()
    d.rectangle((300, 200, 700, 400), fill=(250, 220, 60))     # window px; the object's ink
    o = obj("o1", (400, 250, 401, 201), "GAME LOOP", color="yellow")   # screen px = w:300,200 401x201
    _, _, body = parse(textmap.text_map(RECT, img=img, ocr_lines=[(600, 350, "GAME LOOP")], objects=[o]))
    top, mid, bottom = body[208], body[240], body[400]          # rows 6 (y 192-224) .. 12 (384-416)
    assert top[18] == "┌" and top[43] == "┐" and top[19:].startswith("o1 GAME LOOP yellow─")
    assert mid[18] == "│" and mid[43] == "│" and mid[19:43].strip() == ""   # fill cleared: the box says it
    assert bottom[18] == "└" and bottom[43] == "┘" and set(bottom[19:43]) == {"─"}
    assert sum(ln.count("GAME LOOP") for ln in body.values()) == 1   # OCR of its label isn't repeated
    assert 272 not in body                                     # identical inside rows collapsed (⋮)


def test_small_object_inline_and_long_label_truncated():
    img, _ = blank()
    objs = [obj("o4", (130, 60, 60, 24), "Save", kind="button"),
            obj("o9", (500, 500, 120, 100), "A very long sticky note title")]
    _, _, body = parse(textmap.text_map(RECT, img=img, ocr_lines=[], objects=objs))
    assert body[16].startswith(" [o4 Save]")                   # w:30,10: col 1, row 0
    edge = textmap.text_map(RECT, img=img, ocr_lines=[], objects=[obj("o3", (1990, 60, 30, 24), "Share")])
    assert parse(edge)[2][16].endswith("[o3 Share]")            # at the right edge: shifted left, not cut
    top = body[464]
    inner = top[top.index("┌") + 1:top.index("┐")]
    assert inner.startswith("o9 A ") and inner.endswith("…") and len(inner) == 6


def test_colour_only_when_it_tells_objects_apart():
    img, _ = blank()
    objs = [obj("o1", (200, 200, 300, 100), "Note", color="white"),
            obj("o2", (600, 200, 300, 100), "Note", color="red"),
            obj("o3", (1000, 200, 300, 100), "Title", color="black"),
            obj("o4", (1400, 200, 300, 100), "", color="blue"),
            obj("o5", (200, 600, 300, 100), "Big", color="gray", focused=True)]
    out = textmap.text_map(RECT, img=img, ocr_lines=[], objects=objs)
    assert "o1 Note white" in out and "o2 Note red" in out       # same label: colour tells them apart
    assert "o3 Title─" in out and "o4 shape blue" in out         # neutral unique: no tag; no label: kind
    assert "┏o5 Big━" in out and "┗" in out                       # focused: heavy box


def test_elements_matching_an_object_are_not_drawn_twice():
    img, _ = blank()
    els = [NS(short="button", name="Save", box=(130, 60, 60, 24))]
    out = textmap.text_map(RECT, img=img, ocr_lines=[], elements=els,
                           objects=[obj("o4", (130, 60, 60, 24), "Save", kind="button")])
    assert "[o4 Save]" in out and "[Save]" not in out


def test_inputs_drawn_and_aged(monkeypatch):
    img, _ = blank()
    now = time.time()
    monkeypatch.setattr(textmap.time, "time", lambda: now)  # ages must not drift under a loaded run
    inputs = [{"t": now - 20, "kind": "click", "at": (420, 290), "to": None, "text": None},
              {"t": now - 9, "kind": "drag", "at": (900, 290), "to": (900, 690), "text": None},
              {"t": now - 4, "kind": "type", "at": (1300, 490), "to": None, "text": "hello world"},
              {"t": now - 1, "kind": "key", "at": None, "to": None, "text": "ctrl+z"},
              {"t": now - 2, "kind": "click", "at": (5000, 5000), "to": None, "text": None}]
    head, _, body = parse(textmap.text_map(RECT, img=img, ocr_lines=[], inputs=inputs))
    legend = head[1]
    assert legend.startswith("deskpilot's inputs here (newest first): ✕1 click s:5000,5000 off map 2s ago")
    assert "; 2 key ctrl+z 1s ago; ⌨3 typed 'hello world' w:1200,440 4s ago; " in legend
    assert "; ●4↓ drag w:800,240→w:800,640 9s ago; ✕5 click w:320,240 20s ago" in legend
    assert body[240][20:22] == "✕5" and body[240][50:52] == "●4"   # w:320 → col 20, w:800 → col 50
    assert body[656][50] == "↓" and body[272][50] == "·"            # drag end arrow, path (rows below: ⋮)
    assert body[432][75:77] == "⌨3"


def test_budget_cluttered_1080p_with_objects_and_inputs():
    img, d = blank()
    rnd = random.Random(2)
    for _ in range(400):
        x, y = rnd.randrange(1900), rnd.randrange(1060)
        d.rectangle((x, y, x + rnd.randrange(4, 120), y + rnd.randrange(4, 60)), outline=(40, 40, 40))
    lines = [(rnd.randrange(150, 1900), rnd.randrange(60, 1120), "label %d words here" % i) for i in range(60)]
    objs = [obj(f"o{i}", (rnd.randrange(100, 1900), rnd.randrange(50, 1100), rnd.randrange(20, 240),
                          rnd.randrange(16, 160)), "thing %d" % i, color=rnd.choice(["red", "gray", "blue"]))
            for i in range(1, 81)]   # 80 UI-sized objects, overlapping at random
    now = time.time()
    inputs = [{"t": now - i, "kind": k, "at": (rnd.randrange(100, 2000), rnd.randrange(50, 1100)),
               "to": (rnd.randrange(100, 2000), rnd.randrange(50, 1100)), "text": "some typed text"}
              for i, k in enumerate(["click", "drag", "type", "key", "scroll", "click", "drag", "click"])]
    t = time.perf_counter()
    out = textmap.text_map(RECT, img=img, ocr_lines=lines, objects=objs, inputs=inputs)
    took = time.perf_counter() - t
    assert len(out) <= 4800, len(out)
    assert len(out.splitlines()) <= 3 + 34 and took < 1.0, took


def test_recent_ring_per_window(monkeypatch):
    monkeypatch.setattr(server, "_RECENT", {})
    w = NS(id=7)
    server._remember(w, "click", 10, 20)
    server._remember(w, "type", None, None, text="hi")
    server._remember(w, "move", 1, 1)                    # not an action the map draws
    server._remember(w, "key", 500, 500, text="ctrl+s")
    server._remember(None, "click", 1, 1)
    ring = server._RECENT[7]
    assert [e["kind"] for e in ring] == ["click", "type", "key"]
    assert ring[1]["at"] == (10, 20) and ring[1]["text"] == "hi"   # typed where it last clicked
    assert ring[2]["at"] is None and ring[2]["text"] == "ctrl+s"
    for i in range(10):
        server._remember(w, "drag", i, i, i + 5, i + 9)
    assert len(ring) == 8 and ring[-1]["to"] == (14, 18) and ring[0]["at"] == (2, 2)


def test_after_map_passes_objects_and_inputs(monkeypatch):
    win = xutil.Win(0x7, 0, 1, "app.App", "app", 100, 50, 800, 600)
    seen = {}
    stub = types.ModuleType("deskpilot.textmap")
    stub.text_map = lambda rect, **kw: seen.update(kw, rect=rect) or "MAP"
    monkeypatch.setitem(sys.modules, "deskpilot.textmap", stub)
    monkeypatch.setattr(deskpilot, "textmap", stub, raising=False)
    monkeypatch.setattr(server, "_win_of", lambda i: win)
    monkeypatch.setattr(server, "_grab_win", lambda w: Image.new("RGB", (800, 600)))
    monkeypatch.setattr(server, "screen_change", lambda w, a, b: None)
    monkeypatch.setattr(server, "_map_objects", lambda w, img: (["OBJ"], [(1, 2, "x")]))
    monkeypatch.setattr(server, "_RECENT", {0x7: [{"kind": "click"}]})
    _, _, mp, _ = server._screen_after(win, None, "map", settle=False)
    assert mp == "MAP" and seen["objects"] == ["OBJ"] and seen["inputs"] == [{"kind": "click"}]
    assert seen["ocr_lines"] == [(1, 2, "x")]   # detect()'s OCR is reused, not run twice


def test_map_objects_without_the_module_is_none(monkeypatch):
    monkeypatch.setitem(sys.modules, "deskpilot.objects", None)   # import raises ImportError
    assert server._map_objects(NS(id=1), None) == (None, None)
