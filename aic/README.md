# aic — AI compiler

Review a coding Claude **while it works**, from Neovim. A second Claude (the
compiler) checks your pseudocode spec against what the worker actually did and
answers questions about it; you steer the worker with submits and holds. Both
sides keep working.

- Why and how: [DESIGN.md](DESIGN.md). File/CLI contract: [PROTOCOL.md](PROTOCOL.md).
- Neovim client and keymaps: [nvim/README.md](nvim/README.md).
- How to work with it, step by step: `aic help` in a terminal; in Neovim the
  manual, `:help aic` (or `:Aic help`; [nvim/doc/aic.txt](nvim/doc/aic.txt)).
- aic itself is Python 3.8+ stdlib only. Reading code (every language, Python included) needs its readers
  engine: a venv with tree-sitter (downloaded from PyPI) that `aic init` sets up, once; without it code stays
  one unit per file and a concept doc with Python code will not compile. Needs `claude`, `tmux`, Neovim 0.10+.

## Quickstart

```sh
cd your-project
/path/to/aic/bin/aic init        # .aic/ + hooks in .claude/settings.local.json (+ the readers engine, once)
```

1. **Worker**: in a tmux pane, start `claude` in the project as usual. (Already
   running? Restart it so it loads the hooks.)
2. **You**: Neovim with the plugin (lazy.nvim):
   ```lua
   { dir = '/path/to/aic/nvim', config = function() require('aic').setup({}) end }
   ```
   `:Aic` shows aic in the current window. Views are buffers you switch
   between, never tabs or splits: `<leader>zt` history (trace), `<leader>zq`
   questions (compiler chat), `<leader>zd` docs (pick one or make a new one,
   `<leader>zD` new); `<leader>zz` toggles back to your code.
3. Write in docs (`.aic/docs/*.md`, or `*.aic` for a concept doc, below): specs, notes, whatever you need
   (`@path:symbol` anchors, `gd` follows them). A doc whose first line is
   `<!-- aic: compile -->` compiles on `:w`: diagnostics land in the quickfix
   list and the doc's sign column. `.aic/` is gitignored: `git clean -fdx`
   deletes your docs.
4. `<leader>zs` submits the current doc (visual: just the selected lines): pick
   a prompt template (`spec` sends the full doc first, then diffs), and the
   rendered prompt opens in the current window: edit it, `:w` sends exactly
   that, leaving it sends nothing. `<leader>zS` does the same but interrupts
   the worker to deliver now; `<leader>zp` edits or makes templates;
   `<leader>zh` holds the worker at its next tool call; `<leader>zc` continues.
5. Read along in the trace (`]u` next unseen, `<CR>` show/hide a node's diff, `gf` jump to code, `W` what-if),
   ask about anything with `<leader>z?`, see who touched a line with `<leader>zb`.
6. **AI blame**, in any git repo (aic session or not): line numbers take the
   colour of the AI turn that wrote them, the cursor line's gitsigns blame
   names what the agent said before the change, `]w`/`[w` jump between AI runs. It needs
   [aigource](../aigource/README.md) on `PATH`; see
   [nvim/README.md](nvim/README.md#ai-blame).

## Ways of working (all tested live)

- **Write in whatever form you think in.** Outline, raw pseudocode
  (`fn visible(todos, filter): match …`) or ASCII box diagrams. The compiler
  reads pseudocode as intent (no syntax nits) and checks every box exists and
  every arrow is a real call/data path; it flagged a wrong "load() on every
  request" arrow as a mental-model error.
- **Point at things with anchors** (`gd` follows them, `<C-x><C-o>` completes
  after `@`). Their content is resolved and sent along:

  | anchor | what |
  |---|---|
  | `@file` `@file:42` `@file:10-20` `@file:symbol` | a file, line, range, definition |
  | `@dir/` | a directory listing |
  | `@/abs/…` `@~/…` | the same forms in other projects: inlined for the compiler when you typed them; an outside `@dir/` lets it Read there (never `/` or `~`) |
  | `@diff` `@diff:path` `@staged` | uncommitted changes |
  | `@log` `@log:path` `@show:REV` | git history and commits |
  | `@turn:N` `@turn:last` | what the worker did in a turn |

- **Debug by asking.** Describe symptoms in chat ("toggled, restarted, came
  back undone; check @log and @show:HEAD"); the compiler finds the cause in
  code/history and answers with fix pseudocode.
- **Answer → worker in one key.** In an answer float, `S` appends its
  pseudocode block to the current doc and submits just that (once); `Y` yanks it;
  `<leader>zl` reopens the last answer if you closed it. (Uppercase, so
  `y`/`f` motions still work for copying from the float.)
- **Choose what a submit says.** A submit renders a prompt template: the
  typed header and the pasted body, with `{{doc}}`, `{{diff}}`,
  `{{selection}}`, `{{previous}}`, `{{diagnostics}}`, `{{input}}`… placed
  wherever you want. Built-ins: `spec` (full doc first, then diffs),
  `selection`, `message` (asks for text), `review` (have the worker check its
  changes against your notes, no edits). Your own go in
  `~/.config/aic/prompts/` or `.aic/prompts/` (same name overrides). Format:
  PROTOCOL.md "Prompt templates". The header is typed as you, so it is
  refused if it has digits, `@` or invisible characters, and every send from
  Neovim shows you the rendered prompt first; `aic submit` without a preview
  only uses built-in templates. The worker's Write/Edit tools can't change
  `.aic/docs/` (the hook refuses and the trace shows `⛔ blocked`), except
  the concept doc a `plan`/`grill` send grants it (Write/Edit only, for that
  request; `aic grant --end` ends it; once active the worker decides when to
  write, within 3 h). Grants and the backups made before them live in
  `~/.local/state/aic/`, guarded like the docs: plain attempts are refused
  there as for the docs; a worker whose Bash is not sandboxed can still get
  around any such check; with Claude Code's sandbox on (Bash confined to the
  project) they are out of its reach; the
  compiler never writes files, so compiles and their quickfix are unaffected.
- **Let the worker find your templates.** `:Aic skill` installs the
  `aic-prompts` skill; run `/aic-prompts` in the worker. It reads what you
  asked in this project (`aic history`), proposes templates for the requests
  you repeat (submits to the worker, and styles of asking the compiler), and
  writes the ones you approve to `.aic/prompts/`. The worker may write there;
  a project `compile.md` (or `fix`/`ask`/`whatif`) would change how the
  compiler reviews it, and aic names such an override on every compile.
- **Keep working in parallel.** Submit what you already know while the worker
  is busy; it reads it at its next tool call.
- **Program in concepts.** `aic concepts` (`:Aic concepts` in Neovim) writes the whole app as one tree of
  concepts (`.aic/docs/app.aic`: the `.aic` extension is what makes a doc a
  concept doc), in your style from then on; an app with something a user sees
  also gets `look` (its theme values, what it loads) and `pages`, `screens` or
  `scenes` (web, desktop/mobile, game: one concept per kind, mapped to the
  templates' pieces or a scene's nodes). Neovim highlights it (names
  coloured by depth, `// notes` as comments, `>` and `{ shapes }`) and folds
  it by indentation. Each `:w` re-indexes the code against it
  (mismatch, `to build:`, unspecified), asking the model only about what
  changed; `gd` on a concept line jumps to its code; `aic find`, `aic touch`
  and `aic expand` search, show the reach of a change, and unfold a `>` line.
  aic reads the code into a graph first (no model: routes, calls, error
  paths, status codes, data, templates, which tests reach what), so the model
  maps with it and `touch` shows callers, routes and tests from it; `aic graph`
  prints it and `aic tests` lists the tests reaching anything. In Neovim,
  `:Aic touch`, `:Aic graph`, `:Aic tests` and `:Aic find` show the same
  text in a float you can walk through the app with, from the concept or
  code under the cursor; `gt` lists the tests of what is under the cursor
  and `K` on a concept line shows it at a glance. Python, JS/TS, C, Go, shell, Rust, GDScript and Godot
  scenes, Java, C#, C++, Ruby, PHP, Lua, Swift, Kotlin and more are read by aic's readers engine (tree-sitter,
  in its own venv that `aic init` sets up), with reader extensions for what a framework means (built-in:
  Python's calls and data, Flask's routes, Express-style and Go HTTP routes, cobra commands, Godot's signals;
  write your own: [readers/README.md](readers/README.md), `aic readers`); without it those files stay one unit
  per file (and, for Python, JS/TS, C, Go and shell, a compile refuses rather than re-map an index: run
  `aic init`);
  `<leader>zB` (`:Aic build`) sends what the doc says and the code doesn't do
  yet (new lines, mismatches, edits since the code last matched, as a diff),
  or the selected concepts, with the `build`, `plan`, `grill` or `optimize`
  template; `<C-t>` in its preview switches tests on or off. `plan` and
  `grill` may rewrite the doc for that request (aic backs it up first, and the
  docs guard lets that one file through, by Write/Edit, for that request); when a
  worker's turn ends having changed files, the concept docs recompile by
  themselves while Neovim watches, with one notice of what it built.
  `<leader>zx` (`:Aic expand`) unfolds the concept under the cursor: its
  children from its code, in a float you accept from; `<leader>zX` inserts
  them at once.
  Design: DESIGN.md "Concept programming".
- **Mark finished sections `## [done] …`.** The compiler keeps checking they
  still hold but stops treating them as pending.
- **Review before committing:** "review @diff against the spec" gives a
  checklist and a commit message.
- The statusline says `stale` when code changed since the last compile.
- **Watch context and cost, compact when it grows.** Each aic view's winbar
  shows the session behind it (doc → compile, history → worker, questions → ask,
  plus your 5h/weekly quota from the OMC HUD cache). `<leader>zU` opens the
  breakdown with the last calls; `c`/`C` compact the compile/ask session
  (handoff summary → fresh session), `r`/`R` reset it. In testing, compacting
  a 483k-token compile session took it to 67k and the next compile from
  $4.28 to $0.26. aic only hints at 80%; it never compacts by itself.

## Compile any file

No worker or spec needed: `aic compile FILE` reviews one file and answers like
rustc (errors, warnings, notes, `help:` with the suggested change, in rustc's
colors; exit 1 on errors). Context is kept per file: the next compile of it
resumes the same compiler session and sees what changed since.

```sh
aic compile src/stats.js        # diagnostics on stderr
aic compile -v src/stats.js     # also what it reads/searches and says while it works, cargo-style
aic compile src/stats.js --focus "only my git diff"   # focus this compile; your uncommitted diff is included
aic fix src/stats.js            # git add -p style: y/n/s/e per hunk
aic fix src/stats.js --all      # apply every suggestion
aic fix src/stats.js --warnings # first ask for edits to the warnings that came without one
```

`--focus` is per compile (never saved); with it, the file's `git diff HEAD` goes
into the prompt too, since the compiler can't run git.

`aic fix` applies the suggestions to the file as it is now. Your edits since
the compile are never offered as hunks (they are on both sides), and a
suggestion on lines you changed is skipped with a warning. The picker is git's
own (`git restore -p` on a private git dir), so your `interactive.diffFilter`
(delta, diff-so-fancy) highlights it.

Warnings usually come without an edit (the compiler only gives one when it is
sure). `--warnings` asks the file's compiler session for edits to those, shows
them rustc-style, then opens the same picker; the ones it declines say why (a
design decision, other files...). They stay with the diagnostics until the
next compile, so it asks only once.

## CLI

```
aic help                     # how to work with aic (Neovim: :help aic)
aic init [--allow CMD] | sessions | attach [sid|--auto] | status   # --allow: the worker runs CMD unasked ('./start test')
aic start [--wait] [--new] [--json]   # attach to the claude running here, or start one in a tmux window (--new: one more;
                             # --wait: until you answered what it asks: trust, login)
aic show [--session SID]     # go to a worker's tmux window: the one asking you something, else the attached one
aic watch [--no-auto-compile]  # trace builder; recompiles concept docs after a worker's turn (the plugin starts it)
aic docs [--json]            # list docs
aic compile FILE [-v] [--reset] [--color WHEN] [--print]   # any file, rustc-style; context per file
aic fix FILE [--all] [--warnings [-v]]   # apply its suggestions hunk by hunk (git's picker)
aic compile [--doc D] [--print]   # doc vs worker activity -> diagnostics.D.json (queues if busy)
aic fix [--doc D] [--from N --to M] [--content-file F] [--json] [--print]   # proposed doc edits for its diagnostics
aic anchor [--json] TEXT     # resolve @anchors (what the compiler/worker will see)
aic usage [--json]           # context/cost per session + quota, recent model calls, totals by task/doc/file
aic compact compile|ask [--reset]
aic ask [--doc D] [--whatif] [--template T] [--print] [--context-file F] QUESTION
aic ask --fork [--session SID] [--turn N] [--concept KEY [--doc D] | --unit ID] [--dry-run] [--json] QUESTION
                             # ask a read-only copy of a worker, while it keeps working
aic prompts [--compiler] [--json]   # prompt templates (--compiler: the compiler's)
aic skill                    # install the aic-prompts skill (/aic-prompts in the worker)
aic history [--json]         # what you asked here: worker prompts, compiler questions
aic render --prompt P [--doc D] [--from N --to M] [--input T] [--tests|--no-tests] [--json]
                             # build/plan/grill with no lines: every pending concept of a concept doc
aic concepts [--doc D]       # write the app's first concept doc from the code (then it is yours)
aic find [--doc D] QUESTION  # concepts that answer a plain-language question, with their code
aic touch [--doc D] CONCEPT  # what changing a concept touches: code, concepts sharing it, tests, callers, routes
                             # (or code: auth.py:142, auth.py:login, a file: the concept covering it)
aic graph [WHAT | --unit U | --concept C] [--why]  # the code graph, no model: entry points, calls, data (--why: which reader made each fact)
aic readers [new NAME --language L [--extends X] | test [NAME] [--update]]  # reader extensions active here and why
aic tests TARGET             # the tests reaching a concept or code, nearest first (a test: what it reaches)
aic hover CONCEPT            # a concept at a glance: status, comment, diagnostics, touch, graph
aic expand [--doc D] [--fresh] CONCEPT # propose a concept's children from its code (you apply them; cached)
aic submit [--doc D] [--prompt P] [--from N --to M] [--input T] [--tests|--no-tests] [--now] [--wait] | --rendered F|- [--now] [--wait]
                             # --wait: while the worker shows a dialog or a draft is in its input box, wait
aic turn [N|last] [--session SID] [--doc D] [--json]   # what the AI did in a turn, by concept, outside its scope first
aic turn --all [--doc D] [--json]   # the last turn of every live worker, the attached one first
aic review accept|back [--turn N] [--session SID] (--concept KEY [--doc D] | --unit ID) [--seen EVENT] [--undo | --reason T] [--json]
                             # accept a change, or render the prompt asking to put it back (you send it)
aic review accept --in-scope [--turn N] [--session SID] [--doc D] [--seen JSON] [--json]   # every pending change in the turn's scope
aic grant [--json] | --end     # the worker's write grants (plan/grill sends), or end them now
aic hold | continue [MESSAGE]
aic run [--json]             # what the nearest `start` file can run (needs no .aic/)
aic run [--tmux [--goto]] NAME [ARGS...]   # run it here (exit code passed on), or in a new tmux window
aic run --goto NAME          # switch tmux to the window running NAME
```

`aic run` reuses your own task runner: a `start` file (an
[argc](https://github.com/sigoden/argc) script with `# @cmd` functions, or a
plain shell file) found from the cwd up to `$HOME`. Listing only asks
`argc --argc-export` (the file is never executed: a cloned repo may contain
anything); it shows each command's arguments (`<path>` required, `[port=8000]`,
`[mode:dev|prod]`), description, aliases and whether a tmux window runs it
(one tagged by aic, or one your `send NAME` opened). `.` is the whole file (a
bare `start`). Running goes through your `start` shell function (`bash -ic`)
in the start file's dir, except a name that `start-tool --help` mentions
(`install`, `build`, ...: your function would run start-tool's command too),
which calls `./start` directly, as does every run whose stdin is not a
terminal (no interactive bash then); an argc `start` that is not executable
runs as `bash ./start` (your function would skip it). Everything after NAME
reaches the command as it is. A `start` that is not yours, or that anyone can
write, is refused with how to fix it (never a parent project's used instead). `--tmux` opens a detached window named after the command
(through `tmux-run` when it is on `PATH`, which holds it with `[exit N]`),
tagged with the window option `@aic_run`; it runs `builtin cd -- DIR && ...` (tmux
would read `-c DIR` as a format). Such a window runs until tmux-run shows
`[exit N]` (or the window is gone); a window of your own `send` counts only
while a process in it runs `start NAME`. Without `$TMUX`, tmux is never asked.
Names and descriptions are shown with control characters replaced. Prompt templates `start` (write or update the
start file) and `build` (keeps it current) tell the worker the format.

Every command that calls the model (compile, ask, fix, concepts, find,
expand, compact) shows on a terminal what it is doing while it runs, on
stderr: `   Compiling app ⠙ 12s · sonnet-5-5 · Read auth.py`, the model's text
and thinking as dim lines, then `    Finished compile app in 3.6s · 12.4k in /
380 out · cache 9.1k · $0.02`. `-q` hides it; nothing extra reaches stdout.
Neovim shows the same line in the statusline and echo area. Output is
coloured cargo-style on a terminal only (`NO_COLOR` turns it off,
`FORCE_COLOR=1` forces it; `--json` and `aic hook` are always plain). See
PROTOCOL.md "Progress", "Colour" and "Usage".

## Tests

```sh
python3 -m unittest discover -s aic/tests          # backend
cd aic/nvim && nvim --headless -u NONE -l tests/smoke.lua   # Neovim client (incl. :Aic run; tmux on its own -L socket)
cd aic/nvim && nvim --headless -u NONE -l tests/blame.lua   # AI blame (fake aigource)
cd aic/nvim && nvim --headless -u NONE -l tests/blame_e2e.lua   # AI blame, real aigource
```

## Known limits

- The worker must run inside tmux (that's how your words reach it).
- The worker's thinking isn't stored, so "why" is the text it wrote before a
  tool call; some workers write none. Ask the compiler instead.
- Edits the worker makes through Bash are attributed live by diffing the tree;
  a trace rebuilt later (`aic watch` restart) can't recover them.
- The docs guard refuses plain attempts; it reads Bash the way bash does
  (words, quotes, heredocs, substitutions, braces, globs, `find`, git) and
  that is as far as it goes: a worker whose Bash is not sandboxed can still
  get around it. On a case-insensitive file system the path check can be
  sidestepped by case. See PROTOCOL.md "The docs guard".
- Each compile/ask is a real Claude call (compile ≈ 10s, ~$0.10 on Sonnet in
  the test project).
