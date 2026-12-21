"""textmap.text_map on synthetic frames: positions, rulers, ink classes, themes, size budget."""
import os
import random
import re
import sys
from types import SimpleNamespace as NS

from PIL import Image, ImageDraw

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from deskpilot import textmap  # noqa: E402

RECT = (100, 50, 1920, 1080)   # a window not at the origin: every number must be screen px
DARK, LIGHT = (18, 18, 18), (250, 250, 250)


def parse(text):
    """(legend, {screen x of a ruler mark: its column}, {row y: content}, column offset)."""
    legend, ruler, *rows = text.split("\n")
    off = len(ruler) - len(ruler.lstrip())
    marks = {int(m.group(1)): m.start() - off for m in re.finditer(r"\|(\d+)", ruler)}
    body = {}
    for line in rows:
        head, content = line[:off - 1], line[off:]
        if head.strip().isdigit():
            body[int(head)] = content
    return legend, marks, body, off


def at(body, y, x, cw=16, ch=32, x0=RECT[0]):
    """The character at screen x,y (the row whose centre is within half a row of y)."""
    ry = min(body, key=lambda r: abs(r - y))
    assert abs(ry - y) <= ch / 2, (y, sorted(body))
    line = body[ry]
    c = int((x - x0) // cw)
    return line[c] if c < len(line) else " "


def frame(bg=DARK):
    img = Image.new("RGB", RECT[2:], bg)
    return img, ImageDraw.Draw(img)


def test_ruler_and_legend_are_screen_px():
    img, _ = frame()
    out = textmap.text_map(RECT, img=img, ocr_lines=[])
    legend, marks, body, _ = parse(out)
    assert "16x32 px" in legend and "1920x1080 at 100,50" in legend
    assert marks[108] == 0 and marks[268] == 10 and marks[1868] == 110   # cell centres, every 10 cols
    assert body == {}                                                    # all empty: collapsed
    assert out.splitlines()[-1].strip() == "… 66-1122 empty"


def test_rectangle_outline_is_hash_with_empty_inside():
    img, d = frame()
    d.rectangle((400, 300, 800, 600), outline=(220, 220, 220), width=2)   # screen 500..900 x 350..650
    _, _, body, _ = parse(textmap.text_map(RECT, img=img, ocr_lines=[]))
    assert at(body, 352, 600) == "#" and at(body, 648, 700) == "#"       # top and bottom edges
    assert at(body, 500, 505) == "#" and at(body, 500, 899) == "#"       # left and right edges
    assert at(body, 500, 700) == " "                                     # inside is background
    assert at(body, 500, 300) == " " and at(body, 500, 1200) == " "
    assert min(body) > 300 and max(body) < 700                           # empty rows collapsed


def test_text_written_literally_and_wins_over_ink():
    img, d = frame()
    d.rectangle((400, 300, 800, 600), outline=(220, 220, 220), width=2)
    d.rectangle((635, 440, 725, 460), fill=(240, 240, 240))              # "glyph" ink under the OCR line
    lines = [(780, 500, "inside the box"), (240, 155, "Hello world")]
    _, _, body, _ = parse(textmap.text_map(RECT, img=img, ocr_lines=lines))
    row = body[min(body, key=lambda r: abs(r - 500))]
    c = (780 - 7 * 14 // 2 - 100) // 16                                  # left edge of the estimated box
    assert row[c:c + 14] == "inside the box"
    assert "#" not in row[c - 1:c + 15]
    assert "Hello world" in body[min(body, key=lambda r: abs(r - 155))]


def test_fill_and_image_are_shaded():
    img, d = frame()
    d.rectangle((1200, 200, 1500, 400), fill=(200, 120, 60))              # solid fill
    rnd = random.Random(1)
    for y in range(700, 900, 2):                                         # a photo-like block
        for x in range(1300, 1600, 2):
            d.rectangle((x, y, x + 1, y + 1), fill=(rnd.randint(80, 255), rnd.randint(60, 255), 90))
    lines = [(1500, 800, "aa"), (1450, 300, "Login flow")]             # OCR noise on the photo, a label
    _, _, body, _ = parse(textmap.text_map(RECT, img=img, ocr_lines=lines))
    assert at(body, 350, 1450) == "░" and at(body, 850, 1550) == "░"
    assert at(body, 350, 1700) == " "
    assert "aa" not in body[min(body, key=lambda r: abs(r - 800))]
    assert "Login flow" in body[min(body, key=lambda r: abs(r - 300))]


def test_controls_from_elements():
    img, d = frame()
    d.rectangle((0, 950, 90, 980), outline=(200, 200, 200))               # the button's own border
    els = [NS(short="button", name="Save", box=(100, 1000, 90, 30)),
           NS(short="entry", name="Search", box=(300, 1000, 400, 30), editable=True),
           NS(short="label", name="ignored", box=(800, 1000, 100, 30)),
           NS(short="button", name="", box=(900, 1000, 30, 30))]
    lines = [(145, 1015, "Save"), (1000, 1015, "status ok")]               # "Save" is the button's label
    _, _, body, _ = parse(textmap.text_map(RECT, img=img, ocr_lines=lines, elements=els))
    row = body[min(body, key=lambda r: abs(r - 1015))]
    assert row.startswith("[Save] ") and row.count("Save") == 1
    assert row[12:12 + 25] == "_Search" + "_" * 18                       # padded to the field's width
    assert "ignored" not in row and "status ok" in row


def test_light_theme():
    img, d = frame(LIGHT)
    d.rectangle((400, 300, 800, 600), outline=(60, 60, 60), width=2)
    d.rectangle((1200, 200, 1500, 400), fill=(53, 132, 228))
    d.rectangle((0, 0, 1919, 40), fill=(235, 235, 235))                  # a faint header bar: background
    _, _, body, _ = parse(textmap.text_map(RECT, img=img, ocr_lines=[]))
    assert at(body, 352, 600) == "#" and at(body, 500, 700) == " " and at(body, 350, 1450) == "░"
    assert 66 not in body                                                # header row is empty: collapsed


def test_small_window_gets_8px_cells():
    img = Image.new("RGB", (400, 300), LIGHT)
    out = textmap.text_map((10, 20, 400, 300), img=img, ocr_lines=[(60, 40, "File")])
    legend, marks, body, _ = parse(out)
    assert "8x16 px" in legend and marks[14] == 0 and max(marks.values()) == 40
    assert body[44].startswith("    File")


def test_budget_busy_1080p():
    """A cluttered 1920x1080 window (ink everywhere, 60 text lines) stays within ~1.5k tokens."""
    img, d = frame()
    rnd = random.Random(2)
    for _ in range(400):
        x, y = rnd.randrange(1900), rnd.randrange(1060)
        d.rectangle((x, y, x + rnd.randrange(4, 120), y + rnd.randrange(4, 60)), outline=(200, 200, 200))
    lines = [(rnd.randrange(150, 1900), rnd.randrange(60, 1120), "label %d words here" % i) for i in range(60)]
    out = textmap.text_map(RECT, img=img, ocr_lines=lines)
    assert len(out.splitlines()) <= 2 + 34 and max(map(len, out.splitlines())) <= 200
    assert len(out) <= 4800, len(out)


def test_empty_region_is_refused():
    import pytest
    with pytest.raises(ValueError, match="empty region 0x40"):
        textmap.text_map((10, 10, 0, 40))
