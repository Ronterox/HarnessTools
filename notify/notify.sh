#!/usr/bin/env bash
# Desktop notification whenever Claude Code stops or needs attention.
# Wired to Stop, StopFailure, Notification and PermissionRequest hooks in ~/.claude/settings.json.

input=$(cat)
event=$(jq -r '.hook_event_name // empty' <<<"$input")
cwd=$(jq -r '.cwd // empty' <<<"$input")
project=$(basename "${cwd:-$PWD}")
session=$(jq -r '.session_id // empty' <<<"$input")

. "${BASH_SOURCE%/*}/session-badge.sh"

# Per-session icon in the session's badge colour and shape (see session-badge.sh).
session_icon() {
  badge_load "$1" "$2"
  find "$BADGE_DIR" \( -name "*.svg" -o -name "*.ansi" \) -mtime +30 -delete 2>/dev/null

  local body
  case $BADGE_SHAPE in
    0) body='<circle cx="32" cy="32" r="30"/>' ;;
    1) body='<rect x="3" y="3" width="58" height="58" rx="12"/>' ;;
    2) body='<polygon points="32,2 58,17 58,47 32,62 6,47 6,17"/>' ;;
    3) body='<polygon points="32,1 63,32 32,63 1,32"/>' ;;
  esac

  local file="$BADGE_DIR/$1.svg"
  cat >"$file" <<SVG
<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128" viewBox="0 0 64 64">
  <g fill="#$BADGE_COLOUR">$body</g>
  <text x="32" y="34" text-anchor="middle" dominant-baseline="central"
        font-family="sans-serif" font-weight="bold" font-size="20"
        fill="#$BADGE_INK">$BADGE_INITIALS</text>
</svg>
SVG
  echo "$file"
}

# True when background agents/shells are still running (see bg-pending). Their
# completion re-invokes Claude, and the Stop after that is the real one.
# Any failure (no transcript, parse error) is false, so we notify as before.
bg_pending() {
  local n
  n=$("${BASH_SOURCE%/*}/bg-pending" "$(jq -r '.transcript_path // empty' <<<"$input")" 2>/dev/null) || return 1
  [[ $n =~ ^[0-9]+$ ]] && (( n > 0 ))
}

urgency=normal
sound=complete
case "$event" in
  Stop)
    # Skip when a Stop hook already forced continuation (avoids duplicate pings).
    [[ $(jq -r '.stop_hook_active // false' <<<"$input") == true ]] && exit 0
    bg_pending && exit 0
    title="Claude finished"
    body=$(jq -r '.last_assistant_message // empty' <<<"$input" | tr '\n' ' ' | cut -c1-200)
    [[ -z $body ]] && body="Task complete — ready for your next prompt."
    ;;
  StopFailure)
    title="Claude stopped with an error"
    body=$(jq -r '.error // .message // "The turn ended because of an error."' <<<"$input" | cut -c1-200)
    urgency=critical
    sound=dialog-warning
    ;;
  PermissionRequest)
    # Stdout could be read as a permission decision, so nothing may reach it.
    exec >/dev/null
    tool=$(jq -r '.tool_name // empty' <<<"$input")
    urgency=critical
    sound=message-new-instant
    case "$tool" in
      AskUserQuestion)
        title="Claude has a question"
        body=$(jq -r '.tool_input.questions[0].question // "" | gsub("\\s+"; " ") | .[0:200]' <<<"$input") ;;
      ExitPlanMode)
        title="Claude's plan is ready"
        body="Review the plan to continue." ;;
      *)
        title="Claude needs permission"
        # A long command that removes something is shown from the rm on.
        body=$(jq -r '
          def clip: if length > 200 then .[0:199] + "…" else . end;
          .tool_name as $tool | .tool_input
          | if $tool == "Bash" then
              (.command // "" | gsub("\\s+"; " ") | sub("^ "; "")) as $c
              | if ($c | length) > 200 then
                  ([$c | capture("(?<![^\\s;&|(`/])(?<r>rm(dir)?(?![^\\s;&|)`]).*)")][0].r) as $r
                  | if $r then "… " + $r else $c end
                else $c end
            else .file_path // .url // tojson end
          | "\($tool): \(.)" | clip' <<<"$input") ;;
    esac
    ;;
  Notification)
    type=$(jq -r '.notification_type // empty' <<<"$input")
    # permission-popup.py already covers this prompt while its marker is alive.
    if [[ $type == permission_prompt && -n $session ]]; then
      for marker in "${XDG_RUNTIME_DIR:-/tmp}/claude-permission-popups-$UID/$session".*; do
        [[ -e /proc/${marker##*.} ]] && exit 0
      done
    fi
    body=$(jq -r '.message // "Claude needs your attention."' <<<"$input")
    case "$type" in
      permission_prompt) title="Claude needs permission"; urgency=critical ;;
      idle_prompt)       bg_pending && exit 0; title="Claude is waiting for you" ;;
      *)                 title=$(jq -r '.title // "Claude needs your input"' <<<"$input") ;;
    esac
    sound=message-new-instant
    ;;
  *)
    title="Claude Code"
    body="$event"
    ;;
esac

# Queue before desktop/audio delivery so navigation does not depend on either.
if [[ -n ${TMUX:-} && -n ${TMUX_PANE:-} ]]; then
  "${BASH_SOURCE%/*}/tmux-notifications.sh" enqueue "$session" "$title" "$body" 2>/dev/null || :
fi

icon=dialog-information
[[ -n $session ]] && icon=$(session_icon "$session" "$project")

# GNOME pins critical notifications on screen until clicked and ignores -t, so
# a detached helper sends it over D-Bus, keeps its id and closes it after
# NOTIFY_LINGER seconds (default 20). Normal ones go as before.
if [[ $event == PermissionRequest ]]; then
  # Claude's pid (past any shell wrapper), so the popup goes if Claude does.
  pid=$PPID
  while [[ $(cat "/proc/$pid/comm" 2>/dev/null) == @(sh|bash|dash) ]]; do
    pid=$(awk '/^PPid:/ { print $2 }' "/proc/$pid/status")
  done
  # The helper sits next to the real script; ~/.claude/hooks only has a symlink.
  helper=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/permission-popup.py
  setsid -f "$helper" "$icon" "$title — $project" "$body" "$pid" \
    <<<"$input" >/dev/null 2>&1
elif [[ $urgency == critical ]]; then
  setsid -f python3 - "$icon" "$title — $project" "$body" "${NOTIFY_LINGER:-20}" \
    >/dev/null 2>&1 <<'PY'
import sys, time
from gi.repository import Gio, GLib
icon, summary, body, linger = sys.argv[1:5]
bus = Gio.bus_get_sync(Gio.BusType.SESSION)
def call(method, args, reply=None):
    return bus.call_sync("org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                         "org.freedesktop.Notifications", method, args, reply,
                         Gio.DBusCallFlags.NONE, -1)
nid = call("Notify", GLib.Variant("(susssasa{sv}i)", ("Claude Code", 0, icon, summary, body, [],
           {"urgency": GLib.Variant("y", 2)}, -1)), GLib.VariantType("(u)")).unpack()[0]
time.sleep(float(linger))
call("CloseNotification", GLib.Variant("(u)", (nid,)))
PY
else
  notify-send -a "Claude Code" -u "$urgency" -i "$icon" \
    "$title — $project" "$body" 2>/dev/null
fi

# Read the finished turn aloud (see speak): its tone replaces the sound below.
# CLAUDE_SPEAK=0 turns it off; CLAUDE_SPEAK_VOICE picks another Piper model.
voice=${CLAUDE_SPEAK_VOICE:-$HOME/Documents/Projects/PythonProjects/tts/en_US-kasaneteto-medium-v6.onnx}
export PATH="$HOME/.bun/bin:$HOME/.local/bin:$PATH"
if [[ $event == Stop && ${CLAUDE_SPEAK:-1} != 0 && -f $voice ]] &&
   command -v speak >/dev/null && command -v bun >/dev/null && command -v piper >/dev/null; then
  # Detached, so the hook returns at once and Claude isn't held up.
  jq -r '.last_assistant_message // empty' <<<"$input" |
    setsid -f speak --voice "$voice" --category finished "--title=Claude — $project" >/dev/null 2>&1
  exit 0
fi

# Custom sounds: drop any audio files into ~/.claude/sounds/<category>/ and one
# is picked at random. Falls back to the freedesktop system sound if empty.
case "$event" in
  Stop)        category=finished ;;
  StopFailure) category=error ;;
  *)           category=attention ;;
esac
dir="$HOME/.claude/sounds/$category"
snd=$(find "$dir" -maxdepth 1 -type f \
  \( -iname '*.mp3' -o -iname '*.ogg' -o -iname '*.oga' -o -iname '*.wav' \
     -o -iname '*.flac' -o -iname '*.m4a' -o -iname '*.opus' \) 2>/dev/null | shuf -n1)
[[ -z $snd ]] && snd="/usr/share/sounds/freedesktop/stereo/$sound.oga"

if [[ -f $snd ]]; then
  if command -v mpv >/dev/null; then
    (mpv --no-config --no-video --really-quiet --loop-file=no --loop-playlist=no --keep-open=no --length=10 "$snd" &>/dev/null &)
  elif command -v ffplay >/dev/null; then
    (ffplay -nodisp -autoexit -loglevel quiet "$snd" &>/dev/null &)
  else
    (paplay "$snd" &>/dev/null &)
  fi
fi

exit 0
