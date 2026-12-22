# aic.nvim

Neovim client for **aic** (see `../DESIGN.md`, `../PROTOCOL.md`). Pure Lua, no
dependencies, Neovim 0.10+. It only reads files under `.aic/` and runs the
`aic` CLI; it never talks to Claude directly.

**How to work with it** (setup, an existing project, a new one, the daily
loop): the manual, `:help aic` or `:Aic help [TOPIC]` (`doc/aic.txt`). This
README is the full reference.

## Install

lazy.nvim (local dir):

```lua
{
  dir = '/path/to/aic/nvim',
  config = function()
    require('aic').setup({
      -- bin = '/path/to/aic/bin/aic', -- default: <aic>/bin/aic next to this dir
      -- prefix = '<leader>z',         -- default prefix
      -- keymaps = true,               -- install the default keys below
      -- lsp = true,                   -- the language server for concept docs (see Language server)
      -- winbar = true,               -- usage winbar on the aic views
      -- live = true,                 -- model-call progress in the echo area, then its summary
      -- auto_compile = true,         -- recompile the concept docs when a worker's turn ends (see Explore)
      -- history_turns = 'closed',    -- history: turns start collapsed ('open': expanded)
      -- aigource = 'aigource',       -- AI blame's engine (see AI blame)
      -- blame_max_lines = 50000,     -- AI blame skips longer buffers
    })
  end,
}
```

`plugin/aic.lua` only defines commands and `<Plug>` mappings. `setup()`
installs keymaps and the autocmds that draw AI blame and record your code saves.
It also activates aic in the background (one `aic status --json`, no prompts) when
the cwd or an opened file is inside a project that has `.aic/`. Commands call
`setup({})` themselves if you haven't.

## Concepts

- **Project root**: the nearest ancestor that contains `.aic/`. The session dir
  comes from `aic status --json` (`dir`), and is re-resolved when
  `.aic/` or `.aic/workers/` changes, after `:Aic attach`, and on `R`.
- **One window, one tab.** aic's views are buffers shown in the current
  window: **history** (`aic://trace`), **questions** (`aic://questions`) and the
  **docs** (`.aic/docs/*.md`, `*.aic`). aic never creates a tab or a split and never opens the
  quickfix window. Jumps to code (`<CR>`/`gf` in the history, `gd` on anchors)
  open in the same window; `<C-o>` / `<C-^>` bring you back. Window options a
  view needs (folds, wrap, winbar) are set buffer-locally, so code buffers
  shown in that window keep their own. Floats (answers, usage, blame) are the
  only extra windows; jumping from a float closes it and uses the window under it.
- **One command, `:Aic`**, with subcommands: `:Aic submit`, `:'<,'>Aic fix`,
  `:Aic fix!` (the `!` goes on the subcommand). Subcommands complete with
  `<Tab>`, then their own arguments (doc names, `compile|ask|worker`, `run`'s
  names). Free text (`:Aic chat ...`, `:Aic continue ...`) arrives exactly as
  typed. A range, `!` or arguments a subcommand doesn't take are an error, as
  is an unknown name (with the closest ones).
- **`:Aic`** alone shows the last aic view (default: history) in the current window.
  `<prefix>z` toggles between it and the last code buffer. If `.aic/` is
  missing it offers to run `aic init`. It starts `aic watch` for the project root unless
  `.aic/watch.pid` is a live process (one watcher per root, so opening `:Aic`
  in another project starts one there too); so does an open concept doc
  while a session is live. Every watcher it started is
  stopped on exit.
- **Watching**: `vim.uv` fs_event on the session dir (falls back to 500 ms
  polling), debounced 150 ms. Changes reload the trace, seen state,
  statusline, questions, usage winbars, and (when a `diagnostics.<doc>.json` changes) that doc's diagnostics and the quickfix list.

## Keymaps (default prefix `<leader>z`)

| key | command | `<Plug>` |
|---|---|---|
| `<prefix>z` | `:Aic toggle`: in an aic buffer, back to the last code buffer; elsewhere, the last aic view | `(aic-toggle)` |
| `<prefix>t` | `:Aic history`: the history (trace) in this window | `(aic-history)` |
| `<prefix>q` | `:Aic questions`: the questions (compiler chat) in this window | `(aic-questions)` |
| `<prefix>d` | `:Aic docs`: pick a doc (newest first) or `+ new doc`; shown in this window | `(aic-docs)` |
| `<prefix>D` | `:Aic doc-new [name]`: new doc | `(aic-doc-new)` |
| `<prefix>s` (n, x) | `:Aic submit`: submit the current doc through a prompt template, with a preview (see [Submit](#submit)); with a visual range (in a doc), just those lines | `(aic-submit)` |
| `<prefix>S` (n, x) | `:Aic submit-now`: same, sent with `--now` (interrupts the running tool) | `(aic-submit-now)` |
| `<prefix>B` (n, x) | pick `build`, `plan`, `grill`, `optimize` (or yours), then the same preview: what the concept doc says and the code doesn't do yet; visual: the concepts on those lines (see [Build](#build)). `:Aic build[!] [TEMPLATE]` does it without the picker; `!` sends with `--now` | `(aic-build)` |
| `<prefix>p` | `:Aic prompts`: edit a prompt template or a compiler template (`compiler/NAME`; a built-in is copied to the project or user dir first) or make one | `(aic-prompts)` |
| | `:Aic preview`: reopen a prompt that was not sent (left, refused, or waiting for your answer to the worker's question); several: pick one (see [Submit](#submit)) | `(aic-preview)` |
| | `:Aic worker`: bring your tmux to the worker's window, the one that asks something first; outside tmux, how to attach to it | `(aic-worker)` |
| `<prefix>h` | `:Aic hold` | `(aic-hold)` |
| `<prefix>c` | `:Aic continue [msg]` | `(aic-continue)` |
| `<prefix>?` | `:Aic ask`: ask about the thing under the cursor (any buffer) | `(aic-ask)` |
| `<prefix>A` | `:Aic ask-template [name]`: pick the compiler template that questions and ask-at-cursor use (`ask` = the default; see [Compiler templates](#compiler-templates)) | `(aic-ask-template)` |
| `<prefix>w` | `:Aic what-if` | `(aic-whatif)` |
| `<prefix>b` | `:Aic blame`: the AI turn and change that wrote the line (see [AI blame](#ai-blame)) | `(aic-blame)` |
| `<prefix>a` | `:Aic attach`: pick the worker session (or auto); one with no window, which aic can't send to, is marked | `(aic-attach)` |
| `<prefix>e` | `:Aic diagnostics`: load the last compile into the quickfix list (no window: `:copen`/`]q` are yours) | `(aic-diagnostics)` |
| `<prefix>f` (n, x) | `:Aic fix`: ask the compiler for edits to the current doc that fix its diagnostics, then pick them in a float (see [Fixes](#fixes)); with a range, only the items about those lines. `:Aic fix!` shows the last proposal again | `(aic-fix)` |
| `<prefix>u` | `:Aic next-unseen`: show the history and go to the next unseen node | `(aic-next-unseen)` |
| `<prefix>U` | `:Aic usage`: context/cost per session, account quota, compact/reset (see [Usage](#usage)) | `(aic-usage)` |
| `<prefix>]` / `<prefix>[` | `:Aic next-touched` / `:Aic prev-touched`: next / previous AI run | `(aic-next-touched)` / `(aic-prev-touched)` |
| `<prefix>o` | `:Aic blame-show`: the line's turn in aigource | `(aic-blame-show)` |
| `<prefix>r` | `:Aic blame-lines`: every range of the line's turn, in the quickfix list (no window) | `(aic-blame-lines)` |
| `<prefix>g` | follow the anchor under the cursor, in any buffer (see [Anchors](#anchors)) | `(aic-follow)` |
| `<prefix>R` | `:Aic run [NAME ARGS...]`: what the project's `start` file can run, in a float; or run NAME directly (see [Run](#run)) | `(aic-run)` |
| `<prefix>T` | `:Aic touch [TARGET]`: what changing the concept (or the code) under the cursor touches (see [Explore](#explore)) | `(aic-touch)` |
| | `:Aic turn [N]`: what the AI did in its last turn (or turn N), by concept; pick one to go there and decide on it (see [What the AI did](#what-the-ai-did)) | `(aic-turn)` |
| | `:Aic accept`: accept every change that is in scope, as shown (same section) | `(aic-accept)` |
| `<prefix>/` | `:Aic find[!] [QUESTION]`: the concepts that answer a question (a model call) | `(aic-find)` |
| `<prefix>G` | `:Aic graph [TARGET]`: the code graph of what is under the cursor | `(aic-graph)` |
| `gt` (buffer-local) | `:Aic tests [TARGET]`: the tests that reach what is under the cursor | `(aic-tests)` |
| `gl` (buffer-local, aic docs) | the line's diagnostics in a float, as an LSP's `gl` shows them (only where there is no `gl` yet; an LSP's replaces it) | `(aic-line-diagnostics)` |
| `K` (buffer-local, concept docs) | `:Aic hover`: the concept on the line at a glance | `(aic-hover)` |
| `gr` (buffer-local, concept docs) | where the concept or `@NAME` is used: its code, tests and doc lines, in a picker (see [Language server](#language-server)) | |
| `<prefix>x` | `:Aic expand [CONCEPT]`: the model proposes the cursor concept's children from its code; pick them in a float (see [Expand](#expand)) | `(aic-expand)` |
| `<prefix>X` | `:Aic expand! [CONCEPT]`: the same, inserted at once (no float) | `(aic-expand-quick)` |

Other commands: `:Aic` (show the last aic view here), `:Aic concepts [NAME]` (the app's
first concept doc from its code: `aic concepts --doc NAME`, default `app`; a model call,
async, its progress in the statusline; then the doc shows in this window and `:w` indexes
it. Without NAME it stops when the project has a concept doc; the CLI refuses one that
exists), `:Aic help [TOPIC]` (the manual in this window, not a split; `<Tab>` completes
the topics), `:Aic doc [name]`, `:Aic compile`,
`:Aic chat <text>`, `:Aic prev-unseen`, `:Aic refresh`, `:Aic compact compile|ask|worker`,
`:Aic reset compile|ask`, `:Aic skill` (install the `aic-prompts` skill: run
`/aic-prompts` in the worker to turn requests you repeat into templates). `<Plug>(aic-open)`,
`(aic-compile)` and `(aic-prev-unseen)` also exist.

`<leader>a` is never mapped.

### Buffer-local keys

**Trace** (`aic://trace`, filetype `aictrace`):

| key | action |
|---|---|
| `<CR>` | on a turn, or a node with details (why, diff hunks, the rest of a long text, a tool's full input): show/hide them (showing marks it seen). On a hunk line or a node without details: jump to its file:line; with nothing to show or open: mark it seen |
| `gf` | jump to file:line of the node or hunk line (marks the node seen) |
| `gs` | on an Agent call (or a line of its subagent): show that subagent in its own view, `aic://agent/<id>`, at its tail and following it live (`<C-o>` comes back). On that view's first line: back to what started it |
| `za` `zo` `zc` … | normal folds (turns collapsed, details hidden; config `history_turns = 'open'` starts turns expanded); what you open or close survives new events |
| `]u` / `[u` | next / previous unseen node |
| `m` / `M` | toggle seen on the node / mark all seen |
| `a` / `W` | ask / what-if at cursor |
| `R` | re-resolve the session and reload everything |

Lines don't wrap. A line wider than the window ends in `…`, and the whole
text (the worker's message, your prompt, the tool's why) is in its details,
wrapped to the window: `<CR>` shows it. A tool's details also hold its full
input: the whole Bash command (under its description), an Agent's prompt,
other tools' arguments. The turn header
keeps its time visible and shows the whole prompt under it while the turn is
open. Resizing the window re-wraps.

Glyphs: `●` unseen, `○` seen, `✎` human save, `⇢` submit, `⏸`/`▶`
hold/release, `◆` end-of-turn text, `⇣` the worker's context was compacted
(`⇣ compacted 107k → 10k (manual)`, `AicCompact`). Only worker `tool` and
`text` nodes count as unseen. Seen state is saved to `seen.json` (tmp file + rename).

Subagents: an Agent call's details hold its prompt and then
`↳ <type> <id> · N calls · running|done|stopped · gs`, a fold of its own with
what the subagent did (nested subagents nest the same way). Those lines are
not inbox items: no `●`/`○`, `]u` skips them. An Agent call that has not
returned yet shows as `Agent: … ⋯ running` (it is in the trace only once it
returns).

**Docs** (`<root>/.aic/docs/<name>.md`, real files, shared by every worker
session): write as many as you like; `:Aic doc [name]` shows one (default: the
current doc, else the last one entered, else `spec`; completes names),
`:Aic doc-new [name]` makes one. The **current doc** is the doc in the current
buffer, else the last doc you entered: submit, ask, `:Aic compile`,
`<prefix>e` and the statusline act on it. Rename/delete docs as plain files.
- A doc compiles on `:w` only if its first line is `<!-- aic: compile -->`
  (`prompt=<template>` may follow, for the submit picker). New docs ask
  (config `new_doc_compile = 'ask' | true | false`; a doc made implicitly,
  e.g. the first `:Aic doc`, gets the marker unless it is `false`).
- A **concept doc** is `<name>.aic` (`:Aic doc-new name.aic` makes an empty one;
  see DESIGN.md "Concept programming"). It always compiles on `:w`, and `gd`
  on a concept line jumps to its code. It has filetype `aic` (registered by
  the plugin only for `.aic/docs/*.aic`; it needs `filetype plugin on` and
  `syntax on`, Neovim's defaults): concept names coloured by depth (`Function`,
  `Type`, `Statement`, cycling every three levels), `// note` as
  `Comment`, the `>` expand marker as `Special`, `{ field, … }` as
  `Delimiter` + `Identifier`. A level is the doc's own indentation unit (a
  tab, or its smallest indent; re-read on save) and a name runs up to `//`,
  `>` or `{`. Its ftplugin sets `commentstring=// %s`, `expandtab`,
  `shiftwidth=4` and indent folds, open in a new window (folds you close
  stay closed). `name.md` and `name.aic` both existing is an error for that
  name, not a silent pick; `:Aic doc-new name.aic` refuses when `name.md`
  exists. Ask answers (`P`, `F`, `S`) are never appended to a concept doc
  (they stay in `chat.md`). A `.md` still marked `concepts` is not compiled
  on `:w`: aic says to rename it to `.aic`.
- If a compile is already running, the backend queues one more pass of that
  doc (`aic: compile queued`; the statusline shows `compiling+queued`). When
  it finishes, the quickfix list (title `aic compile <doc>`, never opened) and
  inline `vim.diagnostic` (namespace `aic`) are updated, and a one-line
  summary is shown. Each doc has its own diagnostics.
- Anchors are highlighted, `gd` follows them and `<C-x><C-o>` completes them
  (see [Anchors](#anchors)).

**Questions** (`aic://questions`): shows `chat.md` followed by a `## You` line. Type
below it and press `<CR>` in normal mode to send with `aic ask`. The plugin never
writes `chat.md`; the view reloads when the backend appends to it, and keeps
what you've typed. Anchors in your input are sent as-is (the backend resolves
them); `gd`, highlighting and `<C-x><C-o>` work as in docs. Questions are
about the current doc (`aic ask --doc`).

**Code buffers** with AI blame: `]w` / `[w` go to the next / previous AI run
(see [AI blame](#ai-blame)).

**Ask / what-if float**: `q`/`<Esc>` close. Action keys are uppercase so
`y`, `p`, `f` and the other motions still work for copying from the float.
Every action closes the float first and acts in the window under it. `P`
appends the answer to the end of the current doc under `## Notes` (ask). `F`
adds it under `## What-if: <question>` (what-if). If the doc is open, the text
goes into the buffer and you save it yourself. In both floats:

- `S` appends the answer's first fenced code block (or the whole answer if it
  has none) under `## From compiler`, saves the doc, and opens the `selection`
  template's preview of those lines in the window under the float (`:w` sends).
  `S` appends once per answer (also after `:Aic last-answer`); pressing it again
  only says the block is already in the doc (select it and `<prefix>s`).
- `Y` yanks the same block (linewise) into the unnamed register.
- `gd` follows anchors in the answer; they are highlighted.

The footer lists the keys.

## Compiler templates

What the compiler is told for compile, ask, what-if and fix is a template too:
`aic/prompts/compiler/{compile,ask,whatif,fix}.md`, overridden by a file of the
same name in `.aic/prompts/compiler/` (project) or
`~/.config/aic/prompts/compiler/` (user). Format and variables: PROTOCOL.md
"Compiler templates". `:Aic prompts` lists them as `compiler/NAME`. Its
`+ new compiler template` starts from a copy of the current `ask` or
`compile` template.

- **Ask styles**: any template with `task: ask` (for example `eli5`, or
  `critique` with `model: opus`). `:Aic ask-template` (`<prefix>A`) picks one
  for the questions view and ask-at-cursor, and the questions footer shows it
  (`## You  template: eli5`). What-if always uses `whatif`.
- **Per-doc compiles**: `<!-- aic: compile=plan -->` compiles that doc with
  template `plan` (`task: compile`), for example a plan reviewed for missing
  steps instead of checked against the worker. The diagnostics format stays
  the same.
- A template places the data but never drops it: whatever it leaves out
  (doc, activity, …) is appended after it.
- Whenever a compile used a template that is not the built-in `compile`, the
  compile notice names it (`aic compile notes [plan, user]: …`), also when
  Neovim starts. A project one that hides your user template of the same name
  says `shadows user`. A project template you didn't write is worth a look.
  The hook refuses the worker's writes there, but a shell can always find a
  way.
- A project template's `model:` is ignored and its `@anchors` stay inside the
  project. Put a template in `~/.config/aic/prompts/compiler/` for those.
- `aic compile --print` (also `ask`, `fix`) shows the exact prompt without
  calling the compiler.

## Fixes

The compiler only suggests. `:Aic fix` (or `<prefix>f`) is the one place where
you ask it to write the change, and even then it writes nothing itself. It
proposes edits to the current doc that resolve that doc's diagnostics, and you
pick which ones aic applies to your buffer. The compiler sees your unsaved text.

```
( ) 1. Name the exception that fetch retries on  doc:4
      [incoherent] 'errors' is vague: which errors are retried?
      why: src/retry.py:7 catches only IOError.
(•) 2. Describe exponential backoff instead of 1s  doc:5  overlaps 3
( ) 3. Drop the wait line  doc:5  overlaps 2
(✓) 4. Title it  doc:1  applied
( ) 5. Say what happens after the last try  doc:6  stale: its text is no longer in the doc

– not a doc fix: #6 the code raises instead of returning None — the worker is wrong here
```

| key | action |
|---|---|
| `<Space>` / `x` | pick / unpick the fix under the cursor. Fixes that change the same text work like radio buttons: picking one unpicks the others |
| `<Tab>` | show / hide its edits as a diff |
| `a` | pick every fix that can be picked (no two that overlap); again: pick none |
| `<CR>` | apply the picked fixes to the doc buffer and show it: all or none, in one undo step (`u` undoes them all). Nothing is saved |
| `q` / `<Esc>` | close (`:Aic fix!` reopens; picks are kept) |

- Some fixes can't be picked, and the list says why:
  - stale: its text changed since the proposal (ask again with `:Aic fix`)
  - its text is already in the doc (for example, applied before a restart)
  - its alternative N is applied
- `doc:N` and `@@ line N` show where the text is now, not where it was when
  the compiler proposed it.
- Applied fixes stay marked, also after you edit their text or undo them
  (`u`): a fix is never applied twice. To get an undone one back, run
  `:Aic fix` again.
- The diagnostics a fix resolved are hidden (inline and in the quickfix list)
  until the next compile, which reports them again if they still hold.
  Undoing doesn't bring them back.
- Items the compiler would not fix in the doc (the worker is the one that is
  wrong, or it proposed nothing) are listed at the bottom with the reason.
- Proposals are made by the compile session (env `AIC_FIX_MODEL`, default the
  compile model). One `:Aic fix` costs about one compile.

## Submit

`<prefix>s` (`:Aic submit`, a range in a doc for just those lines):

1. Picker of prompt templates (`aic prompts --json`): `[source] name — description`
   (source first, `overrides built-in` when a project/user template shadows
   one; the description is capped, so it can't push the source out of view).
   First the doc's marker `prompt=`, then the template last sent for this doc,
   then the rest by name; broken templates last, with their error.
2. A template that asks for input (`{{input}}`) prompts for it (`vim.ui.input`).
3. `aic render --json` → the **preview** (`aic://preview`) opens in the current
   window: line 1 is the header that will be **typed** as you, the rest is the
   **pasted** body; a virtual line between them says where it goes (`to "Fix the login"
   (1a2b3c4d)`, `to a new claude`) and `queued` or `send now`.
   Edit anything. Each digit, `@`, `\` or invisible character (zero-width,
   bidi, Unicode tags…) in the header is highlighted, non-ASCII ones get a
   `⟨U+…⟩` label, and `:w` refuses (the backend checks again). Editing the
   body doesn't change what is recorded as sent for the doc (a `marks_sent`
   template records the doc as rendered).
4. `:w` sends exactly what you see (`aic submit --rendered`) and returns to the
   buffer you were in; on an error the preview stays, and says why. It can't be
   edited while it is being sent, and a second `:w` is ignored. The keys mapped
   there are `<C-g>`, who gets it, and `<C-t>`, when the template has `{{tests}}`
   (see [Build](#build)).

**Leaving the preview** (`<C-^>`, `:b`, `<prefix>z`) sends nothing and keeps it as a
draft, with your edits and its target. `:Aic preview` reopens it; with several unsent
prompts it is a picker, latest first. At most 10 drafts are kept (the notice names the one
dropped), in this Neovim only. `:q`, `:x`, `ZZ`, `:wqa`... do not quit while one has words of
yours, was refused, waits or is being sent: they show it instead, as Neovim does for a file
with unsaved changes. `:q!` and `:qa!` quit and drop them. One you left as it was rendered goes
without asking.

**While the worker asks something** (a permission, a question), nothing is typed into its
dialog. The preview closes, one notice says what is asked, and the prompt goes out by itself
once you answered in the worker's window, which `:Aic worker` shows. The same when its input
box has a text you were writing: aic never types over it. The statusline says
`1 waiting`. Several prompts for one session go in the order you sent them; those for another
session don't wait. `:Aic preview` on a waiting one stops the wait and opens it again, unless
it went out meanwhile, which it then says.

A prompt goes to the session its preview names (the one attached when it opened, or the one
you picked), or nowhere:

- That session still runs: `:w` sends to it, even if you attached another one since.
- There was none: `:w` starts one (`aic start`: `claude` in a tmux window of its own, never in
  front of you), says so, then sends, also when it first asks whether you trust the folder:
  answer that, and the prompt follows. If one turns out to be running already, nothing is sent yet.
- It stopped running: nothing is sent yet.
- `<C-g>` picks another: one of those running here that have a window, or `+ a new claude`, one more for an
  independent task; the attached one stays attached. A put back can't change: only the session
  that made the edit can undo it.

In those last two cases the preview stays, and a notice and a line in it name where
a second `:w` sends it: another session running here, or a new one. It holds for that session
only: if it stops too, you are asked again. A prompt with a diff of what the first session
was last sent is refused for another: attach that one and render it again. A put back (see [What the AI
did](#what-the-ai-did)) is never sent to another session, as that one did not make the edit;
the text stays in the preview.

### Build

`:Aic build [TEMPLATE]` is a submit with a template that takes concepts
(`{{concept}}`): `build` (the default), `plan`, `grill`, `optimize`, or a
project/user one; `<Tab>` completes them. `<prefix>B` opens a picker of them
instead: the one last used first (else `build`). In a concept doc with no
range it sends every **pending** concept (PROTOCOL.md "Concepts", Build): to
build, mismatched, or changed since the code last matched it; with a range
(visual), the concepts those lines belong to, pending or not (`optimize` needs
one; a `{ fields }` or `//` line is its concept's, blank lines select nothing),
also when the doc changed since its last compile, which a notice says.
From a code file or another buffer it uses the project's concept doc: the
only one, or the one whose index maps that file, else it asks. `!` sends with
`--now`, as `<prefix>S`. Picking one of them in the `<prefix>s` picker does
the same. Before rendering it refuses, in one line, with unsaved
changes in the doc (`:w` first: the build is made from the compile of the
saved doc). With no worker the preview opens all the same, and its `:w` starts
one (see [Submit](#submit)). The CLI refuses when the doc changed since its last compile (with
no range), while it compiles, and when nothing is pending. A template of yours
that sends several concepts without `{{several}}` in it is named in a notice
(its words may say "this concept").

`plan` and `grill` let the worker rewrite the concept doc: the preview's banner
says `the worker may rewrite <doc>.aic for this request` (and names the
template when it is yours, not the built-in), the send is refused while the
doc has unsaved changes, and the send's notice gives the full path of the
backup aic made first (in `~/.local/state/aic/`, guarded like the docs; out of
the worker's reach only with Claude Code's sandbox on). Once active, the worker
decides when to write, within 3 hours, until the turn that writes ends. While
the grant waits for its prompt or is live the statusline shows `✎<doc>`; only
the worker's Write/Edit of that one file go through, never a shell command,
until a turn that wrote it ends; `:Aic grant-end` (`aic grant --end`) ends it
at once (PROTOCOL.md "Write grants"). When the file changes on disk,
the doc's buffer reloads if it has no unsaved changes (one undo step, whatever
your 'undoreload': `u` brings your version back; the same text is not
reloaded, so an undo-step hook that put it in already is left alone), and otherwise is never touched:
one warning, `:e!` takes the file, `:w` writes yours over it. `K` on a pending concept says
`pending build` (and `sent HH:MM` when a build sent it as it reads now).

In the preview of a template with `{{tests}}`, the line under the header says
`tests on` or `tests off`, and `<C-t>` swaps the sentence (`Add tests for each
change.` / `No tests, unless absolutely necessary.`) where it still reads as
rendered, keeping every other edit; edited away, it says so and changes
nothing. The choice that is sent becomes the project's default.

Templates: PROTOCOL.md "Prompt templates". `:Aic prompts` lists them (+ new
template from a skeleton); built-ins are read-only, so picking one copies it
to `.aic/prompts/` or `~/.config/aic/prompts/` (same name overrides it).

## Anchors

Anchors follow PROTOCOL.md "Anchors". An anchor starts with `@` at the start
of a line or after whitespace or one of `( [ { " ' ,` (so `a@b.com` is not
one). Trailing `.,;:)]}` is not part of it. Paths are relative to the project
root; a path anchor only counts if the path exists.

| anchor | `gd` / `<prefix>g` |
|---|---|
| `@path/file.ext` | open it (in the current window) |
| `@path/file.ext:42` | open at line 42 |
| `@path/file.ext:10-20` | open at 10, visually select 10-20 (`'<` `'>` set) |
| `@path/file.ext:symbol` | open at the first definition-ish match (`function symbol`, `def`, `class`, `const`, `let`, `symbol =`, `symbol(`), else any word match |
| `@path/dir/` | `:edit` the directory (netrw/oil) |
| `@/abs/path…` `@~/path…` | the same forms, outside the project |
| `@diff` / `@diff:path` | `git diff HEAD [-- path]` in a scratch `diff` buffer |
| `@staged` | `git diff --cached` in a scratch `diff` buffer |
| `@log` / `@log:path` | text from `aic anchor --json` in a scratch `git` buffer |
| `@show:REV` | same (`git show REV`) |
| `@turn:N` / `@turn:last` | open the trace on that turn's header |

- `gd` is buffer-local in docs, questions and the answer float; off an anchor it
  calls the `gd` mapping that was there before (e.g. an LSP one), else the
  normal `gd`. `<prefix>g` works in any buffer.
- Valid anchors are highlighted with `AicAnchor` (default link `Underlined`),
  refreshed on edits and scrolling (debounced): the whole buffer under 2000
  lines, else the visible lines. The questions buffer always highlights only the
  visible lines ±50.
- `omnifunc` (docs and questions) completes after `@` with `<C-x><C-o>`: project files and
  directories (`git ls-files -co --exclude-standard`, else a walk capped at
  5000 entries skipping `.git` `.aic` `node_modules`), `diff`, `diff:<path>`,
  `staged`, `log`, `log:<path>`, `show:HEAD`, `show:HEAD~1`, `turn:last` and
  `turn:N` for turns in the trace. Prefix matches come first, then substring matches.
  In a concept doc the same list also comes through your completion plugin, as you type
  (see [Language server](#language-server)).

## Usage

Reads `<session>/usage.json` (watched with the other session files) and the
account quota from `aic usage --json` (PROTOCOL.md "Usage"). The quota is
fetched asynchronously at most once a minute while an aic view is visible, plus
shortly after `usage.json` changes; a `null` quota is simply not shown.

**Winbars** (set buffer-locally when a view is shown, so they go away with it;
cached strings, no IO while drawing; `winbar = false` turns them off). Each
view shows the session behind it:

| view | example |
|---|---|
| doc | `compile · sonnet  ctx:[####------] 82k/200k (41%)  12 runs  $1.20` |
| trace | `worker · sonnet  ctx:[##--------] 36k/200k (18%)  turn 21` (window unknown: `worker · sonnet  ctx 107k (?%)  turn 21`) |
| questions | `ask · opus  ctx:[######----] 126k/200k (63%)  9 turns  $2.85   5h:57% wk:15%` |

- Model names drop `claude-` and the version (`claude-opus-5-5` → `opus`).
- The bar is 10 cells, followed by tokens used / window size and the percent;
  all of it uses `AicUsageOk` (< 70%), `AicUsageWarn` (≥ 70%) or
  `AicUsageHot` (≥ 85%). Until the window size is known (learned on the
  session's next call) only the tokens show, with `(?%)`.
- The questions winbar appends the account quota: `5h`, `wk`, then scoped buckets
  (`fable:3%`) only when above 0% or active. A quota older than 15 minutes is
  prefixed with `~` and dimmed.
- Before a session has made a call: `compile · (no session yet)`.

**`:Aic usage`** (`<prefix>U`) opens a float with one block per session
(model, ctx line such as ``- ctx `[####------]` 82k / 200k (41%)`` or, window
unknown, `- ctx 107k / ? (?%): the window size is learned on its next call`,
runs/turns, cost, `compacted from`), the
account quota with reset times (`resets in 3h30m`, `6d7h`) and its age, and a
"last calls" table (newest first, at most 15 across compile + ask: time,
session, note, in / cache_read / cache_write / out tokens, cost). It
re-renders when `usage.json` changes. Keys:

| key | action |
|---|---|
| `c` / `C` | compact the compile / ask session (`aic compact compile\|ask`) |
| `w` | compact the worker (`aic compact worker`: types `/compact` into its tmux pane as you) |
| `r` / `R` | reset the compile / ask session (`aic compact … --reset`) |
| `q` / `<Esc>` | close |

Each action asks yes/no first, runs in the background (the footer shows
`compacting…`), notifies the one-line result and re-renders; the float stays
open. `:Aic compact compile|ask|worker` and `:Aic reset compile|ask` do the same
without the confirmation (reset only applies to the compiler sessions).
Compacting asks the compiler session for a handoff summary and continues in a
fresh session seeded with it; resetting starts fresh with no summary. Compacting
the worker runs its own `/compact`; the backend refuses (shown as an error) when
a dialog is open or the pane is not the worker's.

**80% hint**: when the compile or ask session's context crosses 80%, aic
notifies once per session (again only after it drops below and crosses again),
e.g. `aic: ask context 82% — <leader>zU then C to compact`. It never compacts
on its own.

## Statusline

`require('aic').status()` returns a cached string, e.g. `aic 3● 2E held`
(unseen count, compile errors, `held`/`compiling`/`no-worker`, `✎flask` while
the worker may rewrite that concept doc, `3 concepts · 1 outside`: what its
last turn touched, see [What the AI did](#what-the-ai-did)). It returns `""`
when aic is inactive and never does IO. While aic calls the model (a compile
on `:w`, an ask, a fix...) it says what the call does now, e.g.
`aic compiling flask · 12s · Read auth.py`. `1 waiting`: a prompt that is sent once you
answer the worker's question (see [Submit](#submit)).

**Live progress** (`live = true`, the default): the same line, with the model
and the text or thinking streaming in, is echoed in normal mode while the call
runs, then its summary once (`aic: Finished compile flask in 3.4s · 12.4k in /
380 out · cache 9.1k · $0.02`, kept in `:messages`). No window is opened.
It reads `.aic/progress/` (PROTOCOL.md "Progress"), so calls started from a
terminal in the project show too. `live = false` keeps only the statusline.
Highlights: `AicLive`, `AicLiveText`, `AicLiveDone`.

lualine:

```lua
sections = { lualine_x = { function() return require('aic').status() end, 'filetype' } }
```

## Explore

`:Aic touch`, `:Aic graph`, `:Aic tests` (`gt`) and `:Aic find` show the
CLI's own text (`aic touch|graph|tests|find --json --color always`, its
`text`) in one float: the same layout and colours as in a terminal, token by
token (file, `:range`, function, `GET`/`POST`, URLs, status codes, `L12`,
data, `ok`/`mismatch`), its ANSI colours turned into highlights and every
other control character dropped.

What they act on, with no argument:

- **In a concept doc** (`.aic/docs/<name>.aic`): the concept on the cursor
  line (on a `{ fields }` line its concept, on a `//` line its owner), its
  path read from the buffer's indentation, so unsaved lines above it don't
  matter. A line the index doesn't know yet says so (`:w` indexes it).
  `:Aic graph` on a blank line: the whole graph.
- **In a code file**: `file:line`, resolved by the CLI: touch, the concept
  whose code holds that line (several: pick one with `vim.ui.select`; none:
  one line naming the unit); graph and tests, the unit at that line (a
  method, not its class; a nested function's enclosing one). Between
  definitions, `:Aic graph` says so and shows the whole graph. With several
  concept docs, the one whose index has code in the file, else all of them.
  The CLI reads the file on disk: with unsaved changes, or when the file
  changed on disk since the buffer read it (the worker's edits; aic never
  reloads the buffer), the cursor line is mapped to the disk's line (a diff
  of buffer and file); on a line only the buffer has, the nearest one above
  it, and it says so ("unsaved changes" / "the file changed on disk: showing
  what is on disk").
- **In the float**: what is under the cursor.

With an argument, the names the CLI takes: `:Aic touch limit_failures`,
`:Aic graph notes/share`, `:Aic graph auth.py:login`, `:Aic tests
auth.py:142`. A name that is both a concept and a unit shows the concept and
says so. They complete from the index and graph files (no subprocess): touch
the doc's concept names and paths, graph and tests those and unit ids.

`:Aic find where are failed logins counted` (no quotes; no argument asks):
one model call, 6-8 s, async; the statusline and echo area show it working
("aic: finding flask · sonnet-5-5 · Read auth.py"). A second find while one
runs is not started (it says so; the running one opens when done). Its result
opens when it arrives, or, if you are typing then, `:Aic find!` shows it;
`:Aic find!` shows the last result again without a call.

A touch, graph or tests result that arrives after you asked for another, went
to another window or buffer, or closed the float it was for, is dropped; one
that arrives while you type is announced, not shown. A new result replaces
the content of an explore float already open (`<BS>` goes back) rather than
opening a second.

The float (sized to its text, long lines wrap with their indent):

| key | action |
|---|---|
| `<CR>` / `gd` | go to the thing under the cursor (the nearest on the line): `auth.py:135-155` its line, `auth.py:login` its definition, `L17` or a concept path its doc line, a template or file the file. The float closes, it opens in the window underneath, `<C-o>` comes back |
| `t` / `r` / `gt` | touch / graph / tests of the concept or unit under the cursor, in place of the content |
| `K` | the hover of the concept under the cursor |
| `<BS>` | back to the previous content, cursor where it was |
| `Q` | every location shown into the quickfix list (not opened) |
| `q` / `<Esc>` | close |

**`gt`** is mapped buffer-locally in concept docs and in the files aic's scan
reads (in the project, not under a hidden or generated dir, at most 200 kB),
never elsewhere, never over your own `gt`, and not with `keymaps = false`. A
count (`2gt`) is Neovim's tab page `gt`. `gT` is untouched. A test's `gt`
lists the app code it reaches.

**`K`** (concept docs only; code files keep their LSP `K`, visual `K` is
untouched; in a concept doc it is aic's even over a global `K` of yours, as
that `K` means nothing there, and over the one an LSP plugin maps): the
concept on the line, like an LSP hover: beside the cursor
where there is room (at most 75% of the columns, 50% of the lines), the
cursor stays in the doc, a move closes it, a second `K` (in the doc or the float) enters it (`<CR>`/
`gd` jump, `t`/`r`/`gt` open the float, `q`/`<Esc>` close). It shows the
concept's path and status, its `// comment` and its diagnostics' messages as
markdown (inline code, emphasis, lists, links with their target dimmed after
them; markers concealed), then touch
and the graph without the line that repeats the concept, ruled apart. It
opens at once with what aic's index has: status, comment, messages, `code:`,
`shares code with:` and `tests:`. One `aic hover` call, async, then adds the
rest (the graph) in the same window, which grows down (up, when it is above the
cursor). If you entered the hover or moved on meanwhile, the answer is dropped;
if the call fails, what is shown stays. A
pending concept (see [Build](#build)) has the CLI's `pending build[, sent
HH:MM]` under its status. No code yet: its status, that line and its comment only. A new line: its comment and "not
indexed yet, :w".

## Language server

A concept doc has a language server, `aic`, so completion, references, code
actions, symbols and checks work with the keys and plugins you use for code.
It runs inside Neovim: no process of its own, no model call. It reads the buffer
as it is now and the index of the last compile. It never edits the doc and sends
nothing by itself. `lsp = false` in `setup()` turns it off.

**Completion**, through your completion plugin's LSP source:

| where | what it offers |
|---|---|
| after `@` (also in a note) | the doc's settings with their values, then what [Anchors](#anchors) completes: files, `diff`, `turn:N`... |
| inside `{ }` | the field names of the doc's other `{ }` lines |
| a line's name | the app's code that no concept covers yet (with what it does), then the names the doc already has |
| anywhere else | nothing |

**`gr`**: where the concept on the line is used: its code, then its tests, then
the other doc lines with the same name. On an `@NAME` or a key under `settings`:
the setting, then the lines that use it. Pick one (`vim.ui.select`) and it opens
in the current window; `<C-o>` comes back. No quickfix window, no split.

**Code actions** (`gra`, or your own key), on a line or a selection. Nothing
runs until you pick one:

- `Build NAME (code: 2, tests: 16, shares code with: 3)`: the usual preview
  (see [Build](#build)); `:w` there sends it. A concept the index does not have
  says `(not compiled yet)`.
- `Expand NAME from its code (asks the model)`: `:Aic expand` (see
  [Expand](#expand)); one concept that has code.
- `Show the tests that reach NAME (16)`: `:Aic tests`, when there are some.
- On a concept the AI's last turn touched, the decisions on that change (see
  [What the AI did](#what-the-ai-did)).

**Symbols** (`gO`, or your picker): the doc's tree, each concept with its status.

**Checks**, as you type: warnings with the source `aic check` (not a command),
plain rules about the text. What the code does is still the compile's to judge,
on `:w`; its diagnostics are kept apart.

| it warns about | why |
|---|---|
| the same name twice under one parent | two concepts with one path; it names the other line |
| an `@NAME` (outside a note) that is no setting and no anchor | nothing to jump to or to check it against: a typo, or not under `settings` yet |
| an indentation that matches no level above | the line's parent is not the one it looks like |
| tabs and spaces mixed in the indentation | the levels depend on the tab width |
| a `{` with no `}` on its line | a shape is one line |

**Keys**: in a concept doc `gd`, `K` and `gt` stay aic's when a plugin maps them
as a language server attaches (lsp-zero does), where aic had set them. `gr` is
aic's there too. `keymaps = false` maps none of them.

## What the AI did

The concept doc is the map of the last turn, while the worker runs and after:
each concept it touched has a mark at the end of its line. The edits of the
subagents it started count too. It only looks: the worker is never held or
interrupted, and the doc's text does not change.

| mark | meaning | highlight |
|---|---|---|
| `+12 -3` | in what you sent through aic (`:Aic build`...) | `AicTurnIn` (DiagnosticOk) |
| `+12 -3 near` | around it: callers, shared code, templates | `AicTurnNear` (DiagnosticInfo) |
| `+12 -3 outside` | not what you asked for | `AicTurnOutside` (DiagnosticWarn) |
| `+12 -3 ? can't tell` | aic can't place the edit (as with no readers engine) | `AicTurnUnsure` (DiagnosticHint) |
| `+12 -3`, dim | the turn had no send through aic, so nothing is judged | `AicTurnNone` (Comment) |

Then ` ✓` when you accepted it (`AicTurnDone`), ` ↩ sent back` when you asked to put it
back. A new turn takes nothing away: what you decided neither to accept nor to put back stays
marked until you do, or until its lines are gone. Where a session has two marks on one concept, each
names its turn (`+4 -1 t4 +12 -3 t7`). `put back declined`: you asked to put it back, that turn
ended, and the lines are still there: decide again (accepting all leaves it out). What a session
left undecided when it ended stays too, for a week: accept it, ask, or see the diff; it can't be put back,
as only that session could.
With several claudes running here, what each did shows: a mark ends with a short name of its
session (`+12 -3 near [Export as]`), the picker and the decisions have its full title, and a concept two of
them touched has two marks; what you decide goes to the session that made the change, whichever is attached.
The marks follow the concepts, by name, as you edit the doc. A code file
with edits outside what was asked shows each as an INFO diagnostic (source
`aic turn`). Nothing opens and the cursor stays where it is.

**Decide** with code actions (`gra`, or your own key), on a marked concept or
on an edited line of a code file:

- `Accept NAME (+12 -3)`: only noted for you; `Undo accepting` takes it back.
  An outside change you accept counts as in from then on. If the AI edits that
  concept again in the turn, it is to be reviewed again.
- `Put back NAME... (asks the reason, then the preview)`: asks the worker to undo
  that one change. You type why (nothing goes on without it), then see the prompt in the
  usual preview: `:w` sends it, queued, leaving it sends nothing. It goes in the same turn as
  whatever else runs, and what it undoes counts as asked for.
- `Ask about this change to NAME (separate AI)`: asks a read-only copy of the worker,
  with all its context, while the worker goes on. The question line opens at once; what it
  costs shows over it a moment later: `reuses the copy made in this turn`, or `loads ~33k
  tokens`: a new copy reads the worker's whole context once, and answers until the worker's next turn. In the answer: `A`
  accept, `B` put back, `F` ask more, besides the usual keys (see [Submit](#submit)).
- `Show the diff of NAME`: each edit as it was made, and by whom.
- `No AI change to decide on here (N elsewhere: :Aic turn)`: what the menu says on a line with none;
  picking it lists them.

`:Aic accept` accepts at once every change still to be decided that is in scope, up to the
edits you were shown; one that moved since is skipped and named. `outside`, `near` and
`can't tell` ones are never accepted this way.

`:Aic turn [N]` lists the turn's concepts and the code no concept has, outside
ones first (with several in scope, `Accept all N in scope` before them; no N: the last turn of
every session, and what is still to be decided from the ones before). Pick one: it goes there and offers the same decisions, also with
`lsp = false`. What aic can't know (edits only seen after a Bash call, no index
yet) is said in a notice.

Code files get their actions from a small server, `aic review`, attached once the last
turn edited them: code actions only, beside your language server, and without
the `LspAttach` event, so no plugin maps keys for it. `aic turn` runs in the
background, one at a time, only after an edit and only while a concept
doc or an edited file is loaded.

## Expand

`:Aic expand` (`<prefix>x`) on a concept line of a concept doc, or `:Aic
expand NAME` (completes the doc's concept names, like touch): the model
proposes that concept's children, one level down, from its code (`aic expand`,
async; the statusline and echo area show it working). The proposal opens in
the fix float: `<Tab>` shows the lines, `<CR>` inserts them under the concept
(after its last child and its `//` lines, one indentation step deeper, at the
doc's own step) in one undo step, and leaves the buffer modified: `:w`
compiles as always, `u` takes them out. `q` closes it and changes nothing. A
child with more beneath it gets ` >`; the concept's own `>` stays (it is
yours: delete it when you like, as the CLI does).

`:Aic expand!` (`<prefix>X`) inserts the proposal when it arrives, with one
notice (`… 2 lines inserted in flask (unsaved: :w compiles; u undoes them)`).
It does not when the lines it goes under changed meanwhile (then the float
opens, marked stale), when you are typing or the doc is no longer open (a
notice says how to get it: the proposal is cached, so that costs no call).

The last proposal per concept is kept (in aic's state dir, `~/.local/state/aic/`) and
reused, with no model call, while the concept's line, note, children and the
code it maps to are unchanged; the float says when it comes from there. To ask
the model again anyway: `:Aic expand --fresh` (also `:Aic expand! --fresh`).

Refused in one line, no float: not in a concept doc and no name given; a line
with no concept; a line the index doesn't know yet (`:w` first); a concept
line changed since it was saved, or since its last compile; a concept with no
code yet (`nothing to expand: … has no code; build it first`); an expand of
the same concept already running.

**After a worker's turn**, the concept docs recompile by themselves when the
turn changed files (with `aic watch` running, which `:Aic`, every send
and an open concept doc with a live session start; `auto_compile = false` or `.aic/settings.json` `{"auto_compile":
false}` turns it off). The statusline shows it compiling, the diagnostics and
quickfix list update as after `:w`, and one notice says what the turn built,
from the index: `aic: after the worker's turn, flask: 2 built, 1 still to
build`. It compiles the saved file: with unsaved changes in the buffer the
notice says they are not in it.

## Highlight groups

All are defined with `default = true` links, so you can override them:
`AicUnseen` `AicSeen` `AicTurn` `AicPrompt` `AicTime` `AicTitle` `AicWhy` `AicHunk`
`AicHuman` `AicSubmit` `AicHold` `AicCompact` `AicText` `AicError` `AicAnchor`
`AicUsageOk` (Comment) `AicUsageWarn` (WarningMsg) `AicUsageHot` (ErrorMsg) `AicLive` (Identifier) `AicLiveText` (Comment) `AicLiveDone` (MoreMsg).
`:Aic run`: `AicRunName` (Function) `AicRunArg` (Type) `AicRunDefault` (Constant) `AicRunChoice` (String)
`AicRunDesc` (Comment) `AicRunRunning` (DiagnosticOk) `AicRunMark` (Special).
Explore float and hover (aic's terminal colours by meaning): `AicExploreHead` (Title: `code:`, `calls:`)
`AicExploreName` (Function: symbols, a concept's own name) `AicExploreDim` (Comment: paths, asides)
`AicExploreRef` (Number: `:135-155`, `L12`, `->`) `AicExploreOk` (DiagnosticOk: ok, 2xx)
`AicExploreWarn` (DiagnosticWarn: to-build, 4xx) `AicExploreBad` (DiagnosticError: mismatch, 5xx)
`AicExploreData` (Constant: `table:notes`) `AicExploreMethod` (Keyword: GET) `AicExploreUrl` (String)
`AicExploreParam` (Special: `<int:id>`) `AicExploreFile` (Directory: file paths); hover markdown `AicHoverKey` (Title) `AicHoverCode` (Special)
`AicHoverBold` (@markup.strong) `AicHoverEmph` (@markup.italic) `AicHoverLink` (Underlined) `AicHoverUrl` (Comment)
`AicHoverRule` (FloatBorder).
`AicTurn1`…`AicTurn8` are colours (aigource's blame palette), also `default = true`.

## AI blame

Every line an AI wrote shows it, in any file of a git repo (`buftype` empty;
a symlink counts as its target, in the target's repo) where Claude Code has
transcripts, with or without an aic session: its **line number** takes the colour of the
turn that wrote it (`number_hl_group` `AicTurn1`…`AicTurn8`, the turn's slot in
aigource's palette, the same colour aigource's structure screen draws), and
the cursor line's blame text says `◆ <what the agent said before the change> ·
<when the change was made>`: the first line of its comment, as in the detail
float (one prompt often drives many edits), or the turn's prompt when the
agent said nothing. Lines no AI wrote (or that you changed since) keep gitsigns' git
blame. gitsigns keeps the sign column.

**Engine.** [aigource](../../aigource/README.md#serve) replays the repo's
Claude Code transcripts. A root gets a server only when it has some, found as
aigource finds them: `~/.claude/projects/<slug>` (or under
`$CLAUDE_CONFIG_DIR`), the root with every character but `A-Za-z0-9` as `-`,
or a `<slug>-…` dir holding a transcript whose `cwd` is below the root (those
dirs are read off the main loop, and a rejected one again only once its
mtime changes). A root
without, or a dir in no repo, is asked again on `BufEnter` 30 s later at the
earliest, so a first session or a `git init` shows up without a restart. The
plugin connects, per repo root (git toplevel, real path), to `aigource --serve`'s socket in Linux's abstract namespace
(`\0aigource/<sha1(root)[:16]>`, the prefix `$AIG_SOCK_NS` when set),
through `vim.uv.pipe_connect2` (it passes the name's length, so the leading
NUL works; `pipe_connect` refuses it). No server: it starts `aigource
--serve -r <root>` (option `aigource`, default `aigource` on `PATH`) and asks
again 50 ms … 1 s apart. A `handover` (an `aigource -a` GUI taking over) waits
up to 30 s for the new host without starting one; a plain disconnect (the GUI
exited) starts a server again. A missing binary gives one notice and turns AI
blame off. The first open of a repo waits for aigource's replay (~10 s on a
big history); meanwhile the server answers `building` and nothing is drawn.

**Per buffer.** `blame` is asked on `BufReadPost` (and `BufWinEnter` for a
buffer not seen yet): the file as the build read it (`text`), its runs, the
changes and turns they name. Your unsaved edits shift the colours: every
change (typing, undo, an RPC edit such as undograft's, a reload) maps the
buffer against `text` with `vim.diff`, 150 ms after the last; lines you added
or changed get none. A file without AI lines keeps no base and maps nothing; a
buffer over `blame_max_lines` lines (default 50000) drops its colours, with
one notice. `BufWritePost` and `FileChangedShellPost` send `saved`;
a `changed` push from the server (after its next build) fetches the named
loaded buffers again, replacing the base, and refreshes gitsigns' cursor-line
blame. Colours are drawn within 200 lines of what each window shows.

`]w`/`[w` are buffer-local (only with `keymaps = true`); the `<prefix>` keys
are aic's global ones.

| key (blamed buffers) | |
|---|---|
| `]w` / `[w`, `<prefix>]` / `<prefix>[` | next / previous AI run (lines of one turn in a row) |
| `<prefix>b` | float from aigource's `detail` for the line: the full prompt, tool, agent, when the change and the prompt were made, the agent's comment and the change's diff (a stale rev fetches the blame again and asks once more; a host without `detail` gives what the blame has) |
| `<prefix>o` | show the turn and file in aigource's structure screen (`focus`). With a headless server it starts `aigource -a -r <root> --structure icicle::<file>`, which takes the socket over once its replay is built; the plugin then sends the focus again, selecting the turn |
| `<prefix>r` | the quickfix list: every range of the line's turn in every file (`turn_lines`; lines as the files were read at the build). No window opens |

**gitsigns setup.** Turn the cursor-line blame on and let `aic.blame` format
it; the functions fall back to gitsigns' default when aic isn't there:

```lua
local function blame_text(nc)
  return function(username, info)
    local ok, blame = pcall(require, 'aic.blame')
    if ok then
      return blame.format(username, info)
    end
    local key = nc and 'current_line_blame_formatter_nc' or 'current_line_blame_formatter'
    local fmt = require('gitsigns.config').schema[key].default
    return { { require('gitsigns.blame_formatter').expand_string(fmt, username, info, { self_author_text = 'You' }),
      'GitSignsCurrentLineBlame' } }
  end
end
require('gitsigns').setup({
  current_line_blame = true,
  current_line_blame_formatter = blame_text(false),
  current_line_blame_formatter_nc = blame_text(true),
})
```

`require('aic.blame').format(username, blame_info)` reads the current buffer
at `blame_info.final_lnum`; a line no AI wrote gets gitsigns' default text
through its own expander (`gitsigns.blame_formatter`, an internal module;
` author, ago - summary ` if it moves). gitsigns draws no cursor-line blame in
an untracked file, so there aic draws the same text itself (eol virtual text,
cursor line, not in insert mode; checked again on `:w` and on gitsigns'
`User GitSignsUpdate`, so a `git add` hands it back to gitsigns). Without gitsigns, the colours, keys and
float still work.

## nvim-ufo

The trace buffer uses its own `foldexpr`. If `ufo` is loaded, it is detached
from the trace buffer before the trace is first shown. aic never loads a lazy
`ufo` itself. If `ufo` (or anything else) still changes the trace window's
`foldmethod`, `foldexpr` or `foldtext`, aic detaches it again and puts its own
back. ufo's `foldtext` showed every closed node as `0` there.

## Run

`:Aic run` (`<prefix>R`) lists what the project's `start` file can run (`aic
run --json`: the nearest `start` from the current file's dir, or the cwd, up to
`$HOME`), one line per command: mark, `●` running (`○` a window it finished
in), name, arguments (`<path>` required, `[port=8000]` a default,
`[mode:dev|prod]` choices), description, aliases; the whole start file (a bare
`start`, named `.`) last. The title is the start file. The cursor starts on the
last command run there this session. It needs no `.aic/`.

| key | action |
|---|---|
| `<CR>` | start the command under the cursor (or every marked one) in a background tmux window named after it, and stay here (one notice); on one that is already running, go to its window instead |
| `o` | start it and go to its window |
| `a` | ask for its arguments first (the prompt shows the signature; split like a shell does). A command with required arguments always asks |
| `<Tab>` | mark / unmark |
| `gd` / `e` | the start file at that command's function, in this window |
| `q` / `<Esc>` | close |

Outside tmux the command runs in a `:terminal` buffer in the current window
(several marked: one buffer each, the first shown); while its job lives it
counts as running, and `<CR>` shows that buffer again. `:Aic run NAME` does
what `<CR>` does on it (goes to it if it runs); `:Aic run NAME ARGS...` and
`a` always start a new copy (another port, other options), on purpose. ARGS
are split like a shell does; NAME completes (that
completion waits for `aic run --json`, at most 3 s: Neovim's completion can't
be asynchronous). With no `start` file, in an aic project, it offers to ask the
worker for one: yes opens the preview of the `start` prompt template, which
you send with `:w` as usual; elsewhere it just says so.

## Human edits

On `BufReadPost`, files inside the project (excluding `.aic/` and `.git/`) are
snapshotted. On `BufWritePost` (only while a session dir is active), the save is
diffed against the snapshot and one line is appended to `human.jsonl`:
`{"ts","file","hunks":[{"start","count","lines"}]}`.

## Tests

```sh
cd aic/nvim
nvim --headless -u NONE -l tests/smoke.lua
nvim --headless -u NONE -l tests/lsp.lua   # the language server and the instant hover
nvim --headless -u NONE -l tests/turn.lua  # what the AI did (one and several sessions); sending: waits, drafts, targets
nvim --headless -u NONE -l tests/send_e2e.lua  # sending with the real aic, a fake claude in tmux panes of its own
```

`tests/smoke.lua` builds a temporary project with a fake `aic` executable and checks the
single-window views (a sweep runs every command and `<prefix>` key and
asserts one tab, one window, no quickfix window, no pinned window; `<C-^>`
back from each view, `<C-o>` back to the trace line; views never take over the
quickfix window; only aic's own floats are closed; view options never leak
into a fresh buffer), trace rendering and folds (including `compact` events), `]u`, seen
persistence, the watcher (one per root, all stopped on exit, no leaked
timers), quickfix and diagnostics, AI blame against a fake aigource
(`tests/fake_aigource.py`: colours, `]w`, bounded to the view, a push
refetches only the files it names), human-edit hunks, the
statusline, hold/continue, submit (picker order, broken templates, input,
preview header flag, `:w` sends the edited text with its receipt, leaving
keeps a draft, render errors, `:Aic prompts` copy/new), `:Aic build` (no range, a range, `!`, no
worker, an unsaved doc, from a code file with one or several concept docs, `:Aic build plan`, completion,
the `<prefix>B` picker and its order, `<C-t>` keeping edits), docs (new doc with/without the compile
marker, a new `.aic` doc, per-doc diagnostics and statusline, picker, `--doc` on submit/ask),
concept docs (filetype, syntax groups, ftplugin options, `gd` to code, `:w`
compiles, diagnostics, a name in both kinds refused),
compile on `:w` (and queued compiles),
ask/what-if floats (`P` `F` `S` `Y` `gd`), chat, and usage: the three
winbars (plus null ctx window, null quota, gone with the view, back with it), the 80% hint, the `:Aic usage` float and its `c`/`R`/`w` actions
(including a refused worker compact and `:Aic reset worker` being rejected). The project is a git repo
with one commit, for anchors: parsing of every form (and non-anchors, plus
the shared fixture `../tests/anchor_cases.json`), `gd` on
each kind, highlighting (visible lines only in a long chat), the omnifunc and `<prefix>g`.
The `:Aic` dispatcher: the old one-per-action commands are gone, every subcommand
reaches its function with what the old command passed, ranges (and none), `!`,
free text with quotes, double spaces, `|` and backslashes, completion at both
levels (also after a range), and the errors (range, `!`, arguments, unknown
name). `:Aic run` with the real `aic` and argc on a temporary start file (a
fake `$HOME` whose `.bashrc` has `start`): the float, its title and
highlights, `<CR>` in a terminal outside tmux, required arguments asked, the
cursor on the last command, `gd`, marked ones; then on a tmux server of its
own (`tmux -L aicrun-test-<pid>`, killed after): background windows, the
running dot, `<CR>` going to a running one, `a` with shell-split arguments,
`:Aic run NAME ARGS`, name completion; and with no start file the plain
notice, or the `start` template's preview in an aic project (nothing sent).
`:Aic concepts` with the real `aic` and a fake `claude`: async, a second one
refused while it runs, the doc shown in this window, the refusals (a concept
doc already there, the doc exists, a bad name); `:Aic help [TOPIC]` in the
current window (also `:help` from there, `<C-^>` back, an unknown topic,
topic completion). `../tests/test_manual.py` checks that every `:Aic SUB` in
`doc/aic.txt` is in the dispatcher and every `aic SUB` in it and in `aic help`
is a real subcommand.

```sh
nvim --headless -u NONE -l tests/blame.lua       # AI blame, fake aigource
nvim --headless -u NONE -l tests/blame_e2e.lua   # AI blame, real aigource
```

`tests/blame.lua` runs `tests/fake_aigource.py` (aigource's protocol, answers
from a spec file the test rewrites) under its own `AIG_SOCK_NS`, started by a
stub `aigource` that records its arguments: colours on the right lines and
slots, unsaved edits shifting them, the formatter (AI chunks, gitsigns'
default, the plain fallback), untracked-buffer text (and `git add` handing it
to gitsigns), a symlink into the repo, a file without AI lines (no base),
`blame_max_lines`, `keymaps = false`, roots without transcripts (a sibling's
`<slug>-…` dir doesn't count, a `<slug>-sub` one does, asked again after
`M.recheck`), a dir that becomes a repo, `none` and `building`,
`saved` on `:w` but not on a `noautocmd write` whose push then replaces the
base, `]w`/`[w`, the `detail` float (full prompt, comment, diff; a stale rev
refetched and asked again), `<prefix>r`'s quickfix list, two roots with two
clients, `handover` (waits, no spawn, the new host asked again), EOF (spawned
again), `<prefix>o` on a headless host (the GUI started, the focus sent again
to it) and a missing binary. `tests/blame_e2e.lua` builds aigource's
structure fixture (`tests/blame_fixture.py`, through
`aigource/tests/serve.py`) and checks the colours against
`--structure-dump`'s turns with the real `aigource --serve` that the plugin
starts, then quits it.
