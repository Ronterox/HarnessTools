# aigource — fact sheet

Checked 2026-12-04 against a scratch copy (built, tested, broken there). Paths are relative to `aigource/`. Marks: TRIED / PREDICTED (section 9), RECORDED / INFERRED (section 10), UNVERIFIED (not confirmed by running).

## 1. The great idea

aigource replays, like a film, what AI coding agents (Claude Code sessions) did to a code repository (which files they read, edited, created, deleted, prompt by prompt), then follows them live, and can say for every line of today's code which AI change and which prompt wrote it (`README.md:1-4`, `README.md:350-353`).

The codebase represents **the working history of AI agents on one repo**: agents ("actors"), prompts ("turns"), tool calls ("steps"), the folder tree, and line authorship ("AI blame").

Who uses it: a developer running Claude Code in a repo, watching or reviewing its work (`README.md:9`); and a program, the Neovim plugin `../aic/nvim/lua/aic/blame.lua:179`, which starts `aigource --serve` to colour lines by AI turn.

## 2. Run it

| Command (in `aigource/`) | What happened |
|---|---|
| `make` (run as `make -j8`) | exit 0, 53 s, `build/aigource` 2.2 MB. `vendor/` was already there, so no download |
| `./build/aigource --help` | usage on stderr, exit 0 |
| `make test` | exit 0, 70 s: 40 ok, 0 FAIL, 11 skipped (8 need `make asan`, 3 need `AIG_TEST_DISPLAY`: the GUI tests) |
| `make test-watch` | `ok watch`, 48 s (`README.md:503` says ~25 s) |
| `./build/aigource --dump --root /proj tests/fixtures/proj/s1.jsonl` | 46 lines of NDJSON events, exit 0 |
| `cd your-repo && /path/to/build/aigource` | the real use (`README.md:9`). **Not launched: UNVERIFIED** (no private X server on this machine; it would open a window on the desktop) |

Needs: Linux, an X11 display with OpenGL (`Makefile:7`), and Claude Code transcripts of that repo under `~/.claude/projects/<repo path with non-alphanumerics as ->/` (`src/ingest.c:202`, `:233`) or `.jsonl` paths as arguments. Optional: git, Neovim and its tree-sitter grammars, DejaVu fonts (`src/ui.c:24`). First build with no `vendor/` downloads raylib, yyjson, tree-sitter, d3 (`scripts/fetch-deps.sh:18-28`).

## 3. Interact with it

Every way in:

1. **Command line** (`src/main.c:17-85`, parsed `:261-297`): `-r` root, `-s` hours, `-a` all sessions, `-x` speed, `-l` live, `-w` watch, `-W` size, plus transcript paths. Exit codes 0 / 1 (not found) / 2 (bad usage).
2. **Window, three screens** (from README and code, not observed):
   - **Stage** (default): folder tree, agents moving to files, beams and rings per change, timeline at the bottom. Click an agent → its turn; click a step → its diff/output; click a file → its last change. Keys `space ←/→ Home +/- L H C F Esc Q` (`src/render.c:1594`).
   - **Structure** (`S`): the repo today as icicle / treemap / floating nodes, 10 heat modes, inspector with per-line blame, turn strip, search `/` (`src/sview.c:1859`).
   - **Context** (`X` on an agent): everything in that agent's context window at one API call, as floating windows (`src/cview.c:1348`).
3. **Dumps, no window**: `--dump` (events, NDJSON), `--structure-dump` (+ `--metrics FILE`), `--context-dump AGENT` (JSON) (`src/main.c:231`, `:111`, `:187`).
4. **Screenshot**: `--shot FILE` with test hooks `--seek --mouse --turn --step --file --structure… --context` (`src/render.h:12-23`).
5. **Socket**: `--serve` (headless) or `-a` (the window hosts it). Linux abstract unix socket `\0aigource/<16 hex of sha1(root)>`, NDJSON requests `blame`, `subscribe`, `saved`, `turn_lines`, `detail`, `focus`, `quit` (`src/serve.c:568-594`); pushes `changed`, `handover`.
6. **Editor**: outbound, clicking a code line opens it in the Neovim whose cwd is the root (`src/nvim.c:331`); inbound, the plugin's `focus` request switches the window to that file and turn (`src/render.c:306`).
7. **Environment / files**: `CLAUDE_CONFIG_DIR`, `AIG_DEBUG`, `AIG_NO_DEFS`, `AIG_NVIM_DIR`, `AIG_SOCK_NS`, `AIG_SERVE_IDLE`; word list `~/.config/aigource/keywords` (`src/ui.c:528`). `Ctrl+C` copies to the clipboard (`src/render.c:964`).

## 4. Entry to exit

One typical run (`aigource` in a repo, window mode):

1. Parse flags — `src/main.c:250` `main`, `:261-297`.
2. Resolve the root — `src/main.c:310`.
3. Make the event queue and the reader — `src/main.c:347-357` (`ingest_new`, `src/ingest.c:458`).
4. Read all history before the first frame — `src/main.c:370` → `ingest_poll` `src/ingest.c:471` → `find_projdirs` `:233`, `read_tail` `:326` → `tr_feed` `src/transcript.c:765` → `evq_push` `src/event.c:74`.
5. No sessions → exit 1 (`src/main.c:371`); else start the reader thread (`src/main.c:375`, `src/ingest.c:497`).
6. Open the window, build the scene — `viz_run` `src/render.c:1731`, `InitWindow` `:1734`.
7. Frame loop (`src/render.c:1768`): drain events `:256`, advance the clock `:1707`, apply to the scene `src/model.c:284`, layout `:445`, draw `src/render.c:1826-1842`.
8. `S` / `X` swap the screen; the stage keeps playing undrawn (`src/render.c:1775-1797`).
9. `Q`, `Esc` or window close → free, `CloseWindow` (`src/render.c:1847-1862`), stop the reader (`src/main.c:380`), return 0.

Other paths, one line each:
- `--dump`: steps 1-4, print, exit (`src/main.c:358`).
- `--structure-dump`: steps 1-4, one analysis build, print JSON (`src/main.c:359`).
- `--context-dump`: steps 1-2, load one agent's transcript, print (`src/main.c:316`).
- `--serve`: bind the socket **before** reading anything, then loop on clients (`src/main.c:351`, `src/serve.c:855`).
- `-a`: window mode plus the socket, taken over after the first build (`src/render.c:1742`, `:318`).
- `--watch`: window or dump mode plus inotify (`src/ingest.c:463`).
- `--shot`: window mode, save PNG after N frames, exit (`src/render.c:1845`).

In parallel:

| What | Started at | Rejoins the line at |
|---|---|---|
| Reader thread, polls transcripts every 100 ms | `src/ingest.c:497` | mutex queue, drained each frame `src/render.c:258` |
| Analysis build worker (one at a time) | `src/engine.c:71` | `eng_swap` at a frame's start `src/engine.c:140`, `src/render.c:324` |
| Per-file workers inside a build | `src/analysis.c:1726` | joined inside the build |
| `git` child processes (10 s timeout) | `src/analysis.c:583`; `--watch`: `src/watch.c:107`, `:177` | read back over a pipe |
| Content-search worker | `src/ssearch.c:577` | results polled by the structure screen |
| Context load/reload worker | `src/cview.c:170` | swapped in at a frame's start (`src/cview.c:292`) |
| Neovim RPC worker | `src/nvim.c:496` | a hint drawn by `src/render.c:1529` |
| `--serve`: history-load thread | `src/serve.c:877` | joined in the serve loop |

## 5. Components

| Component | Lines | Why it exists | Why that name | Why it lives there | Without it |
|---|---|---|---|---|---|
| `src/main.c`, `event.[ch]`, `util.[ch]` | 989 | flags, mode switch; the `Event` record everything shares | plain C names | `event.h` is the one contract between reading and showing | nothing starts |
| `src/transcript.c`, `ingest.c`, `watch.c`, `cmdguess.c` | 3,123 | find sessions, tail JSONL, turn records into events; inotify; guess files from a shell command | "ingest" = take in; "cmdguess" = guess from a command | every transcript-format assumption is meant to be in `transcript.c` (`README.md:425-427`) | no data at all |
| `src/model.c`, `timeline.c`, `turns.c` | 988 | the stage's scene, the time-ordered history, per-turn stats | `model.c` holds struct `Scene` | pure state, no drawing | no stage, no seeking |
| `src/render.c` | 1,893 | main loop, stage drawing, input | exports `viz_run` | owns the window | no window |
| `src/ui.c`, `syntax.c` | 2,296 | fonts, text, code colouring; tree-sitter loading; function finding | — | shared by all three screens | no text; no functions |
| `src/analysis.c`, `metrics.c`, `engine.c` | 3,996 | replay every change for line blame; derive heat numbers; keep one analysis warm on a worker | "engine" = analysis without a window (commit `d6fc6f7`) | no raylib, so `--serve` can use it | no structure screen, no blame |
| `src/sview.c`, `sinsp.c`, `slayout.c`, `ssearch.c` | 5,093 | structure screen: views, inspector, geometry, search | `s…` = structure | layout and search are raylib-free for headless tests | `S` does nothing |
| `src/context.c`, `pyjson.c` | 5,281 | rebuild an agent's exact context per API call; Python's `json.dumps` byte for byte | "pyjson" (`src/pyjson.h:10`) | a second, separate transcript reader (`src/context.c:519`) | `X` and `--context-dump` gone |
| `src/cview.c`, `cwin.c`, `clay.c` | 2,992 | context screen: screen, windows, drawing-free rules | `c…` = context | `clay.c` is raylib-free for tests | `X` does nothing |
| `src/serve.c` | 976 | blame server over a socket | — | one file = the wire protocol | Neovim AI blame gone |
| `src/nvim.c` | 564 | find the right Neovim, msgpack-RPC | — | "nothing here draws" (`src/nvim.h:11`) | clicking code does nothing |
| `tests/` (7,676) and `draft/` (4,351) | 12,027 | fixtures and unit tests; the Python/HTML prototype kept as test oracle (`draft/README.md`) | "draft" = the design draft | not shipped | app runs; correctness unchecked |

## 6. Inside and outside

Own code: all of `src/` (28,191 lines of C), `tests/`, `draft/`, `docs/`. Delegated:

| Outside | Hand-off | Trusted to |
|---|---|---|
| raylib 5.5 (prebuilt static lib in `vendor/`) | `src/render.c:1734`, all `Draw*`, `:1727`, `:964` | window, input, GL drawing, fonts, PNG, clipboard |
| X11 + OpenGL (system) | `Makefile:7` | exist; **not checked** (section 9) |
| yyjson 0.10.0 (vendored source) | `src/transcript.c:733`, `src/context.c:519` | parse each JSON line |
| tree-sitter 0.25.10 runtime (vendored) + **Neovim's installed grammars and queries** | `dlopen` `src/syntax.c:319`; folders `:291-307` | parse code; ABI checked `:324` |
| git | `src/analysis.c:560-583`; `src/watch.c:107`, `:177` | list files, ignore rules, old file versions |
| Claude Code transcripts (internal, undocumented format) | `src/ingest.c:233`, `src/transcript.c:765`, `src/context.c:4515` | keep field names such as `bashEditDiff`, `structuredPatch`, `originalFile` (`src/transcript.c:597`, `:632`, `:638`) |
| Filesystem, `/proc`, inotify | repo files; `src/nvim.c:56`, `:72`, `:105`; `src/watch.c:267` | today's file text; which nvim works where |
| Neovim | `src/nvim.c:316`, `:331` | listen on `$XDG_RUNTIME_DIR/nvim.<pid>.0`, run `nvim_exec_lua` |
| Network | none at run time (no inet code in `src/`); only `scripts/fetch-deps.sh` at build | — |

## 7. Interfaces and business logic

Agreed between parts:
- `Event` + `EvQueue` (`src/event.h:49`, `:111`): the only thing readers hand to viewers.
- `AnSnapshot` (`src/analysis.h:117`) → `StMetrics` (`src/metrics.h:131`): immutable, swapped whole. `EngPart` derive/drop (`src/engine.h:22`). `CtxAgent` (`src/context.h:156`).
- Details are **re-read from the transcript on click** by (file, byte offset, tool id), not kept in memory (`src/transcript.h:51`).
- Reads: Claude JSONL, repo files, grammars, the keywords file. Writes: NDJSON/JSON on stdout, `--metrics FILE`, `--shot` PNG.
- Wire: NDJSON on the unix socket (`README.md:370-388`); msgpack-RPC to Neovim.
- Turn key `"<prompt time µs>\x1f<first line>"` (`src/analysis.c:968`) names a turn across builds; its colour is FNV-1a of the key mod 8 (`src/metrics.c:980`).

Business rules (the rest is plumbing: JSON, sockets, layout, drawing):
1. **Whose change is it.** Edit/Write results and `bashEditDiff` are the agent's; a failed command's files are guessed from its text (`src/cmdguess.c:536`); with `--watch`, a change no transcript accounts for is "you" (`src/ingest.c:372`).
2. **What a turn is.** A typed or pasted prompt until the next one in that session; subagents belong to the parent's turn; only turns that changed a file exist (`src/analysis.c:1013`, `docs/STRUCTURE.md:206-218`).
3. **AI blame.** Replay every change on the file as it was then, so each line of today's file carries the change that wrote it (`src/analysis.c:1448`).
4. **How big a change is.** Lines ÷ max(file before, average file): under 0.15 minor, up to 1 notable, above major (`src/model.c:198`, `src/model.h:65-66`).
5. **Friction flags.** A change is untested/failing by the last test or build command after it (`src/cmdguess.h:38`); a turn is a "fix" or "corrected" by words in the prompt (`src/analysis.c:717-723`).

## 8. State

| State | Lives in | Written by | Read by | Survives exit |
|---|---|---|---|---|
| Transcripts | `~/.claude/projects/<slug>/*.jsonl` | Claude Code | reader thread, detail clicks, context loads | yes (not ours) |
| Repo files, `.git` | disk | you, agents | analysis, watcher | yes (not ours) |
| Event queue | memory, mutex (`src/event.h:111`) | reader thread | frame loop | no |
| History: every event, time-sorted | memory (`src/timeline.h:9`) | `src/render.c:284` | seek, turn window | no |
| Scene (tree, actors, effects) | memory (`src/model.h:81`) | `model_apply` | drawing; rebuilt on a backward seek (`src/render.c:205`) | no |
| Tail offsets, dedupe keys | memory (`src/ingest.c:30-71`) | reader thread | itself | no |
| Analysis + caches (git answers, functions) | memory | build worker | next build | no |
| Snapshot + metrics | memory, immutable | build worker | structure screen, server | no |
| Agent context | memory | context worker | context screen | no |
| Socket name, clients | kernel abstract namespace (`src/serve.c:680`) | server | editors | no: gone with the process, no file |
| Camera, open windows, speed, selection | memory (`Viz`, `src/render.c:94`) | input | drawing | no |

aigource writes nothing of its own to disk (only `src/main.c:112`, `--shot`, stdout). Everything is recomputed from transcripts + repo + git at each start. `--watch` "you" changes are never recorded (`src/watch.h:6`).

## 9. How to break it

1. **TRIED — rename one transcript field** (`bashEditDiff` → `bashEditDiffX`, as a Claude Code update might): 51 events → 45; every command-made create/edit/delete vanished. Exit 0, no warning. Reads and Edit/Write events stayed.
2. **TRIED — no display** (`DISPLAY` unset, `--shot`): one GLFW warning on stdout, then **segfault (exit 139)**. The window is never checked after `src/render.c:1734`. `--dump`, `--serve` unaffected.
3. **TRIED — corrupt input**: a garbage line plus a half-written last line gave output identical to the clean file; 200 KB of random bytes gave 0 events, exit 0; a transcript path that does not exist gave exit 0 and silence.
4. **TRIED — git not on PATH** (`--structure-dump`, scratch git repo): exit 0; tree shrank from 5 files to 3 (only files the history touched); blame of those unchanged (6 lines).
5. **TRIED — no Neovim grammars** (`HOME`, `XDG_DATA_HOME` pointed at an empty folder): exit 0; 4 function nodes → 0, "changed unread" count 5 → 0; files, turns and line blame stayed.
6. **TRIED — no sessions for the root**: window mode says `no Claude sessions found for /proj`, exit 1, before any window. `--serve` in the same case stays up and answers every line unknown (covered by `tests/serve.py`, passed).
7. **TRIED — two servers, one root**: the second prints `a server for … is already up`, exits 0. `quit` → client gets `{"event":"handover"}`, server exits 0. No client → exit after `AIG_SERVE_IDLE` (3.1 s with 3). First request answered `building` 12 ms after launch.
8. **TRIED — the same transcript twice under another name**: file events counted once (8 edits stayed 8); the 7 prompts reappeared as `turn_copy`.
9. **PREDICTED — delete `vendor/` offline**: `make` fails in `scripts/fetch-deps.sh` (curl); with network it re-downloads, sha256-checked.
10. **PREDICTED — close an `-a` window**: the socket vanishes with nothing sent; editors see EOF and start a headless server, a cold replay (`src/render.c:1856`, `README.md:412-414`).

## 10. Names

| Pattern | Reason | Mark |
|---|---|---|
| `aigource` = AI + gource; prefix `AIG_` on env vars and header guards | "gource for coding agents" (`README.md:1`, commit `d9de73b`) | RECORDED |
| stage, actor | theatre words for the animated screen and each session/subagent (`README.md:13`, `:30`); never explained | INFERRED |
| turn / step / detail | prompt / tool call / a step in full (`README.md:43-55`) | RECORDED |
| "AI blame", `blame` | git-blame, but per AI change and turn (`README.md:350-353`) | RECORDED |
| files `s*.c` = structure screen, `c*.c` = context screen | each header says its screen (`src/sview.h:10`, `src/cview.h:8`); the letter rule itself is unwritten | INFERRED |
| function prefix = module: `tr_ ev_ an_ st_ sv_ ss_ lay_ ctx_ cv_ cl_ syn_ nv_ srv_ eng_ pyj_ ts_` | one prefix per file | INFERRED |
| `draft/` | the Python/HTML prototype, kept as test oracle (`draft/README.md`) | RECORDED |
| `*_parity.*` tests | app output compared with the draft (`README.md:457-469`) | RECORDED |
| `--X-dump` = JSON out; `--structure-*`, `--context-*` = per screen; most others are `--shot` test hooks | `src/render.h:12-23` | RECORDED |
| `Engine` | "one repo's analysis kept warm" (`src/engine.h:9`) | RECORDED |
| slot, cid, rev, turn key, host, handover | the serve protocol's words (`README.md:370-376`, `:397`) | RECORDED |
| M1, M2, M3 | milestones (`src/event.h:7-8`, `README.md:511`) | INFERRED |

Opaque or misleading:
- `clay.c` is "context layout rules", not the well-known Clay UI library (INFERRED); yet the window layout function `lay_wins` lives in `slayout.c:469`.
- `model.c` defines `Scene` with `model_*` functions; `render.h` exports `viz_run` / `VizOpts`.
- UI says "comments"; code says `notes` (`tr_notes`, `NoteView`; `src/event.h:67`).
- `st_` (metrics), `ts_` (turn stats, also the name of every timestamp field), `ss_`, `sv_` differ by one letter.
- "blind" = changed without reading it first (`src/analysis.h:34`). `dvr` = pause-and-catch-up (`src/render.c:219`).
- `-w` is watch, `-W` is window size.
- `-a` means "all sessions" **and** "host the blame server" (`README.md:275-277`); `--help` mentions only the first (`src/main.c:23`).
- Stale comments: `src/event.h:8` "Consumer: model.c" (analysis, turns and the server consume events too); `README.md:425-427` "every assumption … lives in `src/transcript.c`" (`src/context.c` parses transcripts on its own).

## 11. Jump in

1. **Claude Code changed its transcript format** → `src/transcript.c:765` (`tr_feed`) for events; `src/context.c:519` for the context screen; regenerate fixtures with `tests/make_fixtures.py`.
2. **Add a number or heat mode to the structure screen** → the enum at `src/metrics.h:22`, computed in `src/metrics.c:278` (`st_build`), spec in `docs/STRUCTURE.md`; the draft oracle must agree (`tests/metrics_parity.js`).
3. **Add a request for editors** → `src/serve.c:568` (`handle`), document it in `README.md` "Serve", test in `tests/serve.py`; the client is `../aic/nvim/lua/aic/blame.lua`.
4. **Add a key, flag or stage behaviour** → flags `src/main.c:261-297`, keys `src/render.c:1594` (`handle_input`), per-frame order `src/render.c:1768`. The only written roadmap item is M3, dependency edges (`README.md:509-512`).
