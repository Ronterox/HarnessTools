# aic — AI Compiler (working name)

A bridge between a human expert and a coding AI, so both can work at full speed
at the same time. The AI keeps working; the human keeps understanding, in their
editor, in parallel — and can steer at any moment.

"Compiler" here is a **compiler of ideas**: you write high-level pseudocode, and
a second Claude tells you whether your idea is coherent, whether it matches what
the worker actually built, and whether your mental model of the code is right.
It never writes code.

## Roles

| Role | What it is | Can do |
|---|---|---|
| **Worker** | A normal Claude Code session, run however you like | Everything it normally does, except change your docs, and for git, lose or overwrite your uncommitted docs (branch operations can change committed docs when nothing is lost): the hook refuses its file tools there, and Bash commands that visibly write there (plain attempts are refused, in the docs and in the user's aic state dir that holds grants and backups; a worker whose Bash is not sandboxed can still get around it; with Claude Code's sandbox on, the state dir is out of its reach). A `plan`/`grill` send grants it one concept doc, through Write/Edit only, for that request (backed up first). It may write prompt templates (`/aic-prompts` drafts them from your history) |
| **Compiler** | Persistent headless `claude -p --resume` session | Read/Grep/Glob only. Advises; **never** stops the worker. On request (`:Aic fix`) it proposes doc edits as data; you pick them, and the editor applies them |
| **Human** | You, in Neovim | Sole authority over the worker (submit / hold / redirect) |

The worker is auto-attached: most recently active session in the project dir,
with a picker to switch.

Models: Sonnet for `:w` compiles (frequent, cheap), Opus for chat / ask-at-cursor
/ what-if (deep). Configurable per action.

## Backend

Plain files + a tiny Python daemon. Editors stay thin; Emacs later is cheap;
everything is `cat`-able.

```
.aic/                       (gitignored)
  docs/<name>.md            your docs: specs, notes (project-wide)
  docs/<name>.aic           a concept doc (see Concept programming)
  sessions/<worker-session-id>/
    sent.<doc>.md           what this worker last got of doc <doc> (for diffing)
    trace.jsonl             normalized worker + human events
    seen.json               inbox state (seen node ids)
    diagnostics.<doc>.json  last compile of doc <doc>
    chat.md                 compiler REPL transcript
    mailbox                 human → worker messages (hook gate reads this)
```

The daemon:
- tails the worker transcript `~/.claude/projects/<project>/<session>.jsonl`
- watches human code saves (reported by the editor client)
- normalizes both into `trace.jsonl`
- runs compiles on request and writes `diagnostics.<doc>.json`

## Core loop

1. **Write** the spec: a markdown outline in free-form pseudocode. Lines may
   carry anchors (`@path/file.ts:symbol`) so compiler and `gd` can jump
   spec ↔ code.
2. **`:w` = compile.** Only your save of the spec triggers it. The compiler sees
   the spec plus everything that happened since the last compile. Output goes to
   quickfix. Diagnostic kinds:
   - **mismatch** — spec says X, worker did Y (or hasn't yet)
   - **incoherent** — spec contradicts itself / is ambiguous / has holes
   - **model** — your spec assumes something about the code that isn't true
   - **unspecified** — worker changed things the spec doesn't mention
3. **Submit** (explicit): you pick a **prompt template** (yours or a built-in:
   `spec` sends the doc's diff since this worker last got it, `selection` the
   selected lines, `message`, `review`…); the rendered prompt opens for
   editing and `:w` sends exactly that, plus any human code edits since the
   last submit. The worker only ever sees what you submit — docs are your
   private scratch. Templates come from files the worker could write, so the
   typed header is checked (no digits, `@`, invisible characters) and every
   editor send goes through the preview.
4. **Hold**: one key. The worker stops at its next tool call and waits.
   Release with *continue* or with a submit.

### Control channel (verified live, Claude Code 2.1.x)

- **The human's words arrive as real user input.** `aic submit` types into the
  worker's tmux pane (the hook records `$TMUX_PANE`). A hook's deny-reason
  *cannot* carry instructions: the worker rightly treats hook text as
  untrusted and ignored a test redirect that contradicted the user.
- **Typed header + pasted body.** Claude Code wraps pasted text in
  `<pasted_content>` and treats it as data unless the user's own typed words
  ask for it. So the one-line request is typed and the spec/diff is pasted.
  Only pastes of 3+ newlines (or ~800+ characters) are wrapped; shorter ones
  are inlined as if typed (verified, Claude Code 2.1.3xx), so aic pastes the
  body between blank lines and every body stays data.
- **The worker's own tmux server.** The hook records `$TMUX`'s socket with
  the pane id, and every tmux call aic makes uses that socket (`tmux -S`):
  a pane id like `%0` exists on every server, and aic is often run from a
  different one (an editor in another tmux session or server).
- **Submit is already a redirect.** Input sent while the worker is busy is
  queued and absorbed *at the next tool boundary* of the running turn.
  `--now` additionally presses Claude Code's "send now" (ctrl+x ctrl+s),
  which interrupts the running tool.
- **Hold** = a `PreToolUse` hook returning `deny` **and** `continue:false`
  (either alone is not enough: `continue:false` alone still runs the tool).
  It is one-shot: the gate consumes it; a turn that ends first expires it.
- **Never type into a dialog.** Delivery refuses while a permission prompt is
  on screen (pane check + `Notification` hook state `asking`); otherwise the
  Enter could approve a command on the human's behalf.
- Every delivery is confirmed against the worker's transcript; a lost message
  is an error, never silent.

## Seeing the worker

- **Trace buffer**: foldable chronological tree
  `turn → tool call → one-line "why" → diff hunk`. `<CR>` shows/hides a node's details, `gf` jumps to file:line.
  Built from the transcript, so it uses no AI. Messages you sent mid-turn show
  as `✉ you (mid-turn)`; holds, submits and your own saves are nodes too.
- **Bash edits are visible.** Workers often edit with `sed`/`python` through
  Bash. After each worker Bash call the watcher diffs the project tree against
  a snapshot and records the changes as `Bash edit file:lines` nodes (live
  only: a rebuilt trace can't recover them for the past).
- **Inbox**: trace nodes are unseen until you visit or mark them. `]u` / `[u`
  go to the next/previous unseen node; the statusline shows the unseen count.
- **Human nodes**: your own code saves show up in the trace too.
- **Per-file history**: signs and blame on lines the worker touched, in your
  normal code buffers.

## Talking to the compiler

- **REPL**: a persistent chat buffer (`chat.md`).
- **Ask-at-cursor**: works on any spec line, diagnostic, trace node or code
  line. Opens a float with that context preloaded; the answer can be appended
  to the spec.
- **What-if**: on demand, on a trace node: "what if it had done X instead of
  Y?" The compiler sketches an alternative tree, clearly marked as
  *reconstructed* (the real alternatives aren't recorded in transcripts). One
  key folds the sketch into the spec; from there it reaches the worker only via
  a normal submit.
- **Compiler templates**: what compile, ask, what-if and fix tell the
  compiler is a template too (`prompts/compiler/`), overridable per project or
  user. Extra `task: ask` templates are styles of asking, and `task: compile`
  ones are picked per doc (`<!-- aic: compile=plan -->`), since not every doc
  is a spec. Trust: a template is instructions and can always talk the
  compiler out of something, so aic limits and shows rather than promises.
  The worker may write `.aic/prompts/` (`:Aic skill` installs `/aic-prompts`,
  which turns requests you repeat into templates); one that overrides a
  compiler built-in changes how its own work is reviewed, and is named on
  every compile. A project template can't pick the model or reach
  outside the project. Data is never dropped. A closing line the template
  doesn't control follows it. Every non-built-in template is named on each
  compile and at load. A worker with an unrestricted shell is out of scope.
- **Fixes** (opt-in, `:Aic fix`): the compile session proposes edits to the doc
  that resolve its diagnostics. A float lists them; you pick (overlapping
  fixes are radio alternatives) and they are applied to your buffer in one
  undo step. The compiler stays read-only: every edit is checked (exactly one
  match, never the marker line, no invisible characters) and located again in
  your current text before it is applied.

## Neovim UI

- One window, one tab. The views (history = trace, questions = compiler chat,
  spec) are buffers shown in the current window; jumps to code open in the
  same window and `<C-o>`/`<C-^>` come back. aic never creates a tab or a
  split. Floats are used only for short-lived things (answers, usage, blame).
- Everything is exposed as commands and `<Plug>` mappings; default keys go
  under one leader prefix.

## Docs

You write in as many **docs** as you like (`.aic/docs/<name>.md`, project-wide,
gitignored scratch): specs, notes, plans. Not every doc is a spec, so a doc
compiles on `:w` only when its first line says so (`<!-- aic: compile -->`).
What each worker was last sent of a doc is remembered per worker, so a submit
still sends only the diff. One compiler session serves all docs.

## Concept programming

One doc holds the whole app as a tree of concepts, and you program by
changing concepts: you see what a change touches, find any feature by asking,
and have the AI build what you add. The code stays the truth.

- **The concept doc** is `.aic/docs/<name>.aic`: its extension, not a marker
  line, makes it one, so its first line is a concept like any other and the
  editor can give it its own filetype. It always compiles on `:w`, through
  the existing path; that compile re-indexes the code instead of reviewing
  worker activity. A doc name is one doc: `<name>.md` and `<name>.aic` both
  existing is an error wherever the name is used, never a silent pick. The
  doc is a tree by indentation, any depth. aic reads nothing
  else: a line's parent is the nearest less-indented line above it, and a line
  that starts with `//` is a note of its parent. `name // note`, `name >` and
  `{ fields }` are the person's own syntax, which the model reads, so everyone
  writes in their own style. `aic concepts` writes the first doc from the
  code. After that it is the human's, and aic never writes it again.
- **The index** (`.aic/concepts/<doc>.index.json`) is aic's. Every compile
  scans the whole codebase without a model: git's file list in a git repo
  (tracked and untracked, not ignored), else a walk. Python files are split by
  the readers engine (as `ast` did) into top-level functions, classes, methods, module names and the
  `__main__` block, with decorators. The rest of a module's code (calls such
  as `app.register_blueprint`, try/with/for/if blocks, tuple assignments) is
  one `file:<module>` unit, so it is hashed too. Same-named definitions are
  one unit. Templates are split into pieces (below). Every other text file is
  one unit. Unit ids are `file:symbol`,
  the same as `@file:symbol` anchors.
- **What the model is asked.** Concepts that are new, or whose line, note,
  ancestors' lines, children or code changed; and units whose content hash
  changed. When any code changed, every to-build concept is asked too: the
  new code may be what it was waiting for. Everything else is reused. All of
  that goes in one call in a fresh session. The index is the memory, not a
  session, so a call costs in proportion to the change, and a compile with no
  change makes no call. The model may leave things out:
  - Something asked and not answered is asked again, at most twice in all;
    then it keeps its last state until it changes. "No change, no call" holds
    even with a model that skips a unit.
  - A concept that was not answered but gained or lost code through the
    units' answers is asked once more, so a to-build concept can become ok.
- **A concept's identity** is its parent and its line's text, not its
  position: inserting `add folder` above `add note` leaves `add note` mapped.
  When a line was edited rather than moved (its old text is gone from the
  doc), the path of first words from the root (`notes_app/log_in`) is the
  fallback. Every reader (touch, find, expand, build, `gd`) matches the same
  way.
- **Compile = match**, reported as the doc's diagnostics with the existing
  kinds: mismatch (the line or note says X, the code does Y), incoherent, and
  unspecified (app code that no concept covers). "To build" is a concept with
  no code yet. It is reported as mismatch with severity info and a `to build:`
  message, not as a new kind: compile already defines mismatch as "the spec
  says X and the worker has not done it yet", and the editor's quickfix and
  signs then need no change. Tests are not concepts: they map to the concepts
  they exercise. Diagnostics always go to `.aic/concepts/`, because they belong
  to the project, not to a worker. The editor loads them from there whether
  or not a worker is attached, and they stay when the worker switches.
- **Calls and locks.** A compile of a concept doc never waits for another
  compile of the same doc. It queues one more pass, as `compile --doc` does,
  and `aic status` shows `compiling`. Calls are serialized only per purpose
  and per doc (`concepts.<doc>`, `find.<doc>`…). So `find` never waits for a
  compile, and compiles of different docs never wait for each other. A
  one-off session is removed after its call: its id and its transcript. The
  cost of each call is recorded in `.aic/concepts/usage.json`.
- **The code graph** (`aic/graph.py`) keeps the model from mapping blind:
  who calls whom is read from the code, not inferred. It is built without a
  model, from the same units, for the whole project (not per doc), and each
  file's facts are cached by content hash. It ports aiblob's analyzer
  (`aiblob/analyze.py`, tree-sitter) to Python's `ast` so aic stays
  stdlib-only, for Python only for now; other files are leaves, except
  templates. Per unit: its entry point (route with methods and URL, error
  handler with its codes, hook, main, command, app factory, test), the app
  code it calls (and on which error paths), the status codes it produces and
  the handlers that answer them, the data it touches (module names, SQL
  tables, env vars, session/g/config keys, opened files), the files and routes
  it refers to (templates, `url_for`, `{% include %}`), and, derived, its
  callers and the entry points and tests that reach it. A test reaches a route
  through the URL it requests and through its pytest fixtures, so touch finds
  tests the model never mapped.
  - **Where it is used.** The compile prompt gives each unit's source with
    one `graph:` line of these facts, and each CODE INDEX line the unit's
    entry. `called by` leaves out callers whose own facts are in the same
    prompt: the full index prompt of the Flask demo grew 20% (57 → 69 kB),
    an incremental one 6%, before tests were left out (below). `find`'s index gives each unit its entry. `expand` and the outline
    get the same `graph:` lines (the outline without tests).
  - **What re-asks the model.** A concept is asked again when the graph
    facts of its code change while the code does not (`symbols[].graph`: a
    hash of the unit's entry and outgoing edges and facts): a blueprint's
    url prefix moved, or a call now resolves to another function. Then the
    concept is checked against that code with its new facts; the unit's own
    summary is not asked again. Who calls a unit is left out of that hash: a
    new caller of a shared helper would re-ask every concept that maps the
    helper, at a call each, while the helper's concept is still right (the
    new caller is a changed unit, asked anyway, with its facts). The index
    records the graph reader's signature (its version and a hash of
    graph.py and markup.py): an index from before the graph, or made by another version of
    the reader, takes the new hashes as its baseline, so changing the reader
    asks nothing.
  - **Tests come from the graph, not the model.** The model mapped 3 tests
    to `limit_failures` where the graph finds 7 reaching its code, and its
    test mappings fell from 62 to 45 between two full indexes. So tests are
    no longer sent or mapped: a concept's tests are those the graph finds
    reaching its code, nearest first (touch, the build brief, the index).
    The full-index prompt of the demo went from 69 kB to 49 kB.
  - **Templates in pieces** (`aic/markup.py`). One unit per template made
    `look/theme`, `head`, `nav` and `flash_messages` all map to
    `templates/base.html:1-34`: touch said they share code, each listed every
    test, a build sent the whole file. HTML with Jinja2/Django syntax
    (`.html .htm .jinja .jinja2 .j2`) is split, deterministically, by a small
    scanner of aic's own (html.parser's output moves between Python
    versions; unit ids must not), after Jinja's syntax is blanked out
    (offsets kept). Pieces: `<head>`, each `<style>` and inline `<script>`,
    `{% block X %}`, `{% macro X %}`, `<form>`, `<nav> <header> <main>
    <footer> <aside> <dialog>`, any element with a clean `id`. Symbols:
    `head`, `style`, `nav`, `TAG#ID`, `form NAME|ENDPOINT|/path`, `block X`,
    `macro X`, ` 2`… for repeats in document order. A piece spans 3+
    non-blank lines and leaves its parent 3+ of its own; one that only wraps
    another gives way to it (a head that is only a style is `style`). A piece
    inside a piece is its own unit and the outer keeps the rest, in pieces;
    what no piece holds keeps the file's id, so mappings made when the file
    was one unit stay valid and `render_template("x.html")` still names it;
    when nothing is left (a file of macros) it is the first line, not the
    whole file again (which repeated every macro in the prompt and changed
    with each). A file with no piece is one unit, byte for byte as before
    (not re-asked). Reading stays linear: under the 200 kB cap, the worst
    of 28 adversarial inputs (one per tag kind, built to backtrack or
    rescan) splits in 0.16 s; three did not before (an
    unclosed `{% endcomment` run: 37 s, unquoted `<a b=<a b=…`: 12 s, deep
    one-line blocks: 2.5 s).
    Broken markup only loses pieces (unclosed or crossing ones); over 200 kB
    or 120 pieces it is one unit. `.vue`, `.svelte`, `.erb`, `.php` stay one
    unit: a syntax is one entry in `markup.SYNTAXES` (how to blank it, its
    block tags); the HTML side is shared.
    - Edges: a template `calls` the pieces it holds (rendering runs them) and
      its macros where called, `refs` what it includes, routes (`url_for`, a
      form's literal action with its method) and static files. The layout it
      `{% extends %}`, the layout's block it overrides and a template it
      imports are `uses`: reached, never walked into. So a page's tests reach
      its own pieces (`login.html:form`: the 7 tests of the login route) and
      not its layout's, while `base.html` itself, asked about, keeps every
      page's tests (a use counts into the units asked about). Every page
      still renders the nav, so its tests are not dropped but kept apart
      (`graph.tests_through_layouts`: the walk also taking a template's
      `used_by`): touch, hover and a build message say it in one line
      (`tests: none of its own; 18 reach it through pages that extend
      templates/base.html`, or `+18 …` after its own), `aic tests` and `gt`
      list them after its own under that heading, nearest first; a partial
      the layout includes likewise. They stay out of "reached from" and
      "shares code". Data:
      `asset:pico.min.css` (a stylesheet or script URL outside the project),
      `meta:NAME`, `css:--var` (custom properties defined or used).
    - Upgrade: on the Flask demo, 9 template units became 15 (`base.html`:
      file, `head`, `style`, `nav`; `login`, `register`, `notes/form`: file
      and `form`); the 5 others are unchanged. The first compile after it
      asks the 5 concepts mapped to those 4 templates and the 10 new or
      changed units (and, as after any code change, the 3 to-build
      concepts): 25.6 kB instead of 16.5 kB for what was pending anyway. The
      full-index prompt grew 3% (49.4 → 50.9 kB). The new graph reader alone
      asks nothing.
  - **Other languages through aiblob (history: replaced by the engine, "JS/TS,
    C, Go and shell on the engine" below).** C, JS/TS, Go and shell were read by
    aiblob's analyzer (tree-sitter), run as a subprocess
    (`aiblob/export_graph.py`), so aic stays stdlib-only; Python stays on
    `ast`. Its functions become units by their spans and their facts join the
    same graph. Without aiblob, those files are one unit each as before, and
    every command that reads the code says so in one line. The Python files
    go along as context (a script running `python3 x.py` calls its
    `__main__`), so editing Python reruns the export too. aiblob's parse
    cache is a pickle, so it lives outside every project, never in a clone's
    `.aic`. Measured on copies (no model): aigource went from 539 to 1,992
    units (1,532 from C and shell, 3,902 call edges, 5 mains, 24 tests); a
    cold export took 8.8 s, a cached scan 0.7 s. aiblob's own JS, C, Go and
    shell gave 293 units (420 call edges, 14 page scripts as mains, 5 tests);
    a rerun after one Python edit took 2.8 s, a cached scan 1.1 s. What aiblob
    does not give touch: status codes and handlers, error paths in C (a
    `return 1` branch), calls from the file-level code of a module that is no
    entry point, prototypes linked to their definitions, calls through macros
    or function-pointer fields, and tests run by a Makefile or another
    language's driver.
  - **Any other language, generically.** A language aiblob has no analyzer
    for is no longer one unit per file: a generic splitter (first aiblob's
    `generic_split.py`, now aic's own engine, `aic/readers/`: next entry) reads the
    extensions in its `queries/languages.json` with grammars from
    tree-sitter-language-pack 0.13.0 (the last release with its ~170
    grammars in the wheel; later ones download them at run time, which a
    compile must never do). Units come from each language's standard tags
    query (the `@definition.*` / `@reference.*` files GitHub's code
    navigation runs, vendored per grammar in `queries/<grammar>/` with their
    licences, plus aiblob's own `extra.scm` where one lacks calls or
    constructors; GDScript's is aiblob's own), else from one rule on node
    types. Names are dotted by their containers (`Point.area` from `impl
    Point`), Godot scenes split by node path. The stability rules are the
    templates' (above): the rest keeps the file's id, a file with nothing
    to cut is byte for byte as before, and the reader (foreign.py and
    aiblob's export version) is in the graph signature, so the upgrade asks
    only the split files' units and the concepts on them. Facts stay
    generic: calls by a name one unit of the language has, dropped when the
    argument count cannot fit the definition (`$Timer.start()` is not
    `func start(pos)`), and `guessed` unless the call is bare in the same
    file or its receiver is the target's container; tests by annotation or
    by `test…` in a test path; a `main`. Framework meaning (Godot signals
    wired in a scene, routes) is left to per-language extensions; a new
    language is a line in `languages.json` and, for better facts, a
    `tags.scm` (aiblob's `queries/README.md`). On dodge_the_creeps (4
    scripts, 4 scenes) the doc got `look` and `scenes`, and the compile
    mapped `scenes/hud/score_label` to `hud.tscn:ScoreLabel` and
    `game_over/show_game_over` to `hud.gd:show_game_over`. On all of
    godot-demo-projects (4,100 files: 460 GDScript, 400 scenes, 33 C#,
    53 shaders) units went from 2,883 to 12,594 (7,300 of them scene nodes)
    with 671 call edges; a cold scan took 5.2 s, a cached one 1.7 s, one
    edited script 2.9 s (aiblob absent: 1.3 s); the generic split alone,
    945 files, 2.1 s cold.
  - **Reader extensions (the engine moves into aic).** What a framework
    means (Godot's signals, a web framework's routes) is a reader extension,
    and the engine that runs them is aic's (`aic/readers/`, author guide in
    its README.md). Decisions: (1) an extension is tree-sitter query files
    whose capture names are the facts (`@route.path`, `@entry`, `@test`,
    `@data.table`, `@link.template`, …), plus an optional small Python half
    (`reader.py`, `facts(files, found, ctx)`) for what queries can't express
    across files; it gets the facts found so far and adds or edits them.
    (2) Extensions are built-in or the user's
    (`${XDG_CONFIG_HOME:-~/.config}/aic/readers/<name>/`, overriding a built-in
    of that name), never a project's: they are code. (3) A manifest,
    `reader.json`, activates one: `imports` per file (a monorepo with Flask
    and FastAPI stays right), `files` (marker files) and `package`
    (package.json) per project; `.aic/settings.json` can only switch one on
    or off; a language base layer is active on every file of its language.
    (4) One tree-sitter engine for every language, Python, JS/TS, C, Go and
    shell included (below). (5) A fixed vocabulary keeps
    its special handling (routes, entries, calls, data, codes, links, assets,
    tests: the graph's existing fields), and any `@fact.<name>` is an open
    kind shown as it is by touch, hover, the graph and the prompt, with no
    aic change; extensions stack with `extends`. (6) The engine runs as a
    subprocess in its own venv (`aic init` makes it: tree-sitter 0.26.0 and
    tree-sitter-language-pack 0.13.0, pinned in `aic/readers/requirements.txt`,
    grammars in the wheel so it works offline); aic stays stdlib-only, and
    without the venv those files are one unit each with a one-line notice.
    The splitter moved out of aiblob unchanged: every unit id and hash is
    what aiblob gave (tests/test_readers.py `StabilityTest`). (7) Four tools:
    `aic readers` (active here and why), `aic readers new`, `aic readers test`
    (samples against their expected facts) and `aic graph --why` (each fact's
    extension and query file:line; facts carry their provenance through the
    engine). Extensions change facts, never units, and the active ones' file
    hashes are in the graph signature, so an edited extension re-baselines
    and asks nothing. The safety rules are readers.py's: no API keys in the
    subprocess, caches only in the user's cache and JSON (never a pickle),
    failures remembered, and user directories owned by someone else or
    world-writable refused. Built-in: `godot` (`@fact.signal`, `connect()`,
    and a Python half that turns a scene's `[connection]` lines into calls
    from the emitting node, and from the functions that emit the signal, to
    the handler).
  - **Python on the engine (parity phase).** Python moves onto the one
    engine as two built-in extensions, with the ast reader kept to compare
    until the user accepts every difference. Decisions: (1) units stay the
    base layer's job: split.py cuts Python by graph's own rule, so ids,
    pieces, hashes and kinds are the ast reader's (8,047 files of stdlib,
    dist-packages, this repo and the Flask clones: zero differences), and a
    switch of readers re-asks nothing. (2) `python` holds what any Python
    code means (calls through imports, error paths, uses, tests, fixtures,
    mains, commands, env/file/SQL data); `flask` holds Flask's (routes,
    prefixes, endpoints, handlers, hooks, CLI, factories, codes, session /
    g / config), on the files that import flask, or a module of the project
    that does, through any chain of re-exports (a blueprint's route module
    often imports only `bp`). So a
    FastAPI file gets no Flask facts, and neither does a non-Flask
    project's `return x, 300` or `config["k"]` (the ast reader's false
    positives). (3) The python half walks tree-sitter's trees (no `ast`
    but `literal_eval` of a string token) and leaves its project in
    `ctx.shared` for flask; each fact carries the byte offsets that made
    it, so flask drops what python read inside a decorator flask owns.
    Queries say what they can alone (`abort(404)`, `render_template`). (4)
    Without the venv Python is one unit per file, so a compile refuses
    rather than re-ask and re-map every Python unit of an index (`aic init`
    first); reading commands degrade with the usual notice. (5) `ctx.memo(file)` keeps what a
    file alone says between engine runs (the halves' per-file facts, in the
    user's cache beside the split), so an edit re-reads one file: aic's own
    source, one file edited, 2.9 s without it, 0.8 s with it (the ast
    reader: 0.5 s). (6) `aic/tools/python_parity.py`
    diffs both readers (units; every fact, by kind) and times them; on the
    Flask demo, flaskr, microblog, aic's own source and test_graph's
    projects: no difference at all. The user accepted every difference of
    the report and the ast reader (and its `python_reader` switch, and the
    harness) was deleted; its output is frozen as golden facts that the
    engine must reproduce ([tests/test_golden.py](tests/test_golden.py)).
  - **JS/TS, C, Go and shell on the engine.** aiblob's analyzer moved into
    the engine as it was (`aic/readers/analyzer/`: analyze.py and lang_*.py,
    grammars from the pinned language pack, which parses JS/TS/C/Go exactly
    as aiblob's packages did; Python and bash differ a little and are
    bridged), with aiblob's export (`export.py`); for the parity check a
    switch chose aiblob or the engine. Decisions: (1) units are the base
    layer's (split.py `_analyzer`, aiblob's
    cut: carved `<GET /p>` / `<test x>` handlers included, whatever extension
    is on). (2) Facts come from one analysis of the whole project per engine
    run (cross-file and cross-language: a script running `node x.js`), with
    the pages, package.json and go.mod files sent along (`ctx.context`),
    shared by the built-in extensions `javascript`, `c`, `go`, `shell`; the
    frameworks' entries are separate extensions with manifest detection:
    `express` (Express-style routers, node:http branches), `go-http`
    (net/http, chi, gorilla, gin, echo, fiber, httprouter), `go-cli` (cobra,
    urfave/cli), on the functions their files define or register. (3) Each
    file's parse is kept in `ctx.memo` as JSON (no pickle; shared parts kept
    once). (4) Parity (scan + graph, aiblob vs engine) on aic's foreign
    fixture, aiblob's own fixtures, aigource, aiblob's web front end,
    HarnessTools (12,085 units), shell scripts, express, ky, chi, vite's
    create-vite and playground: zero differences in units and facts; by
    design, a framework's routes need it detected (`{"readers": {"express":
    true}}` forces it). aiblob's output is frozen as golden facts
    ([tests/test_golden_foreign.py](tests/test_golden_foreign.py)). (5) The
    user accepted, and aic's aiblob path (foreign.py, its subprocess and
    cache) and the switch were deleted: the engine is the only reader, and
    without its venv these languages are one unit per file and a compile
    refuses, as for Python. Framework detection stays required: a route
    shape alone is no route.
  - **Limits.** Dynamic calls (a function looked up by name, a callback kept
    in a dict) are not seen, so the prompt calls the graph strong evidence,
    not the truth. `obj.m()` on an object of unknown class is guessed only
    when `m` is the one app method of that name (never a generic name), and
    marked `guessed`. `if args.cmd == "x":` branches are not split out of
    their function, as aiblob does.
- **find, touch, expand.** `find` is one model call over the index text (the
  tree, each concept's units, one line on what each unit does, an entry's
  route). It reads no code, so it is quick. `touch` needs no model: it reads
  the index for the concept's code (with its children's), the concepts
  outside its branch that share that code, and its tests; then the code graph
  for the entry points that reach it, its callers outside it, its status
  codes and error paths, the data it shares with other concepts' code (a
  table, a constant, a session key), the templates it renders, and every test
  that reaches it. `expand` asks the model for one level of
  children from the concept's code. It returns them as a proposal in the shape
  of `aic fix --doc`, checked by the same rules, and the human applies it. To
  collapse, the human deletes lines. The parent's children then changed, so
  the next compile asks about the parent again and gives the code back to it.
  The answer is cached per concept, keyed by what it depends on (the
  concept's line, note and ancestors, its children, its code's content
  hashes, the template), so asking again is instant and free until one of
  those changes; other lines of the doc don't count, and `--fresh` asks
  anyway. Expand refuses a concept whose own line changed since the compile,
  as its code mapping may be wrong for it. Its edit inserts whole lines (the
  line breaks around them are part of the match), so a line edited
  meanwhile makes it stale rather than splicing into it.
- **Build is a submit template.** `build` places `{{concept}}`: with no
  selection, everything the doc says that the code does not do yet; with
  one, the selected concepts. "Not done yet" is measured against what the
  code matched, not against what was sent: the index keeps, per concept, the
  text it last compiled ok with (its line, `//` notes and `{ fields }`), so a
  concept is pending when it is to-build or mismatched, or its text moved on
  from that. A half-finished build stays pending and goes out again; a
  concept that compiles ok drops off by itself, with no bookkeeping by the
  worker. Edits since the last ok go out as a small -/+ diff of just that
  concept, so "5 per username" -> "3 per username" is visible. Several
  concepts are grouped under their parent and what they share (where they
  fit, the parent's code they will touch) is said once. A concept with no
  code touches its parent's code. Concepts the human deleted whose code is
  still there and uncovered are listed apart, with the worker told not to
  delete that code unless the human says so in the message; a rename or a
  move reads as removed plus new, and the message says so. Building from a
  stale index is refused (the index records the sha of the doc text it
  compiled; an older one falls back on mtimes), as is a build while the doc
  compiles. Which concept texts a build sent is recorded project-wide when it
  is delivered (not on render), so a retry says "sent before, at HH:MM, still
  not built", and `K` says "pending build". The same `{{concept}}` serves
  `plan` (write the doc out in full first, then the code), `grill` (ask first)
  and `optimize` (selected concepts' code, behaviour unchanged): only the ask
  differs, and `{{tests}}` switches tests on or off for all of them. It is
  the normal submit path, with the same preview and checks; `render` also
  works with no worker attached, because there is nothing to diff yet.
  Measured on a copy of the Flask demo (header + body): one pending concept
  3.8 kB, three 6.5 kB, five 8.1 kB, of which 1.7 kB each time is the
  start-file paragraph and rules.
- **The worker may rewrite the doc** (`plan`, `grill`: `writes_doc`). Treat
  the worker as able to issue any tool call. What decides (the grant) and
  the human's way back (a backup per grant) live in the user's state dir,
  read only when they are the user's own private files, and guarded like
  the docs: plain attempts are refused there as for the docs; a worker whose
  Bash is not sandboxed can still get around any such check; with Claude
  Code's sandbox on (Bash confined to the project) they are out of its
  reach. The Bash analysis (words as bash splits them, quotes, heredocs,
  substitutions, braces, globs, `find`, git) is as far as it goes. Once a
  grant is active the worker decides when to write, within 3 hours, until
  the turn that writes ends. The grant belongs to the prompt that carried it:
  written by the sender before delivery, inactive; activated by that
  session's UserPromptSubmit carrying the send's header; it allows only
  Write/Edit/MultiEdit of exactly that file (never Bash: a shell command
  can't be proved to write one file and nothing else); it ends after a turn
  that wrote the doc (so `grill`'s question-and-answer turns don't end it),
  at the session's end, at any later send, after 3 h, or with `aic grant
  --end`. The flag comes from the template, read again at send, and a
  template the worker wrote can carry it: the preview names the template
  and says the worker may rewrite the doc before the human sends.
- **The hook decides before it does anything else**, from the tool input and
  the out-of-tree grants: an error there denies a writing tool, and the
  bookkeeping after it (worker records, holds, turn ends) can't lift a
  denial. The guarded projects are `$CLAUDE_PROJECT_DIR` and every ancestor
  of the cwd with a `.aic`, so making a `.aic` somewhere never moves the
  guard. What the hook and the sender trust in `.aic` (holds, sessions,
  worker records, settings, the index, `.gitignore`) is guarded too; the
  worker keeps `.aic/prompts`. git is judged by one principle: the human's
  text must not be lost. Naming a guarded path is refused (but for read-only
  subcommands); a whole-tree rewrite is refused only when the guarded paths
  of that repository hold something git would lose (tracked and
  uncommitted, or untracked files `clean` would delete), so `git reset
  --hard` with `.aic` ignored, or with the docs committed, goes through, and
  a nested, unrelated repository is not the project's. Not handled: on a
  case-insensitive file system the path check can be sidestepped by case.
- **Recompile after a turn.** When a worker's turn ends having changed
  files, the concept docs recompile by themselves, so the index, the
  diagnostics and `pending build` follow the worker without a `:w`. It runs
  in `aic watch`, not in the hook: the watcher runs only while an editor
  watches the project, so a compile is never paid for while nobody looks,
  and it stops with the editor. A turn that changed nothing compiles
  nothing; one that changed only what doesn't matter to the index makes no
  model call (the compile's own rule). The compile's diagnostics carry what
  the turn built (pending before vs after, from the index), so the editor's
  one notice ("flask: 2 built, 1 still to build") costs no second call.
- **Neovim, what falls out:** `gd` on a concept line jumps to its first code
  span, from the index. It matches by the line's text, so it still works while
  lines move between compiles. The quickfix and signs come from the existing
  diagnostics. A `.aic` doc under `.aic/docs/` has filetype `aic`: names
  coloured by depth (a cycle of three standard groups, so any colourscheme
  works), `// notes` as comments, `>` and `{ fields }` marked, folds by
  indentation. The filetype is only claimed there, the one place aic gives a
  `.aic` file a meaning. `:Aic touch`, `graph`, `tests` and `find` (and `gt`,
  `K`) show the CLI's own coloured text (`--json --color always`: its `text`)
  in one float, its SGR colours turned into highlights, so the layout lives in
  one place; what they act on at the cursor (`file:line`) is resolved by the
  CLI too. `:Aic expand` shows a concept's proposed children in the fix
  float (accept inserts them, one undo step, unsaved); `:Aic expand!` inserts
  them without the float unless the lines changed meanwhile. Fuller support
  would need:
  - each concept's status and span count as virtual text;
  - `gt` and `K` on a line of a `.md` doc's concept-like text (only concept
    docs and code files have them);
  - telling apart, in the explore float, a word that is both a file and a
    concept key (the file wins);
  - showing concept calls in the usage float and winbars, which read only a
    session's `usage.json`, not `.aic/concepts/usage.json`.
- **Measured on Flask** (`docs/aic-concepts/flask/DEMO.md`): the first index
  took 1 call, 47 s and $0.22 for 61 concepts and 105 units. An edit to one
  concept took 1 call, 9 s and $0.05. A code change took 1 call, 7 s and $0.05.
  A compile with no change made no call. Each find took 6–8 s. With the code
  graph, the full index (64 concepts, 108 units) took 1 call, 47 s and $0.24
  (before: 49 s, $0.21), with the same diagnostics; the graph itself took
  0.03 s, and 0.6 s uncached (0.09 s cached) for aic's own 885 units.

## Milestones (each usable on its own)

- **M1 — Trace (no AI):** daemon, transcript parser, trace buffer, inbox,
  human nodes, per-file signs.
- **M2 — Compile:** spec buffer, anchors, `:w` → compiler → quickfix.
- **M3 — Gate:** hook install, submit (diff/selection), hold/continue.
- **M4 — Talk:** REPL, ask-at-cursor, what-if sketches.

## Verified findings (were risks)

- **Thinking is stored empty** in transcripts. The "why" is the visible text
  the worker wrote before a tool call; quiet workers (e.g. Sonnet) often have
  none, which is why ask-at-cursor exists.
- **Hold semantics**: see the control channel above.
- **Transcript format** is internal to Claude Code; all assumptions live in
  `aic/transcript.py` (queued messages are `attachment.queued_command`,
  harness turns carry `origin.kind != "human"`, re-sent prompts share a
  `parentUuid`).

## Open (not yet decided)

- Name
- Keymaps beyond the defaults (`<leader>z` prefix; `<leader>a` is harpoon)
- Trace node display format
- Anchor syntax details (line ranges? symbol paths?)
- Emacs client
