# notify

Desktop notification and sound when Claude Code finishes a turn or needs you,
and spoken replies for any harness.

- `notify.sh`: the Stop, StopFailure, Notification and PermissionRequest hook.
  It shows a desktop popup with the session's badge icon, plays a sound
  from `~/.claude/sounds/<finished|error|attention>/`, and queues the pane for
  `tmux-notifications.sh`. A PermissionRequest popup names the command and goes
  through `permission-popup.py`; the later `permission_prompt` notification is
  then skipped. The rest go through `timed-popup.py` and close after
  `NOTIFY_LINGER` seconds (default 20 for errors and prompts with no
  PermissionRequest, 30 for the others). No popup stays longer than 30 seconds.
- `timed-popup.py ICON SUMMARY BODY [SECONDS] [URGENCY]`: a notification that
  closes itself, after 30 seconds at most. GNOME would keep a critical one until
  clicked. vidhook's worker uses it too.
- `permission-popup.py`: started by `notify.sh` from the script's real folder
  (no symlink needed). It shows the popup at once, watches the transcript, and
  closes it when the call is approved or refused, when Claude exits, or after
  30 seconds.
- `speak`: reads text from stdin aloud with Piper. It shows a popup with the
  text it will say, highlighting the sentence being read, in the category's
  colour (closing it, or pressing Super+Shift+X anywhere, stops the speech and
  says "oh."; with several popups open, each press closes the oldest;
  Super+Shift+S skips to the next sentence), plays a tone from
  `~/.claude/sounds/<category>/`, then speaks sentence by sentence with a
  caption at the bottom of the monitor you're working on: the current sentence
  (up to 80% of the monitor's width and 40% of its height; a longer one is
  paged, breaking after a comma where it can) with the word being spoken
  highlighted, the previous sentence dimmed above it, and a bar filling as it
  plays. Neither voice reports when words start, so the worker estimates it:
  each word's share of the sentence's sounds (phonemes, vowels counting
  double), with every comma or full stop pinned to the matching pause found
  in the rendered audio. Against renders cut after each word that is off by
  about 0.1 s on average, half the error of counting letters. Without the
  worker it falls back to counting letters. The caption
  never takes focus, and clicks go through it. Without GTK it falls back to
  `aosd_cat`. One resident Piper (`speak-worker.py`) loads the voice
  during the tone and renders three sentences at a time, so there are no gaps
  between them; without it, each sentence falls back to its own `piper`. It skips code
  blocks and reads paths, URLs and ids the way a person would. Flags:
  `--voice MODEL.onnx`, `--title`, `--category finished|error|attention`,
  `--tempo` (speed, pitch kept), `--rate` (playback Hz, default the voice's
  own), `--filter AF` (extra ffmpeg audio filter, e.g. EQ), `--length`,
  `--noise`, `--noise-w` (Piper's scales, default the voice's own), `--id KEY`
  (speak once per key across processes), `--no-popup`, `--no-caption`,
  `--no-tone`. It needs `bun`, `piper` (piper-tts), `ffplay`,
  `aosd_cat`, and for the popup the system `python3` with GTK 3 (PyGObject),
  python-xlib (the hotkey), pycairo (the click-through caption) and `xdotool`. `speak-popup.py` is its popup;
  `SPEAK_HOTKEY` and `SPEAK_SKIP_HOTKEY` (GTK accelerator syntax, e.g.
  `<Ctrl><Alt>x`) change the keys. They are grabbed only while a popup is open.
  Popups that start at the same moment take turns placing their cards (a
  short lock in `$XDG_RUNTIME_DIR`), so they stack instead of overlapping.
  vidhook's worker reuses the popup for its render card: optional fields in
  the first JSON line, `"busy": true` (elapsed time instead of the sentence
  counter, a pulsing bar, ✕ reads "Cancel", no skip key) and `"hotkey"` (the
  close key instead of `SPEAK_HOTKEY`) and `"feed"` (a file whose last six
  lines the card shows under its text as the file grows, at a fixed height).
  The docstring lists the protocol.
  - Claude Code: on Stop, `notify.sh` passes `last_assistant_message` to
    `speak` with the Kasane Teto v6 voice from
    `~/Documents/Projects/PythonProjects/tts/` instead of playing a sound.
    Set `CLAUDE_SPEAK=0` to turn it off, or `CLAUDE_SPEAK_VOICE` to use
    another model.
  - OpenCode: the `notification` plugin in `~/.dotfiles/.config/opencode/plugins/`
    passes the last reply with the amy voice, `--tempo 1.25 --rate 24000`.
  - Per-voice defaults for all of these live in `~/.config/speak/voices.json`,
    keyed by model file name. Flags and `SPEAK_*` variables override them.
    Add a `pronunciations` object inside a voice's entry to give Piper explicit
    phonemes for a word or phrase, for example `{"Teto": "tˈɛtoʊ"}`.
    A key may include its trailing comma, for example `{"Ooh,": "ˈu,"}`,
    to keep that pause in the phonemes.
    The longest matching phrase wins, case-insensitively. Captions keep the
    written words, and the overrides apply to playback and file output.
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
