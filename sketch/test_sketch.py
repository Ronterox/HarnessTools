#!/usr/bin/env python3
"""Plain-assert tests for the pure functions of sketch. Run: python3 sketch/test_sketch.py"""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.dont_write_bytecode = True
_loader = importlib.machinery.SourceFileLoader("sketch_mod", os.path.join(HERE, "sketch"))
_spec = importlib.util.spec_from_loader("sketch_mod", _loader)
sk = importlib.util.module_from_spec(_spec)
_loader.exec_module(sk)


def shapes_of(doc):
    return sk.parse_doc(doc)[0]


def test_wrap():
    w = sk.text_width("aaa bbb")
    assert sk.wrap_lines("aaa bbb ccc", w) == ("aaa bbb", "ccc")
    assert sk.wrap_lines("aaa bbb ccc", 10000) == ("aaa bbb ccc",)
    assert sk.wrap_lines("one\ntwo", 10000) == ("one", "two")       # newlines kept
    long = "x" * 40
    lines = sk.wrap_lines("hi " + long, 60)                         # long word breaks by char
    assert lines[0] == "hi" and "".join(lines[1:]) == long, lines
    assert all(sk.text_width(l) <= 60 for l in lines)
    assert len(lines) > 2
    assert sk.wrap_lines("abc", 1) == ("a", "b", "c")                # always progresses
    # default wrap is the canvas right edge; "w" overrides it
    t = {"type": "text", "points": [(600, 10)], "text": "hello wide world"}
    assert sk.text_lines(t, 640) == sk.wrap_lines(t["text"], 40)
    assert sk.text_lines(dict(t, w=1000), 640) == ("hello wide world",)
    assert sk.text_box(t, 640)[3] == 10 + sk.LINE_H * len(sk.text_lines(t, 640))


def test_wrapped_text_in_ascii():
    t = shapes_of([{"type": "text", "points": [[0, 0]], "w": 70,
                    "text": "alpha beta gamma delta"}])
    lines = sk.text_lines(t[0], 640)
    assert len(lines) >= 3, lines
    rows = sk.ascii_mask(t, 80, 640).split("\n")
    got = [r.strip() for r in rows if r.strip()]
    assert got == list(lines), (got, lines)


def test_dash_ascii():
    solid = shapes_of([{"type": "line", "points": [[0, 0], [400, 0]]}])
    dashed = shapes_of([{"type": "line", "points": [[0, 0], [400, 0]], "dash": "dashed"}])
    dotted = shapes_of([{"type": "line", "points": [[0, 0], [400, 0]], "dash": "dotted",
                         "width": 5}])
    s = sk.ascii_mask(solid, 40, 640).strip()
    d = sk.ascii_mask(dashed, 40, 640).strip()
    o = sk.ascii_mask(dotted, 40, 640).strip()
    assert set(s) == {"-"} and len(s) >= 39, s
    assert o == d.replace("-", "\u2501"), (d, o)    # width 5: heavy, same gaps
    assert d.startswith("- - -") and "--" not in d, d
    assert len(d) >= len(s) - 1
    # dashed rect keeps its corners; dashed arrow keeps its head
    r = sk.ascii_mask(shapes_of([{"type": "rect", "points": [[0, 0], [300, 100]],
                                  "dash": "dashed"}]), 40, 640).split("\n")
    top = r[0].strip()
    assert top.startswith("+") and top.endswith("+") and "--" not in top, top
    a = sk.ascii_mask(shapes_of([{"type": "arrow", "points": [[0, 0], [300, 0]],
                                  "dash": "dotted"}]), 40, 640).strip()
    assert a.endswith(">") and "--" not in a, a


def test_dash_runs():
    pl = [(0.0, 0.0), (100.0, 0.0)]
    assert sk.dash_runs(pl, "solid", 2.5) == [pl]
    runs = sk.dash_runs(pl, "dashed", 2.5)
    assert len(runs) > 3 and all(len(r) >= 2 for r in runs)
    inked = sum(r[-1][0] - r[0][0] for r in runs)
    assert 30 < inked < 80, inked                # dashes cover part of the line
    dots = sk.dash_runs(pl, "dotted", 2.5)
    assert all(len(r) == 1 for r in dots) and len(dots) > 5
    # the PNG renders dashes: a dashed line has gaps a solid one lacks
    img_s = sk.render_png(shapes_of([{"type": "line", "points": [[10, 10], [200, 10]]}]),
                          (220, 20)).convert("L")
    img_d = sk.render_png(shapes_of([{"type": "line", "points": [[10, 10], [200, 10]],
                                      "dash": "dashed"}]), (220, 20)).convert("L")
    row_s = [img_s.getpixel((x, 10)) for x in range(15, 195)]
    row_d = [img_d.getpixel((x, 10)) for x in range(15, 195)]
    assert max(row_s) < 128, "solid line must be dark everywhere"
    assert sum(v > 200 for v in row_d) > 30, "dashed line must have white gaps"


def test_stamp_placement():
    hl = sk.BUILTIN_STAMPS["hline (full width)"]
    s = sk.place_stamp(hl, (123, 77), (640, 420))
    assert s[0]["points"] == [(0.0, 77.0), (640.0, 77.0)], s
    vl = sk.BUILTIN_STAMPS["vline (full height)"]
    s = sk.place_stamp(vl, (50, 9), (640, 420))
    assert s[0]["points"] == [(50.0, 0.0), (50.0, 420.0)], s
    c = sk.place_stamp(sk.BUILTIN_STAMPS["candle"], (100, 100), (640, 420))
    assert [x["type"] for x in c] == ["line", "rect", "line"]
    assert c[1]["points"] == [(90.0, 80.0), (110.0, 120.0)], c[1]    # centred body
    assert c[0]["points"][0] == (100.0, 60.0) and c[2]["points"][1] == (100.0, 140.0)
    # custom full-width stamp: x scales to the canvas, y centres on the click
    shapes = shapes_of([{"type": "rect", "points": [[200, 100], [300, 120]]},
                        {"type": "line", "points": [[250, 100], [250, 120]],
                         "dash": "dashed", "width": 3}])
    st = sk.make_stamp(shapes, 640, full_width=True)
    assert st["size"] == [100, 20]
    assert st["shapes"][0]["points"] == [(0, 0), (100, 0 + 20)]
    p = sk.place_stamp(st, (10, 300), (640, 420))
    assert p[0]["points"] == [(0.0, 290.0), (640.0, 310.0)], p[0]
    assert p[1]["points"] == [(320.0, 290.0), (320.0, 310.0)]
    assert p[1]["dash"] == "dashed" and p[1]["width"] == 3
    # unstretched custom stamp is centred on the click
    q = sk.place_stamp(sk.make_stamp(shapes, 640), (50, 50), (640, 420))
    assert q[0]["points"] == [(0.0, 40.0), (100.0, 60.0)], q[0]


def test_stamp_file_roundtrip():
    old = os.environ.get("XDG_CONFIG_HOME")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_CONFIG_HOME"] = tmp
        try:
            path = sk.stamps_path()
            assert path == os.path.join(tmp, "sketch", "stamps.json")
            assert sk.load_stamps() == {}                      # missing: empty, no crash
            shapes = shapes_of([{"type": "line", "points": [[10, 10], [60, 10]],
                                 "dash": "dotted"},
                                {"type": "text", "points": [[10, 20]], "text": "hi"}])
            st = sk.make_stamp(shapes, 640, full_height=True)
            sk.save_stamps({"mine": st})
            got = sk.load_stamps()
            assert list(got) == ["mine"]
            g = got["mine"]
            assert g["full_height"] and not g["full_width"]
            assert g["size"] == [float(v) for v in st["size"]]
            assert [s["points"] for s in g["shapes"]] == [s["points"] for s in st["shapes"]]
            assert g["shapes"][0]["dash"] == "dotted" and "w" in g["shapes"][1]
            sk.save_stamps({"mine": st, "other": st})           # overwrite by name
            assert sorted(sk.load_stamps()) == ["mine", "other"]
            # corrupt file: warning on stderr, empty result, no exception
            with open(path, "w") as f:
                f.write("{not json")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                assert sk.load_stamps() == {}
            assert "ignoring stamp file" in err.getvalue()
            # a bad stamp entry is skipped, good ones survive
            with open(path, "w") as f:
                json.dump({"stamps": {"bad": {"size": [1, 1], "shapes": [{"type": "x"}]},
                                      "ok": {"size": [1, 0], "shapes": [
                                          {"type": "line", "points": [[0, 0], [1, 0]]}]}}},
                          f)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                assert list(sk.load_stamps()) == ["ok"]
            assert "skipping stamp 'bad'" in err.getvalue()
            # saving over a corrupt file keeps a copy of it
            with open(path, "w") as f:
                f.write("garbage")
            sk.save_stamps({"x": st})
            assert open(path + ".bad").read() == "garbage"
            assert list(sk.load_stamps()) == ["x"]
        finally:
            if old is None:
                os.environ.pop("XDG_CONFIG_HOME", None)
            else:
                os.environ["XDG_CONFIG_HOME"] = old


GOLDEN_BOXES = """\
+----------------------+                                +----------------------+
|                      |           HTTP                 |                      |
|                      |                                |                      |
|       Client         |------------------------------->|       Server         |
|                      |                                |                      |
|                      |                                |                      |
+----------------------+                                +----------------------+"""


def test_old_json():
    with open(os.path.join(HERE, "examples", "boxes-arrow.json")) as f:
        shapes, size = sk.parse_doc(json.load(f))
    assert all(set(s) == {"type", "points", "text"} for s in shapes)
    assert sk.ascii_mask(shapes, 80, size[0]) == GOLDEN_BOXES
    # bad style values are rejected
    for bad in ({"dash": "wavy"}, {"width": 0}, {"w": -5}):
        try:
            sk.parse_doc([dict({"type": "line", "points": [[0, 0], [1, 1]]}, **bad)])
        except ValueError:
            pass
        else:
            raise AssertionError("accepted %r" % (bad,))


def test_colors_and_theme():
    # Excalidraw's dark filter: invert(93%) hue-rotate(180deg)
    assert sk.theme_color("#ffffff", True) == "#121212"
    assert sk.theme_color("#1e1e1e", True) == "#d3d3d3"
    assert sk.theme_color("#e03131", False) == "#e03131"
    assert sk.STROKES[0] == "#1e1e1e" and sk.FILLS[0] == "transparent"
    plain = [{"type": "rect", "points": [[0, 0], [200, 100]]},
             {"type": "text", "points": [[20, 40]], "text": "hi"}]
    colored = [dict(plain[0], color="#E03131", fill="#ffc9c9"), dict(plain[1], color="#1971c2")]
    cs = shapes_of(colored)
    assert cs[0]["color"] == "#e03131" and cs[0]["fill"] == "#ffc9c9"
    assert "fill" not in shapes_of([dict(plain[0], fill="transparent")])[0]
    stroke_only = [{k: v for k, v in s.items() if k != "fill"} for s in cs]
    assert sk.ascii_mask(stroke_only, 40, 640) == sk.ascii_mask(shapes_of(plain), 40, 640)
    other = [dict(cs[0], fill="#a5d8ff"), cs[1]]         # the fill colour does not matter
    assert sk.ascii_mask(other, 40, 640) == sk.ascii_mask(cs, 40, 640)
    for bad in ({"color": "red"}, {"fill": "#12345"}, {"color": "transparent"}):
        try:
            sk.parse_doc([dict(plain[0], **bad)])
        except ValueError:
            pass
        else:
            raise AssertionError("accepted %r" % (bad,))
    # PNG: dark background, fill under the stroke, stroke colour kept
    img = sk.render_png(cs, (220, 120), dark=False)
    assert img.getpixel((100, 50)) == (0xff, 0xc9, 0xc9)        # fill
    assert img.getpixel((150, 0))[0] > 200 > img.getpixel((150, 0))[1]   # red edge
    assert sk.render_png([], (20, 20), dark=True).getpixel((5, 5)) == (0x12, 0x12, 0x12)


def test_rough():
    r = shapes_of([{"type": "rect", "points": [[10, 10], [210, 110]], "seed": 7}])[0]
    a = sk.rough_polylines(r)
    assert a == sk.rough_polylines(r)                         # no wiggle on redraw
    assert len(a) == 1 and len(a[0]) == 8                     # 4 edges x 2 passes
    moved = dict(r, points=[(x + 50, y + 30) for x, y in r["points"]])
    b = sk.rough_polylines(moved)                             # a move keeps the wobble
    assert all(abs(q[0] - p[0] - 50) < 1e-6 and abs(q[1] - p[1] - 30) < 1e-6
               for pa, pb in zip(a[0], b[0]) for p, q in zip(pa, pb))
    assert sk.rough_polylines(dict(r, seed=8)) != a
    flat = [p for pl in a[0] for p in pl]
    assert any(p[0] < 10 or p[0] > 210 for p in flat)          # corners overshoot
    assert all(-5 < p[0] < 225 and -5 < p[1] < 125 for p in flat)
    noseed = dict(r)
    del noseed["seed"]
    assert sk.rough_polylines(noseed) == sk.rough_polylines(dict(noseed))  # derived seed
    arrow = shapes_of([{"type": "arrow", "points": [[0, 0], [100, 0]], "dash": "dashed"}])[0]
    groups = sk.rough_polylines(arrow)
    assert len(groups) == 2 and len(groups[0]) == 1 and len(groups[1]) == 2   # dashed: 1 pass
    tiny = shapes_of([{"type": "ellipse", "points": [[0, 0], [8, 8]], "seed": 1}])[0]
    pts = [p for pl in sk.rough_polylines(tiny)[0] for p in pl]
    assert all(-2 < x < 10 and -2 < y < 10 for x, y in pts)   # small shapes stay legible
    # display only: the mask ignores it, clean PNG is the old PNG
    shapes = shapes_of([{"type": "ellipse", "points": [[0, 0], [100, 60]]},
                        {"type": "arrow", "points": [[0, 80], [120, 80]]}])
    assert sk.render_png(shapes, (130, 100)).tobytes() == \
        sk.render_png(shapes, (130, 100), rough=False).tobytes()
    assert sk.render_png(shapes, (130, 100), rough=True).tobytes() != \
        sk.render_png(shapes, (130, 100)).tobytes()


def grid_of(shapes, cols=40):
    """Mask rows without the margin, for checks on row content."""
    return [r.strip() for r in sk.ascii_mask(shapes_of(shapes), cols, 640).split("\n")]


def test_fill_layering():
    rect = {"type": "rect", "points": [[0, 0], [200, 100]]}
    line = {"type": "line", "points": [[20, 50], [180, 50]]}
    filled = dict(rect, fill="#ffc9c9")
    rows = grid_of([filled])
    assert rows[0] == "+" + "-" * (len(rows[0]) - 2) + "+"      # outline over its fill
    inner = [r[1:-1] for r in rows[1:-1]]
    assert inner and all(set(r) == {":"} for r in inner), rows
    # a later fill covers earlier ink inside it ...
    assert "-" not in "".join(r[1:-1] for r in grid_of([line, filled])[1:-1])
    # ... but not later ink
    assert any("-" * 10 in r for r in grid_of([filled, line])[1:-1])
    # text is written last, on top of the fill; its spaces blank the fill
    txt = {"type": "text", "points": [[40, 40]], "text": "big DB"}
    rows = grid_of([filled, txt])
    hit_rows = [r for r in rows if "big" in r]
    assert hit_rows and "big DB" in hit_rows[0], rows
    assert "big DB" in grid_of([txt, filled])[[i for i, r in enumerate(rows)
                                                if "big" in r][0]]   # order does not matter
    # a filled ellipse shades inside its outline and nowhere outside it
    ell = grid_of([{"type": "ellipse", "points": [[0, 0], [200, 120]], "fill": "#b2f2bb"}])
    for r in ell:
        if ":" in r:
            assert r.index("#") < r.index(":") and r.rindex(":") < r.rindex("#"), r
    # transparent or missing fill: no shading
    assert ":" not in "".join(grid_of([dict(rect, fill="transparent")]))


def test_heavy_chars():
    H, V, D1, D2, BLK = "\u2501", "\u2503", "\u2571", "\u2572", "\u2588"
    rect = grid_of([{"type": "rect", "points": [[0, 0], [200, 100]], "width": 3}])
    assert rect[0] == "\u250f" + H * (len(rect[0]) - 2) + "\u2513", rect[0]
    assert rect[-1] == "\u2517" + H * (len(rect[-1]) - 2) + "\u251b", rect[-1]
    assert all(r[0] == V and r[-1] == V for r in rect[1:-1])
    line = lambda pts, w, **k: dict({"type": "line", "points": pts, "width": w}, **k)
    assert set("".join(grid_of([line([[0, 0], [300, 0]], 5)]))) == {H}
    assert set("".join(grid_of([line([[0, 0], [0, 300]], 3)]))) == {V}
    assert D2 in "".join(grid_of([line([[0, 0], [300, 300]], 3)]))
    assert D1 in "".join(grid_of([line([[0, 300], [300, 0]], 3)]))
    for w in (1, 2, 2.5):                                   # thin keeps today's characters
        assert set("".join(grid_of([line([[0, 0], [300, 0]], w)]))) == {"-"}
    assert set("".join(grid_of([{"type": "ellipse", "points": [[0, 0], [200, 100]],
                                 "width": 5}]))) <= {BLK, " "}
    assert BLK in "".join(grid_of([{"type": "pen", "points": [[0, 0], [100, 40]],
                                    "width": 3}]))
    arrow = grid_of([{"type": "arrow", "points": [[0, 0], [300, 0]], "width": 3}])[0]
    assert arrow.endswith(">") and set(arrow[:-1]) == {H}, arrow
    dashed = grid_of([line([[0, 0], [300, 0]], 3, dash="dashed")])[0]
    assert dashed.startswith(H + " " + H) and H + H not in dashed, dashed
    # where shapes overlap the later one wins: a later heavy line crosses a light rect
    box = {"type": "rect", "points": [[0, 0], [200, 100]]}
    cross = line([[-20, 50], [220, 50]], 3)
    rows = grid_of([box, cross])
    mid = [r for r in rows if H in r][0]
    assert "|" not in mid and set(mid.strip()) == {H}, rows
    rows = grid_of([cross, box])                           # the rect is later: its sides win
    mid = [r for r in rows if H in r][0]
    assert mid.count("|") == 2, rows


def test_utf8_in_c_locale():
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING",)}
    env.update(LANG="C", LC_ALL="C", PYTHONUTF8="0")      # force an ASCII stdout
    with tempfile.TemporaryDirectory() as tmp:
        out = subprocess.run([sys.executable, os.path.join(HERE, "sketch"), "--from-json",
                              os.path.join(HERE, "examples", "fills.json"),
                              "-o", os.path.join(tmp, "f.png")],
                             env=env, capture_output=True, timeout=60)
        assert out.returncode == 0, out.stderr
        text = out.stdout.decode("utf-8")
        assert "\u250f" in text and "\u2588" in text and ":" in text
        with open(os.path.join(tmp, "f.txt"), encoding="utf-8") as f:
            assert f.read() == text.split("\n", 1)[1]


def test_icons():
    import base64
    from PIL import Image
    for key, ops in sk.VECTOR_ICONS.items():                  # every icon renders
        img = Image.open(io.BytesIO(base64.b64decode(sk.icon_png(ops, "#ff0000", 30))))
        assert img.size == (30, 30) and img.mode == "RGBA", key
        alpha = img.getchannel("A")
        assert alpha.getextrema()[1] == 255, key               # some solid ink
        assert img.getpixel((0, 0))[3] == 0 or key[0] in ("width", "dash") or \
            key in ("save", "stamps", "save_stamp"), key       # corners stay transparent
    old = os.environ.get("XDG_CACHE_HOME")
    calls = []
    real = sk.icon_png
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_CACHE_HOME"] = tmp
        try:
            sk.icon_png = lambda *a, **k: calls.append(a) or real(*a, **k)
            first = sk.icon_images(["#111111", "#eeeeee"], 30)
            n = len(calls)
            assert n == 2 * len(sk.VECTOR_ICONS)
            assert sk.icon_images(["#111111", "#eeeeee"], 30) == first
            assert len(calls) == n                             # second start: from the cache
            sk.icon_images(["#222222"], 30)                    # other inputs: rebuilt
            assert len(calls) == n + len(sk.VECTOR_ICONS)
            with open(os.path.join(tmp, "sketch", "icons.json"), "w") as f:
                f.write("{broken")
            assert sk.icon_images(["#222222"], 30)[("pen", "#222222")]   # corrupt: rebuilt
        finally:
            sk.icon_png = real
            if old is None:
                os.environ.pop("XDG_CACHE_HOME", None)
            else:
                os.environ["XDG_CACHE_HOME"] = old


def test_replace_text():
    shapes = shapes_of([{"type": "rect", "points": [[0, 0], [10, 10]]},
                        {"type": "text", "points": [[5, 5]], "text": "old", "w": 80,
                         "color": "#e03131"},
                        {"type": "line", "points": [[0, 0], [9, 9]]}])
    new, changed = sk.replace_text(shapes, 1, "new words")
    assert changed and [s["type"] for s in new] == ["rect", "text", "line"]   # same z-order
    assert new[1] == dict(shapes[1], text="new words")        # keeps w, colour, position
    assert shapes[1]["text"] == "old"                          # input list untouched
    same, changed = sk.replace_text(shapes, 1, "old")
    assert not changed and same is shapes                      # no edit, no undo step
    gone, changed = sk.replace_text(shapes, 1, "  \n ")
    assert changed and [s["type"] for s in gone] == ["rect", "line"]   # empty deletes


def _png(tmp, name, size, color):
    from PIL import Image
    p = os.path.join(tmp, name)
    Image.new("RGB", size, color).save(p)
    return p


def test_image_shape():
    with tempfile.TemporaryDirectory() as tmp:
        small = sk.image_shape(_png(tmp, "a.png", (400, 200), "white"), (640, 420))
        assert small["points"] == [(120.0, 110.0), (520.0, 310.0)]    # native, centred
        big = sk.image_shape(_png(tmp, "b.png", (2000, 1000), "white"), (640, 420))
        x0, y0, x1, y1 = sk.box_of(big["points"])
        assert x1 - x0 <= 0.7 * 640 + 1e-9 and y1 - y0 <= 0.7 * 420 + 1e-9   # <= 70%
        assert abs((x1 - x0) / (y1 - y0) - 2) < 1e-9                  # aspect kept
        assert sk.hit(small, 300, 200, 640) and not sk.hit(small, 100, 200, 640)
        assert sk.touches(small, (100, 100, 600, 400), 640)           # enclosed: selected
        assert not sk.touches(small, (100, 100, 300, 400), 640)       # partly: not
        r = sk.reshape(small, 2, (720, 330), 640)                     # drag a corner
        assert r["points"][0] == (120.0, 110.0) and r["points"][1] == (720.0, 410.0)
        assert r["src"] == small["src"]


def test_image_frame():
    with tempfile.TemporaryDirectory() as tmp:
        img = dict(sk.image_shape(_png(tmp, "a.png", (400, 200), "white"), (640, 420)))
        rows = [r.strip() for r in sk.ascii_mask([img], 40, 640).split("\n")]
        label = "[ image: a.png 400x200 ]"
        assert rows[0].startswith("." + label + ".") and set(rows[0][len(label) + 1:]) == {"."}
        assert rows[-1] == ":" + "." * (len(rows[-1]) - 2) + ":", rows[-1]
        assert all(r[0] == ":" and r[-1] == ":" and not r[1:-1].strip() for r in rows[1:-1])
        # shapes on it render as usual; frame characters never cover ink or text
        notes = shapes_of([{"type": "line", "points": [[120, 110], [520, 110]]},
                           {"type": "text", "points": [[200, 200]], "text": "hi"}])
        rows = [r.strip() for r in sk.ascii_mask([img] + notes, 40, 640).split("\n")]
        assert set(rows[0]) == {"-"} and any("hi" in r for r in rows), rows
        # the mask crops to ink and image rects together; each image gets a frame
        two = [img, dict(img, points=[(560, 300), (600, 320)])]
        assert sk.ascii_mask(two, 40, 640).count("[ image") == 1      # 2nd too small
        far = shapes_of([{"type": "line", "points": [[0, 400], [40, 400]]}])
        rows = sk.ascii_mask([img] + far, 40, 640).split("\n")
        assert rows[-1].startswith("----") and rows[0].lstrip().startswith(".[ image")
        assert rows[0].index(".") > 0                                 # frame moved right


def test_image_render():
    from PIL import Image
    with tempfile.TemporaryDirectory() as tmp:
        img = sk.image_shape(_png(tmp, "c.png", (2000, 1000), (10, 200, 30)), (640, 420))
        x0, y0, x1, y1 = sk.box_of(img["points"])
        k = 2000 / (x1 - x0)                                          # native resolution
        line = shapes_of([{"type": "line", "points": [[x0, 210], [x1, 210]],
                           "color": "#000000"}])
        out = sk.render_png([img] + line, (640, 420), dark=False).convert("RGB")
        assert out.size == (round(640 * k), round(420 * k)), out.size
        assert out.getpixel((round((x0 + 30) * k), round((y0 + 30) * k))) == (10, 200, 30)
        assert out.getpixel((5, 5)) == (255, 255, 255)                # canvas around it
        ys = [y for y in range(round(200 * k), round(220 * k))
              if sum(out.getpixel((round(320 * k), y))) < 200]
        assert ys and abs((min(ys) + max(ys)) / 2 - 210 * k) < 3 and len(ys) >= 2.5 * k - 2
        # cap: a tiny box around a huge image stays within 5000 px
        tiny = dict(img, points=[(0, 0), (20, 10)])
        assert max(sk.render_png([tiny], (640, 420)).size) <= 5000
        # --from-json: src relative to the JSON; the old top-level "image" still works
        doc = os.path.join(tmp, "d.json")
        run = lambda: subprocess.run([sys.executable, os.path.join(HERE, "sketch"),
                                      "--from-json", doc, "-o", os.path.join(tmp, "o.png")],
                                     capture_output=True, text=True, timeout=60)
        with open(doc, "w") as f:
            json.dump({"shapes": [{"type": "image", "points": [[10, 10], [210, 110]],
                                   "src": "c.png"}]}, f)
        r = run()
        assert r.returncode == 0 and "[ image: c.png 2000x1000 ]" in r.stdout, r.stderr
        with open(doc, "w") as f:
            json.dump({"image": "c.png", "shapes": []}, f)
        r = run()
        assert r.returncode == 0 and "[ image: c.png 2000x1000 ]" in r.stdout, r.stderr
        assert Image.open(os.path.join(tmp, "o.png")).size == (2000, 1000)
        os.remove(os.path.join(tmp, "c.png"))
        sk._images.clear()
        r = run()
        assert r.returncode == 2 and "cannot read image" in r.stderr and not r.stdout


def test_auto_ink():
    with tempfile.TemporaryDirectory() as tmp:
        light = sk.image_shape(_png(tmp, "w.png", (200, 100), "white"), (640, 420))
        dark_bg = sk.image_shape(_png(tmp, "k.png", (200, 100), (18, 18, 24)), (640, 420))
        on = {"type": "line", "points": [(300, 200), (340, 200)], "text": ""}  # on the image
        off = {"type": "line", "points": [(10, 10), (40, 10)], "text": ""}     # beside it
        assert sk.auto_ink(off, [light, off], True) == sk.INK   # not over an image
        # pick the stored colour whose DISPLAYED value is far from the image brightness
        assert sk.auto_ink(on, [light, on], False) == "#1e1e1e"     # shows dark on light
        assert sk.auto_ink(on, [dark_bg, on], False) == "#ffffff"   # shows white on dark
        assert sk.auto_ink(on, [light, on], True) == "#ffffff"      # dark filter: #121212
        assert sk.auto_ink(on, [dark_bg, on], True) == "#1e1e1e"    # dark filter: #d3d3d3
        for bg, want_dark_ink in ((light, True), (dark_bg, False)):
            notes = shapes_of([{"type": "line", "points": [[250, 190], [390, 190]], "width": 5},
                               {"type": "line", "points": [[250, 220], [390, 220]], "width": 5,
                                "color": "#e03131"}])           # explicit colour: untouched
            for theme in (True, False):
                img = sk.render_png([bg] + notes, (640, 420), dark=theme).convert("RGB")
                col = [img.getpixel((320, y))[0] for y in range(185, 196)]
                assert min(col) < 80 if want_dark_ink else max(col) > 175, (bg["src"], theme)
            assert sk.ascii_mask([bg] + notes, 40, 640) == sk.ascii_mask(
                [bg] + [dict(s, color="#000000") for s in notes], 40, 640)


def test_reshape():
    line = shapes_of([{"type": "line", "points": [[0, 0], [10, 10]]}])[0]
    assert sk.reshape(line, 1, (50, 0), 640)["points"] == [(0.0, 0.0), (50, 0)]
    rect = shapes_of([{"type": "rect", "points": [[0, 0], [10, 10]]}])[0]
    assert sk.box_of(sk.reshape(rect, 2, (30, 40), 640)["points"]) == (0, 0, 30, 40)
    pen = shapes_of([{"type": "pen", "points": [[0, 0], [10, 5], [20, 10]]}])[0]
    assert sk.reshape(pen, 2, (40, 20), 640)["points"] == [(0, 0), (20, 10), (40, 20)]
    txt = shapes_of([{"type": "text", "points": [[5, 5]], "text": "a b c"}])[0]
    assert sk.reshape(txt, 0, (105, 0), 640)["w"] == 100
    assert sk.reshape(txt, 0, (0, 0), 640)["w"] == sk.MIN_WRAP
    assert "w" not in txt                       # originals are never mutated


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
            n += 1
    print("%d tests passed" % n)
