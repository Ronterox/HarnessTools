# 3. How large companies make extreme codebases understandable and changeable

Prior-work survey, industrial practice. Researched 2026-12-04.

## How to read this

Every claim carries a verification mark:

- **[V]** read in the primary source during this session (paper PDF, official book chapter, or official engineering blog).
- **[S]** seen only in a search-result excerpt or a secondary summary of the primary source. Treat the number as probably right, not confirmed.
- **[U]** unverified: from memory or not reachable. Do not cite without checking.

The web-search budget for the session ran out part-way through. From that point I could only fetch URLs I already knew. The gaps this left are listed in section 9.

---

## 1. The short version

Large companies do not make huge codebases understandable by drawing them. None of Google, Meta, Microsoft, Amazon, Stripe, Uber or Shopify describes a code-level map as a primary comprehension tool. What they built, in rough order of how much weight it carries:

1. **Fast search plus click-through cross-references over the real code**, with every other tool linking into it.
2. **Constraints on the change, not aids for the reader**: small single-purpose changes, a written "what and why", a test plan, one owner who already knows the code.
3. **Machines that comment on the diff at review time**: static analysis, coverage, mutants, risk scores.
4. **Contracts and enforcement instead of comprehension**: tests as the contract ("Beyoncé rule"), types, visibility rules, ownership files.
5. **Rollout machinery that makes incomplete understanding survivable**: flags, canaries, automatic rollback.

Maps exist at scale only in two forms: coarse catalogs of services and owners (Backstage), and dependency graphs **derived from what actually ran** (Dapper). Shopify's attempt to draw static boundaries by domain is a documented cautionary tale.

The four pilot findings each have a direct industrial counterpart:

| Pilot finding | What industry found |
|---|---|
| Finding the place is separate from understanding it | Google: "where is it" is 16% of code searches; "what does it do" 26%; "how do I use it" 33.5%; "why" 16% |
| Reviewer left the map for the editor to read code | Google made Code Search the canonical address of every line and has other tools link to it rather than embed code |
| Largest cost was state ownership and lifetime | Microsoft: the most-deferred information needs are design intent and "cause of a program state"; reviewers need "purpose, invariants, APIs" |
| Behaviour-changing edit left all tests green | Hyrum's Law; Google surfaces surviving mutants and coverage in review; reviewers are told to ask whether "tests actually fail when the code is broken" |

---

## 2. What developers ask of the codebase, and how they answer it

This is the most direct evidence for what the tool should answer.

### 2.1 Google code search study

**Source:** Sadowski, Stolee, Elbaum, "How Developers Search for Code: A Case Study", ESEC/FSE 2015. https://research.google/pubs/how-developers-search-for-code-a-case-study/ (PDF: https://static.googleusercontent.com/media/research.google.com/en//pubs/archive/43835.pdf)

**What it is:** Logs from 27 Google developers plus 394 short surveys shown just before a search. [V]

**Numbers [V]:**

- An average of 5 search sessions and 12 queries per workday (median 6 queries).
- Sessions are short: median 90 seconds, one or two queries. Average query is 1.85 words. 26.5% of queries use the `file:` path operator to narrow scope.
- Question being answered (259 coded responses):

| Category | Share | Largest sub-question |
|---|---|---|
| Example code needed (How) | 33.5% | "How should a function be called" 22% |
| Exploring or reading code (What) | 26% | "Check implementation details" 20% |
| Code localization (Where) | 16% | "Where a class is instantiated" (reachability) 8.5% |
| Determine impact (Why) | 16% | "Why is something failing" 10%; "side effects of a proposed change" 1.5% |
| Metadata (Who and When) | 8.5% | "Who last touched" 5%; "who can approve" 3.5% |

- Activity at the moment of search: working on a change 39%, triaging a problem 22%, reviewing a change 15%, exploring 12%, designing a feature 6%.
- Familiarity with the code searched: very familiar 17%, somewhat 44%, not familiar 37%.
- What they wanted to learn: how code works 46%, how to use it 21%, code attributes such as location or owner 12%, how code changed 8%.

**Why it matters:** Developers search even code they know well. Pure "where" is a minority question. Nearly half of searches are about how code works, which is answered by reading code, not by locating it.

### 2.2 The same breakdown in the Google book

**Source:** *Software Engineering at Google* (2020), ch. 17 "Code Search". https://abseil.io/resources/swe-book/html/ch17.html [V]

- Repeats the split: How about one third, What about one quarter, Where about 16%, Why about 16%, Who/when about 8%.
- Well over a million queries per day.
- Latency is a product requirement: a UI "is considered responsive if latencies are below 200 ms"; median server-side search latency is under 50 ms.
- One extra second per search at that volume is estimated to cost about 35 full-time engineers.
- Adding Kythe cross-references shifted use from searching toward browsing by clicking.
- Reasons it is a separate web tool and not the IDE: scale, zero setup for any code, a shared index, and "every click on a symbol can mean something" when there is no edit cursor.
- Code Search links are the canonical location of a source file. Log viewers, stack frames, compiler errors and docs all link into it.

### 2.3 Microsoft information needs

**Source:** Ko, DeLine, Venolia, "Information Needs in Collocated Software Development Teams", ICSE 2007. https://faculty.washington.edu/ajko/papers/Ko2007InformationNeeds.pdf [V]

- 17 developers observed at Microsoft; 21 information types catalogued.
- Most frequently sought: awareness of artifacts and of coworkers' activity.
- "The most often deferred searches included knowledge about design and program behavior, such as why code was written a particular way, what a program was supposed to do, and the cause of a program state."
- "Developers often had to defer tasks because the only source of knowledge was unavailable coworkers."

**Source:** LaToza, Venolia, DeLine, "Maintaining Mental Models: A Study of Developer Work Habits", ICSE 2006. https://www.microsoft.com/en-us/research/publication/maintaining-mental-models-a-study-of-developer-work-habits/ [V, abstract only]

- Developers spend heavy effort recovering implicit knowledge by reading code and interrupting teammates; design rationale lives in people's heads.

### 2.4 What this adds up to

At scale the routing is roughly: **search** for "how do I use" and "where"; **click-through navigation on real code** for "what does it do"; **history and the review record** for "why"; and **the owner** for intent, invariants and the cause of a state. The last category is the one tools serve worst, and it is the one the pilot identified as the largest cost.

For a solo developer reviewing agent-written code, "ask the owner" has a new, cheap equivalent: the agent that wrote the code still has the rationale at the moment of writing. That is an advantage large companies never had.

---

## 3. Google

### 3.1 Monorepo

**Source:** Potvin & Levenberg, "Why Google Stores Billions of Lines of Code in a Single Repository", CACM 59(7), 2016. https://research.google/pubs/why-google-stores-billions-of-lines-of-code-in-a-single-repository/

- January 2015: about 1 billion files, 9 million source files, 2 billion lines, 35 million commits, 86 TB. [S]
- About 25,000 developers; about 16,000 human changes and 24,000 automated commits per day. [S, via a secondary summary of the paper; the CACM full text returned 403]
- The 2020 book (ch. 16, https://abseil.io/resources/swe-book/html/ch16.html) gives roughly 50,000 engineers and 60,000 to 70,000 commits per workday, with fewer than 10 of about 1,000 teams keeping long-lived branches. [V]

**Why it works:** One version of everything, trunk-based development, and incomplete features disabled at runtime instead of hidden on branches. The monorepo is workable only because of the tools below.

**Solo equivalent:** Already true: one repo, one version. The part to copy is "disable unfinished behaviour at runtime instead of branching", so that each agent change is small and landable.

### 3.2 Code Search and Kythe

Covered in 2.1 and 2.2. Kythe is a language-neutral graph of definitions, references and types that many clients share: https://kythe.io/docs/kythe-overview.html [V]. Meta's Glean is the same idea (4.1).

**Solo equivalent:** A language server or a prebuilt index gives the same definition and reference graph at single-repo scale for free. The lesson is not "build an index"; it is "the index is consumed as click-through on real code, in under 200 ms, and everything else deep-links to it".

### 3.3 Code review: Critique

**Sources:** Sadowski, Söderberg, Church, Sipko, Bacchelli, "Modern Code Review: A Case Study at Google", ICSE-SEIP 2018, https://research.google/pubs/modern-code-review-a-case-study-at-google/ (PDF https://sback.it/publications/icse2018seip.pdf) [V]; book ch. 9 https://abseil.io/resources/swe-book/html/ch09.html and ch. 19 https://abseil.io/resources/swe-book/html/ch19.html [V].

**Numbers from the paper (9 million reviewed changes, 12 interviews, 44 survey responses) [V]:**

- Median change is 24 lines. Over 35% of changes touch one file; about 90% touch fewer than 10 files; over 10% change a single line.
- Fewer than 25% of changes have more than one reviewer; median reviewer count is 1.
- Median wait for first feedback is under an hour for small changes and about 5 hours for very large ones. Median for the whole review is under 4 hours. Microsoft and AMD comparisons in the paper are 15 to 24 hours.
- Median developer authors about 3 changes a week and reviews about 4.
- Developers spend 3.2 hours a week reviewing (median 2.6).
- 97% are satisfied with Critique.
- The original motive for review at Google was "to improve code understandability and maintainability", not defect finding. Current expectations: education, maintaining norms, gatekeeping, accident prevention.

**Three approvals [V, book ch. 9]:** a correctness-and-comprehension check (LGTM) from any engineer, approval from an owner of the directory, and readability approval for the language. Often one person provides all three.

**Tool design [V, book ch. 19]:**

- Diff with intraline changes, move detection, and Kythe cross-references inside the diff.
- Analyzer results appear as comments on the change; fixes apply in a couple of clicks.
- An "attention set" says whose turn it is.
- "Critique favors links over embedding to keep the review focused." Test coverage is the one exception, shown in the line gutter.

**Why it works:** Changes are small enough that one familiar reviewer can read every line. The reviewing guide says reviewers should "look at every line" and "be sure that you understand what all the code is doing", and that if they cannot, the author must clarify first (https://google.github.io/eng-practices/review/reviewer/looking-for.html) [V].

**Solo equivalent:** The human is the single reviewer and owner. What can be automated is everything Critique puts around the diff: cross-references in the diff, analyzer comments, coverage in the gutter, and a per-change record of why.

### 3.4 Small changes and change descriptions

**Sources:** https://google.github.io/eng-practices/review/developer/small-cls.html and https://google.github.io/eng-practices/review/developer/cl-descriptions.html [V]

- "100 lines is usually a reasonable size for a CL, and 1000 lines is usually too large." The book says about 200 lines. Spread matters: 200 lines in one file may be fine, the same across 50 files usually is not.
- One self-contained change. Refactorings go in a separate change from behaviour changes. Tests go in the same change as the logic they cover.
- Reviewers may reject a change solely for being too large.
- A description must say what and why, including "decisions that aren't visible in the code". "Fix bug" is called inadequate.

**Why it works:** It moves the cost of comprehension from the reader to the author, who has the context.

**Solo equivalent:** This is the highest-value thing an agent can do automatically. An agent can be required to deliver work as a stack of small, single-purpose changes, each with a what/why, and to separate pure refactors from behaviour changes. Where it did not, the change can be split afterwards (see ClusterChanges, 5.3).

### 3.5 OWNERS and readability

**Sources:** book ch. 9 [V]; book ch. 3 https://abseil.io/resources/swe-book/html/ch03.html [V].

- Every directory has owners; an owner must approve changes to it.
- About 20% of engineers are in the readability process at any time; 1 to 2% are readability reviewers. Changes by authors with readability "take statistically significantly less time to review and submit" (no effect size given).
- New hires "can take around six months" to ramp up.

**Why it works:** It guarantees that at least one approver already has the mental model. Microsoft measured how much that matters (5.1, 5.2).

**Solo equivalent:** There is no second person. The nearest substitute is a per-area record of what the developer has already read and approved, so the tool knows where their mental model is thin and can spend their attention there.

### 3.6 Static analysis at review time: Tricorder

**Sources:** Sadowski et al., "Lessons from Building Static Analysis Tools at Google", CACM 61(4), 2018, https://research.google/pubs/lessons-from-building-static-analysis-tools-at-google/ [V, abstract]; book ch. 20 https://abseil.io/resources/swe-book/html/ch20.html [V].

- More than 50,000 code review changes analysed per day; over 100 analyzers, most contributed from outside the core team.
- Overall effective false-positive rate just below 5%. New checks must stay under 10%. An "effective false positive" is any finding the developer did not act on, correct or not.
- Authors apply suggested fixes about 3,000 times a day; reviewers click "Please fix" thousands of times a day; about 250 "Not useful" clicks a day.
- Analyzers whose "Not useful" rate stays high are turned off.

**Why it works:** Findings appear on the diff, when the author is already changing that code, and each comes with a fix.

**Solo equivalent:** Fully automatable. The transferable rules are: comment on the diff only, attach a fix, measure whether findings are acted on, and remove any check that is ignored.

### 3.7 Tests as the contract, and their known limits

**Sources:** book ch. 1 https://abseil.io/resources/swe-book/html/ch01.html, ch. 11 https://abseil.io/resources/swe-book/html/ch11.html, ch. 12 https://abseil.io/resources/swe-book/html/ch12.html [V].

- **Beyoncé Rule:** "If you liked it, then you shoulda put a test on it." Policy consequence: if an infrastructure change breaks a product and no CI test caught it, "it is not the fault of the infrastructure change."
- **Hyrum's Law:** "With a sufficient number of users of an API, it does not matter what you promise in the contract: all observable behaviors of your system will be depended on by somebody."
- Coverage "only measures that a line was invoked, not what happened as a result."
- Kinds of change and what they should do to existing tests: pure refactorings, new features and bug fixes should not require changing existing tests. "Changing a system's existing behavior is the one case when we expect to have to make updates to the system's existing tests."

**Mutation testing in review:** Petrović & Ivanković, "State of Mutation Testing at Google", ICSE-SEIP 2018, https://research.google/pubs/state-of-mutation-testing-at-google/ [V, abstract]; Petrović et al., "Practical Mutation Testing at Scale", 2021, https://research.google/pubs/practical-mutation-testing-at-scale-a-view-from-google/ [V, abstract].

- Mutants are generated only for the changed lines, filtered to interesting ones, capped per line and per review, and shown as review comments.
- Used by more than 24,000 developers on more than 1,000 projects (2021 paper); about 30% of diffs with coverage (2018 paper).

**Coverage in review:** Ivanković et al., "Code Coverage at Google", ESEC/FSE 2019, https://research.google/pubs/code-coverage-at-google/ [V, abstract]. Coverage is computed per changeset and shown in review.

**Why it matters:** This is the industrial answer to "a behaviour-changing edit left all tests green". Google does not trust a green run. It asks, on the diff, "would any test have noticed if this line were wrong?"

**Solo equivalent:** Fully automatable and cheap at single-repo scale. For the changed lines only: which are covered, and which mutants survive. Also a free signal from the ch. 12 rule: a change that alters behaviour but touches no existing test, or a "refactor" that needed test edits, is suspicious by construction.

### 3.8 Large-scale changes and Rosie

**Source:** book ch. 22 https://abseil.io/resources/swe-book/html/ch22.html [V].

- 10 to 20% of the changes in a project are the result of large-scale changes.
- Rosie splits a huge change along project and ownership boundaries and sends each shard through its own test, mail and submit pipeline.
- Machine-generated shards "are often given only cursory review". Global approvers examine only the anomalous subset.
- What makes it possible: tests ("Without good tests, such work would be impossible"), static types, and automated formatting.

**Why it matters:** This is 15 years of experience with machine-written changes that nobody reads closely. The safety comes from the change being mechanical and uniform, from tests, and from sharding by owner, not from a human understanding each edit.

**Solo equivalent:** Classify the agent's edits. Mechanical, uniform edits (renames, signature propagation, formatting) can be collapsed to "N sites, same transformation, tests pass" and given cursory review. Human attention goes to the remainder.

### 3.9 Documentation, design docs, knowledge sharing

**Sources:** book ch. 10 https://abseil.io/resources/swe-book/html/ch10.html [V]; Malte Ubl, "Design Docs at Google", 2020, https://www.industrialempathy.com/posts/design-docs-at-google/ [V].

- The wiki failed: when it was retired "around 90% of the documents had no views or updates in the previous few months". Documentation was the top complaint in developer surveys.
- What worked was docs stored next to the code, reviewed like code, with an owner and a freshness date (g3doc).
- Design docs record goals, non-goals, the design, and above all alternatives considered and trade-offs. Large projects 10 to 20 pages; a 1 to 3 page "mini design doc" for incremental work. Not worth writing when there are no real trade-offs.

**Why it works:** It captures rationale at decision time, by the person who has it, in a place that is versioned with the code.

**Solo equivalent:** The agent has the rationale at write time. A short decision record per consequential change (what was chosen, what was rejected, what invariant now holds) can be generated automatically and stored with the code. Free-floating generated documentation will go stale exactly as the wiki did; records attached to a change and to the code they describe will not.

### 3.10 Build visibility

**Source:** book ch. 18 https://abseil.io/resources/swe-book/html/ch18.html [V].

- "It is usually best to minimize visibility as much as possible." Internal targets are restricted to the owning team's directories.
- Strict transitive dependencies: a target must declare what it uses directly.
- Small modules: roughly one package, one target, one BUILD file per directory.

**Why it works:** It makes "what can this change affect" a fact the build can answer, not something a reader must work out.

**Solo equivalent:** Partially automatable. The tool can detect when a change creates a new dependency edge between areas that were not connected before, and show only that. That is a far smaller and more useful picture than the whole graph.

### 3.11 Google in the AI period

- "We achieved the highest impact with UX that naturally blends into users' workflows." Features that required the user to remember to trigger them "have failed to scale." Completion acceptance 37%, assisting 50% of code characters; more than 8% of review comments addressed with AI help. Source: "AI in software engineering at Google: Progress and the path ahead", 2024, https://research.google/blog/ai-in-software-engineering-at-google-progress-and-the-path-ahead/ [V]
- "The code author increasingly becomes a reviewer." Same source. [V]
- "More than a quarter of all new code at Google is generated by AI, then reviewed and accepted by engineers." Alphabet Q3 2024 remarks, https://blog.google/inside-google/message-ceo/alphabet-earnings-q3-2024/ [V]
- Resolving review comments with ML: authors spend about 60 minutes of active time per change addressing comments; suggested edits surfaced beside the comment; over 70% of applied edits happen in the review tool, not the IDE. https://research.google/blog/resolving-code-review-comments-with-ml/ (2023) [V]
- AutoCommenter: about 40% of its comments resolved; even a few bad comments erode trust; no significant change in review duration. https://arxiv.org/html/2405.13565v1 (2024) [V]
- DIDACT trains on developer activity histories (edits, review dialogue, build errors), not only finished code. https://research.google/blog/large-sequence-models-for-software-development-activities/ (2023) [V]
- LLM migrations: in one migration 80% of landed code modifications were fully AI-authored; "reviews and change rollouts still require a human operator and can quickly become bottlenecks"; work was deliberately slowed "to avoid overwhelming the teams that had to do the reviews". https://arxiv.org/abs/2501.06972 (2025) [V]

I found no Google publication describing a new method for reviewing AI-written code. The published position is that AI output goes through the same review as human output, and that human review capacity is the limiting step.

---

## 4. Meta

### 4.1 Glean and diff sketches

**Source:** "Indexing code at scale with Glean", 2024, https://engineering.fb.com/2024/12/19/developer-tools/glean-open-source-code-indexing/ [V]

- A shared, precomputed fact store about code, queried in about a millisecond.
- Uses: code navigation, search, documentation, dead-code detection, test selection, retrieval for AI assistants.
- It indexes diffs too and produces "a mechanical summary of the changeset that we call a diff sketch", listing changes in machine-readable form. Reviewers get go-to-definition and type-on-hover on changed code.

**Solo equivalent:** A "diff sketch" is close to what the tool needs: a structural summary of a change (symbols added, removed, signatures changed, new callers, new dependencies) computed mechanically, not written by a model.

### 4.2 Stacked diffs, Sapling, test plans

**Sources:** "Sapling: Source control that's user-friendly and scalable", 2022, https://engineering.fb.com/2022/11/15/open-source/sapling-source-control-scalable/ [V]; Phabricator user guide, test plans, https://secure.phabricator.com/book/phabricator/article/differential_test_plans/ [V].

- "A full feature will consist of many of these small, incremental, individually reviewed commits on top of one another." "Commits become smaller, easier to reason about, and easier to review."
- Phabricator requires a test plan by default: "a repeatable list of steps which document what you have done to verify the behavior of a change", including error cases and a revert plan.
- Meta's own risk model takes "the diff title, test plan, and unidiff" as input, which confirms the test plan is a standard field of a Meta diff (4.4). [V]
- Whether Meta makes the field mandatory for every diff internally: [U].

**Solo equivalent:** An agent can be required to state, per change, what it ran and what it observed, in a form the human can re-run. That turns "tests are green" into "this specific behaviour was exercised this way".

### 4.3 Static analysis at diff time: Infer

**Source:** Distefano, Fähndrich, Logozzo, O'Hearn, "Scaling Static Analyses at Facebook", CACM 62(8), 2019. https://cacm.acm.org/research/scaling-static-analyses-at-facebook/ (text read from https://6826.csail.mit.edu/2020/papers/facebook-infer-cacm.pdf) [V]

- Same analysis, same false-positive rate (under 20%): as a batch bug list the fix rate "was near zero"; shown at diff time "the fix rate rocketed to over 70%".
- Their explanation: at diff time the developer already has the context loaded and the finding is relevant to what they are changing.
- Over 100,000 reported issues fixed before reaching production.

**Why it matters:** This is the strongest single number on where to put information. Location in the workflow dominated the quality of the analysis.

### 4.4 Diff Risk Score

**Sources:** "Diff Risk Score: AI-driven risk-aware software development", 2025, https://engineering.fb.com/2025/08/06/developer-tools/diff-risk-score-drs-ai-risk-aware-software-development-meta/ [V]; Abreu et al., "Moving Faster and Reducing Risk: Using LLMs in Release Deployment", 2024, https://arxiv.org/html/2410.06351v1 [V].

- Predicts the chance a diff causes a production incident.
- A plain logistic regression on about a dozen features caught 18.7% of incidents by gating the riskiest 5% of diffs, 27.9% at 10%, 84.6% at 50%. The best fine-tuned LLM reached 26.2%, 42.3% and 88.5%.
- Features that survived selection: size relative to file, number of files, number of past authors of those files, prior incidents in the file or folder, file complexity, whether the author created the file, the author's history.
- Let Meta land more than 10,000 changes during a freeze. 19 internal uses, including reviewer selection and test selection.

**Solo equivalent:** A cheap, explainable risk rank over the agent's changes: size, spread, churn history, whether the developer has ever read that file, whether it touches shared state. It does not need to be accurate to be useful; it only has to order where the human looks first.

### 4.5 Review speed work

**Source:** "Improving code review time at Meta", 2022, https://engineering.fb.com/2022/11/16/culture/meta-code-review-time-improving/ [V]

- Median time in review was a few hours; the 75th percentile was the problem and correlated with dissatisfaction.
- They track "Eyeball Time", the time reviewers actually look at a diff, as a guardrail against rubber-stamping.

**Solo equivalent:** Eyeball time per change is trivially measurable and is an honest signal of what the developer has and has not looked at.

### 4.6 Other Meta items

- **SapFix (2018):** generates candidate fixes, tests them, then sends them to a human for approval; never lands on its own. https://engineering.fb.com/2018/09/13/developer-tools/finding-and-fixing-software-bugs-automatically-with-sapfix-and-sapienz/ [S]
- **CodeCompose (2023):** 22% acceptance, about 8% of typed code. https://arxiv.org/abs/2305.12050 [S]
- **Bootcamp:** six weeks, real tasks from day one, mentors review all code, team chosen at the end. https://engineering.fb.com/2009/11/19/production-engineering/facebook-engineering-bootcamp/ [S] Onboarding is done by making small real changes under review, not by studying the system.
- **"What makes a code change easier to review":** I believe this is Ram et al., ESEC/FSE 2018, a Mozilla and open-source study, not a Meta one. [U]

---

## 5. Microsoft

### 5.1 Review is understanding, not bug-finding

**Source:** Bacchelli & Bird, "Expectations, Outcomes, and Challenges of Modern Code Review", ICSE 2013. https://web.eecs.umich.edu/~weimerw/2018-481/readings/codereview.pdf [V]

- Finding defects is the top stated motivation, but defect comments were 14% of 570 classified comments (fourth of nine categories) and "mostly address 'micro' level and superficial concerns". Code improvements were 29%. Understanding was the second most frequent category.
- "Understanding is the main challenge when doing code reviews."
- 91% of 873 developers say unfamiliar files take longer to review, because of the need to "learn enough about the files being modified to understand their purpose, invariants, APIs".
- "When reviewing a small, unfamiliar change, it is often necessary to read through much more code than that being reviewed."
- 82% say reviewers familiar with the files give different feedback: deeper, more conceptual, more likely to find subtle defects.
- To understand a change, reviewers read the description, try to run the code, and 20 to 40% of the time go and talk to the author.
- Review tools "deliver only basic support for the understanding needs of reviewers".

### 5.2 Usefulness depends on familiarity and size

**Source:** Czerwonka, Greiler, Tilford, "Code Reviews Do Not Find Bugs", ICSE-SEIP 2015. https://www.microsoft.com/en-us/research/wp-content/uploads/2015/05/PID3556473.pdf [V] (summarises Bosu, Greiler, Bird, "Characteristics of Useful Code Reviews", MSR 2015, about 1.5 million comments across five projects [S])

- About 15% of review comments indicate a possible defect; at least 50% concern long-term maintainability.
- A reviewer with no prior exposure to the code has about 33% of comments judged useful. By the third review of the same area it is about 67%; by the fourth it matches the project average.
- Usefulness falls as the number of files rises, noticeably from 20 files upward.
- Developers spend about six hours a week reviewing; median time to sign-off is about 24 hours.

### 5.3 Splitting tangled changes: ClusterChanges

**Source:** Barnett, Bird, Brunet, Lahiri, "Helping Developers Help Themselves: Automatic Decomposition of Code Review Changesets", ICSE 2015. https://www.microsoft.com/en-us/research/wp-content/uploads/2016/02/barnett2015hdh.pdf [V]

- Partitions the changed regions of a changeset using definition-use relationships.
- Over 1,000 changesets: 45% had one non-trivial partition; nearly 42% had more than one.
- In a study with 20 developers, most agreed with the automatic partitions and wanted the tool.

**Solo equivalent:** Directly applicable and automatic. An agent's change is very often several changes in one. Partitioning it by def-use lets the human review one coherent piece at a time.

### 5.4 Review in the trenches

**Source:** MacLeod, Greiler, Storey, Bird, Czerwonka, "Code Reviewing in the Trenches" (IEEE Software 2018); read as the appendix tech report MSR-TR-2016-27. https://www.microsoft.com/en-us/research/wp-content/uploads/2016/05/MS-Code-Review-Tech-Report-MSR-TR-2016-27.pdf [V]

- 911 survey respondents.
- Reviewers struggle with large reviews and with "understanding the code's purpose, understanding the motivations for the change, and understanding how the change was implemented".
- Only 26% of respondents said they write a description of the change when preparing a review.
- A reviewer on an incomprehensible change: "you can't add any value because they are just going to explain it to you and you're going to parrot back what they say."
- Recommended practice for authors: small, incremental changes, with a description.

### 5.5 Ownership and quality

**Source:** Bird, Nagappan, Murphy, Gall, Devanbu, "Don't Touch My Code! Examining the Effects of Ownership on Software Quality", ESEC/FSE 2011. https://www.microsoft.com/en-us/research/wp-content/uploads/2016/02/bird2011dtm.pdf [V, abstract]

- In Windows Vista and Windows 7, the number of low-expertise contributors to a component and the share owned by its top owner both relate to pre-release faults and post-release failures.

**Why it matters for this project:** An agent is, in effect, a contributor making edits to components nobody on the team owns in the sense of holding the mental model. The Microsoft data predicts that is where defects concentrate.

### 5.6 Other Microsoft items

- **CODEMINE** (Czerwonka et al., IEEE Software 2013): a company-wide store of engineering process data used for analytics. https://www.microsoft.com/en-us/research/publication/codemine-building-a-software-development-data-analytics-platform-at-microsoft/ [V, abstract]
- **Begel & Simon, "Novice Software Developers, All Over Again"**, ICER 2008: new hires' difficulties are mostly social and organisational, explained by newcomer socialisation. https://www.microsoft.com/en-us/research/publication/novice-software-developers-all-over-again/ [V, abstract only]

---

## 6. Others

### 6.1 Shopify: packwerk

**Source:** "A Packwerk Retrospective", https://shopify.engineering/a-packwerk-retrospective [V]

- Worked: freezing existing violations and blocking new ones; guarding the base layer.
- Did not work: privacy checks (removed in 3.0); the tool gives "no guidance" on what the dependency graph should be; developers grouped code by name, not by how it runs. Boundaries drawn by domain did not match how code actually executes: "the utopia we had imagined simply did not exist."
- "Running code, more than any metric, will always be the best indicator of real progress."
- Packwerk is "no longer as central as it once was".

**Why it matters:** A static structure diagram can look tidy and be wrong about behaviour. This is the closest industrial evidence against trusting a statically derived map.

### 6.2 Stripe: Sorbet

**Source:** "Sorbet: Stripe's type checker for Ruby", https://stripe.dev/blog/sorbet-stripes-type-checker-for-ruby [V]

- Built because by 2017 new engineers struggled to learn a multi-million-line Ruby codebase and engineers hesitated to make sweeping changes.
- Now over 15 million lines in 150,000 files; 85% of non-test files strictly typed; errors reported in milliseconds for 80% of edits.
- The benefit engineers report first is navigation: jump-to-definition and hover in the editor.

**Why it matters:** Stripe's answer to "the codebase is hard to understand" was types plus editor navigation, not a visual.

### 6.3 Uber: Piranha

**Source:** "Introducing Piranha", 2020, https://www.uber.com/blog/piranha/ [V]

- Automatically generates diffs deleting code behind stale feature flags and sends each to the flag's author, who lands, edits or rejects it. About 2,000 flags removed. Acceptance rate not stated.
- Shows the cost side of flags: left alone they become dead paths that confuse readers.
- "ShadowReader" is not an Uber tool as far as I can tell (I believe it came from another company); "Ballast" is Uber's load-testing system. [U]

### 6.4 Spotify: Backstage

**Source:** "How we use Backstage at Spotify", 2020, https://engineering.atspotify.com/2020/4/how-we-use-backstage-at-spotify [V]

- A catalog of every service with its owner, APIs and docs, searchable in one place.
- Spotify says it "cut engineer onboarding time in half". Secondary sources give 55%, or 60 days to 20 days, measured as time to the tenth pull request. [S]

**Why it matters:** The map that works at scale is coarse (components and owners), automatically populated, and its main job is to answer "who owns this and where are its docs".

### 6.5 Tracing: Dapper and Canopy

**Sources:** Sigelman et al., "Dapper, a Large-Scale Distributed Systems Tracing Infrastructure", Google TR 2010, https://research.google/pubs/dapper-a-large-scale-distributed-systems-tracing-infrastructure/ [V]; Kaldor et al., "Canopy", SOSP 2017, https://cs.brown.edu/~jcmace/papers/kaldor2017canopy.pdf [S].

- Dapper design goals: low overhead, no application-level changes, deployed everywhere.
- About 200 engineers use the Dapper UI on a typical weekday, 750 to 1,000 distinct users a week. That is a small fraction of engineering: tracing is a specialist tool, not everyday navigation.
- "Even our best and most experienced engineers routinely guess wrong about the root cause of poor end-to-end performance."
- Service dependencies are inferred from traces because they cannot be reliably derived "through configuration information alone".
- Canopy: about a billion traces a day. [S]

**Why it matters:** When large companies want a dependency map they can trust, they derive it from execution, not from source.

### 6.6 Amazon

**Sources:** "Automating safe, hands-off deployments", Amazon Builders' Library, https://aws.amazon.com/builders-library/automating-safe-hands-off-deployments/ [V]; "Operational Readiness Reviews", AWS Well-Architected, 2022, https://docs.aws.amazon.com/wellarchitected/latest/operational-readiness-reviews/wa-operational-readiness-reviews.html [V].

- Every change needs a teammate's approval; "the pipeline will block any unreviewed commits".
- Then: pre-production stages, a one-box stage taking at most 10% of traffic, regional waves, bake times of 1 hour to 12 hours, automatic rollback on alarm. A full rollout takes four or five business days.
- "Most deployments aren't actively watched by a team member."
- ORR: lessons from past incidents turned into a checklist of questions teams self-assess against.

**Why it matters:** Amazon accepts that review will miss things and spends its effort on limiting the damage and reversing automatically.

### 6.7 LinkedIn

**Source:** "Scaling Collective Code Ownership with Code Reviews", 2018, https://www.linkedin.com/blog/engineering/developer-experience-productivity/scaling-collective-code-ownership-with-code-reviews [V]

- Review is mandatory; anyone can submit to any repository; tooling finds the owners.
- Guidance: changes around 200 lines and not over 400; under 300 lines per hour; sessions of about 60 minutes.

### 6.8 Not researched

Sourcegraph (code intelligence, batch changes), OpsLevel, Cortex and Jaeger were in the brief. I did not reach primary sources for them before the search budget ran out. [U]

---

## 7. The organisational answers: what substitutes for comprehension

"You don't need to understand everything; you need contracts" is a fair summary of large-company practice, with one caveat: someone always understands each piece. The practices divide into three groups.

**Group A. Reduce what has to be understood per change**

| Practice | Substitutes for | Solo developer with an agent |
|---|---|---|
| Small, single-purpose changes | Holding a large change in your head | Automatic: instruct the agent, or split after the fact |
| Refactor separate from behaviour change | Working out which edits matter | Automatic: classify edits; collapse mechanical ones |
| What/why description, test plan | Reconstructing intent | Automatic: the agent has it at write time |
| Decomposition of tangled changes | Untangling by reading | Automatic: def-use partitioning |

**Group B. Let a machine or a contract hold the knowledge**

| Practice | Substitutes for | Solo developer with an agent |
|---|---|---|
| Tests as contract | Knowing all callers' expectations | Partly: tests exist, but agent-written tests share the agent's blind spots |
| Mutation and coverage on the diff | Trusting green | Automatic and cheap at this scale |
| Types | Tracing data shapes by hand | Automatic where the language has them |
| Visibility and dependency rules | Knowing what a change can reach | Partly: detect new cross-area edges automatically; someone must still decide the boundaries |
| Static analysis at diff time | Remembering every pitfall | Automatic |
| Risk score | Reading everything equally | Automatic |

**Group C. Make incomplete understanding survivable**

| Practice | Substitutes for | Solo developer with an agent |
|---|---|---|
| Feature flags | Certainty before landing | Adoptable; needs cleanup discipline |
| Canary, staged rollout, auto-rollback | Predicting production behaviour | Only if the app has real traffic; cheap revert is the local equivalent |
| Checklists from past incidents | Remembering past mistakes | Automatic: every bug the human catches becomes a standing check |

**What does not transfer.** Ownership and readability rest on a second person who already holds the mental model. Microsoft's data shows that person's familiarity is what makes review useful. A solo developer has no such person. This is the real gap, and it is the gap the project is aimed at. Industry's answer for building that familiarity is repeated exposure through small reviewed changes (33% to 67% useful by the third review; Meta bootcamp), not study of an overview.

---

## 8. What this says we should do

Ranked by expected effect on "understand a change and own the next edit".

1. **Make the change small before making it visible.** Deliver agent work as a stack of single-purpose pieces, pure refactors separated from behaviour changes, mechanical edits collapsed. Split tangled changes automatically by def-use. Evidence: Google median 24 lines; Microsoft 42% of changesets are several changes; usefulness drops with size.
2. **Attach intent to each piece at write time.** What, why, alternatives rejected, invariant now relied on, how it was verified. The agent is the absent owner; capture what it knows before it is gone. Evidence: design intent is the most-deferred information need; only 26% of Microsoft authors wrote descriptions and reviewers named that as a core difficulty.
3. **Never trust green. Show, on the changed lines, what the tests would not notice.** Coverage and surviving mutants for the diff; flag behaviour changes with no test change and refactors that needed test edits. Evidence: Google surfaces both in review; Hyrum's Law; the pilot's own finding.
4. **Put the developer in real code, in their editor, immediately.** Treat the map as an index whose every element opens the code, with definition and reference click-through and sub-200 ms response. Evidence: Code Search as canonical location; Critique links instead of embedding; Stripe's reported benefit is editor navigation.
5. **Rank the change by risk and by the developer's unfamiliarity, and say why.** Size, spread, churn, shared state touched, whether the developer has read this area. Evidence: a dozen-feature regression catches about 28% of incidents in the top 10% of diffs; familiarity doubles review usefulness.
6. **Put every finding on the diff, with a fix, and delete checks that are ignored.** Evidence: 0% to 70% fix rate from placement alone; Tricorder's under-10% effective-false-positive rule.
7. **Show only what the change did to the structure.** New dependency edges, new writers to shared state, new entry points, changed signatures: a mechanical "diff sketch". Evidence: Glean diff sketches; visibility rules exist to make exactly this question answerable.
8. **Derive structure from execution where possible.** If the map claims A reaches B, prefer evidence from a run. Evidence: Dapper infers dependencies from traces because static configuration is unreliable; Shopify's static boundaries did not match runtime.
9. **Build familiarity through repeated small reviews, and track it.** Record which areas the developer has read and approved, and their eyeball time. Evidence: usefulness reaches the long-term average by the fourth review of an area; Meta's eyeball-time guardrail.
10. **Make reversal cheap and visible.** One action to undo a piece of the stack; unfinished behaviour behind a switch. Evidence: Amazon and Google both accept that review misses things and invest in rollback.

---

## 9. What we are probably getting wrong

- **Leading with a map.** No company surveyed uses a code-level map as the main comprehension tool. The ones that could afford to build anything built search, click-through navigation and constraints on the change. The pilot reviewer leaving for the editor is the expected outcome, not a usability bug to fix inside the map.
- **Treating "discover what the app does" and "understand a change" as one product.** Industry serves them with different tools. Orientation is served by a coarse catalog and by doing small real changes. Change understanding is served by small diffs with intent and machine comments. A map helps the first a little and the second hardly at all.
- **Diffs inside the map.** Review tools go the other way: the diff is the primary surface and structure is brought to it as cross-references and gutter annotations. Critique deliberately links out instead of embedding.
- **Assuming a static call and data graph is true.** Shopify and Dapper both found that statically or declaratively derived structure diverges from what runs.
- **Assuming the reviewer can understand the change if it is shown well.** Microsoft's data says usefulness is driven by prior familiarity and change size. Presentation was not what moved the numbers.
- **Underweighting state.** The pilot's biggest cost (state ownership and lifetime) is also the least tool-supported need in industry. Companies handle it with owners, types, visibility rules and conventions, not with pictures. There is no proven industrial visual to copy here. This is the place where new work is needed and where a map of calls is least likely to help.
- **Relying on the agent's tests.** Tests written by the author of a change encode the author's understanding. Google's mutation and coverage-on-diff work exists because even human-written suites pass when behaviour is wrong.
- **Pull-based features.** Google reports that features the user must remember to trigger "failed to scale". Anything the developer has to open a separate view to see is at risk.

One thing industry does not contradict: a coarse, automatically maintained picture of entry points and components is useful for first-contact orientation (Backstage). That supports keeping a small, top-level map as an index. It does not support zoom levels down to code.

---

## 10. Gaps and unverified items

- Web search budget was exhausted mid-session. Not researched from primary sources: Sourcegraph, OpsLevel, Cortex, Jaeger, Chromium OWNERS documentation (server error), Google reports from 2025 to 2026 on reviewing agent-written code, Meta's CodeCompose and SapFix beyond search excerpts.
- Monorepo paper per-day commit and developer counts come from a secondary summary; the CACM full text was not reachable.
- Bosu, Greiler, Bird (MSR 2015) was read only through the Czerwonka et al. summary of its results.
- Begel & Simon, LaToza et al., Bird et al. 2011, the Tricorder CACM article, the two mutation-testing papers and the coverage paper were read at abstract level only.
- Whether Meta requires a test plan on every diff internally is unconfirmed; Phabricator's default and the risk-model inputs point that way.
- The attributions in 4.6 ("What makes a code change easier to review") and 6.3 (ShadowReader) are from memory.
