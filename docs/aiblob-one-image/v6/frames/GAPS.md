# What aic broke: gaps in the frame recipe, the harness and the rubric

aic was chosen to be unlike Flask: no web pages, a Neovim plugin plus a Python CLI, two Claude sessions (a worker in tmux and a read-only compiler), a hook, and files as the interface. Here is each assumption the Flask round baked in, how aic broke it, and what changed. Round numbers refer to `rounds/aic/` (scores in LOG.md).

## The grammar (GRAMMAR.md)

1. **"One request from entry to exit."** Flask's path is a request: browser → gates → data → answer. aic's path is a **loop**: the human steers the worker, the worker's transcript comes back through `aic watch` into the trace, and the human reads it and steers again. There is no exit, only a turn of the loop.
   - Changed: the map is a ring, drawn clockwise. The human's road runs along the top, delivery down the right, the worker's road along the bottom, and the trace back up the left.
   - The grammar now says the main road may be a cycle, and the frames walk it from where the main actor starts.

2. **"Things happen one after another."** The road trace (solid so far, faint later) assumes a sequence. In aic the worker keeps working while the human writes, compiles and asks. The watcher polls beside Neovim, and compile and ask run as separate processes.
   - Changed: a new frame kind, **"At once"**: one lane per process (Neovim, worker, `aic watch`, `aic-hook`, compile, ask), with bars, ticks and one-shot spans.
   - The trace still orders the frames. Only this frame says "simultaneous".

3. **"Entry points are few and sit on the road."** Flask's 14 routes fit as cards along the journey. aic has about 20 CLI commands, about 25 keymaps and 8 hook events. A journey shows ten of them, and r1 scored endpoints 1/3.
   - Changed: a new frame kind, **"Ways in"**: the app's own index, as real output (`aic -h`, `:nmap <leader>z`, the installed hook events).
   - Endpoints went 1 → 3 (r4).

4. **"Components are the blobs on the road."** Flask's 11 parts each sat on a road. aic has 16 Python and 17 Lua files, and most never appear on the main loop. Component reasons stayed at 2.
   - Changed: a new frame kind, **"Its parts"**: each file's own first docstring or comment line, as one real capture (`sed -n 1p`).
   - The reasons come from the code, not from the figure's labels, so names-only still holds.
   - Component reasons went 2 → 3 (r4).

5. **"Data are records you can show next to the code that uses them."** In aic the files are the interface: a dozen files under `.aic/`, written and read by different processes. A frame of file names alone led the reader to move the worker record's fields onto `state.json` (r1, false belief).
   - Changed: **"Files kept"** (names, with dashed spokes to the processes that use them) is now followed by **"Records"**: the real contents of the four key files (`jq` output).

6. **"The main actor is a visitor at a door."** In aic the main actor is the developer inside their editor, and the other actors are two AI sessions and a hook.
   - Changed: actors are placed where they live. The human sits by the Neovim side of the ring, and the worker in a tmux pane on the ring's edge.
   - The compiler is an external crystal hanging off the human's road, marked "read-only".
   - The hook is a gate on the worker's tool calls, off its road. When it sat on the road, the reader thought the hook wrote the transcript (r1).

7. **"An app has an error part."** aic has no error module; failures are messages. The Errors frame was dropped. The grammar now says "if the app has one".

8. **"One way to use it."** aic has a second, standalone mode (`aic compile FILE`, `aic fix FILE`) that needs no worker and no Neovim.
   - Changed: a **"One file"** frame, labelled "shell, no worker".
   - Readers still blend the two "compile" meanings: the doc against the worker's activity, versus rustc-style review of a file (false belief in r4, r5). The facts call this "opaque or misleading" too.

## The frame harness (`blind.py --view frames`)

- **Nothing in the frames harness assumed HTTP.** Rects, steps, roads and lint carried over unchanged.
- **Real captures need fake backends.** A model may not be called, so the figure needs a fake `claude` first on `PATH`. aic's own tests do the same. Output written by the fake (diagnostics, an answer) is labelled as fixtures in `src/capture_aic.py`.
- **Stand-in panes are unsafe for delivery.** Delivery types the header before it can check the worker's input box. Against a stand-in shell pane, that would type into a prompt, so the figure shows the real preview and the delivery chips, not a delivery.
- **Wide content forces either many frames or small text.** aic's ring needed frames of about 3,300 map px, against about 2,400 for Flask. The standard tier's 16 px rule then forces 36–38 px labels on the map, and captures come out small for Haiku. This is a property of breadth; the lint caught every case.
- **`baseline` only knew the old `full` rubric.** It now takes `--rubric`.

## The rubric (`--rubric purpose`)

- **`endpoints` was phrased for the web**: "every API endpoint or route, each with its method and path". Now:
  - the reader question says "every way into the application (its entry points: HTTP routes with method and path, command-line commands, editor commands or keymaps, hook or event handlers, ...)";
  - the grader criterion says "each entry point the fact sheet lists (...)";
  - the reader field `method_and_path` became `way_in`.
  - Keys, criteria and the 0–24 scale are unchanged.
- **`run_order` and `data_model` were already generic** ("ordered steps from entry to exit", "records or objects ... and their fields"), so they were left alone. A loop app fits "entry to exit" loosely, but the grader judged aic's run order without trouble.
- **Could this shift Flask?** Hardly, so Flask was not re-graded:
  - Flask's facts list only HTTP routes as ways in, and its grader reads the same fact sheet.
  - A Flask reader might now also list `flask --app app run` as an entry point. That is not a false belief, and the criterion still scores against the fact sheet's routes.
  - Old answer files keep `method_and_path`; the grader reads answers as free JSON.
- **What the rubric still cannot see:** the purpose rubric scores coverage against a fact sheet. For a broad tool like aic (372-line facts, about 50 entry points), "3 = exact" needs near-complete lists. That favours index frames ("Ways in", "Its parts", "Records") over the story frames the user asked for. Simplifying further than r6 kept costing coverage points.
