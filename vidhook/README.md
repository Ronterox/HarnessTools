# vidhook

A short narrated video of what each Claude Code turn changed. After a turn
that edited files, a Stop hook writes a brief of the turn and a detached
worker has a headless Claude make an explainer video of it in the
VideoMaking repo, with its `explainer-video` skill. It's off by default;
`vidhook run` makes one for a turn you pick, on or off, of a Claude Code,
Codex or agy session, and `prefix + V` in tmux (`vidhook pane`) makes one of
the pane you're looking at.

- `vidhook-hook.sh`: the Stop hook. It returns at once unless vidhook is on,
  it isn't running inside vidhook's own child (`CLAUDE_VIDHOOK_CHILD`),
  `stop_hook_active` is false, and `bg-pending` (from `notify/`) is 0. Then it
  runs `vidhook-brief --if-edits` on the latest turn, with the hook's `cwd`
  and `last_assistant_message`, and if the turn edited files, starts the
  worker on the brief with `setsid -f`.
- `vidhook-brief [--turn UUID] [--cwd DIR] [--message-file FILE] [--if-edits] TRANSCRIPT`:
  writes a turn brief to `~/.cache/vidhook/briefs/<id>.md` and prints its
  path. `--if-edits` writes nothing and exits 1 when the turn edited no files;
  without it, such a brief says no files were edited.
  - A turn runs from a real user prompt to the next one, or to the end of the
    transcript for the latest turn. Tool results, task notifications and
    slash-command output don't count as prompts. Without
    `--turn` it's the latest turn. It reads the transcript backwards and stops
    at the turn's prompt, so a long session costs no more than the turns after
    it.
  - Edits are the successful `Write`, `Edit`, `MultiEdit` and `NotebookEdit`
    calls, plus every file a `Bash` call changed (`sed -i`, scripts,
    `git apply`). Claude Code records those on the Bash call's result, as
    `toolUseResult.bashEditDiff`: a diff per file, and lists of changed,
    created and deleted files. A file listed without a diff gets an edit that
    says no diff was recorded. Both are counted in the main transcript and in
    every subagent transcript written since the prompt:
    `<session-id>/subagents/agent-*.jsonl`, nested agents in the same folder,
    workflow agents under `subagents/workflows/wf_*/`. Only a subagent's
    entries from the turn (timestamped from its prompt to the next) count, so
    a resumed agent's older edits don't. A file that Bash created and then
    deleted in the same transcript is scratch and doesn't count.
  - The brief has the project dir (`--cwd`, or the last cwd the transcript
    recorded in the turn), when the turn started and, for a past turn, when it
    ended, the user prompt, the final assistant message (`--message-file`, or
    the last assistant text of the turn in the transcript), each edited file
    with who edited it, snippets of each edit (old and new strings, truncated),
    and for files in a git repo the `git diff --stat HEAD`, `git status --short`
    and any commits made during the turn. The full uncommitted diff goes next
    to it as `<id>.diff`. For a past turn the diff and status are of the
    working tree now, not at the end of that turn, and the brief says so.
  - `vidhook-brief --list [-n N] [--no-count] TRANSCRIPT` prints the last N
    turns (default 30), newest first, one per line: the prompt's uuid (what
    `--turn` takes), its timestamp, the edit count (main and subagents, the
    same count the brief has; empty with `--no-count`), and the prompt on one
    line. Turns whose prompt is a slash command (`/model`, `/compact`, ...)
    are left out, though they still end the turn before them.
- `vidhook-worker [BRIEF]`: renders briefs one at a time, under `flock` on
  `~/.cache/vidhook/lock`. A brief that arrives while a render runs takes the
  single pending slot (the latest wins), and the running worker renders it
  next. Each render runs, in the VideoMaking repo,
  `claude -p --output-format stream-json --verbose --settings '{"disableAllHooks":true}' --permission-mode dontAsk`
  with only `Read`, `Write`, `Edit`, `Glob`, `Grep`, `Skill` and `Bash(bun:*)`
  allowed, the prompt on stdin (see Prompts), and the session saved like any
  other (its transcript is under `~/.claude/projects/` for the VideoMaking
  dir). The script id is
  `auto-<project>-<yyyymmdd-hhmmss>-<4 hex digits>`, random so that two briefs
  in the same second differ. While it runs, a card at the top right
  (`notify/speak-popup.py`, found next to the worker's real path) shows
  "Creating explainer video — <project>", the turn's user prompt cut to one
  line, and the time elapsed. Under the prompt, the last six things the child
  did, one line each, newest at the bottom: its comments, its tool calls (the
  file name for `Read`/`Write`/`Edit`, the description or command for Bash,
  the skill, the pattern for `Grep`/`Glob`) and the last line of each result,
  errors in red. stream-json reports nothing during a tool call, so a call
  running for more than 3 s shows how long it has been running (the `bun video`
  render takes minutes). Closing it with ✕, or pressing Super+Shift+V
  anywhere, cancels the render: the worker stops `claude` and everything it
  started, found by the `CLAUDE_VIDHOOK_JOB` tag in their environment, with
  `TERM` and then `KILL` after 3 s. The last status is then `cancelled`, with
  no popup, and the pending brief, if any, renders next. Without a display, or
  if the card fails, the render runs without it. When it's done, the card
  closes and the video opens with `xdg-open`; on failure, a popup (up to
  30 s, `notify/timed-popup.py`) points at the log.
- `vidhook on|off|status`: the toggle, a flag file at `~/.claude/vidhook.on`.
  It takes effect at the next Stop, with no restart. `status` prints on or
  off, whether a render is running, the pending brief, and the last video and
  log.
- `vidhook run [--last] [--prompt NAME] [SESSION]`: a video of one turn now,
  whether vidhook is on or off. An fzf picker lists the running Claude Code
  sessions, found as aipanel finds them: `~/.claude/sessions/*.json` whose pid
  is alive and still has the recorded `procStart` (field 22 of
  `/proc/<pid>/stat`), with a transcript under `~/.claude/projects/`.
  vidhook's own renders (`CLAUDE_VIDHOOK_CHILD=1` in their environment) are
  left out. It also lists the live Codex and agy sessions that
  `vidhook-foreign sessions` prints; if that script is missing or fails, only
  the Claude sessions are listed. Each row has the agent (claude, codex, agy),
  the project (the cwd's name), the session name, its status (busy, idle,
  shell), how long ago it last updated, and its latest prompt that isn't a
  slash command, on one line, most recently updated first. `SESSION` (a
  session id prefix, a pid, part of the project name, case ignored, or
  `claude`, `codex` or `agy`) skips the picker when it matches one session,
  and narrows it when it matches several. A second picker lists the session's
  last 30 turns, newest first: the time (blank when the turn has none), how
  many edits the turn made (main and subagents) and the prompt. Slash-command
  turns aren't listed. Enter on the first row takes the latest turn that isn't
  one; `--last` takes it without the picker. A turn with 0 edits can be
  picked; its brief says no files were edited. Without `--prompt`, a third
  picker then offers the prompts (see Prompts): `default`, the custom ones
  with their first line, and `+ new prompt…`, which asks for a name and makes
  it as `vidhook prompt add` does. `--last` without `--prompt` uses `default`.
  Then it writes the brief with `vidhook-brief` (or `vidhook-foreign brief`,
  with the session's cwd, for Codex and agy), starts the worker with
  `setsid -f` (with `HUP` ignored, so a terminal that closes at once doesn't
  take it along) and prints the brief's path. The rest is the hook's: the same
  pending slot, card, cancel key and auto-open. The render is always Claude's,
  whichever agent made the turn; Codex and agy have no hook, so their turns
  get a video only through `vidhook run`. Esc in a picker exits 0 and does
  nothing. A picker needs `fzf` and a terminal; without them it stops with an
  error, so give `SESSION` and `--last`. An unknown `--prompt` name is an
  error before any brief is written.
- `vidhook pane [PANE]`: a video of what a tmux pane shows, at once, with no
  pickers, whether vidhook is on or off. It saves the pane's screen and up to
  1000 lines (60 KB) of the scrollback above it as `<id>.screen.txt` and
  `<id>.scrollback.txt` next to the brief; in copy mode the screen is the part
  scrolled to. The brief is the latest turn of the Claude Code, Codex or agy
  session whose process is on the pane's terminal, even if that turn is still
  running. With no agent there (a shell, an editor), it's the pane's command
  and the repo's `git status`, last commits and diff. The render uses
  `prompts/pane.md`, which makes the screen the subject and the rest its
  background. The result or the error goes to tmux's status line. The rest is
  as in `run`: the pending slot, card, cancel key and auto-open. `PANE`
  defaults to the pane it runs in.
- `vidhook-foreign`: lists live Codex and agy sessions and their turns, and
  writes a turn brief in `vidhook-brief`'s layout with an `Agent: Codex|agy`
  line. It reuses aipanel's session and transcript parsers from `../aipanel`.
- `vidhook prompts`, `vidhook prompt add|edit|rm|show NAME`: the prompts a
  render can use (see Prompts). `prompts` lists `default` and then the custom
  ones, each with its first line. `add` starts from `prompts/default.md` and
  opens `${VISUAL:-${EDITOR:-vi}}`. A file left empty after `add` or `edit`
  is removed, and the command exits 1. `default` can be shown but not edited
  or removed.

## Prompts

The worker's prompt is a style part followed by a fixed part. The style part
is `<brief>.prompt` (the brief's path with `.prompt` for `.md`) if it exists,
else `prompts/default.md`, found next to the worker's real path. The job log
says which one it used. In it, `{{agent}}` (the brief's `Agent:` line, or
"Claude Code"), `{{project}}`, `{{brief}}`, `{{diff}}` and `{{id}}` (the script
id) are filled in. The fixed part, always appended, gives the brief and diff
paths and says to read them first, the script id and its file, how to run
`bun`, not to open the video, and to print only the mp4's path.

Custom prompts are `${XDG_CONFIG_HOME:-~/.config}/vidhook/prompts/<name>.md`,
with names of letters, digits, `.`, `_` and `-`; `default` is reserved for the
shipped one. `vidhook run` copies the chosen prompt to `<brief>.prompt`, so
editing or removing it later doesn't change a render that's still pending.
`default` writes no copy. The hook always uses `default`. `vidhook pane`
always uses `prompts/pane.md`, with `{{screen}}` and `{{scrollback}}` filled in
with its two files.

## Why it can't touch the conversation

A Stop hook reaches Claude's context only through its stdout, exit code 2, or
`decision: block`. The hook sends all of its output to `/dev/null` from the
first line, always exits 0, and the worker is detached from it. The child
Claude runs with all hooks disabled, so its own Stop doesn't run `notify.sh`,
speech, whalechan or vidhook. `CLAUDE_VIDHOOK_CHILD=1` backs that up. The
worker also drops `TMUX`/`TMUX_PANE`, so the child never touches the parent
session's tmux window.

## Settings

Set these in the environment Claude Code starts from, or in the `env` of
`~/.claude/settings.json`: the worker inherits the session's environment.

- `VIDHOOK_MODEL`: the child's model, default `sonnet`.
- `VIDHOOK_BUDGET`: `--max-budget-usd` for each render, default `5`.
- `VIDHOOK_HOTKEY`: the key that cancels a render (GTK accelerator syntax),
  default `<Super><Shift>v`. It's grabbed only while the card is open. It
  differs from speak's keys, so a press meant for speech that starts at the
  same moment doesn't cancel the video.
- `VIDHOOK_OPEN=0`: show a popup with the finished video's path instead of
  opening it.
- `VIDHOOK_DRY_RUN=1`: log the exact `claude` command, prompt and brief path
  instead of running it, with no card.
- `VIDHOOK_REPO`: the video repo, default
  `~/Documents/Projects/AIProjects/VideoMaking`.

Logs: `~/.cache/vidhook/logs/<id>.log` per render (command, prompt, the
card's feed, the child's final answer, or the result's subtype such as a
budget stop when there is no answer), `~/.cache/vidhook/worker.log` for
anything else. The raw stream (which holds base64 images of the frames the
child checks) is never logged; it and the feed are removed after each render.

## Usage

```
vidhook on|off|status
vidhook run [--last] [--prompt NAME] [SESSION]
vidhook pane [PANE]
vidhook prompts
vidhook prompt add|edit|rm|show NAME
```

## Install

```sh
ln -s "$PWD/vidhook/vidhook-hook.sh" ~/.claude/hooks/vidhook.sh
ln -s "$PWD/vidhook/vidhook" ~/.local/bin/
```

and add a Stop entry to `~/.claude/settings.json`:

```json
{ "hooks": [ { "type": "command", "command": "~/.claude/hooks/vidhook.sh" } ] }
```

For `prefix + V`, in `~/.tmux.conf`:

```
bind V run-shell -b '~/.local/bin/vidhook pane "#{pane_id}"'
```

It needs `jq`, `rg`, `flock`, `setsid`, `xdg-open`, and `bun` for
the VideoMaking repo, and `fzf` for `vidhook run`'s pickers; the card needs
what speak's popup does (see `notify/`). The hook and `vidhook` find
`vidhook-brief` and the worker next to their own real path, `vidhook` finds
`vidhook-foreign` there too, the worker finds `prompts/default.md` next to
its own, and the hook finds `bg-pending` in `~/.claude/hooks/`.
`vidhook-foreign` needs Python 3 and `../aipanel`.

## Caveats

- Every turn that edits files costs a headless Claude run, up to
  `VIDHOOK_BUDGET` each, while vidhook is on.
- So does each `vidhook run`, and each press of `prefix + V`.
- `vidhook pane` sends the pane's text to Claude, secrets on it included. The
  prompt says to keep them out of the video, but nothing filters them.
- A turn's edits are bounded by time. A background agent still editing after
  the next prompt has those edits counted in the next turn.
- A past turn's brief has today's git diff and status of its files, which can
  hold later changes; only the edit snippets are the turn's own.
- `vidhook run`'s turn picker reads every subagent transcript written since
  the oldest of the 30 turns, which takes some seconds in a session with
  hundreds of MB of them.
- A cancelled render leaves its partial files (script, `out/<id>/`) in
  VideoMaking.
- Files changed through Bash count, but only as far as Claude Code records
  them. It credits a Bash call with every file that changed while the call
  ran, so another session editing the same checkout at that moment can be
  credited to this turn and start a video for it. Bash edits that Claude Code
  doesn't record aren't seen, and a turn with only those makes no video. A file
  created and deleted by two different transcripts (the main one and a
  subagent) still counts.
- A Codex or agy turn's edits made through shell commands can't be put down
  to files: unlike Claude Code's Bash, those CLIs record no list of changed
  files.
- The generated `stories/scripts/auto-*.json` scripts and `out/auto-*/`
  folders pile up in VideoMaking, and the briefs, their `.prompt` copies,
  pane texts and the logs in `~/.cache/vidhook/`. Nothing cleans them up.
- Briefs that pile up while a render runs are dropped except the latest.
