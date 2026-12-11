# What we learned from reviewing AI-generated apps

The review has two jobs. Find the relevant behavior from a partial memory, then understand what the code does. Measure these separately. One returning reviewer completed two exploratory runs against the Flask fixture. Repeated cases, different case mixes and timing exclusions limit comparisons.

- **Use an input that can distinguish the implementations.** Reversing one SQL sort direction left all 22 existing Flask tests green. With one note the browser captures were pixel-identical. With two notes both HTML and JSON order reversed. The spec left ordering unspecified. Record the behavior change and the gap in intent separately.
- **Choose the output the consumer actually sees.** For sharing, an owner view and a logged-out visitor view can establish what the visitor sees. For aigource blame, inspect the returned comment. For aiblob’s last self-map edit, comparing both stored JSON bodies isolated a single value, schema 5 → 6, while all 18 embedded steps compared equal.
- **A category helped when the question named it.** The reviewer chose Notes for note questions. A visitor accessing a shared note cut across those categories. Navigating from Notes to sharing and then to the visitor relationship took several guesses. The reviewer found the area view easier to navigate and described finding the right small graph as the turning point. This suggests testing retrieval by a remembered relationship as well as by a top-level noun.
- **Prompt wording influenced the result.** The reviewer reused words from the question and sometimes chose by elimination when a word was missing. Repeating a question in alternating tests also made the answer recognizable. Use different tasks with comparable difficulty and capture the search terms to see which cues actually helped.
- **Terminology belongs on the path.** The reviewer wanted to learn what identity, window or lookup means in this application. Keep the technical term. Give each search result a short explanation of its particular use, offer a hint when needed and leave the underlying source reachable. In the second run the reviewer opened five different glossary definitions on the login-attempt task. The lookup took 96.5 seconds.
- **Object plus operation is a better retrieval target to test.** Searching “share” ranked issuance first. Inspecting notes.share_token moved issuance behind reading and revocation. All three paths use the field. The reviewer opened the reading path and could not answer the issuance question. Keep the previous cue and distinguish issue, read and revoke.
- **Precise relationship cues can work quickly.** In the first run, ordering took 32.5 seconds to locate, followed by a correct answer after a 1.999-second exposure. In the second, “tie” returned only ordering and the reviewer opened it after 8.5 seconds. The earlier “same” match came from a hand-authored alias.
- **A large index supplies many genuine but potentially irrelevant candidates.** In aigource’s final snapshot, 59 of 118 blobs with functions contained “id” in stored function text, 21 contained “window”, and two contained both “window” and “pin”. These are candidate counts. Measuring precision requires a task and judgments of relevance.
- **Track the route, the answer and the supporting evidence independently.** The first run had 7/7 intended paths and 5/6 correct valid exposures. The second had 7/9 intended paths and 8/9 correct answers. Five exposures exceeded the timing tolerance. A correct answer after opening a different path can reflect prior knowledge or inference. Record guesses, explicit unknowns, elapsed time and time with the tab visible. Neither pointer position nor elapsed time measures attention.

[Original experiments and design](aiblob-two-second-review.md) · [First run](aiblob-glance/first-review-results.json) · [Second run](aiblob-glance/second-review-results.json)

## What the shared-link answer measured

The full analysis follows all 18 explanations, navigation paths, pins, searches and reference snippets, including cases where the reviewer reached the exact function and still could not determine the behavior. [Question-by-question review and next experiments](aiblob-real-map-review-01.md)

In the first three-map trial, the reviewer correctly answered that a visitor can read a note through a shared link and selected **Already knew**. They remembered the earlier trial. During 31 seconds of map exploration they pinned Note and Database and opened `api.list_notes`. The trace contains no visit to `notes.shared`. Their later clarification was that “visitor” gave them no recognizable starting point. Across all 18 questions, nine answers were correct. Four of those came from prior knowledge, two from inference and three from reported map evidence. The reviewer also encountered a blank map between questions in Firefox, so these timings include interface friction. [Annotated run](../aiblob-study-42a5d3fe-4888-4214-a30e-25fa298f7639.json)

The Flask timeline contains no occurrence of “visitor”. The application's sharing test uses “anonymous visitors” and exercises the precise relationship the graph could expose. It logs out, opens the shared URL, reads the note body, and verifies that the same link stops working after revocation. That makes **logged-out reader → opens shared link → reads note** a relationship we can verify. A search result for “visitor” could show that path with a short hint, “Can read a note while signed out if they have its shared link.” The owner who creates the link belongs on a different path. Test discoverability with an unfamiliar public feature so recall cannot supply the answer again. [Sharing route](../aiblob/demo/app/notes.py) · [Read-only and revocation test](../aiblob/demo/app/tests/test_app.py)

## Running the real-map trial

[Open the trial on the local aiblob server](http://127.0.0.1:8798/study.html). From the repository root, start it with the following command if the server is stopped.

```sh
python3 aiblob/study_server.py --port 8798 --verbose
```

Select all three maps for the Flask → aigource → aiblob sequence, or pick one map. Each has one sanity question and five source-backed questions about behavior, architecture, implementation or limitations. Questions and answer choices shuffle independently within a run. Each fresh question opens at the final step in the areas overview. Exploration has no deadline. The recorded times let us check how often discovery fits the initial ten-second target before trying shorter exposures.

Explore with the question visible, optionally pin a view, then select **Answer**. The choices only appear after exploration. You can return to the map, choose **Cannot tell**, state how you reached the answer and leave a note. **Pause** suspends timing. Reopening the trial offers saved runs. **Finish early** keeps the unfinished question. The end report shows each submitted answer, its reference symbol, the reasoning, the observed path and a link to the relevant blob.

The JSON report contains question order, choices, correctness, answer basis, visible map and answer time, wall-clock timestamps, pins, map control clicks and coordinates, sampled view changes, settled function searches and pointer rests of at least 600 ms. A pointer rest is only evidence that the pointer stayed on a target. Up to 1,500 trace events per question are retained, with a count of additional events. Time the tab spends hidden, paused or loading is excluded from the two active timers. A refreshed page resumes from the last saved step, area and blob.

The ordinary static server in `what.txt` supports browser storage and JSON download. The verbose server also checkpoints each run under `aiblob/.study-runs/<run-id>.json` on the same machine. Open a normal map directly for uninstrumented use. For analysis, compare discovery time, answer time, accuracy, answer basis and the visited path separately. Reusing the same question bank introduces recall, so use fresh questions for comparisons of map versions.

## Two predictions and the shift to editing

The reviewer correctly identified connection reuse and found the exact CSV. The first diagram stopped before disposal of the shared object. The CSV link silently changed the step being inspected. The follow-up now tests whether a developer can land a requested edit from a remembered cue. [Trace, fixes and 50/50 trial design](aiblob-edit-trial.md)

## Four working edits and the move to feature design

All four ImageBreaker patches passed execution checks. Playing the game supplied vocabulary for two tasks. The locked card took about two minutes after opening the right function. Starting gold required distinguishing a missing save from an existing balance. These observations motivated a feature trial in the developer’s own editor with a pre-edit design prediction and independent runtime checks. [Per-task traces and feature pilot](aiblob-feature-ownership.md)

The reviewer reported that the simplified branch panel still felt like reading code. Treat its line links as navigation evidence. To test visual understanding, show the same concrete inputs across two revisions and ask the reviewer to predict which outcome changes before opening an expression. [Starting-gold example and test criterion](aiblob-feature-ownership.md#what-should-be-visible-before-reading-an-expression)

## Undo feature trial

The reviewer changed their design prediction from local storage to server memory before editing. They identified understanding storage as their largest time cost, liked browsing routes on the map and switched to Neovim once the map required reading code. The submitted implementation preserved another client's addition. A stronger probe showed that a second undo could restore a superseded batch. The trial’s original error messages made those two requirements hard to distinguish. [Timing, storage diagram, behavioral checks and live map](aiblob-undo-trial-results.md)
