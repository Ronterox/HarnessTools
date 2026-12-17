# vidhook

A short narrated video of what each Claude Code turn changed. After a turn
that edited files, a Stop hook writes a brief of the turn and a detached
worker has a headless Claude make an explainer video of it in the
VideoMaking repo, with its `explainer-video` skill. It's off by default.

- `vidhook-hook.sh`: the Stop hook. It returns at once unless vidhook is on,
  it isn't running inside vidhook's own child (`CLAUDE_VIDHOOK_CHILD`),
  `stop_hook_active` is false, `bg-pending` (from `notify/`) is 0, and the turn
  edited files. Then it writes a turn brief to `~/.cache/vidhook/briefs/` and
  starts the worker with `setsid -f`.
  - The turn runs from the last real user prompt to the end of the transcript.
    Tool results, task notifications and slash-command output don't count as
    prompts. It reads the transcript backwards and stops at that prompt, so a
    long session costs no more than its last turn.
  - Edits are the successful `Write`, `Edit`, `MultiEdit` and `NotebookEdit`
    calls, plus every file a `Bash` call changed (`sed -i`, scripts,
    `git apply`). Claude Code records those on the Bash call's result, as
    `toolUseResult.bashEditDiff`: a diff per file, and lists of changed,
    created and deleted files. A file listed without a diff gets an edit that
    says no diff was recorded. Both are counted in the main transcript and in
    every subagent transcript written since the prompt:
    `<session-id>/subagents/agent-*.jsonl`, nested agents in the same folder,
    workflow agents under `subagents/workflows/wf_*/`. Only a subagent's
    entries from this turn count, so a resumed agent's older edits don't. A
    file that Bash created and then deleted in the same transcript is scratch
    and doesn't count.
  - The brief has the project dir, the user prompt, the final assistant
    message, each edited file with who edited it, snippets of each edit (old
    and new strings, truncated), and for files in a git repo the
    `git diff --stat HEAD`, `git status --short` and any commits made during
    the turn. The full uncommitted diff goes next to it as `<id>.diff`.
- `vidhook-worker [BRIEF]`: renders briefs one at a time, under `flock` on
  `~/.cache/vidhook/lock`. A brief that arrives while a render runs takes the
  single pending slot (the latest wins), and the running worker renders it
  next. Each render runs, in the VideoMaking repo,
  `claude -p --output-format stream-json --verbose --settings '{"disableAllHooks":true}' --permission-mode dontAsk`
  with only `Read`, `Write`, `Edit`, `Glob`, `Grep`, `Skill` and `Bash(bun:*)`
  allowed, the prompt on stdin, and the session saved like any other (its transcript is under
  `~/.claude/projects/` for the VideoMaking dir). The script id is
  `auto-<project>-<yyyymmdd-hhmmss>`. While it runs, a card at the top right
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
  closes and the video opens with `xdg-open`; on failure, a `notify-send` popup
  points at the log.
- `vidhook on|off|status`: the toggle, a flag file at `~/.claude/vidhook.on`.
  It takes effect at the next Stop, with no restart. `status` prints on or
  off, whether a render is running, the pending brief, and the last video and
  log.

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

## Install

```sh
ln -s "$PWD/vidhook/vidhook-hook.sh" ~/.claude/hooks/vidhook.sh
ln -s "$PWD/vidhook/vidhook" ~/.local/bin/
```

and add a Stop entry to `~/.claude/settings.json`:

```json
{ "hooks": [ { "type": "command", "command": "~/.claude/hooks/vidhook.sh" } ] }
```

It needs `jq`, `rg`, `flock`, `setsid`, `notify-send`, `xdg-open`, and `bun` for
the VideoMaking repo; the card needs what speak's popup does (see `notify/`).
The hook finds the worker next to its own real path and `bg-pending` in
`~/.claude/hooks/`.

## Caveats

- Every turn that edits files costs a headless Claude run, up to
  `VIDHOOK_BUDGET` each, while vidhook is on.
- A cancelled render leaves its partial files (script, `out/<id>/`) in
  VideoMaking.
- Files changed through Bash count, but only as far as Claude Code records
  them. It credits a Bash call with every file that changed while the call
  ran, so another session editing the same checkout at that moment can be
  credited to this turn and start a video for it. Bash edits that Claude Code
  doesn't record aren't seen, and a turn with only those makes no video. A file
  created and deleted by two different transcripts (the main one and a
  subagent) still counts.
- The generated `stories/scripts/auto-*.json` scripts and `out/auto-*/`
  folders pile up in VideoMaking, and the briefs and logs in
  `~/.cache/vidhook/`. Nothing cleans them up.
- Briefs that pile up while a render runs are dropped except the latest.
