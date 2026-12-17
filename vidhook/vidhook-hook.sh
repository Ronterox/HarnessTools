#!/usr/bin/env bash
# Stop hook: after a turn that edited files, write a turn brief and hand it to
# vidhook-worker, which makes a narrated explainer video of the turn in the
# VideoMaking repo. Toggled by `vidhook on|off` (the flag file below).
#
# It never prints and always exits 0: stdout, exit 2 and decision:block are
# the only ways a Stop hook reaches Claude's context, and this uses none.

exec >/dev/null 2>&1
input=$(cat)

[[ -e $HOME/.claude/vidhook.on ]] || exit 0
[[ -z ${CLAUDE_VIDHOOK_CHILD:-} ]] || exit 0
[[ $(jq -r '.stop_hook_active // false' <<<"$input") == true ]] && exit 0

transcript=$(jq -r '.transcript_path // empty' <<<"$input")
cwd=$(jq -r '.cwd // empty' <<<"$input")
[[ -n $cwd ]] || cwd=$PWD
[[ -r $transcript ]] || exit 0

# Background agents/shells still running: Claude runs again when they finish,
# and the Stop after that is the real one (same rule as notify.sh).
n=$("$HOME/.claude/hooks/bg-pending" "$transcript") && [[ $n =~ ^[0-9]+$ ]] && (( n > 0 )) && exit 0

# Shared jq: the successful Write/Edit/MultiEdit/NotebookEdit calls in an array
# of transcript entries, each with a truncated snippet of what it wrote, and
# the files changed by Bash calls. Claude Code records those on the tool-result
# entry, in .toolUseResult.bashEditDiff: a diff per file, plus path lists of
# changed, created and deleted files (which can name files that have no diff).
# Items come in transcript order, one per file per Bash call. A file Bash
# created and then deleted in the same transcript is scratch: it is dropped.
# A record of an unknown shape is skipped, so it cannot hide the other edits.
edits_jq='
def cut($n): if type == "string" and length > $n then .[:$n] + "\n[... \(length - $n) more chars]" else (. // "") end;
def fence: "````\n" + . + "\n````";
def pair: "replace\(if .replace_all then " (all)" else "" end):\n\(.old_string | cut(600) | fence)\nwith:\n\(.new_string | cut(600) | fence)";
def hunk: "@@ -\(.oldStart),\(.oldLines) +\(.newStart),\(.newLines) @@\n" + ((.lines // []) | join("\n"));
def bashedits($who):
  (.toolUseResult | objects | .bashEditDiff | objects) as $b
  | ($b.files // []) as $fs | ($b.createdFiles // []) as $cr | ($b.deletedFiles // []) as $de
  | ($fs + [(($b.changedFiles // []) + $cr + $de | unique)[] | select(. as $p | $fs | map(.filePath) | index($p) | not) | {filePath: .}])[]
  | (.filePath // "?") as $f
  | (.created == true or ($cr | index($f)) != null) as $c
  | (.deleted == true or ($de | index($f)) != null) as $d
  | {tool: "Bash", who: $who, file: $f, c: $c, d: $d,
     snip: ("bash" + (if $c then " (created)" elif $d then " (deleted)" else "" end)
            + (if ((.hunks // []) | length) > 0 then ":\n\([.hunks[] | hunk] | join("\n") | cut(1200) | fence)" else ": no diff recorded" end))};
def edits($who):
  [.[] | select(.type == "user") | .message.content | arrays | .[]
   | select(.type? == "tool_result" and .is_error == true) | .tool_use_id] as $errs
  | [.[] | if .type == "assistant" then
      (.message.content[]?
       | select(.type? == "tool_use" and (.name | IN("Write", "Edit", "MultiEdit", "NotebookEdit")))
       | select(.id as $i | $errs | index($i) | not)
       | {tool: .name, who: $who, file: (.input.file_path // .input.notebook_path // "?"),
          snip: (.input as $in | if .name == "Write" then "write (\($in.content | length) chars):\n\($in.content | cut(1200) | fence)"
                 elif .name == "Edit" then $in | pair
                 elif .name == "MultiEdit" then [$in.edits[]? | pair] | join("\n")
                 else "notebook cell \($in.cell_id // "new") (\($in.edit_mode // "replace")):\n\($in.new_source | cut(800) | fence)" end)})
    elif .type == "user" then (try bashedits($who) catch empty)
    else empty end] as $all
  | [$all[] | select(.c or .d)] as $ev
  | [$all[] | select(.tool != "Bash" or (.file as $f | [$ev[] | select(.file == $f)] | (.[0].c and .[-1].d) | not))
     | del(.c, .d)];
'

# The turn = the last real user prompt to the end. Read the transcript backwards
# and stop at that prompt, so a long session costs no more than its last turn.
# Tool results, task notifications, slash-command output and meta entries are
# not prompts; entries with an origin say so directly ({"kind":"human"}).
turn=$(tac "$transcript" | rg -N --no-config '^\{"parentUuid"' | jq -nc "$edits_jq"'
  def real_prompt:
    .type == "user" and (.isMeta | not) and (.isSidechain | not) and
    (if .origin then .origin.kind == "human"
     else .message.content |
       if type == "string" then test("^\\s*<(task-notification|local-command-|command-name>/clear)|^This session is being continued") | not
       else any(.[]; .type == "text" or .type == "image") and all(.[]; .type != "tool_result") end
     end);
  [label $out | inputs | if real_prompt then ., break $out else . end] as $rev
  | ($rev | last) as $p
  | {start: ($p.timestamp // ""),
     prompt: (if ($p | real_prompt) then $p.message.content | if type == "string" then . else [.[] | select(.type == "text") | .text] | join("\n") end else "" end),
     edits: ($rev | reverse | edits("main"))}')
[[ -n $turn ]] || exit 0
start=$(jq -r '.start' <<<"$turn")

tmp=$(mktemp -d) || exit 0
trap 'rm -rf "$tmp"' EXIT
jq -c '.edits' <<<"$turn" >"$tmp/main.json"

# Subagents write their own transcripts next to the session's:
# <session-id>/subagents/agent-<id>.jsonl (+ .meta.json with description and the
# parent's toolUseId), nested agents in the same folder, workflow agents under
# subagents/workflows/wf_*/. Any of them written since the prompt took part in
# this turn; only its entries from this turn count (a resumed agent's older
# edits belong to earlier turns).
subdir=${transcript%.jsonl}/subagents
if [[ -n $start && -d $subdir ]] && touch -d "$start" "$tmp/start"; then
  shopt -s globstar nullglob
  for f in "$subdir"/**/agent-*.jsonl; do
    [[ $f -nt $tmp/start ]] || continue
    who=$(jq -r '"subagent: " + (.description // .agentType // "agent")' "${f%.jsonl}.meta.json" 2>/dev/null) || who="subagent"
    [[ -n $who ]] || who="subagent"
    rg -N --no-config '^\{"parentUuid"' "$f" |
      jq -nc --arg start "$start" --arg who "$who" "$edits_jq"'[inputs | select((.timestamp // "") >= $start)] | edits($who)' \
        >"$tmp/sub-$(basename "$f" .jsonl).json"
  done
fi

edits=$(jq -sc 'add // []' "$tmp"/*.json)
[[ $(jq 'length' <<<"$edits") -gt 0 ]] || exit 0

# ---- the brief -------------------------------------------------------------
project=$(basename "$cwd")
slug=$(tr '[:upper:]' '[:lower:]' <<<"$project" | tr -cs 'a-z0-9' '-' | sed 's/^-*//; s/-*$//')
id="auto-${slug:-project}-$(date +%Y%m%d-%H%M%S)"
cache=$HOME/.cache/vidhook
mkdir -p "$cache/briefs" || exit 0
brief=$cache/briefs/$id.md
diff=$cache/briefs/$id.diff

mapfile -t files < <(jq -r '[.[].file] | unique[]' <<<"$edits")

{
  echo "# Turn brief: $project"
  echo
  echo "Project dir: $cwd"
  echo "Turn started: $start"
  jq -r '"Edits: \(length) to \([.[].file] | unique | length) files (\([.[] | select(.who != "main")] | length) by subagents)"' <<<"$edits"
  echo
  echo "## User prompt"
  echo
  jq -r '.prompt | if length > 2000 then .[:2000] + "\n[... truncated]" else . end' <<<"$turn"
  echo
  echo "## Final assistant message"
  echo
  jq -r '.last_assistant_message // "" | if length > 4000 then .[:4000] + "\n[... truncated]" else . end' <<<"$input"
  echo
  echo "## Files edited"
  echo
  jq -r 'group_by(.file)[] | "- \(.[0].file): \(length) edit(s) (\([.[].tool] | unique | join(", "))) by \([.[].who] | unique | join("; "))"' <<<"$edits"

  if top=$(git -C "$cwd" rev-parse --show-toplevel 2>/dev/null); then
    inrepo=()
    for f in "${files[@]}"; do [[ $f == "$top"/* ]] && inrepo+=("$f"); done
    if (( ${#inrepo[@]} )); then
      echo
      echo "## git ($top)"
      echo
      section() { [[ -n $2 ]] && printf '%s\n````\n%s\n````\n' "$1" "$2"; }
      section "Uncommitted changes to those files vs HEAD (git diff --stat HEAD):" \
        "$(git -C "$top" diff --stat HEAD -- "${inrepo[@]}" 2>/dev/null)"
      section "git status --short (?? = new, untracked):" \
        "$(git -C "$top" status --short -- "${inrepo[@]}" 2>/dev/null)"
      section "Commits made during the turn:" \
        "$(git -C "$top" log --since="$start" --format='%h %s' --stat -- "${inrepo[@]}" 2>/dev/null)"
      git -C "$top" diff HEAD -- "${inrepo[@]}" 2>/dev/null | head -c 200000 >"$diff"
      if [[ -s $diff ]]; then echo "Full uncommitted diff of those files: $diff"; else rm -f "$diff"; fi
    fi
  fi

  echo
  echo "## Edit snippets (in order; long strings truncated)"
  jq -r 'group_by(.file)[] | "\n### \(.[0].file)\n",
         (.[:8][] | "#### \(.tool) (\(.who))\n\(.snip)\n"),
         (if length > 8 then "[... \(length - 8) more edits to this file]\n" else empty end)' <<<"$edits"
} | head -c 80000 >"$brief"

worker=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/vidhook-worker
setsid -f "$worker" "$brief" >>"$cache/worker.log" 2>&1 </dev/null
exit 0
