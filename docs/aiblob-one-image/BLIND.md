# blind.py

Run with `uv run --with anthropic --with pillow python blind.py …`; the key comes from `ANTHROPIC_API_KEY` or `../../.env`.

```
blind.py lint X.svg                           # names-only text rules
blind.py read X.png -o answers.json           # blind reader (Sonnet 5.5)
blind.py grade answers.json facts/X.md -o score.json   # grader (Opus 5.5), 0-24
blind.py round X.svg facts/X.md OUTDIR [--skip-lint]   # lint, render, read, grade -> rN.*
blind.py baseline "Title" facts/X.md -o score.json [--rubric purpose]   # title-only floor
blind.py read X.png -o a.json [--reader-model M] [--key KEY.md]   # key = "How to read this kind of figure" (reader only)
blind.py models                                # resolve the default panel (Models API) and print it
blind.py panel X.png facts/X.md OUTDIR [--key KEY.md] [--models a,b] [--repeats N] [--jobs 6]
blind.py summarize DIR... [-o table.md]        # one row per panel folder
```

Panel: default readers are Opus 5.5, Sonnet 5 and Haiku 4.5, two repeats, the three least alike readers out of a 792-reading comparison (`--models all` = every served model with image input except Fable/Mythos). Each reads with no key (and with the key when given), effort `medium` where the model has effort, its own answer (no refusal fallback), structured outputs or else JSON in the prompt with one retry. Grader unchanged. Files: `<model>.<nokey|key>.<n>.answers.json/.score.json`, `panel.json`, `panel.md`; existing files are reused, so re-running fills only failed runs. Strong readers = Opus/Sonnet 5.x; the rest are weaker. Criterion classes: INTUITIVE no-key ≥ 2.0; NEEDS A HINT key ≥ 2.0 or gain ≥ 0.7; NOT CONVEYED otherwise.

Rubrics: `read`, `grade`, `round` and `panel` take `--rubric {full,purpose}` (default `full`, the original questions and criteria: purpose, users_and_interaction, how_to_run, entry_to_exit, parts_and_roles, own_vs_external, rules, breaks). `purpose` measures the great idea and leaves failures out: reader fields what_it_does, who_uses_it, how_to_start_it (incl. tests), how_to_interact, run_order, components {name, why_it_exists}, endpoints {method_and_path, what_it_does}, data_model {name, fields}, own_vs_external, confusing, confidence; criteria purpose, users_and_interaction, how_to_run, entry_to_exit, component_reasons, endpoints, data_model, own_vs_external (also 0–24). The grader is told breaks, error responses and thresholds are out of scope and not missing. The rubric is stored in `meta.rubric` of every answers/score file and in `panel.json` (absent = `full`); `grade` and a re-run `panel` refuse files of another rubric, and `summarize` has a rubric column and warns when a table mixes rubrics.

```
blind.py round X.svg facts/X.md OUTDIR --rubric purpose
blind.py panel X.png facts/X.md OUTDIR --rubric purpose
```

Lint rejects: labels over 3 words (title 6, class `lit` 6 tokens); `→`, `=`, or `:` before a space or the end; a multi-word label ending in `.`; font-size under 16 px. A `<tspan>` with x/y/dy starts a new label. Global caps are a density, the round-4 limits per screen of area: at most 30 labels and 80 words per 1920×1200 px of the SVG's width × height (never below 30 and 80); `lint` prints the size and both caps.

## How readers see a figure (view)

`read`, `round` and `panel` take `--view {tiles,single,frames}`; **`tiles` is the default** since 2026-12-05. Every result before that was read `single` (the whole PNG as one image; files without `meta.view`), so use `--view single` to reproduce or extend those.

`tiles`, like an eye reading in small chunks left to right: the reader gets an **overview** (the whole figure, fitted to its model's image limit), then **close-ups** at full resolution in reading order (rows top to bottom, each row left to right). Chunks are eye-sized, at most 1200×750 px, sized to divide the figure evenly with exactly 96 px shared between neighbours (v4's 1920×1200 gives a 2×2 grid of 1008×648; v5's 9312×4308 a 7×9 grid of 1120×698). The prompt says only that the first image is the whole figure and the others are close-ups of it in reading order. `round` renders the SVG at its natural size (headless Chrome, window = the SVG's width × height). `meta.view` of every answers/score file records the mode, tier, figure, overview and chunk sizes, grid, tile count, chunk boxes and visual tokens; `panel.json` records `view`. A re-run `panel` refuses existing files read with another view.

Image limits, from the vision docs (read 2026-12-05), never guessed: Claude 4.7 and later (Opus 5.5, Sonnet 5.5, Sonnet 5) are high-resolution, 2,576 px long edge and 4,784 visual tokens; other models (Haiku 4.5, Opus/Sonnet 4.6 and older) are standard, 1,568 px and 1,568 visual tokens; visual tokens = ⌈w/28⌉ × ⌈h/28⌉; a larger image is downscaled to fit. Per request: 600 images (100 on 200k-context models such as Haiku 4.5), 10 MB per image, 128 MB in all; above 20 images a stricter per-image size limit applies, so with more than 20 images every image is kept ≤ 2000 px. A 1200×750 chunk is read natively by both tiers (1,161 visual tokens). If a figure needed more than 99 chunks, it would be scaled down until it fits (recorded as `tile_scale`).

Cost per Sonnet 5.5 read (input ≈ visual tokens + prompt): v4 single 5.4k tokens ≈ $0.034; v4 tiled ≈ 9k ≈ $0.05; v5 map tiled (63 chunks) ≈ 68k ≈ $0.16. Grading adds ≈ $0.085.

## Frames view (a walkthrough the figure declares)

`--view frames` (with `read`, `round`, `panel`; `read` and `panel` then take the SVG, not a PNG). The reader gets only the figure's own frames, in order, never the whole map; the prompt says only that the images are the frames of the figure, in order. `blind.py viewer X.svg OUTDIR` writes `OUTDIR/index.html` with the exact frame PNGs a reader receives (default reader's tier), stepped with the arrow keys after a first screen with the reader's instruction.

The SVG declares (Playwright and headless Chrome are required: `uv run --with anthropic --with pillow --with playwright`):
- `<metadata id="frames">` holding JSON: `{"extras": {"highlight": bool, "title": bool, "trace": bool}, "dim": 0.16, "faint": 0.14, "frames": [{"step": n, "title": "≤ 3 words", "rect": [x, y, w, h]}, ...]}`, frames in order, step ids growing with the order.
- `data-steps="3 5"` on any element: the steps that light it. `data-road="k"` on road legs: the step that travels it.

For each frame the harness sets the viewBox to its rect and adds CSS. With highlight, `[data-steps]` not naming the step are dimmed to `dim`. With trace, roads of later steps are faint. With title, a badge with the frame's position and title goes in the top-left corner. It renders the frame at the largest size inside the reader tier's native limits with long edge ≤ 1920: a 16:10 frame is 1920×1200 for Opus 5.5, Sonnet 5.5 and Sonnet 5, and 1372×857 for Haiku 4.5. `meta.view` records the tier, the frames (rect, output px, scale, title), the extras and the visual tokens. `round` saves the frames it sent as `rN.frames/NN.png`.

Lint, when the SVG has frames, is per frame, measured in Chrome at the standard (smallest) tier's output:
- the names-only rules as before for every label;
- per frame, at most 30 visible labels and 80 visible words, where visible means at least half inside the frame and effective opacity ≥ 0.5, so dimmed context doesn't count;
- every visible label renders at ≥ 16 px;
- the frame title has at most 3 words;
- no highlighted label or capture (`<text>`, `<image>` under `[data-steps~=n]`) is cut by the frame's edge.

The area-based global caps don't apply to a frames figure.

Cost of a Flask frames read (11 frames, ≈ 27k visual tokens): Sonnet 5.5 ≈ $0.085 per read, about $0.17 per round with grading.

`purpose` rubric, entry points (2026-12-06): the `endpoints` question and criterion name every kind of entry point, not only web routes: HTTP routes with method and path, command-line commands, editor commands or keymaps, hook or event handlers. The reader field is `way_in` (was `method_and_path`). Keys, criteria and the 0–24 scale are unchanged; Flask was not re-graded (see `v6/frames/GAPS.md`).
