# Prior work 1 — Empirical program-comprehension research

Survey date: 2026-12-04. Scope: how developers actually understand unfamiliar code and what they need (cognitive models, information needs, information foraging, concept/feature location, state and data flow, onboarding). Out of scope and only touched where a comprehension study bears on them: visualization tools, industry tooling, code review, AI-era studies, perception psychology, dynamic analysis.

## How to read the verification marks

- **[P]** — I fetched the paper itself (author-hosted PDF) and read the passages cited. Numbers are from the paper text.
- **[A]** — confirmed from the abstract, the publisher/author page, or an authors' slide deck, not the full text.
- **[S]** — confirmed only through a secondary source (a survey or a later paper that summarizes it); the secondary source is named.
- **[U]** — unverified: written from memory. The shared web-search budget for this session ran out part-way through, so I could not look these up. Treat every number in a [U] entry as a lead to check, not a fact.

Nothing below is invented; where I could not confirm a detail I say so.

---

## 0. The ten things this literature says, in one page

1. **Finding the place and understanding it are two different problems, and the literature has always treated them separately.** Sillito's 44 questions start with a distinct category, "finding initial focus points" (5 questions), before the 39 about building on, understanding and relating what was found. Feature-location research calls the first step *concept location* and the second *impact analysis*.
2. **Searching by words fails for newcomers at very high rates.** In Ko et al.'s study 88% of searches led to nothing of later use and about 36% of time went to inspecting irrelevant code; Furnas et al. measured under 20% agreement between two people naming the same thing. Developers who already know the system fail far less (29% in one study).
3. **Developers do not want to comprehend; they want to finish the task.** Observed professionals avoided comprehension (cloning instead), built partial, task-shaped models, and forgot them afterwards. No participant in a 28-developer, 7-company field study used any dedicated comprehension tool.
4. **Source code is trusted above every other representation.** 21 of 28 observed developers trusted code over documentation; Microsoft developers "avoid using explicit, written repositories of code-related knowledge". A summary panel is documentation and inherits that distrust.
5. **The questions that hurt most are about causality, state and rationale, not structure.** The most often unsatisfied need in Microsoft field observation was "What code caused this program state?" (61% unsatisfied). The most reported hard question was rationale ("why was it done this way"). The most frequent *and* hardest question in a 460-developer survey was "What are the implications of this change?".
6. **These are reachability questions and they are expensive for everyone.** Tens of minutes each; 9 of the 10 longest field activities; half of the bugs inserted in a lab study traced to them; experience and time in the codebase did not make them rarer or easier.
7. **Navigation is a large, measurable cost** (35% of time in a lab study, about 24% in a 78-developer field study), and developers mis-predict it: about half of navigations yield less than expected.
8. **Prior knowledge does most of the work.** Every cognitive model since Brooks says comprehension is matching what you already know against cues ("beacons") in the code; experts read no more code than novices, they skip the irrelevant parts. That half of the pilot's correct answers came from inference is what the theory predicts, and it is a measurement problem for the tool.
9. **Two strategies, chosen by goal, not by person.** As-needed (just-in-time) comprehension is the default under time pressure; systematic study is what catches interactions between distant parts. As-needed maintainers in the classic experiment failed their modifications because they missed causal interactions.
10. **Almost none of the tools this research motivated are in daily use.** The field itself says so (Roehm, Maalej, Siegmund). The ideas that survived are small and live inside the editor: go-to-definition, find-references, back/forward, task-focused filtering, time-travel debugging.

---

## 1. Cognitive models of program comprehension

### 1.1 Survey used as the anchor

**von Mayrhauser, A. & Vans, A. M. (1995). "Program comprehension during software maintenance and evolution." IEEE Computer 28(8), 44–55.** https://www.cs.kent.edu/~jmaletic/cs69995-PC/papers/von_mayrhauser-1995.pdf (DOI 10.1109/2.402076) **[P]**

- What: reviews and compares six models (Letovsky; Shneiderman & Mayer; Brooks; Soloway, Adelson & Ehrlich; Pennington; their own integrated metamodel), built from think-aloud studies of professionals maintaining large industrial code.
- Evidence and content: a mental model is built by matching existing knowledge (language, domain, architecture, idioms) against the code until the programmer "believes they understand". Common elements across models: text structure, chunks, plans, hypotheses, beacons, rules of discourse. The integrated model has four parts — top-down model, program model, situation model, knowledge base — and "experiments show that programmers switch between all three comprehension models"; a recognized beacon during bottom-up reading triggers a jump to top-down hypothesis checking, and unrecognized code triggers a drop back to bottom-up.
- What happened: the integrated model is the standard textbook account. It describes; it has not driven tool design much (see §9).
- Implication: there is no single "zoom level" a person works at. A tool that forces a top-down path (app → areas → blobs → functions) fits only the case where the reader already has the domain knowledge; a reader who lacks it needs to start from a concrete statement and build up. Support jumping between levels at any moment, in both directions.

### 1.2 Top-down: hypotheses and beacons

**Brooks, R. (1983). "Towards a theory of the comprehension of computer programs." Int. J. Man-Machine Studies 18(6), 543–554.** DOI 10.1016/S0020-7373(83)80031-5 **[S: von Mayrhauser & Vans 1995; Siegmund 2016]**

- What: comprehension as reconstructing the mapping from the problem domain to the code through a hierarchy of hypotheses, verified by scanning for *beacons* — recognizable cues that signal a structure or operation.
- Evidence: theoretical paper; the summary above is confirmed in both secondary sources. Siegmund (2016) restates: programmers familiar with the domain use top-down comprehension and "look for beacons"; without domain knowledge they fall back to bottom-up, which is slower.
- Implication: what a reader sees first should be beacons in the *problem* vocabulary (what the user does, what the system promises), because hypotheses are generated from domain knowledge. A blob named after a handler function is a beacon only for the person who wrote it.

**Wiedenbeck, S. (1986). "Beacons in computer program comprehension." Int. J. Man-Machine Studies 25(6), 697–709.** DOI 10.1016/S0020-7373(86)80083-9 **[U]**

- From memory: experienced programmers recalled beacon lines (the classic example is the swap inside a sort) much better than other lines; novices did not. A follow-up showed that a misplaced beacon makes experts mis-identify what a program does.
- Implication, if the memory holds: beacons work fast and can mislead fast. A generated label that looks like a known pattern but is wrong will be believed. See also Ko et al. 2006 on misleading names (§3.2), which is verified.

**Soloway, E. & Ehrlich, K. (1984). "Empirical studies of programming knowledge." IEEE TSE SE-10(5), 595–609.** DOI 10.1109/TSE.1984.5010283 **[S: von Mayrhauser & Vans 1995 for the model; the experiment details are U]**

- What: experts hold *programming plans* (stereotyped action sequences) and *rules of discourse* (conventions such as "a variable is updated the same way it is initialized").
- Evidence [U]: from memory, experts' advantage over novices shrank sharply on programs that violated the conventions. Siegmund 2016 confirms the related claim that experts become as slow as beginners when coding conventions are broken.
- Implication: AI-written code that is "unplan-like" (correct but unconventional) removes the expert's speed advantage. Roehm et al. found the same in the field: standards and consistent naming help (12 of 28), cryptic names hurt (10 of 28). The tool should flag where code departs from the project's own conventions, because that is where a reader's inference will be wrong.

**Letovsky, S. & Soloway, E. (1986). "Delocalized plans and program comprehension." IEEE Software 3(3), 41–49.** DOI 10.1109/MS.1986.233414 **[U]**

- From memory: when the code that realizes one intention is scattered across non-adjacent places, maintainers form a wrong understanding from the part they happen to read.
- Implication: this is the oldest statement of why a per-feature grouping (the blob idea) is useful, and why "the diff inside the blob" can still mislead if a change touches a plan that spans blobs.

### 1.3 Bottom-up: program model before situation model

**Pennington, N. (1987). "Stimulus structures and mental representations in expert comprehension of computer programs." Cognitive Psychology 19, 295–341.** DOI 10.1016/0010-0285(87)90007-7; tech report https://apps.dtic.mil/sti/pdfs/ADA179392.pdf **[A + S: von Mayrhauser & Vans 1995]**

- What: 80 professional programmers tested on comprehension and recognition of short programs. Asks whether procedural (control-flow) or functional (goal) relations dominate the mental representation.
- Evidence: when code is completely new, the first representation built is the *program model* — a control-flow abstraction of what the code does, statement by statement. The *situation model* (data flow and function in terms of real-world objects) is built afterwards, by cross-referencing the program model with domain knowledge. A second study suggests the task changes which relations dominate later.
- Not confirmed: the often-repeated claim that the best comprehenders were those who cross-referenced program and domain worlds comes from a companion 1987 paper I could not fetch. **[U]**
- Limits noted by later authors: short procedural programs; the macro-structure of long programs is not addressed.
- Implication: data flow and "what this means in the real world" are the *late and hard* part of understanding new code; control flow comes first and comes cheaper. A map of calls gives people the part they would get anyway. The state/ownership pain in the pilot is the situation-model gap Pennington described.

### 1.4 Knowledge, questions and conjectures

**Letovsky, S. (1987). "Cognitive processes in program comprehension." J. Systems and Software 7(4), 325–339.** DOI 10.1016/0164-1212(87)90032-X **[S: von Mayrhauser & Vans 1995; Sillito et al. 2006]**

- What: programmers as opportunistic processors with a knowledge base, a mental model and an assimilation process that runs top-down or bottom-up as cues allow. He catalogued questions (why, how, what, whether, discrepancy) and conjectures from think-aloud protocols; Sillito et al. cite it as one of the few earlier question taxonomies.
- Implication: "why" and "how" questions run in opposite directions (why = up toward purpose, how = down toward mechanism). Zoom levels map to this only if each level states purpose going up and mechanism going down, not just containment.

### 1.5 Systematic versus as-needed

**Littman, D. C., Pinto, J., Letovsky, S. & Soloway, E. (1987). "Mental models and software maintenance." J. Systems and Software 7(4), 341–355** (first presented at Empirical Studies of Programmers, 1986). DOI 10.1016/0164-1212(87)90033-1 **[S: several concurring secondary summaries]**

- What: videotaped experienced programmers adding a feature to a small personnel-database program.
- Evidence: two strategies. *Systematic* readers traced data and control flow through the whole program and learned how components interact causally; *as-needed* readers looked only at what seemed relevant. Systematic readers made correct modifications; as-needed readers did not, because they missed interactions. Later reviewers add the obvious caveat that the systematic strategy is impractical for large programs. Exact participant counts **[U]**.
- Implication: this is the direct ancestor of the pilot's "sort order reversed, 22 tests green". The failure mode of working as-needed is missed interactions. A tool for as-needed readers must push the *causal* knowledge to them — what else depends on the thing being changed — because they will not go and gather it.

**Singer, J. & Lethbridge, T. (1998). "Just-in-time comprehension vs. the full-coverage strategy." Position paper, Workshop on Empirical Studies of Software Maintenance.** https://www.site.uottawa.ca/~tcl/papers/WESS/WESS98SingerLethbridge.pdf **[P]**

- What: one engineer at a large telecom company followed for two years from his first day, with interviews every one to six weeks and "maps" of his current conception of the system.
- Evidence: for routine maintenance he understood "only that portion of the code that was necessary for solving the current problem" and the partial model "tended to be forgotten" afterwards. For new feature work he tried to understand how everything fits. Same person, both strategies: "What determines usage is not 'SE-type,' but rather SE goal."
- Implication: design for two modes. Bug-fix mode wants the smallest sufficient slice and expects to forget it. Feature mode wants the interactions. One map that tries to serve both serves neither; and whatever is learned in the first mode needs to be re-derivable in seconds next time, since it will not be remembered.

**Robillard, M. P., Coelho, W. & Murphy, G. C. (2004). "How effective developers investigate source code: an exploratory study." IEEE TSE 30(12), 889–903.** https://www.st.cs.uni-saarland.de/edu/empirical-se/2006/PDFs/robillard04.pdf (DOI 10.1109/TSE.2004.101) **[P]**

- What: five developers, one change task on a medium-sized open-source system (jEdit), detailed qualitative comparison of successful and unsuccessful subjects.
- Evidence: successful subjects were methodical (planned, used cross-reference and keyword searches, recorded findings); unsuccessful ones were opportunistic, examined few methods, and relied on scrolling and guessing. The methodical approach "did not lead to a longer time". Reports "inattention blindness": developers skimming code did not see relevant methods that were on screen.
- Implication: skimming a view is not the same as seeing what is in it. If something matters for the current task the tool has to point at it; putting it somewhere visible on a map is not enough.

### 1.6 Roles of variables

**Sajaniemi, J. (2002). "An empirical analysis of roles of variables in novice-level procedural programs." IEEE Symposia on Human Centric Computing Languages and Environments, 37–39.** DOI 10.1109/HCC.2002.1046340 **[U]**

- From memory: a small fixed vocabulary of about ten roles (stepper, most-recent holder, gatherer, one-way flag, fixed value, and so on) describes nearly all variables in novice-level programs, and teaching the roles improved students' program comprehension in a later classroom experiment (Sajaniemi & Kuittinen 2005).
- Status: an education result; not, as far as I know, carried into professional tools.
- Implication: the idea that transfers is a *small, closed vocabulary for the behaviour of state*. The same could be done one level up for application state: a fixed handful of kinds (per-request, per-session in browser, per-process in server memory, persisted on disk, derived cache) with one glyph each. That is a legend people can learn once.

### 1.7 Expertise

**LaToza, T. D., Garlan, D., Herbsleb, J. D. & Myers, B. A. (2007). "Program comprehension as fact finding." ESEC/FSE 2007.** https://people.cs.gmu.edu/~tlatoza/papers/fse2007.pdf (DOI 10.1145/1287624.1287675) **[P: abstract]**

- What: 13 developers (3 "experts", 10 "novices", 0–10.5 years in industry) spent 3 hours understanding and changing the design of a 54 KLOC open-source application.
- Evidence: participants worked by "seeking, learning, critiquing, explaining, proposing, and implementing facts about the code such as 'getFoldLevel has effects'". Experts explained the root cause of the design problem and fixed it; novices fixed symptoms. "Experts did not read more methods but also did not visit some methods novices wasted time understanding."
- Implication: the unit of understanding is a *fact* about behaviour ("X has effects", "Y is only written here"), not a node or an edge. A view is useful to the extent a person can read a fact off it. And the expert advantage is knowing what to skip, so the tool's job for a non-expert is to mark what is skippable.

---

## 2. How developers spend their time (field measurements)

**Xia, X., Bao, L., Lo, D., Xing, Z., Hassan, A. E. & Li, S. (2018). "Measuring program comprehension: a large-scale field study with professionals." IEEE TSE 44(10), 951–976.** https://xin-xia.github.io/publication/TSE17.pdf (DOI 10.1109/TSE.2017.2734091) **[P]**

- What: instrumented 78 professional developers on 7 real projects at two large IT companies in China for two weeks each, 3,148 working hours, across IDE, browser and document editors.
- Evidence: 57.62% of time on comprehension, 23.96% navigation, 13.40% other, 5.02% editing; projects ranged from 51.80% to 64.05%. Senior developers spent significantly less of their time on comprehension than juniors; maintenance-phase projects more than development-phase. Of 200 comprehension sessions longer than 20 minutes, the labelled causes were: no or insufficient comments 46%, meaningless names 38%, very long classes/methods 32%, inconsistent style 21%, navigating inheritance hierarchies 19% (IDE); query refinement and browsing many search results 42% (browser); missing or ambiguous documents 40%.
- Caveat: "comprehension" here is inferred from interaction events (roughly, time not classified as navigating or editing), following Minelli's scheme. It is an upper bound that includes thinking, reading the web, and idle staring.
- Implication: the long sessions are caused by missing intent (comments, names, documents) and by search, not by missing diagrams. This is the strongest quantitative argument that the tool's value lies in supplying intent and location.

**Minelli, R., Mocci, A. & Lanza, M. (2015). "I know what you did last summer: an investigation of how developers spend their time." ICPC 2015, 25–35.** https://sonar.ch/documents/328164/files/Mine2015b.pdf (DOI 10.1109/ICPC.2015.12) **[P]**

- What: about 740 sessions by 18 developers in the Pharo IDE, 200 hours, 5 million IDE events.
- Evidence: understanding about 70% (individuals ranged 41%–94%), interacting with the IDE's own user interface about 14%, outside the IDE about 8%, editing about 5%, navigation about 4%. The authors stress that the "understanding" figure is whatever time is left between recorded events.
- Implication: 14% of time spent arranging windows is a warning for any tool that adds a canvas to arrange. And the 70% figure should not be quoted as "70% of time is reading code".

**Ko, A. J., Myers, B. A., Coblenz, M. J. & Aung, H. H. (2006). "An exploratory study of how developers seek, relate, and collect relevant information during software maintenance tasks." IEEE TSE 32(12), 971–987.** https://faculty.washington.edu/ajko/papers/Ko2006SeekRelateCollect.pdf (DOI 10.1109/TSE.2006.116) — see §3.2 for detail. **[P]** Headline: 35% of time on the mechanics of navigation.

**Maalej, W., Tiarks, R., Roehm, T. & Koschke, R. (2014). "On the comprehension of program comprehension." ACM TOSEM 23(4).** DOI 10.1145/2622669; review at https://neverworkintheory.org/2015/02/13/on-comprehension-of-program-comprehension.html **[A + S]** — journal extension of Roehm et al. (§4.5): the 28-developer observation plus an online survey with 1,477 respondents. Abstract-level findings: developers follow pragmatic, context-dependent strategies, try to avoid comprehension, take the end-user's view by inspecting the user interface; face-to-face is preferred for getting knowledge; "Our results reveal a gap between research and practice" — no use of comprehension tools was observed and developers seemed unaware of them. I did not read the full text; the per-finding numbers of the survey are not confirmed.

---

## 3. Information needs: what developers ask

### 3.1 The 44 questions

**Sillito, J., Murphy, G. C. & De Volder, K. (2006). "Questions programmers ask during software evolution tasks." FSE 2006, 23–34.** https://www.cs.ubc.ca/~murphy/papers/other/asking-answering-fse06.pdf (DOI 10.1145/1181775.1181779). Journal version: "Asking and answering questions during a programming change task", IEEE TSE 34(4), 2008, DOI 10.1109/TSE.2008.26. **[P for the FSE paper]**

- What: two qualitative studies. Study 1: 9 newcomers (graduate students, several with industry experience) in pairs, 12 sessions of 45 minutes on real ArgoUML issues. Study 2: 16 industrial programmers, 30 minutes each, on their own tasks in their own code bases (some over a million lines).
- Evidence: 44 kinds of questions in four categories:
  1. **Finding initial focus points — 5 questions.** For example "Which type represents this domain concept or this UI element or action?", "Where in the code is the text in this error message or UI element?", "Is there a precedent or exemplar for this?".
  2. **Building on those points — 15.** Types, callers, where instances are created, what data is modified.
  3. **Understanding a subgraph — 13.** For example "How is this feature or concern (object ownership, UI control, …) implemented?", "What is the 'correct' way to use or access this data structure?", "How does this data structure look at runtime?", "Why isn't control reaching this point in the code?", "Under what circumstances is this method called or exception thrown?".
  4. **Questions over groups of subgraphs — 11.** Differences between cases, mapping between UI types and model types, "What will be the total impact of this change?".
- Newcomers versus experienced: of the sessions that featured category 1 questions, 75% were from the newcomer study; categories 2 and 3 were 67% newcomer; category 4 was split evenly (48% / 52%). Finding a starting point is the newcomer's problem; cross-cutting impact questions never go away.
- Tool finding: "most tools support only relatively low-level questions … about one entity and type of connection", several tools were needed per higher-level question, and "None of the tools used by our participants helped with this refinement or helped maintain the context of the higher-level question being asked." One expert spent most of a session failing to find how to get one value out of a data structure: "You go down a path to try to find out some information and it leads to a dead end and you got to start all over again."
- What happened: the catalogue became the standard yardstick for comprehension tools; the gap it names (questions over groups, keeping the higher-level question in view) is still mostly open in mainstream IDEs.
- Implication: (a) the pilot's "retrieval is separate" finding is category 1, and the paper tells us what category 1 queries look like: a domain concept, a UI element, an action, a visible string. Those are the things to index. (b) A blob is a "subgraph"; that is category 3, which is a real level of the taxonomy. (c) The durable, experience-proof need is category 4 — compare two cases, map UI to model, total impact of a change. That is where a tool can beat a senior developer's memory.

### 3.2 Seek, relate, collect

**Ko, Myers, Coblenz & Aung (2006)**, cited above. **[P]**

- What: 31 Java developers recruited, analysis focused on the 10 most experienced; each used Eclipse for 70 minutes on five tasks (two bug fixes, three enhancements) in an unfamiliar ~500-line Java paint program, with interruptions; every action transcribed from screen recordings.
- Evidence:
  - Time: about a fifth reading code, a fifth editing, a quarter on textual search and dependency navigation, a tenth testing. Recovering context, iterating through search results, returning from navigations and moving between indirect dependencies took on average 19 minutes, "35 percent of the time not spent answering interruptions".
  - Search failure: "An average of 88 percent (±11) of developers' searches led to nothing of later use in the task." Failed searches were partly responsible for "25 (±9) minutes of their time (about 36 percent) spent inspecting irrelevant code." Eight of nine developers on one bug searched for "paint", landed on a method that was not responsible, and stayed there. The paper names the cause: "That no one identifier in the code could fully represent the code's purpose is generally called the vocabulary problem."
  - Misleading names: half the developers on one task first inspected a class called `PencilPaint` when the relevant code was in the generically named `PaintWindow`.
  - Navigation: 58% of navigations followed direct dependencies and 42% indirect ones (for example from a variable's use to the method that computed its latest value). 27% of direct-dependency navigations returned to code recently left; the editor's "back" rarely helped "because developers rarely went directly back to the most recent location, but to some less recent location", and each return cost about 9 seconds of visual search.
  - Collecting: developers stored what they had found "in the interactive state of Eclipse's package explorer, file tabs, and scroll bars" and lost it when those were reused.
- Model: seek (find a starting point from cues) → relate (follow dependencies out from it) → collect (keep what is needed), grounded in information foraging.

**Ko, A. J., Myers, B. A., Coblenz, M. & Aung, H. H. (2025). "A retrospective on how developers seek, relate, and collect information about code." IEEE TSE (retrospective series).** https://faculty.washington.edu/ajko/papers/Ko2025SeekRetrospective.pdf **[P]**

- What the authors say held up: developers build a fuzzy "working set" of possibly relevant code, not a precise slice (contra Weiser 1982); navigation is central and returning to earlier places is poorly supported; "variation is mostly shaped by early choices in a task about what to attend to" and that variation "largely explained variation in productivity and success".
- What happened to the ideas: the working-set idea led directly to Code Bubbles, Jasper and Microsoft's Debugger Canvas; back/forward buttons are now universal. Yet "Despite 20 years of improvements since 2004, programmers still spend a large amount of time navigating" (they cite Xia's 24%). Fritz et al. (FSE 2014) found different developers build significantly different contexts for the same task, 73% of context elements were structurally connected, and 9 of 12 participants ran a text search within their first eight steps.
- On LLMs: results are "wrong often enough that they put even greater pressure on program comprehension".
- Implication: the first minute decides the session. If the first query lands in the wrong place the person stays there (36% of time on irrelevant code). A tool earns its keep by making the *first* landing right, and by holding the working set so that going back is free.

### 3.3 Needs in a real team

**Ko, A. J., DeLine, R. & Venolia, G. (2007). "Information needs in collocated software development teams." ICSE 2007, 344–353.** https://faculty.washington.edu/ajko/papers/Ko2007InformationNeeds.pdf (DOI 10.1109/ICSE.2007.45) **[P; the PDF's digits did not extract as text, so the numbers below were recovered by OCR of the page images and should be spot-checked before being quoted publicly]**

- What: 17 developers at Microsoft observed for about 90 minutes each (25 hours), every information-seeking event logged; plus a survey of 42 developers (of 550 contacted). 21 information types.
- Evidence:
  - Most frequently sought and obtained: "did I make any mistakes in my new code?" and "what have my coworkers been doing?".
  - Most often unsatisfied (deferred or abandoned), with maximum observed search time: **What code caused this program state? 61%, 21 min**; Why was the code implemented this way? 44%, 21 min; In what situations does this failure occur? 41%, 49 min; What code could have caused this behavior? 36%, 17 min; How have the resources I depend on changed? 24%, 9 min; What is the program supposed to do? 15%, 21 min.
  - "Coworkers were the most frequent source of information." Design knowledge "was only in coworkers' heads"; coworkers were most consulted on "What are the implications of this change?" (13 times), "What is the program supposed to do?" (9), "Is this problem worth fixing?" (12), "In what situations does this failure occur?" (8).
  - 11 of the 17 teams were in a bug-fixing phase, which the authors say inflates the debugging items.
- Implication: with AI-written code there is no coworker to ask. The three things people went to coworkers for — what it is supposed to do, why it is this way, what a change implies — are exactly what the tool must hold, and the AI session transcript is the only place the first two were ever written down.

**LaToza, T. D., Venolia, G. & DeLine, R. (2006). "Maintaining mental models: a study of developer work habits." ICSE 2006, 492–501.** https://www.st.cs.uni-saarland.de/edu/empirical-se/2006/PDFs/latoza06.pdf (DOI 10.1145/1134285.1134355) **[P]**

- What: two surveys and eleven interviews of Microsoft developers.
- Evidence: share of respondents agreeing each is a serious problem — understanding the rationale behind a piece of code 66% (the top code-understanding problem); being aware of changes to code elsewhere that impact my code 61%; understanding the history of a piece of code 51%; understanding who owns a piece of code 50%; understanding code someone else wrote 56%; understanding the impact of changes I make on code elsewhere 55%; understanding code that I wrote a while ago 17%. On rationale specifically: 82% agree it takes a lot of effort to understand "why the code is implemented the way it is", 73% "whether the code was written as a temporary workaround", 69% "how it works", 62% "what it's trying to accomplish". Developers "go to great lengths to create and maintain a mental model of the code" and "avoid using explicit, written repositories of code-related knowledge in design documents or email when possible, preferring to explore the code directly and, when that fails, talk with their teammates." Design documents were "seldom read later and almost never kept up-to-date".
- Implication: "why" outranks "how it works" and "what it does". Understanding your own old code is rated a problem by 17%; understanding someone else's by 56% — AI-written code is someone else's code that you nominally authored, so expect the 56% experience with the 17% expectation.

**LaToza, T. D. & Myers, B. A. (2010). "Hard-to-answer questions about code." PLATEAU 2010.** DOI 10.1145/1937117.1937125; authors' slides https://ecs.wgtn.ac.nz/foswiki/pub/Events/PLATEAU/2010Program/plateau10-latoza-slides.pdf **[A: slides]**

- What: 179 professional developers at Microsoft answered "What hard-to-answer questions about code have you recently asked?"; 371 reported questions clustered into 94 distinct questions in 21 categories. Counts are reports, not frequencies.
- Evidence (reports per category): Rationale 42 (why was it done this way 14; why wasn't it done this other way 15; was this intentional, accidental or a hack 9); Intent and implementation 32 (what does this do in this case 16; what is the intent 12); Debugging 26 (**how did this runtime state occur 12**); Refactoring 25; History 23; Implications 21 (all one question, "what are the implications of this change for API clients, security, concurrency, performance…"); Testing 20; Implementing 19; Control flow 19 (in what situations or user scenarios is this called; what are the possible actual methods called by dynamic dispatch here 6; how do calls flow across process boundaries); Contracts 17 (what is responsible for updating this field; correct order for calling or initializing); Performance 16; Policies 15 (including **"How is the allocation lifetime of this object maintained?" 3**); Type relationships 15 (including composition and *ownership* relationships); Data flow 14 (what is the original source of this data; what code directly or indirectly uses this data 5; where can this global variable be changed); Location 13 (where is this functionality implemented 5; is this functionality already implemented 5); Architecture 11; Concurrency 9.
- Conclusions on the slides: "No dominant hard question"; "Rationale questions both most frequently reported and unaddressed by research".
- Implication: location is 13 reports of 371. Among experienced developers in their own codebases, *where* is a small problem; *why*, *what happens in this case*, *how did this state come about* and *what does my change break* are the big ones. The map addresses the smallest of them. For newcomers the balance shifts toward location (Sillito's 75%), which is the tool's first-minute job, but it cannot be its whole job.

### 3.4 Reachability questions

**LaToza, T. D. & Myers, B. A. (2010). "Developers ask reachability questions." ICSE 2010, 185–194.** https://memphis-cs.github.io/comp-7085-8085-2012-fall/papers/LaToza2010ICSE.pdf (DOI 10.1145/1806799.1806829) **[P]**

- Definition: "A reachability question is a search across feasible paths through a program for target statements matching search criteria." Upstream (what leads here) or downstream (what follows from here).
- Evidence, three studies, "over 470 developers and over 70 hours of direct observations":
  1. Lab: 13 developers, two 1.5-hour design-level changes to jEdit. 68% of time investigating (22% debugger, 46% reading and following calls), 14% editing. "Half of all changes developers implemented contained a bug." For half of the defective changes (8) the bug traced to a reachability question — 75% a false assumption the developer made, 25% a question explicitly asked and not answered.
  2. Survey: 460 Microsoft developers rated 12 questions. They ask more than 9 of them a day on average; 82% rated at least one at least somewhat hard, 29% at least one very hard. "Both the most frequent and hardest to answer question was 'What are the implications of this change?'" — half ask it at least twice a day, 63% find it at least somewhat hard. Neither professional experience nor time in the codebase made the questions less frequent or easier (correlations between −.01 and −.07, not significant).
  3. Field: 17 developers; 9 of the 10 longest activities involved reachability questions; a single question often took tens of minutes.
- Why existing tools fail: one developer wanted "all of the events that cause this guy to get updated". The update sat behind an event bus onto which dozens of methods posted; a call-graph tool showed all of them. Unable to answer, he guessed, implemented, tested, "before learning the change would never work".
- What happened: the authors built REACHER, which searches along control flow and draws only the matching paths. **LaToza & Myers (2011), "Visualizing call graphs", VL/HCC 2011**, https://people.cs.gmu.edu/~tlatoza/papers/vlhcc2011.pdf **[P: abstract]**: 12 participants answering control-flow questions were "over 5 times more successful in significantly less time" than with Eclipse. It stayed a research prototype. LaToza's 2020 retrospective notes that the adjacent idea of stepping backward did reach products (Visual Studio time-travel debugging).
- Implication: this is the closest prior work to the blob-and-edge map, and its lesson is specific. Showing reachable code is not the help; the help is *searching along paths for statements that match a criterion and showing only those paths* ("everything upstream that causes this field to be written", "everything downstream of this handler that touches disk"). And static call edges are wrong exactly where it matters: event buses, callbacks, dynamic dispatch, framework wiring.

### 3.5 What professionals do, observed

**Roehm, T., Tiarks, R., Koschke, R. & Maalej, W. (2012). "How do professional developers comprehend software?" ICSE 2012, 255–265.** https://memphis-cs.github.io/comp-7085-8085-2012-fall/papers/Roehm2012ICSE.pdf (DOI 10.1109/ICSE.2012.6227188) **[P]**

- What: 28 professional developers at 7 companies (Germany and Spain) observed for 45 minutes on their real tasks, then interviewed. Only observations reported independently in at least two sessions by two observers are included.
- Evidence (participants, companies):
  - S1 recurring, structured strategy that depends on context — 26, 7
  - S2 problem → solution → test work pattern — 18, 5
  - S3 **interact with the user interface to test expected behaviour and to find starting points** — 17, 5
  - S4 debug the application to get runtime information — 16, 5
  - S5 **clone to avoid comprehension** — 14, 6
  - S6 pick a starting point and filter irrelevant code from experience — 10, 5
  - S7 establish and test hypotheses — 9, 5
  - S8 take temporary notes — 9, 4
  - I1 **source code is more trusted than documentation** — 21, 6
  - I2 communication is preferred over documentation — 17, 5
  - I3 standards help — 12, 6; I4 cryptic names hurt — 10, 6
  - I5 rationale and intended usage are important but rare — 10, 5
  - I6 real usage scenarios are useful but rare — 5, 4
  - T1 **dedicated program comprehension tools are not used — 28, 7**: "we did not observe any usage of special program comprehension tools such as visualization, concept location, or software metric tools."
  - T2 standalone tools used alongside the IDE even where the IDE has the feature — 5, 4; T4 standard IDE features unknown — one developer with 6 years of Eclipse found usages of a constant by renaming it and reading the compiler errors.
  - Hypothesis 7: "Developers usually want to get their tasks done rather than comprehend software."
- What happened: Distinguished Paper; it is the reference for the research–practice gap and is repeated in Maalej 2014 and Siegmund 2016.
- Implication: three direct ones. (1) The user interface of the running app is how professionals find starting points; the map's top level should be the app's visible behaviour, and "click the thing in the app → land on its code" beats any search box. (2) A separate comprehension tool starts from an adoption rate of zero in this sample. (3) People will clone or patch around code they do not understand rather than study it; for AI-written code the equivalent is re-prompting. The tool competes with "ask the AI to change it and see", not with careful reading.

**Piorkowski, D., Fleming, S. D., Scaffidi, C., Burnett, M., Kwan, I., Henley, A. Z., Macbeth, J., Hill, C. & Horvath, A. (2015). "To fix or to learn? How production bias affects developers' information foraging during debugging." ICSME 2015.** https://austinhenley.com/pubs/Piorkowski2015ICSME_FixVsLearn.pdf **[P: abstract]**

- What: 11 participants, half told to fix a bug, half told to learn enough to help someone else fix it.
- Evidence: "Despite the subtlety of difference between their tasks, participants foraged remarkably differently" — different kinds of patches, different information, different tactics that succeeded. Frames developers' reluctance to learn as Carroll's *production bias*.
- Implication: the pilot's goal 2 (understand a decision) and goal 3 (own the next edit) are different foraging tasks and will need different views. A study that gives a "find X" task measures neither.

**Tao, Y., Dang, Y., Xie, T., Zhang, D. & Kim, S. (2012). "How do software engineers understand code changes? An exploratory study in industry." FSE 2012.** https://www.microsoft.com/en-us/research/publication/how-do-software-engineers-understand-code-changes-an-exploratory-study-in-industry/ (DOI 10.1145/2393596.2393656) **[A]**

- What: large survey and interviews at Microsoft on understanding changes.
- Evidence (abstract): understanding changes is indispensable daily work; engineers have difficulty obtaining a change's *completeness*, *consistency*, and "especially the risk imposed by it on other software components"; composite changes would be easier to understand decomposed into sub-changes aligned with individual issues, which tools do not do. Per-item percentages not confirmed.
- Implication: for "understand a consequential change", a diff drawn inside a blob shows what changed. The reported unmet needs are whether it is complete, whether it is consistent with the rest, and what it puts at risk. Replaying an AI session step by step is a natural way to decompose a composite change; the risk part is not addressed by replay.

---

## 4. Information foraging theory applied to code

**Lawrance, J., Bogart, C., Burnett, M., Bellamy, R., Rector, K. & Fleming, S. D. (2013). "How programmers debug, revisited: an information foraging theory perspective." IEEE TSE 39(2), 197–215.** https://web.engr.oregonstate.edu/~burnett/Reprints/TSE-IFT-2013-asprinted.pdf (DOI 10.1109/TSE.2010.111) **[P]**

- What: theory that navigation during debugging is scent-following through a topology of linked patches, "without reference to mental states such as hypotheses". Ten professional programmers debugging RSSOwl (193 class files) in Eclipse, thinking aloud.
- Evidence: participants verbalized scent-following far more than hypotheses — "mean of 4.14 times as many scents as hypotheses", true for every participant on both bugs (p < .000004). An executable model (PFIS: word similarity between the bug report and code, spread along the link topology) predicted where people navigated better than variants without scent; in the best case recall approached 100% at a 25–30% false-positive rate.
- Implication: people in unfamiliar code are not mostly reasoning; they are following word cues. The predictor that worked was "words of the task description × link structure". That is an implementable ranking for "where should this person look next", with the task prompt playing the part of the bug report.

**Piorkowski, D., Fleming, S. D., Kwan, I., Burnett, M., Scaffidi, C., Bellamy, R. & Jordahl, J. (2013). "The whats and hows of programmers' foraging diets." CHI 2013, 3063–3072.** DOI 10.1145/2470654.2466418; record https://digitalcommons.memphis.edu/facpubs/3264 **[A]** — 9 professional developers debugging: 50% of their time was foraging; 58% of foraging fell into distinct "dietary" patterns; strategies leaned toward *enrichment* (reshaping the environment by searching and arranging) more than expected.

**Piorkowski, D., Henley, A. Z., Nabi, T., Fleming, S. D., Scaffidi, C. & Burnett, M. (2016). "Foraging and navigations, fundamentally: developers' predictions of value and cost." FSE 2016, 97–108.** DOI 10.1145/2950290.2950302; record https://digitalcommons.memphis.edu/facpubs/2831 **[A]**

- Evidence: "Over 50% of developers' navigation choices produced less value than they had predicted and nearly 40% cost more than they had predicted." The authors turn this into an open-problems agenda: nobody knows how to give developers accurate value and cost estimates before they navigate.
- Implication: every link the tool draws is a promise of value. The design question for each edge and each blob is "what can the person tell about what is on the other side, and how long it will take, *before* going there?". A preview that answers that is worth more than another edge.

**Fleming, S. D., Scaffidi, C., Piorkowski, D., Burnett, M., Bellamy, R., Lawrance, J. & Kwan, I. (2013). "An information foraging theory perspective on tools for debugging, refactoring, and reuse tasks." ACM TOSEM 22(2).** DOI 10.1145/2430545.2430551; record https://digitalcommons.memphis.edu/facpubs/2490 **[A]** — uses the theory to explain why certain existing tools worked and to extract design patterns shared by them. I confirmed only the abstract; the individual patterns are **[U]**. A practitioner summary by one of the group is at https://austinhenley.com/blog/informationforaging.html **[P]**: patches, links with cost, cues, and three moves (forage within a patch, move between patches, enrich the environment).

What the theory predicts about tools, taken together:

- Cue quality decides success. Bad cues (misleading names) are worse than no cues.
- Reducing between-patch cost matters as much as improving the patch.
- People will leave a patch (your view) the moment another patch (their editor) has stronger scent for the current goal. The pilot observed exactly this.
- A tool is an *enrichment* device: its value is in creating a better patch (a gathered working set), not in being a place to stay.

---

## 5. Concept and feature location; the vocabulary problem

**Furnas, G. W., Landauer, T. K., Gomez, L. M. & Dumais, S. T. (1987). "The vocabulary problem in human-system communication." Communications of the ACM 30(11), 964–971.** DOI 10.1145/32206.32212 **[A]**

- Evidence: across five application domains the probability that two people choose the same word for the same thing was below 0.20; a design with a single designer-chosen name per object fails 80–90% of the time in common situations. The paper's remedy is many aliases per object (the size of the gain is **[U]**).
- What happened: it is the root citation for query expansion and, in software, for every concept-location paper. Ko et al. 2006 and Dit et al. 2013 both invoke it by name.
- Implication: the pilot's "visitor" example is the canonical case, not an edge case. One label per blob guarantees most queries miss. Each place needs many names: the identifiers, the visible UI strings, the route, the words in the prompt that created it, the words in tests and commit messages, and synonyms.

**Dit, B., Revelle, M., Gethers, M. & Poshyvanyk, D. (2013). "Feature location in source code: a taxonomy and survey." J. Software: Evolution and Process 25(1), 53–95.** https://www.cs.wm.edu/~denys/pubs/JSME-FL-SurveyCRCV1.pdf (DOI 10.1002/smr.567) **[P]**

- What: systematic survey of 89 articles from 25 venues, classified on nine dimensions; types of analysis are textual, static, dynamic, and combinations.
- Evidence: feature location "is one of the most frequent maintenance activities" because every change begins with it (Rajlich's incremental change: concept location, then impact analysis). Textual techniques dominate; they are "not very precise because of the vocabulary problem [Furnas'87]; the chances of a programmer choosing query terms that matches the vocabulary of unfamiliar source code are relatively low", and "the quality of feature location is heavily tied to the quality of the source code naming conventions and/or the user-issued query". **Software reconnaissance** (Wilde & Scully 1995; Wilde et al. 1992) is the earliest dynamic technique: run scenarios that exercise the feature and scenarios that do not, and keep the code that appears only in the first set. It was "useful in indicating small portions of code where developers should look", gives "a very good starting point" but not the whole feature, depends on scenario quality, and cannot find features that are always active. On the field as a whole: evaluations are mostly on a few reused datasets, "there is no de facto benchmark", and programmer agreement on which elements belong to a feature "has been shown to be low in some cases".
- What happened: decades of technique papers, little adoption (Damevski below).
- Implication: the classical answer to "the word is not in the source" is to locate by *behaviour*: do the thing, see what ran. An AI coding session is a recorded sequence of scenarios with intent attached — the prompt says what the feature is, the edits and test runs say where it is. That is software reconnaissance with labels for free, and it sidesteps the vocabulary problem instead of fighting it.

**Wang, J., Peng, X., Xing, Z. & Zhao, W. (2011). "An exploratory study of feature location process: distinct phases, recurring patterns, and elementary actions." ICSM 2011, 213–222.** DOI 10.1109/ICSM.2011.6080788 **[A/S]** — manual feature location has phases (find entry points by search; expand; validate; document), recurring patterns and elementary actions. The 2013 journal version reports that teaching the phases and patterns to junior developers improved their performance.

**Krüger, J., Berger, T. & Leich, T. (2018). "Features and how to find them: a survey of manual feature location." In Software Engineering for Variability Intensive Systems, CRC Press.** https://www.cse.chalmers.se/~bergert/paper/2018-sevis-manual_fl.pdf **[P]**

- What: literature review; only seven empirical studies of how people locate features by hand.
- Evidence: developers "usually start with simple search queries, including single keywords that are later refined"; hits serve as *seeds* that are then expanded. Simple search is fast and unreliable. Experts are different: Jordan et al. (2015; an observation of two expert engineers in industry, so a small sample) found that for developers familiar with the system "only 29% of the investigated searches" were unsuccessful, and that experts build queries from the system's conventions. "There are no reliable findings about the efforts and performance" of manual feature location; automated techniques "typically require significant adjustments to the particular system and often fall short in their accuracy".
- Implication: 88% failure for newcomers (Ko) versus 29% for people who know the conventions. What the expert has is the naming conventions and the seed locations. A legend of the project's conventions plus a set of known-good seeds per feature is the transferable part of expertise.

**Damevski, K., Shepherd, D. & Pollock, L. (2016). "A field study of how developers locate features in source code." Empirical Software Engineering 21(2).** https://sites.udel.edu/se-research/2016/03/16/a-field-study-of-how-developers-locate-features-in-source-code/ **[A]** — IDE activity of 67 professionals for about a month plus usage of an information-retrieval code search tool by nearly 600 developers. Findings: developers need help writing better queries; niche code search tools are not adopted; tools must support both lookup and exploratory queries; search, structured navigation and debugging need to be integrated.

**Sadowski, C., Stolee, K. T. & Elbaum, S. (2015). "How developers search for code: a case study." ESEC/FSE 2015, 191–201.** https://research.google/pubs/how-developers-search-for-code-a-case-study/ (DOI 10.1145/2786805.2786855) **[P]**

- What: 27 Google developers over two weeks; 396 in-the-moment survey responses plus search logs.
- Evidence: on average five search sessions and 12 queries per workday. Why they searched: example code (how) 33.5%; exploring or reading code (what) 26%; code location (where) 16%, of which "reachability" such as where a class is instantiated 8.5%; determining impact (why something fails, side effects of a proposed change) 16%; who/when 8.5%. Queries are usually scoped and target code the developer is already "somewhat familiar" with.

**Stolee, K. T., Welp, T., Sadowski, C. & Elbaum, S. (2025). "10 years later: revisiting how developers search for code." Proc. ACM Softw. Eng. 2 (FSE), article FSE055.** https://kstolee.github.io/assets/papers/stolee2025FSE.pdf (DOI 10.1145/3715774) **[P]**

- What: three surveys with 1,945 responses and usage statistics for over 100,000 Code Search users at Google.
- Evidence: per-user search frequency "has not changed despite the introduction of AI-enhanced development support" and stayed flat over a 30-month period spanning the arrival of code-generating AI. Main reason for searching (1,286 responses versus the 2015 study): exploring or reading code for understanding 37% (was 26%); example code 28% (was 34%); specific location 18% (was 16%); why something fails or side effects of a change 9% (was 16%); who/when 4% (was 8%). After finding code, "continue exploring / learning about the code" rose to 24% from 12%.
- Implication: with AI assistance, looking up examples moved to the AI, and searching in order to *understand* code grew. This is recent, large-sample support for the premise of the project. It also shows the incumbent: plain search with regular expressions and path scoping is what 100,000 engineers use to explore, daily.

**Starke, J., Luce, C. & Sillito, J. (2009). "Searching and skimming: an exploratory study." ICSM 2009.** **[U]** — from memory: developers form queries from guesses about names, look at very few results, and rarely reformulate systematically. Consistent with Ko 2006 and Krüger 2018, which are verified.

**Krüger, J., Çalıklı, G., Berger, T. & Leich, T. (2021). "How explicit feature traces did not impact developers' memory." SANER 2021 (negative results track).** https://www.cse.chalmers.se/~bergert/paper/2021-saner-memoryexp.pdf **[P]**

- What: experiment comparing the same code with no feature traces, with feature *annotations* in the code, and with features *decomposed into separate classes*; then repeated memory questions over two-week intervals.
- Evidence: annotations had a significant positive effect on comprehension of features and their interactions; decomposing features into classes did not help comprehension and made participants significantly worse at localizing an interaction bug; no variant changed task time; participants liked explicit traces "as long as they are trustworthy". The memory part gave null results (answers stayed in a 60–80% correct band regardless of variant). Related studies cited there suggest developers remember domain concepts and features longer than code details.
- Implication: marking in place which code belongs to which feature helped; physically regrouping code by feature hurt the understanding of interactions. That favours overlays on the real code (and in-editor annotations) over a rearranged representation — a caution for a map that redraws the program as feature-shaped blobs and thereby hides how blobs interact. And trust is the condition: a trace that is sometimes wrong is not used.

---

## 6. State, data flow, causality and lifetime

I could not run targeted searches on this subtopic before the search budget ran out, so this section assembles what the fetched primary sources say. It is thinner than the topic deserves and is the first thing to extend.

What the verified sources say:

- **It is the top unsatisfied need.** "What code caused this program state?" — 61% of searches unsatisfied, the highest of 21 information types (Ko, DeLine & Venolia 2007).
- **It is the top hard debugging question.** "How did this runtime state occur?" — 12 reports, the largest single debugging item; plus a whole data-flow category of 14 (original source of this data; what directly or indirectly uses it; where is the data referenced by this variable modified; where can this global be changed), "What is responsible for updating this field?", "How is the allocation lifetime of this object maintained?", and composition/ownership relationships of a type (LaToza & Myers, PLATEAU 2010).
- **It appears in the subgraph category of the 44 questions.** "What data is being modified in this code?", "How is this feature or concern (object ownership, UI control, …) implemented?", "What is the 'correct' way to use or access this data structure?", "How does this data structure look at runtime?", "How can we know this object has been created and initialized correctly?" (Sillito et al. 2006). The one expert session described at length in that paper was a failed attempt to find how to get a value out of a variant-laden data structure.
- **Why it is hard, per the models.** The situation model — data flow and function in real-world terms — is built *after* the control-flow program model and needs domain knowledge (Pennington 1987). Causal knowledge of how components interact is what as-needed readers skip and what makes their changes fail (Littman et al.). Reachability across indirection (events, callbacks) cannot be read off a call graph, and experience does not help (LaToza & Myers 2010).
- **Why it is hard, per debugging research.** LaToza (2020) summarizes: "symptoms may be separated from the root cause by a chasm involving long and complex control and data flow", citing Eisenstadt's study of bug war stories (CACM 40(4), 1997, DOI 10.1145/248448.248456; details **[U]**).
- **Professionals get it from the running program.** 16 of 28 used the debugger to obtain runtime information, 17 of 28 used the UI; one checked his understanding "by entering values in a UI form and verifying that these values are stored in the database" (Roehm et al. 2012).
- **What worked.** Tools that answer the causal question directly: the Whyline lets the developer ask "why did / why didn't" about an output and walks the causal chain back (Ko & Myers, CHI 2009, DOI 10.1145/1518701.1518942; cited as effective by Siegmund 2016 and Ko's own textbook chapter; the effect sizes are **[U]**). REACHER for control-flow search (above). Backward stepping, now in commercial debuggers (LaToza 2020).
- **Ownership specifically.** Crichton, W., Gray, G. & Krishnamurthi, S. (2023). "A grounded conceptual model for ownership types in Rust." OOPSLA 2023. https://arxiv.org/abs/2309.04134 **[A]**: learners could not connect the static rules to runtime behaviour; a conceptual model of *permissions on paths into memory*, visualized by a compiler plugin and written into the textbook, improved scores on an ownership inventory by 9% on average (N = 342, d = 0.56). The transferable result is that ownership became learnable when it was shown as a small set of explicit permissions (who may read, who may write, who owns) attached to each reference at each point, and not left to be inferred from rules.

What I did not find (and did not have the search budget to look for): an empirical study that isolates *where application state lives* (browser, server memory, disk) and *what survives a restart* as a comprehension task. The pilot's finding may be under-studied in exactly that form. Leads to check: Coblenz et al. on immutability and on typestate/assets (ICSE 2016, 2017; TOPLAS 2020) **[U]**; studies of comprehension of reactive and of asynchronous code (Salvaneschi et al., FSE 2014, is cited in Ko's chapter as finding reactive code easier to comprehend); distributed-systems debugging studies.

Implication: of everything in this survey, state is where the evidence of pain is strongest and tooling is weakest. A generated "state card" per piece of state — where it lives, who writes it, who reads it, when it is created and destroyed, what survives a restart — answers the top unsatisfied question directly, and it is a closed vocabulary (compare roles of variables, §1.6) that can be shown as glyphs.

---

## 7. Rationale, intent and theory

- Rationale is the most-reported hard question and "unaddressed by research" (LaToza & Myers 2010); the top code-understanding problem at 66% (LaToza et al. 2006); 44% unsatisfied in observation (Ko et al. 2007); "important but rare" (Roehm et al. 2012, 10 of 28). It lives in people's heads and is lost when not written down, "even for code written by the participant himself" (Roehm).

**Naur, P. (1985). "Programming as theory building." Microprocessing and Microprogramming 15(5), 253–261.** DOI 10.1016/0165-6074(85)90032-8; scan at https://pages.cs.wisc.edu/~remzi/Naur.pdf **[U: the copy I fetched is a scanned image]** — argues from case experience that the essential product of programming is the programmers' *theory* of how the program relates to the world, that this theory cannot be fully written into code or documentation, and that a program whose team has dispersed is "dead" even if it runs. An essay, not an experiment, but the field's findings on rationale are its empirical echo.

**Cherubini, M., Venolia, G., DeLine, R. & Ko, A. J. (2007). "Let's go to the whiteboard: how and why software developers use drawings." CHI 2007.** https://www.microsoft.com/en-us/research/publication/lets-go-to-the-whiteboard-how-and-why-software-developers-use-drawings/ (DOI 10.1145/1240624.1240714) **[A]** — interviews plus survey at Microsoft: most diagrams were transient because of "the high cost of changing whiteboard sketches to electronic renderings"; diagrams that documented design decisions were drawn ad hoc and lost; existing visualization tools did not fit. Diagrams are used to *talk through* a decision at a moment, not kept as a map.

**LaToza, T. D. (2020). "Information needs: lessons for programming tools." IEEE Software 37(6), 52–57.** https://people.cs.gmu.edu/~tlatoza/papers/InformationNeeds-LessonsForProgrammingTools.pdf (DOI 10.1109/MS.2020.3014343) **[P]** — a short retrospective by one of the main authors of this line of work. Design rules "vanish, failing to be documented or updated and remaining tacit in developers' heads"; the proposed remedy is rationale "bidirectionally connected to the code" and checked against it (active documentation). On navigation: Mylyn's task context made it into Eclipse; Debugger Canvas offered "substantial value" for long control flow in unfamiliar code but "practical usability and performance issues sometimes limited its use". On tool design generally: view each subgoal as a question; measure how often it occurs, how long it takes, and what goes wrong when it is answered wrongly; then judge a tool by its effect on those.

Implication: an AI coding session is, for the first time, a place where intent and rationale are written down at the moment of creation as a by-product (the prompt, the model's stated plan, the alternatives it rejected, the test it ran). Prior work says this is the scarcest information in software, and that it only stays useful if it is attached to the code it explains and visibly goes stale when that code changes.

---

## 8. Newcomer onboarding

**Sim, S. E. & Holt, R. C. (1998). "The ramp-up problem in software projects: a case study of how software immigrants naturalize." ICSE 1998, 361–370.** DOI 10.1109/ICSE.1998.671389 **[A]** — four recent hires interviewed; seven patterns in four categories. From memory **[U]**: mentors are effective but costly; newcomers learn by doing a real small task; little written material was used.

**Begel, A. & Simon, B. (2008). "Novice software developers, all over again." ICER 2008, 3–14.** https://www.microsoft.com/en-us/research/publication/novice-software-developers-all-over-again/ (DOI 10.1145/1404520.1404522) **[A]** — two-month in-situ study of new graduates in their first six months at Microsoft. Abstract: behaviour is explained by newcomer socialization. Per Ko's textbook chapter **[S]**: juniors avoid asking for help for fear of looking incompetent. Per Dagenais et al. **[S]**: technical skill was not the main obstacle.

**Dagenais, B., Ossher, H., Bellamy, R. K. E., Robillard, M. P. & de Vries, J. P. (2010). "Moving into a new software project landscape." ICSE 2010.** https://www.cs.mcgill.ca/~martin/papers/icse2010.pdf (DOI 10.1145/1806799.1806842) **[P]**

- What: grounded theory from 18 newcomers on 18 IBM projects (including experienced developers changing project), each asked to sketch their project; results checked with 7 participants.
- Evidence: three factors shape integration — **early experimentation** (a small, real, product-related task within the first days; rarely more than two weeks; half the participants named getting the product running and trying things as the most valuable step), **internalizing structures and cultures**, and **progress validation** (feedback that what they did was right). Architecture was the feature most often named as important (16 participants; 11 drew it in their sketch — the authors warn these counts are indicative only). Newcomers wanted it "mostly to get a broader view", and teams presented an overview in the first days, "but it was only through exploration, i.e., questions, technical meetings and experimentation, that newcomers finally understood this feature." Most newcomer tasks were about low-level design and runtime behaviour of particular components. *Walkthroughs* by a human guide (install and build; overview of the code; performing a complete task) were a main aid, and the authors state that "no tool or map could replace the richness of information provided by a human guide" — tools "can complement, but should not replace, human guides". The paper's own metaphor is a landscape, and its advice is to show "the commonly-traversed routes" and to put "readily-interpretable signposts … at cross-roads, i.e., places with choices where others have tended to get lost".
- Implication: a landscape with routes and signposts is the picture this study arrived at independently; that supports the map idea. But the study also says overviews given up front do not stick, and that the understanding comes from doing one small real task with a guide. A route through one complete behaviour, followed while changing something small, with immediate confirmation that the change did what was intended, is the evidence-backed onboarding unit.

**Steinmacher, I., Silva, M. A. G., Gerosa, M. A. & Redmiles, D. F. (2015). "A systematic literature review on the barriers faced by newcomers to open source software projects." Information and Software Technology 59, 67–85.** https://users.ime.usp.br/~gerosa/papers/IST_SysReview_PrePrint.pdf (DOI 10.1016/j.infsof.2014.11.001) **[P: abstract]** — 291 studies retrieved, 20 primary; 15 barriers in five categories: social interaction, newcomers' previous knowledge, **finding a way to start**, documentation, technical hurdles. Socialization barriers appear in 75% of studies. The authors note "a lack of in-depth studies on technical issues, such as code issues".

**Ju, A., Sajnani, H., Kelly, S. & Herzig, K. (2021). "A case study of onboarding in software teams: tasks and strategies." ICSE 2021.** https://arxiv.org/abs/2103.05055 **[P via ar5iv]** — Microsoft; interviews with 32 developers and 15 managers, surveys with 189 developers and 37 managers. Three task strategies: simple-to-complex (used by 86% of managers for juniors), priority-first, exploration-based. Learning came through tasks (41 of 61 task items led to learning); 14 developers said it helped when the manager explained the big picture before the task; "Finishing a task boosts confidence"; hard first tasks caused fear and low confidence.

Implication across the onboarding work: ownership (the project's goal 3) is built by completing a small change and having it confirmed, not by viewing. Confidence is a measured outcome in this literature and it comes from finished tasks and validation. The pilot's "tests stayed green after a behaviour-reversing edit" is the opposite of progress validation: the environment told the person nothing.

---

## 9. The state of the field: negative results, abandoned ideas, methodological warnings

**Siegmund, J. (2016). "Program comprehension: past, present, and future." SANER 2016 (FoSE track).** https://www.se.cs.uni-saarland.de/publications/docs/FoSE16.pdf **[P]**

- "Despite more than 30 years of research in software engineering, this amount [of time spent understanding] still has not decreased notably." "In the mid-90s, research ceased to make progress for over a decade." Tools "often focus on one aspect"; "it is unclear whether and how these tools help in practice and to what extent. There are studies, but they are often limited and they are hardly ever replicated"; only 8% of papers in a sample she examined described a replication; "developers hardly use advanced comprehension support, such as source-code visualization." Top-down comprehension is fast and is used "where possible"; bottom-up "only when necessary".
- She also says what a modern model would need to cover beyond source code: getting an overview of a large program, type structures and call hierarchies, relationships between components, who is responsible for what.

**Wyrich, M., Bogner, J. & Wagner, S. (2023). "40 years of designing code comprehension experiments: a systematic mapping study." ACM Computing Surveys.** https://arxiv.org/abs/2206.11102 **[A]** — 95 experiments published 1979–2019; catalogues design choices and recurring deficiencies. **Wyrich, M. (2023). "Source code comprehension: a contemporary definition and conceptual model for empirical investigation."** https://arxiv.org/abs/2310.11301 **[A]** — "the research community has not managed to define source code comprehension as a concept"; each study defines it by whatever its task measures, which undermines construct validity and makes studies incomparable. From memory **[U]**: the mapping study found that most experiments use small snippets and student participants.

**Maalej et al. 2014; Roehm et al. 2012** — zero observed use of dedicated comprehension tools; developers unaware of features already in their IDE.

Things that were tried and did not last, as reported inside comprehension studies (other agents cover the tools themselves):

- *Program slicing as the unit of understanding.* Twenty years of slicing algorithms rested on one 1982 experiment on 75–150-line programs with names removed (Weiser, CACM 25(7), DOI 10.1145/358557.358577); Ko's 2025 retrospective calls that foundation "suspect" and reports that in realistic settings developers assemble a loose working set, not a slice.
- *Global mental model first.* Systematic study works in the lab and is not what people do at scale (Littman; Singer & Lethbridge).
- *Documentation as the carrier of understanding.* Seldom read, almost never current (LaToza 2006); less trusted than code (Roehm).
- *Standalone comprehension tools, niche code-search tools.* Not adopted (Roehm; Damevski).
- *Canvas-style working sets.* Valued in specific situations, limited by usability and performance, not mainstream (LaToza 2020 on Debugger Canvas; Ko 2025).
- *Decomposing code by feature to aid understanding.* Hurt localization of interaction bugs in a controlled experiment (Krüger et al. 2021).
- *Automated feature location.* Needs per-system tuning, accuracy falls short, no agreed benchmark, low agreement among humans on the ground truth (Dit 2013; Krüger 2018).
- *Measuring developer memory.* Null results, hard to design (Krüger et al. 2021).

What did get adopted, per the same sources: go-to-definition, find-references and call hierarchy (still under-known); back/forward navigation; task-focused filtering (Mylyn; Kersten & Murphy, FSE 2006, DOI 10.1145/1181775.1181777 — LaToza 2020 reports it is part of Eclipse and cites it for the fact that more than 90% of changes in Mozilla and Eclipse touched multiple files; its field-study effect sizes are **[U]**); time-travel debugging; and plain code search at very large scale (Stolee 2025).

---

## 10. The pilot's findings against prior work

| Pilot finding | Status in prior work |
|---|---|
| Finding the place is a separate problem from understanding it | Established. Sillito category 1 versus 2–4; concept location versus impact analysis; seek versus relate. Newcomers account for 75% of sessions with focus-point questions. |
| The remembered word ("visitor") is not in the code | The vocabulary problem (Furnas 1987, under 20% agreement). 88% of newcomer searches useless, 36% of time on irrelevant code (Ko 2006). Familiar developers fail 29% (Jordan 2015 via Krüger 2018). Classical remedies: many aliases; locate by behaviour (software reconnaissance); start from the UI (Roehm S3; Sillito questions 1–2). |
| Half of correct answers came from prior knowledge or inference | Predicted by every model since Brooks; experts skip rather than read (LaToza 2007); seniors spend less time comprehending (Xia 2018). It also means the pilot's accuracy numbers do not measure the tool (Wyrich 2023 on construct validity). |
| Good for browsing routes; left for the editor as soon as reading code was next | Source is trusted over other representations (21/28); no dedicated comprehension tool used (28/28); developers avoid external representations (LaToza 2006); scent theory predicts leaving for the stronger patch. |
| A simplified per-branch summary "still felt like reading code" | A summary at statement granularity is a second program model. The need at that point is situation-model content (purpose, data meaning, cases) or the real code. Unsatisfied needs are "what is it supposed to do" and "why", not "what does each branch do". |
| Biggest time cost: state ownership and lifetime | Top unsatisfied need (61%); top hard debugging question; data-flow and lifetime questions in every catalogue; the situation model is the late, hard one. Poorly served by tools. Possibly under-studied in the browser/server/disk form. |
| A small diagram was understood in about 2 seconds once found | Cost is in foraging, not in the patch. Half of navigations disappoint (Piorkowski 2016). Diagrams work as momentary aids (Cherubini 2007). |
| An edit that reversed a sort order left all 22 tests green | "What are the implications of this change?" is the most frequent and hardest question (LaToza & Myers 2010); half of lab changes had a bug, half of those from reachability misjudgments; as-needed readers miss interactions (Littman); risk is the hardest thing to learn about a change (Tao 2012). |
| The promising views are hand-authored for one tiny fixture | The field's chronic failure: small programs, no replication, no adoption (Siegmund 2016; Wyrich 2023; Dit 2013). |

---

## 11. What this says we should do (ranked)

1. **Treat "find the place" as its own product, and make it immune to vocabulary.** Index every place under many names: identifiers, visible UI text, routes, error messages, test names, and above all the words of the prompts and plans in the AI session that created or changed it. Accept the query the person can actually produce (a remembered behaviour in their own words) and rank by task-words × link structure, the model that predicted real navigation (Lawrance 2013). Offer the non-verbal entry professionals already use: point at the thing in the running app and land on its code (Roehm S3; software reconnaissance). Measure it as time to first correct landing, because the first landing sets the whole session (Ko 2006, 2025).
2. **Generate state cards.** For each piece of state: where it lives, who writes, who reads, when it is created and destroyed, what survives a restart. Use a closed set of kinds with fixed glyphs. This targets the most unsatisfied question on record and the pilot's largest time cost, and it is the least-served need in existing tools.
3. **Answer reachability questions; do not just draw reachability.** Upstream: "everything that can cause this to be written / this to run". Downstream: "everything this change can affect". Show only the matching paths, and be honest about indirection (events, callbacks, dynamic dispatch, framework wiring) where static edges are wrong. This is the one map-like idea with a measured benefit (over 5× task success in REACHER's lab study).
4. **For a change, lead with its implications and its evidence.** What behaviour changed, what depends on it, which tests exercise the changed behaviour and which changed behaviour no test observes. "All green" must never be shown without "and here is what the tests do not look at". Decompose composite changes by intent; the session's steps give that for free (Tao 2012).
5. **Be a way into the editor, not a place to read.** Every element must open the real code in the person's own editor in one action, and the tool should hold the working set and the way back. Do not invest further in summary panels that paraphrase code. If something must be shown beside code, make it what code cannot say: purpose, rationale, state, cases.
6. **Capture rationale at the moment of creation and pin it to code.** Extract from the session what was asked, what was decided, what was rejected and why; attach it to the code it explains; mark it stale when that code changes. Rationale is the most-asked, least-answered question in every study, and this is the first setting in which it exists in writing by default.
7. **Design two modes around the goal.** Fix mode: smallest sufficient slice, expected to be forgotten, re-derivable in seconds. Extend mode: interactions and constraints pushed to the reader, because as-needed readers will not go and find them.
8. **Make cues trustworthy or do not show them.** Labels in the user's and the domain's vocabulary; every generated label traceable to its source; visibly uncertain when inferred. A wrong beacon costs more than a missing one (Ko 2006; Krüger 2021 on trust).
9. **Onboard by one guided route and one confirmed change.** A walkthrough of a single complete behaviour, followed by a small real edit whose effect the tool confirms. That is how ownership and confidence were actually built in the onboarding studies.
10. **Evaluate on what inference cannot supply.** Use code the participant has never seen, of realistic size, with several participants; score location, state, rationale and implication questions separately; record for each answer whether it came from the tool, the code, or prior knowledge; and compare against the real baseline of editor plus text search. Report negative results.

## 12. What we are probably getting wrong

- **Building a destination.** The evidence is that developers avoid comprehension, do not adopt separate comprehension tools, and leave for the code. The surviving ideas are small affordances inside the editor. A separate map application is the form with the worst track record in this literature.
- **Leading with structure.** Calls, containment and zoom levels are the program model — the part people build first and cheaply on their own. The documented pain is in the situation model: state, causality, purpose, rationale, implications. The current prototype draws the easy half.
- **Assuming overview-first.** Up-front overviews did not stick for newcomers (Dagenais); experts work top-down only when they already hold the domain knowledge; everyone else starts from a concrete point. App → areas → blobs → functions is one path among several, and probably not the first one a newcomer can use.
- **One name per blob.** That reproduces the vocabulary problem inside the tool. So does deriving labels from identifiers.
- **Trusting static edges.** The cases where understanding fails are the ones where the call graph is wrong or uselessly large: events, callbacks, dispatch, framework glue, process boundaries.
- **Regrouping code by feature.** Decomposition by feature made interaction bugs harder to find in a controlled experiment; annotation in place helped. A blob view that hides what crosses blob boundaries may make the sort-order kind of bug *less* visible.
- **Treating summaries as understanding.** Generated summaries are documentation: less trusted than code, with a staleness problem, and aimed at "what does it do", which is not the top unmet need.
- **Reading the pilot as evidence for the tool.** With one reviewer, a tiny fixture and half the answers coming from inference, the results mostly measure the reviewer. Forty years of comprehension experiments have this flaw; the field's own reviewers say so.
- **Aiming at "seconds" for everything.** Location can be seconds. Reachability and implication questions take experts tens of minutes and do not get easier with experience. Cutting those from tens of minutes to one would be the larger win, and it is a different design target from a glanceable map.
- **Underusing the running program.** Professionals get starting points from the UI and state from the debugger. A tool built only on static structure and session transcripts ignores the source they trust most after the code itself.
- **Possibly under-valuing what is new here.** Prior work never had a written record of intent for every change. The session transcript addresses the two needs the literature marks as most important and least available (rationale, and location by the user's own words). Replay as animation uses that asset for the less-asked history question; using it for retrieval and rationale would use it for the most-asked ones.

## 13. Items I could not verify (check before relying on them)

- Experiment details for Brooks 1983, Soloway & Ehrlich 1984, Wiedenbeck 1986, Letovsky & Soloway 1986, Sajaniemi 2002 / Sajaniemi & Kuittinen 2005; participant counts for Littman et al.
- Pennington's "cross-referencers comprehend best" result (companion 1987 paper).
- The individual survey percentages in Tao et al. 2012 and Maalej et al. 2014.
- Fleming et al. 2013's list of design patterns; the size of the alias effect in Furnas et al. 1987.
- Whyline effect sizes (Ko & Myers 2009); Mylyn field-study numbers (Kersten & Murphy 2006); Eisenstadt 1997 details; Starke et al. 2009; Sim & Holt's seven patterns; Naur 1985 (well known, but my copy was an unreadable scan).
- The Ko, DeLine & Venolia 2007 percentages were recovered by OCR from page images.
- Not searched at all for lack of budget: Krüger et al. ICSE 2018 on forgetting source code; fMRI and eye-tracking work on beacons and identifier names (Siegmund, Peitek, Hofmeister); Fritz & Murphy ICSE 2010 on information fragments; studies of comprehension of asynchronous, reactive or distributed state; Coblenz et al. on immutability and typestate usability; Al Safwan & Servant 2022 on rationale of commits; replications after 2020 of the Sillito and LaToza question catalogues.
