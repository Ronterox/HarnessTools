# v5 map, Flask

One large SVG, 9312×4308 px, read as an overview plus 63 eye-sized close-ups (7×9 grid of 1120×698, 96 px overlap; `blind.py --view tiles`, see BLIND.md). Rubric `purpose`: purpose, users, run, entry-exit, reasons, endpoints, data, own/ext. FB = false beliefs. All lint-clean (64 labels / 113 words against density caps of 522 / 1392). **Bold** = delivered.

| round | total | scores | FB | change |
|-|-|-|-|-|
| r1 | 23 | 33333332 | 0 | first map: four roads (startup, browser, share link, API), core with two lanes, errors.py between |
| r2 | 23 | 33323333 | 1 | externals visible (crystals were under the membrane fill), stdlib crypto, `python3 app.py`, `instance/notes.sqlite` named |
| r3 | 24 | 33333333 | 0 | share-token lookup on the core, 🔗 on the share card, test time greyed |
| **flask.svg** | – | – | – | r3 + test port greyed in a wrapped curl line, `api_token` badge moved off the card |

The r2 FB was the real test time on this machine (7.30 s against the fact sheet's 14–18 s); it is greyed from r3 on.

Panels (rubric `purpose`, 3 readers × 2, no key):

| panel | view | total | Opus 5.5 | Sonnet 5 | Haiku 4.5 | FB | criteria (pur use run e2e rea end dat own) | $ |
|-|-|-|-|-|-|-|-|-|
| v4 r3 (`v4/organism/panel-r3`) | whole | 19.5 | 21.0 | 21.0 | 16.5 | 1.0 | 2.67 2.67 2.83 2.00 2.00 2.67 2.67 2.00 | 0.71 |
| v4 tiled (`v4/organism/panel-tiled`) | 2×2 | 19.3 | 21.0 | 20.5 | 16.5 | 1.7 | 2.67 2.50 3.00 1.83 2.00 2.67 2.67 2.00 | 0.77 |
| **v5 r1 (`panel-r1`)** | 7×9 | **21.5** | 23.0 | 23.0 | 18.5 | 1.2 | 2.83 2.67 3.00 2.00 2.67 2.67 3.00 2.67 | 1.61 |

Tiling alone does not move v4 (19.5 → 19.3). The map gains +2 per reader on every model: component reasons (2.0 → 2.67), own/external (2.0 → 2.67) and data model (2.67 → 3.0). Entry-to-exit stays 2.0 in the panel (3 in r1 and r3): the strong readers now give the code path (create_app wiring, load_logged_in_user, login_required, get_owned_note, close_db); what they still miss is the concrete user story (sign up, write, share, a stranger opens the link) and "two keys, two doors". All false beliefs are Haiku's: a `GET /api/notes/<id>`, delete answering 204 in the browser, register redirecting to login, Flask/`register_blueprint` as own code. Haiku still misses the script as a third kind of user and `instance/notes.sqlite` as a part.

API spend for this round of work: $3.18 (test reads $0.05, v4 tiled panel $0.77, rounds $0.74, v5 panel $1.61).

## Layout

Read like a book, each band a road left to right, no road crossing another:
- **Command row** (outside the membrane): `cd`, `pip3 install -r requirements.txt` (→ requirements.txt), `python3 -m pytest -q` (→ tests/, 22 passed), `flask --app app run` / `python3 app.py`.
- **A. Startup road** (gold): `create_app` (app.py, with its source) → `SECRET_KEY` → `instance/` → `db.init_app` (tables, `teardown_appcontext(close_db)`, `ls instance`) → `register_blueprint` ×3 → `errors.register` → Werkzeug → the server's own log.
- **B. Browser road** (cream): browser + signed cookie → `load_logged_in_user` → `login_required` with a dashed detour (302 to `/auth/login?next=`, log in / sign up, Set-Cookie, back on the road) → notes.py routes → `get_owned_note` toll gate (403/404 branch down to errors.py) → dives into the core. **Share-link road** (green, above): link holder → `GET /share/<token>`, no login, no gate → joins before the core.
- **C. Core**: browser and API lanes side by side through models.py (Note, User, `create_user` minting the token) → db.py (`query`/`execute`, SCHEMA) → SQLite / `instance/notes.sqlite` → split: up through templates/ (`render_template`, Jinja) to a page, down through `jsonify` (`to_dict`: `shared` computed) to JSON → both end at `close_db`. **errors.py** off to the side: `wants_json` source, an HTML 403 page one way, a JSON 403 the other.
- **D. API road** (orange): script + 🔑 (from the `/auth/token` page) → `token_required` (401 JSON branch up to errors.py) → api.py: GET, POST, DELETE cards with real curl output → rises into the core.

## Captures (`src/`)

`capture_v5.py`: a disposable copy on 127.0.0.1:58517, real bash in a private tmux (`-L aiv5`; only its own sessions are killed), pages in headless Chrome. New since round 4: source of the code path (create_app, load_logged_in_user, login_required, get_owned_note, token_required, close_db, init_app, query/execute, errors, SCHEMA, create_user, to_dict), the redirect and Set-Cookie headers, a 403 as HTML page and as JSON, a 401 JSON, the server's request log. `photo_v5.py` crops lines, greys irrelevant text to "…" (timestamps, the test port, error messages), dims context lines. `flask_v5.py` draws the map; `organism.py` is round 4's grammar with a figure size.

Build: `python3 src/flask_v5.py flask.svg` (captures in the scratchpad `v5/shots`).
