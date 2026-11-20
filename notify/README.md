# notify

Desktop notification and sound when Claude Code finishes a turn or needs you,
and spoken replies for any harness.

- `notify.sh`: the Stop, StopFailure and Notification hook. It shows a
  `notify-send` popup with the session's badge icon, plays a sound from
  `~/.claude/sounds/<finished|error|attention>/`, and queues the pane for
  `tmux-notifications.sh`.
- `speak`: reads text from stdin aloud with Piper. It shows a popup (closing it
  stops the speech and says "oh."), plays a tone from `~/.claude/sounds/<category>/`,
  then speaks sentence by sentence with an `aosd_cat` caption. It skips code
  blocks and reads paths, URLs and ids the way a person would. Flags:
  `--voice MODEL.onnx`, `--title`, `--category finished|error|attention`,
  `--tempo` (speed, pitch kept), `--rate` (playback Hz, default the voice's
  own), `--filter AF` (extra ffmpeg audio filter, e.g. EQ), `--length`,
  `--noise`, `--noise-w` (Piper's scales, default the voice's own), `--id KEY`
  (speak once per key across processes), `--no-popup`, `--no-caption`,
  `--no-tone`. It needs `bun`, `piper`, `ffplay`, `yad` and
  `aosd_cat`. `speak-popup.sh` is its popup.
  - Claude Code: on Stop, `notify.sh` passes `last_assistant_message` to
    `speak` with the Kasane Teto v6 voice from
    `~/Documents/Projects/PythonProjects/tts/` instead of playing a sound.
    Set `CLAUDE_SPEAK=0` to turn it off, or `CLAUDE_SPEAK_VOICE` to use
    another model.
  - OpenCode: the `notification` plugin in `~/.dotfiles/.config/opencode/plugins/`
    passes the last reply with the amy voice, `--tempo 1.25 --rate 24000`.
  - Per-voice defaults for all of these live in `~/.config/speak/voices.json`,
    keyed by model file name. Flags and `SPEAK_*` variables override them.
- `speak-voices [VOICE.onnx] [TEXT]`: a terminal picker for a voice (Teto by
  default). Browse presets, play them, open one in the tuner (`t`) to move
  fixed-step sliders (speed, pitch, expressiveness, rhythm, brightness, de-ess,
  warmth, top cut, room, character, volume), each explained on screen, and save
  the result as the voice's default (`s`). It keeps one Piper process loaded so
  a tweak plays back in under a second, and caches renders in
  `~/.cache/speak-voices/`.
- `bg-pending TRANSCRIPT.jsonl`: prints how many background tasks the session
  launched and hasn't seen finish (agents, background shells, monitors,
  backgrounded MCP calls). `--list` prints their ids instead. If the transcript
  is missing it exits 2, and if it can't be parsed it exits 3. The header
  comment lists the transcript shapes it reads and its staleness rules.

A Stop, or an `idle_prompt` notification, stays silent while `bg-pending` is
above 0. Claude runs again when that work finishes, and the Stop after that is
the real one. Permission prompts and errors always notify. Any helper failure
notifies as before.

## Install

Both files are symlinked from `~/.claude/hooks/`, next to `session-badge.sh`
and `tmux-notifications.sh`, which `notify.sh` finds through its own path:

```sh
ln -s "$PWD/notify/notify.sh" "$PWD/notify/bg-pending" ~/.claude/hooks/
ln -s "$PWD/notify/speak" "$PWD/notify/speak-voices" ~/.local/bin/
```

`BG_PENDING_MAX_AGE` (seconds, default 10800) is the age after which a launch
no longer counts.
