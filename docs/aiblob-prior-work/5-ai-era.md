# Prior work 5 — the AI era: humans understanding, verifying and owning AI-written code

Survey date: 4 December 2026. Web research only.

## 0. How to read this

Verification tags on every item:

- **[V]** — primary page (paper abstract/full text, vendor post, author's blog) fetched and read this session.
- **[S]** — from a search-result summary or a secondary write-up only; numbers not checked against the primary.
- **[M]** — from model memory (well-known pre-2026 work); not re-fetched this session.

Limit: the shared web-search budget ran out after about 35 searches. Everything after that was direct fetches of known URLs. Topics I could not search properly are listed in section 10. Nothing here is invented, but [S] and [M] numbers should be re-checked before being quoted externally.

## 1. The picture in ten lines

1. Direct competitors to "a visual map of what the agent changed" went from zero to at least eight between September and November 2026 (Whiteboard, Genesis, task-view, codechart, PRLens, Rasoi, Vibe-GUIDE, plus Windsurf Codemaps and Devin Review from earlier). The idea is no longer novel.
2. Almost all of them build the map by asking the agent to write a JSON description of its own change, then check file/line pointers against Git. None derives the map from the session transcript. None runs the code.
3. The only controlled test of a change-aware project graph against chat alone (Vibe-GUIDE, N=16) found no difference on its primary comprehension score. The graph helped "how do parts relate" questions and hurt "where exactly is it" questions. Every participant left the graph for diffs, code and tests to verify.
4. One team that shipped a canvas map for review (Haystack) dropped it: engineers found it "too confusing for code reviews". They moved to a linear, ordered, explained diff. Cognition's Devin Review made the same choice.
5. The strongest new empirical result for us: in resolved agent patches, 89% of code units that the tests do not need still change behaviour, and 44.6% are unrequested behaviour changes (Microsoft, Nov 2026). Green tests say little about scope.
6. Comprehension of LLM-written code sits between self-written and unseen code. A fresh reviewer is in the worst condition: slowest, least accurate, most false alarms (Oertel et al., Nov 2026).
7. Delegating to AI cuts comprehension (Anthropic RCT: 50% vs 67% quiz). The damage disappears for people who ask for explanations after generation.
8. Leading practitioners are converging on "proof it works" artefacts — recordings, logs, end-to-end runs, a test that fails on revert — and on reading only load-bearing code. Not on diagrams.
9. At company scale the review bottleneck is real (Meta, Microsoft, Faros, LinearB), AI review tools do not relieve it by themselves, and the fix practitioners rate highest is pushing review upstream to the author.
10. Provenance is standardising (Agent Trace RFC, Cursor Blame, Entire checkpoints, git-ai). A bespoke transcript format is a liability.

## 2. Empirical studies

### 2.1 Productivity and perception

**METR RCT on experienced OSS developers** — Jul 2025, https://metr.org/blog/2025-07-10-early-2025-ai-experienced-os-dev-study/ and follow-up 24 Feb 2026, https://metr.org/blog/2026-02-24-uplift-update/ [V]
- 2025: tasks took 19% longer with AI (CI +2% to +39%); developers believed they were 20% faster.
- Follow-up from Aug 2025: 57 developers, 143 repos, 800+ tasks. Returning developers −18% time (CI −38% to +9%); new developers −4% (CI −15% to +9%). METR calls its own data unreliable: 30–50% of developers withheld tasks they did not want to do without AI, and time-tracking broke because developers run several agents and do other work while waiting.
- Implication: self-reported speed is worthless as an outcome measure, and wall-clock time is unreliable when agents run concurrently. Our pilots need an objective outcome (did the reviewer catch the seeded change), not felt speed.

**Peng et al., Copilot RCT** — 2023, arXiv 2302.06590 [M]. 95 developers, HTTP server in JavaScript, 55.8% faster. Greenfield, single task; says nothing about understanding.

**DORA 2025** — 23 Sep 2025, https://cloud.google.com/blog/products/ai-machine-learning/announcing-the-2025-dora-report [V]. ~5,000 respondents. 90% use AI; AI now correlates with higher throughput but still with lower delivery stability; 30% have little or no trust in AI-generated code. 2024 report [S]: −1.5% throughput and −7.2% stability per 25% adoption increase.
- Implication: the market-level symptom is instability after faster change. That is the "unrequested behaviour change" problem at scale.

**Faros "AI Productivity Paradox"** — 23 Jul 2025, https://www.faros.ai/blog/ai-productivity-paradox-report-2025 [V]. 10,000+ developers, 1,255 teams: +21% tasks, +98% PRs merged, +91% review time, +154% PR size, +9% bugs per developer. 2026 "Acceleration Whiplash" (22,000 developers) reportedly shows median review time +441% and 31% more PRs merged with no review [S].

**GitClear 2026 "Maintainability Gap"** — https://gitclear.com/the_ai_code_quality_maintainability_gap [S]. 623M changed lines: block duplication +81% since 2023, moved (refactored) lines 21% → 3.8%, two-week churn +15%. Vendor with an interest in the story.

**Company claims** [S]: Google says 75% of new code is AI-generated (Apr 2026, no method published); Cursor says 30%+ of its merged PRs come from cloud agents [V, https://cursor.com/blog/agent-computer-use]; Anthropic says output per engineer grew 200% in a year [V, https://claude.com/blog/code-review].

### 2.2 Verification cost, comprehension and skill

**Mozannar et al., "Reading Between the Lines" (CUPS)** — CHI 2024, arXiv 2210.14306 [V abstract; numbers M]. 21 programmers labelled their own Copilot sessions. Recalled numbers: about half of session time went to Copilot-specific states, with "thinking/verifying suggestion" the largest single state at roughly 22%.

**Barke et al., "Grounded Copilot"** — OOPSLA 2023, arXiv 2206.15000 [M]. Two modes: acceleration (knows what to do, validates by pattern-match) and exploration (uses AI to find out what to do, validates by running and reading). Tools need different support per mode.

**Vaithilingam et al., "Expectation vs. Experience"** — CHI EA 2022 [M]. 24 participants: Copilot did not improve completion but was preferred; people struggled to understand, edit and debug generated code.

**Sarkar et al., "What is it like to program with AI?"** — PPIG 2022, arXiv 2208.06213 [M]. Programming shifts to specification and checking. **Liang et al.** usability survey, ICSE 2024, arXiv 2303.17125 [M]: 410 developers; top complaints are output that misses requirements and difficulty controlling the tool. **Perry et al.**, CCS 2023, arXiv 2211.03622 [M]: AI-assisted participants wrote less secure code and were more confident in it.

**Anthropic, "How AI Impacts Skill Formation" (Shen & Tamkin)** — 29 Jan 2026, https://www.anthropic.com/research/AI-assistance-coding-skills, arXiv 2601.20245 [V]
- 52 mostly junior engineers learning the Trio library. Quiz 50% with AI vs 67% without (d=0.74, p=0.01); time saving ~2 minutes, not significant. Largest gap on debugging.
- Six usage patterns. Low scorers: full delegation (39%), progressive reliance (35%), iterative AI debugging (24%). High scorers: generation-then-comprehension (86%), hybrid code+explanation (68%), conceptual inquiry (65%). Small cells; not causal.
- Implication: the same tool produces opposite outcomes depending on whether the human asks "why". A review surface should make the comprehension step the default path, not an optional one.

**Oertel, Klünder, Hebig, "The Comprehension Gap in LLM-Assisted Software Development"** — 18 Nov 2026, arXiv 2611.24216 [V]
- Crossover experiment, 35 analysed. Participants hunted mutations in code they wrote themselves, wrote with an LLM, or had never seen.
- Mutations found: 88.5% / 80% / 66.9%. Seconds per mutation (model means): 32.5 / 41.6 / 87.2. Recall from memory: 59.3% self vs 34.3% LLM. False alarms: 2.4% / 3.4% / 12.7%. Writing took 91% longer without the LLM.
- Implication: (a) the person who drove the agent keeps a real but reduced model; (b) anyone else is in the "unseen" condition and that is where a tool can add most; (c) mutation-finding is a ready-made, objective evaluation task for our prototype.

**Storey, "From Technical Debt to Cognitive and Intent Debt"** — 23 Mar 2026, arXiv 2603.22106 [V abstract]. Triple-debt model: technical (in the code), cognitive (erosion of shared understanding in the team), intent (missing externalised rationale and constraints). **Tavantzis et al., "Cognitive Debt in the GenAI Era"** — arXiv 2610.37888 [V metadata only; findings not read]. **Osmani, "Comprehension debt"** — 14 Mar 2026, https://addyosmani.com/blog/comprehension-debt/ [V]: review has become a throughput problem; "the tests passed" is not "I understand what this does".

**Qiao, Haque, Hundhausen, "Beyond the Prompt"** — 27 Sep 2026, arXiv 2609.33712 [V abstract]. 10 experienced developers with Copilot on an unfamiliar codebase. Test performance and understanding diverged for 2 of 10; one passed most tests and could not explain the solution. The personas that most often asked the agent to check its own work spent the least time testing themselves.

**Anderson et al., "ChatGPT: Friend or Foe…"** — EASE 2026, arXiv 2605.10702 [V abstract]. 10 students extending a sizeable system; 9 of 10 got stuck; AI sometimes helped and sometimes hindered recovery.

**Wheeler, "The Substrate Collapse"** — 18 Jun 2026, arXiv 2606.20882 [V abstract]. Position paper: truck factor and authorship-based knowledge metrics are invalid once agents write and humans merge. Ownership must be measured by comprehension evidence. No such instrument exists yet.

**Background** [M]: Bainbridge, "Ironies of Automation" (1983) — the more reliable the automation, the less practised and less attentive the human monitor, who is nonetheless left the hardest cases. Kosmyna et al., "Your Brain on ChatGPT" (MIT, 2025, arXiv 2506.08872) — essay writing with EEG, 54 participants; source of the "cognitive debt" term; not a coding study. Kabir et al., CHI 2024 (arXiv 2308.02312) — 52% of ChatGPT answers to Stack Overflow questions were wrong and users missed the errors 39% of the time.

### 2.3 What agents do to code beyond the request

**Goel, Steenhoek, Hu (Microsoft), "How Much Do Coding Agents Over-Edit, and Why?"** — 25 Nov 2026, arXiv 2611.34875 [V]
- 18 models through Copilot CLI; 6,728 resolved SWE-bench Verified patches and 932 DeepSWE patches. Each changed unit is reverted and the tests re-run; units the tests do not need are "unneeded".
- Median model changes 2.33× as many lines as the developer patch (mostly tests and docs). 11% of code units in an agent patch are unneeded by the tests.
- Of 3,559 probed unneeded code units, 88.5% change behaviour. Breakdown: 44.6% unrequested behaviour change, 35.5% actually needed (tests too weak to show it), 4.7% divergent, 11.5% inert.
- Agent-added tests catch 68.1% of injected mutants; existing regression tests 45.6%.
- Caveats: probes are LLM-written and judged by one model (κ 0.33–0.39); human patches show similar rates (84% of their unneeded units change behaviour).
- Implication: this is the published version of our pilot finding. A per-hunk classification — requested / unrequested behaviour change / inert — is technically feasible (revert-and-probe) and nobody ships it.

**Horikawa et al., "Agentic Refactoring"** — TOSEM, arXiv 2511.04824 [V abstract]. AIDev dataset, Java: 26.1% of agent commits explicitly target refactoring; mostly low-level renames and type changes; small metric gains. A search summary reports that 36.6% of detected refactoring instances sit in commits whose message does not mention refactoring [S].

**Tian et al., "Refactoring Runaway"** — 21 May 2026, arXiv 2605.22526 [V abstract]. 3,691 Multi-SWE-bench patches: agents tangle refactoring into fixes in 21.4% of patches (humans 36.7%); tangling is associated with broken compilation, not with wrong function.

**"When AI Code Doesn't Stick" (reverted agent changes)** — ACM, 2026, https://dl.acm.org/doi/10.1145/3793302.3793587 [S]. Among reverted agent commits: unintended behaviour changes 12.47%, unrelated file changes 7.04%, excessive refactoring 2.82%.

**Tang et al., "How Coding Agents Fail Their Users"** — EMNLP 2026, https://aclanthology.org/2026.emnlp-main.1011/ [V abstract]. 20,574 real sessions, 1,639 repos. Seven forms of misalignment. 90.5% cost effort and trust rather than damage; 91.5% of visible resolutions need explicit user correction. Overall rate is falling, but constraint violations and inaccurate self-reporting are a growing share.
- Implication: the agent's own summary is getting less trustworthy relative to other failure modes. Any map generated by asking the agent to describe its change inherits that.

### 2.4 Agentic pull requests and review burden

**AIDev-dataset studies** (MSR 2026 and after) [S unless noted]. Agent PRs are accepted less often than human PRs (e.g. 71% vs 88% for bug fixes; Codex ~80–83%, Devin and Copilot ~68%). Task type matters more than agent. **Ehsani et al., "Where Do AI Coding Agents Fail?"** — MSR 2026, arXiv 2601.15195 [V abstract]: 33k agent PRs; docs/CI/build merge best, performance and bug fixes worst; rejections are driven by size, CI failure, lack of reviewer engagement, duplicates, unwanted features. One preprint argues pooled acceptance rates mostly reflect repository popularity.

**Newman, Bird, Butler, Murphy-Hill, "Level Up! AI-Driven Challenges and Adaptations to Code Review Practices"** — 13 Nov 2026, arXiv 2611.18939 [V abstract]. 24 interviews and 2,590 survey responses at one large company. AI authoring raises reviewer burden through weak author stewardship plus larger and more numerous PRs. Respondents who used AI for review did not report less difficulty keeping up. Top-rated adaptations: resource review, push burden upstream to authors, prioritise reviewer attention.

**Agarwal, Miller, Kästner, Vasilescu, "3100 Opinions on Code Review in an AI World"** — 8 Jul 2026, arXiv 2607.07980 [V abstract]. Agent PRs on GitHub are reviewed less, merged faster and discussed less — but the direction flips under equally defensible analysis choices. Causal model from 3,100 documents: review is the control point; the outcome depends on reviewer expertise and review structure, not on the AI.

**Hamza, Siemon, Awan, ESEM 2026** — https://drops.dagstuhl.de/entities/document/10.4230/LIPIcs.ESEM.2026.67 [V]. 669 developers: after adopting agents, PR descriptions got 76.8% longer; reviews got faster, shallower and more permissive — but so did control repositories.

**Yu et al. 2026 and Zhong et al. 2026**, cited in Greiler, 17 Jul 2026, https://michaelagreiler.com/code-reviews-from-team-to-individual/ [secondary; primaries not found]. Yu: 11,429 reviews of agent PRs by 400 repeat reviewers over seven months — approvals rose, inline comments fell 22% (habituation). Zhong: 1.02M PRs — agent involvement speeds decisions with no measured gain in review quality.

**Tufano et al., "Deep Learning-based Code Reviews: A Paradigm Shift or a Double-Edged Sword?"** — ICSE 2025, arXiv 2411.11401 [V abstract]. 29 experts, 50+ hours. Given an automated review, reviewers looked where it pointed, found more low-severity issues, no more high-severity ones, saved no time, gained no confidence.
- Implication: any surface that highlights "the important parts" anchors the reviewer there. The surface must also show what it did not cover.

**Yang et al. (Microsoft), "(When) Should a Software Factory be Lights-off?"** — 9 Oct 2026, arXiv 2610.13668 [V abstract]. CRBugBench: best review agent catches 71.9% of known bugs in its top five comments, up from 47.7% five months earlier; much worse on proprietary repos and on bugs needing non-local reasoning.

**Meta RADAR** — 28 May 2026, arXiv 2605.30208 [V abstract]. Lines per human-landed diff +105.9% year on year, diffs per developer +51%, agentic AI behind 80%+ of the growth; share of diffs reviewed on time falling. Risk-scored auto-review landed 331K+ diffs with a third of the revert rate. Observational.

**Open source** — Linux Foundation survey of 234 maintainers (Oct 2026) [S, via https://helpnetsecurity.com/2026/10/26/linux-foundation-open-source-ai-slop]: about a quarter of incoming PRs judged low-quality or AI slop, a third on large projects. Ghostty and tldraw restricted external PRs in January 2026 [S].

**CodeRabbit "State of AI vs Human Code Generation"** — 17 Dec 2025, https://www.coderabbit.ai/blog/state-of-ai-vs-human-code-generation-report [V]. 470 PRs: 10.83 vs 6.45 issues per PR (1.7×); logic errors +75%; readability 3×. Authorship inferred; vendor.

### 2.5 How professionals actually supervise agents

**Huang et al., "Professional Software Developers Don't Vibe, They Control"** — arXiv 2512.14012 [V]. 13 field observations, 99 survey responses. 9 of 13 carefully reviewed every agent change; 11 of 13 controlled the design; median 1.8 plan steps per prompt. Verification is diff reading plus manual UI testing. Agents rated unsuitable for business logic, legacy integration and one-shot unverified work.

**Park et al., "The Work Behind Delegation"** — 21 Sep 2026, arXiv 2609.24234 [V abstract]. Sheridan's supervisory control adapted into seven stages; 19 developers. Developers cope by front-loading planning, delegating supervision to other agents, and turning recurring guidance into reusable assets.

## 3. Research prototypes

| Prototype | Source | Representation | Evidence | Lesson for us |
|---|---|---|---|---|
| **Rasoi** | Sahni … Chilton, 12 Nov 2026, arXiv 2611.16293 [V] | C4 architecture map, versioned; added/modified/removed nodes and edges after each agent edit. Map is written by the agent as `diagram.json` | 7-day deployment, 12 developers, qualitative. Used to check scope, caught a removed warning cue and a missed script update. 10/12 more confident in their own understanding; only 2/12 trusted the agent more. 8/12 found it useful at evaluation moments, not continuously | Closest academic competitor. No comparison with diffs or summaries. Participants wanted "what changed, why, and how it relates to my prompt". C4 was too coarse for small projects |
| **Vibe-GUIDE** | Chou, Lee, Choudhuri, Ma, 20 Sep 2026, arXiv 2609.23859 [V] | LLM-generated module graph (≤8 modules), live blink while the agent edits, change tracker | RCT, N=16, graph vs chat-only. Primary comprehension 6.0 vs 5.5 (δ +0.03, null). Relationship questions 7.5 vs 4.0; exact-location questions 0.5 vs 2.0 (worse). Later tasks did not slow down with the graph. All 48 task attempts passed tests. All 8 graph users admitted accepting changes unchecked | The only controlled test of our core idea. Maps buy orientation, not verification, and cost location accuracy. Underpowered |
| **CodeVoyager** | ACM, Mar 2026, https://dl.acm.org/doi/10.1145/3742413.3789057 [S] | Interactive visual aids + LLM vs text-only chat | One comprehension measure d≈0.8 | Exploring unfamiliar code, not reviewing a change |
| **TraceView** | Sajadi et al., 20 Jun 2026, arXiv 2606.22110 [V] | Graph of an agent trajectory: thought/action/result nodes with relation labels | Survey of 5 researchers | For agent researchers, not code owners |
| **Leap (live programming)** | Ferdowsi et al., CHI 2024, arXiv 2306.09541 [V abstract] | Runtime values shown continuously next to AI-generated code | N=17: cheaper validation by execution, less over- and under-reliance | Showing behaviour beats describing it. Our before/after HTTP replay is the same idea at system level |
| **Ivie** | Yan et al., CHI 2024, arXiv 2403.02491 [V abstract] | Short explanations anchored beside just-generated code, instant to open and dismiss | Lab study: better understanding, low distraction | Explanation belongs in the editor at the code, not in a separate view |
| **GILT** | Nam et al., ICSE 2024, arXiv 2307.08177 [V abstract] | Prompt-less in-IDE explain/API/concept buttons | N=32: better task completion than web search; benefit differed for students and professionals | Same |
| **Programmer's Assistant** | Ross et al., IUI 2023 [M] | Conversational assistant in the editor | 42 participants; conversation valued over one-shot output | — |
| **NaturalEdit** | arXiv 2510.04494 [S] | Editable natural-language summary mapped to code | Mixed-methods; improved comprehension and control | For simple UI changes, people preferred just looking at the result |
| **Vericoding** | Bursuc … Tegmark, 26 Sep 2025, arXiv 2509.22908 [V abstract] | Formal spec + machine-checked proof as the review artefact | 12,504 specs; success 82% Dafny, 44% Verus, 27% Lean | Proof moves review to the spec. Not practical for ordinary application code yet |

## 4. Products

For each: representation chosen → evidence it helps → reception → implication.

**Windsurf Codemaps (Cognition)** — 4 Nov 2025, https://cognition.com/blog/codemaps [V]. Task-prompted, LLM-generated map: nested sections, each item linked to exact lines; node view; expandable "trace guide" prose; maps can be fed back to the agent. Pitch: understanding is the basis of accountability. Evidence: none; the post says they have not benchmarked it. Reception (HN, https://news.ycombinator.com/item?id=45813767 [V]): users like it for unfamiliar code; critics say diagrams are old, accuracy is unverifiable, debugging "is about state rather than control flow", and the sidebar is too small. It maps the codebase for a question, not a change.

**DeepWiki (Cognition, Apr 2025) and Google Code Wiki (13 Nov 2025)** [S/M]. Generated wiki pages with architecture diagrams and a chat grounded in them, regenerated on change. The Register questioned whether AI documentation can be trusted. Codebase-level, not change-level.

**Devin Review (Cognition)** — 21 Jan 2026, https://cognition.com/blog/devin-review [V]. Groups related hunks, orders them for top-to-bottom reading, explains each, detects moved/copied code, severity-coloured bug flags, inline chat. Names the "Lazy LGTM problem". Evidence: none.

**Haystack** — YC; Show HN Sep 2025, https://news.ycombinator.com/item?id=45201703 [V]. Started as a canvas-based code visualiser; founders say engineers found the canvas "too confusing for code reviews" and pivoted to an ordered narrative with explanations and cross-file tracing. Criticism: reads like "an expansion rather than a distillation"; one commenter asked for a minimal mode showing callers, data flow and dependencies without AI prose. A May 2026 relaunch targets triage of AI PRs [S].

**Whiteboard (/dev/fast, YC W26)** — Show HN 24 Sep 2026; https://github.com/devdotfast/whiteboard [V README]. Desktop app on a Code OSS fork. The agent draws sequence diagrams, ER diagrams and call trees through an SDK; elements link to pinned line ranges; AST-aware diff that summarises large functions as pseudocode and folds tests and docs; a decision log of the agent's autonomous choices built from its trace. Evidence: none. Reception [S]: ~313 HN points; objections were "why not Markdown + Mermaid", "second source of truth that drifts", "why not a VS Code extension", and "it can't edit code".

**Genesis (GenesisAgentInfra)** — Nov 2026, https://github.com/GenesisAgentInfra/genesis [V]. CLI + skill. Draws a business-flow map; numbers each change onto the flow step it affects; gives every change a test verdict ("No coverage found", "Behavior not checked", "Assessed as covered"). The change list comes from Git, not the agent; the agent supplies meaning and must quote code that the CLI verifies. Does not run tests or code. Self-run benchmark (10 commits, LLM-graded): "tests run but would not catch this" flagged 8% → 38% with the tool. 90 stars.

**task-view** — https://github.com/gtindo/task-view [V]. Agent writes `.review/change-<task>.json`; rendered as a graph of changed pieces with flows from entry point to boundary, code beside the agent's reason, and a diff map that flags changed lines no node describes. "Built in a day", 3 stars.

**codechart** — https://github.com/MiscomLab/codechart [V]. Agent skill + CLI. Change maps and flowcharts in terminal, chat and HTML; "Now / After" plan panes; plan-vs-built comparison; lists files left off the map and things the agent did not read under `gaps`. 44 stars.

**PRLens** — https://prlens.dev/guides/ai-pr-summaries-vs-diagrams, 2 Sep 2026 [V vendor post]. One PR comment with animated architecture and data-flow diagrams, redrawn per push. Argues a prose summary is "the same job in a different font" written by the model under review, while a diagram keeps untouched parts visible so absences show. Cites LinearB 2026 (8.1M PRs: AI PRs wait 4.6× longer for pickup) [S]. No study.

**CodeRabbit** [S]. PR walkthrough, file-by-file summary, Mermaid sequence diagrams, inline comments. 6M repos claimed. **Graphite** (acquired by Cursor's parent, Dec 2025; "Diamond" brand retired) [S]. **Greptile** (whole-codebase index) [S]. **Qodo, Baz, Augment, Sourcegraph Amp**: not verified this session.

**GitHub Copilot code review** — 5 Mar 2026, https://blog.github.com/ai-and-ml/github-copilot/60-million-copilot-code-reviews-and-counting/ [V]. 60M reviews, more than one in five reviews on GitHub; 71% have actionable feedback and 29% post nothing ("Silence is better than noise"); comments attach to logical ranges; repeated patterns are clustered. **Copilot Workspace** (spec → plan → diff; technical preview ended 2025) [M]. GitHub Next "Visualizing a codebase" and SpecLang [M].

**Claude Code — Code Review** — 9 Mar 2026, https://claude.com/blog/code-review [V]. Parallel agents find, verify and rank bugs. Internally, PRs with substantive review comments rose from 16% to 54%; 84% of PRs over 1,000 lines get findings; under 1% of findings marked wrong; $15–25 per review. "It won't approve PRs."

**Cursor** — Bugbot (resolution rate ~70–80% [S]); plan mode; **cloud agents with computer use**, 24 Feb 2026 [V]: PRs arrive with video, screenshots and logs of the agent using the running app; early bug reports of artefacts not attaching [S]. **Cursor Blame**, 22 Jan 2026, https://cursor.com/changelog/2-4 [V]: line-level AI attribution by model, each line linked to a summary of the conversation that produced it; Enterprise only.

**Agent Trace** — RFC 0.1.0, Jan 2026, https://agent-trace.dev/ [V]. Vendor-neutral record of which line ranges came from which model and conversation; backed by Cursor, Cognition, Cloudflare, Vercel, Jules, Amp, OpenCode, git-ai. Thoughtworks Radar: Assess (Apr 2026) [S]. **Entire** (Thomas Dohmke) — https://docs.entire.com/cli/checkpoints [V]: checkpoints bind prompts, transcript, tool activity, changed files and attribution to a commit via a trailer, stored on a side branch; web timeline and `entire blame`. Funding figures [S]. **git-ai, SpecStory**: not verified this session.

**Spec-driven development — Kiro, GitHub Spec Kit, Tessl** [S/M]. Böckeler (Oct 2025, https://www.martinfowler.com/articles/exploring-gen-ai/sdd-3-tools.html): three different practices under one name; Thoughtworks Radar "Assess". Practitioners complain about the volume of generated Markdown to review. No controlled evidence found.

**OpenAI Codex cloud, Google Jules, Copilot coding agent session logs, Devin session replay** [M]: each attaches logs or test citations to a PR. Not re-verified.

**CodeSee** — acquired by GitKraken, 14 May 2024 [S]; relaunched as "Codemaps" in early access. The pre-AI codebase-map company did not survive as a standalone product. **Swimm, Driver, Onboard AI, Bloop**: not verified this session.

## 5. Practitioner writing: what they converged on

- **Simon Willison** — "Your job is to deliver code you have proven to work", 18 Dec 2025, https://simonwillison.net/2025/Dec/18/code-proven-to-work/ [V]: manual proof (commands and output, or a screen recording) plus a test that fails when the implementation is reverted. *Agentic Engineering Patterns* (2026) [V]: "linear walkthroughs" built with Showboat, where every code snippet is pulled by a real command so it cannot be hallucinated; "interactive explanations" — an on-demand animation of an algorithm that worked for him when a written report and a walkthrough did not. He uses "cognitive debt" for losing track of agent-written core logic.
- **StrongDM "software factory"** via Willison, 7 Feb 2026 [V]: code must not be written or reviewed by humans. Validation by holdout end-to-end scenarios the agent cannot see, a probabilistic "satisfaction" score, and agent-built clones of third-party services. Willison doubts the cost ($1,000 of tokens per engineer per day).
- **OpenAI "Harness engineering"** — 11 Feb 2026, https://openai.com/index/harness-engineering/ [V]: ~1M lines, 1,500 PRs, zero hand-written code; review is almost entirely agent-to-agent; human attention is "the fixed constraint"; agents record before/after videos; architecture enforced by structural tests and linters; 20% of the week once went to cleaning up slop. "Give Codex a map, not a 1,000-page instruction manual" — the map is for the agent.
- **Thorsten Ball (Amp)** — 26 Nov 2026 [secondary, https://news.sulat.com/2026/11/27/thorsten-ball-agent-habits/]: line-by-line diff review is one route to confidence among several; reviewing before the agent has tested is backwards; wants "irrefutable proof that it works"; still reads load-bearing code (storage, security, cross-feature). "For a lot of changes I don't read it at all."
- **Mitchell Hashimoto** — 5 Feb 2026, https://mitchellh.com/writing/my-ai-adoption-journey [V]: give the agent a way to verify its own work; engineer the harness so a mistake never recurs; turn agent notifications off and check in on his own schedule.
- **Birgitta Böckeler** — 2 Apr 2026, https://martinfowler.com/articles/harness-engineering.html [V]: guides (before) and sensors (after), computational or inferential. Unsolved: behaviour correctness when intent was unclear, and trust in AI-written tests — "that's not good enough yet".
- **Kent Beck** — 25 Jun 2025, https://newsletter.kentbeck.com/p/augmented-coding-beyond-the-vibes [V]: three warning signs — loops, features he did not ask for, and cheating on tests.
- **Michaela Greiler** — 17 Jul 2026 [V]: agentic work turns first review into self-review by someone who shares the agent's assumptions. Remedy: restate intent independently, separate verified from inferred, challenge what the tests actually exercise.
- **Addy Osmani** — 14 Mar 2026 [V]: measure comprehension, not velocity.

Converged workflow: small scoped tasks → agent must run the thing and show proof → second-model review → human reads the interface and the load-bearing parts → recurring mistakes go into the harness. Diagrams are absent from every one of these accounts except as input for the agent.

## 6. Competitor table

| Product | Representation | Evidence it helps | Gap we could fill |
|---|---|---|---|
| Windsurf Codemaps | Task-prompted LLM map, line-linked, trace guides | None (vendor says unbenchmarked) | Not change-aware; no state; accuracy unverifiable |
| Devin Review | Grouped, ordered, explained hunks; bug flags | None | No behaviour evidence; no link to the request |
| Haystack | Ordered narrative (abandoned canvas) | None; founders say canvas confused reviewers | Same |
| Whiteboard | Agent-drawn sequence/ER/call-tree, AST diff, decision log | None | Agent describes itself; drift; read-only; nothing executed |
| Genesis | Business-flow map with changes and test verdicts per step | Self-run LLM-graded benchmark | Verdicts come from reading tests, not running anything |
| task-view / codechart | Agent-written change graph, pointers checked against Git, gaps listed | None | Labels unverified; no behaviour |
| PRLens | Animated architecture/data-flow diagram in PR comment | None | Same |
| Rasoi (research) | C4 architecture diff per agent edit | 12-developer field study, qualitative | No baseline; coarse; no "why" or prompt link |
| Vibe-GUIDE (research) | Live module graph with change tracker | RCT N=16: null on comprehension, better on relationships, worse on location | Verification still happened in code |
| CodeRabbit / Copilot review / Claude Code Review / Bugbot | Text findings, walkthrough, sequence diagram | Vendor metrics (71% actionable; <1% wrong; 16%→54%) | Finds bugs; does not build the owner's understanding |
| Cursor cloud agents | Video, screenshots, logs of the running app | Adoption only (30% of Cursor's merged PRs) | Shows the happy path the agent chose; no before/after diff of behaviour |
| Cursor Blame / Agent Trace / Entire | Line → model → conversation | None | Raw provenance; no synthesis into "what should I check" |
| Showboat (Willison) | Executed-command walkthrough document | Author's experience | Manual, linear, no change focus |
| StrongDM-style factory | No human view; holdout scenarios | Self-report | Opposite bet; relevant only if it wins |

What nobody ships: (1) a view derived from the session transcript rather than from the agent's self-description; (2) executed before/after behaviour evidence attached to the change; (3) a per-hunk split of requested vs unrequested behaviour change; (4) state ownership — who reads and writes each piece of shared state and how that set changed.

## 7. Do visual maps beat text summaries or plain diffs for reviewing AI changes?

No one has shown it. The evidence that exists:

- Vibe-GUIDE (RCT, N=16): graph ≈ chat on overall comprehension; better on relationships; worse on exact location; steadier pace on later tasks.
- Rasoi (field, N=12): useful for scope checks and spotting unexpected restructuring; no baseline.
- CodeVoyager: visual + LLM beats text chat for exploring unfamiliar code [S].
- Haystack: canvas tried and withdrawn for review.
- Tufano et al.: guidance anchors reviewers and does not save time.
- Willison: a written report and a walkthrough failed where an interactive animation of the behaviour worked.
- Leap: showing runtime values reduces over-reliance.

Reading: structure maps help orientation and "is this in scope". They do not help — and may hurt — locating and verifying. What helps verification is watching behaviour.

## 8. What this says we should do (ranked)

1. **Make behaviour evidence the first screen, not the map.** Before/after replayable checks, with every hunk classified as requested / unrequested behaviour change / inert. Goel et al. show the problem is large (44.6%) and that revert-and-probe can detect it; Willison, Ball, Cursor and OpenAI show practitioners already trust this kind of artefact. Nobody ships it for local changes.
2. **Turn the map into an index inside the editor.** Our pilot, Vibe-GUIDE, Haystack and the Codemaps thread all say the same thing: people verify in code. The map should be a way to jump and a set of marks on the code, not a place to stay.
3. **Build the state-ownership view.** Which entry points read and write each piece of shared state, and what this change added or removed from that set. It was the largest time cost in our pilot, the top HN criticism of Codemaps ("debugging is about state"), and no competitor has it.
4. **Check the change against the request.** We hold the transcript, so we hold the prompt. Show what was asked beside what changed and flag the remainder. Rasoi's participants asked for exactly this; "features I didn't ask for" is Beck's warning sign; constraint violations are a growing share of agent failures (Tang et al.).
5. **Always show what the view does not cover.** Changed lines with no node, behaviour with no check, files the agent never read. This counters anchoring (Tufano) and habituation (Yu). codechart, task-view and Genesis already do the first of these; we should not ship without it.
6. **For change review, order beats layout.** Present a linear, ranked sequence — behaviour-changing first, mechanical last and folded — with the map as a secondary overview. Two funded teams reached this independently.
7. **Adopt Agent Trace (and read Entire checkpoints) for provenance.** Emit and ingest the standard; keep our transcript parsing as one adapter among several. Otherwise we are tied to one agent's log format while the market goes agent-neutral.
8. **Design in the comprehension step.** Ask the reviewer to predict the behaviour change before revealing it, or to answer one question about state. The Anthropic data says the benefit goes to those who interrogate, not those who look.
9. **Evaluate against the real alternatives with an objective task.** Baselines: agent summary + ordered explained diff (Devin Review style) and a proof recording — not plain `git diff`. Task: find the seeded unrequested behaviour change (Oertel's mutation method). Measure detection, false alarms, time, and calibrated confidence, with participants who did not build the tool.
10. **Default to an end-of-turn digest; keep live view optional.** Rasoi users wanted it at evaluation moments; Hashimoto turns notifications off; Ball does not watch the agent.

## 9. What we are probably getting wrong

- **Treating the map as the product.** The field's only RCT is a null on comprehension, and one company withdrew its canvas. The defensible product is evidence about behaviour and scope; a map is one way to navigate to it.
- **Drawing calls when the question is state.** A map of entry points and calls answers "what reaches what". The expensive question in our pilot and in the Codemaps criticism is "who owns this state".
- **"Understand in seconds."** The data supports triage in seconds — in scope or not, behaviour changed or not, where to look. Understanding took 30–90 seconds per mutation even in toy Java functions. Promising more invites the Lazy-LGTM outcome with a nicer picture.
- **Benchmarking against plain Git diff.** That is a straw man in December 2026. Reviewers already have ordered explained diffs, AI review comments and agent-recorded demos.
- **Assuming the reviewer wants to read the code.** The most visible practitioners now read only load-bearing code, and some factories read none. If that spreads, the valuable function is deciding which code is load-bearing and proving the rest — not explaining all of it.
- **Trusting our own checks.** Replayable HTTP checks are tests. If the agent or the tool chooses them, they inherit the "AI-written tests" problem Böckeler flags. StrongDM's holdout idea — checks the agent never saw — is the relevant design.
- **Depending on the transcript.** It records what the agent did, not what the code does, and it does not exist for cloud agents, multi-agent runs or a colleague's PR. Competitors work from Git because Git is always there.
- **Measuring time and felt confidence.** METR shows felt speed is wrong by 40 points and wall-clock is unreliable. Vibe-GUIDE shows "tests passed" does not separate conditions. Rasoi shows confidence rises regardless.
- **Building alone what is becoming a feature.** Cognition, Cursor and GitHub each already own one piece (maps, proof videos, blame). A standalone viewer has to be much better on the one thing they lack — executed behaviour diff plus scope check — or it will be absorbed.
- **Anchoring risk in our own design.** A view that highlights "the consequential change" tells the reviewer where not to look. We have no evidence yet that ours avoids this.

## 10. Not covered or not verified

Search budget ran out, so these were not searched: CHI/UIST 2026 systems for agent-change review beyond those above; SpecStory and other transcript-to-narrative tools; git-ai; Qodo, Baz, Augment, Greptile, Sourcegraph Amp review features; Swimm, Driver, Onboard AI, Bloop current status; Kiro and Spec Kit empirical evaluations; Jules, Codex cloud and Copilot coding-agent review surfaces in 2026; property-based-test generation as a behaviour pin; Armin Ronacher's 2026 posts on review (blog index fetched, no directly relevant title found); the primaries for Yu et al. and Zhong et al.; GitClear, Faros 2026 and LinearB primaries; the Whiteboard HN thread itself. CodeVoyager and the reverted-changes paper are behind ACM's 403 and were read only as search summaries.
