# 7 — Behaviour first: understanding programs through what they do

Prior-work survey: dynamic analysis, UI-to-code tracing, examples, state and data-flow views, behavioural diffs.

## 0. Method and how far to trust this

- Web research only. The session's shared web-search budget ran out after about 18 searches, so the second half of the work was done by fetching primary sources directly at URLs I already knew (papers, official docs, repositories) and reading the PDFs' text.
- Every item carries a verification tag:
  - **[V]** — I read the primary source this session (paper text, official docs, repository README) and the numbers quoted come from it.
  - **[S]** — confirmed only from a search-result abstract or snippet; treat numbers as probably right.
  - **[U]** — unverified this session; citation and claims are from memory. Check before quoting externally.
- Things I looked for and did not find are stated as "not found", which is weaker than "does not exist" given the search limit.

## 1. The short version

1. Developers already enter through behaviour. In a field study of 28 professionals, 17 of the 21 who worked on an application with a UI used the UI to comprehend the code or find a starting point; one verified his mental model by typing a value in a form and checking the database row (Roehm et al., ICSE 2012) [V].
2. Runtime views measurably help comprehension, but only when the question has a concrete anchor. Trace visualization cut time by 22% and raised correctness by 43% over 8 tasks (Cornelissen et al., TSE 2011) [V]; on the one abstract task with no starting point, the tool group did worse on both time and correctness [V].
3. Capture without question support buys nothing. Timelapse gave 14 web developers cheap record/replay and found no significant difference in task time or success; only already-skilled debuggers used it productively (Burg et al., UIST 2013) [V].
4. "Why did this output happen" asked directly on the output is the strongest result in the area: Whyline users were successful about three times as often (10/10 vs 3/10 on task 1; 4/10 vs 0/10 on task 2) and about twice as fast on real ArgoUML bugs (Ko & Myers, CHI 2009) [V]. It stayed a prototype: traces are impractical beyond a few minutes of execution [V].
5. State lifetime is a documented blind spot of trace tools. In the ExTraVis experiment both groups "often missed the explicit destruction" of the object whose life cycle the task asked about, with or without the trace view [V]. I found no tool whose purpose is to show where a value lives and what it survives. This is the clearest gap.
6. A request that covers the changed line usually does not distinguish old from new. Palikareva et al. (ICSE 2016) state it outright: even tests written to cover a patch "often exercise the same behaviour in the old and the new version" [V]. Showing a behavioural diff needs a distinguishing input, not just a replay.
7. Response diffing is dominated by noise unless you run the old version twice. Twitter's Diffy compares candidate vs primary and primary vs secondary (same code) to cancel non-determinism [V]. GitHub's Scientist says comparison is only safe for code that does not change data [V].
8. Almost every research tool here died as a prototype (Whyline, Timelapse, Theseus, Scry, Clematis, Unravel, FromJS). Survivors are by-products of something developers already do, with no setup: DevTools breakpoints, Redux DevTools, Playwright traces, Python Tutor. Replay.io, the best-funded time-travel debugger for the web, now sells "autonomous QA" instead [V].

## 2. Program comprehension through dynamic analysis

### 2.1 Cornelissen, Zaidman, van Deursen, Moonen, Koschke — "A Systematic Survey of Program Comprehension through Dynamic Analysis" (IEEE TSE 35(5), 2009) [V]
- URL: https://cms.simula.no/sites/default/files/publications/Simula.SE.477.pdf (DOI 10.1109/TSE.2009.28)
- What: screened 4,795 articles from 14 venues (July 1999 – June 2008), selected 176, characterised 114 after merging related papers, by activity, target, method and evaluation.
- Evidence: object-oriented systems were the most common target (79 of 114). Web applications were the least common target. Only 11 articles had industrial evaluations and "no more than six" involved human subjects. 12 targeted multithreaded systems.
- Notable sentence: for web applications, whose logic is split between browser and server, dynamic analysis "might still be possible, for example by monitoring the HTTP traffic between the client and the server". That is our replay prototype, proposed in 2009 and largely not followed up in the comprehension literature.
- Stated limits of dynamic analysis: it gives a partial picture (only executed scenarios) and produces more information than a person can absorb.
- Cost to automate: needs an executable system and a scenario.
- Implication: the field's own survey says web apps and human evaluation are under-served. The HTTP boundary is the recommended observation point. Coverage incompleteness must be shown, not hidden.

### 2.2 Cornelissen, Zaidman, van Deursen — "A Controlled Experiment for Program Comprehension through Trace Visualization" (IEEE TSE 37(3), 2011; earlier ICPC 2009) [V]
- URL: https://azaidman.github.io/publications/cornelissenTSE2010.pdf
- What: Eclipse vs Eclipse + ExTraVis (massive sequence view + circular bundle view of an execution trace). 34 subjects (mostly academic, six from industry), Checkstyle (57 KLOC), 8 comprehension tasks, between-subjects.
- Evidence: time 77.0 → 59.9 minutes (−22%, p = 0.002); correctness 12.5 → 17.9 points (+43%, p < 0.001).
- Per task: global-overview task (T1): no difference. Fan-in/fan-out task (T2.1): half the time. Life-cycle task (T3.1): small advantage, and both groups often missed the object's destruction, "not easily observed in Eclipse nor in ExTraVis". Error-handling task (T4.1): the tool group was "clearly outperformed" on time and correctness; the authors' explanation is that the question was abstract with "no clear starting point", so the tool "may have been a distraction".
- Fate: research prototype. Traces were pre-recorded by the experimenters; cost of producing them was explicitly out of scope.
- Cost to automate: instrumented run of a chosen scenario (Java).
- Implication: the benefit is task-dependent. A runtime view must be opened from a concrete anchor (this request, this field). Lifetime needs its own representation; a call trace does not show it.

### 2.3 Fittkau, Finke, Hasselbring, Waller — "Comparing Trace Visualizations for Program Comprehension through Controlled Experiments" (ICPC 2015) [V, abstract]
- URL: https://oceanrep.geomar.de/id/eprint/28324/1/Comparing_Trace_Visualizations_ICPC2015_preprint.pdf
- Evidence: ExplorViz (landscape/city metaphor) vs ExTraVis. Similar time on a small system; 28% less time on a larger one; correctness +39% and +61%.
- Implication: which visual form you pick matters as much as having runtime data at all. Results are replicable but form-sensitive.

### 2.4 Jinsight; De Pauw et al. — "Visualizing the Execution of Java Programs" (LNCS 2269, 2002) [U]
- IBM trace visualizer: execution pattern views, reference-pattern views for memory leaks. Used inside IBM; never a mainstream product. Lesson usually drawn: raw traces must be compressed into repeated patterns before a human can use them.

### 2.5 Feature location by execution
- **Wilde & Scully, "Software Reconnaissance: Mapping Program Features to Code"** (J. Software Maintenance 7(1), 1995) [U for citation details; technique confirmed via Dit et al.]. Run a scenario that uses the feature and one that does not; the code executed only in the first is where to look.
- **Eisenbarth, Koschke, Simon, "Locating Features in Source Code"** (IEEE TSE 29(3), 2003) [U]. Scenarios × executed routines, organised with formal concept analysis, to separate feature-specific from shared code.
- **Dit, Revelle, Gethers, Poshyvanyk, "Feature Location in Source Code: A Taxonomy and Survey"** (J. Software: Evolution and Process 25(1), 2013) [V]. URL: https://www.cs.wm.edu/~denys/pubs/JSME-FL-SurveyCRCV1.pdf. 89 articles. Dynamic feature location is "a popular choice since most features can be mapped to execution scenarios"; its limits are trace overhead, dependence on scenario quality, and the difficulty of writing a scenario that invokes only the wanted feature. A study with professionals suggested software reconnaissance "could be easily adopted". Only 22 of 58 technique papers (38%) compared against another technique and 3 of 58 (5%) used a benchmark.
- Cost to automate today: very low. Per-test or per-request coverage is a stock feature: coverage.py "dynamic contexts" record which test ran each line and store it in SQLite [V, https://coverage.readthedocs.io/en/latest/contexts.html]; V8 has precise coverage via the DevTools protocol and `NODE_V8_COVERAGE` [U].
- Implication: "code executed by request A but not by request B" is thirty-year-old, validated, and nearly free. Each recorded request is a scenario. This turns the static map into a map coloured by observed behaviour.

## 3. "Why did this happen?" tools

### 3.1 Whyline — Ko & Myers
- CHI 2004 (Alice): reported debugging time cut by nearly a factor of 8 and 40% more tasks completed [S]. https://hci.rwth-aachen.de/materials/conferences/CHI2004/1p151.pdf
- **"Debugging Reinvented: Asking and Answering Why and Why Not Questions about Program Behavior"** (ICSE 2008) [V]. https://faculty.washington.edu/ajko/papers/Ko2008JavaWhyline.pdf. Record a Java execution, then click on output and choose a "why did / why didn't" question; the answer is a causal chain of events linked to source. Mostly novice Whyline users took a median 4 minutes (range 1–12) vs 10 minutes (3–38) for 18 expert Java developers with ordinary tools (p < .05). Recording slowdown 1.7× to 15.3×; traces 4.7–284 MB for seconds of execution. Stated limit: "not practical for executions that span more than a few minutes" or that handle much data.
- **"Finding Causes of Program Output with the Java Whyline"** (CHI 2009) [V]. https://faculty.washington.edu/ajko/papers/Ko2009JavaWhylineUI.pdf. 20 master's students, two real ArgoUML bugs. Task 1: 10/10 vs 3/10 succeeded (χ² = 10.6, p < .05), twice as fast. Task 2: 4/10 vs 0/10. Whyline users stayed significantly closer to the relevant code.
- Fate: open-sourced research prototype, Java only, no product [U].
- Supporting need: in LaToza & Myers' hard-to-answer questions, "How did this runtime state occur?" is the most frequent debugging question (12 reports) [V].
- Cost to automate: full instrumented trace plus static analysis; language-specific; heavy.
- Implication: take the interaction, not the engine. Questions are asked on the output (a response field, a stored row), answers are short causal chains. Our outputs are far more structured than pixels: JSON fields, SQL rows, cookies.

### 3.2 Omniscient and time-travel debuggers
- Lewis, "Debugging Backwards in Time" (2003) and Pothier et al.'s TOD (OOPSLA 2007) [U]: record everything, query any past state. Scalability was the standing problem.
- **rr** — O'Callahan et al., "Engineering Record and Replay for Deployability" (USENIX ATC 2017) [V, abstract]. https://arxiv.org/abs/1705.05937. User-space record/replay on stock Linux and Intel hardware, low overhead for low-parallelism workloads; in daily use on Firefox and similar [S].
- **Pernosco** [V]. https://pernos.co/about/overview/. Precomputes all program states from an rr recording; offers dataflow back to a value's source, call stacks at any time, after-the-fact print expressions. Requires rr, x86-64 Linux, C/C++/Rust/Ada/V8 JS.
- **WinDbg Time Travel Debugging** [V]. https://learn.microsoft.com/en-us/windows-hardware/drivers/debuggercmds/time-travel-debugging-overview. Microsoft's own doc: "about a 10x-20x performance hit", traces of several GB for a few minutes, index about twice the trace.
- **Replay.io** [V]. https://www.replay.io/. Was a time-travel debugger for the browser; the site now leads with "Autonomous QA for teams shipping faster than ever before", with deterministic recording kept as plumbing.
- **Undo (UDB/LiveRecorder)** [U]: commercial, C/C++ on Linux.
- Fate: a niche tool for hard bugs in native code. Never a comprehension tool.
- Cost: OS- and CPU-specific or needs a forked browser; heavy.
- Implication: do not build this. The market has spoken twice (research and startup). The useful residue is the "where did this value come from" query, which at request scale needs no omniscient recorder.

### 3.3 Timelapse — Burg, Bailey, Ko, Ernst, "Interactive Record/Replay for Web Application Debugging" (UIST 2013) [V]
- URL: https://homes.cs.washington.edu/~mernst/pubs/record-replay-uist2013.pdf
- What: deterministic, near-zero-overhead record/replay inside WebKit, with a timeline and seek-to-event.
- Evidence: 14 web developers, two tasks. "Timelapse did not reduce time spent reproducing behaviors"; no statistically significant difference in performance. High performers folded replay into a hypothesis-bisection strategy; less successful participants "did not use it to a productive end".
- Fate: landed in WebKit as "web replay" in 2014 [S]; later removed [U].
- Implication: replay is an enabler, not a feature. On its own it makes repetition less tedious, not understanding easier. Pair every replay with a question it answers.

### 3.4 Theseus — Lieber, Brandt, Miller, "Addressing Misconceptions About Code with Always-On Programming Visualizations" (CHI 2014) [V for features; study numbers not re-checked]
- URLs: https://dspace.mit.edu/handle/1721.1/90445 ; https://github.com/adobe-research/theseus
- What: call counts beside every JavaScript function, updated live; never-called functions greyed; click a count to see arguments, return values and exceptions retroactively; an asynchronous call tree placing callbacks under the function that created them.
- Evidence: lab study; users "quickly adopted strategies that are unique to always-on, real-time visualizations" and used the counts to steer navigation [S]. Participant count unverified.
- Fate: Brackets extension; Brackets itself was retired [U].
- Cost: source rewriting for JS; cheap in principle.
- Implication: the cheapest runtime signal with proven value is "was this called, and how many times, during what I just did". A map node that was not hit by any recorded request should look different from one that was.

### 3.5 Python Tutor — Guo, "Ten Million Users and Ten Years Later" (UIST 2021, best paper) [V]
- URL: https://par.nsf.gov/servlets/purl/10309256 ; original: SIGCSE 2013.
- What: step-by-step stack frames and heap objects with pointers, for small programs.
- Evidence of adoption: over ten million users in 180+ countries, 200 million pieces of code visualised; 55 publications built on it. A 2026 UC San Diego release puts users at 25 million [S].
- Why it survived (author's guidelines): works with zero setup, almost no options, stateless server, deliberately limited to code "that runs for not too many steps".
- Implication: the most-used program visualization ever built is a state diagram, not a call graph, and it succeeded by refusing scale. A request-scoped state diagram is the nearest equivalent for web apps.

### 3.6 Always-on values and example-based live programming
- **Projection Boxes** — Lerner (CHI 2020) [V, project page]. https://www.cs.cornell.edu/~lerner/pb. Per-line table of every variable's value across loop iterations. Study: found useful, not distracting; preferences vary widely, which motivates configurability. Participant count not on the page.
- **Omnicode** — Kang & Guo (UIST 2017) [S]: always-on scatterplot matrix of all runtime values for novices.
- **Babylonian-style Programming** — Rauch, Rein, Ramson, Lincke, Hirschfeld (‹Programming› 3(3), 2019) [V, abstract]. https://arxiv.org/abs/1902.00549. Concrete examples (arguments for a function) are annotated in the source and the editor shows resulting values inline. Evaluated by scenarios and response time, no user study. Their core observation: parameterised code is unreadable without a concrete example.
- **Wallaby.js / Quokka.js** [U]: commercial inline-value display for JS/TS, driven by tests or a scratch file. Paid products with real users; the commercial proof that inline values sell.
- **Bret Victor, "Learnable Programming"** (2012) [U]: show the data, make flow visible, make time visible. Design argument, no study.
- **Light Table, Observable, Glamorous Toolkit, Hazel** [U]: environments built around live values or moldable views. Each requires working inside the environment; none attaches to an arbitrary repository.
- **Evidence that liveness helps** — Rein, Ramson, Beckmann, Hirschfeld, "Does Task Complexity Moderate the Benefits of Liveness?" (‹Programming› 9(1), 2025) [V, abstract]. https://arxiv.org/abs/2412.06274. N = 37; live introspection tools significantly reduced debugging time; prior experiments described as "largely inconclusive".
- Cost: needs an example input per function. For a web app the recorded request supplies it for free.
- Implication: "the same concrete inputs across two revisions" is Babylonian programming applied to a diff. The reviewer's wish has a direct ancestor, and that ancestor has no controlled evidence yet, so our pilot is not behind the literature.

### 3.7 Automated debugging aids that did not help — Parnin & Orso, "Are Automated Debugging Techniques Actually Helping Programmers?" (ISSTA 2011) [V]
- URL: https://web.eecs.umich.edu/~weimerw/2018-481/readings/debugging-helping.pdf
- 34 participants, ranked list of suspicious statements. No significant overall gain; only the top performers were faster on the easy task (8:51 vs 14:28, p < .05); no help on the harder task; changing the fault's rank had no significant effect; people searched the list rather than reading it in order. Participants "wanted values, overviews, and explanations".
- Implication: a ranked list of code locations is not an explanation. Concrete values are what people ask for.

### 3.8 Slicing and why it was not adopted
- Weiser (ICSE 1981; "Programmers use slices when debugging", CACM 1982), Korel & Laski dynamic slicing (1988) [U]. Parnin & Orso's related-work section confirms the Weiser result that programmers recognise slice fragments more often than other fragments [V].
- Reasons usually given for non-adoption [U]: static slices are too large to read (often a large fraction of the program), dynamic slices need full traces, and results are a set of statements with no narrative. Thin slicing (Sridharan, Fink, Bodík, PLDI 2007) was a response to size.
- One search snippet claimed only 3 of 111 slicing-based debugging papers considered practical use [S, source not identified].
- Implication: never show "the slice". Show one path, with values, from an observed output back to a store or an input.

## 4. From UI to code

### 4.1 Research prototypes
| Work | Venue, URL | What it does | Evidence | Tag |
|---|---|---|---|---|
| FireCrystal (Oney & Myers) | VL/HCC 2009 | Firefox extension: mark an interaction, get the JS/CSS/HTML responsible, scrub a timeline | No controlled study found | [S] |
| Unravel (Hibschman & Zhang) | UIST 2015, https://dtr.northwestern.edu/projects/rec0iUQDDzXcX4p4g | DevTools extension tracking DOM changes, JS calls and libraries while you interact | 13 web developers, 5 large sites: 53% less time to first key source, 32% less to understand how to recreate a feature | [V, project page] |
| Scry (Burg, Ko, Ernst) | UIST 2015, https://homes.cs.washington.edu/~mernst/pubs/dom-tracing-uist2015.pdf | Pick an element; it snapshots each visual state; diff two states (DOM + CSS) and jump to the JS operation that caused each difference | Case studies only | [V] |
| Telescope (Hibschman & Zhang) | UIST 2016, DOI 10.1145/2984511.2984570 | Links DOM/CSS changes to the JS lines responsible, with detail controls | Not re-checked | [S] |
| Clematis (Alimadadi, Sequeira, Mesbah, Pattabiraman) | ICSE 2014, https://people.ece.ubc.ca/amesbah/resources/papers/clematis-icse14.pdf | Proxy-instrumented JS; groups execution into "episodes" (event, timeout, XHR) with causal links and three zoom levels | 16 participants: 47% less time, 61% higher accuracy | [V] |
| Sahand (Alimadadi, Mesbah, Pattabiraman) | ICSE 2016, https://people.ece.ubc.ca/amesbah/resources/papers/icse16.pdf | Same idea across client and Node server: one temporal model of a full-stack interaction | 12 participants: accuracy up by a factor of three | [V] |
| FromJS (Zeunert) | https://github.com/mattzeunert/FromJS | Click any text on the page and see where each character came from (fetch response, localStorage, literal) | None; README warns large apps take minutes to load | [V] |

- Fate: none became a product. (The brief attributes the ICSE 2014 paper to Sahand; ICSE 2014 is Clematis and Sahand is the ICSE 2016 full-stack follow-up.)
- Cost: all need a running app in an instrumented browser or behind a rewriting proxy; JavaScript only.
- Implications: (a) effect sizes for "observed interaction → responsible code" are consistently large (47–61%, 53%, 3×) though samples are small and mostly students. (b) Clematis' "episode" (trigger → code → effect on DOM) is the right unit and is the same shape as a request (request → code → response and writes). (c) Scry is the closest ancestor of "see two states, get the diff, get the code".

### 4.2 What industry already ships
- **Chrome DevTools breakpoints** [V]. https://developer.chrome.com/docs/devtools/javascript/breakpoints. Event-listener breakpoints (pause on the handler for a click), DOM-change breakpoints (pause on code that mutates a node), XHR/fetch breakpoints (pause where a request to a matching URL is sent). These are exactly "start from what you see"; they are free and under-used.
- **React DevTools** component → source, and **LocatorJS / click-to-component** [V for LocatorJS, https://www.locatorjs.com/]: Alt-click an element to open its component's source in the editor. React, Preact, Solid; Vue and Svelte experimental. Works from dev-build metadata.
- **Redux DevTools** [V for trace]. https://github.com/reduxjs/redux-devtools. Action log, state diff and time travel [U]; the `trace` option shows the call stack that dispatched each action and opens the editor at that line. Off by default because serialising stacks per action costs performance.
- **Stately Inspector / XState** [V]. https://stately.ai/docs/inspector. Live state-machine diagram and a sequence diagram of actor events. Needs state written as machines, or manual inspection events.
- **Playwright trace viewer** [V]. https://playwright.dev/docs/trace-viewer. Per action: DOM snapshots before/at/after, network with bodies, console, and the test source line. A complete evidence bundle, linked to test code, not to application code.
- **AppMap** [V for agents and remote recording; rest U]. https://appmap.io/docs/. Language agents for Ruby, Python, Java, Node.js record function calls, HTTP requests and SQL from test runs or live requests and draw sequence diagrams and dependency maps. Closest shipped product to "runtime map from tests". Its current getting-started flow puts "ask Navie AI a question" ahead of making recordings [V], so the diagrams are no longer the headline.
- **Session replay: Sentry, LogRocket, FullStory** [V for Sentry, https://docs.sentry.io/product/explore/session-replay/web/]. rrweb-style DOM reconstruction with network and console, linked to errors and to backend traces when distributed tracing is configured. Link to code is the stack trace of an error; no link for behaviour that is not an error.
- **OpenTelemetry auto-instrumentation** [V]. https://opentelemetry.io/docs/zero-code/python/. `opentelemetry-instrument python app.py` monkey-patches installed frameworks (Flask, Django and others) with no code change. Lineage: Google's Dapper (2010) [U].
- **Akita** [V]. https://blog.postman.com/postman-acquires-akita/. eBPF-based API discovery by watching traffic, no SDK; acquired by Postman, July 2023.
- **sqlcommenter / Rails Marginalia** [V]. https://google.github.io/sqlcommenter/. Appends controller, route, framework and trace id as a comment on every SQL statement. Python, Java, Node, Ruby, PHP, Go; Django, Flask, SQLAlchemy, Hibernate, Sequelize, Rails and others.
- **Django Debug Toolbar** [V]. https://django-debug-toolbar.readthedocs.io/en/latest/panels.html. Per request: SQL queries with timing, request GET/POST/cookies/session, cache calls, signals, templates and a history of past requests.
- **Storybook** [U]: a catalogue of UI states with their inputs; behaviour-first documentation, but hand-authored.
- Implication: industry links behaviour to code in three ways: stack at the moment of an event, build-time source metadata on UI elements, and trace context propagated to the database. All three are cheap. Nobody assembles them into a comprehension view for a newcomer; they are sold as debugging and monitoring.

## 5. State ownership and lifetime: every known way to make it visible

The pilot's biggest time cost has the thinnest prior work. I found no study on why developers mis-model state lifetime (tab vs request vs process vs disk) and no tool built to answer "where does this value live and what does it survive". Search budget limits apply, so read this as "not found". What exists:

1. **Evidence that it is hard.**
   - Both groups in the ExTraVis experiment missed the object's destruction in the life-cycle task [V].
   - LaToza & Myers' hard-to-answer questions include "How did this runtime state occur?" (12 reports, top debugging question), "What runtime state changed when this executed?" and "How is the allocation lifetime of this object maintained?" [V].
   - Roehm et al.: a developer checked his model by entering a value in the UI and looking in the database [V]. That is the manual version of a persistence probe.
   - Bailis et al., "Feral Concurrency Control" (SIGMOD 2015) [V, abstract; http://www.bailis.org/papers/feral-sigmod2015.pdf]: in open-source Rails applications, application-level invariants are "over 37 times more popular than transactions" and by usage up to 86.9% are safe; the rest can corrupt data under concurrent requests. Developers reason about shared persistent state as if one client existed.
2. **Framework documentation.** Flask's docs spell out the trap: the name `g` "stands for 'global', but that is referring to the data being global within a context. The data on `g` is lost after the context ends, and it is not an appropriate place to store data between requests" [V, https://flask.palletsprojects.com/en/stable/appcontext/]. The knowledge exists, in prose, one framework at a time, away from the code.
3. **Browser storage inspectors** (DevTools Application panel: cookies, localStorage, sessionStorage, IndexedDB) [U]. Shows what is in the tab. No link to the code that wrote it.
4. **State-container devtools.** Redux DevTools: every change is a named action with a state diff and, optionally, the dispatching stack [V]. Stately Inspector: current state on a diagram [V]. Works because the application funnels state through one instrumentable object. Arbitrary code does not.
5. **Request-scoped inspectors.** Django Debug Toolbar's request, session, cache and SQL panels per request, with history [V]. Closest thing to "what state did this request touch". Framework-specific, values only, no lifetime.
6. **Database-side attribution.** sqlcommenter/Marginalia tag each statement with its route and controller [V]. This is a runtime CRUD matrix (which endpoint reads or writes which table); CRUD matrices themselves come from 1980s information engineering and were hand-maintained [U].
7. **Distributed tracing.** OpenTelemetry spans for DB and cache calls inside a request trace [V for mechanism]. Shows that a store was touched, in order.
8. **Heap and ownership pictures.** Python Tutor's frames-and-heap diagrams [V]; Jinsight reference patterns; Heapviz (Aftandilian et al., SoftVis 2010); ownership object graphs (Abi-Antoun & Aldrich, OOPSLA 2009), with a small study reporting less irrelevant code explored (Ammar & Abi-Antoun, WCRE 2012) [all U]. In-process only; nothing about cookies, files or databases.
9. **Value provenance.** Whyline "why does this have this value"; Pernosco dataflow to a value's source [V]; FromJS character-level origin including "stored in localStorage" [V]. Answers "where did it come from", not "how long does it live".
10. **Static classification of storage sinks** (taint-style source/sink catalogues, as in security analysers) [U]. Can label a write as module global, closure, session, cookie, file or SQL table. Cannot see through framework proxies without a model of the framework.
11. **Black-box probing.** What reviewers did by hand and found inconclusive. No tool found that runs a designed set of probes.

**What follows for us.** The gap is a single view joining (10), (5/6/7) and (11): for each piece of state, a row with *store* (browser tab, cookie, request context, process memory, file, table), *writers* and *readers* (endpoints and functions, from tracing and SQL tagging), and *survives* (reload, second client, server restart), where the last column is measured by running discriminating probes: same request with a fresh cookie jar, after a reload, after a process restart, and where relevant against a second worker. Trying the app by hand was inconclusive because the probes were not chosen to separate hypotheses; a fixed protocol is. Framework-opaque objects need a small curated model per framework (what `g`, `session`, `request`, `current_app` are and when they die) combined with what was observed: "set in `load_user()` before this request, discarded at its end".

## 6. Architecture recovery and conformance from behaviour

- **Murphy, Notkin, Sullivan, "Software Reflexion Models: Bridging the Gap between Source and High-Level Models"** (FSE 1995; TSE 2001) [S]. https://www.cs.ubc.ca/~murphy/papers/rm/fse95.html. The developer sketches the boxes and arrows they believe in, maps source entities to boxes, and the tool marks each arrow as convergent, divergent or absent against extracted calls. Excel case study (Murphy & Notkin, IEEE Computer 30(8), 1997): about 1.2 million lines of C; first model in a day, four weeks of refinement; the engineer estimated the same familiarity would otherwise have taken up to two years [S]. Follow-on: Koschke & Simon, hierarchical reflexion models (WCRE 2003) [U].
  - Cost: a call graph (static or dynamic) plus a hand-written mapping. Cheap.
  - Implication: the success factor was that the picture started from the developer's hypothesis and showed where it was wrong. That is "predict, then reveal" at architecture scale, and it is the best-evidenced architecture technique in this list.
- **C4 model and Structurizr (Simon Brown)** [U]: four zoom levels (context, container, component, code), diagrams as code. Widely used in practice; no controlled evidence known to me. C4's "container" level is where state stores appear as boxes, which is the level our state ledger sits at.
- **Architecture decision records** (Nygard, 2011) [U]: short text files for why. Adopted widely; they are prose and are not linked to behaviour.
- **DSM / Lattix** (Sangal, Jordan, Sinha, Jackson, OOPSLA 2005) [U]: dependency matrices with design rules. Niche adoption among architects.
- **ArchUnit-style executable rules** [U]: architecture constraints as unit tests. Adopted on the JVM; conformance only, no explanation.
- **Behavioural code analysis — Tornhill, "Your Code as a Crime Scene"; CodeScene.** "Behaviour" here means developer behaviour mined from version control (hotspots, change coupling, knowledge maps), not runtime. Tornhill & Borg, "Code Red" (TechDebt 2022) [V, https://arxiv.org/abs/2203.04374]: 39 proprietary codebases; low-quality code had 15 times more defects and issues took 124% longer to resolve. Needs history, which a project an agent wrote yesterday does not have.
- **Which views developers actually use.** Baltes & Diehl, "Sketches and Diagrams in Practice" (FSE 2014) [V, https://arxiv.org/abs/1706.09172]: 394 respondents; most diagrams are informal, more than half on paper or whiteboard, made to design, explain and understand, and tied to methods, classes or packages rather than lower-level code. Petre, "UML in Practice" (ICSE 2013): 35 of 50 interviewed practitioners did not use UML at all [U]. Cherubini et al., "Let's Go to the Whiteboard" (CHI 2007) [U].
- Implication: developers use small, informal, purpose-made, short-lived diagrams. That matches the pilot's two-second diagram and argues against one persistent whole-system map as the main product.

## 7. Showing a behaviour difference with a witness input

**The problem, in the literature's words.** Palikareva, Kuchta, Cadar, "Shadow of a Doubt: Testing for Divergences Between Software Versions" (ICSE 2016) [V, https://srg.doc.ic.ac.uk/files/papers/shadow-icse-16.pdf]: even when tests are written to cover a patch, "they often exercise the same behaviour in the old and the new version of the code." Their tool runs old and new together under symbolic execution and emits an input wherever the two take different branches. The pilot's reversed sort with green tests is this case. Tao et al. (FSE 2012) list "How does this change alter the program's dynamic behavior?" among the information needs for understanding a change [V].

**Ways to obtain a witness.**
| Technique | Source | How the witness arises | Cost | Tag |
|---|---|---|---|---|
| Replay recorded traffic against both versions | Diffy; GoReplay, mitmproxy, VCR-style cassettes | Whatever was recorded | Needs both versions running and resettable state | [V] Diffy; rest [U] |
| In-process dual run | GitHub Scientist, https://github.com/github/scientist | Old and new code path on each real call; mismatches published | Read-only code only; blocks run sequentially in random order | [V] |
| Differential unit-test generation | BERT (Orso & Xie 2008; Jin, Orso, Xie, ICST 2010), DiffGen (Taneja & Xie, ASE 2008), EvoSuiteR (Shamshiri et al., 2013) | Generate many inputs for changed code, keep those whose outputs differ | Language-specific test generators (Java) | [U] |
| Symbolic divergence | Shadow symbolic execution; differential symbolic execution (Person et al., FSE 2008) | Solve for an input that takes a different branch | Heavy, C/Java, small programs | [V]/[U] |
| Property-based testing with shrinking | QuickCheck (Claessen & Hughes, ICFP 2000), Hypothesis | Random inputs, then reduce to a minimal counterexample | Needs an input generator; old version serves as the oracle | [U] |
| Input minimisation | Delta debugging (Zeller & Hildebrandt, TSE 2002) | Shrink a differing input to the smallest that still differs | Repeated runs only | [U] |
| Mutation testing at review | Petrović, Ivanković, Fraser, Just, ICSE 2021, https://arxiv.org/abs/2103.07189 | Not a witness: reports that no test would notice a change on this line | Test suite must exist and be fast | [V, abstract] |

- Mutation testing is the mirror image of our finding. At Google, surviving mutants are shown on changed lines during review; across almost 15 million mutants, developers shown them wrote more tests, and mutants were coupled with real faults [V, abstract]. "Tests are green" and "tests would notice" are different facts and the second can be computed.

**Ways to present the difference.**
- **Diffy** [V, https://github.com/twitter-archive/diffy; archived July 2020, fork Opendiffy]. Sends each request to candidate, primary and secondary (primary and secondary run identical old code). A field that differs between primary and secondary as often as between primary and candidate is noise and is suppressed. Field-level differences are aggregated per endpoint.
- **Snapshot, approval and golden-master tests** [V for Jest, https://jestjs.io/docs/snapshot-testing]. Stored output, textual diff on change, accept or reject. Jest's own docs warn against the failure mode, "regenerating snapshots when test suites fail instead of examining the root causes", and require pinning dates and ids. Feathers' characterization tests (2004) are the same idea for legacy code [U].
- **Example tables** — FIT (Cunningham), Cucumber scenario outlines, Adzic's "Specification by Example" (2011) [U]. Rows of concrete inputs and expected outputs as the shared statement of behaviour. Adzic reports case studies, no experiments. The format is what the pilot reviewer asked for: the same rows, two revisions, one column changes.
- **Scry** [V]: two captured states side by side, the differences listed, each linked to the operation that caused it. The UI-level template for "diff of observations → code".
- **Trace differencing** — RPrism: Hoffman, Eugster, Jagannathan, "Semantics-Aware Trace Analysis" (PLDI 2009) [V, abstract, https://www.cs.purdue.edu/homes/suresh/papers/pldi09.pdf]: organises traces into linked "views" (per object, per thread, per method) and diffs them across versions to find regression causes. Also Zeller's cause-effect chains (FSE 2002), differential slicing (Johnson et al., 2011), Trümper et al.'s visual trace comparison (ICPC 2013), semantic history slicing (Li, Rubin, Chechik, ASE 2015) [all U]. All research prototypes; raw trace diffs are large and unstable.
- **Session-replay regression tools** such as Meticulous [V in part, https://www.meticulous.ai/]: record sessions, replay on the new build with deterministic scheduling, post the impact on the pull request.

**What a good witness needs** (synthesis):
1. *Reach*: the replayed input executes the changed lines. Check with per-request coverage. If no input reaches them, say "not exercised", never "no difference".
2. *Distinguish*: outputs differ. If the inputs reach the change and outputs match, either the change is behaviour-preserving or the input is too weak (one row cannot reveal a sort order). Then generate: vary cardinality (0, 1, 2+ rows), ties, ordering keys, boundaries; keep any input whose outputs differ.
3. *Be quiet*: run the old version twice and mask fields that differ anyway (timestamps, ids, ordering of unordered sets).
4. *Be minimal*: shrink the input to the smallest that still differs. Two rows, not two hundred.
5. *Be isolated*: restore the database and files before each side's run, otherwise the second run sees the first run's writes.
6. *Line up*: same inputs as rows, old and new as columns, changed cells marked, each changed cell linked to the edited expression.
7. *Allow prediction*: hide the new column until asked. No tool above does this; it is a presentation choice, costs nothing, and matches the reflexion-model lesson that a view starting from the developer's own guess is the one that worked.

## 8. What each technique costs to generate automatically

| Technique | Running app? | Tests? | Instrumentation | Language-bound? | Laptop-feasible |
|---|---|---|---|---|---|
| HTTP record/replay at the boundary | yes | no | none (proxy or test client) | no | yes |
| Per-request line coverage (software reconnaissance) | yes | no | runtime's own coverage hooks | per runtime, stock tooling | yes |
| Call counts / hit marks on a map (Theseus-style) | yes | no | same as coverage | per runtime | yes |
| SQL statement → route tagging | yes | no | ORM/driver hook | per ORM, libraries exist | yes |
| OpenTelemetry auto-instrumentation | yes | no | monkey-patching agent | per language, wide coverage | yes |
| Browser event → handler (DevTools protocol) | yes, in a browser | no | none | JS | yes |
| Element → component source | dev build | no | build metadata | per UI framework | yes |
| A/A/B response diff with noise masking | two revisions | no | none | no | yes, needs state reset |
| Witness generation by input mutation + shrinking | two revisions | no | none | no (works at HTTP level) | yes, bounded |
| State-lifetime probes (reload, second client, restart) | yes, restartable | no | none | no | yes |
| Static storage-sink classification | no | no | none | per framework model | yes |
| Runtime sequence diagrams from tests (AppMap) | no | yes | language agent | Ruby, Python, Java, Node | yes |
| Whyline-style full causal trace | yes | no | full bytecode tracing, 2–15× slowdown | yes | minutes of execution at most |
| Omniscient / time-travel debugging | yes | no | rr or forked browser; 10–20× for TTD | OS and CPU bound | no, for our purpose |
| Symbolic divergence, differential test generation | no | helps | heavy analysis | C/Java research tools | no |
| Version-control behavioural analysis | no | no | none | no | yes, but needs history |

The decisive cost is the first column. Every behaviour-first technique needs the app to start and reach a known state on the reviewer's machine. For a repository an agent just wrote, that is the main engineering risk, larger than any analysis.

## 9. What this says we should do (ranked)

1. **Make the recorded exchange the unit of the product.** One exchange = trigger (click or request) → code executed → response → reads and writes to stores. This is Clematis' episode and Cornelissen's 2009 suggestion. The static map becomes the index; exchanges are what you open. Per-exchange coverage gives feature location for free.
2. **Build the state ledger with measured lifetime.** Rows: value, store, writers, readers, survives reload / second client / restart. Fill it from static sink classification, SQL and session tagging, and an automatic probe protocol. Nothing in prior work does this, the evidence says people get it wrong, and it was the pilot's largest cost.
3. **Turn before/after replay into a witness engine.** Reach check, A/A noise mask, state reset per run, input mutation when outputs match, shrinking, and an explicit three-way verdict: *differs (here is the smallest input)*, *reached but no difference found after N generated inputs*, *not exercised*.
4. **Present diffs as an example table with prediction.** Same inputs as rows, revisions as columns, new column hidden until asked, changed cells linked to the edited expression.
5. **Ask questions on outputs.** Click a response field, a rendered element or a stored row and get a short causal chain with values: which function produced it, from which store, written by which earlier exchange. Whyline's interaction, at request scale, without Whyline's recorder.
6. **Ship curated framework cards for opaque state**, merged with what was observed. Start with the request/session/app-context objects of the five or six frameworks agents use most. Quote the framework's own lifetime rule next to the observed writer.
7. **Mark the map with what ran.** Hit, not hit, hit by which exchanges. Unexercised code must be visibly different so partial coverage is never mistaken for a whole picture.
8. **Use only stock runtime hooks.** Coverage contexts, OpenTelemetry agents, SQL comment tagging, the DevTools protocol. No custom tracers, no forked runtimes, nothing that survives longer than a request.
9. **Be a by-product.** Record exchanges from the tests and dev-server sessions the agent already ran, and from saves. Tools that asked for a separate recording step did not survive.
10. **Measure like Cornelissen did.** Timed comprehension tasks with and without the tool, including a lifetime task and a "which outcome changes" task, and report per-task results. Expect some tasks to get worse.

## 10. What we are probably getting wrong

- **Treating the map as the entry point.** Professionals start from the UI and observed behaviour (17 of 21 in Roehm et al.). A structure map answers a question few people open with.
- **Believing more runtime data means more understanding.** Timelapse (no gain), ExTraVis T4.1 (worse), Parnin & Orso (no gain from ranked locations). Runtime data helps when it is the answer to a question the user has already posed.
- **Assuming a replayed request that covers the edit will reveal the edit.** It often will not. Without witness generation the tool will report "no difference" for real behaviour changes, which is worse than saying nothing.
- **Under-estimating noise and side effects.** Diffy exists because naive response diffs are mostly noise. Scientist warns that dual runs are unsafe for writes. A before/after replay without state reset and an A/A baseline will produce false differences and, worse, false matches.
- **Expecting replay to settle state ownership.** The pilot already saw that several implementations produce the same observation. A response diff has the same blind spot. Only probes chosen to separate hypotheses (restart, second client, second worker) discriminate.
- **Assuming the app runs.** All of this depends on starting an arbitrary, freshly generated project, seeding it, and resetting it. Dynamic feature location has been limited by scenario quality and setup for thirty years. We need a static fallback for every view and an honest "could not run" state.
- **Forgetting partiality.** Dynamic analysis shows only what was exercised. An agent's change can break a path no recorded exchange covers.
- **Over-reading effect sizes.** The positive studies are small (12–34 people), mostly students, on tasks chosen by the tool's authors. The direction is consistent; the magnitudes are not transferable.
- **Building a general runtime explorer.** Whyline, omniscient debuggers, slicing and trace visualization are all more general than what we need, and all failed to spread. Python Tutor, the one runtime visualization with mass adoption, won by being small, stateless and zero-setup.
- **Looking for prior validation of the two-second diagram and "predict before opening".** I found none. Babylonian programming and example tables are ancestors without controlled evidence. Our pilot is primary evidence here, which also means nobody has shown it holds beyond one reviewer.

## 11. Items not verified this session

From memory, search budget exhausted before I could check: Jinsight/De Pauw; Lewis; TOD; Undo; WebKit web-replay removal; Whyline's later fate; Theseus study size; Bret Victor; Light Table; Observable; Glamorous Toolkit; Hazel; Wallaby/Quokka; Wilde & Scully and Eisenbarth et al. citation details; slicing papers and slice-size figures; Heapviz; Abi-Antoun's ownership graphs and the WCRE 2012 study; CRUD matrices; DevTools storage panel; React DevTools; LogRocket/FullStory; Dapper; Storybook; AppMap's diagram types; Koschke & Simon; C4/Structurizr; ADRs; Lattix; ArchUnit; Petre 2013; Cherubini 2007; BERT; DiffGen; EvoSuiteR; differential symbolic execution; QuickCheck/Hypothesis; delta debugging; FIT/Cucumber/Adzic; Feathers; Zeller's cause-effect chains; differential slicing; Trümper et al.; semantic history slicing; McKeeman's differential testing.

Not found at all: empirical work on why developers mis-model state lifetime across tab, request, process and disk; any tool that measures what a value survives; any controlled study of example tables or prediction-first diffs for code review.
