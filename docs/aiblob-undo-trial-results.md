# Undo trial debrief

**Finding.** The reviewer named storage discovery as the largest cost. Trying the app showed that tasks survived a browser restart, but several implementations would produce that observation. After exploration and before editing, the reviewer changed their prediction from local storage to a server-owned undo buffer. That prediction correctly identified the ownership boundary. The reviewer reported using the map for routes, then moving to Neovim when the next step was reading source. [Design worksheet](../aiblob/.study-runs/feature-ownership-01/design.md) · [Recorded report and submitted patch](../aiblob/.study-runs/feature-ownership-01/report.json)

## The picture the reviewer needed

| State | Where it lives in this implementation | What happens on restart |
|---|---|---|
| Items and next ID | 💾 Node writes `{nextId, todos}` to `data/todos.json` via a temporary file and rename | A new server reads the file. It also accepts the old array format. |
| Cleared items available to restore | 🧠 The running server stores batches in `removed` | All clients talk to the same server. Restarting it discards the batches. |
| Visible Undo offer | 🖥️ The open page holds the count in `cleared` | Reloading the tab resets the count. A different client can still call the API while the server has a batch. |

This explains why closing and reopening a browser was an inconclusive storage test. Inspecting the save/load sites distinguishes a file on the server from local storage in the browser. It also explains why the backend can restore an item while a particular tab has no Undo button. [Submitted server](../aiblob/.study-runs/feature-ownership-01/app/server.js) · [Submitted page](../aiblob/.study-runs/feature-ownership-01/app/public/index.html)

## From the prediction to the patch

The project was unfamiliar, although the reviewer had built to-do apps before. The worksheet names an alternative with a real consequence: deferring deletion in the browser would leave other clients seeing the items. The final pre-edit plan chose server memory. Git recorded a clean checkout at that checkpoint. The reflection describes trying an alternate API and considering reinsertion by ID from the browser before returning to the server-owned design. Those intermediate implementations were not captured. The final patch adds the requested endpoint, merges restored objects into the current list and sorts by the app’s monotonically assigned IDs. The other client’s new item survived the check.

| Recorded checkpoint | Wall time |
|---|---:|
| Start to saved prediction | 34 min 54 s |
| Prediction to first check | 26 min 03 s |
| First check start to final check result | 18 min 15 s |
| Final check result to submitted reflection | 6 min |

There were 12 check commands and one finish command. Persistence passed on the first check. The browser scenario first passed on check 3. The API and identity group first passed on check 12. Earlier failures oscillated between unexpected 409 and 204 responses. The checker reported the endpoint and status without identifying the preceding actions. The reviewer explicitly reported spending time working out which behavior was expected. The map-server log records two launches. It has no click or gaze history, and the timer cannot apportion reading, typing, interruptions or time spent in either tool. A faster run following the original design is the participant’s counterfactual.

## What worked and what the original checks missed

I matched the saved patch to the checkout and reran it. The original final record stands at three passing feature groups and one failing project-test group. These additional probes were run after the trial.

| Scenario | Observed result |
|---|---|
| Clear A, another client adds C, undo | A and C both survive. Merging removed items into the current list protects C. Keeping one batch is sufficient for this. |
| Clear A, then clear B, undo twice | The first undo restores B. The second returns 204 and restores A. The contract expects 409 on the second call. The stack retains an older opportunity. The original checker verified only the first restore in this sequence. |
| Offer visible, then switch filter or add locally | Switching filters keeps the offer. Adding a task dismisses it. Both passed in a real browser. |
| Offer visible, then toggle or delete another task locally | The offer stays visible after either action. The contract calls for both to dismiss it. The original browser check exercised only adding. |
| Run the project suite | 16 of 22 passed. Six UI tests stop while binding `undoBtn.onclick` because the test DOM omits the new button. Adding just that element to the fixture in a disposable copy made all 22 pass. |

The trial brief now includes both client sequences. The checker names the sequence on failed Undo requests and exercises both missed browser actions. The historical reference implementation passed the expanded checks. Run `../trial verify` from the trial app to see the current working copy’s results separately from the recorded study. [Acceptance checks](../aiblob/demo/feature/check.py)

## Live feedback and the next comparison

From the trial app run `../trial live-map` and open the printed loopback URL. The first two steps compare the baseline with the current working copy when edits are present. While the watcher is running, a change to saved text produces a map step without a browser reload. It includes new non-ignored text files and deletions. Saves within one polling interval can appear together. Opening a blob at an earlier step in this tab lets the viewer name it when a later displayed step changes or removes it. Earlier trial saves and visits cannot be reconstructed. Restarting the watcher starts a fresh comparison. Running the live map during a future timed run is recorded as a change of condition.

The map highlights source changes. Behavior comes from the checks. This distinction matters here: the server diff contained 116 added and 99 removed lines, or 19 added and two removed lines when whitespace was ignored. A large highlight can mean reindentation. A small missed event handler can leave the wrong button on screen.

For the next visual comparison, give the same route browser to both groups. Add a storage view to one group, with a click from **add item** to the request shape, validated fields, resulting record, writer and durable file. Let people follow **reload tab** and **restart server** to see which values are read back. Put nested helpers, failure exits and the exact HTML or server source one level deeper. Use fresh features and ask for a concrete persistence prediction and edit location before implementation. Measure correct ownership predictions, time to reach supporting evidence and where the reviewer chose their editor. This tests the time cost the reviewer actually reported.
