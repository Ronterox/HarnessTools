# aiblob: fact sheet

Checked on disk 2026-12-04; paths relative to `aiblob/`. **CORE** = committed (33 commits, last `5cdbbed`, 2026-11-10). **EXPERIMENT** = uncommitted work of 2026-11-22..28. TRIED = done in a throwaway copy; PREDICTED = read from code.

## 1. The great idea

aiblob turns the recording of an AI coding session into a moving map of the application the AI was editing: each blob is one thing the app does (an entry point plus the code only it reaches), lines are calls and shared data, and marks show what every edit changed, so you can see what the AI did to the app without reading the code.

- Real-world thing represented: AI sessions as a sequence of app states, one per edit ("step").
- Users: the developer supervising a coding agent ("You spot 'login is wrong' from the map", `PLAN.md:8-13`). Labels are written "for a non-programmer who watches an AI agent edit it" (`label.py:69`). It is a sandbox (`PLAN.md:3`).
- EXPERIMENT pages: reviewers in timed trials.

## 2. Run it

| What | Command (from `aiblob/`) | Result / needs |
|---|---|---|
| Build the map | `make timeline` (`Makefile:14`) = `timeline.py SESSION --no-timings -o web/timeline.json`, then `label.py web/timeline.json --cache demo/labels.json --server http://127.0.0.1:1` | TRIED, under 1 s: 18 steps, 32 blobs, 5 areas, edges main 40 / error 5 / data 40 / ref 17, unresolved calls 2/148, 40 label cache hits, no model. Needs the recorded transcript in `~/.claude/projects/…-aiblob-demo-app/` (present). |
| …with diffs | `make timeline DIFFS=web/timeline.diffs` | TRIED: writes `index.json.gz` + 18 `s/N.json.gz`. |
| Serve the page | `make serve` (`Makefile:25`) = `cd web && python3 -m http.server 8790`; open `/?step=18` | TRIED on 127.0.0.1:18790 with headless Chrome: booted, 32 blobs, diffs on, 0 errors. |
| Live mode | `make live NAME=x PROJECT="dir…" ROOT=…` then `make live-serve NAME=x LABELS=…` (port 8791); `make live-stop`, `make live-serve-stop` | TRIED with `--lag 2`, `--no-ask`, port 18791: "cold start, 18 steps committed"; every endpoint answered; `live.py export` was byte-identical to the batch build; `live.py verify` said equal. |
| Tests | `make test` (whole suite, 10+ min, starts Chrome; not run). Single file: `.venv/bin/python -m pytest tests/test_replay.py -q` | TRIED: `test_replay` 41 passed, `test_flask_golden` 5, `test_incremental` 6, `test_label` 30, `test_func_patch` 11, `test_heuristics` 21. `test_clusters.py::test_live_code_lists_every_local_module_the_build_imports` FAILS today (see 9.1). |
| Record a demo | `./record.sh` | Not run: needs the `claude` CLI, network, model `claude-opus-5-5`. |
| Label with the model | `./serve-llm.sh &` then `label.py web/timeline.json` | Not run: needs `llama-server`, `~/.cache/models/Qwen3.5-4B-Q4_K_M.gguf` (present), an NVIDIA GPU. Live on-demand start also needs `~/.cache/remcli-runtimes` (absent on this machine today; effect UNVERIFIED). |

The on-disk `web/timeline.json` equals a rebuild with `--review-prompts` (same data, key order differs); the committed one has no `turn_prompts`.

UNVERIFIED (GPU not started): everything that asks the model, and the live status chip. Not run: `make perf`, `specificity.py`, the two big maps (aigource, aiblob's own), the browser test files. Read, not run: `demo/fieldguide_live.py`, `demo/feature/*`, `study_server.py`'s endpoints, `branch-summary/cli.mjs` (their pages were opened).

## 3. Interact with it

**Command line (CORE)**

| Tool | Main flags | Gives back |
|---|---|---|
| `timeline.py INPUT…` | `--root`, `-o`, `--no-timings`, `--diffs DIR`, `--seed-git`, `--git-reconcile`, `--no-smart`, `--full`, `--v2`, `--sessions-out`, `--checkpoint STORE`; EXPERIMENT `--review-prompts` | `timeline.json` (+ diffs folder); a one-line summary on stderr |
| `replay.py INPUT…` | `--root`, `--seed-git`, `--git-reconcile` | one JSON line per step |
| `analyze.py DIR` | none | a printed list of the blobs of a source tree as it is now (TRIED on `demo/app`) |
| `label.py T` | `--cache`, `--server`, `--per-step`, `--relabel-at 0.2`, `--count`, `--report`, `--retry-failed`, `--hot/--cool` | labels written into `T` and the cache |
| `live.py run/export/verify/stop NAME` | `--lag 60`, `--idle 600`, `--settle 60`, `--poll 0.3`, `--fresh`, `--store` | a store in `live/NAME/` |
| `liveserve.py run/stop NAME` | `--port 8791`, `--labels`, `--no-ask`, `--llm-url`, `--quiet 20`, `--cap 120`, `--idle-stop 600` | the live page and API |
| `perf.py`, `specificity.py` | see docstrings | timing CSVs in `demo/perf/`; label-quality CSVs |

**The page** (`web/index.html`). URL: `?src=FILE`, `?step=N`, `?areas=1`, `?follow=1`, `?area=ID`, `?drill=BLOB`, `?live=1`; EXPERIMENT `?review=1&resource=…&symbol=…&fileHistory&path=…&search=…`, `?study=1`. Keys: Space play, ←/→ step, Home/End, click blob = drill down, click function = snippet, Esc/Backspace up, L legend, A areas, F follow, `/` find a function, g/G next/previous git step and s/S next/previous session (merged maps). In a drill-down with diffs: 1 Skins, 2 Twins, 7 this step, 8 since session start, 9 since you looked, M morph (`index.html:2953-2965`, `:3971-3993`). Buttons: Areas, Follow, Legend, Re-layout (live), Review (EXPERIMENT).

**Live server** (127.0.0.1 only; other Host names get 403, TRIED): `GET /` → 302 to `/index.html?live=1`; `GET /live/timeline.json`; `GET /live/events?epoch&from&lv` (server-sent events: `steps`, `tail`, `rebuild`, `labels`); `GET /live/status`; `GET /live/bodies?h=hash,…` (max 256); `POST /live/focus {"step": i}` → 204 (`liveserve.py:1069-1112`).

**Experiment pages (EXPERIMENT)**, all opened under the static server with 0 errors (TRIED): `/atlas/`, `/fieldguide/`, `/study.html`, `/edit-trial.html`, `/symbols.html`, `/server-branches.html`, `/create-todo-branch.html`. `study_server.py --port 8798 [--verbose]` adds `GET /atlas/edit-trial/clock`, `GET /atlas/edit-trial/setup/N`, `POST /atlas/edit-trial/save/N/I`, `POST /study/runs/UUID`. `demo/fieldguide_live.py --example | --case ID | --verify APP` serves `/fieldguide/_edits.json` and `POST /fieldguide/_replay`. `node branch-summary/cli.mjs in.js out.html`.

## 4. Entry to exit

One typical run, a recorded session becoming a map (CORE):

1. `make timeline` starts `timeline.py` (`Makefile:14`, `timeline.py:499`).
2. Find the transcripts: `replay.transcripts()` (`replay.py:197`); root = the session's own working folder (`timeline.py:38`).
3. Read every record and keep the file-writing tool calls: `OpReader.feed()` (`replay.py:339`).
4. Order them by time and apply each to one in-memory file tree, giving a full snapshot per step: `replay.steps()` (`replay.py:1161`), `Merger._apply()` (`replay.py:735`).
5. Parse each snapshot and build blobs and edges: `Analyzer.step()` (`timeline.py:201`) → `analyze()` (`analyze.py:698`), a `lang_*.py` per file type (`analyze.py:1665-1692`).
6. Fold small blobs, cut big ones, group into areas and clusters: `Zoner.apply()` (`areas.py:446`), `clusters.apply()` (`clusters.py:359`).
7. Compare with the previous step and keep only the change: `build_state()` (`timeline.py:77`), `Compactor.push()` (`timeline.py:374`); write `web/timeline.json` (`timeline.py:554`).
8. Put the cached names on the blobs: `label.py` `main()` (`label.py:674`), `apply_labels()` (`label.py:346`), file rewritten (`label.py:830`).
9. `make serve`; the browser fetches the file (`index.html:275`), rebuilds every step from the deltas (`:314`), lays out (`:628`) and draws each frame on a canvas (`boot` `:4408`, `frame` `:4351`, `drawMap` `:1534`).

Other paths:
- **Live (CORE):** `live.py run` polls the transcripts every 0.3 s and appends to `live/NAME/`; `liveserve.py` reads the store and pushes steps to the page over server-sent events.
- **Labelling with the model (CORE):** `label.py` or the live worker asks a local llama-server, one blob at a time; answers go to the cache.
- **Diffs (CORE):** `--diffs` stores texts by hash; the page computes the hunks (`index.html:2049`).
- **Review (EXPERIMENT):** the page imports `review.js` on demand (`index.html:4384`).
- **Study / Atlas edit trial (EXPERIMENT):** `study_server.py` serves `web/`, saves reviewer runs; `atlas_edits.py` applies a pinned edit in a temp git folder and probes it with Node.
- **Field guide (EXPERIMENT):** `demo/fieldguide.mjs` rebuilds `web/fieldguide/snapshot.js`; `demo/fieldguide_live.py` serves a throwaway checkout.
- **Branch summaries (EXPERIMENT):** `branch-summary/cli.mjs` (TypeScript compiler) → one HTML file.
- **Feature trial (EXPERIMENT):** `demo/feature/trial.py`, `worktree.py` (feeds a live map from a checkout).

In parallel or in the background:
- Batch build: one process, one thread.
- Live writer: its own process, a loop (`live.py:753-756`); hands off only through files in `live/NAME/`, written by atomic rename (`live.py:100`); stopped by SIGTERM to the pid in `live.pid`.
- Live server: a second process. Threads: one per HTTP request (`liveserve.py:1188`), a poll thread (`:1218`), a labelling thread (`:997`). It never writes the store's steps.
- Model: a `llama-server` child of the labelling thread (`livelabel.py:207`), killed with the server (`:149`); or one the user already runs, never stopped.
- Labels cache: shared by `label.py` and the live worker: lock, re-read, merge, rename (`label.py:501-524`).
- Page: `requestAnimationFrame` loop plus an `EventSource` (`index.html:4309`).

## 5. Components

| Component | Lines | Why it exists | Why that name | Why there | Without it |
|---|---:|---|---|---|---|
| `replay.py` | 1,234 | transcript(s) → one file tree per edit | it replays the session | one module shared by batch and live | no steps: nothing at all |
| `analyze.py` + `lang_c/go/js/sh.py` | 6,080 | file tree → blobs and edges | the static analyzer; `lang_X` = language X | Python rules in `analyze.py`, one file per other language | no map; a missing `lang_*` only turns that language into plain file blobs |
| `areas.py` + `clusters.py` | 1,081 | readable sizes: fold, cut, group into areas; clusters inside big blobs | the two zoom levels they add | post-pass, off with `--no-smart` | Areas button disabled, big blobs become one crowd |
| `timeline.py` | 568 | runs the steps, computes deltas, writes `timeline.json` | the file it writes | the batch entry point | no file for the page |
| `diffs.py` + `thumbs.py` | 672 | texts by hash for diffs inside blobs; image thumbnails | what they store | optional sidecar | page says "diffs unavailable", still drills down |
| `label.py` (+ `specificity.py`, `serve-llm.sh`) | 837 (+768) | human names from a local model, cached; the 20% rule | labels | optional last pass | blobs keep structural names |
| `live.py` | 766 | follows growing transcripts, keeps a store | live mode's writer | own process | static maps only |
| `liveserve.py` + `livelabel.py` | 1,773 | serves the store, labels new steps | live + serve / label | own process, read-only on the store | no live page |
| `web/index.html` | 4,486 | the map: layout, drawing, replay, drill-down, diffs, live | the page a static server opens | one file, no build step | nothing to look at |
| `tests/` + `perf.py` | ≈13,100 + 298 | 504 `def test_` in 33 files (6 files uncommitted), goldens, fake model, fake GPU, headless Chrome | — | — | no proof that incremental = full and live = batch |
| `demo/` + `Makefile`, `record.sh` | data | the recorded Flask demo, labels caches, timings | demo | — | no bundled example |
| EXPERIMENT: `web/atlas/`, `web/fieldguide/`, `web/review.*`, `web/study*`, `web/edit-trial*`, `web/symbols*`, `study_server.py`, `atlas_edits.py`, `resource_facts.py`, `branch-summary/`, `demo/feature/`, `demo/fieldguide*` | ≈8,800 | reviewer trials and other ways to explain an app | see 10 | untracked | the core runs, except `resource_facts.py`, which `analyze.py:17` now imports |

## 6. Inside and outside

| Delegated to | Hand-off | Trusted to |
|---|---|---|
| tree-sitter grammars (Python, JS, TS, C, Go, Bash) | `analyze.py:19-23`, `lang_js.py:14-24`, `lang_c.py:22-25`, `lang_go.py:24-25`, `lang_sh.py:29-30`; each optional (`analyze.py:1666-1685`) | parse source into trees; every rule on top is aiblob's |
| Claude Code transcript files (`~/.claude/projects/*/*.jsonl`, subagents, `~/.claude/sessions/*.json`) | `replay.py:197`, `:339`; `live.py:139` | keep their record shape (`tool_use`, `toolUseResult.originalFile`, `structuredPatch`, `bashEditDiff`), timestamps, at most ~60 s late writes |
| git | `replay.py:462-466`, `:549` (`merge-file`), `:614`; `thumbs.py:47`, `:63` | old file texts, commits, image bytes (only with `--seed-git`, `--git-reconcile`, `--diffs`) |
| local model server (llama-server, Qwen 4B) | `label.py:379`, `:405` (`/v1/chat/completions`), `livelabel.py:98`, `:207` | return emoji / title / summary / risk; aiblob rejects bad titles itself (`label.py:306`) |
| `nvidia-smi`, `/proc/meminfo` | `label.py:444`, `livelabel.py:137` | temperature and free memory |
| Pillow | `thumbs.py:28` (optional) | shrink images to 64 px |
| the browser | canvas, `fetch` (`index.html:278`), `EventSource` (`:4309`), `DecompressionStream` (`:2072`), `localStorage` (`:1064`) | draw, stream, unzip, remember two toggles |
| Python standard library | `http.server` (`liveserve.py:1034`, `Makefile:26`), `pickle` (`live.py:549`), `fcntl` (`label.py:513`) | serve, checkpoint, lock |
| filesystem | `live.py:100`, `label.py:523` | atomic rename |
| Node (CORE: only tests and `perf.py:151`) | `tests/browser.py`, `tests/cdp_driver.js` | drive Chrome, run the page's delta code |
| Node / TypeScript (EXPERIMENT) | `atlas_edits.py:43`, `branch-summary/analyze.mjs:1`, `demo/*.mjs` | run the fixture app `../test-webapp`, parse JS |

Own code: everything else, including layout, drawing, the page's diff algorithm (`index.html:1988-2066`) and the Louvain grouping (`clusters.py:109`).

## 7. Interfaces and business logic

- **`timeline.json`**, schema 6 (`timeline.py:252`, `SCHEMA.md`): `{root, session, schema, steps[]}`. Step 0 (and any step marked `full`) holds everything; later steps hold `blobs` changed, `removed_blobs`, `edges_add`, `edges_remove`, `order`, `areas`. Versions: v1 full steps; v2 additions; v3 deltas; v4 per-function patches; v5 merges, cuts, areas; v6 clusters, file formats, links. The page reads v3 to v6 and treats a file without `schema` as all-full (`index.html:282-289`). Python `timeline.expand()` and the page's `expander()` must agree; `tests/test_func_patch.py` runs the page's block in Node.
- **Diffs sidecar** `<timeline>.diffs/`: `index.json.gz {v, steps, fv, chunks}` + `s/<step>.json.gz {hash: text}`; hash = first 10 hex of sha1 (`diffs.py:41`), the same hash each function carries.
- **Labels cache** `demo/labels*.json`: `{content key: {emoji, title, summary, risk[, reused_from]}}`; key = the blob's sorted function hashes (`label.py:99-105`).
- **Live store** `live/NAME/`: `head.json`, `steps.ndjson` (append-only, byte-equal to a batch build), `provisional.json`, `status.json`, `checkpoint.pkl`, `live.pid`, `serve.pid`, `labelling.json`, `diffs/` (`live.py:10-31`).
- **Live endpoints**: section 3.
- **Per-language contract**: a class with `handles, modname, parse_module, is_test, link, entry, mains, route_of, snippet, extra_refs` (`analyze.py:1617-1662`); `analyze()` returns `{blobs, edges, modules, bodies}`.

Business rules (what makes this app this app):
1. **A blob** is an entry point (route, error handler, CLI main, test module) plus every function only it reaches; code reached from several entries is a `hub` per module; unreached code is an `orphan` (`analyze.py:11-13`, `:1100-1102`; `PLAN.md:19`).
2. **Lines**: main call, error-path call, shared data, file reference (`analyze.py:14-15`, `PLAN.md:23`).
3. **A step** is one file-changing tool call, replayed onto one tree; an Edit that does not fit is kept as `applied: false` (`replay.py:5-9`, `:24-25`).
4. **Readable sizes**: fold blobs under 20 lines, cut blobs of 500+ lines or 50+ functions, at most 12 areas, clusters for 12+ functions in 3+ call groups (`areas.py:57-61`, `clusters.py:54`).
5. **Stability over freshness**: a blob keeps its name until 20% of it changed (`label.py:173`); in live mode a step is final only once older than now − 60 s, and committed steps never change (`live.py:33-36`); blobs never move as steps arrive.

Plumbing: argument parsing, delta packing, HTTP, pid files, caches, locking, gzip.

## 8. State

| State | Where | Writer | Reader | Survives |
|---|---|---|---|---|
| Transcripts | `~/.claude/projects/…` (not ours) | Claude Code | `replay.py`, `live.py` | everything; the only true source |
| Map | `web/timeline*.json` | `timeline.py`, then `label.py` in place | page | reload yes; a rebuild overwrites it |
| Diff texts | `web/*.diffs/` (gitignored) | `timeline.py --diffs` | page | until rebuilt |
| Labels cache | `demo/labels*.json` (committed) + `.lock` | `label.py`, live worker | `label.py`, `liveserve.py` | rebuilds and restarts; it is the only place model output is kept |
| Label run logs | `demo/label-runs/*.jsonl` | `label.py --per-step`, live worker | `--retry-failed`, `--run-report` | yes |
| Live store | `live/NAME/` (gitignored; none exists on disk today) | `live.py` only | `liveserve.py`, `live.py export/verify` | writer restart (warm, from `checkpoint.pkl`); code change → rebuilt |
| First-labelled moment | `live/NAME/labelling.json` | `liveserve.py`, once | same | server restarts |
| Parse cache, memo, areas and cluster ids | process memory (`timeline.py:165-172`) | analyzer | analyzer | live: pickled without caches, re-warmed |
| Served steps, label layer | `liveserve.py` memory | poll thread | request threads | lost on server restart, rebuilt from the store |
| Page: step, drill-down, camera, layout | browser memory | page | page | lost on reload unless in the URL |
| Page: Areas on/off, Skins/Twins | `localStorage` `aiblob.areas`, `aiblob.diffLook` | page | page | reload yes |
| EXPERIMENT: reviewer runs | `localStorage` `aiblob.study.v1.*`, `aiblob.edit-trial.v1`, `aiblob.atlas.edit-flash.v1`; `.study-runs/*.json` with `--verbose` | trial pages, `study_server.py` | same | reload yes |

## 9. How to break it

1. **TRIED. Change `resource_facts.py` while a live store exists.** `analyze.py:17` imports it, but it is missing from `CODE` (`live.py:74-75`). Result: "warm start", the store built by the old code goes on; the same touch on `analyze.py` gives "cold start". A committed test guards this and fails today (`tests/test_clusters.py:384-403`). Confirmed.
2. **TRIED. Delete `resource_facts.py`.** `timeline.py`, `label.py` and `liveserve.py` die with `ModuleNotFoundError`; a checkout of only the committed files is fine.
3. **TRIED. Corrupt `demo/labels.json`, then `make timeline`.** No error: "0 cache hits", all 32 labels leave `timeline.json` and the cache file is rewritten as `{}`. The live server instead blanked its 48 labels and restored them when the file came back, without a restart.
4. **TRIED. Remove the `schema` field from `timeline.json`.** 0 errors, but the last step shows 1 blob and 0 edges instead of 32 and 102. `schema: 99` and an unknown blob `kind` still draw normally.
5. **TRIED. Wrong `--root` (or a moved checkout).** Edits outside the root are dropped: 0 steps, exit 0, a valid empty file; the page says "has no steps". Five tests fail in a copied folder for this.
6. **TRIED. Corrupt JSON as `?src=`.** The page says "no timeline.json or sample-timeline.json next to this page" (misleading).
7. **TRIED. Delete the `.diffs` folder.** Map and drill-down work; the bar says "diffs unavailable: no ….diffs/index.json.gz (404)".
8. **TRIED. Damage the live store.** `steps.ndjson` cut to 5 lines or a corrupt `provisional.json` (writer stopped): the server keeps serving its 18 steps from memory. A garbage `checkpoint.pkl`: a clean cold rebuild. Writer stopped: the server still serves (`writer_running: false`).
9. **TRIED. Bad input.** Broken and truncated transcript lines are skipped (18 steps still). An analyzer exception on steps 5 to 7 repeats the last good state. No TypeScript grammar: `.ts` files become text blobs.
10. **PREDICTED. No GPU, model or runtime in live mode.** The map never waits; the chip shows "down" or ⚠ and blobs keep structural names (`README.md:49-52`, `livelabel.py:171`).

## 10. Names

| Name | Reason | Source |
|---|---|---|
| aiblob | "see what the AI did to the application": AI + blob | INFERRED from `PLAN.md:1` |
| blob | the unit drawn: entry point + reachable code | RECORDED `PLAN.md:19` |
| hub, orphan | shared by several entries; reached by none ("dead code the AI left behind") | RECORDED `PLAN.md:49-51` |
| step, said, turn | one edit; what the AI said before it; which prompt | RECORDED `replay.py:5`, `SCHEMA.md` |
| `lang_*.py` | "C for analyze.py": one language each | RECORDED file docstrings |
| `live.py`, `liveserve.py`, `livelabel.py` | writer, server, labelling worker of live mode | RECORDED docstrings |
| committed / provisional | final steps / the faded tail not yet final | RECORDED `live.py:33` |
| areas | groups of blobs, one level above the map | RECORDED `index.html:202` |
| clusters | call communities inside one big blob | RECORDED `clusters.py:1` |
| spots → stains | a mark for rewritten or deleted code that stays | RECORDED `PLAN.md:80`, `index.html:476` |
| Skins / Twins | Skins: marks on the function's own rim; Twins: old version as a ghost beside the new | RECORDED `index.html:193-194` |
| hairs, bites | a hair per added line (thick = 5); a bite per block of removed lines | RECORDED `README.md:128` |
| satellites | folded small blobs drawn around their host | RECORDED `PLAN.md:222` |
| `timeline.json`, `sample-timeline.json` | the file the page replays; the fallback it tries next | RECORDED `PLAN.md:22`, `index.html:276` |
| atlas | a hand-authored "concept demo" of the fixture app | name INFERRED (`README.md:10`) |
| field guide | "Inside Todos": explore the fixture app, then a fictional change | name INFERRED (`README.md:8`) |
| study, edit-trial | timed reviewer trials | RECORDED `study_server.py:1`, `demo/edit_trial.py:1` |
| connection-pair | a two-step example about a database connection field | RECORDED `demo/connection_pair.py:1` |
| branch-summary | summaries of one JS file's functions and branches | RECORDED `../docs/aiblob-branch-summaries.md` |

Opaque or misleading for a newcomer:
- **bite** means two things: a notch for removed lines (diffs) and the notch a cut piece leaves in its parent (`README.md:160`).
- **`Zoner`** (`areas.py:433`) also does merges and cuts; **`Keeper`** (`label.py:173`) is the 20% rule.
- **`fv`** = a step's "file line" (which texts changed); **`kid`**, **`sq`**, **`sqa`**, **`lv`**, **`gen`**, **`epoch`** are unexplained short keys.
- Page code uses `cl*` for clusters, `DV` for the diff view, look `A`/`B` for Skins/Twins.
- **atlas** opens as "Project explorer"; **symbols**, **edit-trial** are about another project (ImageBreaker); **`resource_facts.py`** is about Flask context fields, not system resources.
- **`demo/`** and **`web/`** mix the committed example and map with experiment scripts and seven experiment pages.
- Three "serve"s: `serve-llm.sh` (model), `make serve` (page), `make live-serve` (live mode).

## 11. Jump in

1. **Add a language**: write `lang_X.py` with the ten hooks of `PyLang` (`analyze.py:1617`), register it at `analyze.py:1665-1685`, add it to `CODE` (`live.py:74`) and `requirements.txt`, add `tests/fixtures/X-mini` and a test file.
2. **Change what a blob is, or the size rules**: roots, hubs, orphans at `analyze.py:1100-1102`; thresholds at `areas.py:57-62` and `clusters.py:53-55`; then refresh `tests/golden/flask_final.json`.
3. **Show something new on the map**: add the field in `analyze.py:1118` and `timeline.py:98`, document it in `SCHEMA.md`, draw it in `drawMap` (`index.html:1534`) or `drawDrill` (`:1707`), explain it in `buildLegend` (`:4088`).
4. **Decide the experiments' fate**: either commit them and add `'resource_facts.py'` to `CODE` (`live.py:74`, which turns `tests/test_clusters.py:384` green), or drop them and revert `analyze.py:17`, `:271`, `:1121`. To change names instead: the prompt is `label.py:69`, the ask `label.py:394`, the model path `livelabel.py:56`.
