# Frame grammar: an app explained as a walkthrough of one map

One map is the artifact. The reader never sees it whole. A camera path of frames presents it in a fixed order, like an explainer video read frame by frame. A frame is a designed view onto the map: a rect (pan and zoom), the step it lights, and a title. The story takes the developer's point of view and is the same for every app.

Instances:
- `flask.svg`: a web app, one request from entry to exit.
- `aic.svg`: an editor plugin, a CLI and two AI sessions, with a loop instead of a request. Round 1 was a ring map (`src/aic_v6.py`). Round 2 is a storyboard of left-to-right cells (`src/aic_v7.py`).

GAPS.md lists what aic changed.

## The frames, in order

| # | kind | shows | why here | Flask | aic |
|-|-|-|-|-|-|
| 1 | **Run it** | the app's name; install, test, start commands; what it needs; the test folder and its result | a developer's first question is "how do I get it running"; the title gives purpose first | yes | yes |
| 2 | **Start up / Set up** | what starting (or one-time setup) does, as a road of stops, ending with the app ready (a server listening, hooks installed, the actor registered) | every later road leaves from here | 2 frames | 1 frame |
| 3 | **Its parts** *(when the parts don't all sit on the main road)* | each file in its own words: the first docstring or comment line of each module, as one real capture | "how you work on it" is "which file does what"; the code says it better than labels | not needed | yes |
| 4…k | **The main actor's journey, to the end** | the actor where they work (a browser door, an editor), then each stop their action passes: identity and gates, the part that handles it, what comes back, as cards with real captures | "who acts on it" and "what it is expected to do" are one story; finishing one journey keeps the run order concrete | sign up, write a note | watch it, write a doc, ask it, steer it |
| | the main road may be a **cycle** (a loop between actors) | draw it as a ring; walk it from where the main actor starts | a loop has no exit; its turn is the story | | yes |
| k+1 | **Data kept** | where the journeys meet: the store, or the files that are the interface | after the first journey reaches it | notes stored | files kept |
| k+2 | **Records** *(when data are files or many shapes)* | the real contents of the key records (`jq` of each file, a dataclass print) | names without fields get mixed up | in "notes stored" | yes |
| k+3 | **Answer back** | how a response leaves (page, JSON) and the teardown | closes a request journey | yes | in "steer it" |
| … | **The other actors** | each other actor from where it lives to where it joins the main road (a link holder, a script with a key, an AI worker and its hook) | each adds only what differs | share, script | worker works, hold it |
| | **At once** *(when processes run in parallel)* | one lane per process with bars, ticks and one-shot spans | the road trace implies a sequence; this frame says "simultaneous" | not needed | yes |
| | **Other modes** | a second way to use the app (a standalone command) | outside the main loop | | one file |
| | **Errors** *(if the app has an error part)* | the error part and its outputs | outside the happy path | yes | none |
| last | **Ways in** *(when entry points outnumber the cards)* | the app's own index: `--help`, the editor's keymap listing, the hook events, as real output | a journey shows ten ways in; a broad tool has fifty | not needed | yes |

How you work on the app:
- Every frame names the file that does its step: a blob is a file, so you know where to edit.
- Frame 1 shows the tests to run after a change.
- "Its parts" covers the files that never sit on a road.

## How a frame reads (the user's principles, from the aic review)

- **Enter at the figure.** The eye lands on the most figure-like, high-level element: a blob, a call, a file. Put it first (left or top) and the text after. A capture is never the first thing in a frame. Crop it to the line that matters, and strip the rest with "…".
- **Cause first.** Where something produces something, put the cause on the left and its results to its right: the watcher, then `trace.jsonl`, then the history view. Never the other way round.
- **One direction per frame.** Read left to right, with no up-and-down connectors between floating panels. If a step has two phases (hold, then continue), use two rows, each read left to right.
- **Every capture has a header.** At most 3 words, saying what it is ("worker record", "hook answer", "questions log"). File names alone are not enough, so list files as "name, role" pairs grouped by who writes them.
- **Parts are light.** A file is a small shape with its name and a role of at most 3 words, grouped by role. A wall of docstrings is heavy on the mind.
- **Repetition is fine if it connects.** A figure may reappear in several frames (the worker's pane, `compiler.py`, the hook) so that frames connect without a whole map. More frames are fine.
- **The map can be a storyboard.** When a single connected map forces some frames to read right to left (a ring does), lay out one cell per frame and let the recurring figures carry the connections (aic round 2).

## What a frame adds to the map (each tested by switching it off, Flask)

- **Highlight**: the current step's elements at full strength, the rest dimmed. Off: 23.
- **Title**: a badge with the frame's position and at most 3 words. Name the step as part of the user's story ("Sign up", "Write a doc"). Off: 23.
- **Trace**: roads already travelled are solid, later ones faint. Off: 22.

All on: 24, 24, 24. Entry-to-exit fell to 2 whenever one was off, so all three stay.

## Rules for the map behind the frames

- Each element is tagged with the step or steps that light it. Roads are cut into legs, each tagged with the step that travels it. Step ids follow the frame order, so "traced so far" is just "step ≤ current".
- Each step's content fits one frame. Keep frames near 2000–2500 map px wide, or raise label sizes, so labels are ≥ 16 px at the smallest reader's output (1372×857). Anything highlighted must be fully inside its frame (lint).
- Real captures only. Where a model or another service would answer, use the app's own test fakes, and say so in the capture script.
- Place each mark where it can't be misread. aic examples (GAPS.md):
  - a hook drawn on the road looked like it wrote the transcript;
  - a `fs_event` chip near `aic watch` made the watcher look event-driven;
  - a skill chip by the worker looked like a way to steer it.
- Prefer removing to adding.
  - Flask: code crops that only repeated a station's name went (r7, r9), along with a duplicate JSON exit (r8) and curl command lines (r11).
  - aic: misleading chips went (r6).
- Breadth costs story. A coverage rubric rewards the index frames ("Ways in", "Its parts", "Records"). Use them only when the app is too broad for the journey to carry its entry points and parts.
