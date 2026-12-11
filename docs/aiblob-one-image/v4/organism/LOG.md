# v4 organism, Flask

Rubric `purpose`: purpose, users, run, entry-exit, reasons, endpoints, data, own/ext. FB = false beliefs. All lint-clean. **Bold** = delivered.

| round | total | scores | FB | change |
|-|-|-|-|-|
| r1 | 18 | 32322222 | 1 | first layout |
| r2 | 19 | 33322222 | 0 | dice, GET+POST |
| r3 | 19 | 33322222 | 0 | `login_attempts` |
| r4 | 19 | 33322222 | 1 | owner-coloured frames |
| r5 | 21 | 33322332 | 0 | unshare, logout |
| r6 | 20 | 33312332 | 1 | Jinja for `tests/` |
| r7 | 21 | 33322332 | 0 | full API JSON, imports |
| r8 | 21 | 33322323 | 1 | models tether |
| r9 | 20 | 33322322 | 1 | `shared` unmarked |
| **r10** | 21 | 33322332 | 0 | gold `login_attempts` |

Panels: r5 19.2 (FB 1.5), r9 19.8 (0.8), r10 19.5 (1.0; Opus, Sonnet 21; Haiku 16.5). Same image read tiled (overview + 2×2 close-ups, `panel-tiled/`, 2026-12-05): 19.3 (1.7; Opus 21, Sonnet 20.5, Haiku 16.5). Old organism 15.8, merged 16.0.

False beliefs left (mostly Haiku): `shared` stored in Note; POST `/auth/token` issues tokens; app.py routes; models.py holds the schema.

Not conveyed: request lifecycle, db.py schema and helpers, models.py SQL, errors.py JSON-or-HTML, Werkzeug.

Captures (`src/`): disposable copy on 127.0.0.1:58431. Pages: headless Chrome. Terminals: real bash in private tmux (`-L aiv4`), photographed unchanged with colours. Records: `rich` pprint of real objects, `sqlite3 .mode box`. Source: `sed | pygmentize`. Crops by band or line; dropped spans become a grey "…"; server port masked.
