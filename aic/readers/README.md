# Reader extensions: teaching aic what code means

aic reads code into **units** (a function, a class, a scene node, a template piece) and **facts** about them
(calls, routes, entry points, data, links, tests, ...): the code graph behind `aic touch`, `aic hover`,
`aic graph` and the compile prompt. Code in the languages of `queries/languages.json` (Rust, GDScript, Godot
scenes, Java, C#, C++, Ruby, PHP, Lua, Swift, Kotlin, Zig, Erlang, the Lisps, Haskell, Ren'Py, assembly, ...:
"Languages" below) is read by one engine, `engine.py`, with tree-sitter. A **reader extension** adds what a
framework means on top of it: Godot's signals, a web framework's routes. Extensions change **facts, never
units**: unit ids stay the same.

Python is read by the engine too: built-in extensions `python` and `flask` (below). (aic's own ast reader was
deleted once they matched it; `aic/tests/test_golden.py` checks them against what it produced.) Without the
venv each Python file is one unit, and a compile refuses to touch an index until `aic init` has set it up.
JS/TS, C, Go and shell (extensionless scripts by their shebang) too: built-in extensions `javascript`, `c`, `go`,
`shell` and the frameworks' `express`, `go-http`, `go-cli`, on the engine's analyzer (`analyzer/`, below); without
the venv they are one unit per file and a compile refuses, as for Python. Vue, Svelte and Astro components are
JS/TS to it (their `<script>` blocks), bats tests shell. Templates (HTML with Jinja2 / Django / Twig, ERB and
EEx / HEEx) are not the engine's: aic's own `aic/markup.py` cuts them into their pieces, stdlib only.

## Layout

    aic/readers/
      engine.py          the engine (a subprocess, in its own venv: requirements.txt)
      split.py           the base layer: units and generic facts of every language (tags queries)
      analyzer/          the analyzer of JS/TS, C, Go and shell: their units and facts (export.py)
      queries/           languages.json + the vendored tags queries per grammar, with their licences
      builtin/<name>/    built-in extensions (python, flask, godot; javascript, c, go, shell, express, go-http,
                         go-cli)
      requirements.txt   tree-sitter==0.26.0, tree-sitter-language-pack==0.13.0 (grammars bundled: offline)

`aic init` creates the venv at `${XDG_DATA_HOME:-~/.local/share}/aic/readers-venv` (it downloads the pinned
packages from PyPI, once; run it again to repair). Without it those files stay one unit each and aic says why
(and, a project with Python, `aic compile --doc` refuses: the index stays as it was).

Extensions live in two places only: built-in (`aic/readers/builtin/`) and yours,
`${XDG_CONFIG_HOME:-~/.config}/aic/readers/<name>/`. Yours override a built-in of the same name. A project never
ships one. Your directories and files must be yours and not world-writable, or aic refuses them (they are
code it runs).

## An extension

    <name>/
      reader.json        when it is active
      <language>.scm     tree-sitter query patterns: their capture names are the facts
      reader.py          (optional) Python for what queries can't say: facts(files, found, ctx)
      samples/           a small project and its expected.json (`aic readers test`)

### reader.json

    {"description": "...",
     "language": "gdscript",                  a grammar of queries/languages.json, or a list of them
     "extends": "godot",                      (optional) runs on top of that extension's facts
     "detect": {"imports": ["flask"],         active on each FILE that imports it (flask, flask.x, ...)
                "files": ["project.godot"],   active on the whole project when a marker file is there (glob)
                "package": ["react"]}}        ... or a package.json depends on it

No `detect`: active on every file of its language (a language base layer). With `extends`: only on the files
its parent is active on (and its own `detect`, when it has one), after it. `imports` is per file, so a monorepo
with Flask and FastAPI gives each file its own meaning; a Python file that imports a module of the project that
imports it counts too (`from app.api import bp`, where `app/api/__init__.py` imports flask: a blueprint's routes). `.aic/settings.json` can force one on or off (a
switch, never code): `{"readers": {"godot": false}}`.

### Capture vocabulary

Query files are named after their language: `gdscript.scm`, or `gdscript.<anything>.scm`. Each match's facts
belong to the unit holding its first capture's line. Captures starting with `_` are helpers (predicates:
`(#eq? @_f "connect")`). An unknown capture is reported, not fatal.

| capture | fact | in the graph |
|---|---|---|
| `@route.path` [+ `@route.method`, `@route.handler`] | a route, methods default GET; the handler named (same file) gets it | entry (route), `routes` |
| `@entry` [+ `@entry.label`] | an entry point | entry (main) |
| `@test` | a test | entry (test); its file counts as tests |
| `@call` | a call by name (the unit of that name in the file, else the one in the language) | `calls` |
| `@ref` | a reference by name: a callback passed, a type | `refs` |
| `@data.<kind>` | data read or written: `@data.table`, `@data.session`, `@data.config`, `@data.env`, `@data.file` | `data` as `kind:value` |
| `@error.code`, `@error.abort` | a status code answered / aborted with (digits) | `codes`, `aborts` (+ `handled_by`) |
| `@link.template`, `@link.file` | a template / file named, resolved by path | `refs` |
| `@link.url_for` | an endpoint linked to | `refs` (the route) |
| `@link.form` [+ `@link.form.method`] | a form action, resolved to its route | `refs` |
| `@asset`, `@asset.css_var` | an asset url (a file, else `asset:name`) / a CSS variable | `refs`/`data`, `data` (`css:--x`) |
| `@fact.<name>` | **any other fact**: shown as `<name>: value` | `facts`; shown by touch, hover/K, graph and the compile prompt |

A value is the capture's text on one line, surrounding quotes off. Several captures of one `@fact.<name>` in
a match make one fact, joined with ` → ` (`pressed → _on_pressed`). `@definition.*`/`@reference.*` belong to the
base layer: units come from there.

### The Python half: reader.py

    def facts(files, found, ctx):
        """files: {path: text} this extension is active on; found: the facts so far on those files (the base
        layer's, the extensions it extends, its own queries'): edit it in place or return a new list."""

A fact is a dict: `{"file", "kind", "value"}` plus where it goes, `"unit"` (a symbol, `""` the file's own) or
`"line"`, and for kind `call`/`ref`/`use` optionally `"to"` (a unit id). Kinds: `call` (`"error": true`: on an
error path), `ref`, `use` (a module-level name used), `entry`, `test`, `route` (`"entry": {...}`; `"override":
true` replaces an entry an earlier reader gave), `data`, `code`, `abort`, `link` (`"link": "template"|"file"|
"url_for"|"form"|"request"`, a test's request to a url, with `"method"`), `fact` (`"name"`). Facts it adds may
be on any file the engine reads; other keys ride along (python's `src`: the byte offsets that made it). `ctx`
has:

- `ctx.add(file, kind, value, line=None, unit=None, to=None, **extra)`: a fact, its provenance this line of
  reader.py (`aic graph --why`)
- `ctx.texts` (every file the engine reads), `ctx.paths` (every file of the project), `ctx.lang(file)` (its
  grammar), `ctx.context` (the pages, package.json and go.mod files sent along when JS/TS/C/Go/shell are read)
- `ctx.units(file)` -> `{symbol: pieces}`, `ctx.unit_at(file, line)` -> symbol, `ctx.unit_id(file, symbol)`,
  `ctx.find(name, lang=None)` -> unit ids with that last name
- `ctx.tree(file)` -> the root node of its tree-sitter tree (parsed once per run)
- `ctx.memo(file)` -> a dict kept between runs while the file and the active readers are the same (JSON
  values only): what a file alone says, so an edit re-reads only that file (python and flask keep theirs there)
- `ctx.shared`: a dict the readers of one run share; an extension leaves there what the ones extending it use
  (`python` leaves `shared["python"]`: its project, name resolution and Walker, which `flask` builds on)

It runs inside the engine (no API keys in its environment); an exception is reported and its facts dropped.

### Samples

`samples/` (and any directory under it with an `expected.json`) is a small project. `aic readers test NAME`
runs it through the engine with the extension (and what it extends) active on every file of its languages,
and compares the facts it made, as sorted `unit: fact` lines, with `expected.json`; `--update` writes them.

## The tools

- `aic readers`: the engine (venv, versions), each extension active here and why (`godot ... project.godot`,
  `flask ... app.py, auth.py import flask`), the inactive ones, overrides and refused directories. Then three
  hints (below): the languages here **read generically**, the frameworks with **no extension yet** and the code
  **not read**. `:Aic readers` in Neovim.
- `aic readers new NAME --language L [--extends X]`: a new extension in your directory: reader.json, an empty
  `<L>.scm` listing the captures, `samples/` with a sample file and its `expected.json`.
- `aic readers test [NAME]`: every sample (no NAME: every extension, built-ins too, and the base layer's own
  samples, `queries/<language>/samples/`, run as `base <language>` on the facts it makes: renpy, asm); a failure
  prints the diff.
- `aic graph FILE --why`: for each fact of each unit, which reader made it and where (`godot gdscript.scm:4`,
  `godot reader.py:109`, `base gdscript queries/gdscript/tags.scm:8`).

### Read generically, no extension yet

A language with no active extension is still read, by the base layer alone (split.py), at one of three levels
(each language's: "Languages" below):

- `units + calls`: a `queries/<grammar>/tags.scm` that captures calls, or a line rule that reads them (Ren'Py,
  assembly);
- `units + rough calls: no tags query`: the node-type rule cuts it, its calls are the call-like nodes' callees;
- `units only: calls aren't read`: Godot scenes, a tags query with no call pattern (make, HCL / Terraform, Agda,
  TableGen), a language whose sample shows no call-like node the rule can read (perl, tcl, firrtl, magik, uxntal:
  aic's `readers.NO_CALLS`, which `tests/test_readers.py` checks against each language's sample in
  `tests/fixtures/readers/languages.json`), and Python, JS/TS, C, Go or shell with their extension switched off.

`aic readers` lists them under "read generically", with their file counts. Under "no extension yet" it lists
the frameworks of `known-frameworks.json` (one line each: name, language, the manifest package names that
signal it; a glob or a path prefix: `io.quarkus*`, `github.com/labstack/echo`) that a manifest of the project
depends on and no extension covers: none of that name, none whose `detect` names one of its packages (gin is
go-http's, koa express's), built-in or yours, active or not. Each line gives the manifest and the command that
starts one (`aic readers new django --language python --extends python`). Manifests read: requirements*.txt,
pyproject.toml, Pipfile, setup.cfg, package.json (dependencies, devDependencies), go.mod, Cargo.toml, Gemfile,
composer.json, pom.xml, build.gradle(.kts), *.csproj, pubspec.yaml, mix.exs (stdlib only; a broken one says
what can still be read of it, or nothing).

Under "not read" it lists the code nothing in aic reads, by extension, with its file count: `.cob  2 files  one
unit per file`. Only source-looking files count: an extension of the engine's languages (one whose text decided
it is none of them, a Prolog `.pl`, counts), of templates, or of a short list of other code (`readers.UNREAD_CODE`:
groovy, cobol, crystal, coffee, lean, idris, sml, `.mli`, VB, batch, zsh, ...); data, assets, documents and
binaries never are.

`aic compile --doc` (not `--after-turn`, whose stderr no one sees), `aic concepts` and `aic graph` print one line on stderr the first
time a project has one of them, then stay quiet: `note: rust read generically (units + calls); django has no
extension yet; .cob not read (one unit per file) — see `aic readers``. What was said is kept per project in
aic's per-user state (`${XDG_STATE_HOME:-~/.local/state}/aic/<project>/readers/hints.json`, the names said): a
new name is said again, alone. Never with `--json`, never in a prompt, the hook's output or the project. Neovim
shows it once, as a notification, when `:w` compiles.

Changing an extension changes facts, not units: the graph's signature holds the engine's version and the
active extensions' file hashes, so the next compile takes the new facts as its baseline and asks nothing.

## Worked example: godot (builtin/godot)

`reader.json`: `{"language": ["gdscript", "godot_scene"], "detect": {"files": ["project.godot"]}}`.

`gdscript.scm`: `(signal_statement name: (name) @fact.signal)` makes `signal: start_game`;
`$Button.pressed.connect(_on_pressed)` and `connect("pressed", self, "_on_pressed")` make
`signal: pressed → _on_pressed` and a `@ref` to the handler; `start_game.emit()` / `emit_signal("hit")` make
`emits: start_game`.

`reader.py` reads the scenes (no grammar: plain lines). For each `[connection signal="pressed"
from="StartButton" to="." method="_on_StartButton_pressed"]` it finds the script of the `to` node (its own, or
the root script of the scene it instances), then adds a call from the emitting node's unit
(`hud.tscn:StartButton`) to the handler (`hud.gd:_on_StartButton_pressed`), `signal` facts on both, and calls
from the functions that emit that signal (`emits`) to the handler. So `aic touch` on a handler's concept shows
who triggers it:

    called from outside it:
      hud.tscn:StartButton -> hud.gd:_on_StartButton_pressed
    facts:
      signal: hud.gd:_on_StartButton_pressed  pressed ← hud.tscn:StartButton

## Python: python and flask (builtin/python, builtin/flask)

The base layer cuts Python by aic's own rule (split.py `_python`: top-level functions, classes and their methods,
module-level names, the `if __name__` block, the rest as `<module>`; the ids, pieces and hashes of aic's
old ast reader, so moving to the engine re-asked nothing). `python` (`reader.py` only) walks each unit's tree as the ast
reader did and resolves names across the project: calls through imports, `self.`/`cls.` methods, guessed
method calls, error paths, module names used, tests, fixtures, a test's requests, mains, commands, env / file /
SQL data. `flask` (`extends: python`, `detect: imports flask, quart`, and the Python files that import a module of
the project that does, through any chain of re-exports) uses python's project from `ctx.shared`:
routes with blueprint prefixes (also those `register_blueprint` gives in another file) and endpoints, error
handlers, hooks, CLI commands, factories, codes, session / g / config data; `python.scm` holds what a query says
alone (`abort(404)`: `@error.abort`; `render_template("x.html")`: `@link.template`). It drops the facts python
read inside the decorators it owns (a route's arguments are not code).

## JS/TS, C, Go, shell: javascript, c, go, shell and express, go-http, go-cli (builtin/, analyzer/)

These languages are read by the analyzer in `analyzer/` (`analyze.py`, `lang_js.py`, `lang_c.py`, `lang_go.py`,
`lang_sh.py`, `export.py`; moved from aiblob unchanged but for its grammars, the pinned language pack's: Python's
and bash's differ a little from aiblob's, see `analyze.py`'s `_stmt_expr`), so units, ids, pieces and facts are
those aiblob gave aic (`aic/tests/test_golden_foreign.py` checks them against its frozen output). The base layer
cuts them by the analyzer's rule (split.py `_analyzer`:
functions, methods, carved handlers `<GET /p>`, `<test name>`, the rest `<module>`; two functions on one line are
one unit). Their facts need the whole project at once (calls through require/import/exports, C's one namespace,
Go packages via go.mod, a script running `python x.py` or `node x.js`, a page's `<script src>`, package.json's
main / start): the first of these extensions to run analyses every file of these languages and Python, with
`ctx.context`, once per run (`ctx.shared["analyzer"]`; each file's parse kept in `ctx.memo`), and each takes its
part:

- `javascript` (javascript, typescript, tsx), `c`, `go`, `shell` (bash): every file of their languages; calls,
  error calls, callbacks (`ref`), files named (`ref` to the path), data, mains, scripts, tests, C table callbacks
  (hooks) and Go's `init`.
- `express` (extends javascript; `detect`: package or imports of express, router, koa(-router), fastify, restify,
  polka, hono, connect, node's http/https): routes (`app.get('/p', h)`, route chains, mounted prefixes, node:http
  `req.method === 'GET'` branches), middleware hooks, error handlers.
- `go-http` (extends go; imports net/http, chi, gorilla/mux, gin, echo, fiber, httprouter): routes, middleware
  hooks, not-found handlers. `go-cli` (extends go; imports cobra, urfave/cli): commands.

A framework's entry goes to the function that handles it, when the file that defines or registers it is one the
framework is active on. The carved units (`<GET /p>`) are the base layer's either way: units never depend on
which extensions are on.

## Languages

Every language the pinned pack can parse that is source code is read; data and markup (JSON, YAML, TOML, XML,
CSV, Markdown, LaTeX, ...) are not code, and CSS / SCSS stay one unit per file (a stylesheet has no function to
cut; a page's `<style>` is a template piece). The level is what the base layer alone gives (an extension adds
facts on top); "how": a tags query (vendored from the grammar's repository, or written for aic), the node-type
rule, a line rule, or the analyzer.

| language | extensions | level | how |
|---|---|---|---|
| python | .py (+ `#!` python scripts) | units + calls (python, flask extensions) | split.py's Python rule |
| javascript, typescript, tsx | .js .mjs .cjs .jsx .ts .mts .cts .tsx, .vue .svelte .astro | units + calls (javascript, express) | analyzer |
| c, go | .c .h, .go | units + calls (c; go, go-http, go-cli) | analyzer |
| bash | .sh .bash .bats (+ `#!` shell scripts) | units + calls (shell) | analyzer |
| rust, java, csharp, cpp, ruby, php, swift, scala, dart, elixir, lua | their usual ones | units + calls | tags query (vendored) |
| gdscript | .gd | units + calls (godot) | tags query (aic's) |
| godot_scene | .tscn .escn | units only (godot adds signals) | line rule |
| zig | .zig | units + calls | tags query (aic's) |
| asm | .asm .s .S .nasm | units + calls | line rule: labels, macros, `PROC`s; `call` / `bl` / `jal` |
| renpy | .rpy .rpym | units + calls | line rule (below) |
| erlang | .erl .hrl | units + calls | tags query (aic's) |
| commonlisp, elisp, clojure, scheme, racket, fennel, janet | .lisp .lsp .cl .asd, .el, .clj .cljs .cljc, .scm .ss .sld, .rkt, .fnl, .janet | units + calls | tags query (aic's) |
| haskell, purescript, elm, ocaml, fsharp | .hs, .purs, .elm, .ml, .fs .fsx | units + calls | tags query (aic's) |
| agda | .agda | units only | tags query (aic's) |
| r, pascal, ada, fortran | .r, .pas .pp .dpr .lpr, .adb .ads, .f90 .f95 .f03 .f08 | units + calls | tags query (aic's) |
| cmake, powershell, fish, vim, nix, sql | .cmake, .ps1 .psm1, .fish, .vim, .nix, .sql | units + calls | tags query (aic's) |
| verilog, vhdl, objc, puppet, rego, bicep, nqc, wat, wast | .v .sv .svh .vh, .vhd .vhdl, .m .mm, .pp, .rego, .bicep, .nqc, .wat, .wast | units + calls | tags query (aic's) |
| make, hcl, terraform, tablegen | .mk, .hcl, .tf, .td | units only | tags query (aic's) |
| kotlin, julia, nim, odin, haxe, glsl, hlsl, cuda | .kt .kts, .jl, .nim, .odin, .hx, .glsl .vert .frag .gdshader .gdshaderinc .fs, .hlsl, .cu .cuh | units + rough calls | node-type rule |
| matlab, d, v, actionscript, apex, arduino, bitbake, cairo, clarity, func, gleam, hack, hare, ispc, luau, pony, qmljs, solidity, squirrel, starlark, wgsl | .m, .d, .v .vsh, .as, .cls .trigger .apex, .ino, .bb .bbappend .bbclass, .cairo, .clar, .fc, .gleam, .hack .hhi, .ha, .ispc, .luau, .pony, .qml, .sol, .nut, .bzl .star, .wgsl | units + rough calls | node-type rule |
| perl, tcl, firrtl, magik, uxntal | .pl .pm, .tcl, .fir, .magik, .tal | units only | node-type rule |
| templates | .html .htm .jinja .jinja2 .j2 .twig; .erb .rhtml .eex .heex .leex | pieces (head, nav, form, `block`, ...) | aic/markup.py |

Not read (listed by `aic readers` when a project has them): groovy (its grammar in the pack has no structure to
cut), COBOL (paragraphs are not nodes in its grammar), `.mli` / `.fsi` signatures, fixed-form Fortran (`.f`), and
the languages the pack lacks (Crystal, CoffeeScript, Lean, Idris, SML, VB, ...). Build and config languages
(Dockerfile, Meson, GN, Ninja, Kconfig, Jsonnet, linker scripts) and generated code (LLVM IR, smali) are neither
read nor listed.

**One extension, two languages.** `languages.json` lists such an extension under each language it may be; aic's
`readers.CLASH` decides by the file's text, and a file it cannot place is not read (listed as not read: never a
wrong grammar's garbage units):

| extension | decided by | otherwise |
|---|---|---|
| `.m` | `#import` / `@interface` / `@implementation`: objc; `function` / `classdef` / `%` comments: matlab | Mercury (`:- module`), Mathematica: not read |
| `.v` | `endmodule`: verilog; `fn` / `module x` / `import`: V | Coq (`Theorem`, `Proof`, `Require`): not read |
| `.fs` | `#version`, `gl_Frag*`, `void main(`, GLSL `in` / `out` / `uniform`: glsl; `let` / `module` / `open` / `type`: fsharp | Forth: not read |
| `.cl` | starts with `(` (after `;` comments): commonlisp | OpenCL (`__kernel`): not read |
| `.pl` | perl | Prolog (a `head :- body` clause before any `use` / `my` / `sub` / `$x`): not read |
| `.pp` | `unit` / `program` / `begin`: pascal; `class` / `define` / `node`, `=>`: puppet | not read |
| `.d` | D | a make dependency file (`x.o: x.c`): not read |
| `.scm` | scheme | a tree-sitter query (`@capture`, `#eq?`): not read |
| `.cls` | `class` / `interface` / `enum`: apex | LaTeX (`\ProvidesClass`), VBA: not read |
| `.vue`, `.svelte` | `<script lang="ts">`: typescript | javascript |

`.s` / `.S` / `.asm` / `.nasm` are all assembly, of any dialect (the line rule needs no grammar: NASM, GAS and
MASM alike); `.r` is R; `.h` stays C.

**Special cases.**

- Ren'Py (`.rpy`): no grammar of its own (Python's refuses its statements), so a line rule: each top-level block is
  a unit, `label start`, `screen say`, `transform slide`, `image eileen happy`, `style button`, `init` and
  `init python` (any `init -1 python:` / `python early:`), to the next top-level statement; the top-level functions
  and classes of an `init python:` block are units of their own (parsed by Python's grammar). Calls: `jump x` /
  `call x` / `Jump("x")` / `Call("x")` to `label x`, `call screen x` / `show screen x` / `use x` / `Show("x")` to
  `screen x`, `at t` (a ref) to `transform t`, and `f(...)` on a line that is not dialogue to the scripts' Python.
- bats (`.bats`): shell, by the analyzer; each `@test "name" { ... }` is a unit `<test name>` and a test, `load x`
  sources `x.bash`, `run cmd` runs `cmd`, bats' `$output` / `$status` / `$lines` are no environment.
- ERB (`.erb`, `.html.erb`; EEx / HEEx): a template, not code: aic/markup.py blanks its `<% %>` tags and cuts the
  page into its HTML pieces. (The pack's embedded-template grammar only says where the tags are, which is all the
  blanking needs; markup.py stays stdlib and works without the engine.) An `.erb` that is no HTML stays one unit.
- Vue / Svelte / Astro: the javascript extension's, through the analyzer: their `<script>` blocks (and Astro's
  frontmatter) are JS or TS, everything else blanked, so the script's functions are units with calls and imports
  (`import Foo from './Foo.vue'` resolves); the template and the style are the file's `<module>`.

## Adding a language

See `queries/README.md`: a line in `languages.json`, then (for better units and calls) the grammar's tags query,
and a sample in `aic/tests/fixtures/readers/languages.json` (the test that measures its level).
