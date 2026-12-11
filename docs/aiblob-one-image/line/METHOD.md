# THE LINE: method

**Rules**
- One thick line, left to right, from START (commands; one slot per way in) to OUT (one slot per result).
- Platforms are parts, in visit order; platform length = lines of code. Sign above: nickname, why, ◆ rule, file, line count, reason for the name.
- Above the line: own code. Below: outside, grey dashed, hung from the part that hands off. Shallow row: libraries in our process. Deep row: other programs, files, machine.
- Pill: what is handed over.
- Thin track: another way through, or background work (↻). Dotted: uncommitted.
- Yellow: business rule.
- Red crack: a break on a platform (part), the line (interface) or a drop-line (outside assumption).
- Dashed “?”: unverified or inferred.

**Fact sheet to region**
§1 title; §2–3 terminals; §4 station order, side tracks; §5 signs, platform lengths; §6 below the line; §7 pills, yellow; §9 cracks (three, TRIED only); §10 name reasons; §8, §11 unused.

**Cut**
Tests, state, jump-in points, seven breaks each. Flask: hashlib, clock, CSRF. aigource: tree-sitter, `ui.c`, `nvim.c`, dump/shot/watch modes. aiblob: diffs sidecar, git, labels cache.

**Strain**
- Call-and-return is flattened into visit order (Flask db to templates).
- Side-track drop-lines pass behind the main line.
- aigource: the main rule lives on a side track; the window exit was never launched.
- aiblob: `timeline.py` drives the three stations before it; live mode re-runs main-line stations, which a separate track hides.
- Small files clamp to a minimum length.
