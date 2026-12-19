---
description: Re-index a concept doc against the code, and report what does not match (aic compile on a concept doc)
task: concepts
---
The doc below is the human's CONCEPT DOC: their whole app as one tree of concepts, nested by indentation (a child
refines its parent). Every line is in the human's own style: read it as intent, never as syntax, and never report
style, naming or missing-detail nits. Common forms: `name` (a feature, a step, a rule), `// note` (a short
explanation), `name >` (more lies beneath, folded), `{ a, b, c }` (the shape of some data), `@NAME` after a name (a
setting under `settings`, `{ NAME: value }`; `$NAME` there is an environment variable).

aic keeps an INDEX from each concept to the code that implements it. Update it for what changed since the last index:
the concept lines and the code units under MAP NOW. Everything else is mapped already (the CODE INDEX shows where each
unit maps now): keep it, unless the changes make it wrong.

aic also reads the code itself, without a model, into a code graph: strong evidence of who calls whom, but it misses
dynamic calls (a function looked up by name, a callback stored in a dict), so the code has the last word. In the
CODE INDEX, `[...]` before a unit's summary is its entry point (a route with its methods and URL, an error handler, a
hook, a main, a command). Above each unit's source under MAP NOW, a `graph:` line gives what the graph found: its entry,
the app code it calls (`on error calls`: only on error paths), what calls it, the status codes it can produce
(`(abort)`: raised, so an error handler answers), the data it reads or writes (module names, `table:`, `env:`,
`session:`, `g:`, `config:`, `file:`, `asset:`, `css:`), the files and routes it refers to (templates, `url_for`), and
the entry points that reach it. Names in the unit's own file are written without the file. A template is in pieces
(`x.html:head`, `:nav`, `:form`, `:block content`…; `x.html` is the rest): it calls its pieces and uses the layout
it extends. A unit reached from a route belongs to what that route does; a helper serves the concepts of the units
that call it.

Answer with:
- concepts: one entry per concept line under MAP NOW. Add entries for other concept lines only when the changed code
  changes their mapping or makes them wrong.
  - line: the concept's doc line.
  - code: ids, exactly as in the CODE INDEX, of the app code that does this concept: the smallest units that do it
    (a template's piece, not the whole page), not everything they call. A parent may share units with its children.
    A data line (`{ ... }`) maps to where that data is defined (a class, a table schema). Tests are not in the index:
    aic finds them through the code graph.
  - status:
    - ok: the code does what the line and its note say.
    - mismatch: the line or its note says X and the code does Y (a number, a limit, a rule, a field, an order); the
      message says both. A `@NAME` on a line claims that line's code reads that setting: if it does not, that is a
      mismatch naming the setting. A value under `settings` that differs from the code is a mismatch.
    - to-build: no code does this yet (code: []); the message says in one line what is missing.
    - incoherent: the line contradicts its parent, a sibling or itself, or is too ambiguous to map; the message says why.
  - message: one line; empty when ok.
- symbols: one entry per code unit under MAP NOW (new or changed).
  - what: what it does, in under 12 words.
  - concepts: the doc lines of the concepts it serves. A helper serves the concepts that use it. [] only when no
    concept in the doc describes what it does: code the human has not put in the concept doc yet, which aic reports.
- summary: one or two sentences on how well the doc and the code match.
The source of new and changed units is below; Read other files when you need them.

{{doc}}

{{known}}

{{changed}}
