# aipanel

Live terminal dashboard: one tile per running Claude Code session and per running
subagent, all visible at once, redrawn every second.

- **Main sessions** show their real tmux screen (`tmux capture-pane -e`, colors kept),
  with Claude's input box and everything below it cut away.
- **Subagents** (not finished, transcript written in the last 10 min) show a CLI-like
  view rebuilt from the transcript tail: `⏺ Tool(arg)`, `⎿` first result line,
  and assistant text wrapped to the tile width.
- **Sessions started by an agent** (`claude -p`, `codex exec`, `agy -p`, a test rig, a
  background job, a private tmux server; any of the three CLIs, by any of them) are subagents of the top session that started them, in its project. They are found
  through their parent processes and the `CLAUDE_PID` / `CLAUDE_CODE_SESSION_ID` these carry.
  A session with a pane of its own on aipanel's tmux server is always a main session.
- Pre-started background processes nobody uses yet (`spare`) are not shown.
- Border color: orange = busy, gray = idle, purple = other status, red = unreadable
  session file; the selected tile has a heavy cyan border.
- Each header carries an activity tag: `[edit]`, `[read]`, `[test]`, `[run]`, `[talk]`
  (see *Activity* below).
- Tiles form an even grid: all the same size, each as close as possible to a landscape
  box (`TILE_ASPECT` = width/height 2.5 in cells). The last row may have empty cells.
- Live **Codex** and **agy** (Antigravity CLI) sessions get tiles too, tagged `codex` / `agy`
  in their header (see *Codex and agy*).

Single file, Python 3.10+, stdlib only. It only reads `~/.claude`, `~/.codex` and
`~/.gemini/antigravity-cli`; it never writes there.

## Usage

```sh
aipanel/aipanel.py                            # live dashboard (run it inside tmux to jump)
aipanel/aipanel.py --filter Working           # start with a filter
aipanel/aipanel.py --once --size 200x50       # print one frame and exit (no tty needed)
```

Flags:

| flag | meaning |
| --- | --- |
| `--claude-dir DIR` | Claude config dir (default `~/.claude`) |
| `--codex-dir DIR` | Codex home (default `~/.codex`) |
| `--agy-dir DIR` | agy dir (default `~/.gemini/antigravity-cli`) |
| `--no-codex` / `--no-agy` | don't look for Codex / agy sessions |
| `--tmux-socket PATH` | pass `-S PATH` to every tmux call (default: plain `tmux`) |
| `--once` | print a single frame to stdout and exit |
| `--size COLSxROWS` | frame size for `--once` (default: terminal size, else 200x50) |
| `--filter NAME` | start with this filter (case-insensitive; `"Working+Editing files"` ticks both; overrides the remembered ticks; works with `--once`) |
| `--state-file PATH` | remembered filter ticks (default `~/.local/state/aipanel/state.json`) |
| `--filters-file PATH` | user filters (default `~/.config/aipanel/filters.json`) |
| `--stash-file PATH` | prompt stash (default `~/.local/state/aipanel/stash.jsonl`) |
| `--stash` | open the stash view (works with `--once`) |
| `--asks-dir DIR` | side questions and answers (default `~/.local/state/aipanel/asks`) |
| `--claude-bin PATH` | the `claude` used for asks |
| `--asks` | open the asks view (works with `--once`) |
| `--files TEXT` | open the files view of the first agent whose name contains TEXT |
| `--view grid\|tree` | start in the tile grid (default) or the tree view; works with `--once` |
| `--interval SEC` | refresh period (default 1) |

## Keys

| key | action |
| --- | --- |
| arrows / `h` `j` `k` `l` | move the selection |
| Tab | zoom the highlighted tile to fill the whole tile area; Tab or Esc puts it back. While zoomed the arrows show the previous / next tile (wrapping), Enter, `p`, `a`, `m`, `S`, `f` act on the zoomed tile; if it ends or is filtered out, the grid returns. No effect in the tree view |
| Enter | `tmux switch-client -t <pane>` to the tile's pane (a subagent jumps to its parent session); the dashboard keeps running |
| `m` | files the highlighted agent touched (see *Files view*) |
| `p` | write a prompt for the highlighted agent's session in your editor (see *Prompting*) |
| `S` | the prompt stash (see *Prompting*) |
| `a` | ask a side question about the highlighted agent's work (see *Asking*) |
| `A` | the asks and their answers (see *Asking*) |
| `f` | open the filter picker |
| `t` | toggle between the tile grid and the tree view (the selection stays on the same agent) |
| `?` | a floating panel with every key of the current view / overlay, with fuller descriptions; `?` / Esc / `q` close it (every other key is ignored while it is open) |
| `q` / Esc / Ctrl-C | quit |

In the filter picker: `↑` `↓` / `j` `k` move, Space ticks / unticks the filter under the
cursor (`[x]`), Enter applies all ticked filters together (with none ticked, the one under
the cursor alone), `c` clears the ticks, Esc / `f` / `q` close it. Each entry shows how many
agents it matches now, and the bottom line shows the ticked combination and its count.
Ticked filters combine like the fields of one filter: the same field's values are ORed,
different fields ANDed — *Working* + *Editing files* = busy agents that are editing,
*Project · A* + *Project · B* = everything in A or B. A value list is simply the OR of its
items, negated or not, so *Working* + *Idle* matches everything; *All* adds nothing.
The status bar shows the combination (`Working + Editing files`, or `Working + 2` when
long). The ticks are remembered between runs in `~/.local/state/aipanel/state.json`
(`$XDG_STATE_HOME` aware; filters that no longer exist are dropped); a combination reopens
ticked, a single filter just puts the cursor on it. The grid shows only matching tiles (so
fewer, bigger tiles). A subagent that matches is shown even if its parent session does not.

Errors (a failed jump, a broken `filters.json`) show in the bottom status bar.

Note: run outside tmux, Enter still asks the tmux server to switch a client; tmux then
picks its most recently active client.

## Tree view

`t` switches to a compact view built only from transcripts (no tmux captures): one rounded
card per project, one line per agent. The status bar shows `grid` or `tree`.

```
╭─ HarnessTools ───────────────────────────────────────────────────────────────╮
│ ● Monitoring all Claude sess…  ✎ ✓ ✉ ✉ ✎ ✉  I want to be able to monitor AL… │
│ ● └─ Build live agentgrid TU…  ✓ ✉ ▸ ▸ ✎ ✎  Build `agentgrid`: a live termi… │
╰──────────────────────────────────────────────────────────────────────────────╯
╭─ PinescriptLSP ──────────────────────────────────────────────────────────────╮
│ ○ VCX Simple strat best and …  ▸ ⌕ ✉ ▸ ▸ ✉  Give me my VCX Simple strat scr… │
│ ● VCX Simple NQ/ES seconds d…          ▸ ✉  VCX Simple chart. Look at it, i… │
│ ○ VCX research results         ✉ ▸ ✎ ✉ ✎ ✉  See the VCX research results. A… │
╰──────────────────────────────────────────────────────────────────────────────╯
                                          ✎ edit  ⌕ read  ▸ run  ✓ test  ✉ talk
```

- **Row**: status dot (`●` busy, `○` not busy) · name (session name; subagents are indented
  under their session with `├─`/`└─` and show description and model) · **trail** · the dim
  first line of the prompt that started the agent.
- **Trail**: its last 6 tool calls and comments, one glyph each, newest on the right, lined
  up across rows: `✎` edit, `⌕` read/research, `▸` run, `✓` test, `✉` comment. Each item is
  classified with the activity rules below (tool calls the rules ignore are left out).
  The colors are the same as the `[edit]`-style tags in the grid; the legend is shown under
  the cards when there is room.
- **The prompt that started it**: the agent's first real user prompt, read from the head of
  its transcript (slash commands, system reminders, local command output, task
  notifications and tool results are skipped). For a subagent: its task prompt.
- **Cards**: projects with a busy agent first, then by most recent activity. They flow into
  as many columns as fit (each card at least 70 columns inside), each card going to the
  currently shortest column. If they don't all fit, the view scrolls to keep the selected row
  visible.
- **Keys**: `↑` `↓` / `j` `k` move between rows in reading order (down each column);
  `←` `→` / `h` `l` move to the nearest row in the next column; Enter jumps like in the grid
  (a subagent jumps to its parent's pane). The selection stays on the same agent when you
  switch views.
- **Filters apply.** A subagent whose parent is filtered out stays in its project card with
  `of <session>` after its name. When a filter hides agents, a dim footer lists them by
  status (`idle · research results · 3D harness …   shell · …`), so *Working* reads as a
  working list plus an idle summary.

## Files view

`m` on the highlighted agent (grid or tree) opens every file it touched, like `git diff --stat`;
`m` / Esc / `q` go back with the selection unchanged.

```
── files ── 3 modified · 1 read ── by directory ────────────────────────────────────────────────────────────────────────
╭─ repo ───────────────────────────────────────────────────────────────────────────────────────────────────────────────╮
│ ● alpha session  ▁ ▁ ·   ✎ ✎ ✎ ✎ ⌕ ✎  Edit the app                                                                  │
╰──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────╯
╭─ ./ ──────────────────────────────────────────────────────╮ ╭─ src/ ────────────────────────────────────────────────────╮
│ ✎ README.md          ✎ ✎  +1 −1  █████▎█████▍  agent +1 −1 │ │ ✎ app.py             ✎ ✎  +2 −1  ██████████▋█████▍  agent +2 −1 │
╰───────────────────────────────────────────────────────────╯ │ + new.py               ✎  +2     ██████████▋       agent +2    │
                                                              ╰───────────────────────────────────────────────────────────╯
read · guide.md   bash edits (sed -i, >, heredocs) not tracked
```

It is drawn like the tree view: a header rule, the agent's own tree row in its project card,
then one card per directory (relative to the repo root; `~/…` outside it) packed in columns.
One line per file: `✎` edited / `+` new file (dim when deleted) · name · one `✎` per edit
call (`✎×14` past 6) · git `+n −m` · stat bar · dim `agent +a −b`. Read-only files fold into
one dim footer line (`read · hook.py · …`); `r` shows them as `⌕` cards instead. `t` switches
to a single "all files" card sorted by change. ↑↓ move down each column, ←→ to the nearest
row in the next column.


- **Files** come from the agent's whole transcript (read once, then only the appended bytes):
  modified = Edit / MultiEdit / Write / NotebookEdit (`✎ n` = number of edit calls), read =
  Read / NotebookRead. Relative paths are resolved against the agent's cwd (a subagent: its
  worktree, else its session's cwd). Grouped by directory relative to the repo root; paths
  outside it are shown with `~` or absolute.
- **git column**: `git diff --numstat HEAD` per repo — the file's uncommitted change, green
  `+` / red `−`, with a stat bar scaled to the biggest file. `new +n` = untracked (all lines
  count as added), `committed` = no uncommitted change, `ignored`, `deleted`, `binary`,
  `no git` = outside any repo. Only read-only git commands run (`rev-parse`, `diff`,
  `ls-files`, with `GIT_OPTIONAL_LOCKS=0` so git doesn't even refresh the index); results are
  reused for 3 s.
- **agent column**: the agent's own change. Main sessions: the earliest file-history backup
  (`~/.claude/file-history/<session>/…`; none = new file) against the current file.
  Subagents (no backups): the Edit / MultiEdit line changes and Write / NotebookEdit lines
  from their tool calls.
- **Keys**: `↑` `↓` / `j` `k` move, Enter shows the diff (git diff, an untracked file as a
  new-file diff, or the agent diff from its first backup) in the pager git itself uses
  (`git var GIT_PAGER`: `GIT_PAGER`, `core.pager`, `PAGER`, else `less -R`), so a configured
  `delta` is used; `LESS` defaults to `RX` (no quit-if-one-screen) and delta gets
  `DELTA_PAGER=less -R` unless you set `DELTA_PAGER`/`BAT_PAGER`. Quitting the pager returns
  to the view; `t` switches tree ↔ flat list (biggest change first); `r` shows the
  read files as a full group instead of one dim line. Deleted files are dimmed.
- Bash edits (`sed -i`, redirects, heredocs) leave no trace in the tool calls, so they are
  not listed.
- `--files TEXT` opens it for the first agent whose name contains TEXT (works with `--once`).

## Prompting

`p` on the highlighted agent (grid, tree or files view) writes a prompt for its session,
git-commit style. A subagent's prompt goes to its parent session (only main sessions have an
input box); the template mentions the subagent. It works on Claude Code, Codex and agy
sessions (see *Prompting Codex and agy* below for what differs).

1. aipanel reads what is already typed in the session's input box (from its tmux screen) and
   opens `$VISUAL` / `$EDITOR` (else `vi`) on a private temp file (`$XDG_RUNTIME_DIR`, mode 600):

   ```
   <what was typed in the session's input box>

   # ------------------------ >8 ------------------------
   # Everything below this line is ignored.
   # Save + quit = choose send/stash · Quit without saving = cancel (the session's input stays as it was)
   # Target: TeaWithGPT · 2026-12-09 good job transcript (busy → it will be queued)

   Last from Claude:
     <the last 12 lines of Claude's last message>
   Your previous prompt:
     <its first 3 lines>
   Now: ⌕ Read packages/a.ts · ctx 164k/1M
   ```

   The prompt is everything above the scissors line (markdown `#` headings are kept).
2. Quit without saving (`:q`), exit with an error (`:cq`) or a saved empty prompt → nothing
   happens (an editor that can't start is reported as an error).
   Saved → the bottom bar asks
   `── send to <session>? ── ⏎ send  s stash  e edit again  esc stash  ^C discard ──`.
   Only `^C` discards; `q` does nothing there.
3. Sending — every step is checked, and anything unexpected means **not sent — stashed: <reason>**
   (the prompt, including any text of yours that was cleared from the box, goes to the stash):
   - the session is pinned by session id + process: it must still be the same live process,
     and no other live session may share its id;
   - before every key or paste: the tmux pane must belong to the session (its process is the
     claude process or one of its parents — a `%N` pane id alone could be on another tmux
     server), not be dead, not be in copy mode, not have synchronize-panes on, and claude must
     not be stopped (Ctrl+Z) and must be the terminal's foreground process;
   - the input box must look exactly as when the editor opened;
   - it empties the box (alternating `Ctrl+U` / `Ctrl+K`, checked after each round — never
     Esc or Ctrl+C, which interrupt a busy turn), pastes with bracketed paste (control
     characters are removed from the prompt first, so it can't end the paste early), and
     presses Enter only if the box then shows exactly the prompt (or Claude's
     `[Pasted text #n +k lines]` placeholder); after Enter the box must no longer hold it;
   - every tmux call's result is checked.
   A busy session queues the prompt. If even the stash can't be written, the template file
   is kept and its path shown. The Enter jump also refuses a pane that isn't the session's.

Limits of reading the input box: the screen shows it wrapped, so wrapped lines are re-joined by
width (a real line break right after an almost full line is joined too). Pasted text Claude
shows as `[Pasted text #n …]` and images can't be read back — then sending stashes instead of
overwriting them, and so does sending a stashed prompt to a session whose box isn't empty.

### Prompting Codex and agy

Same flow and checks; what differs per CLI lives in one table, `BOX_PROFILES` (verified live
with Codex 0.179.0 and agy 1.6.1):

| | Claude Code | Codex | agy |
|---|---|---|---|
| box | rule / `❯ text` / rule | `› text`: a shaded block (rules above and below when Codex can't tell the terminal's background) | rule / `> text` / rule |
| empty box | `❯` alone | a dim hint (`Ask Codex to do anything`, rotates) | `>` alone, or a coloured hint (`Auto mode: …`) |
| read from | plain capture | coloured capture (`-e`): only the colour tells the hint from typed text | coloured capture |
| big paste shows as | `[Pasted text #n +k lines]` | `[Pasted Content N chars]` | `[Pasted text #n +k lines]` / `[Pasted text #n N chars]` |
| cleared with | `Ctrl+U` / `Ctrl+K` | `Ctrl+U` / `Ctrl+K` | `Ctrl+U` only (`Ctrl+K` approves a subagent in agy) |
| sent with | Enter | **Tab** | Enter, or `Alt+M` (see below) |

- A busy session **queues** the prompt in all three. Codex: Enter on a running turn steers
  into it, Tab queues it ("Queued follow-up inputs") and sends right away when idle, so
  aipanel always uses Tab. agy: its `queuedMessages` setting decides what Enter does on a
  running turn: `queue` (the default) holds it until the turn ends, `send-immediately`
  interrupts; `Alt+M` does the opposite. aipanel reads the setting (the session's own
  `--settings` JSON or file, else `settings.json` in the agy dir) and presses Enter or
  `Alt+M` so the prompt is queued either way. If it can't read it, a busy agy session is
  refused (the prompt goes to the stash, the template says so); an idle one gets Enter.
- Codex's composer must be the last thing above its footer: when a dialog (an approval, a
  menu) hides it, or a long prompt scrolls inside it, the box counts as not visible → stash.
- A prompt starting with `/`, `!` or `@` is typed as is, so the CLI may open its command /
  shell / file menu on it, as in Claude.

**Stash** (aipanel's own; Claude's Ctrl+S is untouched): `~/.local/state/aipanel/stash.jsonl`
(`$XDG_STATE_HOME` aware, rewritten atomically under a lock, so several aipanels can share it). Prompts go there with `s` / Esc in the bar,
when a send is aborted, or when the session has ended. `S` shows them, one card per project
(`✉ 40m  → session  first line`; dim `(ended)` when the session is gone). Enter edits one for
its session (`:q` leaves it as it was; sent → removed; `s` / Esc → updated; `^C` → unchanged);
`a` does the same for the agent you had selected (for ended sessions); `d` deletes (y/n);
`S` / Esc / `q` go back. Sessions with stashed prompts show `✉n` in their grid header and tree
row.

## Asking

`a` on the highlighted agent (grid, tree or files view) asks a side question about its work —
"draw a graph of X", "explain what you changed" — in a separate `claude -p` that starts from a
fork of the agent's session, so it knows the conversation, without touching the session itself.

1. Your editor opens with the same template as `p`: the question above the scissors line,
   context below it, including how much context the fork loads (it is billed as input), and
   one line that counts: `model: opus` (the agent's own model family; change it to e.g.
   `haiku` for a cheaper answer). `:q` or an empty question cancels; `:wq` asks right away.
2. aipanel runs, in the agent's directory (a subagent: its worktree, else its session's):

   ```
   claude -p --restricted --resume <session id> --fork-session --no-session-persistence
     --model <m> --output-format stream-json --verbose --include-partial-messages
     --permission-mode dontAsk --tools Read,Grep,Glob,Bash
     --allowedTools Read Grep Glob "Bash(git log:*)" "Bash(git diff:*)" "Bash(git show:*)"
                    "Bash(git status:*)" "Bash(git blame:*)"
     --disallowedTools Edit Write NotebookEdit MultiEdit
     --append-system-prompt "<side question from a dashboard; plain text for N columns;
                              box-drawing diagrams, no images/mermaid; don't modify files>"
     -- "<question>"
   ```

   - `--fork-session` + `--no-session-persistence`: the original transcript is not touched and
     no new transcript is written (checked: size and mtime unchanged, no new files).
   - Read-only: `--restricted` ignores your settings and hooks and confines file tools to the
     working directory; in `dontAsk` mode everything not allowed above is denied without a
     prompt (checked: a file-creating command and `git commit` were denied, the repo unchanged).
     Plain `git log/diff/show/status/blame` are allowed; `git -C <dir> …` doesn't match these
     rules and is denied, so the model falls back to reading files.
   - A Codex / agy tile has no Claude session to fork: its argv has no `--resume`,
     `--fork-session` or `-- "<question>"`; the transcript and question go on stdin (never argv,
     which has a per-argument size limit), and the child runs in the tile's cwd.
   - A subagent has no resumable session of its own: its parent session is forked and the
     system note names the subagent, its model, worktree and transcript (readable via `--add-dir`).
   - The child gets `AIPANEL_ASK=1` in its environment, so its session file never shows up as
     an agent tile.
3. Asks run in the background (several at once) and are kept in
   `~/.local/state/aipanel/asks/<id>.json` (question, target, cwd, model, status, times, cost,
   usage, answer), so answers survive restarts. When one finishes while you're elsewhere the
   status bar says `ask done: <question> — A to read`. Agents with asks show `?n`.

`A` lists the asks in cards like the tree: status (spinner running, `✓` done, `✗` error, `■`
stopped) · age · agent · question · trail of its tool calls · cost. Enter opens the answer:
streamed live, word-wrapped (headings bold, `code` coloured; fenced blocks and box drawings
are never wrapped), following the end while it runs unless you scroll up. Keys: `↑` `↓` / `j`
`k`, PgUp / PgDn, `g` / `G` top / end (G follows again), `o` the whole answer in `$PAGER`, `y`
copy (wl-copy, xclip or xsel), `x` stop a running ask, `d` delete (y/n), Esc / `q` back.

## Load: CPU, GPU, context

A bar on top of every view shows the machine: CPU sparkline of the last 8 samples and
total % (all cores), GPU sparkline, utilization and memory, the number of shown agents, their
summed context, and your weekly Claude usage (see *Bars*):

```
── CPU ▂▄▆▅▄ 38% ── GPU ▁▂▁▁▂ 20% 0.1/6 GB ── 10 agents · ctx 2.3M ── week ▰▰▰▰▰▰▱▱ 71% · fable 45% · resets 9h ───
```

Per agent, as three tiny bars between name and trail in the tree view (`cpu gpu ctx`),
with exact numbers for the selected row just above the status bar
(`── ▸ Live D1 check ── cpu 83% ── gpu 31% 1.2 GB ── ctx 12k/1M ───`), and in each grid tile's
bottom border (`└─ cpu ▰▰▱▱▱ 41% ── gpu ─ ── ctx ▰▱▱▱▱ 132k/1M ─┘`; on narrow tiles the
meters go first, then the labels, then everything). Colors (a soft ramp): green under
50 %, amber under 80 %, red from 80 %. `·` = not measurable, `─` = no GPU data.

- **CPU** of a main session = its claude process plus all descendants (MCP servers, Bash
  tool commands, …), from `/proc/<pid>/stat` utime+stime each tick, as % of one core
  (230 % = 2.3 cores; the bar is full at one core). Subagents run inside their parent's
  process, so their CPU can't be separated — except processes whose working directory is
  inside the subagent's worktree (`worktreePath` in its meta), which count for the
  subagent and not the parent.
  A session started by an agent has its own process tree and its own numbers.
- **GPU** from `nvidia-smi` in a background thread every 2 s (3 s timeout; the UI never
  waits for it). Per-process GPU use (`--query-compute-apps`, `pmon`) is attributed through
  the same process tree. Without `nvidia-smi` the GPU shows `─`. Claude itself uses no GPU,
  so agents usually show an empty GPU bar.
- **Context** = the last assistant message's `usage`: input + cache read + cache creation
  tokens, from the transcript tail. The window size comes from the statusline HUD cache
  (`~/.claude/hud/cache/stdin.<session>.json`, `context_window_size`) when present, else
  from `CONTEXT_WINDOW` in `aipanel.py` (1M by default, 200k for Haiku).

## Bars

The top and bottom bars are open rules in the card-border grey, no background, with
segments separated by `──`:

```
── CPU ▂▄▆▅▄ 38% ── GPU ▁▂▁▁▂ 20% 0.1/6 GB ── 10 agents · ctx 2.3M ── week ▰▰▰▰▰▰▱▱ 71% · fable 45% · resets 9h ───
── tree ── Working ── 4 main · 2 sub ── ⏎ jump  p prompt  a ask  f filter  t grid  m files  …  ? keys ──── 16:30:05
```

- Bottom: the view (bold), the active filter (orange), the counts, then the keys (letters in
  cyan). Messages replace the clock at the right end: errors in red, information in green.
  When narrow the clock goes first, then key hints from the right; a dim `…` before the
  always-last `? keys` shows that some hints are hidden (`?` lists them all).
- Top: when narrow it drops, in order, the usage bucket list, the reset time, the GPU memory,
  the sparklines, then whole segments from the right.
- **Weekly usage** is only read from files (no API calls, no credentials), at most every
  10 s:
  1. `~/.claude/plugins/oh-my-claudecode/.usage-cache-anthropic.json`, written by the
     statusline plugin: `weeklyPercent`, `weeklyResetsAt` and the `scopedWeeklyBuckets`
     (shown as `fable 45%`).
  2. Otherwise the newest `~/.claude/hud/cache/stdin.<session>.json` that has
     `rate_limits.seven_day` (`used_percentage`, `resets_at`): Claude Code's own statusline
     input; `rate_limits.five_hour` is shown too when present (`5h 12%`).
  If the data is an error or older than 30 minutes it is shown dim with its age
  (`week 71% · 2h old`); if neither file has it, the segment is left out.

## Filters

Filters are data. The built-ins are:

| name | match |
| --- | --- |
| All | `{}` |
| Working | `{"status": "busy"}` |
| Idle | `{"status": "!busy"}`: everything not working (idle, shell, …) |
| Working · *project* | `{"status": "busy", "project": "<project>"}`, one per project with a live session |
| Project · *project* | `{"project": "<project>"}`, one per project with a live session |
| Main sessions only | `{"kind": "main"}` |
| Subagents only | `{"kind": "sub"}` |
| Editing files | `{"activity": "editing"}` |
| Researching | `{"activity": "researching"}` |
| Testing | `{"activity": "testing"}` |

Add your own in `~/.config/aipanel/filters.json` (`$XDG_CONFIG_HOME/aipanel/filters.json`),
a JSON list. It is re-read every refresh. A filter with a built-in's name replaces it.
A malformed file or entry is reported in the status bar; the built-ins keep working.

```json
[
  {"name": "Working · PinescriptLSP", "match": {"status": "busy", "project": "PinescriptLSP"}},
  {"name": "Trading repos", "match": {"project": ["PinescriptLSP", "TeaWithGPT"]}},
  {"name": "Busy executors", "match": {"kind": "sub", "status": "busy", "text": "executor"}},
  {"name": "Hands on files", "match": {"activity": ["editing", "testing"]}}
]
```

Rules: every field in `match` must match (AND); a list means any of its values (OR);
strings compare case-insensitively; a `!` prefix negates (`"!busy"` = not busy); `{}` matches everything.

| field | value |
| --- | --- |
| `kind` | `main` or `sub` |
| `status` | `busy`, `idle`, … (the session's status; a subagent is `busy` if its transcript changed in the last 30 s) |
| `project` | basename of the session's cwd (a subagent uses its parent's) |
| `activity` | `editing`, `researching`, `testing`, `running`, `talking` |
| `text` | substring of the session name, or of the subagent's description and type |
| `cli` | `claude`, `codex` or `agy` |

A new field is one entry in `MATCH_FIELDS` in `aipanel.py`.

## Activity

Read from the tail of each agent's transcript (main sessions too), using the rule table
at the top of `aipanel.py`:

- If the last transcript entry is text (an assistant reply, or a user message), the agent
  is **talking** (for an idle session: waiting for you).
- Otherwise each recent tool call gets an activity, and the agent's activity is the most
  common one among its last 4 classified calls (a tie goes to the most recent):

| activity | glyph · color | tool calls |
| --- | --- | --- |
| editing | `✎` yellow 221 | Edit, Write, NotebookEdit, MultiEdit; Bash with `sed -i`, `tee`, or a `>`/`>>` redirect to a file (also `cat > f <<EOF`) |
| researching | `⌕` blue 75 | WebSearch, WebFetch, Read, Grep, Glob, LS; Agent/Task with an explore/research/document-like `subagent_type`; Bash starting with grep, rg, find, cat, `sed -n`, ls, head, tail, wc, tree, git log/show/diff/status/grep/blame |
| testing | `✓` green 114 | Bash running pytest, unittest, `bun test`, `npm test`, yarn/pnpm test, `make check`/`make test`, go/cargo test, ctest, or a `test_*.py` |
| running | `▸` purple 141 | any other Bash |

Comments (assistant text) are `✉` light gray 252 (*talking*). The colors live in
`ACTIVITY_STYLE` next to the rules.

Bash rules are tried in the order testing, editing, researching, running, on the command
with leading `cd … &&` steps, quoted strings and heredoc bodies removed. Other tools
(TodoWrite, Skill, MCP tools, non-research Agent calls) are ignored.

## Codex and agy

Neither CLI keeps a session registry like `~/.claude/sessions/`, so aipanel scans `/proc`
each refresh for processes whose `comm` is `codex` or `agy` (a helper child with the same
name as its live parent is skipped). For each one:

- **pane**: `TMUX_PANE` from `/proc/<pid>/environ`, used only if the socket in its `TMUX`
  is the tmux server aipanel talks to (`--tmux-socket`, else `$TMUX`, else the default
  socket). A session on another server, or outside tmux, shows `(no tmux pane on this tmux server)`.
- **project**: basename of `/proc/<pid>/cwd`. CPU and GPU come from its process tree, as
  for Claude.
- **Codex**: the thread is the `~/.codex/thread-writer-locks/<thread-id>.lock` the process
  holds open (re-read every refresh, so `/new` and `/resume` are followed). Its rollout jsonl
  comes from `state_<N>.sqlite` (`threads.rollout_path`, opened read-only), else a glob under
  `sessions/`. The rollout tail feeds the same events as a Claude transcript (activity tag,
  trail, tree view): shell commands count as Bash, patches as Edit, image views as Read,
  web searches as WebSearch. Busy = a `task_started` after the last `task_complete` /
  `turn_aborted` (when the tail shows neither, busy if the file changed in the last 30 s).
  The ctx gauge is the last request's `total_tokens` over `model_context_window`. The
  first prompt is `threads.first_user_message` (else the rollout's first user message). Spawned threads (`thread_spawn_edges`, a
  few levels deep) whose rollout changed in the last 10 min are subagent tiles.
- **agy**: the conversation is the `presence/<id>.lock` it holds open (if it holds several,
  one whose summary has no parent, the most recently written). Its `conversations/<id>.db`
  (opened read-only) keeps each step as a protobuf blob (`steps.step_payload` =
  `gemini_coder.Step`). The field numbers aipanel reads (`AGY_FIELDS`, one table) come from
  the schema agy embeds in its own binary (serialized `FileDescriptorProto`s), not from
  guessing; a small stdlib wire-format reader pulls them out. The last 200 steps become the
  same events as a Claude transcript (activity tag, trail, tree view); a step is re-read only
  when its type, status or payload size changes. Decoded per `step_type`:
  - 14 user input: `user_response` -> a user prompt; the first one is the tree view's prompt
    (else the first typed prompt in `history.jsonl`).
  - 15 planner response: `modified_response`, else `response` -> assistant text (thinking
    skipped); its `model_usage` (input + cache read + cache write tokens) is the ctx fallback.
  - 132 generic = every agy tool call: name + `arguments_json` from `metadata.tool_call`,
    result text from `generic.result` (agy's `Created At` / `Command exited with code N`
    header lines cut). Tools count as Claude's: `run_command` Bash, `read_file` /
    `view_file` Read, `list_dir` LS, `find_by_name` Glob, `grep_search` Grep, `search_web`
    WebSearch, `edit_file` / `replace_file_content` Edit, `write_file` / `write_to_file`
    Write, `invoke_subagent` Agent (activity from its `TypeName`s); others keep their name
    and no activity (`manage_task`, `update_steps`, ...). Red result: step status
    CANCELED / ERROR / INTERRUPTED, an `error` on the step, or a non-zero terminal exit code.
    No result while the step is unfinished.
  - 17 error message: a red result line (e.g. "The stream was interrupted").
  - Anything else (101 system message = background task notifications, 23 checkpoint, an
    unknown type, an undecodable blob) is skipped; with nothing decodable the tile is
    screen + busy/idle as before.

  Busy if one of the last two steps is unfinished (any status but DONE 3, INVALID 4,
  CLEARED 5, CANCELED 6, ERROR 7, INTERRUPTED 12), if `conversation_summaries.db` says
  `RUNNING` or `not_fully_idle`, or if the db changed in the last 10 s. Model and ctx gauge
  come from the last `gen_metadata` row (read only when a new one appears: it holds the whole
  prompt): `planner_config.model_name`, and `context_window_metadata`'s
  `estimated_tokens_used` over `max_context_tokens` (the numbers behind agy's own `Ctx %`).
  The title is the summary's title. Subagents are the conversations whose summary row has
  this one as `parent_conversation_id` (a few levels), written in the last 10 min; their
  name is the summary's `agent_name`.
- The input box cut: Codex's `›` composer (only near the bottom of the screen; `› 1.` menu
  choices stay), agy's `>` box (it needs the box's bottom rule too, since agy draws past
  prompts under a rule as well).

Claude-only, refused on a Codex or agy tile (and its subagents) with a status-bar message:
the `m` files view (reads Claude's Edit/Write calls).
`a` asks work, still answered by a read-only `claude -p`: it can't fork a Codex / agy session, so
the transcript is sent as the prompt on stdin (`<transcript cli="codex">…</transcript>` then
`Question: …`; capped by `foreign_ask_context`), with no `--resume` / `--fork-session`. The
template says so (the transcript is billed as input), and an unreadable transcript is an error
message, no process. `p` prompts and stash sends work (see *Prompting Codex and agy*); a Codex / agy session's
stash entries are pinned to its tile id (`x:<thread>` / `g:<conversation>`). The weekly usage bar and
the HUD context window are Claude's own data and are not shown per Codex/agy tile.
Enter, Tab zoom, filters and the tree view work for every tile.

## Tests

```sh
python3 -m unittest discover -s aipanel
```
