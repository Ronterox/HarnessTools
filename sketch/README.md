# sketch

Tiny drawing tool whose result an LLM can read. Run `sketch/sketch`, draw in the
small window, press save: the window closes and stdout gets the absolute PNG path
(first line) followed by an ASCII mask of the drawing. Python 3 stdlib + Pillow only.

```
sketch [-o PATH] [--cols N] [--size WxH] [--from-json FILE]
```

- `-o PATH` output PNG. Default `${SKETCH_DIR:-~/Pictures/sketches}/sketch-YYYYmmdd-HHMMSS.png`
  (dir created). The ASCII is also written to `<same-name>.txt`.
- `--cols N` mask width in characters (default 80). A very tall drawing is fitted into
  N x N instead, so the mask may be narrower than N.
- `--size WxH` canvas size (default 640x420).
- `--from-json FILE` headless (no display needed): render the shapes in FILE.

Exit codes: 0 saved, 1 quit without saving (no stdout), 2 error (message on stderr).
stdout only ever holds the path line and the mask; an empty canvas prints just the path.

## GUI

Tools: `p` pen, `l` line, `a` arrow, `r` rectangle, `e` ellipse, `t` text (click, type,
Enter), `x` eraser (click or drag over a shape to delete it). `Ctrl+Z` undo,
`Ctrl+S` or `Enter` (when not typing text) save, `Esc` or closing the window quits
without saving (Esc while typing text only cancels that text).

## ASCII mask

Cropped to the ink bounding box plus a small margin, scaled to `--cols` wide with a 2:1
character aspect. A cell is ink if any part of a stroke falls in it. Line `- | / \`,
arrowheads `> < ^ v`, rectangle `+-|`, ellipse and pen `#`. Text is not rasterized: the
literal string is written at the text's position (truncated at the right edge).

## Shape list (`--from-json`)

A JSON list of shapes, or `{"size": [W, H], "shapes": [...]}` (`--size` overrides `size`).
Coordinates are canvas pixels, origin top-left.

| type      | points                       | text   |
|-----------|------------------------------|--------|
| `pen`     | 1 or more `[x, y]`           |        |
| `line`    | 2: start, end                |        |
| `arrow`   | 2: tail, head                |        |
| `rect`    | 2: opposite corners          |        |
| `ellipse` | 2: opposite corners of bbox  |        |
| `text`    | 1: top-left of the text      | string |

```json
{"shapes": [{"type": "rect", "points": [[40, 120], [200, 200]]},
            {"type": "text", "points": [[98, 150]], "text": "Client"}]}
```

Examples in `examples/` (`boxes-arrow.json`, `circle.json`, `squiggle.json`).
