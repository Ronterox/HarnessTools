# Inside Todos walkthrough

Tested the [field guide](../aiblob/web/fieldguide/index.html) against the nested test-webapp repository at `92b79ca`. The task names and legacy input file are fictional. The browser capture, API results, stored JSON, source and commit diff come from the fixture. Regenerate the four restart experiments with `node aiblob/demo/fieldguide.mjs` from the repository root.

### One question through two entrances

After a failed clear, can the server and the file disagree about Pack camera? Both paths ended at the 500 handler in server.js. The direct probe made the temporary output path unwritable as a file, sent DELETE, then read the list and the file. GET omitted Pack camera. The original file still contained it.

| Starting point | Route actually taken | Automated traversal |
| --- | --- | ---: |
| Behavior thumbnail | Undo a clear → Reload the tab → Pack camera → Temporary file write fails → Error response | 2.77 s |
| Evidence browser | Evidence → type “failed write” → first result → Error response | 2.01 s |

Times cover browser commands, scrolling, clicks and assertions after the overview opened. The author knew the implementation and used selectors. These numbers establish reachable paths. Human reading time, guessing and cold discovery remain unmeasured.

During the walkthrough the 500 evidence entry initially landed on the successful write. The final pass checked that it opened the failure directly, that “reboot” opened the empty batch, and that Back recovered the previous query or selected scenario.

### Checks against the app

- In the running browser app, Done showed only Pack camera. Clearing it offered Undo. Reloading the tab hid the offer. A separate HTTP client then restored Pack camera with a 204 response.
- The current reader loaded a synthetic old-format array. After clear, the saved object contained Charge batteries and nextId 3. Adding Print tickets returned id 3. The historical parser and current reader are both available from the old-file view.
- For the fictional feature, the sequence was clear → another request adds Print tickets → restart → undo. Baseline, reader-only and writer-only returned 409. Applying both edits returned 204, restored the original task, and preserved Print tickets. Restarting and trying undo again returned 409. Each variant passed all 30 existing tests.
- In the live editor view, applying the combined server patch and changing title trimming in the page showed Load saved list, Undo memory, Shared disk writer and Add form without a page reload. The edited copy passed all 30 original tests.
- Opened the offline guide in Chrome, reached the generated Create todo branch, opened line-numbered evidence and a commit diff, and checked the overview and legacy view at a 390-pixel viewport.

### Live change evidence

From the repository root, run `python3 aiblob/demo/fieldguide_live.py --example`. The first view compares the pinned commit with a disposable checkout, shows the changed-file count, and displays a completed before/after HTTP replay. Save another edit to see its inventory immediately. **Replay before and after** checks that exact content snapshot. The view also gives the equivalent `--verify APP` command. Use `--case list-order-shift` to open the unmentioned response change, or `--case list-order-copy` for the matched refactor.

The source inventory reads the pinned Git tree and scans the working directory independently, including ignored and untracked files. Each file has a path, mode, byte count and SHA-256 before and after. The scan skips Git metadata, does not traverse symlinks and omits empty directories. The index supplies the tracked/untracked label. The focus marks the file being reviewed. A same-file edit outside the requested URL expression appears in the complete patch. A statement about intent is an attributed claim. A file change alone cannot establish its author.

| Saved variant | Observed client result | Save close to visible frame | Verification | Pinned project's original tests |
| --- | --- | ---: | ---: | ---: |
| List order, incidental change | GET 200, Map → Lamp becomes Lamp → Map | 183 ms | 1,082 ms | 24/30 |
| List order, copy refactor | GET 200, Map → Lamp in both | 35 ms | 941 ms | 30/30 |
| Health type, incidental change | GET 200, boolean true becomes string "true" | 85 ms | 986 ms | 29/30 |
| Health type, equivalent refactor | GET 200, boolean true in both | 43 ms | 958 ms | 30/30 |
| Undo survives restart | POST 409 becomes 204. Pack camera returns alongside Print tickets. | 92 ms | 1,408 ms | 30/30 |
| Inventory only | Detected all three paths outside focus. Both runs gave identical responses for the three probes. | 164 ms | 816 ms | — |

All four shared cases included the requested URL-base extraction. Reverting just the extra response expression in a fresh copy recovered the baseline result for the two behavior changes. Both equivalent rewrites preserved the sampled response throughout. For Undo, reverting just the writer’s added field left the new loader in place and restored the 409. The on-screen evidence includes the exact patch, the reverted expression and the API responses.

The inventory-only case deleted the tracked `.gitignore` and added two untracked paths: an empty text file and a binary file. The view reported **3 changed files, 4 files before, 5 after**. A separate broken-module edit invalidated the previous result, showed Pending, then reported Unknown when replay failed.

**Timing and reproduction.** The six samples above used one foreground Chrome instance on the same machine. The pilot timestamps a completed save (or the last close in the three-file group) and the second browser animation frame after the matching snapshot reaches the DOM. All six met the sub-second target. The verification column measures the separate snapshot replays and rule reversals. It excludes browser polling and the separately executed project test suite. The interactive timing log estimates single-file save time from the file modification timestamp; initial loads, deletions and grouped saves show unknown. Run `python3 aiblob/demo/fieldguide_pilot.py --output /tmp/fieldguide-pilot.json` with Chrome and agent-browser installed to repeat the pilot. [Recorded samples and snapshot hashes](aiblob-fieldguide-live-results.json)

**Authorship and limits.** The original 30 tests came from test-webapp at the pinned revision. The shared case authors supplied the exact four patches, seed records, expected HTTP results and canonical probe. The Field Guide author implemented the separate replay, controlled rule reversals, inventory and browser pilot. All four Field Guide results also matched the canonical probe. These are author-run checks with known cases and zero human participants. The Undo probe verifies the API across fresh Node processes; it does not exercise the Undo button. Equivalent means the observed requests agreed for the supplied inputs. Other inputs, browser rendering, attribution to a specific agent and large-repository latency remain unknown. Symlinks and special files are inventoried but prevent an executable replay. Polling can combine saves and miss intermediate states.
