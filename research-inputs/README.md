# Inputs for the aiblob research room

Run paths from the HarnessTools repository root. Ideator mounts the external links read-only when it creates a room or refreshes one for another research round. Large JSONL transcripts can be streamed with Python in the sandbox. The full session UUIDs for the larger maps are in their session manifests.

| Input | What it supports |
|---|---|
| [Flask transcript](transcripts/flask/) | The 18-step notes map. |
| [aigource transcripts](transcripts/aigource/) and [session manifest](../aiblob/demo/aigource-sessions.json) | Five top-level sessions from the project and its parent, with the available per-session subagent directories. |
| [aiblob transcripts](transcripts/aiblob/) and [session manifest](../aiblob/demo/aiblob-sessions.json) | Two self-map sessions with their subagent directories. Match prompt, agent, turn and step before assigning intent. |
| [Scoped Git history](history/commits.txt) and [reader changes](history/reader-changes.patch) | Commit IDs, dates, subjects and file changes for aic, aigource and aiblob through revision `b0ac919`. The patch includes the history of `aiblob/diffs.py` and `aiblob/timeline.py`. Uncommitted study changes and observed behavior are documented in the study files. |
| [Earlier room report](previous-room/report.md) | The previous positions and debate. |
| [Raw run](../aiblob-study-42a5d3fe-4888-4214-a30e-25fa298f7639.json), [all 18 cases](../docs/aiblob-real-map-review-01.md) and [earlier trials](../docs/aiblob-glance/) | Clicks, views, search, pins, choices, timings, reviewer explanations and visual examples. The exported shared-link response includes a retrospective note. |
| [Map snapshots and diff stores](../aiblob/web/), [Flask fixture](../aiblob/demo/app/), [aigource source](../aigource/), [aic source](../aic/) | Code, recorded snapshots and stored function bodies for checking semantic claims. Use the recorded step for historical claims. |
| [Label runs](../aiblob/demo/label-runs/), [performance data](../aiblob/demo/perf/) and [optional local model](models/Qwen3.5-4B-Q4_K_M.gguf) | The earlier room’s cost estimates can be checked from the logs. The linked Qwen weights are available for optional comparison. Runtime and GPU performance require a separate measurement. |

[Follow-up research brief](../docs/aiblob-expert-research-brief.md)
