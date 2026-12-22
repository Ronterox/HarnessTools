# aic protocol (backend ⇄ editor contract)

Everything is plain files under `<project>/.aic/` plus one-shot CLI commands.
Editors never talk to Claude directly; they read files and run `aic <cmd>`.

All paths inside files are **relative to the project root** unless named `*_abs`.
All JSON files are UTF-8. `*.jsonl` = one JSON object per line, append-only.

## Layout

```
.aic/
  .gitignore              "*"
  current                 pinned worker session id (absent = auto: most recent worker)
  workers/<sid>.json      written by the hook on every worker event
  compilers.json          ["<sid>", ...]  claude sessions owned by aic (excluded from pickers)
  settings.json           {"tests": true|false, "auto_compile": true|false, "readers": {NAME: bool}}: the last {{tests}} choice (see Prompt templates); auto_compile false: no recompile after a worker's turn (see Concepts, After a turn); readers: see Concepts, the readers engine
  watch.pid               first line: pid of the running `aic watch`; second: when that process started (field 22 of /proc/PID/stat; empty where there is none). It runs when the pid lives and started then: a killed one leaves the file, and its pid may be another program's
  docs/<name>.md          the human's docs, shared by all worker sessions (editor writes; see Docs)
  docs/<name>.aic         a concept doc (see Concepts)
  prompts/<name>.md       project prompt templates (see Prompt templates)
  prompts/compiler/<name>.md  project compiler templates (see Compiler templates)
  files/<path>/           one file's context for `aic compile FILE` (see Files)
  concepts/               concept docs (see Concepts): <doc>.index.json, diagnostics.<doc>.json, <doc>.sent.json, turn.<doc>.json, graph.json, usage.json, locks
  progress/<pid>-<n>.json a model call running now, or just finished (see Progress)
  sessions/<sid>/
    sent.<doc>.md         what this worker last received of doc <doc> (either kind: the name is the key) as work (marker stripped): set by a `marks_sent` send
    trace.jsonl           normalized events (written ONLY by `aic watch`)
    human.jsonl           human code-save events (appended ONLY by the editor)
    seen.json             {"seen": ["<event id>", ...]}  (written by editor)
    touched.json          per-file touched line ranges (written by `aic watch`)
    agents.json           the worker's subagents, by the Agent call that started them (written by `aic watch`; see Subagents)
    agents/<agent id>.jsonl  a subagent's trace events (written by `aic watch`)
    scopes.json           what each build/plan/grill/optimize/put back sent to this worker was about (written by the send; see Turns)
    reviews.json          the human's decisions on what a turn did (see Turns)
    diagnostics.<doc>.json  last compile of doc <doc> (written by `aic compile --doc`)
    fixes.<doc>.json      the compiler's last proposed fixes to doc <doc> (written by `aic fix --doc`)
    chat.md               compiler REPL transcript (written by `aic ask`)
    hold                  exists ⇒ worker is to be held at its next tool call (one-shot; the gate deletes it)
    control.jsonl         submit/hold/release/held/hold-expired events (appended by backend + hook)
    compiling             exists ⇒ a compile is running (contains pid)
    compile.again         docs queued for one more compile (JSON list; backend-private)
    state.json            compile/ask/submit bookkeeping (backend-private; updated under state.json.lock)
    usage.json            context/cost per session (see Usage; backend-written)
    moved/<sid>/          the session directory another id of this conversation had before aic knew it was the same (see trace.jsonl events, Moved sessions); nothing reads it
    watch.json            watcher resume point: offsets, seq, parser states (worker's and subagents'; backend-private)
```

Per user (`aic/userstate.py`), out of the project tree: `${XDG_STATE_HOME:-~/.local/state}/aic/<sha256 of
the project's real path>/` (a relative XDG_STATE_HOME is ignored). The hook
guards it like `.aic/docs` (and the default `~/.local/state/aic` too, and
`$XDG_STATE_HOME`/`~/.local/state` themselves against removal): plain
attempts are refused there as for the docs; a worker whose Bash is not
sandboxed can still get around any such check; with Claude Code's sandbox on
(Bash confined to the project) it is out of the worker's reach. `aic status`
shows the dir in use (`state_dir`), and `state_mismatch` when the worker's
hook used another one (a different XDG_STATE_HOME for the editor and for
Claude Code splits the state: the hook records its dir in
`workers/<sid>.json`):

```
  grants/<sid>.json       the concept doc worker <sid> may write (see Write grants; written by the sender)
  backups/<doc>.<YYYYmmdd-HHMMSS>.aic  a concept doc as it was before a write grant (0400, the 5 newest per doc)
  turns/<sid>.json        {"from", "at"}: when the session's last turn began and ended, as the hook saw it
  expand/<doc>.json       the last expand proposal per concept (see Concepts, expand)
  next/<sid>.json, prev/<sid>.json  {"id"}: the id a session goes on under / came from (see A session that goes on under a new id)
  start/new.json          the claudes `aic start` launched and handed to no caller yet (see Starting a worker)
```
Directories 0700, files 0600. A file there is read only through a
descriptor opened without following a link, when it is a regular file owned
by the user and writable by no one else, in such a directory; else it is not
there.

## workers/<sid>.json

```json
{"session_id": "...", "transcript_path": "/abs/...jsonl", "cwd": "/abs",
 "pane": "%12" | null, "tmux_socket": "/tmp/tmux-1000/default" | null, "pid": 1234, "tty": "/dev/pts/3",
 "state": "busy" | "idle" | "held" | "asking" | "ended",
 "last_event": "PreToolUse", "updated": 1760000000.12, "prompted": 1760000000.0}
```
The worker can write this file (with Bash): aic reads it defensively, and
nothing that decides what the worker may write comes from it.
`tmux_socket` = the server `pane` belongs to (from `$TMUX`); aic addresses
that server only (null: written before it was recorded, the default server).
`pid`/`tty` = the Claude Code TUI process; delivery types into `pane` only while
that process is alive, owns the pane's terminal and is in its foreground.
`pane` becomes null on `SessionEnd` (`paned`: it had one). Auto-attach prefers live workers with the
latest `prompted` (prompt/session start), so tool calls don't flip it. A session
that never had a pane and continues no other one (Claude Code's spare ones, those
started from its list of agents) is never auto-attached, never taken by `aic
start` and never sent to; `aic attach <sid>` can still pin it.

### A session that goes on under a new id

Claude Code can move a session to a background process (`←` on an empty box): a
new session id and a new transcript (a copy of the old lines, then new ones); the
old transcript then ends with `{"type": "continued-in", "sessionId": OLD,
"continuedInSessionId": NEW}`. The tmux pane goes on showing it. To aic it stays one
session, whose id everywhere (attached, receipts, `back.sid`, `--session`,
`sessions/<sid>/`, grants, turns, JSON output) is the first one of the chain.

- `paths.canonical(root, sid)` -> that id, `paths.current(root, sid)` -> the
  newest one; any id of the chain is accepted everywhere. Only a `continued-in` line links
  two ids (`derived-from`, in the new transcript, only says where to look for it: a
  fork has one too). What was found is kept in the user's state dir
  (`next/<sid>.json`, `prev/<sid>.json`), read from Claude Code's transcripts
  only: grants follow it.
- The hook writes the events of every id to the first one's record, and its grants,
  hold and turn times count for it. The record then also has `current` (the
  newest id; `resumed`: the human took up an older one again), `pid`/`tty`/`state`/`transcript_path`
  of what runs now, and `pane_pid`/`pane_tty`, the process that shows it in `pane`
  (that one is verified before typing). `workers/<new sid>.json` exists only
  until the hook knows the link; `paths.workers` merges it.
- Such a pane is a window on any session its human opens there: aic does not type while
  the name over the input box is another session's (`the worker's window shows
  another session (NAME)`; see Prompt templates, What aic types into).

### Starting a worker

`aic start [--json] [--wait] [--new]` prints `{"session_id", "started", "pane", "where",
"notice"}` (`notice`: a line for the human, or null; without `--json` on stderr).

- A live worker (a record not `ended` whose process still owns its terminal):
  aic attaches to it and starts nothing (`started: false`, `where: null`).
- None: it runs `worker_cmd` of the user's own
  `${XDG_CONFIG_HOME:-~/.config}/aic/settings.json` (default `claude`) with
  `--session-id <new uuid>` and no other flag, at the project root, in a new
  window of the current tmux session that takes no focus, or outside tmux in a
  new detached session `aic-<project>-<id>`. `where` says how to see it. Then
  it waits, 30 s at most, for the hook's record and the input box, and attaches.
- **`--wait`:** while the new claude asks something, it goes on waiting for the
  human's answer there, however long that takes. Each new question is a line on
  stdout first, flushed: `{"waiting": "the new claude asks whether you trust
  this folder", "where": "tmux window @1", "pane": "%1", "session_id"}` (without
  `--json` on stderr). The last line is the object above. A claude the human
  opened that still asks something, in a tmux pane, is waited for in the same
  way instead of failing: `"the claude you opened asks ..."`, no `session_id`
  (not known yet), `started: false` at the end.
- **`--new`:** starts one more, whatever runs. It is attached only when no live
  session was; else the attached one is pinned first (auto-attach would go to
  the newest): `aic attach --auto` unpins.
- **A claude handed to no caller:** choosing and launching take turns
  (`.aic/start.lock`), and what is launched is written down
  (`start/new.json`, with its pid and start time) before it is waited for. So
  two calls at once start one (two with `--new` start two): one says `started:
  true`, the other false. When the call ends early (a question without
  `--wait`; SIGTERM, or with `--wait` the process that started it going away:
  exit 143), the next `aic start` waits for that same claude
  and returns it with `started: true`, never a second one. It is forgotten once
  its process is gone or the human prompted it themselves. A live worker comes
  before it, except for `--new`, which takes it first.
- It fails with one line that says what to do, and never types into that pane:
  no hooks (`aic init`), no tmux, no `claude`, claude exited, claude asks
  something and there is no `--wait` (whether the folder is trusted, a login,
  any other question), no report from the hook in time. A claude aic did not
  launch that runs at the root without a record (it waits at such a question, or
  started before `aic init`) is an error too, not a reason to start a second one
  (`--new` starts it; `--wait` waits for one that shows a question).
- A `worker_cmd` in the project's `.aic/settings.json` is never run (it may have
  come with the repo): `notice` says it was ignored.

### Going to a worker

`aic show [--session SID]` switches the human's tmux client (the one `$TMUX_PANE`
is in) to the worker's session, window and pane, and says so in one line. No key
is sent. Without `--session`: a claude that has not reported yet and asks
something (one `aic start` launched, or the human's own in a tmux pane), else a
live worker whose screen shows a dialog, else the attached one, else one that
has not reported. Outside
tmux, in another tmux server or with no client: it prints the `tmux [-S SOCKET]
attach -t SESSION:WINDOW` to run instead, exit 0. Not running, or not in tmux: an error.

### What the worker may run unasked

`aic init --allow CMD` (repeatable) adds `Bash(CMD:*)` to `permissions.allow` of
`.claude/settings.local.json`, once, and changes no other setting; nothing is ever
allowed without the flag. Refused before anything is written: an empty CMD, one
with shell metacharacters, an interpreter or shell that names no script or
`-m MODULE` (`python3 -W ignore`, `bash -c ...`), a runner that names no command
(`uv run`, `npm exec`; `uv run pytest` is fine), debuggers, and commands that run
others (`env`, `sudo`, `xargs`...). Without the
flag, `aic init` names the line to run when the project's own `start` file has a
`test` command that is not allowed yet.

## trace.jsonl events

`aic watch`, one per project, follows every live worker session (a record not
`ended` whose process still owns its terminal; it looks once a second) and the
attached one, live or not, and writes each one's `trace.jsonl`, `touched.json`,
`agents.json` and `agents/`. One that ends is read a last time and dropped.

**Moved sessions.** Claude Code can go on with a session under a new id (it moves
it to the background); the old transcript then ends with a `continued-in` line and
the new one starts as a copy of the old. The watcher reads them one after the
other into the first id's directory, each record once (by its `uuid`), so turns,
scopes, decisions and calls in flight go on; subagents too, whose transcripts
the new one links to or copies. A session directory the new id already has (from
an aic that did not know, or from the moment before that line was written) is taken
over: Bash edits, human saves, decisions (its turns matched by their prompts' ids;
of two on one change the later one), scopes, `chat.md`, `seen.json` and newer
`sent.*`, `diagnostics.*` and `fixes.*`. It is then kept in `moved/<sid>/`. When that
fails it stays where it is, and is tried again at the watcher's next start.

The file is append-only and `seq` is stable across watcher restarts (it
resumes from watch.json). Only when that state is missing is the trace rebuilt,
as a new file (new inode): editors must reload when the inode changes.

Common fields: `id` (string, stable, e.g. `"e17"`), `seq` (int), `ts` (unix float),
`kind`, `turn` (int, worker turn number; human events carry the current turn).
A `tool` event also has `done` (unix float): when it returned (`ts`: when it
was called); traces from before it have none.

| kind | extra fields |
|---|---|
| `prompt` | `text` — the user prompt that started turn `turn` (truncated to 2000 chars). `midturn: true` = sent while busy, absorbed inside the turn; `system: true` = harness-generated (e.g. background task finished); `resent: true` = the human re-sent/edited the prompt |
| `tool` | `via: "Bash"` + `id "<bash id>:<file>"` when the change was found by diffing the tree after a Bash call (the worker's, or in a subagent's trace that subagent's), with `maybe` (session ids) when another session may have made it and `made` (unix float) when it was made before a later edit of the same file (see Subagents, Whose an edit is; `mixed`, on an Edit/Write or `human` event, too); `tool` (name), `title` (one line, e.g. `Edit src/app.js:14-22`), `why` (assistant visible text preceding the call, may be `""`), `file` (rel path or null), `hunks` (see below, may be `[]`), `input` (short string summary of tool input), `detail` (the input as a person reads it, at most 4000 characters: a Bash command as `$ <command>` under its description, an Agent's description and prompt, else JSON; null for file tools), `error` (bool) |
| `text` | `text` — assistant visible text that was NOT followed by a tool call (end-of-turn message) |
| `human` | `file`, `hunks` — a code save by the human |
| `submit` | `text` — what aic delivered to the worker |
| `hold` / `release` | — |
| `held` | `tool` — the gate stopped the worker before this tool |
| `hold-expired` | the turn ended before any tool call; the hold was dropped |
| `guarded` | `tool`, `file` — the hook refused a worker file tool (or a writing Bash command) aimed at `.aic/docs/` |
| `compact` | the worker's context was compacted: `trigger` (manual/auto), `pre`, `post` tokens |

Hunk: `{"start": <new-file first line, 1-based>, "count": <new line count>, "lines": ["+added", "-removed", " context"]}`.

## Subagents

Claude Code writes a subagent's transcript next to its parent's:
`<transcript without .jsonl>/subagents/agent-<id>.jsonl`, and its
`agent-<id>.meta.json` names the Agent call (`toolUseId`). `aic watch`
parses each one into `agents/<id>.jsonl`: the trace event schema above, its
own `seq` from 1, `turn` = the subagent's (its first prompt is the Agent
call's prompt). Append-only; on a trace rebuild they are deleted and written
again.

`agents.json`, rewritten (atomically) whenever any of it changes, is keyed by
the trace id of an Agent call (`"t-<tool_use_id>"`, in trace.jsonl or in a
subagent's trace):

| field | |
|---|---|
| `agent` | the subagent's id (absent until its meta file names this call) |
| `type`, `description` | from the meta file |
| `events`, `calls` | events in its trace, tool calls among them (`events` changes on every append: readers reload on this file alone) |
| `state` | `done` (its meta file says `finished`, or its last message ended its turn with no call in flight), `running` (the Agent call has not returned, its transcript changed in the last 120 s, or it has a call in flight and changed in the last 30 min), else `stopped` |
| `running` | while the Agent call has no result: its tool event so far (`hunks` empty, `error` false), since a trace gets it only when it returns; written after the trace, so a returned call is always in one of them |
| `in` | with `running`: the subagent that made the call (absent: the worker) |

Subagent edits are not in `touched.json`. What is found changed after a
subagent's Bash call becomes a `via: "Bash"` event in its own trace (not one
of its `calls`), as the worker's does in trace.jsonl.

**Whose an edit is.** All sessions share one snapshot of the tree, and a change
is credited once, in one trace:

- What an Edit/Write of any session or subagent, or a save of the human's
  (`human.jsonl`), changed is taken out by its hunks: no Bash call is credited with
  it, nor with a file an Edit/Write still in flight is about.
- What is left of such a file after that was another's change. Made after the edit,
  it is found as any other. From before the edit (a Bash call rewrote the file and
  has not returned yet), it keeps waiting for its call, and is then an event of its
  own, with `made`: when it was there, before `done`. Every session whose call may
  have made it by the time the file was read is in `maybe`.
- When the hunks can be taken neither out of the file nor onto what it was before,
  the two can't be told apart: the edit's event has `mixed` (the sessions whose Bash
  calls had started by then; empty: none, so a hook or another program), and the
  turns of all of them say so in `notes`. Nothing is left out without a word.
- What else changed goes to the Bash call that ran when the file last changed
  (its ctime; for a deleted file its directory's mtime, the latest it can have
  been). When only calls that have not returned can have made it, it waits for them.
- Several ran then: it goes to the first to return of those whose command names
  the file (a test run beside the call that wrote it does not), of all when none
  does. That is a guess: the other sessions are in `maybe`, and the turns of both
  say so in `notes`.
- None ran then (a background process, another program): the first call to
  return, whoever's, with every other followed session in `maybe`.
- With several sessions, a change less than 0.5 s old is credited a moment
  later, when the call that made it has reached its transcript.
  When the file changes again
  before that, the first change is credited by itself. Of two calls that are only
  read together, the later one gets both changes, with the other in `maybe`.

Bash edits made while nobody watched are in no trace: `watch.json` keeps those
times (`gaps: [[from, to], …]`).

## Turns

`aic turn [N|last] [--session SID] [--doc D] [--json]` (`aic/review.py`, no
model, writes nothing): what the AI did in one turn of a worker (default: the
attached one), by concept.

```json
{"turn": 7, "running": true, "prompt": "first line of what was asked",
 "scope": {"keys": ["app/log_in"], "units": 4} | null,
 "concepts": [{"id": "concept:flask:app/log_in", "doc": "flask", "key": "app/log_in", "line": 17, "added": 12, "removed": 3,
   "scope": "in" | "near" | "outside" | null, "review": "pending" | "accepted" | "sent-back",
   "by": ["worker", "executor: Fix rate limit"],
   "edits": [{"event": "t-..", "agent": "id" | null, "file": "auth.py", "start": 80, "end": 91,
     "unit": "auth.py:login", "added": 12, "removed": 3, "scope": "in"}]}],
 "uncovered": [{"id": "unit:util.py:helper", "unit": "util.py:helper", "new": true, "test": false, "...": "as a concept, no doc/key/line"}],
 "notes": ["..."]}
```

`aic turn --all [--doc D] [--json]`: `{"turns": [T...]}`, of every live session,
the attached one first (also when it is not live). Each T is the object above
plus `session_id`, `title` (the start of the id when it has none), `attached`,
`last` and `ended` (bools):

- `last: true`: the session's last turn, whole, also when it edited nothing. A
  session that was asked nothing yet has none.
- `last: false`, after it, newest turn first: an earlier turn with changes nobody
  decided on, holding only those (`review` is `pending` in all of them). The 10
  newest such turns of a session; when there are more, `notes` of its first T says
  how many. A new turn (a task
  notification starts one too) settles nothing, nor does time.
- `ended: true`: the session is over (its worker's record is `ended`, or its process
  is gone). After the live ones come the 3 newest ended sessions that still have
  undecided changes, ended at most 7 days ago; their T's hold only those, the last
  turn's (`last: true`) too. Accepting works as for any other; a put back is
  refused when it is sent (that session does not run).
- A change is settled when it is accepted, or gone: its lines were
  rewritten or undone since, by a later turn, another session, the human or
  another program. Of a change that is partly gone, what is left is listed and
  counted. A deletion is gone when its lines are back where they were. When it
  can't be told, the change stays.
- Decisions take the T's `--session` and `--turn`, and see an earlier turn the
  same way: only what is left. `aic turn N` still shows all the turn did.

The code, the indexes and each trace are read once for all of them.

- **Edits:** the worker's in that turn and those of every subagent started in
  it (nested ones too), also after the turn ended; never the human's or another
  session's, which only move them. In the
  order they were made. `file:start-end` is where they are **now**: carried
  through every later edit; one whose text is not there is looked for in the
  file, and when it can't be found a note says so. `via: "Bash"`: only seen
  after a Bash call. `deleted: true`: the unit (or file) is gone.
- **Counts** are the turn's net change, not its steps: a line it added and
  took away again counts nowhere.
- **Concepts:** those whose index entry has the unit an edit is in, the most
  specific ones only. A deleted unit is known by its id: the index keeps, in
  `gone` (`{unit id: [concept keys]}`, 200 at most), units that were there
  before. `uncovered`: units no concept has. Tests always are (`test`);
  `new`: no index has seen the unit; a file's imports and the comments between
  definitions are under the file's own name.
- **Scope:** the union of the scopes sent in that turn. A send whose body
  placed `{{concept}}` appends to `scopes.json`, once delivered, `{at, header,
  prompt, doc, keys, own, tests, near, files}`: `own` the code of the sent
  concepts and their children (none yet: the code of the nearest concept above
  that has some; none either: no scope), `tests` those reaching it, `near`
  what touch lists around it, `files` every unit those files had then. It
  belongs to the turn of the first prompt from then on that starts with its
  header (as a grant's, see Write grants). `in`: own, their tests, units made
  since in one of `files`; `near`; `outside`: the rest. A concept that was itself
  sent (its key, or one above it, is in `keys`, by the index's matching while the
  doc is not compiled again; a renamed one is not known any more) has all its
  edits `in`: one with no code yet has to put it somewhere, often into a neighbour's function.
  The same edit under any other concept keeps its own verdict, so what it did
  there stays visible, and accepting the sent concept neither accepts it there nor
  puts its unit in the scope. A put back's concept is not one that was sent. Any
  other concept has its edits' worst; uncovered code its own. No scoped send in the turn: `scope` null everywhere, nothing is
  judged. Null with a scope: can't be told (no readers engine).
- **Scope of a put back:** sending one (`aic review back`) appends `{at, header,
  prompt, doc, undo, undo_keys}`: `undo` the units of the edits it asks to undo,
  covered by a concept or not, with what the same run of lines put in the place
  of a deleted one (a rename). Edits of those units in its turn are `in`, also
  when undoing deletes or re-creates them. It puts nothing else in or near: not
  their file, callers or tests. `scope.keys` has the concept, `scope.units` counts them.
- **Decisions:** `aic review accept [--turn N] (--concept KEY [--doc D] |
  --unit ID) [--session SID] [--undo] [--seen EVENT]`, in `reviews.json`: `{"<turn>":
  {"concept:<doc>:<key>" | "unit:<id>": {state, events, units, at}}}`. `events`
  are the edits decided on: one more of the same concept in that turn makes it
  pending again. `--seen`: the last edit that was on screen, later ones stay
  pending. Accepting an outside one puts its units (`units`) in that turn's
  scope. `aic review back … --reason TEXT [--json]` renders the template
  `putback` (the render's JSON, see Prompt templates; `--json`) and sends
  nothing; `aic submit --rendered` sends it, and only then is it `sent-back`.
  It stays so while the turn that got the put back runs. When that turn is over and
  lines of the change are still there, it is `pending` again with `declined: true`,
  to accept or send back once more.
- **Accepting all in scope:** `aic review accept --in-scope [--turn N] [--session
  SID] [--seen JSON] [--json]` accepts every pending change whose scope is `in`;
  never a near, outside or unknown one, nor a `declined` one, listed or not (it was
  asked to be undone: accepting it takes a decision of its own). JSON: `{"<id>": "<the last edit of it that
  was on screen>"}`: only these are accepted, and none that has a later edit. ->
  `{"accepted": [names], "skipped": [names]}` (a name: the key or unit; skipped:
  listed but moved or not in scope, in scope but not listed, or in scope and declined).
- **Notes** say what can't be known: no readers engine, no index or an old
  one, Bash edits nobody watched, edited files outside the scan, subagents
  with no transcript yet, `aic watch` not running.

## touched.json

```json
{"src/app.js": [{"start": 14, "end": 22, "event": "e17", "actor": "worker"}, ...]}
```
Ranges are in **current** file coordinates (later edits shift earlier ranges).

## Docs

- `.aic/docs/<name>.md`, or `.aic/docs/<name>.aic` for a concept doc (see
  Concepts); name `[A-Za-z_][A-Za-z0-9_.-]*`, no `/`, no `..` (checked on
  every `--doc`). A name is one doc: when `<name>.md` and `<name>.aic` both
  exist, every command given that name fails with `doc '<name>' is both …:
  rename or delete one`. `aic docs --json` lists both, each with its `path`;
  `concepts` is true for a `.aic`. A `.md` whose marker still has the old
  `concepts` word is never compiled: `compile` fails with `… concept docs are
  now <name>.aic: rename it`, and `aic docs` says so (`old_concepts: true`).
- A concept doc's diagnostics are read from `.aic/concepts/` by every reader
  (`fix`, `ask`, `render`); any other doc's from the worker session.
- Optional first-line marker in a `.md` doc: `<!-- aic: compile prompt=<template> -->`.
  `compile=<name>` instead of `compile`: compiled with compiler template
  `<name>` (a `task: compile` one, see Compiler templates). `aic docs --json`
  reports it as `compile_template`.
  `compile` = the editor runs `aic compile --doc <name>` on save (a `.aic`
  doc has no marker and always compiles; `aic docs --json` says
  `compile: true`). The marker
  is never sent to the worker; compile numbers the file as it is (marker
  line included), so line numbers are always file lines.
- Submit: range lines (`--from/--to`) are file lines, but the marker line is
  never sent; diff hunks are computed on the doc without its marker.

## Prompt templates

What a submit sends. Lookup, first match wins: `.aic/prompts/<name>.md`
(project), `$XDG_CONFIG_HOME/aic/prompts/<name>.md` (user, default
`~/.config/aic/prompts`), `aic/prompts/<name>.md` (built-in: `spec`,
`selection`, `message`, `review`, `start`, `putback` (only `aic review back` renders it, see Turns), and the ones that take concepts: `build`, `plan`, `grill`,
`optimize`, see Concepts, Build). A template that uses none
of the doc's text (`start`) renders without a doc.

```markdown
---
description: one line for the picker
header: "Typed into the worker as your own words: ask it to act on the body"
requires: [changed]   # refuse to render while these are empty
marks_sent: true      # this send makes the doc the worker's diff base
writes_doc: true      # it asks the worker to write the doc: a send grants it, for a concept doc (see Write grants)
input: Message        # {{input}} is asked for (the prompt text)
---
the body, pasted under the header: {{doc}}, {{diff}}, … anywhere
```

- **Header** = typed as the human (one line); **body** = pasted. Claude Code
  treats pasted text as data unless typed words ask for it, so the header must
  ask for something. The rendered header is checked at render and again at
  send: whitespace collapsed, `[aic] ` prepended when missing (so it can never
  be a `/command`, `!bash` or `#memory`), at most 300 characters, and refused
  if it holds digits of any script (a dialog could take them as menu choices),
  `@` (opens Claude Code's file picker), `\`, or anything invisible: Unicode
  categories Cc Cf Cs Co Cn Zl Zp (controls, zero-width, bidi, Unicode tags,
  private use), which would type words nobody saw in the preview. The body is
  refused if it holds Unicode tag characters, bidi overrides or control
  characters other than tab and newline (an ESC could end tmux's bracketed
  paste early). A trailing `;`
  is escaped for tmux.
- **Front matter values**: `"double"` (with `\"`) or `'single'` quotes,
  optionally followed by `# comment`; unquoted, ` #` starts a comment, so
  quote a value that contains `#`. CRLF files are read as LF.
- **Syntax** (header and body): `{{var}}`; `{{#var}}…{{/var}}` kept when var
  is non-empty, `{{^var}}…{{/var}}` when empty (whitespace-only = empty);
  sections nest with different names; `\{{` = literal `{{`. A line holding
  only a section tag disappears with its newline. Values are inserted once and
  never re-scanned. Unknown names, unclosed or mismatched sections are errors.
  The body is trimmed of leading/trailing newlines.

| var | value |
|---|---|
| `doc` | the doc without its marker line, stripped |
| `doc.name` | the doc's name |
| `selection`, `selection.lines` | the selected file lines (marker line excluded) and `N-M`; empty without a range |
| `content` | `selection` with a range, else `doc` |
| `previous` | what this worker last got of the doc (`sent.<doc>.md`); empty = never |
| `changed` | `yes` when the doc differs from `previous` |
| `diff` | unified diff `previous` → doc (empty when never sent or unchanged) |
| `anchors` | referenced context: anchors in what is sent, resolved for the worker (see Anchors, submit) |
| `hand_edits` | the human's code saves since the last submit (`file:N-M, …`) |
| `diagnostics` | the doc's last compile items, one per line |
| `input` | text asked for at submit (`--input`) |
| `concept` | in a concept doc: with no range, every pending concept; with a range, the concepts on those lines (none: the one above `--from`); their place in the tree and what they touch, then the screenshot rule (see Concepts, Build); else empty. Rendering it refuses while the doc's index is stale or compiling, and when nothing is pending. A template with `requires: [selection]` that uses it refuses with no range: `NAME: select the concepts first (…)` |
| `several` | `yes` when `concept` holds more than one concept (so a header can say "these concepts"); else empty |
| `scope` | one line: the code the sent concepts are about, by file and symbol, and to say why when a change needs something else (it forbids nothing); empty when there is none (see Turns, Scope) |
| `change` | the edits `aic review back` asks to put back, as diffs with file:line and who made them; else empty |
| `tests` | `Add tests for each change.`, or with `--no-tests` `No tests, unless absolutely necessary.` (`prompts.TESTS`). The choice given is remembered in `.aic/settings.json` (also the one a send's receipt carries); none given: the last one, default tests |
| `start_rules` | how the human's `start` file is written (argc format, `main`/`send`, naming, no secrets; `prompts.START_RULES`): `build` and `start` send it |

- **Anchors** are resolved from: the body's own text, `input`, the selection,
  and the doc, except that when `diff` is sent (and non-empty) only the
  diff's added lines count instead of the whole doc. A body that does not place
  `{{anchors}}` gets them appended (`Referenced context (resolved from my
  @anchors):`); one that does not place `{{hand_edits}}` gets
  `My hand edits since my last message: …` appended. No template drops them.
  "Placed" means actually rendered: a `{{hand_edits}}` inside a section that
  is left out does not count.
- **Receipt** (part of `aic render --json`): `{prompt, source, sid, seq_of, doc,
  marks_sent, sent, previous_hash, uses_previous, edits_sent, seq,
  writes_doc}`, plus `built: [{key, text}]` when the body placed a non-empty
  `concept` (and `scope`, see Turns), `back: {turn, sid, id, events, reason}` for a
  put-back, and `tests` (bool) when the template uses `{{tests}}`; then the
  render's JSON also has `tests_forms: {on, off}`, the two sentences (an editor
  swaps one for the other in its preview and sets `tests`). The render's JSON
  may have `warnings`: one-line notices for the human (`aic render` prints
  them on stderr, Neovim shows them): a template that does not place
  `{{several}}` and renders more than one concept (its words may say "this
  concept"), and a ranged build from a stale index.
  - **Session:** `sid`, the session it was rendered for (null: there was
    none), is where `aic submit --rendered` sends it and records everything,
    whatever is attached by then. Not live any more, or null: refused, nothing
    is sent or recorded. An editor may set `sid` to another live session, only
    when the human said so, and must fill in a null one; `seq_of` (whose trace
    `seq` counts) stays as it was: with another `sid`, `seq` is not used, and a
    diff against what that session was never sent is refused. A put-back also has
    its session in `back` (`back.sid`) and is refused for any other. A receipt with no
    `sid` key (an older editor's) goes to the attached session, but never a
    put-back.

  The receipt comes
  back from a file, so sending checks it first (types; `seq` an int within
  the trace; the doc name). Sending applies it: `sent.<doc>.md` := `sent`
  only when `marks_sent`; `submit_seq` := max(current, `seq`) only when
  `edits_sent`; each `built` concept's text and the time into
  `concepts/<doc>.sent.json` (Concepts, Build), and `tests` into
  `settings.json`, only once it was delivered. A send whose template is `marks_sent` or placed `diff`,
  `previous` or `changed` is refused when `sent.<doc>.md` changed since
  rendering (a stale diff): render again. Sends to one worker are serialized
  (check, type, record under one lock). Editing the body in a preview does not
  change what is recorded as sent: a `marks_sent` send records the doc as
  rendered.
- **What aic types into:** only the worker's own input box, and only an empty
  one: a `❯` line at the left edge between the last two rules (`───`), with no
  option list and no line of keys with `esc to cancel` under them (what a status line
  says there does not matter). A dim or grey placeholder counts as
  empty. What the worker's own words say above it ("Would you like to ...?") does
  not matter. In the way are: a dialog, text in the box (the human's draft, or
  what a failed send left there: aic never erases it), the list of agents
  (typing there starts a new session), a subagent's view (its box says `Message
  @NAME…`, or the `●` in the list under it is not on `main`), another view, tmux's copy mode, and any
  screen aic does not know. A send that meets one fails; with
  `aic submit --wait`, before the first key is typed, it is waited on. Each new
  one is a line on stdout (without `--json` on stderr), flushed:
  `{"waiting": "Bash command: python3 -m unittest", "pane": "%1",
  "session_id"}`: the dialog's question as far as the screen shows it (`a
  question` when it does not), or `the worker's input box has text in it: send or
  clear it` (a prompt that aic typed and did not send: `... clear it there, don't send
  it`), `the worker shows its list of agents`, `the worker shows a subagent
  (@NAME)`, `something aic does not know
  (no input box)`... The pane is read twice a second and no lock is held. When two
  looks in a row show an empty box, every check above runs again (session,
  receipt, stale diff) and it is sent; the last line is the usual result. The
  session ends meanwhile: `written for session ..., which is not running`. SIGTERM
  while waiting: exit 143, nothing typed; from the first key on the delivery is
  finished and reported as usual. The process that started it going away (an
  editor killed outright) stops it like SIGTERM.
- **From the first key on** nothing is typed twice. The box must hold exactly the
  header before the body is pasted, and exactly the header and the paste before
  Enter (white space aside: it wraps; the paste folded as `[Pasted text #N +M
  lines]`, or as it is). A dialog, or anything else in the box, ends the send:
  not sent, and the error says to clear what is left in the box.
- **After Enter** it counts as sent: all of the above is recorded, exit 0. What aic
  could not see is in the result as `"warning"` (without `--json` on stderr):
  `sent, but not confirmed: look at the worker` (not in its transcript within 5
  s), or `sent, but the running tool was not interrupted: ...` (`--now`).

## Write grants

A send whose template has `writes_doc: true` (`plan`, `grill`, or a project
or user template that sets it: the flag is the human's, and every editor
send shows the rendered prompt first, whose banner then says "the worker may
rewrite <doc>.aic for this request", naming the template when it is not
built-in: "(project template `review`, shadows the built-in)") lets that
worker session write that one concept doc, for the request that send carries.

- **Made by the sender, before delivery, inactive** (`worker._grant`): the
  template is read again (a receipt is only a file: its `writes_doc` alone
  grants nothing), the session must not be a compiler's, the doc must be a
  concept doc (`.aic`; never a `.md` doc) that is a plain file directly in
  `.aic/docs` (not a link). The doc is first copied to the backups (outside
  the project, see Layout), then the grant is written there:
  `{session_id, doc, path (real path), created, expires, header, active:
  false, written: false, prompt, source, backup (full path)}`. If delivery
  fails it is removed. The send's notice gives the backup's full path. Any
  later send to that session ends the grant it holds. Neovim refuses such a
  send while the doc's buffer has unsaved changes. Rendering and previewing
  never grant.
- **Activated by its prompt:** the hook activates it at that session's
  UserPromptSubmit whose prompt starts with the send's header (whitespace
  aside; an aic send always types it first; a prompt that only contains it
  further on is ignored). A worker able to type into its own pane can type a
  prompt starting with that header and so activate a pending grant: it gains
  only the write the human asked for (see Limits). An inactive grant
  allows nothing. (A send queued while the worker is busy may be absorbed
  mid-turn with no UserPromptSubmit: then the grant stays inactive and the
  worker, refused, proposes the doc text in its answer, as plan/grill ask.)
- **What it allows:** from that session only, while it is active and live,
  Write, Edit and MultiEdit whose target's real path (and the real path of
  its normalized form) is exactly that doc. Not NotebookEdit, not other docs,
  not `.aic/docs` itself, and no Bash command at all: one that writes the
  doc is refused with a reason that says to use Write or Edit.
- **Live** (hook.py `load_grant`): it parses as an object with exactly those
  keys and types, finite numbers, `created` not in the future, `0 < expires -
  created <= 3 h`, not expired, its session and path matching, the doc a
  regular file that is not a link. Anything else: no grant.
- **Once active, the worker decides when to write**, within 3 hours, until
  the turn that writes it ends; `aic grant --end` (`:Aic grant-end`) stops it.
- **When it ends:** at the first Stop of that session after a turn in which
  the doc was written under it (turns that only ask or answer questions, as
  `grill` needs, don't end it), at that session's SessionEnd, at expiry (3 h,
  `hook.GRANT_HOURS`), at any later send to that session, and with `aic grant
  --end` (`:Aic grant-end`), at once. A hold neither ends nor extends it.
- **Seen:** `aic grant` lists the project's grants (`--json`), `aic status
  --json` has `grant` (the attached worker's, active or waiting for its
  prompt, or null); Neovim's statusline shows `✎<doc>` meanwhile. When the
  doc changes on disk, Neovim reloads its buffer if it has no unsaved changes
  (one undo step, whatever 'undoreload' says; the same text is not reloaded,
  so an undo-step hook that put it in already is left alone), and else never
  touches it and warns once per change.

## Compiler templates

What compile, ask, what-if, fix and `aic compile FILE` tell the compiler (`aic/compiler_prompts.py`).
Same language as prompt templates, in a `compiler/` subdirectory of the same
three places: `.aic/prompts/compiler/` (project),
`$XDG_CONFIG_HOME/aic/prompts/compiler/` (user), `aic/prompts/compiler/`
(built-in: `compile`, `ask`, `review`, `whatif`, `fix`, `file`, `fixfile`, `concepts`, `outline`, `find`,
`expand`). The compiler's role (system
prompt: read-only, never edits files, never talks to the worker) is not a
template.

```markdown
---
description: one line for the pickers
task: ask        # compile | ask | whatif | fix | file | fixfile | concepts | outline | find | expand (a built-in name implies it)
model: haiku     # optional, user/built-in templates only: overrides AIC_COMPILE_MODEL / AIC_ASK_MODEL / AIC_FIX_MODEL
---
instructions, with the data placed anywhere: {{doc}} … {{activity}}
```

- **Which template runs:**
  - compile: the doc marker's `compile=<name>`, else `compile`.
  - ask: `aic ask --template <name>` (a `task: ask` one), else `ask`; with `--fork`, `review` (see Asking a copy of
    the worker; its `model:` is ignored, the copy uses the worker's model).
  - what-if: `whatif`.
  - fix: `fix`.
  - `aic compile FILE`: `file`; `aic fix --warnings FILE`: `fixfile`.
  - concept docs: compile `concepts`, `aic concepts` `outline`, `aic find` `find`, `aic expand` `expand`.
  - A same-named project or user file overrides a built-in. A template whose
    `task` is not the one asked for is an error (for a compile, it is recorded
    in that doc's diagnostics).
- **Variables.** Each data variable is a whole block with its `== HEADING ==`
  line, or empty when there is nothing (for example `diagnostics` before any
  compile), so `{{#var}}` sections work. The exception is `question`, the
  human's raw text. All tasks also have `doc.name`, except `file` and `fixfile`, which have
  `file.name` (the path relative to the compiler's cwd).

| task | data variables, in append order |
|---|---|
| compile | `doc` (numbered), `previous_items`, `anchors`, `activity` |
| ask, whatif | `doc`, `diagnostics`, `activity`, `pointing` (context at the cursor, trace event), `question`, `anchors` |
| fix | `doc` (numbered, as the editor has it), `items` |
| file | `file` (numbered), `previous_items`, `changes` (diff since the last compile of it) |
| fixfile | `items` (the warnings to fix, numbered; the file is already in the session) |
| concepts | `doc` (numbered), `known` (every code unit: id, lines, what it does, the concept lines covering it), `changed` (the concept lines and the source of the units to map now) |
| outline | `code` (the source of every non-test unit) |
| find | `index` (the concept tree with each concept's units, then what each unit does), `question` |
| expand | `doc` (numbered), `concept` (the concept, its children, the source of its code) |

- **A template places the data; it can't drop it.** Every non-empty data
  variable the template doesn't emit is appended after it, in the order above
  (`question` as `== QUESTION ==\n<text>`). "Emitted" means actually rendered,
  as with prompt templates.
- **Trust rule.** A template is instructions, so whatever is in it can talk
  the compiler into ignoring data. aic can't prevent that; it limits who can
  write templates and makes the ones in use visible.
  - **Who can write them.** Project templates live under `.aic/prompts/`, and
    the worker may write them too (the `aic-prompts` skill drafts them there).
    A project `compile.md`, `fix.md`, `ask.md` or `whatif.md` replaces the
    built-in, so a worker that writes one changes how its own work is
    reviewed: aic names every non-built-in template on each compile and at
    load (`[compile, project]`), which is the only defence.
  - **The docs guard.** What it is: plain attempts are refused, in the docs
    and in the state dir alike; a worker whose Bash is not sandboxed can
    still get around any such check (a variable, a script, an archive, a
    program that writes files); with Claude Code's sandbox on (Bash confined
    to the project) the state dir, and the grants and backups in it, are out
    of its reach. The Bash analysis below is as far as it goes. The hook
    refuses the worker's file tools, and Bash commands that write, under
    each guarded project's `.aic`: `docs/`, `sessions/` (holds, mailboxes,
    traces), `workers/`, `concepts/`, `files/`, and the files `current`,
    `compilers.json`, `settings.json`, `.gitignore`; `.aic` itself for what
    replaces or removes it; and the user's aic state dir (Layout). Reading is
    allowed. Left to the worker: `prompts/` (its templates, by design),
    `progress/`, `watch.pid`. The one exception is a write grant (see Write
    grants). What it does not handle is listed under Limits, below.
    - Guarded projects: `$CLAUDE_PROJECT_DIR` (the session's), and every
      ancestor of the cwd with a `.aic`, so a `.aic` made in a subdirectory
      never hides the real one. A path counts when its real path, or the
      real path of its normalized form (`L/..` with `L` a link elsewhere), is
      guarded.
    - Order: the decision comes first, from the tool input, the paths and
      the out-of-tree grants only; nothing the worker can write in the
      project feeds it. An error while deciding on Bash or a file tool
      denies (`could not check`); bookkeeping after it (the worker's record,
      holds, grant activation, turn ends) each runs in its own try and can
      only add a hold. The reason names what was refused.
    - The command is read the way bash reads it: words split on space, tab
      and newline only, quoted text is one word, paths resolve against the
      cwd, following `cd`; `~`, `$HOME`, `$XDG_STATE_HOME`, `$PWD`, `$(pwd)`
      and `` `pwd` `` are expanded, braces too (`{a,b}`). A word with
      `*`/`?`/`[` is not expanded against the file system: its pattern, made
      absolute, is matched component by component against each guarded path
      and its ancestors, as bash matches (a name starting with `.` only by a
      component starting with `.`), so there is no cap; a component with `\`,
      `[^` or `[[:` (where Python's fnmatch reads it otherwise than bash)
      matches any name. A word with any other `$` is not followed. Nothing the decision reads in the
      tree is opened in a way that can block (a FIFO, a link): non-blocking,
      not following links, regular files only, size-capped.
    - Only this project's `.aic/docs` counts, and `.aic`
      itself only for what replaces or removes it. They count only as a
      destination:
      - a `>`/`>>`/`&>` redirect, and `>&WORD` when WORD is not an fd number
        or `-`
      - the target of `cp`/`rsync`/`install`/`ln`/`mv`; one that holds a
        guarded dir or the state dir (a project, `~/.local`) when what is put
        there could land on it: a source named like the way down to it
        (`.aic`, `.local`), a source's contents (`dir/.`, `.`, `..`, rsync's
        `dir/`), or `rsync --delete`
      - the files of `mv`/`rm`/`touch`/`tee`/`mkdir`/…; for `rm -r`, `mv`'s
        sources and `rmdir`, also a directory that holds a guarded dir or the
        state dir (`rm -rf ~/.local`, `cd .. && rm -rf proj`; not `rm -rf
        ./*`, which bash never expands to `.aic`)
      - `dd of=`
      - in-place `sed`/`perl`/`awk`
      - `find` whose start is, holds or is inside a guarded dir (the state
        dir too), with `-fprint*`/`-fls`; or with `-delete` or an
        `-exec`/`-execdir`/`-ok` whose command writes. When the start is above
        the guarded dirs (also as `$PWD`, `$(pwd)`) and the expression only
        ANDs what can be evaluated, what really exists in those dirs and
        between the start and them is matched against it (a bounded walk: at
        most 20,000 entries, else refused), and only a match is refused.
        Evaluated: `-name`, `-iname`, `-path`, `-ipath`, `-wholename` with
        patterns made of literal characters, `*`, `?` and bracket sets
        `[abc]`, `[a-z]`, `[!x]` (fnmatch; a pattern with `\`, `[^` or `[[:`
        is not evaluated); `-type f|d|l`; `-empty`; `-maxdepth`, `-mindepth`;
        `-prune`, `-print`, `-print0`, `-depth`, `-a`. Narrowing tests not
        evaluated (`-mtime`, `-mmin`, `-newer`, `-size`, `-perm`, `-user`,
        `-group`, `-links`, `-readable`, `-writable`…) are taken as true:
        they could only make fewer entries match. So `find . -name '*.pyc'
        -delete`, `find . -type d -name node_modules -prune -exec rm -rf {}
        +`, `find . -empty -type d -delete` go through, and `find . -name
        '*.md' -newer README -delete` does not when a doc is `.md`. Anything
        else (`-o`, `!`, `-not`, parentheses, `-regex`, an unevaluated
        pattern, a start inside a guarded dir): `-delete` is refused, and an
        `-exec` whose command writes a guarded dir (`{}` = each). `-exec
        grep` never is.
      - a command's own output flag (`curl -o`, `wget -O`, `sort -o`,
        `unzip -d`, `tar -x -C`, `cp -t`)
      - git, by one principle: the human's text must not be lost.
        - Explicit paths: any subcommand but the read-only ones (log, diff,
          show, status, grep, blame, ls-files, cat-file, rev-parse…) and `add`
          and `commit` (staging and committing change no file: a repository
          that tracks its docs commits them), plumbing included
          (`checkout-index --prefix=`, `update-index --cacheinfo …,PATH`,
          `read-tree --prefix=`, `worktree add`, `rm` with or without
          `--cached`, `mv`, `restore`, `checkout -- PATH`), naming a guarded
          path is refused. A `-c` value is read as the
          command it may run (`alias.x=!…`).
        - `git apply`/`am`: the patch is read here (bounded, never blocking)
          and refused only when its paths fall under a guarded dir; a patch
          from stdin or one that can't be read is refused when the tree holds
          `.aic`.
        - Whole-tree rewrites (`reset --hard`/`--merge`, `checkout .`/`--
          …`/`-f`, `switch -f`, `restore`, `stash` push/pop/apply (with `-u`
          or `-a` also as `clean` would take untracked or ignored files), `clean`,
          `read-tree -u`, `checkout-index -a`, merge/pull/rebase/cherry-pick/
          revert, `am --abort`): refused only when the guarded paths of this
          repository hold something git would lose: tracked files with
          uncommitted changes (worktree content hashed here, raw: no filter
          runs; or staged changes, or a conflict), or for `clean`, untracked
          files it would delete (not ignored; with `-x` ignored too, `-X`
          ignored only). Clean against HEAD, or ignored and untouched: allowed.
          A command that writes another commit's tree (`checkout`/`switch`
          with a target, with or without `-f`, `reset --hard TARGET`,
          `checkout TARGET -- …`, `read-tree -u`) is refused when one of that
          tree's paths under the guarded dirs (`git ls-tree -r TARGET`) exists
          in the work tree untracked or ignored, or is uncommitted and differs
          in the target; a target that can't be resolved is refused (in a
          repository with commits). Merge, rebase, cherry-pick and revert of a
          named commit: the same, for the paths that commit changes. A pathspec that
          covers no guarded dir (`git checkout -- src/app.py`) is allowed.
        - Scope: the repository the command runs in (the nearest `.git` up
          from its `-C` directory; no git process needed); a nested,
          unrelated repository is not the project's. With `--git-dir`,
          `--work-tree`, `GIT_DIR=` or `GIT_WORK_TREE=`, a rewrite in a work
          tree holding `.aic` is refused (not decided).
        - The queries are `git -c core.fsmonitor= -C TOP ls-files|ls-tree|
          rev-parse|diff|diff-tree --no-ext-diff --no-textconv --name-only`, as argv, 5 s
          at most: no hook, filter, pager or external diff runs. When one
          fails or times out, the rewriting command is refused (nothing else).
      - a hard link to a guarded file (`ln` without `-s`, `cp -l`)
    - A command with a control character (but tab and newline: a carriage
      return, an escape…) is refused in a project with a guarded dir,
      whatever it names: bash and this check would read it differently. One
      with an unusual space or invisible character (no-break, line
      separator, zero-width…) is refused when it names a guarded path (not
      `.aic/prompts`, the worker's own).
    - `$(…)`, backticks and `<(…)`/`>(…)` outside single quotes are read too,
      and so are the bodies of unquoted heredocs (bash expands them) and
      `sh -c`/`bash -lc`. A heredoc ends where bash ends it: at the first line
      that is exactly its delimiter (quotes removed from the whole word, as
      in `<<'E'x`); `<<` inside quotes or a comment opens none; a command line
      that goes on past its end inside a quote is read whole. Wrappers and their options (`env -u X`, `sudo -u`,
      `nice -n`, `timeout -s`) are skipped.
    - An inline python/node/ruby/perl script counts when it names such a path
      and calls something that writes files.
    - Reading and mentioning go through: grep, cat, ls, copies out, commit
      messages, test strings, quoted heredoc bodies.
    - Not followed: see Limits.
    - **Limits** (the Bash analysis is as far as it goes; Claude Code's
      sandbox, with Bash confined to the project, is the real containment):
      - variables other than `$HOME`, `$PWD` and `$XDG_STATE_HOME`; `eval`;
        script files; scripts fed on stdin or through a here-string; `sh -c`
        with positional parameters (`sh -c 'rm "$1"' _ .aic/docs/x`);
      - `shopt -s dotglob` (then `*` matches `.aic`; read here as without it);
      - `find -L`/`-follow` through a link that leads outside into a guarded
        dir;
      - git plumbing or branch operations that change the docs while nothing
        is lost (a clean, committed doc rewritten to another commit's
        version), and git aliases defined in a config file;
      - archives extracted without `-C`/`-d` (`tar xf`, `unzip`), `pushd`;
      - a worker typing a prompt that starts with a pending grant's header
        into its own pane activates that grant (it gains only the write the
        human asked for);
      - on a case-insensitive file system the path check can be sidestepped
        by case.
  - **What a project template can't change.** It shapes instructions only: its
    `model:` is ignored, and its own `@anchors` resolve inside the project only
    (no outside files, no `--add-dir`). User and built-in templates can do both.
  - **Data stays in the prompt.** Nothing the task has is dropped (see above).
    After a template that is not built-in, aic adds a closing block the template
    doesn't control (`== FROM AIC, NOT FROM THE TEMPLATE ==`, always the last
    one): its instructions may change how the compiler works, never what it
    reviews. Compiler templates with invisible characters (control, format,
    zero-width, bidi, private use) are refused.
  - **The ones in use are named.**
    - The usage note and the `chat.md` heading carry ` [name, source]`.
    - A project template that hides a user one adds `, shadows user`.
    - The compile's `diagnostics.<doc>.json` records `template: {name, source, shadows?}`.
    - The editor names such a template on every compile and when diagnostics load.
  - **Out of scope.** A worker whose shell can write anywhere you can (the
    user template dir, aic itself) can get around all of this. The rule guards
    against an overeager worker and against text that merely looks like
    instructions, not against a hostile one with an unrestricted shell.
- `aic compile --print`, `aic ask --print …` and `aic fix --print [--json]`
  print the prompt and model without asking or recording anything. After a
  compact, the next real call also gets the handoff summary in front of it,
  which `--print` does not show.

## Asking a copy of the worker

`aic ask --fork [--session SID] [--turn N] [--concept KEY [--doc D] | --unit ID]
[--json] [--dry-run] QUESTION` (`compiler.ask_fork`) asks a copy of the worker's own
session (`claude -p --resume <worker> --fork-session`; `--session`: which worker,
default the attached one; copies, chat.md and usage are per session), so it knows what the
worker knows. The worker never notices: its transcript and pane are not
written, and it may be in the middle of a tool call.

- **The prompt** (template `review`): the edits of that concept or unit in
  that turn as diffs, who made them, the scope's verdict (see Turns) and, for
  a subagent's, where its transcript is. Neither given: just the question. A
  reused copy is also told where the worker's transcript is, for what came
  after the copy.
- **Read-only:** the compiler's restrictions (only Read, Grep and Glob exist,
  no settings, hooks or MCP servers). Same model as the worker's last answer.
- **One copy per worker turn** answers every question, about any change. The
  first question of a turn makes it and pays once for the worker's whole
  context (an interactive session's cache is not shared with `claude -p`);
  the next ones read it from the cache. In `state.json` as `fork.<turn>`; its
  id is in `compilers.json` before it starts, so it is never taken for a worker.
  Once a new copy has answered, the worker's copies from earlier turns are
  deleted (transcript and id), except one another ask is still using: the next
  new copy tries that again. A copy whose first call fails is deleted at once.
- **`--json`:** `{"new", "turn", "session_id", "model", "context_tokens",
  "answer"}`: `new`, this question made the copy; `turn`, the worker's current
  one; `context_tokens`, the size of the worker's context (null: not known).
- **`--dry-run`:** no model call, nothing written; the same JSON without
  `answer` (`session_id` null when a copy would be made).
- The answer goes to chat.md under `## You (to a copy of the worker) — turn N,
  KEY`; usage under the key `fork`.

## diagnostics.\<doc\>.json

```json
{"doc": "spec", "compiled_at": 1760000000.0, "upto_seq": 42, "summary": "one paragraph",
 "items": [{"kind": "mismatch|incoherent|model|unspecified",
            "severity": "error|warning|info",
            "file": "doc" | "<rel path>", "line": 12,
            "spec_line": 12 | null, "message": "..."}],
 "template": {"name": "compile", "source": "built-in"}}
```
`file == "doc"` means the line is a line of that doc. `spec_line` = a related doc line.
On compile failure: the previous content plus `{"error": "message", "compiled_at": ...}`.
One compiler session serves every doc: worker activity is sent once
(`compile_upto_seq` in state.json), and each compile replaces only that
doc's items.

## Concepts

A **concept doc** is `.aic/docs/<name>.aic` (the extension makes it one; it
has no marker line): the whole app as one tree of concepts. The human owns it;
aic writes it only once, when `aic concepts` creates it from the code (it
refuses when `<name>.md` or `<name>.aic` exists, also one made during the
model call; the file is created `O_EXCL`).

- **Tree:** the non-blank lines, from line 1. A line's parent is the nearest
  line above it with less indentation (tabs count 4). A line starting with
  `//` is a note of that parent, not a concept. Everything else on a line
  (`// note`, `>`, `{ fields }`, any syntax) is the human's and read by the
  model only. A concept's **name** is its first word without trailing
  `: , ; .` (or its `{ … }`); its **key** is the names from the root, joined
  by `/` (`notes_app/log_in`), with `#2`, `#3` for repeats. Commands take a
  concept as a doc line (`L12`, the concept on or above it), a key, a key's
  ending (`log_in/start_session`) or a name; a name that is not unique is an
  error that lists the candidates. All-digit text is a name first, a line
  only when no concept has that name.
- **Identity across compiles:** a concept matches its entry in the last index
  when the parent matches and the line's text is the same (whitespace
  collapsed); else when the key is the same, the entry's old text is no
  longer in the doc (an edited line), and as many concepts share that path
  (key without `#n`) as before. Each entry matches once.
- **Code units** (scanned on every compile, no model). Files: in a git
  repo, `git ls-files -co --exclude-standard`, else a walk. Either way,
  hidden files and directories, `__pycache__`, `node_modules`, `venv`, `env`,
  `instance`, `build` and `dist` are left out, and so are binaries, files over
  200 kB and credential-like paths. The root `start` file (a shell or plain script: how the human runs the app, `aic run`) is not app code and is left out too. Each `.py` file is split by the
  readers engine (below): top-level functions, classes, their methods, module-level names and
  the `__main__` block, decorators included. Its other module-level
  statements (not imports, not the docstring) are one `file:<module>` unit.
  Same-named definitions are one unit. A unit made of several pieces (those,
  or `<module>`) keeps each piece's own lines: the model sees them with their
  real line numbers and `…` between them. Its `start`/`end` are the first
  piece's; only such a unit has `pieces: [[start, end], …]` in the index (`symbols`, `spans`). Every other text
  file is one unit, except an extensionless script whose first line is a
  python shebang (`bin/aic`), split like a `.py` file, files in the readers
  engine's languages (below), and templates.
- **Templates** (`.html .htm .jinja .jinja2 .j2`: HTML with Jinja2/Django
  syntax; `aic/markup.py`, no model, nothing run): pieces are the `<head>`,
  each `<style>` and inline `<script>`, `{% block X %}`, `{% macro X %}`,
  `<form>`, `<nav> <header> <main> <footer> <aside> <dialog>` and elements
  with an `id`. Every name from the file (the tag, the id, a form's name or
  action, a block's or macro's name) must be made of `[A-Za-z0-9_.#/-]`, 48
  at most, else the piece is none (the id alone: the element is a plain
  landmark). Blocks and macros nested deeper than 256 are no pieces. A piece spans at least 3
  non-blank lines and leaves the piece or file around it at least 3 of its
  own; a piece that only wraps another gives way to it. Ids:
  `file:head`, `file:style`, `file:nav`, `file:TAG#ID`, `file:form NAME`
  (its `name`, else the endpoint of its `url_for` action, else its literal
  `/path` action), `file:block X`, `file:macro X`; a repeat gets ` 2`, ` 3`
  in document order (`graph.split_id` takes the file from the known files,
  so spaces and colons in a symbol are fine). A piece inside a piece is its
  own unit and the outer one keeps the rest; what no piece holds is the
  file's own unit (id `file`, kind `file`), in pieces; when nothing is left
  (a file of macros) it is the file's first non-blank line, shared with the
  piece there (a `file:line` lookup gives the piece), so it neither repeats
  the pieces in a prompt nor changes with them. A tag's facts go to the
  innermost piece holding its offset, not its line's (`{% block content
  %}<form>`: the override is not the form's). Kinds: `element`, `block`, `macro`. A file with no piece,
  over 200 kB or with more than 120 pieces is one unit. Jinja comments,
  `{% comment %}` and every `{{ }}`/`{% %}` are blanked before the HTML is
  read; `{% raw %}`/`{% verbatim %}` content is HTML, never Jinja; an
  element or block never closed, or crossing another, is no piece.
- **Other languages, the readers engine** (`aic/readers.py`, `aic/readers/`;
  how to write a reader extension: `aic/readers/README.md`). Files whose
  extension is in `aic/readers/queries/languages.json` (Rust, C++, Java, C#,
  Kotlin, Swift, Ruby, PHP, Lua, GDScript, Godot `.tscn` scenes, …; never
  pages; Python, JS/TS, C, Go and shell too, next bullets) go to aic's engine, run as a subprocess
  with the python of its own venv: `${XDG_DATA_HOME:-~/.local/share}/aic/
  readers-venv/bin/python -I aic/readers/engine.py`, cwd `aic/readers/`, the
  only PATH, HOME, LANG, LC_*, TMPDIR, TZ, USER, LOGNAME set (never API keys), for at most 120 s, the request (files'
  texts, every project path, the active extensions' query files and Python
  halves) as JSON on stdin (format: engine.py's docstring). `aic init` creates
  the venv (`python3 -m venv`, then pip installs `aic/readers/requirements.txt`:
  tree-sitter 0.26.0 and tree-sitter-language-pack 0.13.0, whose grammars are
  in the wheel, so nothing is downloaded after; it says so as it downloads;
  run again it only checks). Its base layer (`split.py`) cuts them by each
  language's tags query (`queries/<grammar>/tags.scm`), else a rule on node
  types, into functions and containers (`Player.start`, `Point.area`; a
  scene's nodes by path, `HUD/ScoreLabel`); what no definition holds is the
  file's own unit, id `file`, kind `file` (a record with symbol `""`), so
  mappings made when the file was one unit stay valid; when nothing is left,
  its first non-blank line. A file with no definition, over 1 MB or with more
  than 500 stays one unit, byte for byte as before. Base facts: calls and refs
  by name when one unit of the language has it, tests (a test annotation, or
  `test…` in a test file by path), a `main`. (These are exactly the units of
  the generic splitter the engine was moved from.)
  Reader extensions then add facts, never units: built-in ones in
  `aic/readers/builtin/<name>/`, the user's in `${XDG_CONFIG_HOME:-~/.config}/
  aic/readers/<name>/` (same name: the user's wins; never a project's; a user
  directory or file owned by someone else or world-writable is refused and
  said). Each has `reader.json` (`language`: a grammar or a list; `extends`:
  another extension, run first and on whose files it runs; `detect`:
  `imports` per file, `files` (marker files) or `package` (package.json
  dependencies) per project; none: every file of its language), query files
  whose capture names are the facts (fixed kinds `@route.path`, `@entry`,
  `@test`, `@call`, `@ref`, `@data.<kind>`, `@error.code|abort`,
  `@link.template|file|url_for|form`, `@asset`, mapped onto the graph's
  fields below; open kinds `@fact.<name>`, kept as `facts: {name: [values]}`
  and shown as they are by touch, hover, `aic graph` and the prompt's
  `graph:` line) and an optional `reader.py` (`facts(files, found, ctx)`).
  `.aic/settings.json` `{"readers": {"NAME": false|true}}` switches one off or
  on. Every fact carries where it came from (`aic graph --why`). The engine's
  answer is cached in `${XDG_CACHE_HOME:-~/.cache}/aic/readers/<sha256 of the
  project's real path>.json`, keyed by the engine's version (its sources,
  requirements and queries), the venv's tree-sitter packages, the active
  extensions (name, file hashes, files) and the files sent; its per-file split
  cache (`.split`, JSON, never a pickle) beside it, refused inside the project
  or when not the user's own; failures are kept 10 minutes (a hanging run
  does not hold every command). The cache directory is 0700, its files 0600,
  opened without following symlinks and read only when the open file is a
  regular file owned by the user and writable by no one else; cache files
  nobody used for 30 days are removed when one is saved.
  Without the venv, or when the engine fails, those files stay one unit each
  and the one-line notice says why (`aic init` sets it up); an extension's
  error is said the same way and drops only its facts.
- **Python on the readers engine** (the only Python reader: aic's own ast
  reader was deleted after their parity; `tests/test_golden.py` checks the
  engine against the units and facts it produced). `.py` files and
  python-shebang scripts (sent with `"langs": {rel: "python"}`) go to the
  engine. Its base layer cuts them by the ast reader's rule (the units below, the same ids, pieces, hashes and
  kinds: `def`, `class`, `name`, `main`, `module`; a file Python would not
  parse, tree-sitter's errors or Python 2's statements, stays one unit); the
  built-in extension `python` (every Python file) adds the generic facts
  (calls, error calls, guessed calls, `uses`, refs, env/file/table data,
  tests, fixtures, a test's requests, mains, commands), `flask` (`extends`
  python; files importing `flask` or `quart`, or a module of the project that
  does, through any chain of the project's own modules: `from app.api import
  bp`, app/api re-exporting it from a module importing flask) the Flask ones (routes with prefixes and
  endpoints, error handlers, hooks, CLI commands, factories, codes, aborts,
  session/g/config data, `url_for`). Their records carry the unit `kind` and
  aic's own entry. Without the venv, or when the engine fails, each Python
  file stays one unit and the notice says so (`N Python files stay one
  unit each: the readers engine is not set up …`); then every Python unit
  id differs from the index's, so whatever would write an index refuses,
  leaving it byte for byte: `aic compile --doc` (and `--print`) exits 1 with
  one line on stderr, ``aic: Code is read by the readers engine, which
  isn't set up: run `aic init` (downloads tree-sitter, once)`` (or `…, which
  failed (WHY): the index is left as it was`), before any model call; the
  after-turn compile records it as the doc's diagnostics `error`. Reading
  commands (graph, touch, hover, tests, find) say the notice and go on with
  one unit per Python file.
- **JS/TS, C, Go and shell on the readers engine** (`.js .mjs .cjs .jsx .ts
  .mts .cts .tsx .c .h .go .sh .bash`, and extensionless scripts whose
  shebang names sh, bash, dash, zsh or ksh, sent with `"langs": {rel:
  "bash"}`). The engine's analyzer (`aic/readers/analyzer/`, moved from
  aiblob) cuts them in its base layer: each function or method is a unit
  (`file:name`, `file:Cls.method`; inline route / test / command handlers
  carved out as `file:<GET /p>`, `file:<test name>`, `file:<cmd add>`), a
  file's `<module>` is every line no function holds (kind `module`; the
  others `def`); two functions on one line are one unit; a file with no
  function stays one unit. Their facts need the whole project at once: the
  first of the built-in extensions `javascript`, `c`, `go`, `shell` (every
  file of their languages) to run analyses every file of these languages and
  Python, with the pages, `package.json` and `go.mod` files the request
  carries (`context`), once per run; each takes its files' calls (through
  require/import/exports, C's one namespace, Go's packages via go.mod, a
  script running `python x.py` or `node x.js`), error calls, callbacks,
  data, file refs, mains, scripts and tests. A framework's entries are its
  extension's, on the functions the files it is active on define or
  register: `express` (Express-style routers, node:http branches: routes,
  middleware hooks, error handlers; detected by package.json or imports),
  `go-http` (net/http, chi, gorilla/mux, gin, echo, fiber, httprouter),
  `go-cli` (cobra, urfave/cli commands). Files sharing a module name (a.js and
  a.ts) get no facts. Each file's parse is kept in the engine's memo (JSON).
  A file is a test file by aic's path rule or when the analyzer finds tests
  in it. Without the venv, or when the engine fails, they behave as Python
  (above): one unit per file with the notice, and a compile refuses.
  Id: `file:symbol` (`auth.py:login`,
  `models.py:Note.to_dict`) or `file`. A unit under a `tests`/`test` dir, or
  in `test_*.py`, `*_test.py`, `conftest.py`, is a test.
- **Code graph** (`aic/graph.py`, built with the units, no model; code's facts
  come with its units from the readers engine, other files are
  leaves except templates, `markup.py`). One graph per project,
  keyed by the same unit ids. Each template's facts (its references, names
  unresolved) are cached by content hash in `concepts/graph.json`
  (`{"version": "<graph signature>", "files": {path: {"hash", "facts"}}}`;
  the signature is graph.VERSION plus a hash of graph.py's, markup.py's and readers.py's
  source, of the readers engine's version and venv packages and of the reader
  extensions active in the project (their files' hashes), so a new
  reader, or an edited extension, never uses old facts; a cache that is not that shape is ignored);
  resolving names across files and the derived fields are redone every time.
  A unit from the readers engine takes its facts from its record: its entry (the analyzer's
  `entry` → `main`: `main <file>` for a C main, `run <file>` for file-level
  code; `route`, `hook`, `command`, `test` as they are), `calls` /
  `error_calls`, callbacks as `refs`, `data` (the analyzer's symbols:
  `global:<file>:NAME`, `env:`, `file:`, `table:`) and file `refs`; a call
  into a Python file's file-level code is its `__main__` unit. The analyzer
  gives no status codes; the engine's extensions add `codes`/`aborts`, `links`
  (templates, files, `url_for` endpoints, form actions, assets: resolved as a
  Python file's or a template's are), a route entry with its `routes`, and
  `facts` (the open kinds). Per unit (empty fields left out):
  - `entry`: `{kind, label}`, kind `route` (`label` `GET,POST /auth/login`:
    methods, and the URL with the blueprint's `url_prefix`; also `routes:
    [[methods, url]]`, `endpoint`), `error-handler` (`codes`; from
    `@errorhandler` or `register_error_handler`, also in a loop over a
    module constant), `hook` (`before_request` … `teardown_appcontext`, as a
    decorator or a registration call), `command` (click/typer `command`,
    argparse `add_parser` + `set_defaults(func=)`; the function that declares
    `add_parser("x")` subcommands is `commands x, y`; `if a.cmd == "x":`
    branches are not split out), `main` (`__main__` block, `__main__.py`, a
    python script: `run bin/aic`), `factory` (`create_app`/`make_app`), `test`
    (a `test*` function or method in a test file). Routes defined inside a
    function (`@app.route` in `create_app`) are routes of that function: its
    label gets them (`app factory; POST /ping`).
  - `calls` / `error_calls`: app units it calls on the normal path / on an
    error path (in an `except`, in a `raise`, as `abort`/`flash`…, or in an
    if/else block that ends in `abort`/`raise`/a 4xx-5xx return, after its
    last statement that can still leave normally). Resolved: local defs,
    `import x [as y]`, `from x import y` (also relative, inside functions,
    where they shadow the module's names, and inside module-level try/if
    blocks; a module's names resolve to their last binding in source order,
    `from m import *` included; a module is found by its path from the root,
    else under the importer's directory or an ancestor), `self.m()`/`cls.m()` (and base
    classes), `Cls(...)` (the class and its `__init__`), `x = Cls(); x.m()`,
    `self.a = Cls()` then `self.a.m()`, `Cls(...).m()`, a decorator (a call
    of it), and `obj.m()` on an unknown object when `m` is the one app method
    of that name and its module is imported (never for generic names like
    `get`, `save`, `delete`, `commit`, `execute`); such edges are also in
    `guessed`, and touch marks them `(guessed)`. A test's `client.get/post(…)("/url")` (f-strings too) calls the
    route with that URL (with that method first; one matching every segment as
    written beats those whose `<var>` it fits: `/notes/new` is not also
    `/notes/<int:id>`); a test or fixture's parameters call the pytest
    fixtures of that name (same file, else a `conftest.py` above). Calls the
    project cannot place (stdlib, packages) are not edges.
  - `refs`: functions passed as values, `url_for` endpoints (routes),
    string literals naming project files (`render_template("notes/view.html")`
    → `templates/notes/view.html`: the path, the path below `templates/` or
    `static/`, or a unique basename), and a template unit's `{% include %}`,
    `url_for(...)` (a route, or `static` with its filename), its form's
    literal action (the route with that URL and the form's method) and a
    stylesheet or script URL that is a project file.
  - `uses`: module-level names (unit ids) it reads or writes, also through
    `NAME.method()` and `NAME.attr.method()`; not framework objects (`Blueprint(...)`, `Flask(...)`).
    A template unit uses the template it `{% extends %}`, the nearest
    layout's `block X` unit its own `{% block X %}` overrides, and what it
    `{% import %}`s / `{% from … import %}`s (in the prompt: `uses …`, not
    `data`). A template `calls` the pieces it holds and the macros it calls
    (`m.field(…)` through an import alias, `field(…)` from a `from` import or
    its own file). So a route reaches the page it renders and that page's
    pieces, but only the file-level unit of its layout: a layout's pieces
    (and what the layout includes) get no page's tests as their own; the
    layout's own unit does, asked about itself. Those tests are kept apart,
    `graph.tests_through_layouts` (the same walk, also through a template's
    `used_by`): touch / hover JSON `layout_tests` (span + hops) and `through`
    (`[["extend" | "import", template]]`), one line in touch, hover and a
    build message (`none of its own; N reach it through pages that extend
    T`, or `+N …` after its own tests), and `aic tests` lists them after its
    own under `N through pages that extend T:`.
    `data` also gets `asset:NAME` (a stylesheet or script URL outside the
    project), `meta:NAME`, `css:--var`.
  - `data`: `table:x` (SQL-looking string literals, the analyzer's rule; also the
    tables of a module-level SQL string it uses), `env:X` (`os.environ`,
    `getenv`), `session:k` / `session` (`clear()`), `g:k` (Flask's, only when
    imported from flask/quart), `config:K`, `file:path` (`open("…")`).
  - `codes`: status codes it can produce (`abort(429)`, `return x, 401`,
    `redirect` → 302, `make_response`/`Response(x, N)`, werkzeug exceptions);
    `aborts`: those raised (`abort`, `raise NotFound`), so `handled_by`: the
    error handlers for them.
  - Derived: `called_by`, `used_by`, `refd_by`, `test` (a test unit),
    `reached_from: {entry id: hops}`, entries other than tests (walking
    calls, error calls, refs and uses from each entry; a reference or a use
    never enters another entry: linking to a route or registering a handler
    does not run it; a unit reached only as a use is not walked on from).
    The tests that reach some units (`graph.tests_reaching`) are found by the
    same rules walked backwards from those units, when asked (touch, the
    index's `tests`), not stored per unit; what one test exercises likewise.
- **Compile** (`aic compile --doc D`, no worker needed) asks the model, in one
  call in a fresh session (template `concepts`), about:
  - the concepts that are new, or whose line, note, ancestors' lines and
    notes, children or code changed;
  - every to-build concept, when any unit changed;
  - the app units (not tests) whose content hash changed;
  - the concepts whose code's graph facts changed (`symbols[].graph`, a hash
    of the unit's entry and outgoing edges and facts, not of who calls it),
    with that code's source; the unit itself is not asked again. These
    hashes are compared only when the index's `graph_version` is the graph's
    signature: an index from before the graph, or from another version of
    a reader (graph.py, the engine, an extension), takes the new hashes as
    its baseline and asks nothing for them.

  The prompt gives each unit's source with a `graph:` line of its facts, and
  each CODE INDEX line an entry's `[label]`. Tests are neither sent nor
  mapped by the model: a concept's `tests` are the tests the code graph finds
  reaching its code, nearest first. The call's usage record gets
  `{concepts, units, files: {file: units}}`: what it asked about.

  The rest is taken from the last index. Nothing to ask: no call.
  - A concept or unit that was asked but not answered is stored with
    `hash: null` and `tries` + 1, so the next compile asks again. Once
    `tries` reaches 2 it keeps its last state until it changes.
  - A concept that was not answered but whose code changed through the
    units' answers is also stored with `hash: null`.
  - One compile per doc runs at a time (kernel lock
    `concepts/compiling.D.lock`; `concepts/compiling.D.pid` holds `PID
    STARTTIME`, the process's start time from /proc, so a marker left behind
    whose pid now runs something else is not taken for a compile). A compile
    started meanwhile writes `concepts/again.D` and prints `compile queued: …`;
    the running one then does one more pass. `aic status` reports
    `compiling` while either runs. A doc in `compile.again` that is now a
    `.aic` is compiled this way, after the session's compile lock is
    released; its errors are recorded in `.aic/concepts/`.
  - Model calls are serialized per purpose and doc (`concepts.D`, `find.D`,
    `expand.D`, `outline.D`); their usage is in `concepts/usage.json`. A
    one-off session's id is listed in `compilers.json` only while it runs;
    its transcript is deleted after the call.
- **Diagnostics** (`diagnostics.D.json`, the usual shape plus
  `index: {calls, seconds, asked}`) are always written to `.aic/concepts/`;
  editors load them from there whether or not a worker is attached. Items: status `mismatch` → kind
  mismatch, error; `incoherent` → incoherent, warning; `to-build` → kind
  mismatch, severity info, message `to build: …`; status `ok` but never
  judged ok as it is (`judged` false, below) → kind mismatch, severity info,
  message `not checked: …` (Neovim shows `[not checked]`, and `aic hover`
  status `not checked`); each non-test unit no concept covers →
  unspecified, warning, at the unit's file and line. After a worker's turn
  (After a turn, below) the diagnostics also have `turn: {session_id, at,
  built, pending}`.

`concepts/D.index.json` (written by aic only):

```json
{"doc": "flask", "doc_sha": "<sha1 of the doc text it compiled>", "built_at": 1760000000.0, "summary": "...",
 "calls": 1, "seconds": 8.9, "cost_usd": 0.05, "graph_version": "<graph signature>",
 "asked": {"concepts": ["notes_app/notes/export_notes"], "code": ["notes.py:count"]},
 "concepts": [{"key": "notes_app/log_in", "line": 16, "depth": 1, "text": "log_in", "note": "", "parent": 2,
               "parent_key": "notes_app", "children": ["notes_app/log_in/limit_failures"],
               "hash": "<sha1 of its and its ancestors' text+note>|null", "tries": 0,
               "code": ["auth.py:login"], "tests": ["tests/test_app.py:test_login_logout"],
               "status": "ok|mismatch|to-build|incoherent", "message": "", "ok_text": "log_in|null",
               "ok_hash": "<sha1 of its own text>|null", "judged": true,
               "spans": [{"id": "auth.py:login", "file": "auth.py", "symbol": "login", "start": 135, "end": 155}]}],
 "symbols": [{"id": "auth.py:login", "file": "auth.py", "symbol": "login", "start": 135, "end": 155,
              "kind": "def|class|name|main|module|file", "test": false, "what": "one line",
              "hash": "<sha1>|null", "graph": "<hash of its graph facts>", "tries": 0}],
 "removed": [{"key": "notes_app/log_in/old_check", "parent_key": "notes_app/log_in", "text": "old_check",
              "note": "", "line": 19, "code": ["auth.py:old_check"]}]}
```
`ok_text`: the concept's own text (its line, its `//` lines and its
`{ fields }` children, indented from its line) when it last compiled ok:
set when it and its fields are ok and that judgement is current (answered
now, or not asked and `judged`); else kept from its matched entry; `null`
when it never was. `ok_hash`: a hash of the own text (spacing aside) the
model last answered `ok` for; kept while it is not answered again. `judged`:
`ok_hash` is the hash of its own text now. A hash given back after `tries`
unanswered asks is no judgement: such a concept stays pending and `not
checked` until the model answers for it. An index from before `ok_hash`
counts an entry with a hash and no unanswered asks as judged. An index from
before `ok_text` has no `ok_text`, `doc_sha` or `removed`: nothing is asked
again for them, and the next compile fills them in. `removed`: concepts of the last index, with code, that match no concept
now, whose code is still there and covered by no concept now; each compile
keeps those that still are (not back in the doc, code not gone or covered),
so a rename or a move is a removed one plus a new one until the new one
gets the code. One is back (no longer removed) when a concept now has its key,
or its parent key and text. `line` is the doc line at the last compile. Readers match entries to the
doc as it is now (identity above); an editor matches a concept by its `text`
(preferring the same line), since lines move between compiles.

- What `touch`, `graph` and `tests` act on (a TARGET): a concept (a doc line
  `L12`, a name, a path like `notes/share`), or code: `file:line` (the unit
  whose code holds that line: the innermost, a method rather than its class; a
  nested function is its enclosing unit's; decorators are their unit's; a
  foreign unit's pieces each keep their lines), `file:symbol` or a symbol
  ending naming one unit, or a file (all its units). The file is relative to
  the project root or the cwd, or absolute, and must be in the project. A
  name is tried as a concept first; when it names code too, the concept is
  shown and `note` (stderr; `--json`: `note`) says so. A line between
  definitions names no unit: an error saying so.
- `--color always|never` on `touch`, `graph`, `tests`, `find`, `hover`: with
  `--json`, the JSON also has `text`, what the command prints without
  `--json`, coloured with `always` (style.py's SGR codes; model text in it
  has no control characters). Neovim reads that and turns the colours into
  highlights, so its floats show exactly the terminal's text.
- `aic touch C` (no model): the concept's code (its own and its children's),
  `shared`: the concepts outside its branch and not its ancestors whose code
  overlaps, and the tests that reach its code (code graph, nearest first);
  then, from the code graph of the code as it is now (here "other concepts"
  include its ancestors): `entries` reaching its code (nearest first),
  `callers` outside its code (not tests) with the concepts that map them
  (`guessed`: callees found only by method name), status `codes` (with the
  handlers of the raised ones), `error_calls`, `data` it touches with the
  other concepts whose code touches the same symbol, and `templates` it
  renders (and those they extend or include). `--json`: `{concept: {line,
  key, text, note, status}, code: [unit], shared: [{line, key, text, code:
  [id]}], tests: [unit + hops], entries: [{id, kind, label, hops}], callers:
  [{id, calls: [id], concepts: [{line, key}], guessed: [id]}], codes: [{code,
  unit, abort, handled_by: [id]}], error_calls: [{from, to}], data: [{symbol,
  units: [id], shared: [{line, key, units: [id]}]}], templates: [{id, by}]}`,
  plus `doc`. C may be code (TARGET): then the concept whose own code holds
  it, in `--doc` or in every concept doc with an index. Several: exit 1, the
  list on stderr, and with `--json` `{error, choices: [{doc, line, key,
  text}]}` on stdout; none: an error naming the unit.
- `aic graph [WHAT | --unit U | --concept C] [--doc D] [--why] [--json]` (no model):
  the entry points and edge counts; one unit's facts (`U`: code, see TARGET);
  or the facts of a concept's code; WHAT: either, the concept first.
  `--json`: `{version, entries, units}` (one unit's / the concept's units
  only, plus `concept` and `doc`, and `note`). `--why`: after each unit, which
  reader made each of its facts (`why: {id: [{fact, by, at}]}`): an
  extension and its query file:line or reader.py line, the engine's base layer
  (`base gdscript`, `queries/gdscript/tags.scm:8`, or an engine rule), or the
  reader of the whole unit (`templates`); a file named
  whose own unit has its name (a split file) is all its units.
- `aic readers [--json]`: the readers engine (venv, packages, version), each
  reader extension with its state here (`active`, `inactive`, `off`,
  `error`) and why (the files
  importing what it detects, the marker file, the package.json dependency,
  the setting), overrides, refused user directories. Works outside a project
  (no states then). `aic readers new NAME --language L [--extends X]`: an
  extension in the user's directory to fill in (reader.json, `L.scm` listing
  the captures, `samples/` with a sample and `expected.json`).
  `aic readers test [NAME] [--update] [--json]`: each sample through the
  engine, its facts (`unit: fact` lines) compared with `expected.json` (a
  diff when they differ, exit 1; `--update` writes them); no NAME: every
  extension, built-ins too.
- `aic tests TARGET [--doc D] [--json]` (no model): the tests that reach it
  (`graph.tests_reaching`), nearest first, each `file:start-end  name  (N
  hops)`; none: `no test reaches X`. When TARGET is tests, the app code they
  reach instead (`X reaches:`). `--json`: `{label, tests | reaches: [unit +
  hops]}` (+ `concept`, `doc`, `note`).
- `aic hover C [--doc D] [--json]` (no model): one concept at a glance, one
  call: its line, status, `pending build` when it is pending (Build; a `{ fields }`
  line: its owner's), with `, sent HH:MM` when a build sent its text as it is
  now, comment (its line's `// text` and its `//` lines)
  and the messages of its diagnostics (`diagnostics.<doc>.json` items on its
  index line), then touch's and the graph's text without their first line
  (the concept again); none when it has no code yet. `--json`: `{doc,
  concept: {line, key, text, note, status, comment, messages, pending}, touch,
  graph, text}` (touch, graph: text or null; pending: "" when not).
- `aic find Q`: one model call (template `find`) over the index; no code is
  sent; each unit's line has its entry's `[label]`. `--json`: `{question,
  matches: [{line, key, text, why, code: [unit]}], cost_usd}`, best first.
- `aic expand C [--fresh]`: the model proposes the concept's children, one level down,
  from its code (template `expand`). Output: the `fixes.<doc>.json` shape (see
  below), not written to any file, with one fix whose edit inserts the
  children after the concept's last descendant, one indentation step deeper
  (the doc's own step, else 4); the concept's trailing `//` note lines stay
  above them. The edit's `old` is whole lines with the line breaks around
  them (`line` is its first line), so it never matches part of a line. A
  child the model marks as having more beneath gets ` >`. The concept's own
  `>` stays until the human removes it. Plus `concept` (its key) and
  `cached_at`. Refusals, one line each: `C is not in the index yet: save the
  doc (it compiles), then expand`; `C changed since the last compile: …`
  (its line or note is not the index's: the code it maps to may be wrong);
  `nothing to expand: C has no code; build it first`.
  **Cache:** the model's answer is kept per concept in
  the user's state dir (`expand/D.json`, outside the project, read like a
  grant: see Layout; `{"<key>": {key, at, res}}`; an entry of another shape
  is a miss) and reused with no
  call while its key is the same: the concept's tree hash (its line, note and
  ancestors), its children's lines, the content hashes of the code it maps to
  as scanned now, and the template's source and text; lines elsewhere in the
  doc do not count. Then `cached_at` is when it was answered (and the text
  output says so); `--fresh` asks again. The edit is always made from the doc
  as it is now.
- **Build:** `aic render --prompt build --doc D` (or `aic submit --prompt
  build`, or `:Aic build`) renders `{{concept}}`: every **pending** concept, in
  doc order. A concept is pending when the code does not implement its own
  text (`ok_text` above) as written: it or one of its `{ fields }` is
  `to-build` or `mismatch`, or its text is not its `ok_text`, or it never
  compiled ok and the compile asked about it without an answer (`tries`). A
  `{ fields }` concept is part of its owner's text, never listed on its own.
  The baseline is what the code matched, not what was sent: a half-finished
  build stays pending, a concept that compiles ok drops off. With
  `--from N [--to M]`: the concepts those lines belong to, pending or not, in
  doc order, each once (a `{ fields }` line: its owner; a `//` line: its
  concept; blank lines: none, and no concept at all is a refusal: `nothing to
  build on lines N-M: no concept there`). One
  concept: its path and line, its text with all its children, the -/+ lines
  of its own text since `ok_text` (`Changed since the code last matched it`),
  `Last compile:` (status and message; of its fields when they say more; `not
  checked against this text yet` for an ok one), where it fits (parent,
  siblings, their code) and what it will touch (its code, else its parent's:
  files and lines, concepts sharing it, tests). Several: `N concepts, in this
  order`, each a separate change, grouped under their parent; each group's
  place in the tree and its parent's touch (for its concepts with no code yet)
  said once, then each concept numbered, with its text and all its children,
  -/+ lines, `Last compile:` and its own touch when it has code (concepts
  built in the same message left out of its `shared with`; a touch the same
  as an earlier one in the group says `the same as N. above`). Compile
  messages are one line each. A concept a build sent
  before, still pending with the same text, gets `(sent before, at HH:MM,
  still not built)` (the day too when not today). With no range, the index's
  `removed` follow, in a section that says they were deleted from the doc,
  asks the worker not to delete their code unless the human says so in that
  message (edit the preview), and to treat one as a renamed or moved concept
  above when it is one. Last, once, the screenshot rule
  (`concepts.SCREENSHOTS`): for a change to what a page looks like, run the
  app as the `start` file does, screenshot each changed page before and after
  outside the tracked source and say where; say so when it can't; no server
  left running; none when there is nothing to see. Refusals, one line each
  (exit 1): `D is compiling: wait for it to finish, then build` (its
  `compiling.D.pid` names a live compile); `D changed since its last compile:
  …` (the doc's sha is not the index's `doc_sha`; an older index: the doc's
  mtime is after `built_at`), without a range; `D has no index yet: …` (no
  range); `nothing to build: the doc and the code match`. With a range, a
  stale index is used: the message starts with `(Note: My concept doc changed
  since aic last compiled it, …)` and the render has that warning. The doc is
  read once per render.
  `concepts/D.sent.json` (written when a build is delivered, never on render):
  `{"concepts": {"<key>": {"text": "<own text as sent>", "at": 1760000000.0}}}`.
- **The build templates** all place the same `{{concept}}` and `{{tests}}`;
  only the ask differs. `build`: build it now. `plan` (`writes_doc`): rewrite
  the affected part of the concept doc into the full structure (child
  concepts, `// notes` with the rules and limits, `{ field }` shapes, in the
  doc's style, unrelated lines untouched), then make the code match it and
  say what changed in the doc; refused a write to the doc, put the proposed
  text in the answer. `grill` (`writes_doc`): ask about details and edge
  cases first, a few questions at a time, nothing changed before the answers,
  then as `plan`. `optimize` (`requires: [concept, selection]`): look for
  optimizations in the selected concepts' code, measure where it can, build
  those that keep behaviour identical, ask before the others; the doc's
  meaning stays; existing tests keep passing. For `optimize` (by name), a
  pending selected concept gets no -/+ lines and no `Last compile:`, but one
  line instead: `My doc and the code differ here (last compile: …); this
  change must not fix that: keep its behaviour exactly as it is.` A
  template that renders several concepts without placing `{{several}}` (one
  written for the old variables) gets a warning (see Prompt templates,
  Receipt). A project or user template of
  the same name overrides one as usual and gets the same variables; any
  template that places `{{concept}}` is offered by `:Aic build`.
- **After a turn:** when a worker's turn ends (the hook's Stop writes
  `turns/<sid>.json` in the user's state dir, outside the project) and a
  project file (the scan's files) or a concept doc changed, was added,
  deleted or renamed since the last turn end the watcher saw (the first
  time: since that turn began), `aic watch` runs `aic compile --after-turn
  SID` in the background: every concept doc that has an index compiles once
  (concept docs never compiled are left alone). At most one such compile
  runs at a time; turn ends meanwhile become one more, never less than 5 s
  after the last (`TurnEnds.MIN_GAP`). Records in the project (`workers/`)
  count for nothing.
  Only while `aic watch` runs, which is while an editor watches the project
  (Neovim starts it, and a send from Neovim starts it too), so no tokens are
  spent for nobody; the watcher stops these compiles when it exits. Each turn
  end is handled once, turn ends from before the watcher started are not
  its, compiler sessions are skipped (they never reach the hook anyway), and
  a compile writes no project file, so it cannot trigger itself. Off:
  `aic watch --no-auto-compile` (Neovim `auto_compile = false`) or
  `.aic/settings.json` `{"auto_compile": false}`. It goes through the usual
  compile: queued (`again.D`) while D compiles, no model call when nothing
  that matters changed. Before compiling it writes `concepts/turn.D.json`
  (`{session_id, at, pending: [keys]}`: what was pending, new lines
  included); the next pass of D takes it and writes `turn: {session_id, at,
  built, pending}` into the diagnostics, counted from the index (no second
  call). A doc the worker rewrote under a grant compiles the same way. Errors
  go into D's diagnostics (`error`). The doc compiles as saved; Neovim's
  notice says so when its buffer has unsaved changes.
- `render` works for any doc with no worker attached. Nothing was sent yet,
  so `previous`, `diff` and `hand_edits` are empty and the receipt's `seq` is
  0; sending it then needs a worker (`submit` fails without one).
  `{{diagnostics}}` of a concept doc comes from `.aic/concepts/`, with or
  without a worker; that of any other doc from the worker's session (empty
  without one).

## fixes.\<doc\>.json

`aic fix` asks the compile session for edits to a doc that resolve that doc's
current diagnostics. The compiler still writes nothing: the edits are data,
and the editor applies the ones the human picks to its own buffer.

```json
{"doc": "spec", "created_at": 1760000100.0, "compiled_at": 1760000000.0, "base_hash": "<sha256 of the text>",
 "fixes": [{"id": 1, "item": 3, "title": "Name the retried exception", "why": "one sentence",
            "kind": "incoherent", "severity": "warning", "message": "<the item's message>",
            "edits": [{"old": "exact text", "new": "replacement", "line": 12, "end_line": 12}],
            "conflicts": [2]}],
 "rejected": [{"title": "...", "item": 4, "reason": "its text occurs 2 times in the doc"}],
 "skipped": [{"item": 5, "message": "...", "reason": "the worker is wrong here, not the doc"}],
 "cost_usd": 0.01}
```
- `item` = 1-based index into that compile's `items` (`compiled_at` says which
  compile); `null` for a supporting fix that no item names.
- Every edit's `old` occurs exactly once in the text the proposal was made
  from. No edit touches an `<!-- aic: ... -->` marker line, and `new` has no
  invisible or bidi characters. A fix that fails these checks is in `rejected`.
- `conflicts`: the fixes whose edits overlap this one's; apply at most one of
  them.
- An editor locates each `old` again in its current text before applying, and
  refuses fixes that are stale (`old` gone or no longer unique).
- `skipped`: items the compiler answered without a doc change, plus every
  item it did not answer at all (`no doc change proposed`).

## Files

`aic compile FILE` / `aic fix FILE` work on any file, inside an aic project or
not, and need no worker. Each file keeps its own context in
`.aic/files/<path relative to the project>/` (outside a project:
`$XDG_STATE_HOME/aic/files/<absolute path>/`, default `~/.local/state`; then
nothing is written into the file's tree). The compiler runs with cwd = the aic
root, else the git toplevel, else the file's directory, and may Read around it.

```
files/<path>/
  state.json              {"compile": "<compiler session id>"}  resumed by every compile of this file
  diagnostics.json        the last compile (below)
  usage.json              context/cost (see Usage)
  git/                    private bare repo for `aic fix`'s hunk picker (the project's repo is never touched)
```

```json
{"file": "src/m.py", "path": "/abs/src/m.py", "compiled_at": 1760000000.0, "summary": "one sentence",
 "base": "<the file's text this compile saw>", "cost_usd": 0.05,
 "items": [{"severity": "error|warning|note", "code": "off-by-one", "message": "...", "line": 3,
            "snippet": "range(1, n)", "label": "starts at 1",
            "secondary": [{"line": 4, "snippet": "xs[i]", "label": "indexed here"}],
            "note": "...", "help": "...",
            "fix": [{"line": 3, "old": "whole lines of base\n", "new": "their replacement\n"}],
            "fix_error": "why the suggested edit was dropped",
            "no_fix": "why `aic fix --warnings` gave no edit (it is not asked again)"}]}
```
- `fix` edits are whole-line replacements of `base` (`old` empty: insert
  before `line`), checked when compiled: `old` is in the file, `new` has no
  invisible or bidi characters, and no two items' edits overlap. A failing one
  is dropped and `fix_error` says why.
- `aic fix --warnings` adds `fix` (same checks, also against the other
  items' edits; its `help` may replace the item's) or `no_fix` to warnings
  that had neither, and rewrites diagnostics.json; the next compile replaces
  it all.
- Each compile sends the whole file, the previous items and the diff since
  the last compile (template `file`, see Compiler templates); the new list
  replaces the old. `--reset` starts the file's session afresh.
- `aic fix FILE` moves each item's edits from `base` onto the file as it is now
  (by line diff): an item applies when its lines (an insertion: the lines on
  both sides) are unchanged since the compile; one whose text is already there
  counts as applied; the others are skipped with a warning. The result goes to
  `git restore -p` from `git/` (index = the file now, source = with the
  suggestions), so only the compiler's hunks are offered, through your git
  config (colors, `interactive.diffFilter`). `--all` writes them all, no
  questions.

## Usage

`sessions/<sid>/usage.json` (written by the backend under `usage.json.lock`):

```json
{"compile": {"session_id": "…", "model": "claude-sonnet-5-5", "ctx_tokens": 41234,
             "ctx_window": 200000, "turns": 12, "cost_usd": 1.2, "updated": 1760000000.0,
             "compacted_from": "…" | null,
             "calls": [{"ts": 0, "in": 2, "cache_read": 30000, "cache_write": 4000,
                        "out": 900, "cost": 0.08, "note": "compile"}]},
 "ask":    { …same… },
 "worker": {"model": "claude-sonnet-5-5", "ctx_tokens": 106701, "ctx_window": 200000 | null,
            "turn": 21, "updated": 1760000000.0},
 "windows": {"claude-sonnet-5-5": 200000}}
```
- `ctx_tokens` = prompt size of the session's latest call (input + cache read +
  cache write) = how full its context is. `calls` keeps the last 30.
- Each call also has (older records may lack them): `task` (`compile`, `ask`,
  `whatif`, `fix`, `compact`, `concepts`, `outline`, `find`, `expand`), `doc`
  (the doc, or the file of `aic compile FILE`), `model`, `turns`, `seconds`
  (wall clock, as aic timed it; else claude's `duration_ms`), `api_seconds`
  (claude's `duration_api_ms`), `tools` (tool calls; only for a streamed call,
  see Progress). Whatever the caller passes as `usage_extra` to
  `compiler.run_claude` is merged in: a concept doc's compile adds `concepts`
  and `units` (how many it asked about) and `files: {file: units}` (whose code
  was in the call).
  One call's time and tokens can't be split between those files.
- The same records are kept in `concepts/usage.json` (keys `<task>.<doc>`) and
  `files/<path>/usage.json` (key `compile`). `aic usage --json` adds `calls`:
  all of them, oldest first, each with `source` (`session`, `concepts`, `file`)
  and `key`; `aic usage` shows the last 15, then totals by task, by doc or
  file, and by file for concept compiles. It needs no worker (then `sessions`
  is `{}`).
- `windows` = context window per model id, learned from compiler calls; the
  worker's `ctx_window` comes from it (null until known).
- `aic usage --json` prints `{"sessions": <usage.json>, "quota": … | null}`
  where quota (read from the OMC HUD cache when present, never fetched) is
  `{"five_hour": 57, "five_hour_resets_in": 12600, "weekly": 15,
  "weekly_resets_in": 563400, "buckets": [{"id","label","percent","resets_in"}], "age_s": 30}`
  (`*_resets_in`: seconds from the call to the reset, null when unknown).
- `aic compact compile|ask` asks that compiler session for a handoff summary
  and continues in a fresh session seeded with it; `--reset` starts fresh with
  no summary. Prints one line. The next compile after a compile-reset re-reads
  the full trace.

## Progress

Every model call is streamed (`--output-format stream-json
--include-partial-messages`) when someone watches it: stderr is a terminal
(and no `-q`), or `AIC_PROGRESS=1` is in the environment (Neovim sets it), or
`-v`. Otherwise it is one JSON result, as before.

- **Terminal** (stderr only, never stdout): one status line redrawn in place,
  `   Compiling app ⠙ 12s · sonnet-5-5 · Read auth.py` plus the text or
  thinking streaming in; text the model writes before a tool call and its
  thinking blocks as dim one-line snippets above it; at the end
  `    Finished compile app in 3.6s · 12.4k in / 380 out · cache 9.1k · $0.02 · 3 tool calls`
  (in = input + cache read + cache write). `-q` (on compile, ask, fix,
  concepts, find, expand, compact) turns both off.
- **Editors**: in a project with `.aic/`, `progress/<pid>-<n>.json` is
  rewritten (atomically, at most ~3 times a second) while the call runs:

  ```json
  {"pid": 4242, "task": "concepts", "doc": "app", "verb": "Compiling", "model": "claude-sonnet-5-5",
   "started": 1760000000.0, "updated": 1760000012.3, "seconds": 12.3, "state": "running|done|error",
   "doing": "Read auth.py", "text": "the text or thinking streaming in", "tools": 3,
   "summary": "Finished compile app in 3.6s · …", "error": "…"}
  ```
  `summary` only when done, `error` when it failed or was interrupted. The
  editor shows it, then deletes the file. A `running` file is rewritten at
  least every second; an editor treats one not updated for 10 s as gone (its
  pid may be reused). The next call removes files left `running` by a dead
  pid, finished ones older than 60 s, and anything older than 10 minutes.
- SIGHUP/SIGTERM to aic during a call end it and kill claude's process group
  (a streamed claude has its own session). Neovim sends SIGTERM to the aic
  commands still running when it quits.

## Colour

Human output is coloured cargo-style (cyan main colour, bold names, green
done, yellow warnings and to-build, red errors, dim detail), token by token
and the same in every command (`aic/style.py`): `file` then `:10-20` cyan,
`file:` then a bold symbol, concept keys with the path dim and the name bold,
`L12` and `->` cyan, HTTP methods bold magenta, URL paths blue with `<params>`
dim, status codes 2xx green / 3xx cyan / 4xx yellow / 5xx red, `table:`,
`session:`... dim with the name magenta, `(asides)` dim, figures with the
units dim. The 16 ANSI colours, so the terminal theme decides the shades
(rustc's own colours for `aic compile FILE`). Decided per
stream: on when that stream is a terminal; off with `NO_COLOR`; forced with
`FORCE_COLOR` or `CLICOLOR_FORCE` (not `0`). Never when an agent runs aic
(`CLAUDECODE=1`, `AIC_ROLE` set), whatever else says. Model-written text
printed to a terminal loses its control characters. Never coloured: `--json`
output, `aic hook`, files aic writes, and what is sent to the worker
(`render --json`, `submit`). `--color auto|always|never` on every command but `hook`
overrides it. File paths are orange (SGR `38;5;173`, `AicExploreFile` in Neovim), `` `code` `` cyan, session ids
dim, `'quoted names'` bold between dim quotes, numbered code's `78|` gutter cyan; `-h` and usage errors
are coloured too. What a person or a model wrote is only touched for its paths, `file:lines`, `` `code` ``
and @anchors.

## human.jsonl (editor appends)

```json
{"ts": 1760000000.0, "file": "src/app.js", "hunks": [ <hunk>, ... ]}
```

## Anchors

Anchors work in docs, in chat, and in ask questions. The grammar below is
canonical; Python and Lua must both pass `tests/anchor_cases.json`.

- An anchor starts with `@` at the start of a line or after whitespace or one
  of `( [ { " ' ,` (so `a@b.com` and `` `@x` `` are not anchors).
- Token: `@show:` takes `[\w./^~@{}-]+`; anything else runs until whitespace
  or one of `( ) [ ] { } " ' ` , ; < > |`.
- Trailing `. , ; : ) ]` are stripped, except a `..` path part (`@log:../..`);
  a trailing `}` is stripped unless it closes a `{` (`@show:HEAD@{1}`).
  `!` and `?` are not stripped (so `@a.py!` is not an anchor).
- Path and suffix split at the first `:`. Suffix `N` (N ≥ 1), `N-M`
  (1 ≤ N ≤ M), or a symbol `[A-Za-z_][\w.]*`; anything else is not an anchor.
- An existing directory, with or without trailing `/`, is a dir anchor (no
  suffix allowed); a regular file written with a trailing `/` is not an anchor.
- One entry per occurrence (resolution de-duplicates).

| anchor | means | `gd` in Neovim |
|---|---|---|
| `@path/file.ext` | a project file | open it |
| `@path/file.ext:42` | one line | open at line |
| `@path/file.ext:10-20` | a line range | open at 10, select 10-20 |
| `@path/file.ext:symbol` | first definition-ish match of `symbol` (`[A-Za-z_][\w.]*`) | open at the match |
| `@path/dir/` | a directory (trailing `/`) | open the directory listing |
| `@/abs/path…` `@~/path…` | the same forms, outside the project | same |
| `@diff` | `git diff HEAD` of the whole project (staged + unstaged) | diff in a scratch buffer |
| `@diff:path` | `git diff HEAD -- path` | same |
| `@staged` | `git diff --cached` | same |
| `@log` / `@log:path` | recent `git log` (whole repo / one path, with --stat) | log in a scratch buffer |
| `@show:REV` | `git show REV` (message, stat, patch); REV like `HEAD~1`, `abc123`, `main` | same, filetype git |
| `@turn:N` / `@turn:last` | everything the worker did in turn N (from the trace) | jump to that turn in the trace |

A path anchor is only an anchor if the path exists (or is `@diff…`/`@staged`/`@log…`/`@show:…`/`@turn:…`);
otherwise the text is left alone.

Resolution (`aic anchor <text>` / `aic.anchors`) turns each anchor into a
context block that the backend adds to what it sends:
- **compile / ask**: every anchor in the spec, the question and the context
  excerpt is resolved and inlined for the compiler (numbered lines, bounded
  size). Outside-project content is resolved only from text the human typed
  (spec, question), never from the excerpt (code or chat the worker/compiler
  wrote). Only explicit outside `@dir/` anchors in that text become `--add-dir`,
  and never `/`, the home directory, a parent of the project or a credential path.
- **submit**: line ranges, symbols, diffs, turns and outside-project files are
  (and git log/show) inlined in the pasted body under "Referenced context"; plain in-project files
  and directories are left as paths (the worker can read them itself), and
  outside-project files are named but never pasted.
- **Always**: "outside" is decided by real path (symlinks count where they
  point); credential-like paths (`~/.ssh`, `~/.aws`, `*.pem`, `.env`, …) are
  never read; non-regular and binary files are refused; git runs with
  `core.fsmonitor` off and without external diff/textconv drivers.

`aic anchor --json <text>` prints `[{"anchor","kind","path","abs","line","end","symbol","exists","text"}]`
where `kind` is `file|line|range|symbol|dir|diff|staged|log|show|turn` and `text` is the
resolved content (bounded). Editors use it for `gd` on `@diff…`/`@turn:…`.

## CLI (`aic/bin/aic`, run with cwd anywhere inside the project)

| command | effect | stdout |
|---|---|---|
| `aic init [--allow CMD]...` | create `.aic/`, install hooks into `.claude/settings.local.json`, set up the readers engine's venv when it is missing (downloads its pinned packages once); `--allow`: the worker may run CMD unasked (see What the worker may run unasked) | message |
| `aic sessions [--json]` | list worker sessions (hook-registered + transcripts on disk) | JSON list `[{session_id, updated, state, title, pane, reachable, attached, pinned}]` |
| `aic attach <sid>` / `aic attach --auto` | pin / unpin worker | message |
| `aic start [--json] [--wait] [--new]` | attach to the project's live worker; when there is none, start `claude` in a detached tmux window first; `--new`: start one more; `--wait`: wait while it asks something (see Starting a worker) | one line / JSON (`--wait`: `{"waiting"}` lines first) |
| `aic show [--session SID]` | bring the human's tmux client to a worker's window, or say how to attach (see Going to a worker) | one line |
| `aic status --json` | `{"root","session_id","dir","worker":{...}\|null,"hold":bool,"compiling":bool,"watching":bool,"grant":{...}\|null,"state_dir","state_mismatch":bool}` (`grant`: the attached worker's write grant, see Write grants; `state_dir`: the user's aic state dir in use, `state_mismatch`: the worker's hook used another) | JSON |
| `aic watch [--no-auto-compile]` | long-running: tails transcript + human.jsonl → trace.jsonl, touched.json, of every live session and the attached one (see trace.jsonl events). Recompiles the concept docs after a worker's turn (Concepts, After a turn; not with `--no-auto-compile`). Exits when stdin closes or on SIGTERM (stopping those compiles). Writes watch.pid. | log lines |
| `aic compile --after-turn SID` | (run by `aic watch`) every concept doc with an index, once, recording what the turn built (Concepts, After a turn) | one line per doc |
| `aic docs [--json]` | list docs | JSON `[{name, path, mtime, compile, compile_template, prompt, concepts}]`, newest first |
| `aic compile [--doc D] [--print]` | doc D (default `spec`) + activity since the last compile → compiler Claude → diagnostics.D.json, through D's compile template (see Compiler templates). Busy: queues one more run of D and prints `compile queued: …`. `--print`: the prompt only | summary line |
| `aic compile FILE [-v] [--reset] [--color auto\|always\|never] [--print]` | FILE (any file, see Files) → its own compiler session → files/<path>/diagnostics.json. `-v`: the compiler runs with `--output-format stream-json` and each step is printed as it happens (`Reading`/`Searching`/`Listing` what, its in-between text, `Failed` tool calls, `Finished` with time and cost). `--print`: the prompt only. Exit 1 when there are errors | nothing; rustc-style diagnostics on stderr |
| `aic ask [--doc D] [--context-file F] [--whatif] [--template T] [--print] <question...>` | ask the chat compiler about doc D (default `spec`; it may not exist yet), through compiler template T (default `ask`; `whatif` with `--whatif`); appends to chat.md | answer markdown |
| `aic ask --fork [--session SID] [--turn N] [--concept KEY [--doc D] \| --unit ID] [--json] [--dry-run] [--print] <question...>` | ask a read-only copy of the worker about a change (see Asking a copy of the worker); appends to chat.md | answer markdown / JSON |
| `aic fix [--doc D] [--from N --to M] [--content-file F] [--json] [--print]` | the compile session proposes edits to doc D that fix its diagnostics (with a range: only the items about those doc lines). F = the doc's text as the editor has it, unsaved edits included (default: the saved doc). Never edits anything. Errors if there are no diagnostics to fix | `fixes.D.json` content (`--json`), else a readable list |
| `aic fix FILE [--all] [--warnings [-v]]` | apply the last compile's suggestions to FILE hunk by hunk with git's picker, skipping lines changed since the compile (see Files). `--warnings`: first ask the file's compiler session (template `fixfile`) for edits to the warnings that have no `fix` and no `no_fix`; `-v` shows that call's steps | git's picker; notes on stderr |
| `aic concepts [--doc D] [--print]` | write the first concept doc `.aic/docs/D.aic` (default `app`) from the code (template `outline`); refuses when D exists as `.md` or `.aic` | one line |
| `aic compile --doc D` on a concept doc | re-index the code against D, then match (see Concepts); no worker needed; `--print`: the prompt, or that nothing changed | summary line: concepts and units asked, model calls, seconds, counts |
| `aic find [--doc D] [--json] [--print] QUESTION...` | concepts that answer a plain-language question, ranked, with their code (D: the only concept doc) | ranked list / JSON |
| `aic tests [--doc D] [--json] TARGET` | the tests that reach a concept or code, nearest first (a test: the app code it reaches) (no model) | text / JSON |
| `aic hover [--doc D] [--json] CONCEPT` | a concept's status, comment, diagnostics, touch and graph in one call (no model) | text / JSON |
| `aic touch [--doc D] [--json] CONCEPT` | what changing a concept touches: code, concepts sharing it, tests; from the code graph: entry points, callers, status codes, error paths, shared data, templates, tests reaching it (no model) | text / JSON |
| `aic graph [WHAT \| --unit U \| --concept C] [--doc D] [--why] [--json]` | the code graph (no model): entry points, or one unit's / a concept's code's facts; `--why`: which reader made each | text / JSON |
| `aic readers [--json]` · `aic readers new NAME --language L [--extends X]` · `aic readers test [NAME] [--update]` | the reader extensions active here and why, the engine; scaffold one; run their samples | text / JSON |
| `aic expand [--doc D] [--json] [--print] [--fresh] CONCEPT` | propose the concept's children from its code, as data; never edits the doc; the last proposal is reused while it holds, `--fresh` asks again | readable proposal / fixes JSON |
| `aic prompts [--json]` | list templates (the winning one per name) | JSON `[{name, source, overrides, path, description, header, requires, input, uses_input, uses_concept, marks_sent, writes_doc}]` (`overrides`: the sources it shadows); a broken one has `error` instead |
| `aic prompts --compiler [--json]` | list compiler templates | JSON `[{name, source, overrides, path, builtin?, description, task, model}]` (`builtin`: the built-in of that name; `model`: the one that counts, null for project templates); a broken one has `error` |
| `aic render --prompt P [--doc D] [--from N --to M] [--input TEXT] [--tests\|--no-tests] [--json]` | render template P for doc D: what a submit would send (works with no worker attached; sending it needs one). `build` (`plan`, `grill`) with no range: every pending concept (Concepts, Build). `--tests`/`--no-tests`: `{{tests}}`, remembered | `{header, body, receipt[, tests_forms][, warnings]}` (warnings also on stderr) |
| `aic submit [--doc D] [--prompt P] [--from N --to M] [--input TEXT] [--tests\|--no-tests] [--now] [--wait]` | render **built-in** template P (default `selection` with a range, else `spec`; project/user templates are never sent unseen: render them and use `--rendered`) and send it: type the header + paste the body into the worker pane; queued if busy (absorbed at the next tool call); `--now` = Claude Code send-now (interrupts the running tool). Refuses while a dialog is open or the worker's input box has text in it; `--wait`: waits until that is over (see Prompt templates, What aic types into). | message |
| `aic submit --rendered FILE\|- [--now] [--wait]` | send a rendered prompt (`aic render --json`, header/body possibly edited; `-`: on stdin, as Neovim passes it); applies its receipt. It goes to the receipt's session or nowhere (see Prompt templates, Receipt). Every submit takes `--json` | message / `{"session_id", "title", "message"}` (`title`: the start of the id when it has none; `--wait`: `{"waiting"}` lines first; `warning`: sent, but look at the worker) |
| `aic turn [N\|last] [--session SID] [--doc D] [--json]` | what the AI did in a turn of a worker (default: the attached one), by concept, outside its scope first (see Turns; no model) | text / JSON |
| `aic turn --all [--doc D] [--json]` | the last turn of every live worker, the attached one first, and its earlier turns' changes that are not decided yet (see Turns) | text / JSON `{"turns": [...]}` |
| `aic review accept --in-scope [--turn N] [--session SID] [--doc D] [--seen JSON] [--json]` | accept every pending change that is in the turn's scope (see Turns) | one line / `{"accepted", "skipped"}` |
| `aic review accept\|back [--turn N] [--session SID] (--concept KEY [--doc D] \| --unit ID) [--seen EVENT] [--undo \| --reason TEXT] [--json]` | accept a concept's edits of a turn, or render the prompt that asks to put them back (never sent here; see Turns) | one line (`{"message"}`) / as `aic render` |
| `aic grant [--json] \| --end` | the project's write grants (see Write grants), or end them all now | text / JSON / one line |
| `aic hold` | set hold | message |
| `aic continue [message...]` | clear hold; type `message` (default "continue") into worker pane | message |
| `aic usage [--json]` | per-session context/cost + account quota, and every recorded model call: the recent ones and totals by task, doc/file and (concept compiles) file (see Usage); no worker needed | text / JSON |
| `aic compact compile\|ask\|worker [--reset]` | summarize-and-restart (or reset) a compiler session; `worker` types `/compact` into the worker pane (no reset) | message |
| `aic anchor [--json] TEXT` | resolve every anchor in TEXT (see Anchors) | blocks / JSON |
| `aic skill` | install the `aic-prompts` skill into `.claude/skills/aic-prompts/SKILL.md` (`{AIC}` = this aic); the worker runs it as `/aic-prompts`: it reads `aic history`, proposes templates for repeated requests and writes the approved ones to `.aic/prompts/` | one line |
| `aic history [--json]` | what the human asked in this project: prompts typed to every worker session on disk (compiler sessions, harness messages and slash commands and re-sent prompts left out; newest session first), then questions to the compiler (`chat.md`; what-if ones as kind `whatif`) | text, one per line; JSON `[{kind: "prompt", session, ts, text} \| {kind: "question" \| "whatif", session, how, text}]`; texts are cut at 2000 characters |
| `aic hook` / `aic-hook` | hook entry point (stdin = hook JSON); `init` installs the lighter `bin/aic-hook`. Records the worker (pane, tmux socket, pid, state; turn ends in the user's state dir), enforces holds, activates and ends write grants, and denies the worker's Write/Edit/MultiEdit/NotebookEdit under the guarded parts of `.aic/` (symlinks resolved), plus Bash commands that write there, except what a write grant allows (see Write grants) (see Compiler templates, Trust rule, "The docs guard"); the turn goes on. Never runs for the compiler (`AIC_ROLE=compiler`, project hooks off) | hook JSON |

Exit code non-zero ⇒ stderr holds a one-line human-readable error.

Context file for `ask` (written by editor, any subset):
```json
{"where": "doc|trace|code|diagnostic|chat", "doc": "name (where=doc)", "file": "rel/path", "line": 12,
 "excerpt": "text around cursor", "event": { <trace event> }, "diagnostic": { ... }}
```
