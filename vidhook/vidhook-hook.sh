#!/usr/bin/env bash
# Stop hook: after a turn that edited files, have vidhook-brief write a turn
# brief and hand it to vidhook-worker, which makes a narrated explainer video
# of the turn in the VideoMaking repo. Toggled by `vidhook on|off` (the flag
# file below).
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

# The latest turn, with the final message Claude Code hands the hook; nothing
# when the turn edited no files.
here=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
brief=$("$here/vidhook-brief" --if-edits --cwd "$cwd" \
  --message-file <(jq -j '.last_assistant_message // ""' <<<"$input") "$transcript") || exit 0
[[ -n $brief ]] || exit 0

setsid -f "$here/vidhook-worker" "$brief" >>"$HOME/.cache/vidhook/worker.log" 2>&1 </dev/null
exit 0
