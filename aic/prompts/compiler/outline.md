---
description: Write the app's first concept doc from its code (aic concepts)
task: outline
model: opus
---
Write the CONCEPT DOC for the app whose code is below: the whole app as one tree of concepts, so that a person sees all
of it on one or two screens and can program it by editing concepts. Then the human owns it and writes in it in their
own style; aic keeps an index from each concept to the code.

Form (the human's style, follow it exactly):
- One concept per line, nested by indentation, four spaces per level. A child refines its parent.
- snake_case names, as a person would say them: verbs for features and steps (`sign_up`, `check_password`), nouns for
  things. Not the code's function names unless they read well.
- `// note` after a name only where the name alone would mislead or hides a rule worth seeing (a limit, a time
  window, who may do it). Notes are short (a few words) and rare: at most one line in four has one. Keep the numbers
  that matter (limits, windows) in them.
- `{ field, field }` on its own line for the shape of data, under the concept that owns it.
- Level one: the app itself, one line. Level two: its features as a user or a caller sees them (for example sign up,
  log in, notes, share, API, start up). Level three: the steps and rules of each feature. Level four: data shapes.
- Fold deeper detail: a step whose code holds several rules or branches of its own ends with ` >`, and those are left
  out (they can be expanded from the code later). Never deeper than four levels. About forty to sixty lines in all,
  up to eighty with the sections below.
- Only when the app has something a user SEES (web pages: templates, CSS, front-end JS; desktop or mobile
  screens: Qt .ui, XAML, Android layouts, SwiftUI views; game scenes and HUD: Godot .tscn scenes, .tres themes),
  two more level-two sections, last:
  `look`: `theme` with a `{ }` line of the real values that set the appearance (fonts, sizes, colours, as
  `{ font: sans-serif, width: 40rem, border: #2563eb }`), and `head` (web) or `loads` with a `{ }` line of what
  is loaded (external css and js, per-page title, meta; fonts, textures, sounds, scenes).
  Then one section named after what the app has: `pages` (web), `screens` (desktop, mobile), `scenes` (games).
  One concept per KIND, not per URL or instance (list pages, detail pages, form pages; menu, level, game over),
  the shared parts first and named once (`layout` with nav and flash messages, `hud`), forms with their
  `{ fields }`, ` >` on parts not detailed. Name what a person sees, so each maps to a piece of the code (a
  form, the nav, a block, a scene's node).
  Nothing a user sees (a library, a CLI, an API): neither section.
- Only when the app has settings, a level-two section `settings`, after all others: one concept per area (`auth`,
  `session`, `dev`), each with a `{ }` line of its settings and real values (`{ MAX_FAILED_LOGINS: 3, $SECRET_KEY:
  random if unset }`). `$NAME` is an environment variable; a bare NAME a config key, a constant or a settings-class
  field (`Settings.timeout`). Always the app's own constants and env vars; a framework's settings only where the app
  changes their default; nothing only tests set. A concept whose code uses a setting has `@NAME` after its name:
  `limit_failures @MAX_FAILED_LOGINS @LOGIN_WINDOW_SECONDS // per username, then 429`.
- No markdown: no bullets, headings, code fences, or blank lines inside the tree.
- Every feature, rule and piece of data someone could want to change has a place. Leave out tests.
Answer with tree = the doc text only.

{{code}}
