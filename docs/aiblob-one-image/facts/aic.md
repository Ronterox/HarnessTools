# Fact sheet: aic, the "AI compiler" (`aic/`)

Checked 2026-12-06 (Python 3.10.12, Neovim 0.12.0-dev). Paths are relative to `aic/`. TRIED = observed on a throwaway git project with `aic init`, a hand-written fake transcript and hook events piped into `bin/aic-hook`. No Claude model was called and no real worker was typed into. PREDICTED = read from code only. Every compile, ask, fix and real tmux delivery below is PREDICTED.

## 1. The great idea

Review a coding Claude **while it works**, from Neovim, without stopping it. A second, read-only Claude (the **compiler**) checks the human's own notes and pseudocode (the **docs**) against what the working Claude (the **worker**) really did, and answers questions about it. The human steers the worker by typing into its terminal (**submit**) or pausing it at its next tool call (**hold**). "Compiler" means a compiler of ideas: it reports diagnostics on the human's spec the way a compiler reports errors on code (`DESIGN.md:7-10`, `compiler.py:23-36`).

The code represents a **reviewer's desk beside a working AI**. Its pieces are: a live **trace** of everything the worker did (`trace.jsonl`), the human's **docs** (`.aic/docs/*.md`), **diagnostics** from the compiler (`diagnostics.<doc>.json`), a **chat** with the compiler (`chat.md`), a **gate** in the worker's hooks that can hold it or refuse edits to the docs (`hook.py`), and a **delivery** path that types the human's words into the worker's tmux pane (`worker.py:207`).

A second, standalone mode: `aic compile FILE` reviews any one file and answers in rustc's format. `aic fix FILE` applies the suggestions through git's own hunk picker. This needs no worker, no Neovim and no docs (`sources.py:1-16`).

Who uses it, by design:
- (a) a developer in Neovim who runs a Claude Code worker in tmux;
- (b) the same developer at a shell (`aic compile FILE`, `aic fix FILE`);
- (c) the worker itself, only indirectly: its hooks call `aic-hook`, and the optional `/aic-prompts` skill runs `aic history` (`skills/aic-prompts/SKILL.md`).

In practice it is used on its own repo: `HarnessTools/.aic/` holds 15 session dirs and one doc (`aic.md`), and `.claude/settings.local.json` has 8 `aic-hook` entries.

## 2. Run it

No install: Python 3.8+ standard library only (README:10). It needs `claude`, `tmux` and Neovim 0.10+ on the machine.

```
cd your-project
/path/to/aic/bin/aic init                 # .aic/ + hooks in .claude/settings.local.json
# worker: in a tmux pane, `claude` in the same dir (restart it if it was running)
# Neovim (lazy.nvim): { dir = '/path/to/aic/nvim', config = function() require('aic').setup({}) end }
:Aic                                      # starts `aic watch`, shows the history
aic compile src/x.py                      # standalone, any file
```

Tests (README:165-168):
```
python3 -m unittest discover -s aic/tests                          # from HarnessTools/
cd aic/nvim && nvim --headless -u NONE -l tests/smoke.lua
cd aic/nvim && nvim --headless -u NONE -l tests/blame.lua           # fake aigource
cd aic/nvim && nvim --headless -u NONE -l tests/blame_e2e.lua       # real aigource
```

What happened:
- Python tests: `Ran 136 tests in 5.9s, OK` (TRIED). All model calls are faked: `run_claude`/`_run_claude`/`_compile_once` are patched, or a fake `claude` shell script is put first on `PATH`. tmux is faked by patching `_tmux`/`verify_pane`/`_check_screen`.
- `smoke.lua`: 462 `ok`, `0 failure(s)` (TRIED). It runs a fake `aic` executable.
- `blame.lua`: 71 `ok`, `0 failure(s)` (TRIED). It runs `tests/fake_aigource.py`.
- `blame_e2e.lua`: not run.
- `aic init` (TRIED) made `.aic/.gitignore` (`*`), `.aic/sessions/` and `.aic/workers/`. It added 8 hook events to `.claude/settings.local.json`, each running `<aic>/bin/aic-hook` with a 10-second timeout. The three tool events get `matcher: "*"` (`worker.py:30-61`). An existing settings file is first copied to `settings.local.json.aic-backup`.
- `aic init` puts `.aic/` at an existing `.aic` root above, else at the cwd, never at the git root: "the worker's cwd is what Claude Code keys sessions by" (`paths.py:26-29`).
- Any command except `init`, `hook` and `compile/fix FILE` fails outside a project: `no .aic/ here or above; run aic init` (`cli.py:13-17`).
- Settings (environment): `AIC_COMPILE_MODEL` (default `sonnet`), `AIC_ASK_MODEL` (default `opus`), `AIC_FIX_MODEL` (default = the compile model), `XDG_CONFIG_HOME`, `XDG_STATE_HOME` (`compiler.py:19-20`, `fixes.py:14`, `sources.py:87`). Neovim options are in `nvim/lua/aic/config.lua:7-29`: `bin`, `aigource`, `blame_max_lines`, `prefix` (`<leader>z`), `keymaps`, `winbar`, `history_turns`, `new_doc_compile`, `debounce` (150 ms), `poll_interval` (500 ms).

## 3. Interact with it

There are four doors. aic has no HTTP server and no network listener of its own.

**3a. CLI** (`bin/aic` → `aic/cli.py:28`). One-shot commands, run with the cwd anywhere inside the project. Errors exit 1 with `aic: <message>` on stderr (`cli.py:239-241`).

| Command | Who runs it | What it does |
|---|---|---|
| `init` | human | create `.aic/`, install hooks |
| `sessions [--json]` | Neovim (`:AicAttach`) | worker sessions: hook-registered ones plus transcripts on disk |
| `attach SID` / `attach --auto` | Neovim | pin (`.aic/current`) / unpin the worker (TRIED) |
| `status --json` | Neovim, at activation | `{root, session_id, dir, worker, pinned, hold, compiling, watching}` (TRIED) |
| `watch` | Neovim (background job) | long-running trace builder, below |
| `docs [--json]` | Neovim | list docs, newest first, with marker settings (TRIED) |
| `compile [--doc D] [--print]` | Neovim on `:w` of a marked doc | doc vs worker activity → compiler → `diagnostics.D.json`; busy: queued |
| `compile FILE [-v] [--reset] [--focus T] [--color] [--print]` | human at a shell | rustc-style review of one file; exit 1 on errors |
| `ask [--doc D] [--context-file F] [--whatif] [--template T] [--print] Q` | Neovim (questions view, ask float) | the ask session answers; appended to `chat.md` |
| `fix [--doc D] [--from N --to M] [--content-file F] [--json]` | Neovim `:AicFix` | the compile session proposes doc edits as data, `fixes.D.json` |
| `fix FILE [--all] [--warnings [-v]]` | human at a shell | applies suggestions through `git restore -p` |
| `prompts [--compiler] [--json]` | Neovim pickers | list submit / compiler templates (TRIED) |
| `render --prompt P [--doc D] [--from --to] [--input] [--json]` | Neovim, before the preview | `{header, body, receipt}` (TRIED) |
| `submit --rendered F [--now]` | Neovim on `:w` in the preview | type the header and paste the body into the worker |
| `submit [--doc] [--prompt P] [--from --to] [--input] [--now]` | human | same, built-in templates only, no preview |
| `hold` / `continue [MSG]` | Neovim `<prefix>h` / `<prefix>c` | arm a hold / release it and type into the worker |
| `usage [--json]` | Neovim winbars, `:AicUsage` | context and cost per session, plus account quota (TRIED) |
| `compact compile\|ask\|worker [--reset]` | Neovim `:AicUsage` keys | summarize-and-restart a compiler session; `worker` types `/compact` |
| `anchor [--json] TEXT` | Neovim `gd` on `@diff`/`@log`/`@turn` | resolve `@anchors` (TRIED) |
| `skill` | Neovim `:AicSkill` | copy `skills/aic-prompts/SKILL.md` to `.claude/skills/aic-prompts/` (TRIED) |
| `history [--json]` | the worker, via `/aic-prompts` | the human's past prompts to workers, then their compiler questions |
| `hook` | Claude Code (`init` installs the lighter `bin/aic-hook`) | the gate, below |

`--print` on compile, ask and fix prints the prompt and the model and calls nothing (TRIED: `(model sonnet)` for compile, `(model opus)` for ask).

**3b. Neovim** (`nvim/plugin/aic.lua` defines the commands and `<Plug>` maps; `init.lua:129-157` maps them under `<leader>z`). Every view is a buffer in the current window. aic never opens a tab or a split. Floats are used only for answers, usage, blame and fixes.

| Key | Command | Effect |
|---|---|---|
| `<prefix>z` | `:AicToggle` | aic view ↔ last code buffer |
| `<prefix>t` / `q` | `:AicHistory` / `:AicQuestions` | trace view `aic://trace` / chat view `aic://questions` |
| `<prefix>d` / `D` | `:AicDocs` / `:AicDocNew` | pick or make a doc (`.aic/docs/<name>.md`) |
| `<prefix>s` / `S` (n, x) | `:AicSubmit` / `:AicSubmitNow` | template picker → preview `aic://preview` → `:w` sends (`S` adds `--now`) |
| `<prefix>p` | `:AicPrompts` | edit or make a prompt or compiler template |
| `<prefix>h` / `c` | `:AicHold` / `:AicContinue` | hold / release the worker |
| `<prefix>?` / `A` / `w` / `l` | `:AicAsk` / `:AicAskTemplate` / `:AicWhatIf` / `:AicLastAnswer` | ask at cursor (float), pick an ask style, what-if, reopen the last answer |
| `<prefix>e` / `f` | `:AicDiagnostics` / `:AicFix` | last compile into the quickfix list / pick the compiler's doc fixes |
| `<prefix>u` / `U` | `:AicNextUnseen` / `:AicUsage` | next unseen trace node / usage float |
| `<prefix>a` | `:AicAttach` | pick the worker session |
| `<prefix>b` `o` `r` `]` `[` | `:AicBlame` … | AI blame (via aigource): float, show in aigource, quickfix of the turn, next/previous AI run |
| `<prefix>g` | `(aic-follow)` | follow the `@anchor` under the cursor |

Buffer-local keys:
- **Trace view** (`trace.lua:896-918`): `<CR>` shows or hides details or jumps to code; `gf` jumps; `gs` opens a subagent's view; `]u`/`[u`; `m`/`M` toggle seen; `a` ask; `W` what-if; `R` reload.
- **Questions view**: `<CR>` sends the text under `## You` with `aic ask` (`chat.lua:106,144`).
- **Ask float**: `S` appends the answer's code block to the doc and opens a submit preview; `Y` yanks it; `P` (ask) / `F` (what-if) append the answer to the doc (`ask.lua:144-155,245,265`).
- **Fix float**: `<Space>`/`x` pick, `<Tab>` diff, `a` pick all, `<CR>` apply in one undo step (`fix.lua:348-362`).
- **Usage float**: `c`/`C` compact compile/ask, `r`/`R` reset, `w` compact the worker (`usage.lua:445-451`).
- **Docs**: `gd` follows anchors, `<C-x><C-o>` completes them.
- **Code buffers**: `]w`/`[w` jump between AI runs.

Autocmds (`init.lua:78-127`):
- `BufReadPost` snapshots project files and activates aic passively (`aic status --json` only, no watcher).
- `BufWritePre` + `BufWritePost` append the human's code saves to `human.jsonl`.
- A doc's own `BufWritePost` runs `aic compile --doc` when its first line is `<!-- aic: compile -->` (`doc.lua:427-433`).
- `VimLeavePre` stops the watchers.

**3c. Hook events** (`worker.py:18`, handled by `hook.py:299`). The 8 installed events are SessionStart, UserPromptSubmit, PreToolUse, PostToolUse, PostToolUseFailure, Stop, Notification and SessionEnd. Every event updates `.aic/workers/<sid>.json`.
- **Worker state.** SessionStart/Stop set `idle`; UserPromptSubmit and the tool events set `busy`; SessionEnd sets `ended` and clears the pane; a Notification that mentions "permission" sets `asking`.
- **Where the worker is.** On SessionStart, on UserPromptSubmit, or when no pid is known yet, the hook records `$TMUX_PANE`, the socket from `$TMUX`, and the pid and tty of the nearest ancestor process that owns a terminal (the Claude Code TUI) (`hook.py:284-296,317-321`).

Only **PreToolUse** can answer:
- **Hold.** If `sessions/<sid>/hold` exists, the hook deletes it and returns `deny` + `continue:false` + "Paused by the human user via aic (hold)…". The worker state becomes `held`. TRIED: the first tool call was denied and the second went through (one-shot).
- **Docs guard.** Write/Edit/MultiEdit/NotebookEdit aimed at `.aic/docs/`, or a Bash command that writes there, get `deny` + "This file is the human's own…". The turn goes on. TRIED: denied `Write .aic/docs/spec.md` and `echo hi >> .aic/docs/spec.md`; allowed `cat .aic/docs/spec.md` and a Write to `.aic/prompts/x.md`.
- **Expiry.** On Stop or SessionEnd an unconsumed hold is dropped and `hold-expired` is logged (TRIED).

The hook never injects instructions. Any internal error exits 0 so the worker is never broken (`hook.py:373-385`). It does nothing when `AIC_ROLE=compiler` (`hook.py:300`).

**3d. The file protocol** (`PROTOCOL.md`). Editors never talk to Claude. They read files under `.aic/` and run `aic <cmd>`. Every whole-file write is atomic (tmp + rename, `paths.py:74-81`). `*.jsonl` files are append-only.

## 4. Entry to exit

One typical use:

1. **Init.** `aic init` → `paths.init_root` (`paths.py:26`) → `worker.init` (`worker.py:30`) writes `.aic/` and the hooks.
2. **Worker starts.** The human runs `claude` in a tmux pane. Claude Code fires SessionStart → `bin/aic-hook` → `hook.handle` (`hook.py:299`) writes `.aic/workers/<sid>.json` with the pane, socket, pid, tty and `state: idle`.
3. **Neovim opens aic.** `:Aic` → `init.lua:240 M.open` → `in_view`.
   - `state.activate` runs `aic status --json` to learn the session dir.
   - The attached worker is the pinned one, else the live worker the human last prompted, else the newest transcript on disk (`paths.py:154-194`).
   - `backend.ensure_watch` (`backend.lua:66`) starts `aic watch` unless `.aic/watch.pid` names a live process. The trace view opens.
4. **Trace builds.** `aic watch` → `watch.py:512 main` loops `Watcher.tick` (`watch.py:488`) every 0.3 s.
   - Inputs: the worker's transcript (`~/.claude/projects/<cwd with non-alphanumerics as ->/<sid>.jsonl`), `human.jsonl`, `control.jsonl` and subagent transcripts. `transcript.Parser` turns them into events.
   - It appends them to `trace.jsonl` and rewrites `touched.json`, `agents.json`, `usage.json` and `watch.json`.
   - After a worker Bash call it diffs the project tree against a snapshot and adds `Bash edit file:lines` events (`watch.py:442`).
   - TRIED: a 4-record fake transcript became a `prompt` event and an `Edit app.py:2-4` tool event with its "why" and hunk. `touched.json` got `app.py 3-4 worker`, and `usage.json` got the worker's context size.
5. **Neovim follows.** A `vim.uv` fs_event on the session dir (`state.lua:80`; 500 ms polling fallback; 150 ms debounce) reloads the trace, unseen count, chat, usage winbars and diagnostics.
6. **Human writes a doc and saves.** `.aic/docs/spec.md` starts with `<!-- aic: compile -->`. `:w` → `doc.lua:222 M.compile` → `aic compile --doc spec` → `compiler.py:315 compile_spec`.
   - It takes `compiling.lock`, or queues the doc in `compile.again` and returns `compile queued`.
   - `compile_prompt` (`compiler.py:391`) builds the prompt: the numbered doc, its previous items, resolved anchors, and trace events since `compile_upto_seq`.
   - `run_claude` (`compiler.py:123,179`) runs `claude -p --model sonnet --output-format json --setting-sources "" --tools Read Grep Glob --disallowedTools Edit Write Bash … --json-schema … --resume <compile sid>` with `AIC_ROLE=compiler`.
   - The result is written to `diagnostics.spec.json`. Neovim puts it in the quickfix list (never opened) and in `vim.diagnostic`. PREDICTED.
7. **Human submits.** `<prefix>s` → picker over `aic prompts --json` → `aic render --json` (`submit.lua:223`) → preview buffer. Line 1 is the typed header; the rest is the pasted body (TRIED render: header `[aic] Here is my spec, please implement it:`, body = the doc without its marker).
   - `:w` → `aic submit --rendered <tmp>` (`submit.lua:130`) → `worker.send_rendered` (`worker.py:276`).
   - Under a lock it checks the header, body and receipt, then `deliver` (`worker.py:207`):
     - check that the pane is the live, foreground Claude TUI;
     - check that no dialog is on screen;
     - `tmux -S <sock> send-keys -l <header>`, then check that it shows in the input box;
     - `load-buffer` + `paste-buffer` the body between blank lines;
     - `Enter`, plus `C-x C-s` with `--now` while the worker is busy;
     - confirm within 5 s that the header appears in the worker's transcript.
   - Then it records `sent.spec.md` and a `submit` line in `control.jsonl`. PREDICTED; TRIED only the refusal: `worker pane unknown … run the worker inside tmux`.
8. **Worker takes it in.** If busy, Claude Code queues the input and absorbs it at the next tool call; the trace shows it as a mid-turn prompt (`DESIGN.md:88-91`, `transcript.py:158-163`).
9. **Human asks.** `<prefix>?` writes a context file (where the cursor is: doc, trace event, code, diagnostic) → `aic ask --context-file` (`ask.lua:169`) → `compiler.ask` (`compiler.py:505`) on the separate `ask` session (Opus). The answer is appended to `chat.md` and shown in a float. PREDICTED.
10. **Human holds.** `<prefix>h` → `aic hold` writes `hold` (`worker.py:322`). The worker's next PreToolUse is denied and the turn ends (step 3c). `<prefix>c` → `aic continue` types `Continue.` (or `[aic] Continue, and:` + pasted message) and deletes `hold` (`worker.py:332`).
11. **Leave.** `VimLeavePre` → `backend.stop_watch` (`backend.lua:111`) sends SIGTERM to each watcher, which removes `watch.pid` (TRIED with `timeout`). The worker's SessionEnd hook sets `state: ended`, `pane: null`.

Other paths:
- what-if on a trace node (`aic ask --whatif`);
- `:AicFix` (`fixes.py:158`), with the compile session proposing doc edits;
- compact or reset a compiler session (`compiler.py:238`);
- subagent views (`gs`);
- AI blame through `aigource --serve` (`blame.lua`);
- the standalone file path `aic compile FILE` → `sources.py:161 compile_file`, with a per-file session in `.aic/files/<path>/` (or `$XDG_STATE_HOME/aic/files/<abs path>/` outside a project), then `aic fix FILE` → `sources.py:375` → `git restore -p` on a private bare repo (`sources.py:424-450`).

**Processes and who runs them** (all on one machine):

| Process | Started by | Lifetime | Talks through |
|---|---|---|---|
| Neovim + `aic.nvim` (Lua) | the human | the editing session | runs `aic` one-shots via `vim.system` (async, `backend.lua:18`); reads `.aic/` files |
| Worker: Claude Code TUI | the human, in a tmux pane | the human's session | receives keystrokes via tmux; writes its transcript |
| `aic-hook` | Claude Code, once per hook event | milliseconds (10 s cap) | stdin JSON in, JSON out; writes `workers/<sid>.json`, `control.jsonl`; reads/deletes `hold` |
| `aic watch` | Neovim, one per project root | until SIGTERM or until its parent process changes | polls files every 0.3 s; writes the trace files |
| `aic <cmd>` one-shots | Neovim or the human | one command | files; tmux for submit/continue/compact worker |
| Compiler Claude (`claude -p`) | `aic compile`/`ask`/`fix` | one turn, resumed later by session id | stdin prompt, stdout JSON; tools Read/Grep/Glob only; no project settings or hooks |
| `aigource --serve` (separate app) | Neovim, per git root, for AI blame | while used | Unix socket in the abstract namespace (`blame.lua:44-47,179,200`) |

What runs in parallel:
- The worker keeps working while the human writes, compiles, asks and reads. Nothing in aic blocks the worker, except a hold, which the human arms.
- The watcher runs beside Neovim.
- Compiles and asks run as separate one-shot processes. Per worker session there are two compiler sessions, `compile` and `ask`, with separate locks (`claude-compile.lock`, `claude-ask.lock`), so a compile and a question can run at once. Two turns of one session wait for each other (`compiler.py:127`).
- Compiles of all docs are serialized by `compiling.lock`. A save during a compile queues one more run of that doc instead of starting a second one (`compiler.py:273-367`).
- Sends to one worker are serialized by `deliver.lock` (`worker.py:284`).
- `aic fix --doc` uses the `compile` session (`fixes.py:191`).

## 5. Components

| Component | Lines | Why it exists | Without it |
|---|---|---|---|
| `bin/aic` | 11 | CLI entry; puts `aic/` on `sys.path`, no install | no CLI; Neovim does nothing |
| `bin/aic-hook` | 12 | hook entry that imports only the gate (`hook.py`, `paths.py`), "startup time matters" | hooks fail; no hold, no guard, no worker discovery |
| `aic/cli.py` | 266 | argument parsing and dispatch for all commands | no CLI |
| `aic/paths.py` | 233 | project/session discovery, worker auto-attach, atomic writes, locks, `/proc` helpers | everything fails on import |
| `aic/hook.py` | 385 | the gate: worker state, pane/pid, one-shot hold, docs guard incl. a shell-command reader | `aic` fails on import (`cli.py:8`); `aic-hook` fails |
| `aic/worker.py` | 342 | init, sessions, attach, status, and delivery into tmux with safety checks; submit, hold, continue | no init, no submit |
| `aic/watch.py` | 538 | the daemon: transcript → trace, touched lines, Bash-edit attribution, subagents | no trace, so the compiler sees no activity |
| `aic/transcript.py` | 271 | every assumption about Claude Code's transcript format, in one place (`transcript.py:1-5`) | `aic` fails on import (TRIED: `ModuleNotFoundError`); `aic-hook` still works (TRIED) |
| `aic/compiler.py` | 516 | runs the compiler Claude: compile, ask, what-if, compact; system prompt `ROLE`, diagnostics schema | no compile, ask or fix |
| `aic/compiler_prompts.py` | 156 | compiler templates: lookup, rendering, "data can't be dropped", footer | no compiler prompts |
| `aic/prompts.py` | 427 | submit templates: parse, render, header/body checks, receipt | no render or submit |
| `aic/docs.py` | 98 | doc names, the marker line, paths of `sent.*` and `diagnostics.*` | no docs |
| `aic/anchors.py` | 341 | `@anchor` grammar and resolution (files, lines, symbols, git, turns), credential refusal | anchors unresolved |
| `aic/fixes.py` | 228 | `aic fix --doc`: ask for doc edits, check each one (one exact match, no marker line) | no `:AicFix` |
| `aic/sources.py` | 638 | `aic compile/fix FILE`: per-file session, rustc-style rendering, git hunk picker | no standalone mode |
| `aic/usage.py` | 181 | context size and cost per session; quota from the OMC HUD cache (`usage.py:16`) | `aic` fails on import (TRIED: `ImportError`); `aic-hook` still denies (TRIED) |
| `aic/history.py` | 50 | `aic history` for the `/aic-prompts` skill | no history |
| `prompts/*.md` (4) | 37 | built-in submit templates `spec`, `selection`, `message`, `review` | `render --prompt spec` fails: `no prompt template 'spec'` (TRIED) |
| `prompts/compiler/*.md` (6) | 153 | built-in compiler templates `compile`, `ask`, `whatif`, `fix`, `file`, `fixfile` | `compile --print` fails: `no compiler template 'compile'` (TRIED) |
| `skills/aic-prompts/SKILL.md` | 204 | a skill the worker runs as `/aic-prompts` to turn repeated requests into templates | `aic skill` errors |
| `nvim/plugin/aic.lua` | 161 | commands and `<Plug>` maps only; everything else loads lazily | no commands |
| `nvim/lua/aic/` (17 files) | 6250 | the client: `init` (setup, keymaps, autocmds), `state` (root, session dir, fs watching), `backend` (runs `aic`, the watcher job), `view` (single-window views), `trace`, `chat`, `doc`, `submit`, `ask`, `fix`, `usage`, `status`, `human`, `anchors`, `blame`, `config`, `util` | no Neovim UI; CLI and hook still work |
| `tests/` (7 .py + 3 .json) | 2159 py | backend unit tests with fakes; `anchor_cases.json` is shared with Lua | nothing guards changes |
| `nvim/tests/` (5 files) | 3135 | headless Neovim tests, fake `aic`, fake aigource | same |
| `README.md`, `DESIGN.md`, `PROTOCOL.md`, `nvim/README.md` | 1435 | usage, rationale, the editor ⇄ backend contract | – |

Totals: Python 4,670 lines in 16 files; Lua 6,411 in 18 files.

## 6. Inside and outside

Own code: the Python backend, the Lua client, the templates and the skill. Everything else is borrowed:

| Delegated to | Hand-off | Trusted to |
|---|---|---|
| Claude Code (worker) | the user starts `claude`; aic reads `~/.claude/projects/<enc>/<sid>.jsonl` (`paths.py:127`) | run the work; write the transcript; fire hooks from `.claude/settings.local.json`; queue typed input to the next tool boundary |
| Claude Code hooks | `worker.py:53-60`; `hook.py:341-360` | honour `deny` + `continue:false` (hold) and `deny` (guard) |
| `claude -p` (compiler) | `compiler.py:185-209` | `--resume`/`--session-id`, `--tools Read Grep Glob`, `--json-schema` structured output, `total_cost_usd`, `--add-dir` |
| Anthropic models | via `claude` only; aic has no API key or HTTP code | Sonnet compiles, Opus answers (defaults) |
| tmux | `worker.py:140-235` (`send-keys -l`, `load-buffer`, `paste-buffer`, `capture-pane`, `display-message`) | deliver keystrokes to the worker's pane on its own server (`-S`) |
| Linux `/proc` | `paths.py:205-221` | pid, tty, foreground process group, so it never types into a shell |
| git | anchors (`@diff`, `@log`, `@show`), `sources.py:101-121,424-450` | diffs and history; `git restore -p` as the hunk picker (and the user's `interactive.diffFilter`) |
| Neovim 0.10+ | `vim.system`, `vim.uv` fs_event, `vim.diff`, `vim.diagnostic`, quickfix, floats | the UI |
| aigource (sibling app) | `aigource --serve -r <root>` on a socket (`blame.lua:179,200`) | AI blame: which AI turn wrote each line |
| gitsigns (optional) | `require('aic.blame').format` as its cursor-line formatter | show the blame text |
| OMC HUD cache | `~/.claude/plugins/oh-my-claudecode/.usage-cache-anthropic.json` (`usage.py:16`) | account quota; read, never fetched |
| fcntl locks, atomic rename | `paths.py:52-81`, `compiler.py:273` | no torn files; a crashed compile leaves no stale lock |

Network: aic makes no network calls itself. Only the `claude` processes do.

## 7. Interfaces and business logic

What the parts agree on (PROTOCOL.md):
- **Worker record** `workers/<sid>.json`: `{session_id, transcript_path, cwd, pane, tmux_socket, pid, tty, state: busy|idle|held|asking|ended, last_event, updated, prompted}` (TRIED).
- **Trace event** (`trace.jsonl`):
  - common fields: `{id, seq, ts, kind, turn, …}`;
  - kinds: `prompt` (`midturn`/`system`/`resent`), `tool` (`tool, title, why, file, hunks, input, detail, error`, `via: "Bash"`), `text`, `human`, `submit`, `hold`, `release`, `held`, `hold-expired`, `guarded`, `compact`;
  - hunk: `{start, count, lines: ["+…","-…"," …"]}`.
- **Control log** `control.jsonl`: `{ts, kind, …}`, appended by the CLI and the hook, merged into the trace by the watcher (TRIED: `hold`, `held`, `guarded`, `hold-expired`).
- **Human saves** `human.jsonl`: `{ts, file, hunks}`, appended by Neovim only.
- **Doc**: `.aic/docs/<name>.md`, name `[A-Za-z_][A-Za-z0-9_.-]*`. Optional first line `<!-- aic: compile[=TEMPLATE] [prompt=NAME] -->`. The default doc is `spec` (`docs.py:16-18`).
- **Diagnostics**: `{doc, compiled_at, upto_seq, summary, items: [{kind: mismatch|incoherent|model|unspecified, severity: error|warning|info, file: "doc"|path, line, spec_line, message}], template, cost_usd}` (`compiler.py:40-58,441-444`).
- **Prompt template**: front matter `description, header, requires, marks_sent, input` and a body with `{{var}}`, `{{#var}}…{{/var}}`, `{{^var}}…{{/var}}`. Lookup order: project `.aic/prompts/`, then user `~/.config/aic/prompts/`, then built-in `prompts/`.
- **Receipt** (from `render`): `{prompt, source, doc, marks_sent, sent, previous_hash, uses_previous, edits_sent, seq}` (TRIED).
- **Compiler template**: front matter `description, task, model`. Each task has fixed data variables (`compiler_prompts.py:41-47`).
- **Context file** for ask: `{where, doc, file, line, excerpt, event, diagnostic}`.
- **State** `state.json`: compiler session ids (`compile`, `ask`), `compile_upto_seq`, `ask_upto_seq`, `submit_seq`, `*_seed` (a handoff summary after a compact).

Business rules (the rest is plumbing):
1. **The compiler never writes and never talks to the worker.** It gets only the Read/Grep/Glob tools, with Edit/Write/Bash/web disallowed, project settings off, and `AIC_ROLE=compiler` so the hook ignores it (`compiler.py:185-202`). Fixes come back as data that Neovim applies.
2. **The human's words arrive as real user input, never as hook text.** The header is typed; the body is pasted between blank lines so Claude Code treats it as `<pasted_content>` (data) (`worker.py:199-204`, `DESIGN.md:74-83`).
3. **The typed header is checked.** `[aic] ` is prepended, so it can't be a `/command` or `!bash`. It is at most 300 characters. It is refused if it holds digits (they could pick dialog options), `@`, `\` or invisible characters (TRIED: `the header can't contain '2'`).
4. **Never type into a dialog.** Before each batch of keys, aic checks that the pane is the live foreground Claude process and that no permission prompt is on screen. Every delivery is confirmed in the transcript, else it is an error (`worker.py:150-253`).
5. **A submit that skips the preview uses built-in templates only.** Project and user templates (which the worker may have written) must be rendered and seen (`worker.py:312-319`). TRIED: `aic submit --prompt mine` with a project `mine.md` was refused, though the message says `no prompt template 'mine'`.
6. **Hold is one-shot.** The next PreToolUse consumes it, and a turn that ends first expires it (`hook.py:332-367`).
7. **The worker can't edit the docs.** Its file tools and writing Bash commands are refused in `.aic/docs/`. This is "a speed bump, not a sandbox" (`hook.py:40-50`).
8. **A template places the data but can't drop it.** Any data variable it leaves out is appended. A non-built-in compiler template gets a closing footer it doesn't control and is named on every compile. A project template's `model:` and outside anchors are ignored (`compiler_prompts.py:17-29`).
9. **Activity is sent once.** One compile session serves all docs; each compile sends only trace events after `compile_upto_seq`, and replaces only that doc's items (`compiler.py:397-399,446`).
10. **Credentials are never read as anchors.** `~/.ssh`, `~/.aws`, `*.pem`, `.env` and similar are refused (`anchors.py:35-37`; TRIED: `(refused: credential-like path)`). Outside-project content is resolved only from text the human typed.

Plumbing: `paths.py`, `cli.py`, `bin/`, `config.lua`, `util.lua`, `backend.lua`, `status.lua`, `view.lua`.

## 8. State

| State | Lives | Written by | Read by |
|---|---|---|---|
| `.aic/docs/<name>.md` | disk, project | the human (Neovim) | compile, ask, fix, render |
| `.aic/prompts/[compiler/]<name>.md` | disk, project | the human; the worker via `/aic-prompts` | render, compiler |
| `.aic/workers/<sid>.json` | disk | `aic-hook` | auto-attach, delivery, status |
| `.aic/current` | disk | `aic attach` | `paths.attached` |
| `.aic/compilers.json` | disk | `run_claude` on a new compiler session | session pickers (hidden there), history |
| `.aic/watch.pid` | disk | `aic watch` (removed on exit) | Neovim, `aic status` |
| `sessions/<sid>/trace.jsonl`, `touched.json`, `agents.json`, `agents/*.jsonl`, `watch.json` | disk | `aic watch` only | Neovim, compile, ask, `@turn` |
| `sessions/<sid>/human.jsonl` | disk | Neovim only | `aic watch` |
| `sessions/<sid>/control.jsonl` | disk | CLI, hook | `aic watch` |
| `sessions/<sid>/hold` | disk | `aic hold` | hook (deletes it) |
| `sessions/<sid>/sent.<doc>.md` | disk | a `marks_sent` submit | render (`{{previous}}`, `{{diff}}`) |
| `sessions/<sid>/diagnostics.<doc>.json`, `fixes.<doc>.json` | disk | `aic compile`, `aic fix` | Neovim |
| `sessions/<sid>/chat.md` | disk | `aic ask` only | questions view, `aic history` |
| `sessions/<sid>/state.json`, `usage.json`, `compiling`, `compile.again`, `*.lock` | disk | backend | backend, Neovim |
| `seen.json` | disk | Neovim | Neovim |
| `.aic/files/<path>/{state.json, diagnostics.json, usage.json, git/}` | disk (or `$XDG_STATE_HOME/aic/files/`) | `aic compile/fix FILE` | the same |
| Worker transcript | `~/.claude/projects/…/<sid>.jsonl` | Claude Code | `aic watch`, delivery confirmation, `aic history` |
| Compiler sessions | Claude Code's own session store, resumed by id | `claude -p` | `claude -p --resume` |
| `.claude/settings.local.json` (+ `.aic-backup`), `.claude/skills/aic-prompts/` | disk, project | `aic init`, `aic skill` | Claude Code |
| Neovim state (root, session dir, current doc, picks, ask template) | Neovim memory | Lua | Lua; lost on exit |

`.aic/.gitignore` is `*`, so `git clean -fdx` deletes the docs (README:32-33). The trace survives a watcher restart: `seq` resumes from `watch.json`. Without that state the trace is rebuilt as a new file, and Bash-edit attribution for the past is lost (`watch.py:1-7`, README:176-177).

## 9. How to break it

| # | What | Result |
|---|---|---|
| 1 | Remove any Python module but `hook.py`/`paths.py` | TRIED (`usage.py`, `transcript.py`): every `aic` command dies at import (`cli.py:8` imports all); the hook keeps working, since `bin/aic-hook` imports only the gate. |
| 2 | Run the worker outside tmux | TRIED (no `$TMUX_PANE`): `submit`/`continue` fail with `worker pane unknown … run the worker inside tmux`. Hold and guard still work. |
| 3 | Start `claude` before `aic init` | PREDICTED: no hooks loaded; the session is still found from transcripts on disk, but has no pane, so no delivery and no hold until restarted (README:19-20). |
| 4 | Arm a hold while the worker is idle | TRIED: "hold armed (worker is idle…)"; the next Stop expires it (`hold-expired`). |
| 5 | Worker writes `.aic/docs` via a variable or script file | PREDICTED: not caught. "Variables, globs, script files … are not followed" (PROTOCOL:280-282). |
| 6 | Worker writes a project `compile.md` | PREDICTED: it changes how its own work is reviewed; aic only names it on every compile (PROTOCOL:251-256). |
| 7 | Restart `aic watch` with `watch.json` gone | PREDICTED: the trace is rebuilt as a new file; past Bash edits can't be recovered. |
| 8 | Template header with a digit | TRIED: render refused. |

Out of scope for the purpose rubric; kept short.

## 10. Names

| Pattern | Example | Reason | Source |
|---|---|---|---|
| "compiler" | `aic compile`, `compiler.py` | a compiler of ideas: it reports diagnostics on the human's pseudocode, rustc-style for files | RECORDED, DESIGN.md:7-10 |
| "worker" | `worker.py`, `workers/` | the coding Claude being reviewed | RECORDED, DESIGN.md roles |
| "aic" | `aic`, `.aic/` | "AI compiler (working name)"; the name is listed as still open | RECORDED, DESIGN.md:1,186 |
| "docs" (was "spec") | `.aic/docs/`, default doc `spec` | first there was one `spec.md`, then many docs, since "not every doc is a spec" | RECORDED, commit 9f1204b; DESIGN.md:157-163 |
| "trace" = "history" | `trace.jsonl`, `:AicHistory`, `aic://trace` | the file is the trace; the UI calls it history | RECORDED, nvim/README |
| "questions" = "chat" | `chat.md`, `:AicQuestions`, `chat.lua` | same, file vs UI name | RECORDED |
| hold / continue / submit | `aic hold` | the control verbs | RECORDED |
| "gate", "guard" | `hook.py` docstring, `GUARD_REASON` | gate = hold check; guard = the docs protection | RECORDED |
| "sent" | `sent.<doc>.md` | what this worker last received, the base for the next diff | RECORDED, PROTOCOL:23 |
| "seen"/"unseen" | `seen.json`, `]u` | inbox state of trace nodes | RECORDED |
| "touched" | `touched.json` | line ranges the worker/human changed, in current coordinates | RECORDED |
| "anchor" | `@file:symbol` | points at a real thing; `gd` follows it | RECORDED |
| `AIC_ROLE=compiler` | `compiler.py:202` | marks the compiler's processes so the hook ignores them | RECORDED |
| `bin/aic-hook` vs `aic hook` | `bin/aic-hook` | lighter entry: runs on every tool call | RECORDED, `bin/aic-hook` docstring |
| `<leader>z` prefix | `config.lua:15` | `<leader>a` was taken by harpoon | RECORDED, DESIGN.md:187 |
| `aic://…` buffers | `aic://preview`, `aic://agent/<id>` | views are scratch buffers, not files | INFERRED |

Opaque or misleading to a newcomer:
- **"compile"** means two things: a doc vs the worker's activity (`--doc`), and any file rustc-style (`FILE`). They have different sessions and outputs. The same holds for **"fix"**: `--doc` proposes doc edits that Neovim applies; `FILE` patches the file through git.
- **"session"** means four things: the worker's Claude session (`sid`, the dir under `sessions/`), the compile and ask compiler sessions (ids in `state.json`), and a per-file compiler session.
- **"prompt"** means four things: a submit template (`prompts/`), a compiler template (`prompts/compiler/`), a trace event kind, and what `--print` shows.
- **`spec`** is the default doc name and also a built-in template name.
- **The `compile` session is shared by compile and fix.** The ask session serves questions and what-ifs.
- **`aic watch` is not a file watcher.** It polls the transcript. The fs_event watcher is in Neovim.

## 11. Jump in

1. **Change what the compiler checks.** Edit `prompts/compiler/compile.md`, or put an override in `~/.config/aic/prompts/compiler/`. The system role is in `compiler.py:23-36` and the schema in `compiler.py:40-58`.
2. **Add a submit template.** Add a file under `.aic/prompts/<name>.md` (format: PROTOCOL "Prompt templates"). It appears in the `<prefix>s` picker.
3. **Change delivery.** Edit `worker.py:207 deliver`. The dialog regex is at `worker.py:22`.
4. **Change the gate.** Edit `hook.py:299 handle`. The Bash reader is `_Guard` (`hook.py:133-259`). Tests are in `tests/test_backend.py`.
5. **Support a new transcript record.** Edit `transcript.py` (the only place that knows the format); it is rendered in `trace.lua`.
6. **New Neovim command.** Add it to `nvim/plugin/aic.lua` and `init.lua` (`M.*` and `setup_keymaps`); add a smoke case in `nvim/tests/smoke.lua`.

## 12. Doc drift (code wins)

1. **`aic watch` exit.** PROTOCOL:498 says it "exits when stdin closes or on SIGTERM", and `backend.lua:82` says the same. `watch.py` never reads stdin. It exits on SIGTERM, Ctrl-C, or when its parent process changes (`watch.py:512-533`). Neovim sends SIGTERM anyway (`backend.lua:115`).
2. **`aic continue` default text.** PROTOCOL:511 says it types "continue". The code types `Continue.`; with a message, it types `[aic] Continue, and:` and pastes the message (`worker.py:334-337`).
3. **`aic compact`.** README:152 lists `compact compile|ask`. The code also takes `worker` (`cli.py:94`), which types `/compact` into the worker.
4. **`--focus`.** PROTOCOL's CLI table (line 501) omits `aic compile FILE --focus`. Its `file` task variables (line 241) omit `git_diff` and `focus` (`compiler_prompts.py:46`).
5. **`pinned` field.** PROTOCOL's `status --json` and `sessions --json` shapes omit the `pinned` field that both return (`worker.py:111,132`; TRIED).
6. **`<prefix>l`.** nvim/README's keymap table omits `<prefix>l` (`:AicLastAnswer`, `init.lua:147`). The main README mentions `<leader>zl`.
7. **Human-edit diff base.** nvim/README "Human edits" says a save is diffed against the `BufReadPost` snapshot. The code diffs against the file as it is on disk at `BufWritePre` (`human.lua:39-50`), so an edit the worker made in between is recorded as yours.
8. **DESIGN.md layout.** It lists a `mailbox` file ("human → worker messages (hook gate reads this)"). No code uses one; words go through tmux. It also says the daemon "runs compiles on request". Compiles run in one-shot `aic compile` processes; `watch.py` doesn't import the compiler.
9. **DESIGN.md:61-63 on `spec`.** It says the `spec` template "sends the doc's diff since this worker last got it". `prompts/spec.md` sends the full doc the first time, then the diff followed by the full doc.
10. **PROTOCOL layout gaps.** The layout omits the lock files (`deliver.lock`, `claude-compile.lock`, `claude-ask.lock`, `compiling.lock`, `*.json.lock`). This repo's own `.aic/` also holds a stale `docs-migrate.lock` from code that commit 7d2d903 removed.
11. **Commit 48bc025 vs guard.** Its title says the worker is kept out of "docs and prompt templates". The guard now covers docs only (`hook.py:39`), on purpose: the worker may write templates.

Not verified: real tmux delivery, any compile, ask, fix or compact result, costs and timings (README:178 "≈10s, ~$0.10"), `blame_e2e.lua`, Python 3.8 compatibility, and Neovim 0.10 (tested only on 0.12-dev).
