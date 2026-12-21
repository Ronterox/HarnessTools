#!/bin/bash
# Web-task benchmark runner: one fresh Claude session per (model, task), sequential. Mirrors the claude flags of
# the game benchmark (run_r4.sh): empty cwd, --setting-sources "", only the deskpilot MCP, built-in tools off.
#
#   tests/webtask/run_bench.sh [--models claude-haiku-5-5:low,claude-sonnet-5-5:medium] [--mcp-config FILE]
#                              [--tasks a,b,c,d,e] [--out DIR] [--timeout SEC] [--popup random|always|never]
#                              [--base-commit REV]
#   then: python3 tests/webtask/score.py DIR
#
# --base-commit REV: benchmark the deskpilot of an older commit (a baseline). Its source is a git worktree at
# ~/.cache/deskpilot/bench/base-<rev> (created once, then reused; outside the repo, so pytest never collects
# it), run with this checkout's venv and PYTHONPATH=<worktree>/deskpilot/src, from the MCP config
# ~/.cache/deskpilot/bench/base-<rev>.mcp.json. Remove it with: git worktree remove <that dir>
#
# Per session: start the site (log = DIR/<tag>/site.jsonl), then the session's own deskpilot server starts a
# sandbox display and opens Firefox on the task's start state (boot_server.py) before the model's first turn.
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
MODELS="claude-haiku-5-5:low,claude-sonnet-5-5:medium"
MCP="$REPO/deskpilot.mcp.json"; TASKS="a,b,c,d"; TIMEOUT=600; POPUP=random
OUT="$HERE/runs/$(date +%Y%m%d-%H%M%S)"
while [ $# -gt 0 ]; do case "$1" in
  --models) MODELS="$2"; shift 2;; --mcp-config) MCP="$(realpath "$2")"; shift 2;;
  --tasks) TASKS="$2"; shift 2;; --out) OUT="$2"; shift 2;;
  --timeout) TIMEOUT="$2"; shift 2;; --popup) POPUP="$2"; shift 2;;
  --base-commit) BASE="$2"; shift 2;;
  *) echo "unknown arg $1" >&2; exit 2;; esac; done
if [ -n "$BASE" ]; then
  rev="$(git -C "$REPO" rev-parse --short "$BASE^{commit}")" || exit 2
  wt="$HOME/.cache/deskpilot/bench/base-$rev"; mkdir -p "$(dirname "$wt")"
  if [ ! -e "$wt/.git" ]; then git -C "$REPO" worktree add --detach "$wt" "$rev" >&2 || exit 2; fi
  src="$wt/$(git -C "$REPO" rev-parse --show-prefix)src"
  [ -d "$src/deskpilot" ] || { echo "no deskpilot source at $src" >&2; exit 2; }
  MCP="$wt.mcp.json"
  python3 -c 'import json, sys; json.dump({"mcpServers": {"deskpilot": {"type": "stdio", "command": sys.argv[1],
    "args": ["-m", "deskpilot.server"], "env": {"PYTHONPATH": sys.argv[2]}}}}, open(sys.argv[3], "w"), indent=1)' \
    "$REPO/.venv/bin/python" "$src" "$MCP"
  echo "baseline: deskpilot at $rev from $src"
fi
mkdir -p "$OUT"; OUT="$(realpath "$OUT")"
echo "results in $OUT"

run() { # model effort task
  local model=$1 effort=$2 task=$3 tag="$1-$2-$3" site_pid
  local d="$OUT/$tag"; mkdir -p "$d/empty"; : > "$d/site.jsonl"
  local seed=$(( $(printf '%d' "'$task") * 7 )) scen=$task
  [ "$task" = e ] && scen=a  # task e (Excalidraw) uses no local site state; the site only logs and answers /_ready
  python3 "$HERE/site.py" --log "$d/site.jsonl" --scenario "$scen" --popup "$POPUP" --seed "$seed" > "$d/site.json" &
  site_pid=$!
  for _ in $(seq 50); do [ -s "$d/site.json" ] && break; sleep 0.1; done
  python3 "$HERE/prep.py" config --mcp-config "$MCP" --out "$d/mcp.json" --site-json "$d/site.json" --dir "$d" --task "$task" || { kill $site_pid; exit 1; }
  local prompt; prompt="$(python3 "$HERE/prep.py" prompt --task "$task" --site-json "$d/site.json")"
  echo "$prompt" > "$d/prompt.txt"
  local t0; t0=$(date +%s.%N)
  ( cd "$d/empty" && MCP_TIMEOUT=120000 timeout "$TIMEOUT" claude -p "$prompt" --model "$model" --effort "$effort" --setting-sources "" --strict-mcp-config \
      --mcp-config "$d/mcp.json" --tools "" \
      --disallowedTools "Bash,Read,Write,Edit,Glob,Grep,NotebookEdit,WebFetch,WebSearch,Agent,Task,Skill" \
      --permission-mode bypassPermissions --output-format stream-json --verbose > "$d/stream.jsonl" 2> "$d/err" )
  local rc=$? t1; t1=$(date +%s.%N)
  printf '{"model":"%s","effort":"%s","task":"%s","t_start":%s,"t_end":%s,"exit":%s}\n' "$model" "$effort" "$task" "$t0" "$t1" "$rc" > "$d/meta.json"
  [ "$task" = e ] && "$REPO/.venv/bin/python" "$HERE/final_ocr.py" "$d"  # end-of-session screen check for task e
  kill $site_pid 2>/dev/null
  # Leftovers of this session only (the server stops its sandbox on exit; make sure of it): its Firefox, by its unique profile dir.
  pkill -f -- "--profile $d/ff" 2>/dev/null
  echo "$tag exit $rc wall $(echo "$t1 - $t0" | bc) s"
}

IFS=',' read -ra MS <<< "$MODELS"; IFS=',' read -ra TS <<< "$TASKS"
for m in "${MS[@]}"; do
  eff="${m#*:}"; [ "$eff" = "$m" ] && eff=medium
  for t in "${TS[@]}"; do run "${m%%:*}" "$eff" "$t"; done
done
echo "ALL DONE"; python3 "$HERE/score.py" "$OUT"
