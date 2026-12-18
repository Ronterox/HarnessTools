# aipanel

Live terminal dashboard: one tile per running Claude Code session and per running
subagent, all visible at once, redrawn every second.

- **Main sessions** show their real tmux screen (`tmux capture-pane -e`, colors kept),
  with Claude's input box and everything below it cut away.
- **Subagents** (not finished, transcript written in the last 10 min) show a CLI-like
  view rebuilt from the transcript tail: `⏺ Tool(arg)`, `⎿` first result line,
  and assistant text wrapped to the tile width.
- Border color: orange = busy, gray = idle, purple = other status, red = unreadable
  session file; the selected tile has a heavy cyan border.
- Each header carries an activity tag: `[edit]`, `[read]`, `[test]`, `[run]`, `[talk]`
  (see *Activity* below).
- Tiles form an even grid: all the same size, each as close as possible to a landscape
  box (`TILE_ASPECT` = width/height 2.5 in cells). The last row may have empty cells.

Single file, Python 3.10+, stdlib only. It only reads `~/.claude`; it never writes there.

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
| `--tmux-socket PATH` | pass `-S PATH` to every tmux call (default: plain `tmux`) |
| `--once` | print a single frame to stdout and exit |
| `--size COLSxROWS` | frame size for `--once` (default: terminal size, else 200x50) |
| `--filter NAME` | start with this filter (case-insensitive; works with `--once`) |
| `--filters-file PATH` | user filters (default `~/.config/aipanel/filters.json`) |
| `--interval SEC` | refresh period (default 1) |

## Keys

| key | action |
| --- | --- |
| arrows / `h` `j` `k` `l` | move the selection |
| Enter | `tmux switch-client -t <pane>` to the tile's pane (a subagent jumps to its parent session); the dashboard keeps running |
| `f` | open the filter picker |
| `q` / Esc / Ctrl-C | quit |

In the filter picker: `↑` `↓` / `j` `k` move, Enter applies, Esc / `f` / `q` close it.
Each entry shows how many agents it matches now. The active filter's name is in the
status bar; the grid shows only matching tiles (so fewer, bigger tiles). A subagent
that matches is shown even if its parent session does not.

Errors (a failed jump, a broken `filters.json`) show in the bottom status bar.

Note: run outside tmux, Enter still asks the tmux server to switch a client; tmux then
picks its most recently active client.

## Filters

Filters are data. The built-ins are:

| name | match |
| --- | --- |
| All | `{}` |
| Working | `{"status": "busy"}` |
| Waiting | `{"status": "!busy"}`: everything not working (idle, shell, …) |
| Working · *project* | `{"status": "busy", "project": "<project>"}`, one per project with a live session |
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

A new field is one entry in `MATCH_FIELDS` in `aipanel.py`.

## Activity

Read from the tail of each agent's transcript (main sessions too), using the rule table
at the top of `aipanel.py`:

- If the last transcript entry is text (an assistant reply, or a user message), the agent
  is **talking** (for an idle session: waiting for you).
- Otherwise each recent tool call gets an activity, and the agent's activity is the most
  common one among its last 4 classified calls (a tie goes to the most recent):

| activity | tool calls |
| --- | --- |
| editing | Edit, Write, NotebookEdit, MultiEdit; Bash with `sed -i`, `tee`, or a `>`/`>>` redirect to a file (also `cat > f <<EOF`) |
| researching | WebSearch, WebFetch, Read, Grep, Glob, LS; Agent/Task with an explore/research/document-like `subagent_type`; Bash starting with grep, rg, find, cat, `sed -n`, ls, head, tail, wc, tree, git log/show/diff/status/grep/blame |
| testing | Bash running pytest, unittest, `bun test`, `npm test`, yarn/pnpm test, `make check`/`make test`, go/cargo test, ctest, or a `test_*.py` |
| running | any other Bash |

Bash rules are tried in the order testing, editing, researching, running, on the command
with leading `cd … &&` steps, quoted strings and heredoc bodies removed. Other tools
(TodoWrite, Skill, MCP tools, non-research Agent calls) are ignored.

## Tests

```sh
python3 -m unittest discover -s aipanel
```
