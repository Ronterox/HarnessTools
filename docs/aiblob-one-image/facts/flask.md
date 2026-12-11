# Fact sheet: the Flask notes app (`aiblob/demo/app`)

Checked 2026-12-04 on a disposable copy (Python 3.10.12, Flask 3.1.3, Werkzeug 3.1.9, pytest 9.2.0). Paths are relative to the app folder; `flask/...` paths are inside the installed Flask 3.1.3 package. TRIED = observed on the copy; PREDICTED = read from code only.

## 1. The great idea

A private notebook on the web: each person signs up, keeps their own text notes, and can hand out a secret read-only link to any one note; a script can list, add and delete the same notes with a personal key.

The code represents a **notebook with a lock**: people (`users`), pages (`notes`), a "copy of one page" link (`share_token`), a key for robots (`api_token`), and a doorman who counts wrong passwords (`login_attempts`).

Who uses it, by design: (a) a person in a browser, (b) a program holding an API token, (c) anyone holding a share link, with no account. In practice it is a demo subject built by an AI agent from `../SPEC.md` (INFERRED from its place under `aiblob/demo/`); real users: UNVERIFIED, none seen.

## 2. Run it

```
cd aiblob/demo/app
pip3 install --user flask pytest     # SPEC.md:10 (requirements.txt = "flask", "pytest", unpinned)
python3 -m pytest -q                 # tests
flask --app app run                  # or: python3 app.py  -> http://127.0.0.1:5000
```

What happened:
- Install: done with `uv venv` + `uv pip install -r requirements.txt` (15 packages). The literal `pip3 install --user` line: UNVERIFIED.
- Tests: `22 passed` in 14–18 s. Almost all of that is password hashing (2.7 s with hashing set to 1 round).
- `flask --app app run --host 127.0.0.1 --port 58417`: started, created `instance/notes.sqlite` (40 kB, empty tables).
- `python3 app.py`: started on the fixed address 127.0.0.1:5000 (`app.py:37`), served `/auth/login` with 200.
- Must be started from inside the app folder. From the parent folder: `Error: Failed to find Flask application or factory in module 'app'` (TRIED).
- Running the tests also leaves an empty `instance/` folder (`app.py:26`).
- Optional settings (environment): `SECRET_KEY` (TRIED), `SESSION_COOKIE_SECURE=1` and `FLASK_DEBUG=1` (UNVERIFIED), `app.py:17,21,37`.

## 3. Interact with it

Two doors plus a side window. No JavaScript, no static files, no command-line commands, no admin page.

| Way in | Who | What comes back |
|---|---|---|
| `GET/POST /auth/register` | anyone | form; success: 302 to `/` and a cookie; bad input: 400 + message |
| `GET/POST /auth/login[?next=/path]` | anyone | 302 to `next` or `/`; wrong: 401; locked: 429 |
| `POST /auth/logout` | anyone | 302 to login (`GET` gives 405, TRIED) |
| `GET /` | logged in | "Your notes", most recently edited first |
| `GET/POST /notes/new` | logged in | form; 302 to `/notes/<id>` |
| `GET /notes/<id>` | owner | title, body, Edit / Delete / Share buttons |
| `GET/POST /notes/<id>/edit` | owner | form; 302 back to the note |
| `POST /notes/<id>/delete` | owner | 302 to `/` + "Note deleted." |
| `POST /notes/<id>/share`, `/unshare` | owner | 302 to the note, which shows or drops the link |
| `GET /auth/token`, `POST` to regenerate | logged in | the 43-character API token |
| `GET /share/<token>` | anyone with the link | title, body, "Shared read-only by <username>" |
| `GET /api/notes` | token | 200, JSON list of own notes |
| `POST /api/notes` `{"title","body"?}` | token | 201, the new note as JSON |
| `DELETE /api/notes/<id>` | token | 204 (404 missing, 403 someone else's) |

- Browser door: not logged in gives 302 to `/auth/login?next=<path>`.
- API door: header `Authorization: Bearer <token>` or `X-API-Token: <token>` (`api.py:14-19`). No or bad token: 401 JSON. The login cookie does not open the API (401, TRIED). The API cannot edit or share.
- Errors are JSON `{error, message, status}` under `/api/` or when `Accept: application/json`; otherwise an HTML page (`errors.py:8-12`). Plain `curl` gets HTML.

## 4. Entry to exit

One typical use:

1. Start. `app.py:14 create_app` sets config, makes `instance/`, calls `db.py:84 init_app` (creates tables if missing, `db.py:59`), plugs in three blueprints and the error handlers (`app.py:28-32`).
2. Browser opens `/`. Before every request `auth.py:83 load_logged_in_user` reads the cookie; nobody is logged in, so `auth.py:88 login_required` redirects to `/auth/login?next=/`.
3. Sign up. `auth.py:108 register` checks the input, `auth.py:37 hash_password`, `models.py:50 create_user` (also mints the API token), writes `session["user_id"]` (`auth.py:126`).
4. List. `notes.py:32 index` calls `models.py:108 list_notes`, renders `templates/notes/index.html`.
5. Write a note. `notes.py:38 create` calls `notes.py:19 _read_form`, `models.py:86 create_note`, `db.py:74 execute` (INSERT + commit), redirects to `/notes/1`.
6. Read it. `notes.py:51 view` passes the gate `notes.py:10 get_owned_note` (404 missing, 403 not yours), renders `templates/notes/view.html`.
7. Share it. `notes.py:81 share` calls `models.py:44 new_token`, `models.py:116 save_note`; the page now shows the link.
8. A stranger opens `/share/<token>`. `notes.py:99 shared` calls `models.py:100 get_note_by_share_token`, renders `templates/share.html`. No login.
9. Leave. `auth.py:159 logout` empties the cookie. After every request `db.py:53 close_db` closes the database connection.

Other paths: log in with lockout (`auth.py:136`) · edit (`notes.py:57`) · delete (`notes.py:72`) · stop sharing (`notes.py:91`) · show/regenerate API token (`auth.py:166`) · API list/create/delete behind `api.py:22 token_required` (`api.py:36,42,60`) · any error (`errors.py:15 render_error`).

Parallel and background: the app starts no threads, timers or jobs (no such imports, checked). The only housekeeping, purging old failed-login rows, runs inline during a failed login (`auth.py:70-73`). Parallelism comes only from the server handling requests on several threads (Flask default, `flask/app.py:655`); each request opens its own SQLite connection (`db.py:48-49`).

## 5. Components

| Component | Lines | Why it exists | Why that name | Why it lives there | Without it |
|---|---|---|---|---|---|
| `app.py` | 37 | builds and wires the app | SPEC: "`app.py` is the entry point" | SPEC.md:4 | nothing starts (PREDICTED) |
| `db.py` | 87 | table definitions, open/close connection, `query`/`execute` | SPEC: "connection, schema init, query helpers" | SPEC.md:4 | nothing starts (`app.py:28`); no storage (PREDICTED) |
| `models.py` | 130 | `User` and `Note` shapes and all SQL about them | SPEC: "dataclasses and their load/save functions" | SPEC.md:4 | nothing can be read or saved (PREDICTED) |
| `auth.py` | 170 | sign-up, login, logout, password hashing, lockout, cookie, token page | SPEC names it and its contents | SPEC.md:4 | nobody can log in (PREDICTED) |
| `notes.py` | 104 | browser pages for notes + public share page | SPEC: "CRUD blueprint for notes" | SPEC.md:4 | every HTML page crashes, even login and the error page (`templates/base.html:18` links to `notes.index`); the API still works (TRIED) |
| `api.py` | 67 | JSON door for programs | SPEC: "JSON API blueprint" | SPEC.md:4 | `/api/...` is 404; browser pages unaffected (TRIED) |
| `errors.py` | 36 | one error answer, JSON or HTML by client | SPEC: "error handlers" | SPEC.md:4 | errors still have right status but API errors become HTML; 4 tests fail (TRIED) |
| `templates/` (9 files) | 114 | the HTML pages; `base.html` holds nav, CSS, messages | Flask's default template folder (`flask/app.py:234`) | SPEC.md:4 | every HTML page fails (`TemplateNotFound`); sign-up redirect and the API still work (TRIED) |
| `tests/test_app.py` | 305 | 22 checks through a fake browser | SPEC.md:7 names the file; `test_` is pytest's discovery rule | SPEC.md:7 | app runs; nothing guards changes |
| `requirements.txt` | 2 | install list | pip convention | SPEC.md:8 | install by hand |
| `instance/notes.sqlite` | made at run time | the data | Flask "instance folder" + `app.py:18` | `app.py:15` `instance_relative_config` | recreated empty at next start; all data gone (TRIED) |

## 6. Inside and outside

Own code: 631 lines of Python in 7 files, 114 lines of templates. Everything else is borrowed:

| Delegated to | Hand-off | Trusted to |
|---|---|---|
| Flask routing | `@bp.route(...)` e.g. `notes.py:49`; `app.py:29-31` | match URL to function; turn `<int:note_id>` into a number, 404 if not (`/notes/abc` gives 404, TRIED) |
| Flask session (signed cookie) | `auth.py:126,152` write, `auth.py:84` read, `auth.py:160` clear | sign the cookie with `SECRET_KEY` so users cannot change `user_id` |
| Flask `g` and teardown | `db.py:48-49`, `db.py:85` | give each request its own scratch space and call `close_db` after |
| Flask/Werkzeug `abort` + exceptions | `notes.py:13,15`, `auth.py:142`, `errors.py:36` | turn `abort(403)` into a call to `render_error` |
| Jinja templates | `render_template`, e.g. `notes.py:52`; `templates/notes/view.html:5` | escape user text (`<b>` shown as `&lt;b&gt;`, TRIED); `url_for` builds links |
| Werkzeug dev server | `app.py:37` or `flask run` | HTTP, threads. It prints "do not use in production" |
| SQLite (`sqlite3`) | `db.py:40`, `db.py:60,66,77` | durable file, unique usernames/tokens (`db.py:9,12,21`), row ids, locking between threads |
| `hashlib` / `hmac` | `auth.py:41`, `auth.py:49` | PBKDF2-SHA256, 200,000 rounds; constant-time compare |
| OS randomness (`secrets`) | `app.py:17`, `auth.py:40`, `models.py:45` | unguessable keys, salts, tokens |
| OS clock | `auth.py:32`, `models.py:54,87,117` | lockout window and timestamps |
| Disk | `app.py:26` | a writable `instance/` folder |
| Browser | `templates/register.html:7`, `templates/notes/form.html:6`, `app.py:19-20` | keep and resend the cookie; honour HttpOnly and SameSite=Lax (the only cross-site-request defence: forms carry no CSRF token); `required`/`minlength`/`maxlength` as a courtesy copy of server checks |
| Network | none | the app makes no outbound calls |

## 7. Interfaces and business logic

What the parts agree on:
- **Tables** (`db.py:6-36`): `users(id, username UNIQUE, password_hash, salt, api_token UNIQUE, created_at)`; `notes(id, user_id -> users, title, body, share_token UNIQUE or NULL, created_at, updated_at)`; `login_attempts(id, username, attempted_at)`. Times are Unix seconds as floats.
- **Row = dataclass**: `from_row` does `cls(**row)` (`models.py:21,36`), so columns and fields must match exactly.
- **DB helpers**: `query(sql, args=(), one=False)` returns rows, or one row/None; `execute(sql, args=())` returns `(lastrowid, rowcount)` and commits every statement (`db.py:64,74`).
- **Cookie**: `{"user_id": <int>}` plus Flask's flash messages; signed, readable, not encrypted (`eyJ1c2VyX2lkIjoxfQ` is `{"user_id":1}`).
- **Per-request fields**: `g.db`, `g.user` (cookie person or None), `g.api_user` (token person).
- **API note**: `{id, user_id, title, body, created_at, updated_at, shared: bool}`; the share token is never sent (`models.py:38-41`).
- **Gates**: decorators `login_required(view)` (`auth.py:88`) and `token_required(view)` (`api.py:22`); every blueprint object is called `bp`.

Business rules (the rest is plumbing):
1. **Mine only.** A note answers only to its owner: 404 if missing, 403 if someone else's (`notes.py:10-16`, `api.py:61-65`), enforced again in SQL (`models.py:128`).
2. **Five strikes.** 5 failed logins for one username inside 10 minutes gives 429, even with the right password; a success wipes the count (`auth.py:26-27,141-142,150`).
3. **Share = one secret link, read-only.** Sharing twice keeps the same link (`notes.py:83`, TRIED); "Stop sharing" kills it, sharing again makes a new one (`notes.py:93`).
4. **Two keys, two doors.** Password + cookie for the browser, token for the API; neither opens the other; regenerating the token revokes the old one (`api.py:25-28`, `models.py:77-81`).
5. **Input limits.** Username 1–64 characters and unique, password at least 8, title 1–200 after trimming (`auth.py:113-120`, `notes.py:23-26`). The title rule is written a second time for the API (`api.py:48-53`).

Plumbing: `db.py`, `errors.py`, `app.py`, `from_row`, `templates/base.html`.

## 8. State

| State | Lives | Written by | Read by | Reload | Second client | Server restart |
|---|---|---|---|---|---|---|
| Login cookie `session` | browser | Flask at `auth.py:126,152,160` | `auth.py:84` | survives | not shared | **lost** unless `SECRET_KEY` is set (both TRIED) |
| Flash message | same cookie | `flash()` e.g. `notes.py:75` | `templates/base.html:29` | shown once | no | lost with cookie |
| `SECRET_KEY` | server memory | `app.py:17`, random each start | Flask | – | shared | regenerated |
| Users, password hashes, API tokens | disk, `users` | `models.py:50,77` | `models.py:59-74` | yes | yes | yes |
| Notes and share tokens | disk, `notes` | `models.py:86,116,126` | `models.py:96-113` | yes | yes | yes |
| Failed-login rows | disk, `login_attempts` | `auth.py:64-77` | `auth.py:54` | yes | yes | yes: a lockout survives restart (TRIED) |
| `g.db`, `g.user`, `g.api_user` | server memory, one request | `db.py:49`, `auth.py:85`, `api.py:28` | views, templates | no | no | no |
| Copies of API token / share link | the user's script / whoever got the URL | user | sent back as header / URL | – | works anywhere | works (TRIED) |

There is no cache and no module-level changing variable; the server remembers nothing between requests except the secret key.

## 9. How to break it

| # | What | Result |
|---|---|---|
| 1 | Restart the server without `SECRET_KEY` | TRIED. Every browser is logged out (old cookie gives 302). Notes, API tokens, share links and lockouts all keep working. With `SECRET_KEY=fixed` the cookie survives. |
| 2 | Log out, then resend the old cookie | TRIED. Still logged in (200). Logout only empties the browser's copy; the server keeps no list of sessions. |
| 3 | Type 5 wrong passwords for someone else's username | TRIED. The owner's correct password now gets 429 for 10 minutes. Their already-open browser, API token and share links keep working. |
| 4 | Send 20 wrong guesses at the same moment | TRIED. All 20 answered 401 and were stored; none got 429. The count is checked (`auth.py:141`) before the slow hash and recorded after (`auth.py:146`). |
| 5 | Add a column to `notes` directly in SQLite | TRIED. Every page that loads a note is a 500 (`Note.__init__() got an unexpected keyword argument 'pinned'`), including share links and the API. Creating a note answers 500 yet the note **is saved**. Empty list, login and token pages keep working. |
| 6 | Delete `instance/notes.sqlite` while running | TRIED. SQLite silently makes an empty file; every data page is a 500 (`no such table: users`); login form and 404 page still render. Restart recreates empty tables. With a fixed `SECRET_KEY`, the old cookie for user #1 then logs in as the next person to register (xavier's cookie showed "yolanda"). |
| 7 | Change rules, keep tests green | TRIED, each `22 passed`: `LOGIN_WINDOW_SECONDS = 10` (lockout lasts 10 seconds; SPEC says 10 minutes); `PBKDF2_ITERATIONS = 1`; and, together, dropping the count reset on success, the same-link guard, the 200-character title cap and `SameSite=Lax`. |
| 8 | Log in once with a 400,000-character username, no account | TRIED. 401, and the database file grows from 40 kB to 840 kB. Login has no length cap (`auth.py:138`); sign-up has (`auth.py:115`). |
| 9 | Remove the 403 check in API delete (`api.py:64-65`) | TRIED. Bob's delete of Alice's note answers 204, one test fails, but the note survives: the SQL also checks the owner (`models.py:128`). |
| 10 | Remove the cookie reader (`auth.py:82`) | TRIED. 11 of 22 tests fail; every note page redirects to login. The API and share links keep working: they never read `g.user`. |

Also seen: an unknown username is refused in 17 ms, a known one in 256 ms (TRIED), so response time reveals which usernames exist. Usernames are case-sensitive: `alice` and `Alice` are two accounts (TRIED). Spec gap: SPEC asks for handlers 404/403/500; the code handles seven codes (`errors.py:5`). A cross-site forged POST: PREDICTED blocked only by SameSite=Lax.

## 10. Names

| Pattern | Example | Reason | Source |
|---|---|---|---|
| One file per job, named for the job | `auth.py`, `db.py`, `models.py`, `notes.py`, `api.py`, `errors.py` | the build prompt lists each file and its contents | RECORDED, SPEC.md:4 |
| App factory | `create_app(test_config=None)` | Flask's command line looks for this exact name | RECORDED, `flask/cli.py:67` |
| `bp` in every module | `auth.bp`, `notes.bp`, `api.bp` | short for Blueprint (a bundle of routes); names match Flask's tutorial | INFERRED |
| Route function = the action | `index`, `create`, `view`, `edit`, `delete`, `share`, `unshare` | links are built as `blueprint.function`, e.g. `url_for('notes.view')` | RECORDED (Flask endpoint rule, `templates/base.html:18`) |
| Data functions `verb_noun[_by_key]` | `get_user_by_token`, `list_notes`, `save_note` | "load/save functions" | INFERRED (SPEC.md:4 hints) |
| Leading underscore | `_safe_next`, `_read_form`, `_token_from_request` | helper private to its file | INFERRED (Python habit) |
| CAPITALS | `MAX_FAILED_LOGINS`, `LOGIN_WINDOW_SECONDS`, `SCHEMA`, `HANDLED_CODES` | fixed settings; the rule numbers live here | INFERRED (Python habit) |
| Tables plural; `*_at`, `*_token`, `*_id`; `idx_<table>_<col>` | `login_attempts.attempted_at` | time / secret string / link to another row / index | INFERRED |
| `now()` | `auth.py:30` | "Indirection so tests can move the clock." | RECORDED, comment `auth.py:31` |
| `instance/` | `instance/notes.sqlite` | Flask's folder for data that is not source code | RECORDED, `app.py:15,18` |
| `test_<behaviour>` | `test_login_rate_limited_after_five_failures` | pytest only runs functions that start with `test_` | RECORDED (pytest rule; file named in SPEC.md:7) |

No git history exists for the app (the folder is git-ignored), so nothing is RECORDED there.

Opaque or misleading to a newcomer:
- `g`: Flask's per-request scratch object, not a global. `g.user` (cookie) and `g.api_user` (token) are different fields set by different doors.
- `session`: not stored on the server; it is the signed cookie in the browser.
- `login_attempts`: holds only **failed** attempts.
- "token" means three things: API token (`users.api_token`, page `/auth/token`), share token (`/share/<token>`), both minted by one `new_token()` (`models.py:44`).
- `share` (POST, switch sharing on) vs `shared` (GET, the public page): one letter apart (`notes.py:81,99`).
- `register` twice: `auth.register` is the sign-up page, `errors.register` installs error handlers.
- `list_notes`, `create_note`, `delete_note` exist in both `api.py` (HTTP) and `models.py` (SQL); the tests add their own `create_note`.
- "notes" is a file, a table, a blueprint, a template folder and the database file name.

## 11. Jump in

1. **Add a field to a note** (say "pinned"). Table `db.py:16-24`, dataclass `models.py:25-32`, INSERT `models.py:89-91`, UPDATE `models.py:119-121`, form `notes.py:19-27` + `templates/notes/form.html`, API `api.py:46-54`. There are no migrations: an existing database file must be altered by hand or deleted, and columns must equal dataclass fields (break #5).
2. **Change the lockout rule.** Numbers at `auth.py:26-27`, the decision at `auth.py:141-142`, what is counted at `auth.py:54-61`. The tests pin the "5" but not the "10 minutes" (break #7).
3. **Let the API edit a note.** New route after `api.py:55`, reuse `models.py:116 save_note`; the title checks at `api.py:46-53` duplicate `notes.py:19-27`.
4. **Fix logins.** Stay logged in across restarts: set `SECRET_KEY` (`app.py:17`). Make logout real or stop the parallel-guess gap: `auth.py:83-85`, `auth.py:159-161`, `auth.py:141-146`.
