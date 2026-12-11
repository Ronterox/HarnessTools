# v6 frames, Flask

One map (9312×4308, round 5's grammar), read only as a walkthrough of designed frames (`blind.py --view frames`): the reader never sees the whole map. Rubric `purpose`: purpose, users, run, entry-exit, reasons, endpoints, data, own/ext. FB = false beliefs. Words = visible words per frame (lint, at the smallest reader's output, without the frame title). All lint-clean. **Bold** = delivered.

| round | total | scores | FB | frames | words per frame | change |
|-|-|-|-|-|-|-|
| r1 | 23 | 33323333 | 0 | 12 | 24 5 6 8 17 19 4 9 12 9 5 1 | first walkthrough: run, start, server, who comes in, sign in, notes, share, script ×2, data, answer, errors; all extras on |
| r2 | 22 | 33323332 | 0 | 11 | 24 5 6 21 19 4 9 12 9 5 1 | **removed** frame "Who comes in" (faded, unreadable); actors moved into their journeys, link holder next to its note |
| r3 | 24 | 33333333 | 0 | 11 | same | titles as the user's story: "Sign up", "Write a note" |
| r4 | 22 | 33323332 | 0 | 11 | same | extra off: **trace** |
| r5 | 23 | 33323333 | 0 | 11 | 24 5 6 21 20 13 12 12 10 5 1 | extra off: **highlight** (no dimming) |
| r6 | 23 | 33323333 | 0 | 11 | same as r3 | extra off: **title** |
| r7 | 23 | 33323333 | 0 | 11 | same | **removed** 5 code crops repeating a station's name (load_logged_in_user, login_required, get_owned_note, token_required, query/execute); held |
| r8 | 24 | 33333333 | 0 | 11 | 24 5 6 21 19 9 4 4 9 12 1 | reorder: finish the browser journey (sign up, write, stored, answer back) before share, script, errors; **removed** the JSON exit's to_dict + duplicate JSON |
| r9 | 23 | 33323333 | 0 | 11 | same | **removed** create_app, init_app and errors code; errors' JSON-or-HTML rule got lost, so errors code came back |
| r10 | 23 | 33333332 | 0 | 11 | same | create_app and init_app code stay out; reader lists curl/jq as dependencies |
| **r11** | 24 | 33333333 | 0 | 11 | 24 5 6 21 19 9 4 4 9 12 1 | **removed** curl command lines from the API cards (JSON only) |

Extras: with all three on: 24, 24, 24 (r3, r8, r11). Each off: trace 22, highlight 23, title 23, and entry-to-exit fell to 2 every time. All three kept (GRAMMAR.md).

Removals that held: the "Who comes in" frame, 7 code crops (load_logged_in_user, login_required, get_owned_note, token_required, query/execute, create_app, init_app), the JSON exit's `to_dict` and duplicate JSON, and the curl command lines. Removal reverted: the errors.py code (it carries the "JSON for `/api/` or `Accept: application/json`" rule).

## Panel (delivered `flask.svg`, 3 readers × 2, no key)

| panel | view | total | Opus 5.5 | Sonnet 5 | Haiku 4.5 | FB | criteria (pur use run e2e rea end dat own) | $ |
|-|-|-|-|-|-|-|-|-|
| v4 (`v4/organism/panel-tiled`) | tiles 2×2 | 19.3 | 21.0 | 20.5 | 16.5 | 1.7 | 2.67 2.50 3.00 1.83 2.00 2.67 2.67 2.00 | 0.77 |
| v5 (`v5/map/panel-r1`) | tiles 7×9 | 21.5 | 23.0 | 23.0 | 18.5 | 1.2 | 2.83 2.67 3.00 2.00 2.67 2.67 3.00 2.67 | 1.61 |
| **v6 (`panel-r1`)** | 11 frames | **21.2** | 23.5 | 22.5 | 17.5 | 1.3 | 2.67 2.50 3.00 2.33 2.67 2.67 2.83 2.50 | 1.09 |

The walkthrough matches the grid of close-ups on the panel total (21.2 vs 21.5, within noise) with 11 images instead of 64, at two thirds of the cost. Entry-to-exit, the one criterion the walkthrough was meant to fix, rises from 2.00 to 2.33 (Opus 3, 2; Sonnet 2, 3). Haiku drops 1: it reads the standard tier's 1372×857 frames, where the captures' text is smaller. It again misses the script as a user type, and four of its false beliefs are status codes taken from neighbouring cards (POST /notes/new 201, browser delete 204, register 429). Opus and Sonnet have no false beliefs except one: Sonnet thinks hashlib/hmac sign the cookie.

API spend for v6: $2.98 (11 rounds $1.89, panel $1.09). No new captures: the v5 shots were reused, so no server or tmux was started.

## Files

- `flask.svg`: the map with its frames (`<metadata id="frames">`, `data-steps`, `data-road`); `flask/index.html` with the 11 frame PNGs exactly as Opus and Sonnet receive them (high tier; Haiku gets the same frames at 1372 px wide).
- `src/flask_v6.py` draws the map and declares the frames. `FRAMES_OFF=trace,title,highlight` and `FRAMES_DROP=…` reproduce the experiments. `src/photo_v6.py` makes the JSON-only crops, from the v5 captures (`../../v5/map/src/capture_v5.py`).
- `GRAMMAR.md`: the frame sequence as a reusable grammar.
- `rounds/flask/rN.frames/`: the frames each round's reader received.

# aic

The same frame grammar on aic: a Neovim plugin plus a Python CLI, two Claude sessions (worker in tmux, read-only compiler), a hook, and `.aic/` files as the interface. The map is a ring (the review loop), 6600×7440. Captures come from a throwaway project in the scratchpad (private tmux `-L aiv7`, HOME in the scratchpad, a fake `claude` first on PATH, a fake worker transcript; no model was called). See `src/capture_aic.py` and `src/aic_v6.py`; the gaps are in GAPS.md.

Floor: `blind.py baseline "aic" --rubric purpose` = **0/24** (every answer "cannot tell"; the first run used the old `full` rubric, also 0).

| round | total | scores | FB | frames | words per frame | change |
|-|-|-|-|-|-|-|
| r1 | 14 | 22222112 | 4 | 11 | 30 4 13 4 14 9 10 3 13 7 10 | Flask grammar as is: run, set up, worker, watch, doc, ask, steer, hold, files, at once, one file |
| r2 | 17 | 32222222 | 1 | 13 | 30 4 16 4 17 9 10 3 13 4 7 12 6 | **added** "Records" (real file contents) and "Ways in" (`aic -h`, `:nmap`, hook events); hook moved off the worker's road; marker, read-only, continue, no-install path |
| r3 | 17 | 22322222 | 1 | 14 | 30 4 2 16 4 18 12 13 3 13 4 7 12 6 | **added** "Its parts" (each file's first docstring line); watch start/stop marks; template front matter |
| r4 | 20 | 23223323 | 1 | 14 | 30 4 2 18 4 18 12 13 6 13 4 7 15 6 | literals `spec.md + trace.jsonl`, "shell no worker", "one-shot", "docs guard" |
| r5 | 19 | 22323322 | 4 | 14 | 30 4 2 13 18 4 18 12 6 13 4 7 15 6 | title = aic's own tagline; "Watch it" moved first; 3 of the 4 FBs came from new chips (`fs_event`, `/aic-prompts`) and a crop |
| **r6** | 18 | 32222322 | 0 | 14 | 30 4 2 12 18 4 18 9 6 13 4 7 15 6 | **removed** `fs_event`, `/aic-prompts`, `aic history` chips; diagnostics crop shows `items` |

Single rounds plateau at 17–20 (noise ±2). Removals that held: the misleading chips (r6, FBs 4 → 0). The Errors frame (aic has no error part) was never drawn.

## Panel (delivered `aic.svg` = r6, 3 readers × 2, no key)

| panel | total | Opus 5.5 | Sonnet 5 | Haiku 4.5 | FB | criteria (pur use run e2e rea end dat own) | $ |
|-|-|-|-|-|-|-|-|
| **aic (`panel-aic-r1`)** | **16.7** | 19.5 | 17.5 | 13.0 | 5.0 | 2.50 1.83 2.33 1.67 1.83 2.50 2.00 2.00 | 1.55 |
| Flask v6 (`panel-r1`) | 21.2 | 23.5 | 22.5 | 17.5 | 1.3 | 2.67 2.50 3.00 2.33 2.67 2.67 2.83 2.50 | 1.09 |

The strong readers get aic's idea (purpose 3), its ways in and most parts. They still misplace the hook, which they think writes the transcript, and conflate hold (a file the hook consumes) with continue (typed into tmux). Haiku reads the 1372-px frames poorly, and 21 of the 30 false beliefs are its: it invents modules and has `aic watch` running compiles. Entry-to-exit is the weakest criterion (1.67): the loop with parallel processes is harder to retell as an ordered run than Flask's request.

API spend for aic: $3.16 (baselines $0.20, 6 rounds $1.41, panel $1.55). With v6 Flask ($2.98) and the earlier work ($3.18), the whole task is at $9.32.

## aic, round 2: format for reading (`src/aic_v7.py`)

User feedback on round 1: right content, wrong format. Too much reading; "Watch it" and "Hold it" read right to left; "Steer it" was floating panels; "Files kept" was names without meaning. Changes:
- The map is now a storyboard: one 2400×1300 cell per frame, each read left to right. Every frame starts at its figure (the cause) and shows its results after it.
- Captures are cropped to the line that matters, each under a header of at most 3 words. Parts became "name, role" labels grouped by role. Files are grouped by the process that writes them, with a role each.
- Hold is one frame: hold file → PreToolUse hook → deny → turn ends, with continue → typed → resumes on a second row. The docs guard has its own frame.
- Ask tells the Opus story: question → compiler.py → ask session (opus, read-only) → answer float → chat.md.
- At once, One file and Ways in are kept as they were.

The captures were re-shot (the scratchpad had been wiped) from an export of the committed aic (`git archive HEAD`), which matches the fact sheet: 136 tests, 4 templates. The working tree holds another session's uncommitted additions. Capture scripts now live in the repo: `src/aic_capture/`.

| round | total | scores | FB | frames | change |
|-|-|-|-|-|-|
| r7 | 19 | 32322322 | 0 | 16 | storyboard; Watch it **(b)**, one frame: transcript → aic watch → trace.jsonl → history view |
| r8 | 20 | 32332322 | 2 | 17 | Watch it **(a)**, split: "Start watching" (:Aic → aic status → aic watch) + "Trace builds"; one FB from my "attach a worker" label |
| r9 | 19 | 32322322 | 2 | 16 | (b) again |
| r10 | 19 | 32322322 | 0 | 17 | (a) again, label fixed ("which worker") |
| **r11** | 18 | 32222322 | 2 | 16 | (b); fixes found by the r9 panel: session files shown under `sessions/<sid>/`, `aic init` makes `.aic/` and the hooks as two outputs, the tagline row "AI compiler: …" in `aic -h` |

Watch it: (a) 20, 19 vs (b) 19, 19. That's level within noise, and (b) is one frame fewer, so **(b) is kept**.

| panel | total | Opus 5.5 | Sonnet 5 | Haiku 4.5 | FB per read (O / S / H) | criteria (pur use run e2e rea end dat own) | $ |
|-|-|-|-|-|-|-|-|
| round 1 (`panel-aic-r1`, ring, 14 frames) | 16.7 | 19.5 | 17.5 | 13.0 | 5.0 (1.5 / 3.0 / 10.5) | 2.50 1.83 2.33 1.67 1.83 2.50 2.00 2.00 | 1.55 |
| round 2 on r9 (`panel-aic-r2-r9`) | 15.7 | 18.0 | 16.5 | 12.5 | 3.3 (1.0 / 2.5 / 6.5) | 2.00 1.83 1.83 1.83 1.83 2.50 2.00 1.83 | 1.72 |
| **round 2 on r11 (`panel-aic-r2`, delivered)** | **16.8** | 18.0 | 18.0 | 14.5 | 3.5 (2.0 / 2.5 / 6.0) | 2.33 2.33 2.00 1.67 2.00 2.67 2.00 1.83 | 1.72 |

The lighter format holds the score (16.7 → 16.8) and cuts the false beliefs by 30%, mostly Haiku's (21 → 12). The r9 panel caught three errors in the figure (file locations, hooks drawn as inside `.aic/`, the lost tagline); fixing them was worth about one point. Remaining FBs: `aic fix --doc` "never applied" (taken from aic's own help text) and hooks "recording" the trace.

API spend for this round: $4.79 (rounds r7–r11 $1.35, two panels $3.44). The second panel ran because the delivered version changed after the first.
