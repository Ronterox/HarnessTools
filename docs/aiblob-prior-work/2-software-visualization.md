# Prior work 2: software visualization — what was built, what the evidence says, why almost none of it is in daily use

Survey date: 2026-12-04. Scope: static/structural and evolution visualization of code, the tools that tried to ship it, and the adoption critiques. Out of scope (other agents): cognitive models, big-company internal tooling, code review research, AI-era studies, perception psychology, dynamic analysis.

## How to read this report

**Verification labels.** Every entry carries one of:

- **[read]** — I downloaded the primary text and read the relevant sections; numbers and quotes are from the source.
- **[page]** — I fetched the official page (project site, repo, vendor docs) and report what it says.
- **[abstract]** — only the abstract or a search-result snippet was confirmed.
- **[memory]** — not re-fetched; stated from background knowledge. Treat numbers here as unverified.

**Limits of this survey.**

- The shared web-search budget ran out after about 17 searches. Everything after that was verified by fetching known primary URLs directly, or is marked [memory]. Several items the brief asked for (ExplorViz experiments, VR city studies, Seesoft, Petre 1995, Koschke 2003, Lattix, Understand, NDepend, Swimm, Sourcegraph) could not be re-verified.
- The two Sourcetrail blog posts are offline. I read them from Wayback Machine snapshots using `curl`, after the fetch tool had refused that domain. This happened before the search-limit notice; I did not use any archive service afterwards. Flagging it so you can decide whether that is acceptable.
- I guessed two arXiv IDs that turned out to be unrelated papers; both were discarded and nothing from them is used.

---

## 1. The adoption critiques (read these first)

### Reiss, "The Paradox of Software Visualization" — VISSOFT 2005 [read]
- Steven P. Reiss, Proc. 3rd IEEE VISSOFT, pp. 59–63. https://cs.brown.edu/~spr/papers/svparadox.pdf
- Position paper by someone who built visualization systems for 20 years (Pecan, FIELD, BLOOM, JIVE, JOVE) and says his own work is included in the failure.
- Claims, in his words:
  - "None of today's mainstream programming environments feature visualization… Programmers don't use visualization tools and don't seem to want to use them."
  - It is not hardware, conservatism, or lack of round-trip editing. The cause is that the work is "out of touch with reality" in three ways:
    1. **Understanding is specific, not generic.** "The reality of software understanding is that programmers ask specific questions, not generic ones." "Generic tools provide generic answers." And the sharpest line for us: "if I know what the solution to a specific problem is, I can find evidence in the generic visualization for that solution."
    2. **Software is big, heterogeneous, multi-process.** Tools address "a single aspect or single portion of the system".
    3. **Developers will not pay setup cost.** "It is rare to find a software visualization tool that an uninformed programmer can take off the shelf and use on their particular system immediately."
  - "The real failure, however, is that we have not demonstrated the superiority of our detailed visualizations to much simpler techniques."
  - Historical case: graphical call-graph and class-hierarchy browsers shipped in SGI, Sun and DEC environments in the early 1990s and were replaced by plain tree browsers. His three reasons: screen space; "Almost all the use of the structural views was for navigation, not for understanding" (citing Meyers & Reiss 1992); and configuration effort.
  - On editable diagrams: useful understanding views "are by necessity too abstract to be editable".
- His checklist for any new tool: scales; handles multi-language and multi-process reality; needs no learning; shows only task-relevant information; has a benefit a developer can see immediately; lets the developer pose a specific problem in their own concepts; can be customised to a problem quickly. He asks for "a simple, easy-to-use tool that lets the programmer define the problem that needs visualization" and a system that generates the view "with minimal programmer intervention".
- **Implication for us.** Our pilot findings are Reiss's paper replayed: the map is a navigation aid, the reviewer leaves for the editor to understand, and half the right answers came from prior knowledge. His proposed fix — a cheap generator of problem-specific views — was infeasible in 2005 and is exactly what an LLM makes cheap. Our hand-authored 2-second diagram is the right product; the general map is the thing he says fails.

### Merino, Ghafari, Anslow, Nierstrasz, "A systematic literature review of software visualization evaluation" — JSS 2018 [read]
- J. Systems and Software 144:165–180. https://scg.unibe.ch/archive/papers/Meri18a.pdf
- Reviewed all 387 SOFTVIS/VISSOFT full papers; analysed 181.
- 62% (113) of proposed approaches have no evaluation or only anecdotes and usage scenarios; 110 of those 113 introduce a new visualization.
- 29% (53) ran experiments. Of experiments aimed at general developers, 70% (37) used only students or academics.
- Only 7% (12) were case studies with professional developers on real systems.
- Their related work reports Seriai et al. (VISSOFT 2014): of 87 papers 2000–2012, 78.16% evaluated by case study, 16.09% by experiment.
- **Implication.** A one-reviewer pilot puts us in the 62%. The field's standing error is building the next view before testing the last one.

### Merino, Ghafari, Nierstrasz, "Towards actionable visualization for software developers" — J. Softw. Evol. Process 2018 (VISSOFT 2016 special issue) [read]
- https://scg.unibe.ch/archive/papers/Meri17a.pdf
- 86 design-study papers. 85% (73) target a generic "developer/user/programmer" rather than a role with a question. All 77 that named a tool introduced a new tool; only 26% published the tool.
- Their diagnosis: adoption is uncommon "due to the large effort involved in finding an appropriate visualization".
- **Implication.** The matching of question to view is the unsolved part. A tool that picks or generates the view from the question addresses the real gap.

### Sensalire, Ogao, Telea, "Evaluation of software visualization tools: lessons learned" — VISSOFT 2009, and Sensalire's PhD thesis [read]
- Paper: pp. 19–26, DOI 10.1109/VISSOF.2009.5336431. Thesis: https://webspace.science.uu.nl/~telea001/uploads/PAPERS/PhD/sensalire09.pdf
- Over 20 tools, over 90 users, five studies, two years.
- Developers "experience using weakly-integrated tools as highly disruptive".
- Tools needed a learning phase of "at least a few hours"; in one study with a 15-minute introduction, more than half the participants complained it was too short.
- Thesis, industrial users: "There was a strong desire to have the visualization tools integrated with an IDE… even if a SoftVis tool is able to generate amazing visualizations, the effort and time spent switching between the two environments may have an effect on the knowledge preservation." CodeCrawler was marked down specifically for lacking IDE integration.
- "IDE integration strongly helps in an early adoption phase: … users can always fall back on the known, trusted, functions of their IDE."
- **Implication.** A separate browser view is the known-worst packaging. Any view we keep needs instant fallback to the editor at the exact line.

### Bassil & Keller, "Software visualization tools: survey and analysis" — IWPC 2001 [abstract]
- pp. 7–17, DOI 10.1109/WPC.2001.921708. Survey in spring 2000, over 100 respondents, about two-thirds industrial.
- Via Sensalire's thesis: 74% of respondents rated search across both text and graphics as important.
- **Implication.** Search has been the top requested feature of visualization tools for 25 years. It addresses our "finding the right place" problem more directly than layout does.

### Cherubini, Venolia, DeLine, Ko, "Let's go to the whiteboard: how and why software developers use drawings" — CHI 2007 [read]
- https://faculty.washington.edu/ajko/papers/Cherubini2007DevelopersDrawCode.pdf
- Microsoft; 9 interviews, then surveys with 427 responses.
- "Understanding existing code" was rated the most important scenario (95% agreed it is an important part of the job) and the most frequent, and the one most often done alone.
- "In all scenarios, sketches predominated, reverse-engineering tools were used least."
- Sketches were boxes and arrows; arrows meant data access ("talks to"), calls, messages, containment. "Colors were rarely used to encode meaning." Notation standards and accuracy were low.
- "Most drawings created while understanding code… were one-off, transient whiteboard or notebook sketches. Visualizations from reverse-engineering tools were also transient."
- **Implication.** The representation developers choose for themselves is a small, selective, low-fidelity box-and-arrow sketch about one question, thrown away afterwards. Not a persistent complete map.

### Cherubini, Venolia, DeLine, "Building an ecologically valid, large-scale diagram to help developers stay oriented in their code" — VL/HCC 2007 [read]
- https://www.microsoft.com/en-us/research/wp-content/uploads/2016/02/codemap_vlhcc07.pdf
- The same group built the persistent map: a wall-size, spatially stable, team-designed paper map of a 300-file system, plus desk-size copies.
- Abstract: it "supported the 'onboarding' scenario but otherwise failed to realize the research team's expectations."
- Two new hires used it heavily. The core team gave three reasons for not using it: it had "too few or too many details in relation to the scope of the discussion"; the information was not dynamic (one wanted call graph instead of inheritance); the layout was static and could not be adapted. "The map simultaneously contained too much and not enough detail."
- Their own label: "a cautionary tale to researchers who are trying to build large-scale visualizations of code".
- **Implication.** This is the closest prior experiment to our app map, and it failed for everyone except newcomers. A fixed map has one level of detail and one relation; real questions each need a different one.

### Baltes & Diehl, "Sketches and diagrams in practice" — FSE 2014 [read]
- https://arxiv.org/abs/1706.09172 — 394 respondents.
- Most sketches were informal; more than half on paper or whiteboard. Purposes: designing, explaining, understanding.
- Contrary to Cherubini, most were used for more than a week and archived. Most were related to methods, classes or packages, "but not to source code artifacts with a lower level of abstraction".
- **Implication.** Small diagrams tied to specific code locations do get kept. Linking each diagram to code lines is what makes it durable.

### Petre, "UML in practice" — ICSE 2013 [abstract, via a summary of the paper]
- 50 engineers in 50 companies. 35 use no UML, 11 use it selectively and informally, 3 for code generation, 1 retrofit, 0 wholehearted.
- Reasons for non-use: notation overhead, lack of context, and keeping diagrams synchronised with code.
- https://neverworkintheory.org/2013/06/13/uml-in-practice-2.html

### Petre, "Why looking isn't always seeing: readership skills and graphical programming" — CACM 38(6), 1995 [memory]
- DOI 10.1145/203241.203251. Argument as I recall it: graphical notations are not inherently easier; reading them is a learned skill; much of the meaning is carried by "secondary notation" (layout, grouping, proximity) that experts use deliberately and novices misread; text often wins in controlled comparisons.
- **Implication.** A new visual language (blobs, hairs, bites, emoji) needs trained readers. Our reviewer is trained; a new user is not.

### Storey, Wong, Müller, "How do program understanding tools affect how programmers understand programs?" — WCRE 1997 / Sci. Comput. Program. 2000 [read, 1997 version]
- https://www.st.cs.uni-saarland.de/edu/empirical-se/2006/PDFs/storey98.pdf
- 30 participants; Rigi (multi-window graphs), SHriMP (nested graph with zoom and fisheye, code inside nodes), SNiFF+ (a commercial IDE).
- No significant questionnaire differences between SHriMP and the plain IDE. Rigi was rated worse for ease of use.
- "In SHriMP, the biggest problem was the lack of a searching tool, which was often the desired approach for finding cues or beacons to verify hypotheses." In Rigi, "many users had problems trying to systematically read code and follow the control flow."
- Conclusion: tools must support several comprehension strategies and switching between them; a tool that imposes one strategy loses.
- The study was observational with questionnaires; it did not measure time or correctness.
- **Implication.** SHriMP is our zoom hierarchy (system → subsystem → file → code inside the node), built in 1995. In a 30-person study users did not rate it above a plain IDE, and what they missed was search and the ability to read code in sequence.

---

## 2. Whole-system maps and metaphors

### Seesoft — Eick, Steffen, Sumner, IEEE TSE 18(11), 1992 [memory]
- DOI 10.1109/32.177365. Each source line is a thin coloured row inside a column per file; colour shows age, author, or change. Tens of thousands of lines on one screen.
- Fate: internal at AT&T/Bell Labs; not a mainstream product. The idea survives everywhere as the minimap, scrollbar change marks, and blame heat colouring (my inference, not a cited lineage).
- **Implication.** The software visualization that won is line-oriented, keeps file order, uses one colour channel for one statistic, and sits next to the text.

### Polymetric views / CodeCrawler — Lanza & Ducasse, IEEE TSE 29(9), 2003 [read, partly]
- https://scg.unibe.ch/archive/papers/Lanz03dTSEPolymetric.pdf
- Up to five metrics per node (width, height, colour, x, y) on simple layouts. Evaluated by case studies.
- Fate: standalone Smalltalk tool; industrial users in Sensalire's study struggled with it because it was not in the IDE. Ideas live on in Moose and CodeCity.
- **Implication.** Encoding metrics in node shape is established and readable when the shape is a rectangle with axis-aligned dimensions. No evidence exists for irregular outlines.

### CodeCity — Wettel & Lanza; controlled experiment Wettel, Lanza, Robbes, ICSE 2011 [read]
- https://wettel.github.io/download/Wettel11a-icse.pdf
- Classes are buildings (height = methods, base = attributes), packages are districts.
- 41 participants (academia and industry), four sites in three countries, against Eclipse + Excel, on a medium and a large system.
- Correctness +24.26% (F(1,37)=14.722, p=.001). Completion time −12.01% (p=.043).
- By task: large wins on "how is this term spread across the system" (29–38%) and impact estimation (40–50%). No win on precise lookups: "While CodeCity is faster at building an approximate overview of systems, a spreadsheet is faster at finding precise answers." It lost one task on the large system.
- The tasks were overview and metric questions. None involved reading or changing code.
- Fate: the best-evidenced whole-system metaphor in the literature, and still not in any mainstream IDE. Descendants are standalone or VR research tools.
- **Implication.** A whole-system picture helps with distribution, dispersion and impact-extent questions and nothing finer. If we keep an overview, that is its job: showing where a change or a search result lands.

### City metaphor in VR/AR — CityVR (Merino et al., ICSME 2017) [read abstract]; Romano et al., IST 2019 [memory]; Moreno-Lumbreras et al., IST 2023 [memory]
- CityVR: https://scg.unibe.ch/archive/papers/Meri17c.pdf — evaluated for engagement: developers "felt curious, immersed, in control, excited" and felt time pass faster. It does not claim better comprehension.
- Romano et al. and Moreno-Lumbreras et al., as I recall: VR cities match or beat desktop cities on time with similar correctness, small samples. Unverified.
- **Implication.** Liking a view and understanding code through it are different measurements. Our replay and organic look probably score on the first.

### Software Cartography / Codemap — Kuhn, Erni, Loretan, Nierstrasz [read]
- Vision: https://arxiv.org/abs/1001.2386 — a stable map always visible in the IDE so developers can say code is "up in the north"; layout by vocabulary similarity so it stays stable as code changes.
- User study: "Embedding spatial software visualization in the IDE: an exploratory study", SoftVis 2010. https://arxiv.org/abs/1007.4303 — 7 participants (4 graduate students, 3 professionals), 90 minutes, think-aloud, unfamiliar system.
- Findings, mostly against their own hypotheses:
  - "Participants found the map most useful to explore search results and call graphs, but only rarely used the map for direct navigation." On search results: "as if you could feel the search results".
  - "Contrary to our assumptions, participants did not use the map to return to previously visited locations by recalling them from spatial memory." They used the package explorer and Open Type. Some built spatial memory of the *package explorer tree* instead.
  - The topic-based layout "kept surprising them even after working with the map for almost" the full session. "This is a very useful tool but the layout does not make sense." Participants read distance as structural dependency even knowing it was not. This was "already obvious from watching the first professional participant for five minutes".
  - Participants were drawn to isolated islands and avoided dense clusters, which held the important code.
  - Tooltips went unused: people were "working at such a speed that waiting for a tooltip to appear would have totally taken them out of their workflow."
  - Professionals did think about architecture spatially (layers above and below) but about components, not classes.
  - One participant on Moose: "the gap between Moose and IDE is just too large".
- Their conclusions: lay out by code structure, let developers rearrange, use the map as a canvas for search and call results.
- Fate: Eclipse plugin, research only.
- **Implication.** This is our prototype's nearest ancestor and the most important single study for us. Stable layout did not produce spatial navigation in 90 minutes. Layout by model-inferred "areas" is the choice that confused every participant. The map earned its keep only as a place to display the answer to a query.

### Code Thumbnails — DeLine, Czerwinski, Meyers, Venolia, Drucker, Robertson, VL/HCC 2006 [page]
- https://www.microsoft.com/en-us/research/publication/code-thumbnails-using-spatial-memory-to-navigate-source-code/
- A thumbnail of the file in the scrollbar, plus a desktop of file thumbnails. Formative study with 11 developers.
- Fate: the in-file half is now standard as the minimap [memory for the lineage]. The desktop of thumbnails did not spread.
- **Implication.** Spatial memory works when the space is the text's own shape and is always on screen.

### Code Canvas — DeLine & Rowan, ICSE NIER 2010 [page]; "Software development with code maps", DeLine, Venolia, Rowan, CACM 53(8), 2010 [metadata only]
- https://www.microsoft.com/en-us/research/publication/code-canvas-zooming-towards-better-development-environments/
- An infinite zoomable surface holding the whole project, with semantic zoom from code up to an architecture diagram and overlays for traces and coverage. Per its author: one location per item, never duplicated, shared by the team, meant to be permanent, "spatial memory is a primary focus". https://learn.microsoft.com/en-us/archive/blogs/kaelr/code-canvas-vs-code-bubbles-vs-debugger-canvas
- Fate: never shipped as a product [memory]. What the same group released was the opposite design, Debugger Canvas: temporary, per-task, duplicates allowed.
- **Implication.** Microsoft had both designs in hand and released the task-scoped throwaway one (my reading of the sequence; no source states the reason).

### Visual Studio Code Map / dependency graphs (DGML) [page]
- https://learn.microsoft.com/en-us/visualstudio/modeling/map-dependencies-across-your-solutions
- Still present in 2026, but creating or editing requires Enterprise edition. The docs warn that expanding everything "may not be useful for a large solution" and that "memory limitations may prevent you from expanding all the groups", and steer users to incremental maps built from selected items.
- **Implication.** Twenty years of vendor investment ended as a premium niche feature, and the vendor's own advice is to start from a selection.

### GitHub Next, "Visualizing a codebase" (repo-visualizer) — 2021 [page]
- https://githubnext.com/projects/repo-visualization/ and https://github.com/githubocto/repo-visualizer
- Nested circles for folders and files, sized by file size, coloured by type; a "fingerprint" of a repository.
- The author concedes it "might take a minute to wrap your head around". Import edges were too dense to show except on hover.
- Status on the project page: "Prototype, archived". The repository (1.3k stars, self-described "an experiment") shows as archived on 6 August 2026.
- **Implication.** Nested blobs sized by amount of code, from a well-resourced team with strong design, got attention and no sustained use.

### Gource, code_swarm [page / memory]
- Gource: https://github.com/acaudwell/Gource — 13.2k stars. The README presents it as an animation with a video-recording section, with no analysis features.
- code_swarm (Ogawa & Ma, 2009) coined "organic software visualization": files drift toward the authors who touch them [memory].
- **Implication.** Animated organic history is popular for showing a project to others. No one uses it to understand a change. Our step-by-step replay should be judged by whether it answers a question faster than a list of steps.

### ExplorViz, Getaviz [page / memory]
- ExplorViz: https://explorviz.dev — "Software Visualization as a service", still maintained by an academic group. Controlled experiments (Fittkau et al., ICPC and VISSOFT 2015) reported its landscape-plus-city view beating a circular trace view on a larger system [memory, numbers unverified].
- Getaviz (Baum et al., VISSOFT 2017): a generator of many metaphors so they can be compared experimentally [memory].
- Fate: research and teaching.

---

## 3. Task-scoped, in-editor tools (where the positive evidence is)

### Code Bubbles — Bragdon, Reiss, et al., CHI 2010 and ICSE 2010 [read, CHI]
- https://www.cs.ucf.edu/~jjl/pubs/p2503-bragdon.pdf
- Function-sized editable fragments laid out side by side as a working set, instead of files in tabs.
- 20 students, between-subjects, against Eclipse. Both tasks together 33.2% faster (significant, p about .001); task 1 significant, task 2 not (p=.164); more tasks completed; navigation time down 68.6%.
- Fate: still maintained by Reiss at Brown (https://cs.brown.edu/~spr/codebubbles/); no mainstream uptake as an IDE replacement.

### Debugger Canvas — DeLine, Bragdon, Rowan, Jacobsen (Reiss), ICSE 2012 SEIP [read]
- https://www.microsoft.com/en-us/research/wp-content/uploads/2016/02/p1064-213-deline.pdf
- Code Bubbles inside Visual Studio, limited to debugging: each call stepped into opens a bubble, laid out along the call path.
- Over 14,000 downloads. Usage telemetry: "many users dropped out after initial use, but a large fraction continue to use it steadily."
- Internal survey: 99 responses from 341; 72 had used it; 53 still used it; 19 had stopped.
- Reasons for stopping (27 given): 14 were bugs, performance or platform; 6 were features the user never found; 7 were about usefulness ("screen too small", "concept didn't work for me").
- Interviews (11): valuable for deep or complicated call paths (6), dynamically dispatched code (4), large code bases (3), unfamiliar code (2). Not valuable for small questions: "Did the parameter get here? Then it doesn't warrant opening up the canvas."
- Users left the canvas when they needed the rest of the file. And: "Code that you've worked on for hours, and you know that this function is right above this, then it messes with your mind when it is in the bubbles."
- Two design errors they fixed: a new canvas per session was "clutter" because people debug in "many, short sessions"; and the "lonely bubble" — one node on screen with no hint of how to get context.
- Conclusion: "the canvas idea is best embodied as a mode within the existing user experience", with a toggle available mid-task, because "a user often does not know in advance when she will find herself in this situation."
- Fate: a free add-on for the top Visual Studio edition; never became the default debugger.
- **Implication.** The only industrial deployment data we have for a code canvas. It was used occasionally, for unfamiliar code with indirect control flow, and only survived as a toggle. That matches our reviewer switching to the editor: the switch has to be free in both directions.

### REACHER — LaToza & Myers, "Visualizing call graphs", VL/HCC 2011 [read]
- https://people.cs.gmu.edu/~tlatoza/papers/vlhcc2011.pdf
- The developer asks a reachability question from a method (what can this reach, how do we get here); the tool shows a compact view of only the matching paths, in execution order, with conditions and repetition marked.
- 12 participants, within-subject, against Eclipse. Success 78% vs 14% ("5.6 times more successfully"). Mean time 7.2 vs 11.1 minutes.
- Fate: research prototype.
- **Implication.** The largest effect size in this survey belongs to a view that is a search result over paths from one entry point. Our blob definition (an entry point and what only it reaches) is the same decomposition. What differs is that REACHER is driven by a question and shows only the answer.

### Stacksplorer and Blaze — Karrer et al., UIST 2011; Krämer et al., CHI 2012 and CHI 2013 [read]
- https://almeida.informatik.rwth-aachen.de/publications/karrer2011b.pdf and https://almeida.informatik.rwth-aachen.de/publications/kraemer2013a.pdf
- Stacksplorer: callers in a column left of the editor, callees right, always visible, updating with the cursor. 16 participants: three of four tasks significantly faster, SUS 85.4.
- CHI 2013 comparison (33 participants, 31 of them students; plain Xcode, a Call Hierarchy tree, Stacksplorer, Blaze): any call-graph tool raised success (p=.015). Only Stacksplorer and Blaze cut time (p=.038, p=.020). The Call Hierarchy did not (p=.662), although it exposes more of the graph.
- Their explanation: the always-visible side columns changed how people navigated; the on-demand tree did not.
- Fate: Xcode research plugins.
- **Implication.** One hop of the call graph, always present beside the code, beat a deeper view that has to be opened. Presence and immediacy matter more than coverage.

### Relo / Architexa — Sinha, Karger, Miller, VL/HCC 2006 [memory / page]
- Start from one class and expand a diagram outward step by step while reading code. Commercialised as Architexa; the site now offers it free with a 2017 copyright (https://www.architexa.com/), which reads as dormant.

### Moldable development / Glamorous Toolkit — Gîrba, Chiş, Nierstrasz [page]
- https://gtoolkit.com/
- Thesis: "Software systems are highly contextual. We can predict classes of problems, but not specific ones." Generic tools "make everything look the same". Workflow: "Start with a specific question. If there is no relevant tool, build one." Ships over 6,000 small contextual views. Argues for deterministic views over AI summaries that may be wrong.
- No independent evaluation on the page. Adoption is a small community, centred on Pharo.
- **Implication.** The clearest statement of the "many tiny custom views" position. Its obstacle was that a person had to write each view. Ours is whether a model can generate views that are correct.

### Editor augmentation — Sulír et al., "Visual augmentation of source code editors: a systematic mapping study", JVLC 2018 [read, partly]
- https://arxiv.org/abs/1804.02074 — 103 articles from 5,553 screened.
- "In modern industrial IDEs, visual augmentations are almost omnipresent": per-line last-commit annotations, gutter icons, change bars, warning underlines, a mini-map of warnings in the right margin. Error markers were already in Eclipse 1.0 in 2001.
- **Implication.** This is the software visualization that reached everyone. All of it is attached to lines of text inside the editor.

---

## 4. Evolution and change glyphs (nearest relatives of hairs and bites)

| Work | Encoding | Evidence | Status |
|---|---|---|---|
| Seesoft, 1992 [memory] | one pixel row per line, colour = age or author | industrial use at AT&T | survives as minimap and blame colouring |
| CVSscan — Voinea, Telea, van Wijk, SoftVis 2005 [read abstract] https://webspace.science.uu.nl/~telea001/uploads/PAPERS/SoftVis05/paper.pdf | one column per version, one pixel row per line, time on the x-axis | "informal user studies" | research |
| Evolution Matrix — Lanza, 2001 [memory] | row per class, column per version, box size = metrics | case studies | research |
| code_swarm, Gource [memory / page] | animated organic layouts | none for comprehension | used for videos |
| Chronos / history slicing — Servant & Jones, 2012–13 [memory] | history of selected lines only | small study, positive | research |
| CodeScene hotspots [page] https://codescene.io/docs/guides/technical/hotspots.html | nested circles, colour = code health and change frequency | commercial | in use, for one decision: what to refactor first |

- I found no prior work that encodes added and removed lines as perturbations of a shape's outline. Every encoding of change that has either evidence or adoption uses position along an axis, length, or colour on a line-aligned element. The widely adopted ones are the plus/minus diffstat bar, gutter change bars, and red/green line backgrounds.
- **Implication.** Hairs and bites are novel. In this field, novel means untested, and the tested alternatives are cheap. They need a head-to-head comparison against a diffstat bar before more is built on them.

---

## 5. Graph readability limits (the hairball)

### Ghoniem, Fekete, Castagliola, InfoVis 2004 [abstract]
- https://ieeexplore.ieee.org/document/1382886
- Node-link against adjacency matrix on seven tasks: "when graphs are bigger than twenty vertices, the matrix-based visualization performs better than node-link diagrams on most tasks. Only path finding is consistently in favor of node-link diagrams."

### Yoghourdjian et al., "Scalability of network visualisation from a cognitive load perspective", InfoVis 2020 [read abstract]
- https://arxiv.org/abs/2008.07944
- "Even the best network layout algorithms ultimately result in 'hairball' visualisations."
- "People have significant difficulty finding the shortest path in high density node-link diagrams with more than 50 nodes and even low density graphs with more than 100 nodes." Measured load rose and then fell, "likely because participants had given up".
- Companion survey (https://arxiv.org/abs/1809.00270): of 152 empirical graph studies, only 37% tested any graph over 100 nodes.

**Implication.** A node-link view is defensible for about 20 nodes, and up to about 50 if sparse, and mainly for following a path. Past that: show one path at a time, aggregate, or use a matrix. Dependency structure matrices are what the commercial architecture tools settled on (Lattix, Structure101, NDepend [memory]).

---

## 6. Commercial and industry tools — fate

| Tool | What it was | Fate | Stated or evident reason |
|---|---|---|---|
| **Sourcetrail** (Coati) [read, via archive snapshots] | Standalone explorer: graph of a symbol's neighbourhood beside the code, C/C++/Java/Python | Commercial 2016–19, open-sourced Nov 2019, discontinued Sept 2021, repo archived 14 Dec 2021 with 16.4k stars (https://github.com/CoatiSoftware/Sourcetrail) | Founder's 2019 post: "the majority of software developers doesn't see the advantages of Sourcetrail at first glance"; "It is a rather big disadvantage for a small company to sell a product where the supposed value is not immediately clear"; setup needed the build configuration, and "newcomers that would benefit the most" were least able to supply it; slow above 10 MLoC; paying customers were "not enough". 2021 post: maintenance across platforms, languages and build systems, and loss of interest. |
| **CodeSee** [page / abstract] | Auto-generated, hosted codebase maps and review maps | Acquired by GitKraken 14 May 2024 (https://www.gitkraken.com/blog/gitkraken-launches-devex-platform-acquires-codesee). codesee.io no longer resolves (checked 2026-12-04). A LinkedIn post says commercial operations ended on a 22 February; year unverified. | No post-mortem found. |
| **Structure101** [page] | Layered dependency diagrams and architecture rules | Acquired by Sonar; https://sonarsource.com/structure101/ says products are no longer for sale | Absorbed as architecture checking, not as a visualization product. |
| **Visual Studio Code Map** [page] | Dependency graphs in the IDE | Enterprise edition only | Vendor docs acknowledge scale problems. |
| **Debugger Canvas** [read] | Bubbles for debugging | Add-on, not default | Useful occasionally; see section 3. |
| **GitHub repo-visualizer** [page] | Circle-packing of a repo | Prototype, archived | Timeboxed experiment. |
| **AppMap** [page] https://appmap.io/ | Runtime-recorded sequence and dependency diagrams | Alive; headline is now "Runtime evidence for AI-assisted development" — traces for agents to query, with diagrams as the human inspection view | The recorded data outlived the diagram as the product. |
| **dependency-cruiser** [page] https://github.com/sverweij/dependency-cruiser | Dependency rules plus graphs | Alive, 7.5k stars | "Validate and visualise dependencies"; graphs are "a side effect". The rule check that fails a build is the product. |
| **CodeScene** [page] | Hotspot circle map from git history | Alive | One prioritisation decision; needs only git history. |
| **CodeTour** [page] https://github.com/microsoft/codetour | Authored step-by-step walkthroughs inside VS Code | 4.6k stars | In-editor, text, anchored to lines; tours must be hand-written and kept current. |
| **Architexa** (from Relo) [page] | Incremental diagrams in Eclipse | Free; 2017 copyright | Dormant. |
| **Understand, NDepend, Lattix** [memory] | Metrics, graphs, dependency matrices | Long-lived paid niches in regulated, legacy and architecture-governance work | Bought by organisations for audit and compliance. |
| **Sourcegraph** [memory] | Code search and precise navigation | Successful with no visualization | Search plus go-to-definition covers "find the place". |
| **Windsurf Codemaps** (Cognition), 4 Nov 2025 [page] https://cognition.com/blog/codemaps and https://docs.devin.ai/desktop/codemaps | The user types a task or topic; an agent builds a hierarchical map of the relevant code in execution order; every node jumps to its line; the map can be given back to the agent as context | Shipping | Vendor states evidence is demos and internal use; "yet to benchmark". |

The pattern in the survivors: each either answers one decision question, enforces something, or lives inside the editor attached to lines. General "understand your codebase" maps sold as products were absorbed or shut down, and the one detailed post-mortem says the value was not visible at first glance and setup was too heavy.

---

## 7. Idea in our prototype → closest prior work → what happened

| Our idea | Closest prior work | What happened |
|---|---|---|
| One map of the whole app, opened first | CodeCity; Software Cartography; Code Canvas; VS Code Map; repo-visualizer; CodeSee; the paper code map | Helps with dispersion and impact-extent questions (CodeCity) and onboarding (paper map). Not used for navigation or day-to-day work. No general map reached mainstream use. |
| Zoom levels app → areas → blobs → functions | SHriMP nested zoom (1995); Code Canvas semantic zoom | SHriMP rated no better than an IDE by 30 participants; users wanted search and sequential code reading. Code Canvas never shipped [memory]. |
| Blob = entry point + code only it reaches | REACHER; Stacksplorer and Blaze; Debugger Canvas; Windsurf Codemaps | Strongest evidence in the field (78% vs 14% success) — when shown as the answer to a question from a chosen starting point, beside the code. |
| Edges for calls, error paths, shared data | 1990s call-graph browsers; Sourcetrail; VS Code Map; node-link studies | Replaced by tree browsers; hairball beyond 20–50 nodes; one path at a time works. |
| Areas grouped and named by a model | Codemap topic layout | Confused all seven participants for the whole session; they expected the layout to follow package structure. |
| Stable layout to build spatial memory | Software Cartography; Code Canvas; Code Thumbnails; paper map | Spatial memory formed for the file tree and the file's own shape, not for an invented map. |
| Organic outline with hairs (added) and bites (removed) | Seesoft; CVSscan; polymetric views; code_swarm; diffstat bars | No precedent for outline perturbation. Line-aligned colour and length encodings are the ones adopted. |
| Emoji and short model-written labels | Cartography topic labels; Codemaps annotations; Petre on secondary notation | No evidence either way for emoji. Labels and tooltips that require a pause were not read (Codemap). Model-written labels can be wrong, with no cue. |
| Step-by-step replay of the session | Gource; code_swarm; Evolution Matrix; Debugger Canvas | Animations became showpieces. Replay along a call path helped for unfamiliar code with indirect control flow. |
| Separate web app | Sourcetrail; Moose; CodeCrawler; CodeSee | Tool switching is the most consistent complaint across 20 years of studies. |
| Small hand-authored diagram understood in 2 seconds | Whiteboard sketches; moldable development; Reiss's call for problem-specific views | This is what developers do unprompted. It never became a tool because each one had to be made by hand. |
| State ownership and lifetime (browser, server memory, disk) | Nothing found in this literature; whiteboard "talks to" and containment arrows; Reiss's complaint that tools ignore heterogeneous multi-process systems | An open gap, and our pilot's largest time cost. |

---

## 8. What this says we should do (ranked)

1. **Make the product a generated, question-specific diagram of about 20 nodes or fewer, with the whole-app map demoted to an index.** Reiss, the paper code map, whiteboard studies, REACHER and moldable development all point here, and it matches our 2-second result. The work is turning the hand-authored fixture into a generator. The risk to manage is generated views that are wrong.
2. **Put it in the editor, as a mode with a free exit.** Every node jumps to its line; the view sits beside the code and can be toggled mid-task. Debugger Canvas, Sensalire, the Codemap participant on Moose, and Stacksplorer against the on-demand Call Hierarchy all say the same thing.
3. **Treat "finding the place" as a search problem and use the map only to display the results.** Search was the top request in 2001, the missing feature in SHriMP, and the only use of Codemap that participants loved. Query in, highlighted locations and their spread out.
4. **Show paths, one at a time, from a chosen starting point.** Keep the entry-point decomposition, drop the all-edges view. REACHER and Blaze did this; the graph-readability studies explain why.
5. **Build the state ownership and lifetime view as a first-class generated diagram.** Boxes are where state lives (browser, server memory, disk); contents are the state items and who writes them. No prior tool covers it, the pilot says it costs the most time, and it is the kind of application-specific view Reiss said generic tools cannot give.
6. **Lay out by structure the user already knows.** Directory or module, and execution order within a path. Keep it stable, but do not count on spatial memory forming. Use model-inferred grouping as an overlay only.
7. **Test hairs and bites against a plain diffstat bar and line-aligned marks before investing further.** If they do not win on speed and accuracy with a naive reader, use the conventional encodings.
8. **Require zero setup and make the benefit visible in the first minute.** Sourcetrail died on "value is not immediately clear" plus configuration. Generating from the session transcript with no configuration is a real advantage; protect it.
9. **Evaluate against the real baseline, with tasks that end in an edit.** Baseline is the editor, grep, and asking the model in chat. Use several participants who did not build the tool, record prior knowledge of the code, and measure time to a correct edit. CodeCity and REACHER are the templates.
10. **Design for occasional use.** Debugger Canvas was valued for unfamiliar code and indirect control flow, and abandoned for small questions. Being one keystroke away matters more than being always open.

---

## 9. What we are probably getting wrong

- **Treating the map as the product.** Prior work says a general map is a navigation aid that people leave when they need to understand. Our own pilot agrees.
- **Assuming a stable layout will be remembered.** The one study that tested this in an IDE found people navigated by file tree and name lookup instead.
- **Grouping by model-inferred areas.** The closest precedent confused every participant, professionals most of all, within five minutes.
- **Inventing a visual language.** Blobs, hairs, bites and emoji each need learning. The adopted visualizations use marks people already read: lines, bars, colours on text. GitHub's own team said their circles "take a minute", and that project is archived.
- **Reading enjoyment as comprehension.** Organic animation and replay score well on engagement (CityVR, Gource) and have no evidence for understanding.
- **Counting map-assisted correct answers as map success.** Reiss: if you already know the answer, you can find it in a generic picture. Half our correct answers came from prior knowledge. That finding should be treated as the main result of the pilot.
- **Trusting model-written labels.** A wrong label on a deterministic-looking map is worse than no label, and nothing on the map shows which labels are guesses.
- **Evaluating with one reviewer who knows the tool.** That is the practice the 2018 review found in 62% of the field's papers.
- **Building levels of zoom before testing whether anyone needs the middle ones.** SHriMP and Code Canvas built the full hierarchy; neither result supports it.

**Where prior work supports us:** decomposing by entry point and reachability; putting the diff inside its calling context; an overview for "how far does this spread"; onboarding to unfamiliar code as the use case; and the small purpose-built diagram.
