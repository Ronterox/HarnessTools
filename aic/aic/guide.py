"""`aic help`: how to work with aic, in CLI terms. Neovim's manual is nvim/doc/aic.txt (`:help aic`);
the full reference is README.md and PROTOCOL.md. tests/test_manual.py checks every `aic SUB` named here."""

GUIDE = """\
# How to work with aic

You write what the app is as one tree of concepts, the concept doc (`.aic/docs/app.aic`); aic indexes
the code against it, and a Claude Code worker builds what the code does not do yet.

## Set up, once per project
  `aic init`                  in the project root: `.aic/` and the worker's hooks (and, once, the
                              readers engine that reads the code: it downloads tree-sitter; without it a
                              doc with Python, JS/TS, C, Go or shell code will not compile)
  `aic init --allow CMD`      the worker may run CMD without asking, like './start test'
  `claude`                    the worker: in the project, inside tmux (restart one already running)
  Neovim                      the plugin in aic/nvim; its manual: `:help aic`

## A. An existing project
  `aic concepts`              writes `.aic/docs/app.aic` from the code (one model call; `--doc NAME`)
                              it is yours now: rename, add `// notes`, delete what you don't need
  `aic compile --doc app`     indexes the code against it: each line ok, mismatch or to build

## B. A new project, from zero
  write `.aic/docs/app.aic`   the app on the top line with its stack: `todo_app // python flask, sqlite`
                              features under it, four spaces a level, ` >` for what comes later
  `aic compile --doc app`     with no code yet, everything is to build
  then send it with one template (`aic submit --doc app --prompt NAME`):
    `grill`                   asks you about details and edge cases first, then plans and builds
    `plan`                    no questions: writes the doc's part out in full itself, then builds
    `build`                   builds the concepts as written
  plan and grill may rewrite the doc (backed up first; `aic grant --end` stops that)

## Every day
  edit the doc, then `aic compile --doc app`: new, changed and mismatched lines are pending
  `aic submit --doc app --prompt build`        sends every pending concept
      `--from N --to M` just those lines · `--now` interrupts the worker · `--no-tests`
      `--wait` sends it once you answered the permission prompt the worker shows
  `aic start`                  attach to the claude running here, or start one in a tmux window
      `--new` one more, for another task · `--wait` until you answered what it asks (trust, login)
  `aic show`                   go to the worker's tmux window: the one that asks you something first
  `aic ask --fork QUESTION`    ask a read-only copy of the worker, while it keeps working
  `aic hold` / `aic continue`  pause the worker at its next tool call / let it go
  when a turn ends having changed files, `aic watch` (Neovim starts it) recompiles the concept docs

## Explore (no model, except find and expand)
  `aic find QUESTION`         the concepts that answer a question, with their code
  `aic touch CONCEPT`         what changing it touches: code, shared concepts, callers, routes, tests
  `aic graph` · `aic tests TARGET` · `aic hover CONCEPT`
  `aic readers`               which reader extensions read the code here, and why; the languages read
                              generically, the frameworks with no extension yet and the code nothing reads
                              (`aic/readers/README.md`: every language and its level)
  `aic expand CONCEPT`        proposes a concept's children from its code (you add them)

## Pages and looks
  an app with something to see gets `look` (theme values, what it loads) and `pages`, `screens` or
  `scenes` (one concept per kind: web, desktop/mobile, game) in its first doc; a build that changes
  what a user sees asks the worker for screenshots

## Settings
  a last section `settings` holds the real values by area (`{ MAX_FAILED_LOGINS: 3, $SECRET_KEY: ... }`,
  `$` an env var); `@NAME` after a concept's name says its code uses that setting; compile checks both

## Run
  `aic run`                   what the project's `start` file can run; `aic run NAME` runs one
  builds keep `start` current; `aic submit --prompt start` asks the worker to write it

More: `aic -h`, `aic SUB -h`, README.md, PROTOCOL.md.
"""


def text(st):
    return st.md(GUIDE).rstrip("\n")
