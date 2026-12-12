# sketch

Tiny drawing tool whose result an LLM can read. Run `sketch/sketch`, draw in the
small window, press save: the window closes and stdout gets the absolute PNG path
(first line) followed by an ASCII mask of the drawing. Python 3 stdlib + Pillow only.

```
sketch [-o PATH] [--cols N] [--size WxH] [--light] [--clean] [--image PATH] [--from-json FILE]
```

- `-o PATH` output PNG. Default `${SKETCH_DIR:-~/Pictures/sketches}/sketch-YYYYmmdd-HHMMSS.png`
  (dir created). The ASCII is also written to `<same-name>.txt`.
- `--cols N` mask width in characters (default 80). A very tall drawing is fitted into
  N x N instead, so the mask may be narrower than N.
- `--size WxH` canvas size (default 640x420).
- `--light` light theme. The default is dark (Excalidraw's dark mode). The PNG is
  rendered in the theme on screen at save time (the toolbar can switch it).
- `--clean` clean geometric strokes. The default is a hand-drawn look (rough.js style,
  like Excalidraw). Only the GUI and the PNG change; the mask is the same either way.
- `--image PATH` draw over this image (see "Drawing over an image").
- `--from-json FILE` headless (no display needed): render the shapes in FILE.

Environment: `SKETCH_DIR` (see `-o`), `XDG_CONFIG_HOME` (stamp file), `XDG_CACHE_HOME`
(icon cache). `SKETCH_IM=1` keeps the X input method (ibus etc.). By default the GUI
turns it off (`XMODIFIERS=@im=none`), because the input-method handshake adds about
0.4 s to startup. Plain typing, including accented keys on the keyboard layout, works
without it; set `SKETCH_IM=1` if you need compose, dead keys or an IME in text boxes.

Exit codes: 0 saved, 1 quit without saving (no stdout), 2 error (message on stderr).
stdout only ever holds the path line and the mask; an empty canvas prints just the path.

## GUI

Tools: `v` select, `p` pen, `l` line, `a` arrow, `r` rectangle, `e` ellipse, `t` text,
`x` eraser (click or drag over a shape to delete it). `Ctrl+S` or `Enter` (when not
typing text) save. `Esc` or closing the window quits without saving. `Ctrl+O` /
`Ctrl+V` open / paste a background image (see "Drawing over an image").

The toolbar is three rows of icons. Row 1: the tools, then save (floppy disk), undo,
redo. Row 2: stroke widths, dash styles, stamps (rubber stamp) and save stamp (rubber
stamp with `+`). Row 3: stroke and fill swatches and the light/dark toggle. Hover an
icon for its name and key. All icons are drawn line art (`VECTOR_ICONS`, a 16-unit
grid). `ICON_PX` at the top of the script sets their size and `ICON_STROKE` their line
weight. They are rendered once with Pillow and cached in
`${XDG_CACHE_HOME:-~/.cache}/sketch/icons.json`; the cache rebuilds itself when the
icons change, and deleting it is always safe.
Hints such as "click to place ..." appear in the canvas's bottom-left corner.

Text: click, type. The box wraps at the canvas right edge as you type. `Enter` commits,
`Shift+Enter` inserts a newline, `Esc` cancels the text.

Edit text: double-click it with the select tool, or click it with the text tool. The
box opens in place with the text, its wrap width and colour, and the cursor at the end.
`Enter` replaces the text as one undo step (the shape keeps its place). `Esc` leaves it
unchanged. Committing empty text deletes the shape.

Select (`v`):
- Click a shape to select it. `Shift`+click adds or removes a shape. Dragging on
  empty canvas selects every shape the rectangle touches.
- Drag a selected shape to move the whole selection.
- With one shape selected, drag its handles to reshape it. Line and arrow: endpoints.
  Rectangle and ellipse: corners. Pen: bounding-box corners, which scale the stroke.
  Text: the right-edge handle sets the wrap width.
- `Delete` / `BackSpace` removes the selection. `Esc` clears the selection; it only
  quits when nothing is selected.
- With any drawing tool, `Ctrl`+drag on a shape moves it.

Style: keys `1` `2` `3` `4` set the stroke width to 1, 2, 3 or 5 px. `d` cycles
solid, dashed, dotted. The toolbar has the same controls, plus 5 stroke colours and
5 fills (Excalidraw's quick picks). New shapes use the current style. With a
selection, changing a style changes the selected shapes.

Stamps (saved shapes, shared by every sketch window):
- `Ctrl+G` or the rubber-stamp-with-`+` button saves the selection under a name. Saving under an existing
  name overwrites it. "stretch to full width" / "stretch to full height" make the stamp
  span the canvas on that axis when placed.
- `s` opens the stamp menu at the mouse (also the rubber-stamp toolbar menu). Pick a stamp,
  then click: it is placed centred on the click and stays selected, so it can be moved
  at once. A stretched stamp spans the canvas and sits at the click's y (or x). `Esc`
  disarms. "Delete stamp" in the menu removes a saved stamp.
- Built-in stamps are always there: `hline (full width)`, `vline (full height)` and
  `candle` (a body with a wick above and below).

History is an undo tree kept in memory. `Ctrl+Z` undo, `Ctrl+Y` or `Ctrl+Shift+Z`
redo (follows the branch you were last on). Drawing after an undo starts a new
branch; the old one is kept, and `[` / `]` step back / forward through every state
in the order it was made, across branches (like vim's `g-` / `g+`). Every change is
one undo step: one stroke, one eraser drag, one move, one reshape, one style change,
one stamp placement.

## Drawing over an image

An image is a shape like the others: move it, resize it from a corner (the aspect ratio
is kept), delete it, undo. `Ctrl+O` opens an image (png, jpg, gif, webp), `Ctrl+V`
pastes one: an image on the clipboard, or a copied image file (a file manager's
`text/uri-list`, or a plain path). Pasting needs `xclip`; without it, or with no image
on the clipboard, a hint appears in the canvas corner. Several images are fine.

- A new image goes under everything, selected, at most 70% of the canvas in each
  direction (aspect kept, centred), so it can always be grabbed and resized.
- Clicking selects the image anywhere inside it, but shapes drawn on it come first, so
  notes stay clickable. A rubber band selects an image only if it encloses all of it.
- The canvas keeps its size (`--size`, default 640x420). `--image` without `--size` picks
  a canvas sized to the image, between 640x420 and 1000x640 (`MAX_IMAGE`).
- Images are shown as-is in both themes. Shapes without a colour drawn over an image get
  dark or light ink, whichever stands out from that image (a swatch you pick wins).
- The PNG is scaled up so the sharpest image is at its native resolution (at most 5000 px
  wide or tall); shapes, stroke widths, text and the hand-drawn wobble scale with it.
- A pasted image has no file, so it is saved next to the output as `<name>-src.png`
  (`-src-2.png`, ... for more), and the shape's `src` points at that file.
- The ASCII mask never shows the image. Each image's box gets a dotted frame with its
  file name and native size; the mask covers your ink and all image boxes. Frame
  characters never cover ink or text:

```
.[ image: chart.png 480x260 ]...................................................
:                                                                      ######  :
:                                                                    >#     ## :
:                        entry?                                                :
:..............................................................................:
  notes can sit outside the image
```

## Stamp file

`${XDG_CONFIG_HOME:-~/.config}/sketch/stamps.json`, one stamp per line:

```json
{"stamps": {
 "flag": {"size": [60, 120], "full_width": false, "full_height": false,
          "shapes": [{"type": "line", "points": [[0, 0], [0, 120]]},
                     {"type": "rect", "points": [[0, 40], [60, 80]]}]}
}}
```

`size` is the bounding box of the shapes. Their points are relative to its top-left.
`shapes` uses the shape-list format below. A missing file means no saved stamps. A file
that cannot be read is ignored with a warning on stderr. Saving a stamp then replaces
it and keeps the bad copy as `stamps.json.bad`.

## ASCII mask

Cropped to the ink bounding box plus a small margin, scaled to `--cols` wide with a 2:1
character aspect. A cell is ink if any part of a stroke falls in it. Line `- | / \`,
arrowheads `> < ^ v`, rectangle `+-|`, ellipse and pen `#`. Dashed and dotted strokes
leave every other cell blank.

- Heavy strokes: a `width` of 3 or more (toolbar 3 and 5) uses `━ ┃ ╱ ╲`, rectangle
  corners `┏ ┓ ┗ ┛`, and `█` for ellipse and pen. Arrowheads stay `> < ^ v`. Thinner
  strokes use the characters above.
- Fill: a rectangle or ellipse with a `fill` shades its inside with `:`. The fill colour
  does not matter.
- Layering: lines and arrows go first, then fills and outlines in drawing order. A fill
  covers the ink of earlier shapes inside it, then its own outline is drawn on top.
  When a heavy stroke overlaps another shape, the later shape wins. Without fills or
  heavy strokes the mask is exactly what older versions printed.
- Text is written last, on top of everything. It is not rasterized: each wrapped line
  is written literally on its own row at its position (truncated at the right edge).
  Spaces in text blank the fill under them.
- Colour, theme and the hand-drawn look do not change the mask.

stdout and the `.txt` file are always UTF-8, also in a C/POSIX locale.

## Shape list (`--from-json`)

A JSON list of shapes, or `{"size": [W, H], "shapes": [...]}` (`--size` overrides `size`).
Coordinates are canvas pixels, origin top-left. An `image` shape's `src` is relative to
the JSON file. The older top-level `"image": "path"` still works: it becomes one image
shape covering the canvas (sized to the image when there is no `size`). A missing or
unreadable image is exit 2.

| type      | points                       | text   |
|-----------|------------------------------|--------|
| `pen`     | 1 or more `[x, y]`           |        |
| `line`    | 2: start, end                |        |
| `arrow`   | 2: tail, head                |        |
| `rect`    | 2: opposite corners          |        |
| `ellipse` | 2: opposite corners of bbox  |        |
| `text`    | 1: top-left of the text      | string |
| `image`   | 2: opposite corners of its box | `src`: image file |

Optional keys. Without them a shape renders as before.

| key     | applies to     | value                                                       |
|---------|----------------|-------------------------------------------------------------|
| `width` | strokes        | stroke width in px, > 0 (toolbar: 1, 2, 3, 5; default 2.5)  |
| `dash`  | strokes        | `"solid"` (default), `"dashed"`, `"dotted"`                 |
| `color` | all            | `#rrggbb`, light-theme colour (default `#000000`)           |
| `fill`  | rect, ellipse  | `#rrggbb` or `"transparent"` (default)                      |
| `w`     | text           | wrap width in px (default: up to the canvas right edge)     |
| `seed`  | strokes        | integer for the hand-drawn wobble (default: from the points)|

Colours are stored as light-theme values. Dark mode shows them through Excalidraw's
canvas filter, `invert(93%) hue-rotate(180deg)`, so white becomes `#121212` and
`#1e1e1e` becomes light grey.

```json
{"shapes": [{"type": "rect", "points": [[40, 120], [200, 200]], "dash": "dashed",
             "width": 2, "color": "#1971c2", "fill": "#a5d8ff"},
            {"type": "text", "points": [[50, 130]], "text": "Client", "w": 140}]}
```

Examples in `examples/`: `boxes-arrow.json`, `circle.json`, `squiggle.json`,
`styles.json` (widths, dashes, wrapped text), `colors.json` and `fills.json`
(fills and heavy strokes in the mask), `over-image.json` (annotations over `chart.png`).

Tests: `python3 sketch/test_sketch.py`.
