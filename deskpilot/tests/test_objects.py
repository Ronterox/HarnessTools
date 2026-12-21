"""objects.py (Lane O): detect() on synthetic frames, resolve()/choose() scoring and refusals, to= parsing,
and the server's objects()/act(target=)/input(target=, to=) with every X call faked."""
import re
import shutil
import time

import pytest
from PIL import Image as PILImage, ImageDraw

from deskpilot import objects, server, vision, xutil

WIN = xutil.Win(0x7, 0, 4343, "app.App", "app", 100, 50, 800, 600)
WHITE, YELLOW, GRAY, BLUE, INK = (255, 255, 255), (255, 214, 50), (200, 200, 200), (40, 110, 230), (30, 30, 30)


def scene():
    """(image of WIN, OCR labels in screen px) of a small app: buttons, free text, a shape, twin texts."""
    img = PILImage.new("RGB", (WIN.w, WIN.h), WHITE)
    d = ImageDraw.Draw(img)
    f = vision._font(20)
    labels = []

    def text(x, y, s):
        d.text((x, y), s, fill=INK, font=f)
        x1, y1, x2, y2 = d.textbbox((x, y), s, font=f)
        labels.append((WIN.x + x1, WIN.y + y1, x2 - x1, y2 - y1, s))
    d.rounded_rectangle((620, 20, 780, 70), 8, fill=YELLOW)          # yellow button, top right
    text(660, 35, "Submit")
    d.rounded_rectangle((20, 20, 180, 70), 8, fill=GRAY)             # gray button, top left
    text(60, 35, "Cancel")
    d.rectangle((250, 230, 470, 320), outline=INK, width=2)         # an outlined box with a label
    text(290, 265, "GAME LOOP")
    text(300, 400, "CHARACTERS")                                    # free text, two lines = one block
    text(300, 424, "and the cast")
    text(60, 540, "Save")                                           # twin texts: ambiguous
    text(660, 540, "Save")
    d.rectangle((560, 380, 700, 470), fill=BLUE)                    # a blue shape, no text
    return img, labels


def detect():
    img, labels = scene()
    return objects.detect(WIN, img=img, elements=[], labels=labels)


def by_label(objs, label):
    hit = [o for o in objs if o.label == label]
    assert len(hit) == 1, [(o.id, o.kind, o.label) for o in objs]
    return hit[0]


# ---------------------------------------------------------------- detect

def test_detect_names_colours_kinds_and_places():
    objs = detect()
    sub = by_label(objs, "Submit")
    assert (sub.kind, sub.color, sub.where, sub.source) == ("button", "yellow", "top right", "ink")
    assert abs(sub.box[0] - (WIN.x + 620)) <= 3 and abs(sub.box[2] - 161) <= 4
    can = by_label(objs, "Cancel")
    assert (can.kind, can.color, can.where) == ("button", "gray", "top left")
    game = by_label(objs, "GAME LOOP")   # text inside a shape is the shape's label, not its own object
    assert game.kind == "shape" and game.source == "ink" and game.where == "center"
    gx, gy = game.point                  # an outline is grabbed at its label
    assert WIN.x + 290 <= gx <= WIN.x + 400 and WIN.y + 260 <= gy <= WIN.y + 295
    block = by_label(objs, "CHARACTERS and the cast")
    assert (block.kind, block.source, block.color) == ("text", "ocr", "black")
    blue = [o for o in objs if o.color == "blue"]
    assert len(blue) == 1 and blue[0].kind == "shape" and blue[0].label == "" and blue[0].where == "bottom right"
    assert [o.id for o in objs] == [f"o{i}" for i in range(1, len(objs) + 1)]
    assert len(objs) == 7, [(o.id, o.kind, o.label) for o in objs]   # no glyph blobs left over
    assert objects.last(WIN) is objs


def test_tree_elements_win_over_ocr_and_ink():
    img, labels = scene()

    class El:
        def __init__(self, short, name, box, inter=True):
            self.short, self.name, self.box, self.interactive, self.editable = short, name, box, inter, False

        def ref(self):
            return "e1"
    els = [El("button", "Submit", (WIN.x + 620, WIN.y + 20, 161, 51))]
    objs = objects.detect(WIN, img=img, elements=els, labels=labels)
    sub = by_label(objs, "Submit")
    assert (sub.source, sub.kind, sub.ref, sub.color) == ("tree", "button", "e1", "yellow")
    assert sum(o.label == "Submit" for o in objs) == 1


def test_text_blocks_merge_lines_but_not_rows_far_apart():
    labels = [(10, 10, 100, 20, "first line"), (10, 34, 80, 20, "second"), (10, 90, 60, 20, "Far")]
    blocks = objects.text_blocks(labels)
    assert [t for _, t in blocks] == ["first line second", "Far"]
    assert blocks[0][0] == (10, 10, 100, 44)


@pytest.mark.parametrize("rgb,name", [
    ((255, 236, 153), "yellow"), ((255, 214, 50), "yellow"), ((240, 140, 0), "orange"), ((224, 49, 49), "red"),
    ((255, 201, 201), "pink"), ((178, 242, 187), "green"), ((165, 216, 255), "blue"), ((25, 113, 194), "blue"),
    ((21, 170, 191), "cyan"), ((132, 94, 247), "purple"), ((200, 200, 200), "gray"), ((250, 250, 250), "white"),
    ((20, 20, 20), "black"), ((120, 70, 20), "brown")])
def test_color_names(rgb, name):
    assert objects.color_name(rgb) == name


def test_where_grid():
    r = (100, 50, 900, 600)
    assert objects.where_of((110, 60, 10, 10), r) == "top left"
    assert objects.where_of((540, 60, 20, 10), r) == "top"
    assert objects.where_of((540, 340, 20, 20), r) == "center"
    assert objects.where_of((950, 340, 20, 20), r) == "right"
    assert objects.where_of((950, 600, 20, 20), r) == "bottom right"


@pytest.mark.skipif(not shutil.which("tesseract"), reason="no tesseract")
def test_detect_with_real_ocr_on_a_full_hd_window():
    win = xutil.Win(0x8, 0, 1, "a.A", "a", 0, 0, 1920, 1080)
    img = PILImage.new("RGB", (1920, 1080), WHITE)
    d = ImageDraw.Draw(img)
    f = vision._font(28)
    d.rounded_rectangle((1600, 60, 1820, 130), 10, fill=YELLOW)
    d.text((1650, 78), "Submit", fill=INK, font=f)
    d.rectangle((200, 600, 500, 760), outline=INK, width=2)
    d.text((260, 660), "GAME LOOP", fill=INK, font=f)
    d.text((800, 400), "CHARACTERS", fill=INK, font=f)
    t0 = time.perf_counter()
    objs = objects.detect(win, img=img, elements=[])
    assert time.perf_counter() - t0 < 5
    best = objects.resolve(objs, "yellow button top right")[0]   # found by colour + place, label or not
    assert best.color == "yellow" and best.box[:2] == (1600, 60)
    assert objects.resolve(objs, "GAME LOOP text")[0].label == "GAME LOOP"
    assert objects.resolve(objs, "CHARACTERS")[0].kind == "text"


# ---------------------------------------------------------------- resolve / choose

def test_resolve_plain_words():
    objs = detect()
    best, conf, _ = objects.resolve(objs, "yellow button top right")
    assert best.label == "Submit" and conf >= 0.9
    best, conf, _ = objects.resolve(objs, "click the yellow top right button")
    assert best.label == "Submit"
    best, conf, _ = objects.resolve(objs, "GAME LOOP text")
    assert best.label == "GAME LOOP" and conf >= objects.CONFIDENT
    best, conf, _ = objects.resolve(objs, '"characters"')
    assert best.label.startswith("CHARACTERS")
    assert objects.resolve(objs, "the blue shape")[0].color == "blue"
    assert objects.resolve(objs, "gray button")[0].label == "Cancel"


def test_resolve_by_id_and_unknown():
    objs = detect()
    o = objs[2]
    assert objects.resolve(objs, o.id) == (o, 1.0, [])
    assert objects.choose(objs, o.id, WIN)[0] is o
    with pytest.raises(RuntimeError, match="no object 'o99'"):
        objects.choose(objs, "o99", WIN)
    with pytest.raises(RuntimeError, match="no object matches 'Quokka'"):
        objects.choose(objs, "Quokka", WIN)


def test_ambiguous_target_is_refused_with_candidates():
    objs = detect()
    with pytest.raises(RuntimeError) as e:
        objects.choose(objs, "Save", WIN)
    msg = str(e.value)
    saves = [o for o in objs if o.label == "Save"]
    assert "not sure which object 'Save' means" in msg and "nothing done" in msg
    assert all(o.id in msg for o in saves) and "target='o3'" in msg
    left = objects.choose(objs, "Save bottom left", WIN)[0]   # a position word settles it
    assert left.where == "bottom left"


def test_weak_match_is_refused():
    objs = detect()
    with pytest.raises(RuntimeError, match="scores only"):
        objects.choose(objs, "purple button top left", WIN)   # the gray one top left: colour is wrong


def test_label_tiers_exact_beats_contains():
    objs = [objects.Obj("o1", "button", "Save", "gray", (0, 0, 50, 20), "top left", "tree"),
            objects.Obj("o2", "button", "Save As", "gray", (100, 0, 50, 20), "top", "tree")]
    assert objects.choose(objs, "Save", WIN)[0].id == "o1"
    assert objects.choose(objs, "Save As", WIN)[0].id == "o2"


# ---------------------------------------------------------------- to=

def test_to_directions_and_points():
    start = (300, 300)
    assert objects.parse_to("down 300", WIN, start)[:2] == (300, 600)
    assert objects.parse_to("left 100, up 50px", WIN, start)[:2] == (200, 250)
    assert objects.parse_to("w:400,200", WIN, start)[:2] == (500, 250)
    assert objects.parse_to("s:700,500", WIN, start)[:2] == (700, 500)
    with pytest.raises(RuntimeError, match="outside the window"):
        objects.parse_to("down 900", WIN, start)
    with pytest.raises(RuntimeError, match="not 'down 300'"):
        objects.parse_to("somewhere nice", WIN, start)


def test_to_object_and_relative_places():
    objs = detect()
    game = by_label(objs, "GAME LOOP")
    chars = by_label(objs, "CHARACTERS and the cast")
    blue = [o for o in objs if o.color == "blue"][0]
    x, y, how = objects.parse_to(blue.id, WIN, game.point, src=game, objs=objs)
    assert (x, y) == blue.point and how.startswith("onto " + blue.id)
    # below CHARACTERS: game's box goes 20 px under the block, centred on it; the grab point moves with it
    x, y, how = objects.parse_to("below CHARACTERS", WIN, game.point, src=game, objs=objs)
    dx, dy = x - game.point[0], y - game.point[1]
    assert game.box[1] + dy == chars.box[1] + chars.box[3] + objects.GAP
    assert abs((game.box[0] + dx + game.box[2] / 2) - (chars.box[0] + chars.box[2] / 2)) <= 1
    assert how.startswith("below " + chars.id)
    x, y, _ = objects.parse_to("right of the blue shape", WIN, (blue.point[0] - 200, blue.point[1]),
                               src=None, objs=objs)
    assert x == blue.box[0] + blue.box[2] + objects.GAP


# ---------------------------------------------------------------- server: objects(), act(target=), drag

@pytest.fixture
def env(monkeypatch):
    img, labels = scene()
    state = {"sent": [], "img": img}
    monkeypatch.setattr(xutil, "resolve_window", lambda w: WIN)
    monkeypatch.setattr(xutil, "focus_window", lambda w: None)
    monkeypatch.setattr(xutil, "active_window_id", lambda: WIN.id)
    monkeypatch.setattr(xutil, "is_own_terminal", lambda wid: False)
    monkeypatch.setattr(xutil, "window_at", lambda x, y: WIN)
    monkeypatch.setattr(xutil, "popup_rects", lambda w: [])
    monkeypatch.setattr(xutil, "current_display", lambda: ":99")
    monkeypatch.setattr(xutil, "window_name", lambda wid: "app")
    monkeypatch.setattr(xutil, "click", lambda *a, **k: state["sent"].append(("click", a)))
    monkeypatch.setattr(xutil, "move", lambda *a, **k: state["sent"].append(("move", a)))
    monkeypatch.setattr(xutil, "drag", lambda *a, **k: state["sent"].append(("drag", a)))
    monkeypatch.setattr(server, "_clear_stuck_modifiers", lambda: None)
    monkeypatch.setattr(server.osd, "show", lambda *a, **k: None)
    monkeypatch.setattr(server.osd, "hide", lambda: None)
    monkeypatch.setattr(server, "_status", lambda: "status")
    monkeypatch.setattr(server, "_touch", lambda w: None)
    monkeypatch.setattr(server, "_elements", lambda w: [])
    monkeypatch.setattr(server, "_focus_notice", lambda w, a: "")
    monkeypatch.setattr(server.time, "sleep", lambda s: None)
    monkeypatch.setattr(server.vision, "grab", lambda rect: state["img"])
    monkeypatch.setattr(vision, "ocr_lines", lambda rect, **k: [])
    monkeypatch.setattr(vision, "ocr_labels", lambda lines: labels)
    return state


def test_objects_tool_lists_one_line_each(env):
    out = server.objects(window="app")
    head, *lines = out.split("\n")
    assert head.startswith("7 objects on 0x00000007 'app'")
    sub = [l for l in lines if '"Submit"' in l][0]
    assert re.fullmatch(r'o\d+ button "Submit" yellow  w:70\d,4\d 16\dx5\d  top right', sub), sub
    q = server.objects(window="app", query="Save")
    assert "would be refused" in q and q.count('"Save"') == 2
    js = server.objects(window="app", query="yellow button top right", format="json")
    assert '"label":"Submit"' in js.replace(" ", "")


def test_drag_target_text_down_is_a_real_drag_from_its_label(env):
    out = server.input("drag", window="app", target="GAME LOOP text", to="down 200")
    kind, (x1, y1, x2, y2, *_) = env["sent"][-1]
    game = by_label(objects.last(WIN), "GAME LOOP")
    assert kind == "drag" and (x2 - x1, y2 - y1) == (0, 200)
    lx, ly, lw, lh = game.label_box
    assert lx <= x2 <= lx + lw and ly <= y2 <= ly + lh   # grabbed on its label; the remembered box moved along
    assert f'drag on {game.id} shape "GAME LOOP" black' in out and "->" in out
    out2 = server.input("drag", window="app", target=game.id, to="up 200")   # the id still works after the move
    assert env["sent"][-1][1][:4] == (x2, y2, x1, y1)
    assert game.id in out2


def test_ambiguous_drag_sends_nothing(env):
    with pytest.raises(Exception, match="not sure which object"):
        server.input("drag", window="app", target="Save", to="down 10")
    assert env["sent"] == []


def test_click_by_target_and_id_needs_objects_first(env):
    objects.LAST.clear()
    with pytest.raises(Exception, match="no objects\\(\\) of 0x00000007 yet"):
        server.input("click", window="app", target="o2")
    out = server.input("click", window="app", target="yellow button top right")
    assert env["sent"][-1][0] == "click" and '"Submit" yellow' in out


def test_act_target_clicks_the_object(env):
    out = server.act(target="gray button top left", window="app", verify=False)
    assert env["sent"][-1][0] == "click" and 'button "Cancel" gray' in out


def test_sequence_steps_take_target_and_to(env):
    out = server.sequence([{"do": "drag", "target": "the blue shape", "to": "left 100"}], window="app")
    assert out[0].startswith("all 1 steps ok"), out[0]
    x1, y1, x2, y2 = env["sent"][-1][1][:4]
    assert (x2 - x1, y2 - y1) == (-100, 0)


# ---------------------------------------------------------------- Lane V's live findings

def test_boxes_joined_by_an_arrow_stay_two_shapes_and_the_arrow_is_a_line():
    img = PILImage.new("RGB", (WIN.w, WIN.h), WHITE)
    d = ImageDraw.Draw(img)
    d.rectangle((50, 200, 250, 300), fill=YELLOW)
    d.rectangle((450, 200, 650, 300), fill=BLUE)
    d.line((250, 250, 450, 250), fill=INK, width=2)       # the connector
    d.polygon([(450, 250), (435, 242), (435, 258)], fill=INK)
    objs = objects.detect(WIN, img=img, elements=[], labels=[])
    kinds = sorted((o.kind, o.color) for o in objs)
    assert kinds == [("line", "black"), ("shape", "blue"), ("shape", "yellow")], kinds


def test_noise_ocr_is_not_an_object_and_a_photo_is_an_image():
    img = PILImage.new("RGB", (WIN.w, WIN.h), WHITE)
    rng = __import__("random").Random(3)
    photo = PILImage.new("RGB", (200, 150))
    photo.putdata([(rng.randrange(256), rng.randrange(256), rng.randrange(256)) for _ in range(200 * 150)])
    img.paste(photo, (300, 200))
    labels = [(WIN.x + 320, WIN.y + 220, 20, 12, "aa"), (WIN.x + 360, WIN.y + 260, 30, 12, "4 A"),
              (WIN.x + 330, WIN.y + 300, 30, 12, "moe")]
    objs = objects.detect(WIN, img=img, elements=[], labels=labels)
    assert [(o.kind, o.label) for o in objs] == [("image", "")]
    assert objects._wordy("OK") and objects._wordy("Save") and objects._wordy("12")
    assert not objects._wordy("i,") and not objects._wordy("x0,")


def test_tree_containers_are_not_objects():
    class El:
        def __init__(self, short, name, box, inter):
            self.short, self.name, self.box, self.interactive, self.editable = short, name, box, inter, False

        def ref(self):
            return "e"
    img = PILImage.new("RGB", (WIN.w, WIN.h), WHITE)
    els = [El("toolbar", "Navigation", (WIN.x, WIN.y, 800, 40), False),
           El("button", "Back", (WIN.x + 5, WIN.y + 5, 30, 30), True),
           El("button", "Reload", (WIN.x + 45, WIN.y + 5, 30, 30), True)]
    objs = objects.detect(WIN, img=img, elements=els, labels=[])
    assert sorted(o.label for o in objs) == ["Back", "Reload"]


@pytest.mark.skipif(not shutil.which("tesseract"), reason="no tesseract")
def test_text_on_filled_boxes_is_read_by_the_second_pass():
    img = PILImage.new("RGB", (WIN.w, WIN.h), WHITE)
    d = ImageDraw.Draw(img)
    f = vision._font(26)
    d.rectangle((50, 200, 290, 290), fill=(255, 236, 153))
    d.text((90, 230), "PLAY GAME", fill=(30, 30, 30), font=f)
    d.rectangle((400, 200, 640, 290), fill=(25, 113, 194))
    d.text((450, 230), "STOP NOW", fill=(255, 255, 255), font=f)
    objs = objects.detect(WIN, img=img, elements=[], labels=[])   # the first pass read nothing
    assert sorted((o.label, o.color) for o in objs) == [("PLAY GAME", "yellow"), ("STOP NOW", "blue")]
    assert objects.resolve(objs, "STOP NOW")[0].color == "blue"


@pytest.mark.skipif(not shutil.which("tesseract"), reason="no tesseract")
def test_glyphs_the_first_pass_missed_become_one_text_object():
    img = PILImage.new("RGB", (WIN.w, WIN.h), WHITE)
    d = ImageDraw.Draw(img)
    d.text((100, 400), "STORY IDEAS", fill=(224, 49, 49), font=vision._font(30))
    objs = objects.detect(WIN, img=img, elements=[], labels=[])
    assert [(o.kind, o.label, o.color) for o in objs] == [("text", "STORY IDEAS", "red")]


def test_ocr_reading_a_curve_does_not_eat_the_shape():
    img = PILImage.new("RGB", (WIN.w, WIN.h), WHITE)
    ImageDraw.Draw(img).ellipse((300, 200, 500, 320), outline=(47, 158, 68), width=2)
    objs = objects.detect(WIN, img=img, elements=[], labels=[(WIN.x + 300, WIN.y + 200, 200, 120, "CO")])
    assert [(o.kind, o.label, o.color) for o in objs] == [("shape", "", "green")]
