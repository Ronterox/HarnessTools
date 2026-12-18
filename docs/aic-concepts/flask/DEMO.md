# aic concept programming on the Flask demo app

The real outputs of each operation, run on 2026-12-07 on a copy of
`aiblob/demo/app/`: `app/` here, with its own `app/.aic/`. The original demo
was not touched. Every model call went through aic's `claude -p` path (the
Claude subscription; the shell running them had no `ANTHROPIC_API_KEY`).
Design: `aic/DESIGN.md` "Concept programming"; file formats and commands:
`aic/PROTOCOL.md` "Concepts".

`aic` below is `aic/bin/aic`, run from `app/`.

The concept doc is `app/.aic/docs/flask.aic`. Sections 1–10 were run when a
concept doc was a `.md` with a marker first line; section 11 moved it to
`.aic`. The doc's file name and doc line numbers below (`L16`, `line 16`,
`doc:16`, `--from 36`) are the `.aic` doc's, one less than those runs
printed. Code line numbers are unchanged.

## Setup

```
rsync -a --exclude __pycache__ --exclude instance aiblob/demo/app/ docs/aic-concepts/flask/app/
mkdir -p docs/aic-concepts/flask/app/.aic/docs
```

`aic init` was not used. It reuses an existing `.aic/` root above the cwd,
which is HarnessTools' own here. So it would have installed hooks there
instead of in the copy. Creating `.aic/` by hand is all a concept doc needs:
no hooks and no worker.

## 1. The first concept doc, written by aic from the code

```
$ aic concepts --doc flask
wrote .aic/docs/flask.aic: it is yours now; `aic compile --doc flask` indexes the code against it
```
1 call, Opus (the `outline` template), 13.8 s, $0.17. The first try (21.8 s,
$0.22) put a long note on nearly every line and folded almost nothing. I
tightened the template: notes are short and on at most one line in four, and a
step with several rules of its own is folded with ` >`. Then I deleted the
first doc and generated it again. The result, 61 concepts:

```
notes_app
    start_up
        load_config // SECRET_KEY random per start if unset
        set_cookie_rules // httponly, samesite lax, secure if env set
        open_database // sqlite in instance folder, foreign keys on
        create_tables
        register_features
        run_server
    sign_up
        check_username // required, max 64 chars, unique
        check_password // at least 8 chars
        hash_password // PBKDF2-SHA256, 200k rounds, random salt
        create_user
        start_session
    log_in
        limit_failures // 5 per username in 10 min, then 429
        check_password
        record_failure >
        clear_failures
        start_session
        go_to_next_page // local paths only, else notes list
    log_out
        end_session
    session
        load_current_user
        require_login // else redirect to log in with next
        show_nav
    notes
        list_notes // newest edit first
        write_note
        check_form >
        view_note
        edit_note
        delete_note
        check_owner // 404 missing, 403 not owner
    share
        share_note // reuses existing link
        stop_sharing
        read_shared_note // anyone with link, read-only
        show_share_link
    api_token
        show_token
        regenerate_token
    api
        authenticate // Bearer header or X-API-Token, else 401
        list_notes
        create_note >
        delete_note
        note_json
            { id, user_id, title, body, shared, created_at, updated_at }
    errors
        choose_format // JSON for /api/ or Accept json
        hide_internal_errors
        error_page
    data
        user
            { id, username, password_hash, salt, api_token, created_at }
        note
            { id, user_id, title, body, share_token, created_at, updated_at }
        login_attempt
            { username, attempted_at }
```

## 2. The first compile (full index)

```
$ aic compile --doc flask
compiled flask: asked about 61 concepts and 105 code units in 1 model call(s), 47.3s — 0 errors, 1 warnings, 0 info — The doc and the code match closely. Every concept line maps to code and I found no mismatches. The only code that no concept covers is requirements.txt.
```
The 105 units are 75 app units and 30 test units, from the Python `ast` and
one unit per template. The prompt was 56 kB. The call took 1 Sonnet call and
$0.22. Some lines of the index (`.aic/concepts/flask.index.json`):

```
16  limit_failures // 5 per username in 10 min, then 429 | auth.py:login, auth.py:recent_failures, auth.py:MAX_FAILED_LOGINS, auth.py:LOGIN_WINDOW_SECONDS, auth.py:now | 3 tests
35  check_owner // 404 missing, 403 not owner            | notes.py:get_owned_note, models.py:get_note | 1 test
45  authenticate // Bearer header or X-API-Token, else 401 | api.py:token_required, api.py:_token_from_request, models.py:get_user_by_token | 2 tests
57  { id, username, password_hash, salt, api_token, created_at } | db.py:SCHEMA, models.py:User
```

## 3. find (5 plain-language queries)

Each query is 1 Sonnet call over the index text, with no code sent: about
$0.03 and 6–8 s.

```
$ aic find how do I share a note
1. L37 notes_app/share/share_note — share_note: notes.py:share creates or reuses the share link
     notes.py:79-86 share, models.py:44-45 new_token, models.py:116-123 save_note
2. L40 notes_app/share/show_share_link — show_share_link: note page template displays the share controls/link
     templates/notes/view.html:1-16
3. L36 notes_app/share — share feature overall: share, unshare, shared views
     notes.py:79-86 share, notes.py:89-95 unshare, notes.py:98-104 shared
4. L39 notes_app/share/read_shared_note — how recipients read the shared note via link
     notes.py:98-104 shared, models.py:100-105 get_note_by_share_token, templates/share.html:1-7
(6.224s)

$ aic find where are failed logins counted
1. L16 notes_app/log_in/limit_failures — limit_failures: auth.py:recent_failures counts failures within the window
     auth.py:135-155 login, auth.py:54-61 recent_failures, auth.py:26-26 MAX_FAILED_LOGINS, auth.py:27-27 LOGIN_WINDOW_SECONDS, auth.py:30-32 now
2. L18 notes_app/log_in/record_failure — record_failure inserts each failed attempt (auth.py:record_failure)
     auth.py:64-73 record_failure
3. L60 notes_app/data/login_attempt — login_attempt table stores the failed attempts counted
     db.py:6-36 SCHEMA
(6.548s)

$ aic find what happens when a script sends a bad token
1. L45 notes_app/api/authenticate — api.py:token_required rejects bad Bearer/X-API-Token with 401
     api.py:22-31 token_required, api.py:14-19 _token_from_request, models.py:69-74 get_user_by_token
2. L52 notes_app/errors/choose_format — errors.py:wants_json returns JSON error for /api/ paths
     errors.py:8-12 wants_json
3. L51 notes_app/errors — errors handlers render the 401 response
     errors.py:34-36 register, errors.py:5-5 HANDLED_CODES
4. L53 notes_app/errors/hide_internal_errors — errors.py:render_error builds the error response
     errors.py:15-31 render_error
(7.746s)

$ aic find where is the password checked to be long enough
1. L11 notes_app/sign_up/check_password — check_password // at least 8 chars in sign-up, auth.py:register
     auth.py:107-132 register
(6.128s)

$ aic find how does an error become JSON instead of a page
1. L52 notes_app/errors/choose_format — errors.py:wants_json picks JSON for /api/ paths or Accept json
     errors.py:8-12 wants_json
2. L54 notes_app/errors/error_page — errors.py:render_error renders the JSON or HTML error page
     errors.py:15-31 render_error, templates/error.html:1-6
3. L53 notes_app/errors/hide_internal_errors — render_error also hides 500 details in either format
     errors.py:15-31 render_error
4. L51 notes_app/errors — errors.register attaches handlers for HANDLED_CODES
     errors.py:34-36 register, errors.py:5-5 HANDLED_CODES
(6.418s)
```

## 4. touch (3 concepts, no model call)

```
$ aic touch limit_failures
notes_app/log_in/limit_failures (line 16)
code:
  auth.py:135-155  login
  auth.py:54-61  recent_failures
  auth.py:26-26  MAX_FAILED_LOGINS
  auth.py:27-27  LOGIN_WINDOW_SECONDS
  auth.py:30-32  now
shares code with:
  L20 notes_app/log_in/start_session  via auth.py:login
  L21 notes_app/log_in/go_to_next_page  via auth.py:login
tests:
  tests/test_app.py:108-118  test_login_rate_limited_after_five_failures
  tests/test_app.py:121-130  test_rate_limit_expires_after_window
  tests/test_app.py:133-142  test_rate_limit_429_is_json_when_requested
(.339s)

$ aic touch share_note
notes_app/share/share_note (line 37)
code:
  notes.py:79-86  share
  models.py:44-45  new_token
  models.py:116-123  save_note
shares code with:
  L13 notes_app/sign_up/create_user  via models.py:new_token
  L33 notes_app/notes/edit_note  via models.py:save_note
  L38 notes_app/share/stop_sharing  via models.py:save_note
  L43 notes_app/api_token/regenerate_token  via models.py:new_token
tests:
  tests/test_app.py:192-212  test_share_link_is_read_only_and_revocable
(.425s)

$ aic touch check_owner
notes_app/notes/check_owner (line 35)
code:
  notes.py:10-16  get_owned_note
  models.py:96-97  get_note
shares code with:
  (nothing)
tests:
  tests/test_app.py:176-187  test_cannot_access_other_users_notes
(.403s)
```
(The times include Python's startup.)

## 5. expand one `>` node

```
$ aic expand api/create_note
1. Expand create_note
   @@ line 47
   -         create_note >
   +         create_note >
   +             read_json_object // 400 if body is not a JSON object
   +             check_title // required string, trimmed, max 200 chars else 400
   +             check_body // optional, defaults to empty, must be a string else 400
   +             insert_note // owner is the token's user, both timestamps set to now
   +             return_note // note_json, status 201
```
1 call, 4.5 s, $0.05. It is a proposal in the `aic fix --doc` shape, and the
doc's md5 was the same before and after. `aic expand --json` gives the fix
JSON that the `:Aic fix` float takes.

## 6. A new concept, written by hand, with no code yet

As the human, I added two lines under `notes` with Claude Code's Edit tool. The
aic hook did not refuse it: the copy has its own `.aic/`, and the hook guards
only this repo's `.aic/docs`.

```
35	        check_owner // 404 missing, 403 not owner
36	        export_notes // download all my notes as one JSON file
37	            { title, body, updated_at }
```

```
$ aic compile --doc flask
compiled flask: asked about 3 concepts and 0 code units in 1 model call(s), 8.9s — 0 errors, 1 warnings, 2 info — Doc and code match except export_notes (L36-37), which has no implementation anywhere in the app.
[mismatch/info] doc:36 to build: No export route or code exists that downloads all of a user's notes as one JSON file.
[mismatch/info] doc:37 to build: No export payload { title, body, updated_at } is built anywhere yet.
[unspecified/warning] requirements.txt:1 no concept covers requirements.txt: Python dependencies flask and pytest
```
The 3 concepts asked were the two new lines and their parent `notes`, whose
children changed.

Its build prompt was rendered only, not sent. No worker is attached.

```
$ aic render --prompt build --doc flask --from 37
[aic] Please build this concept of my app where it fits, following the code around it. Keep everything else working, and add tests.
----
Concept: notes_app > notes > export_notes   (concept doc `flask`, line 36)

As I wrote it, with its children:

    export_notes // download all my notes as one JSON file
        { title, body, updated_at }

Last compile: to-build — No export route or code exists that downloads all of a user's notes as one JSON file.

Where it fits (code from aic's index):
- parent notes (line 28): notes.py:7-7 (bp), models.py:24-41 (Note)
- sibling list_notes // newest edit first (line 29): notes.py:30-33 (index), models.py:108-113 (list_notes), templates/notes/index.html:1-13
- sibling write_note (line 30): notes.py:36-46 (create), models.py:86-93 (create_note), templates/notes/form.html:1-10
- sibling check_form > (line 31): notes.py:19-27 (_read_form)
- sibling view_note (line 32): notes.py:49-52 (view), templates/notes/view.html:1-16
- sibling edit_note (line 33): notes.py:55-67 (edit), models.py:116-123 (save_note), templates/notes/form.html:1-10
- sibling delete_note (line 34): notes.py:70-76 (delete), models.py:126-130 (delete_note)
- sibling check_owner // 404 missing, 403 not owner (line 35): notes.py:10-16 (get_owned_note), models.py:96-97 (get_note)

What it will touch (it has no code yet, so its parent's):
- notes.py: 7-7, 10-16, 19-27, 30-33, 36-46, 49-52, 55-67, 70-76
- models.py: 24-41, 86-93, 96-97, 108-113, 116-123, 126-130
- templates/notes/index.html: 1-13
- templates/notes/form.html: 1-10
- templates/notes/view.html: 1-16
- shared with: notes_app/share/share_note (line 39), notes_app/share/stop_sharing (line 40), notes_app/share/show_share_link (line 42), notes_app/api/list_notes (line 48), notes_app/api/create_note (line 49), notes_app/api/delete_note (line 50), notes_app/api/note_json/{ id, user_id, title, body, shared, created_at, updated_at } (line 52), notes_app/data/note (line 60), notes_app/data/note/{ id, user_id, title, body, share_token, created_at, updated_at } (line 61)
- tests: test_notes_crud, test_note_requires_title, create_note, test_note_body_is_escaped, test_cannot_access_other_users_notes
```

## 7. A code change in the copy

```diff
--- auth.py
-MAX_FAILED_LOGINS = 5
+MAX_FAILED_LOGINS = 3
--- notes.py (appended)
+@bp.route("/notes/count")
+@login_required
+def count():
+    return {"count": len(models.list_notes(g.user.id))}
```

```
$ aic compile --doc flask
compiled flask: asked about 1 concepts and 2 code units in 1 model call(s), 6.6s — 1 errors, 2 warnings, 2 info — The login rate limit doesn't match the doc: L16 says 5 failures per username, but MAX_FAILED_LOGINS is 3. The new /notes/count route isn't described by any concept in the doc.
[mismatch/error] doc:16 Doc says 5 failures per username in 10 min, but auth.py:26 sets MAX_FAILED_LOGINS = 3 (the window is still 10 min). The test named 'after_five_failures' will likely fail.
[mismatch/info] doc:36 to build: No export route or code exists that downloads all of a user's notes as one JSON file.
[mismatch/info] doc:37 to build: No export payload { title, body, updated_at } is built anywhere yet.
[unspecified/warning] notes.py:107 no concept covers notes.py:count: Login-required route returning the user's note count as JSON
[unspecified/warning] requirements.txt:1 no concept covers requirements.txt: Python dependencies flask and pytest
```
The 2 units asked were the changed `MAX_FAILED_LOGINS` and the new `count`.
The 1 concept asked was `limit_failures`, whose code holds that constant.
Every other unit was only re-scanned, and its new line numbers come from the
scan. Whether that test fails was not checked: Flask is not installed here.

A compile with nothing changed:
```
$ aic compile --doc flask
compiled flask: asked about 0 concepts and 0 code units in 0 model call(s), 0.0s — 1 errors, 2 warnings, 2 info — (the last summary)
```

## 8. Incremental cost

From `.aic/concepts/usage.json` and the compile lines.

| compile | concepts asked | units asked | model calls | time | cost |
|---|---|---|---|---|---|
| first (full index) | 61 | 105 | 1 | 47.3 s | $0.223 |
| after adding `export_notes` | 3 | 0 | 1 | 8.9 s | $0.046 |
| after the code change | 1 | 2 | 1 | 6.6 s | $0.047 |
| nothing changed | 0 | 0 | 0 | 0.0 s | $0 |

An incremental compile took 1 call, about 7–9 s and $0.05, against 47 s and
$0.22 for the full index. Most of the incremental prompt is the doc and the
one-line-per-unit code index, which grow with the app. The source sent grows
only with the change.

## 9. Neovim

`gd` on a concept line jumps to its first code span, read from the index. It
is tested in `nvim/tests/smoke.lua` against a fake index, and was run once on
this copy (section 11). Concept diagnostics are now always written to `.aic/concepts/`. The
editor loads them from there, with or without a worker (see section 10). See
DESIGN.md for what fuller editor support would need.

## 10. After the review fixes: to-build → ok

These were re-run on the same copy after the review fixes (`aic/DESIGN.md`
"Concept programming" has the rules).

**A finding on the way.** The new concept hash also covers the ancestors'
lines, so the first compile after the change asked about all 63 concepts
again. Their code had not changed, so none of it was in the prompt. The
model judged each concept from one-line summaries and called
`limit_failures` ok, which lost the `3 ≠ 5` mismatch:

```
compiled flask: asked about 63 concepts and 1 code units in 1 model call(s), 26.5s — 0 errors, 9 warnings, 2 info — ...
```

The fix: a concept that is asked because its doc line changed now gets the
source of the code it maps to now. That is the "Unchanged code the concepts
above map to now" block, tested in `test_parent_note_reasks_children`. I then
deleted the index to rebuild it:

```
$ aic compile --doc flask   (index deleted: a full index)
compiled flask: asked about 63 concepts and 107 code units in 1 model call(s), 48.7s — 1 errors, 2 warnings, 2 info — The code matches the doc almost everywhere. Two gaps: login lockout is 3 failures in code but 5 in the doc (L16), and export_notes (L36-37) has no code.
cost 0.2053065
[mismatch/error] doc:16 Doc says 5 failures per username in 10 min; auth.py:26 MAX_FAILED_LOGINS = 3 locks out after 3. Tests expect 5, so they fail.
[mismatch/info] doc:36 to build: No export route or JSON download of all notes exists. notes.count is an unrelated count endpoint.
[mismatch/info] doc:37 to build: No export format { title, body, updated_at } is defined in code.
[unspecified/warning] notes.py:107 no concept covers notes.py:count: Returns the user's note count as JSON
[unspecified/warning] requirements.txt:1 no concept covers requirements.txt: Python dependencies: flask, pytest
```

**Add a concept by hand** (doc line 38, under `notes`):
```
        duplicate_note // copy one of my notes; the copy's title ends with (copy)
```
```
$ aic compile --doc flask
compiled flask: asked about 2 concepts and 0 code units in 1 model call(s), 7.0s — 1 errors, 2 warnings, 3 info — ...
[mismatch/info] doc:38 to build: No code duplicates a note or appends '(copy)' to the title. A grep for copy/duplicate finds nothing in the app.
```

**Implement it in the code** (`notes.py`):
```python
@bp.route("/notes/<int:note_id>/duplicate", methods=("POST",))
@login_required
def duplicate(note_id):
    note = get_owned_note(note_id)
    copy_id = models.create_note(g.user.id, note.title + " (copy)", note.body)
    flash("Note copied.")
    return redirect(url_for("notes.view", note_id=copy_id))
```
```
$ aic compile --doc flask
compiled flask: asked about 3 concepts and 1 code units in 1 model call(s), 9.8s — 1 errors, 2 warnings, 2 info — duplicate_note (L38) matches the code. export_notes (L36) and its data shape (L37) have no implementation. notes.py:count isn't in the doc.
asked: concepts notes/export_notes, notes/export_notes/{ title, body, updated_at }, notes/duplicate_note; code notes.py:duplicate
L38 ok ['notes.py:duplicate', 'models.py:create_note', 'notes.py:get_owned_note'] hash set: True

$ aic compile --doc flask
compiled flask: asked about 0 concepts and 0 code units in 0 model call(s), 0.0s — ...
```
- **To-build → ok in one call.** New code was found, so every to-build
  concept was asked along with it: `duplicate_note` and both lines of
  `export_notes`, which stay to-build. The next compile made no call.
- **Not a code review.** My route had a bug: `models.create_note` returns a
  `Note`, not an id. The model still called the concept ok: the `concepts`
  template checks the concept against its code, not the code's correctness.
  `aic compile FILE` is the tool for that. I fixed the route
  (`copy = …; note_id=copy.id`), and the next compile asked only about the
  changed unit and the to-build concepts:
  ```
  compiled flask: asked about 3 concepts and 1 code units in 1 model call(s), 6.6s — 1 errors, 2 warnings, 2 info — Duplicate (L38) is implemented and matches its note. ...
  L38 ok ['notes.py:duplicate', 'notes.py:get_owned_note', 'models.py:create_note']
  ```
- **Nothing left behind.** After these runs, `.aic/compilers.json` is `[]`,
  the copy's directory under `~/.claude/projects/` is empty, and `aic status`
  says `compiling: False`. I deleted the 11 one-off sessions left by the
  earlier runs with the same code.

| compile (after the fixes) | concepts asked | units asked | calls | time | cost |
|---|---|---|---|---|---|
| full index (deleted index) | 63 | 107 | 1 | 48.7 s | $0.205 |
| after adding `duplicate_note` | 2 | 0 | 1 | 7.0 s | $0.048 |
| after implementing it | 3 | 1 | 1 | 9.8 s | $0.056 |
| after fixing the route | 3 | 1 | 1 | 6.6 s | $0.047 |
| nothing changed | 0 | 0 | 0 | 0.0 s | $0 |

## 11. `.aic`: the extension is the concept doc

Run on 2026-12-07 after concept docs became `.aic/docs/<name>.aic` (no
marker line). The doc was moved by hand: `flask.md` minus its first line
became `flask.aic`, so every concept moved up one line. The index and the
diagnostics are keyed by the doc's name (`flask.index.json`,
`diagnostics.flask.json`), so nothing else was renamed. The first compile
re-matched the concepts by their text and only rewrote their lines, with no
model call:

```
$ aic compile --doc flask
compiled flask: asked about 0 concepts and 0 code units in 0 model call(s), 0.0s — 1 errors, 2 warnings, 2 info — Duplicate (L39) is implemented and matches its note. Export (L37) and its data shape (L38) have no code yet.
```
The summary is the last model's prose, so its `L39`/`L37`/`L38` were the old
lines. I changed them by hand to `L38`/`L36`/`L37` in `flask.index.json` and
`diagnostics.flask.json`. The model was not asked again.

```
$ aic touch limit_failures
notes_app/log_in/limit_failures (line 16) [mismatch]
code:
  auth.py:135-155  login
  ...

$ aic find where are failed logins counted
1. L16 notes_app/log_in/limit_failures — limit_failures uses auth.py:recent_failures to count failures in the window
2. L18 notes_app/log_in/record_failure — record_failure stores each failed attempt (auth.py:record_failure)
3. L63 notes_app/data/login_attempt — login_attempt table holds the failure rows being counted

$ aic expand create_note
1. Expand create_note
   @@ line 50
   -         create_note >
   +         create_note >
   +             parse_json_object // else 400, silent on bad JSON
   ...

$ aic render --prompt build --doc flask --from 36
...
Concept: notes_app > notes > export_notes   (concept doc `flask`, line 36)
```
find and expand were one model call each (about 4 s). Lines now:
`limit_failures` 16, `export_notes` 36, `duplicate_note` 38, `create_note` 50.

Neovim, headless, with the plugin and `filetype plugin on` / `syntax on`:
opening `.aic/docs/flask.aic` gave filetype `aic`, its syntax, indent folds,
and the 3 doc-line diagnostics (the first on line 16). `gd` on line 16 went
to `auth.py` 135–155, selected ("code span 1 of 5").

## 12. The code graph

Run on 2026-12-07 after aic got a code graph (`aic/graph.py`; design: DESIGN.md
"Concept programming", format: PROTOCOL.md "Concepts"). It is built without a
model from the same units, and it ports aiblob's analyzer
(`aiblob/analyze.py`) to Python's `ast`. Before the runs below, the index and
diagnostics were copied to
`/tmp/claude-1000/s/176561046379/scratchpad/graph-before/`.

```
$ aic graph
route          POST /api/notes                          api.py:create_note
route          DELETE /api/notes/<int:note_id>          api.py:delete_note
route          GET /api/notes                           api.py:list_notes
route          GET,POST /auth/login                     auth.py:login
route          POST /auth/logout                        auth.py:logout
route          GET,POST /auth/register                  auth.py:register
route          GET,POST /auth/token                     auth.py:token
route          GET /notes/count                         notes.py:count
route          GET,POST /notes/new                      notes.py:create
route          POST /notes/<int:note_id>/delete         notes.py:delete
route          POST /notes/<int:note_id>/duplicate      notes.py:duplicate
route          GET,POST /notes/<int:note_id>/edit       notes.py:edit
route          GET /                                    notes.py:index
route          POST /notes/<int:note_id>/share          notes.py:share
route          GET /share/<token>                       notes.py:shared
route          POST /notes/<int:note_id>/unshare        notes.py:unshare
route          GET /notes/<int:note_id>                 notes.py:view
error-handler  error handler 400,401,403,404,405,429,500 errors.py:render_error
hook           hook before_app_request                  auth.py:load_logged_in_user
hook           hook teardown_appcontext                 db.py:close_db
main           python app.py                            app.py:__main__
factory        app factory                              app.py:create_app
test           22 test functions
108 units, 194 call edges, 44 entry points
```
The URLs carry the blueprints' `url_prefix`, the error handler's codes come
from `for code in HANDLED_CODES: app.register_error_handler(code, …)`, and
`close_db` is a hook through `app.teardown_appcontext(close_db)`. Building it
took 0.03 s.

**Cross-check against aiblob.** aiblob's `analyze()` ran over the same files
(`aiblob/.venv`, aiblob unchanged), and its per-function calls, error calls,
functions passed as values, data and file refs were compared with aic's
edges, module-level code taken as one `<module>`:

| edges | both | aiblob only | aic only |
|---|---|---|---|
| calls | 130 | 0 | 64: tests to the routes they request (`client.post("/auth/login")`), and tests to their pytest fixtures |
| calls on error paths | 1 | 0 | 0 |
| functions passed as values | 2 | 0 | 23: `url_for` endpoints, from code and templates |
| data | 47 | 0 | 14: env vars, `app.config` keys, SQL tables of `db.py:SCHEMA`, test constants |
| file refs (templates, `extends`) | 17 | 0 | 0 |
| abort → error handler | 6 | 0 | 0 |

Entries match too; aic's routes also have the url prefix and every method
(aiblob: `POST /login`; aic: `GET,POST /auth/login`), and aic lists
`create_app` as the app factory. The same comparison on aic's own code (885
units) found kinds of edges aic missed, all fixed: imports inside
functions, `self.attr = Cls()` then `self.attr.m()`, `Cls(...).m()`, calling
an instance (`__call__`), a module name used as `NAME.match(...)`,
`A, B = mod.A, mod.B` aliases, a method bound in a class body
(`run_cli = CliTest.run_cli`), `x[k].m()` with one app method `m`, and a call
made on both paths (now an edge of both kinds). What aiblob still has and aic does not: its
`.close()` guesses (`os.close(fd)` resolved to the one app class with a
`close` method: aic never guesses a common method name), and `__call__` of
objects passed as values. aiblob also cuts `if args.cmd == "x":` branches into
units of their own; aic keeps them in their function.

**Prompt size.** The same doc and code, without an index (a full index):
57,258 bytes before, 68,768 after (+20%): a `graph:` line above each unit's
source, and `[GET,POST /auth/login]` in the CODE INDEX. An incremental prompt
(after `MAX_FAILED_LOGINS = 4`, from the old index) went from 17,662 to
18,796 bytes (+6%). The line of `auth.py:login`:

```
graph: [GET,POST /auth/login]; calls _safe_next, clear_failures, recent_failures, verify_password, models.py:get_user_by_username; on error calls record_failure; codes 302, 401, 429 (abort); data MAX_FAILED_LOGINS, session, session:user_id; refs templates/login.html
```
A test's line says what it exercises:
```
graph: exercises GET,POST /auth/login, POST /auth/logout, GET,POST /auth/register; data auth.py:LOGIN_WINDOW_SECONDS
```

**A full index with the graph** (the index deleted; one Sonnet call through
`claude -p`):

```
$ aic compile --doc flask
compiled flask: asked about 64 concepts and 108 code units in 1 model call(s), 47.4s — 1 errors, 2 warnings, 2 info — The doc and code mostly match. Two gaps: L16 says 5 failed logins per username, but `auth.py:26` sets MAX_FAILED_LOGINS = 3, and export_notes (L36–37) has no code. `/notes/count` exists in code but not in the doc.
```

| full index | input tokens | output tokens | time | cost |
|---|---|---|---|---|
| section 10 (no graph) | 32,910 | 9,631 | 48.7 s | $0.205 |
| with the graph | 38,121 | 8,721 | 47.4 s | $0.240 |

Of the $0.035, about $0.02 is the 5.8k-token system prompt that the earlier
run read from the cache and this one wrote. The diagnostics are the same five
items (the `3 ≠ 5` mismatch, the two to-build lines, `notes.py:count` and
`requirements.txt` unspecified). 25 of the 64 concepts map differently:

- Closer to the code: `regenerate_token` gained `models.py:new_token` (which
  it calls), `open_database` took `db.py:init_app` instead of
  `app.py:create_app`, and the parents `notes`, `api` and `errors` now hold
  their routes and `render_error`.
- Helpers dropped from a step whose route only calls them: `create_user`
  lost `new_token` and `User`, `read_shared_note` lost `get_user`,
  `view_note` lost `get_note`, `duplicate_note` lost `get_owned_note`
  (the template asks for "the units that do it, not everything they call").
- Tests: 45 test mappings instead of 62. The model listed fewer tests per
  concept; `aic touch` now finds the tests through the graph either way.

The next compile, with nothing changed, made no call.

**touch before:**
```
$ aic touch limit_failures
notes_app/log_in/limit_failures (line 16) [mismatch]
code:
  auth.py:135-155  login
  auth.py:54-61  recent_failures
  auth.py:26-26  MAX_FAILED_LOGINS
  auth.py:27-27  LOGIN_WINDOW_SECONDS
  auth.py:30-32  now
shares code with:
  L17 notes_app/log_in/check_password  via auth.py:login
  L19 notes_app/log_in/clear_failures  via auth.py:login
  L20 notes_app/log_in/start_session  via auth.py:login
  L21 notes_app/log_in/go_to_next_page  via auth.py:login
tests:
  tests/test_app.py:108-118  test_login_rate_limited_after_five_failures
  tests/test_app.py:121-130  test_rate_limit_expires_after_window
  tests/test_app.py:133-142  test_rate_limit_429_is_json_when_requested

$ aic touch share_note
notes_app/share/share_note (line 40)
code:
  notes.py:79-86  share
  models.py:44-45  new_token
  models.py:116-123  save_note
shares code with:
  L13 notes_app/sign_up/create_user  via models.py:new_token
  L33 notes_app/notes/edit_note  via models.py:save_note
  L41 notes_app/share/stop_sharing  via models.py:save_note
tests:
  tests/test_app.py:192-212  test_share_link_is_read_only_and_revocable
```
**touch after** (the new index; the graph adds everything from `reached from:`
on; `.09 s` with Python's startup):
```
$ aic touch limit_failures
notes_app/log_in/limit_failures (line 16) [mismatch]
code:
  auth.py:135-155  login
  auth.py:54-61  recent_failures
  auth.py:26-26  MAX_FAILED_LOGINS
  auth.py:27-27  LOGIN_WINDOW_SECONDS
  auth.py:30-32  now
shares code with:
  L17 notes_app/log_in/check_password  via auth.py:login
  L19 notes_app/log_in/clear_failures  via auth.py:login
  L20 notes_app/log_in/start_session  via auth.py:login
  L21 notes_app/log_in/go_to_next_page  via auth.py:login
tests:
  tests/test_app.py:108-118  test_login_rate_limited_after_five_failures
  tests/test_app.py:121-130  test_rate_limit_expires_after_window
  tests/test_app.py:133-142  test_rate_limit_429_is_json_when_requested
reached from:
  GET,POST /auth/login  auth.py:login (its code)
called from outside it:
  auth.py:record_failure -> auth.py:now  (L18 notes_app/log_in/record_failure)
status codes:
  302  auth.py:login
  401  auth.py:login
  429  abort in auth.py:login, handled by errors.py:render_error
on error paths:
  auth.py:login -> auth.py:record_failure
data shared with other concepts:
  auth.py:LOGIN_WINDOW_SECONDS  L18 notes_app/log_in/record_failure
  session  L9 notes_app/sign_up (+5 under it), L22 notes_app/log_out (+1 under it)
  session:user_id  L9 notes_app/sign_up (+5 under it), L24 notes_app/session (+1 under it)
  table:login_attempts  L6 notes_app/start_up/create_tables, L18 notes_app/log_in/record_failure, L19 notes_app/log_in/clear_failures, L58 notes_app/data (+6 under it)
other data: auth.py:MAX_FAILED_LOGINS
templates:
  templates/login.html  (auth.py:login)
  templates/base.html  (templates/login.html)
tests that reach it (code graph): 7, 4 not listed above, nearest first:
  tests/test_app.py:test_login_next_does_not_open_redirect (1 hop)
  tests/test_app.py:test_cannot_access_other_users_notes (2 hops)
  tests/test_app.py:test_login_logout (2 hops)
  tests/test_app.py:test_share_link_is_read_only_and_revocable (2 hops)

$ aic touch share_note
notes_app/share/share_note (line 40)
code:
  notes.py:79-86  share
  models.py:44-45  new_token
  models.py:116-123  save_note
shares code with:
  L33 notes_app/notes/edit_note  via models.py:save_note
  L41 notes_app/share/stop_sharing  via models.py:save_note
  L46 notes_app/api_token/regenerate_token  via models.py:new_token
tests:
  tests/test_app.py:192-212  test_share_link_is_read_only_and_revocable
reached from:
  POST /notes/<int:note_id>/share  notes.py:share (its code)
  GET,POST /notes/<int:note_id>/edit  notes.py:edit (1 hop)
  POST /notes/<int:note_id>/unshare  notes.py:unshare (1 hop)
  GET,POST /auth/register  auth.py:register (2 hops)
  GET,POST /auth/token  auth.py:token (2 hops)
called from outside it:
  models.py:create_user -> models.py:new_token  (L13 notes_app/sign_up/create_user)
  models.py:regenerate_api_token -> models.py:new_token  (L46 notes_app/api_token/regenerate_token)
  notes.py:edit -> models.py:save_note  (L28 notes_app/notes, L33 notes_app/notes/edit_note)
  notes.py:unshare -> models.py:save_note  (L39 notes_app/share, L41 notes_app/share/stop_sharing)
status codes:
  302  notes.py:share
data shared with other concepts:
  table:notes  L6 notes_app/start_up/create_tables, L29 notes_app/notes/list_notes, L30 notes_app/notes/write_note, L34 notes_app/notes/delete_note, L35 notes_app/notes/check_owner, L38 notes_app/notes/duplicate_note, L42 notes_app/share/read_shared_note, L49 notes_app/api/list_notes, L50 notes_app/api/create_note, L51 notes_app/api/delete_note, L58 notes_app/data (+6 under it)
tests that reach it (code graph): 16, 15 not listed above, nearest first:
  tests/test_app.py:test_cannot_access_other_users_notes (1 hop)
  tests/test_app.py:test_notes_crud (2 hops)
  tests/test_app.py:test_regenerating_token_revokes_old_one (3 hops)
  tests/test_app.py:test_api_cannot_delete_other_users_note (4 hops)
  tests/test_app.py:test_api_crud_with_token (4 hops)
  tests/test_app.py:test_api_validates_input (4 hops)
  tests/test_app.py:test_login_logout (4 hops)
  tests/test_app.py:test_login_next_does_not_open_redirect (4 hops)
  (+7 more)
```
`limit_failures` now says that the 429 goes through `errors.py:render_error`,
that its table and `LOGIN_WINDOW_SECONDS` are shared with `record_failure`,
and that four more tests log in through it. `share_note` now says which
routes reach `save_note` and `new_token` (edit, unshare, register, token),
and the 15 tests that reach its code although the model mapped one.

```
$ aic graph --concept limit_failures
notes_app/log_in/limit_failures (line 16): 5 units
auth.py:login  [GET,POST /auth/login]
  calls:         auth.py:_safe_next, auth.py:clear_failures, auth.py:recent_failures, auth.py:verify_password, models.py:get_user_by_username
  on error:      auth.py:record_failure
  called by:     tests/test_app.py:login, tests/test_app.py:test_login_next_does_not_open_redirect, tests/test_app.py:test_rate_limit_429_is_json_when_requested
  uses:          auth.py:MAX_FAILED_LOGINS
  data:          session, session:user_id
  refs:          templates/login.html
  referenced by: auth.py:login_required, auth.py:logout, templates/base.html
  errors handled by: errors.py:render_error
  codes:         302, 401, 429 (abort)
  reached from:  GET,POST /auth/login (auth.py:login, 0 hops); 7 tests
auth.py:recent_failures
  calls:         auth.py:now, db.py:query
  called by:     auth.py:login
  uses:          auth.py:LOGIN_WINDOW_SECONDS
  data:          table:login_attempts
  reached from:  GET,POST /auth/login (auth.py:login, 1 hop); 7 tests
auth.py:MAX_FAILED_LOGINS
  used by:       auth.py:login
  reached from:  GET,POST /auth/login (auth.py:login, 1 hop); 7 tests
auth.py:LOGIN_WINDOW_SECONDS
  used by:       auth.py:recent_failures, auth.py:record_failure, tests/test_app.py:test_rate_limit_expires_after_window
  reached from:  GET,POST /auth/login (auth.py:login, 2 hops); 7 tests
auth.py:now
  called by:     auth.py:recent_failures, auth.py:record_failure
  reached from:  GET,POST /auth/login (auth.py:login, 2 hops); 7 tests
```

### 12b. After the review: tests from the graph

Tests are no longer sent to the model or mapped by it: a concept's tests are
the ones the code graph finds reaching its code (DESIGN.md "Concept
programming"). The index also records the graph reader's signature, so a new
graph.py takes the new graph hashes as a baseline instead of re-asking every
concept.

| prompt | with the graph | tests left out |
|---|---|---|
| full index | 68,768 B | 49,326 B (−28%; 57,258 B before the graph) |
| incremental (`MAX_FAILED_LOGINS = 4`) | 18,796 B | 15,165 B |

The output was not measured with a real call. In the last full answer, the
31 test summaries and the concepts' test lists were about 5.5k of its 19k
characters.

On this index nothing changed, so the next compile made no call. It rewrote
the concepts' tests from the graph and took the new graph hashes as its
baseline:

```
$ aic compile --doc flask
compiled flask: asked about 0 concepts and 0 code units in 0 model call(s), 0.1s — 1 errors, 2 warnings, 2 info — ...

$ aic touch limit_failures      (its tests now; the rest as above)
tests:
  tests/test_app.py:90-97  test_login_next_does_not_open_redirect
  tests/test_app.py:133-142  test_rate_limit_429_is_json_when_requested
  tests/test_app.py:121-130  test_rate_limit_expires_after_window
  tests/test_app.py:176-187  test_cannot_access_other_users_notes
  tests/test_app.py:77-87  test_login_logout
  tests/test_app.py:108-118  test_login_rate_limited_after_five_failures
  tests/test_app.py:192-212  test_share_link_is_read_only_and_revocable
```
