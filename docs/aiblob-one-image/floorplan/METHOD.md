# The floor plan: method

**Marks**
- Outer wall: repo root. Inner walls: real sub-folders. White floor: ours. Dashed room: made at run time.
- Bar: file or group, length = lines, ticks split a group. Sheet icon: data file. Hatched: uncommitted.
- Gold bar or segment: file holding business rules. Gold pill: one rule.
- Numbered blue line: one typical run, ENTER west, EXIT east. Blue mat: the command. Dotted blue: other ways in. Blue text: the interface.
- Grey dashed: outside; each pipe lands on the file that hands off.
- Red ✕: a tried break, on the part that fails.
- Plaque: why the names. Italic or dashed blue: not run.

**Fact sheet → region**
§1 title, §2 mats, §3 doors and visitors, §4 route, §5 bars and labels, §6 pipes, §7 blue labels and gold, §8 sheets and dashed rooms, §9 red, §10 plaque. §11 unused.

**Big app (aiblob)**
Single: timeline.py, replay.py, analyze.py, label.py, live.py, index.html, timeline.json, labels.json. Grouped: lang_* (4), areas+clusters, liveserve+livelabel, tests/ (33 files), experiments (one hatched bar plus the file the core imports).

**Cut**
Flask: requirements.txt, edit/delete/logout. aigource: docs/, scripts/, build/, most flags, most workers. aiblob: diffs.py, thumbs.py, perf.py, specificity.py, git, Node, branch-summary/, demo scripts.

**Strain**
- Flat folders (src/, aiblob root) are one room: position inside is my choice.
- Request and reply flatten into a one-way walk; callers (timeline.py, notes.py) look like mere stops.
- Segment lengths and the hatched bar come from `wc`, not the sheets.
