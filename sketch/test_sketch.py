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


def test_image_frame():
    label = "[ image: a.png 200x100 ]"
    rows = sk.ascii_mask([], 40, 200, (200, 100, label)).split("\n")
    assert rows[0] == "." + label + "." * (40 - 1 - len(label)), rows[0]
    assert rows[-1] == ":" + "." * 38 + ":", rows[-1]
    assert all(r[0] == ":" and r[-1] == ":" and set(r[1:-1]) <= {" "} for r in rows[1:-1])
    assert len(rows) == 10                        # whole image area, 2:1 cells, no crop
    # shapes render as usual inside; frame characters never cover ink or text
    shapes = shapes_of([{"type": "line", "points": [[0, 0], [200, 0]]},
                        {"type": "text", "points": [[60, 40]], "text": "hi"}])
    rows = sk.ascii_mask(shapes, 40, 200, (200, 100, label)).split("\n")
    assert set(rows[0]) == {"-"}, rows[0]         # the line along the top edge wins
    assert any("hi" in r for r in rows)
    # ink outside the image widens the mask; the frame stays on the image bounds
    out = shapes_of([{"type": "line", "points": [[0, 50], [400, 50]]}])
    rows = sk.ascii_mask(out, 40, 200, (200, 100, label)).split("\n")
    assert rows[1] == ":" + " " * 19 + ":" and set(rows[2]) == {"-"} and len(rows[2]) == 40
    # no frame: unchanged
    assert sk.ascii_mask(shapes, 40, 200) == sk.ascii_mask(shapes, 40, 200, None)


def test_image_native_resolution():
    from PIL import Image
    with tempfile.TemporaryDirectory() as tmp:
        big = os.path.join(tmp, "big.png")
        Image.new("RGB", (2000, 1000), "white").save(big)
        bg = sk.load_image(big)
        assert bg["size"] == (1000, 500) and bg["name"] == "big.png" and bg["data"] is None
        assert sk.load_image(os.path.join(HERE, "examples", "chart.png"))["size"] == (480, 260)
        tall = os.path.join(tmp, "tall.png")
        Image.new("RGBA", (500, 1280), (0, 0, 0, 0)).save(tall)   # transparent
        t = sk.load_image(tall)
        assert t["size"] == (250, 640) and t["img"].getpixel((5, 5)) == (255, 255, 255)
        with open(big, "rb") as f:
            pasted = sk.load_image(f.read())
        assert pasted["name"] is None and pasted["data"][:4] == b"\x89PNG"
        # a horizontal 2.5 px line at canvas y=100 lands at native y=200, 5 px thick
        line = shapes_of([{"type": "line", "points": [[100, 100], [900, 100]]}])
        img = sk.render_png(line, bg["size"], bg=bg).convert("L")
        assert img.size == (2000, 1000)
        dark = [y for y in range(190, 211) if img.getpixel((1000, y)) < 128]
        assert dark and 197 <= min(dark) and max(dark) <= 203 and len(dark) >= 4, dark
        assert img.getpixel((1000, 150)) == 255                  # the image shows elsewhere
        # --from-json: image relative to the JSON; a missing image is exit 2
        doc = os.path.join(tmp, "d.json")
        with open(doc, "w") as f:
            json.dump({"image": "big.png", "shapes": []}, f)
        run = lambda: subprocess.run([sys.executable, os.path.join(HERE, "sketch"),
                                      "--from-json", doc, "-o", os.path.join(tmp, "o.png")],
                                     capture_output=True, text=True, timeout=60)
        r = run()
        assert r.returncode == 0 and "[ image: big.png 2000x1000 ]" in r.stdout, r.stderr
        assert Image.open(os.path.join(tmp, "o.png")).size == (2000, 1000)
        os.remove(big)
        r = run()
        assert r.returncode == 2 and "cannot read image" in r.stderr and not r.stdout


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
