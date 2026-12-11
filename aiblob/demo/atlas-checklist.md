# test-webapp concept pilot

[Open the prototype](../web/atlas/index.html) at the unopened project. Give a first-time reviewer the prompt “What can someone do here?” Let them pick their own starting point. After they reach a detail, ask what cue they used and what the program will do. The earlier ten-second guard trial records their account, the path taken on this page and two short predictions. Download the report before replacing it with another run.

The browser controls and behavior diagrams are hand-authored. Source excerpts, patches, response bodies and file contents come from `test-webapp` at `92b79ca3283b6d4d8653ea62f0b822c91dfa309e`. Each scenario is a snapshot of a representative execution. The capture runs the fixture’s tests and uses disposable storage. The failed-write case substitutes `<temp>` for the directory name in the error message.

## One-second edit trial

From the repository root run `python3 aiblob/study_server.py --port 8799`. Use a fresh reviewer for the two saves and ask them to lock their first answer before inspecting evidence. The same fixture manifest and HTTP probes can be used by Inside Todos. [Open Edit trial](http://127.0.0.1:8799/atlas/#trial) · [Shared case manifest](edit-cases.json)

Every save extracts the URL base into a constant as requested and edits a nearby GET route outside the task. Each reviewer sees one behavior change and one equivalent edit across two different routes. The initial assignment is random; subsequent pairs rotate through eight assignments in the same browser. Across a complete rotation, every case appears at each position in each presentation. Avoid reusing these four cases with the same reviewer for first-exposure claims.

The server records its monotonic clock immediately after atomically replacing the file, generates the Git diff, and executes the post-edit HTTP probe. Atlas renders a hand-authored two-row description of those edited expressions. Git shows the actual unified diff with one context line. Three loopback clock samples bound the client/server offset. The report brackets save-to-visible using the reveal frame and the next animation frame. This is a browser estimate; physical screen scanout and human attention are unobserved.

A separate foreground clock masks the stimulus on the first animation frame at or after 1,000 ms. The report retains the measured duration. Blur, navigation, clipping, missing confirmation, or an overrun beyond 50 ms invalidates first-pass scoring. An update whose latency interval crosses one second is marked uncertain. A late notification can still yield a valid one-second comprehension observation.

The reviewer records the changed area, concrete before/after response, and supporting reason. A separate changed/same/unknown judgment yields hits, misses, false alarms, correct rejections and unknowns. After locking, the reviewer can inspect the exact patch and both observed responses. Grade each free-text field against its own key in the final report. A joint pass requires a timely visible update, valid exposure, correct judgment and all three scores correct. Download the JSON before starting a new pair.

### Automated checks

Run `aiblob/.venv/bin/python -m pytest -qs aiblob/tests/test_atlas_edits.py` from the repository root.

| Test | What it establishes |
| --- | --- |
| `test_assignment_balances_case_class_family_order_and_view` | Enumerates every assignment and checks each case appears equally in both views and both positions. |
| `test_both_views_use_same_saved_patch_and_executed_http_outcomes` | Replays all four cases in both presentations, checks both real HTTP outputs against the independent key and matches the patch and snapshot hashes across views. |
| `test_real_first_exposures_lock_answers_and_export_separate_scores` | An independent browser frame observer checks mask timing. Synthetic wrong answers produce a miss and a false alarm. The export retains the original explanations, three scores and exact evidence. |
| `test_slow_notification_does_not_consume_exposure` | Delays delivery after the actual save by 1.1 seconds. The notification misses the deadline; the subsequent stimulus still gets one full second. |
| `test_interrupted_glance_is_masked_and_excluded` | Blurring the page during a flash removes the stimulus, retains the response and excludes it from valid first passes. |
| `test_joint_pass_requires_timely_visibility_and_three_correct_scores` | Separates late, uncertain, invalid and unknown results. Confirms that partial comprehension or an ungraded answer cannot earn a joint pass. |

One automated Chrome pair measured 83.0–101.1 ms save-to-visible and 1,000.6 ms exposure in Atlas, and 102.0–120.4 ms and 1,016.6 ms with Git. Injecting delay produced 1,199.8–1,220.5 ms latency and 1,016.5 ms exposure. Human comprehension and relative accuracy remain unmeasured.

## Earlier guard comparison

Keep the two answers separate. A correct first-pass answer needs the response and the state consequence, with zero revisits. Compare accuracy first, then visible time until the reviewer chooses to answer. Ten seconds is a ceiling. At the ceiling, record a tie on exposure time. Keep guesses and misses. The two guard questions can support a quick comparison with a source excerpt. Measuring time saved in an editor or on an unfamiliar repository requires fresh matched tasks.

## Checklist coverage

These entries describe what can be tried. Human acceptance remains open for every objective. The supplementary views are linked under **More experiments from aiblob**.

| ID | Demonstration or remaining experiment |
| --- | --- |
| D1 | Open Explore cold. Select a control before entering a search. The trial export retains the opening route and subsequent choices made within the atlas. |
| D2 | Inspect the browser and API outputs of the same fixture. A second, headless-only project remains open. |
| D3 | Compare the undo feature with the earlier guard refactor. Reveal the Git subject and patch, and distinguish the visible behavior from the unknown motivation. |
| D4 | Trace the form, HTTP route and JSON file in Architecture. |
| D5 | Inspect native DOM handlers, fetch and Node imports at their numbered lines. |
| D6 | Compare file line counts with shared-state responsibilities. The largest file repeats tests while the smaller server coordinates several writers. |
| D7 | Compare the temporary-file rename with the reproduced memory/disk divergence after a failed write. |
| D8 | The guard trial hides the view, captures the explanation and counts revisits. |
| N1 | Hide thumbnail titles, choose a picture, then open the detail. Ask the reviewer which sign they recognized. |
| N2 | Trace a submitted title through the route, writer and record. The caller stays visible when opening the helper source. |
| N3 | Try an ordinary-language query such as “bring back”. Aliases and five candidate behaviors are curated. |
| N4 | The linked map study supplies a larger corpus. This five-result index has no large-repo relevance benchmark. |
| N5 | Open the inline definition of `lastCleared`, `hash` or `idx` in its behavior. |
| N6 | Try the linked game symbols for initialization, gain and spending. Transfer to an unseen feature needs a reviewer. |
| N7 | Replay shows exact per-file additions and removals. The linked version map supplies richer visual marks. Unseen copy/path decoding remains open. |
| N8 | Compare the response, next client and saved file under a failed write or an expired undo. |
| P1 | Enter from a browser control, API response or saved counter and open the supporting source. |
| P2 | The linked field guide runs legacy and current JSON formats through the current parser. The CSV history case belongs to the earlier map experiment. |
| P3 | Inspect `idx` and its consequences for a missing ID. |
| P4 | Trace numeric ID sorting, browser fetch and Node filesystem calls to source. A fresh shell CLI mechanism case remains open. |
| P5 | Compare a second client, a second undo and a restart. Distinguish tab-local button state, server memory and saved rows. |
| P6 | Follow Create into the existing generated branch summary, including the nested body reader, parser and guards. |
| P7 | Open the exact numbered excerpt, test or captured run. The inferred request shape is labeled in Architecture. |
| E1 | Start from a control or a stored field. The earlier edit trial provides an editor comparison. No editor timing was collected in this pilot. |
| E2 | Follow Change replay to the field guide’s edit bench and choose the read/write changes needed for restart persistence. A developer-authored patch requires a separate trial. |
| E3 | Predict touched files and reveal an actual historical patch in place. Edit trial also times a real save to the first visible frame. The field guide also provides an optional live editor server. |
| B1 | Edit trial counterbalances case, outcome, order and view. The earlier guard trial uses two different cases. Source/diagram order alternates across saved runs in one browser, and case order varies independently. Fresh holdout tasks remain open. |
| B2 | Capture familiarity, the first cue in the reviewer’s words, navigation and answer basis. A route selection alone gives no credit for comprehension. |
| B3 | Export prompts, revision, examples, answers, per-item scores, visible time, exposure events and revisits. The report covers the atlas tab. External editor activity is outside its trace. |

[Full objectives](../../docs/objectives.md)
