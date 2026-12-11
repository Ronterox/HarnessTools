# Prior work 4 — Understanding and reviewing code CHANGES

Survey date: 2026-12-04. Scope: how developers understand changes, how changes are decomposed, structural and behavioural differencing, reviewing behaviour instead of text, change summaries, and review speed / bias.

## How to read this report

Verification marks on every entry:

- **[V]** — checked this session against the paper's own text or abstract (PDF converted to text, or the arXiv / publisher page).
- **[S]** — checked only through a search-result summary or a secondary write-up this session.
- **[U]** — from my own recall; not re-checked this session. Treat numbers as unverified.

Limit of this survey: the shared web-search budget for the session ran out after about 27 of my searches. Everything after that was verified by fetching primary URLs I already knew. Topics that suffered most: eye-tracking studies of review, change-impact-analysis surveys, regression-test generation (DiffGen / BERT), commit-message generation studies, and visual-regression / preview-environment evidence. Those entries are mostly [U].

---

## 1. How developers understand changes

### 1.1 Tao, Dang, Xie, Zhang, Kim — "How do software engineers understand code changes? An exploratory study in industry" (FSE 2012) [V]
- URL: https://www.microsoft.com/en-us/research/publication/how-do-software-engineers-understand-code-changes-an-exploratory-study-in-industry/
- Studied: survey of 180 Microsoft engineers (16% response rate; mean 9.1 years at Microsoft) plus follow-up email interviews. Respondents rated 15 candidate information needs for importance and for difficulty.
- Evidence:
  - Most common reason to understand a change: reviewing others' changes (67.2%), then bug fixing (55.6%), reviewing one's own change before check-in (40.6%).
  - The need rated most important is rationale (I-1), but it is among the easiest to get when the description exists.
  - The need that is both important and hard, and the only one scoring above 2 on both scales: **I-9 "Does this change break any code elsewhere?"** (risk).
  - Next hardest: **I-6 "How does this change alter the program's dynamic behaviour?"**, then I-2 completeness ("did it miss a place?"), and I-10 consistency.
  - The paper says answering I-6 "typically requires … semantic or behavioral differencing in addition to simple textual differencing".
  - A participant-raised need, "can this change be broken into smaller discrete changes?", led to the term *composite change*; "sorting out which changes goes with which bug is difficult and error-prone". Refactoring interleaved with other edits (floss refactoring, Murphy-Hill et al. ICSE 2009) is named as a typical composite change.
  - Tools lacked: navigation that works on the diff (references of changed elements, callers adapting), which tests to run, decomposition.
- Fate: the most-cited statement of change-understanding needs; triggered the decomposition line of work (section 2).
- Implication: the three questions our tool poses (what changed, what behaviour is affected, is it intended) map onto I-6, I-9 and I-1. Prior work says I-1 is the cheap one and I-6 / I-9 are the ones tools fail at. A view that shows *where the text changed inside the application* answers "where", not I-6 or I-9.

### 1.2 Bacchelli & Bird — "Expectations, outcomes, and challenges of modern code review" (ICSE 2013) [V]
- URL: https://www.microsoft.com/en-us/research/publication/expectations-outcomes-and-challenges-of-modern-code-review/
- Studied: 17 observations/interviews, 570 classified review comments (from 200 threads), surveys of 165 managers and 873 programmers at Microsoft.
- Evidence:
  - Finding defects is the top stated motivation (first choice for 44% of programmers), but only 78 of 570 comments (14%) were about defects, mostly "uncomplicated logical errors".
  - "Many interviewees eventually acknowledged that understanding is their main challenge when doing code reviews."
  - On descriptions: "people can say they are doing one thing, while they are doing many more of them."
  - 91% (798) say unfamiliar files take longer to review; 82% say reviewers who know the files give different (deeper) feedback.
  - Reviewers go to talk to the author in person 20–40% of the time.
  - Conclusion: review "even more rarely detects deep, subtle, or 'macro' level issues. Relying on code review in this way for quality assurance may be fraught."
- Implication: the "requested refactor plus unrequested behaviour change" finding from our pilot is the 2013 quote above, with an agent as the author. A reader who does not own the files cannot be expected to spot a subtle defect by reading, with any display.

### 1.3 Czerwonka, Greiler, Tilford — "Code reviews do not find bugs: how the current code review best practice slows us down" (ICSE 2015, 2 pages) [V]
- URL: https://www.microsoft.com/en-us/research/wp-content/uploads/2015/05/PID3556473.pdf
- Evidence (Microsoft data, summary paper): about 15% of review comments indicate a possible defect; at least 50% concern maintainability. Reviewers new to an area have 33% of comments judged useful; by the third review of the same area, about 67%. Usefulness falls with review size, noticeably from 20 changed files.
- Implication: familiarity builds fast (three exposures). A map that makes the reader repeatedly see the same application areas could plausibly help here, but that is my inference, not a tested claim.

### 1.4 Sadowski, Söderberg, Church, Sipko, Bacchelli — "Modern code review: a case study at Google" (ICSE-SEIP 2018) [V]
- URL: https://sback.it/publications/icse2018seip.pdf
- Evidence: 9 million reviewed changes analysed; over 35% of changes modify one file, about 90% fewer than 10; over 10% change a single line; median 24 lines modified; fewer than 25% of changes have more than one reviewer. Breakdowns reported include misunderstanding "what gave rise to the change".
- Implication: the industrial answer to change understanding has been to keep changes tiny. Agent output breaks that assumption, which is the real opening for a tool.

### 1.5 Defect types found in review [U]
- Mäntylä & Lassenius, "What types of defects are really discovered in code reviews?" (TSE 2009); Beller, Bacchelli, Zaidman, Juergens, "Modern code reviews in open-source projects: which problems do they fix?" (MSR 2014). Both report roughly 75% maintainability / evolvability issues to 25% functional defects. Not re-checked this session.

### 1.6 Eye tracking in code review [S/U]
- Uwano, Nakamura, Monden, Matsumoto (ETRA 2006) and the replication by Sharif, Falcone, Maletic (ETRA 2012): reviewers first *scan* the whole code, then read in detail; reviewers who scan too briefly take longer to find defects. Confirmed only through the description in di Biase et al. 2019 [V of the citing text].
- Implication for a one-second exposure: the known successful strategy starts with a whole-artifact scan that takes far longer than a second. One second can test whether a precomputed signal is legible; it cannot test code review.

---

## 2. Presentation, ordering, guidance: what controlled experiments found

### 2.1 Baum, Schneider, Bacchelli — "Associating working memory capacity and code change ordering with code review performance" (Empirical Software Engineering 24(4), 2019) [V]
- URL: https://tobiasbaum.github.io/rp/memoryCodeOrderAndReview.pdf
- Studied: 50 participants, mostly professionals; one small and two large changes with seeded defects; four orderings predicted better or worse by their theory (ICSME 2017, "On the optimal order of reading source code changes for review": the best order is mainly a grouping of related change parts).
- Evidence:
  - Size effect is strong: mean effectiveness 59% on the small change, 35% on the large ones. The same defect type (swapped arguments) was found in 38 of 50 small reviews (76%) and 9 of 25 (36%) when in a large change.
  - Working memory correlates moderately with finding *delocalized* defects only.
  - Ordering: "We cannot conclude reliably whether the order of presenting the code change parts influences the efficiency of code review." Best-vs-worst order (files kept together) showed a medium effect size that did not reach significance.
- Implication: negative-ish result for any reordering or regrouping interface. Expect small effects from layout, large effects from shrinking what must be read.

### 2.2 Fregnan, Braz, D'Ambros, Çalikli, Bacchelli — "First come first served: the impact of file position on code review" (ESEC/FSE 2022, distinguished paper) [V]
- URL: https://arxiv.org/abs/2208.04259
- Studied: 219,476 pull requests from 138 Java projects; online experiment with 106 participants and two seeded defects.
- Evidence: files shown earlier get more comments. For the corner-case defect, 64% lower odds of detection when its file was last instead of first; no position effect for the missing-break defect.
- Follow-ups (2026, both by Rahman, Codabux, Roy): survey of 1,355 developers — 10.2% think alphabetical order is optimal, 63.9% worry it causes missed bugs (ICSE 2026, https://arxiv.org/abs/2609.04207) [V abstract]; mining of 330,343 pull requests — latent-bug rate 56.7% at file position 1 versus 61.5% at position 30, "statistically significant but modest" (https://arxiv.org/abs/2609.22610, preprint) [V abstract].
- Implication: position is a real but defect-dependent effect. Whatever the tool shows first gets the attention; put the behaviour-relevant residue first.

### 2.3 Spadini, Palomba, Baum, Hanenberg, Bruntink, Bacchelli — "Test-driven code review: an empirical study" (ICSE 2019) [S]
- URL: https://2019.icse-conferences.org/details/icse-2019-Technical-Papers/29/Test-Driven-Code-Review-An-Empirical-Study
- Evidence: 93 developers, over 150 reviews. Reviewing tests first found the same share of production defects, more test defects, fewer production maintainability issues.
- Implication: negative result for "show the tests first to anchor understanding".

### 2.4 Gonçalves, Fregnan, Baum, Schneider, Bacchelli — "Do explicit review strategies improve code review performance? Towards understanding the role of cognitive load" (Empirical Software Engineering 27, 2022) [S]
- URL: https://link.springer.com/article/10.1007/s10664-022-10123-8
- Evidence: ad hoc versus checklist versus guided checklist. "We did not identify a strong relationship between the guidance provided and code review performance"; higher measured cognitive load was associated with *better* performance, against the hypothesis. 71.6% of participants were novice reviewers.
- Implication: negative result for "reduce cognitive load and review improves". Lower effort may simply mean less checking.

### 2.5 di Biase, Bruntink, van Deursen, Bacchelli — "The effects of change decomposition on code review — a controlled experiment" (PeerJ Computer Science 5:e193, 2019) [V]
- URL: https://arxiv.org/abs/1805.10978
- Studied: 28 developers (professionals and graduate students). The tangled pull request was exactly our case shape: **a refactoring (moving a method's logic to the parent class) tangled with a feature**, with seeded defects, versus the same change split in two.
- Evidence: defects found 20 (tangled) versus 17 (untangled), p = 0.6; review time median 831 s versus 759 s, p = 0.66; no effect on understanding of rationale. Only wrongly reported issues differed: 6 versus 1, p = 0.03. Untangled reviewers sought more context.
- Implication: the only controlled test of "separate the refactor from the rest" found **no gain in defects found, time, or understanding**. Small sample, so it is weak evidence of no effect, but it is the only evidence there is.

### 2.6 Spadini, Çalikli, Bacchelli — "Primers or reminders? The effects of existing review comments on code review" (ICSE 2020) [S]
- URL: https://2020.icse-conferences.org/details/icse-2020-papers/17/Primers-or-Reminders-The-Effects-of-Existing-Review-Comments-on-Code-Review
- Evidence: 85 developers. An existing comment did not blind reviewers to other bug types; for a bug type reviewers do not normally look for, it raised detection of another instance.
- Implication: a cue that names an unusual defect class ("ordering changed") acts as a reminder. Cheap to exploit.

### 2.7 Size and rate rules of thumb [V for SmartBear page and Kemerer abstract]
- SmartBear / Cisco (Cohen, "Best Kept Secrets of Peer Code Review", 2006): 200–400 LOC per review, under 300–500 LOC per hour, at most 60–90 minutes, "70–90% defect discovery". URL: https://smartbear.com/learn/code-review/best-practices-for-peer-code-review/
  - How solid: vendor publication for a vendor tool; one company, one product (about 2,500 reviews, 3.2 million LOC, 50 developers per SmartBear's own material [S]); observational; "defect" means anything a reviewer logged; the thresholds differ between SmartBear's own documents. The 70–90% figure has no stated measurement of defects that were missed. Treat as folklore with a plausible direction.
- Kemerer & Paulk, "The impact of design and code reviews on software quality: an empirical study based on PSP data" (TSE 35(4), 2009) [S abstract]: review rate is a significant factor in defect-removal effectiveness after controlling for ability; 200 LOC per hour or slower is the effective range. Data is individual review of one's own student-course programs, not change review.
- Controlled data points from this survey: 59% versus 35% of seeded defects (Baum 2019); a median of 1 defect found per reviewer in di Biase 2019.
- Implication: with unlimited time, trained reviewers miss roughly 40–65% of seeded defects in experiments. No source supports judging behaviour change from seconds of exposure to code.

---

## 3. Change decomposition and untangling

| Work | What | Evidence | Mark |
|---|---|---|---|
| Herzig & Zeller, "The impact of tangled code changes" (MSR 2013), https://www.st.cs.uni-saarland.de/publications/files/herzig-msr-2013.pdf | Manual classification of more than 7,000 change sets in five Java projects | 7–20% of bug-fix change sets tangled (up to 15% in abstract); 73% of tangled sets contain two concerns; on average 16.6% of files wrongly associated with bugs | V |
| Kawrykow & Robillard, "Non-essential changes in version histories" (ICSE 2011), https://www.cs.mcgill.ca/~martin/papers/icse2011.pdf | DiffCat: detects rename-induced and trivial edits | Up to 15.5% of method updates are solely non-essential differences (24,000 change sets, seven Java systems) | S |
| Barnett, Bird, Brunet, Lahiri, "Helping developers help themselves: automatic decomposition of code review changesets" (ICSE 2015), https://www.microsoft.com/en-us/research/publication/helping-developers-help-themselves-automatic-decomposition-of-code-review-changesets/ | ClusterChanges: groups diff regions by def-use links; regions in the same method always group together | Over 40% of 1,000 Office changesets have more than one non-trivial partition; 16 of 20 authors agreed with the partitions | S (Acolyer summary) |
| Dias, Bacchelli, Gousios, Cassou, Ducasse, "Untangling fine-grained code changes" (SANER 2015), https://arxiv.org/abs/1502.06757 | EpiceaUntangler: clusters IDE-recorded edits | Median 91% clustering success; strongest features are time between edits, number of edits in between, same class | S |
| Tao & Kim, "Partitioning composite code changes to facilitate code review" (MSR 2015) | Heuristic partitioning, student user study | Tasks done more correctly with partitioned changes in similar time (as reported by di Biase et al.) | S |
| di Biase et al. 2019 (section 2.5) | Controlled experiment | No effect on defects, time, understanding | V |
| SmartCommit (Shen et al., ESEC/FSE 2021), Flexeme (Pârțachi et al., FSE 2020), UTango (Li et al., FSE 2022), CoRA (Wang et al., ASE 2019) | Graph-based and learned untangling; CoRA also describes the parts for reviewers | Not re-checked | U |
| Hou et al., "LLM-driven collaborative model for untangling commits via explicit and implicit dependency reasoning" (ColaUntangle, 2025), https://arxiv.org/abs/2507.16395 | Multi-agent LLM untangling | Reported 44% (C#) and 82% (Java) improvement over best baseline on 1,612 and 14k tangled commits | S |
| Opu, Wang, Chowdhury, "LLM-based detection of tangled code changes…" (2025), https://arxiv.org/abs/2505.08263 | Classifies whether a method-level change is tangled | F1 0.88–0.906 depending on version | S |
| Google engineering practices, "Small CLs", https://google.github.io/eng-practices/review/developer/small-cls.html | Process rule | "It's usually best to do refactorings in a separate CL from feature changes or bug fixes"; about 100 lines is reasonable, 1000 usually too large; stack dependent CLs | V |

Stacked diffs: the practice (Phabricator, Gerrit, Critique, later Graphite and similar) is documented as process guidance; I found no controlled study of stacking itself. [U]

**What untangling misses, structurally.** ClusterChanges puts all diff regions of one method in one partition. A sort direction flipped inside a function that is also being refactored is in the same method, so no def-use or dependency-based untangler separates it. Untangling works at the granularity of concerns that occupy different places; our pilot defect occupies the same place as the legitimate change. Combined with the null result of di Biase et al., untangling is a weak bet for our specific goal.

---

## 4. Structural and refactoring-aware differencing

### 4.1 Falleri, Morandat, Blanc, Martinez, Monperrus — "Fine-grained and accurate source code differencing" (GumTree, ASE 2014) [V]
- URL: https://www.labri.fr/perso/xblanc/data/papers/ASE14.pdf
- Evidence: 144 file pairs rated by three raters *who are authors of the paper*: good output for 137 of 144 by majority; fully agreed "better than diff" in only 28 of 144 (19.4%), "as good as diff" in 45 of 144 (31%). Automated comparison on 12,792 scenarios beat ChangeDistiller (Fluri et al., TSE 2007) on mappings and script size.
- Fate: the reference AST differencer for research; little direct use by reviewers.
- Implication: even its authors rated it clearly better than line diff for understanding in about a fifth of cases.

### 4.2 srcDiff — Decker, Collard, Maletic and co-authors (journal 2020; tool paper ICSME 2026) [V for the 2026 tool paper's summary of the study]
- URL: https://www.cs.kent.edu/~jmaletic/papers/ICSME26-srcDiff.pdf
- Evidence: within-participant study, 69 participants, 14 real Java changes, against GumTree, GitHub's view and Mergely; srcDiff rated most understandable, readable and preferred. The authors' point: "the shortest edit script is a poor proxy for understandability".
- Limit: outcome is rating and preference, not defects found.

### 4.3 difftastic and SemanticDiff (products) [V for vendor pages]
- difftastic (https://difftastic.wilfred.me.uk/): tree-sitter structural diff; ignores formatting changes. Makes no claim about behaviour.
- SemanticDiff (https://semanticdiff.com/): hides whitespace, optional commas, redundant parentheses; shows moved code and flags edits inside moved blocks; groups refactorings. No metrics or user study offered.
- Implication: "ignore whitespace, show moves, flag edits inside moves" is commodity. Our 116/99 → 19/2 observation is what these tools already deliver; it should be the baseline in our trial, not plain Git diff.

### 4.4 Refactoring-aware review
- Brito & Valente, "RAID: tool support for refactoring-aware code reviews" (ICPC 2021), https://arxiv.org/abs/2103.11453 [V abstract]: field experiment, eight professionals, three months. Median lines to review fell from 14.5 to 2 for moves and from 113 to 55 for extractions. "Cognitive effort" was inferred from line counts.
- Ge, Sarkar, Witschey, Murphy-Hill, "Refactoring-aware code review" (VL/HCC 2017) [S]: formative study with 35 developers; ReviewFactor separates refactoring from non-refactoring; refactorings detected in 39% of commits but only 4.6% of changed lines; precision 92.5%, recall 94.2%.
- Alves, Song, Kim, "RefDistiller" (FSE 2014 demo; TSE 2017/2018 "Refactoring inspection support for manual refactoring edits"), https://github.com/UCLA-SEAL/RefDistiller [S]: compares a manual refactoring against what a pure automated refactoring would have produced, and reports missing edits and *extra* edits. Found 97% of 100 seeded refactoring errors, 24% of which the test suites did not detect. User study with 15 professional developers: 90% of seeded anomalies located with RefDistiller versus 13% with testing only.
- PurityChecker (Nouri, Tsantalis and co-authors; RefactoringMiner extension), https://github.com/pedramnoori/RefactoringMiner [S]: labels each detected method-level refactoring pure or impure with an explanation. A 2026 paper reports it gave no result on 65.03% of commits (nine refactoring types only).
- Someya et al., "How much can a behavior-preserving changeset be decomposed into refactoring operations?" (2025), https://arxiv.org/abs/2508.11993 [S]: existing detectors explain only 33.9% of behaviour-preserving changes as known refactoring operations.
- Chen, Lanza, Hayashi, "Understanding code change with micro-changes" (ICSME 2024), https://arxiv.org/abs/2409.09923 [V abstract]: catalogue of named small change operations on conditional logic; detector explains over 67% of such changes.
- Zhang, Song, Kim, "Interactive code review for systematic changes" (Critics, ICSE 2015) [U]: template-based search for similar edits and inconsistent ones; reported gains in a student study. Not re-checked.
- Fregnan, Fröhlich, Spadini, Bacchelli, "Graph-based visualization of merge requests for code review" (Journal of Systems and Software, 2023), DOI 10.1016/j.jss.2022.111506 [U; DOI resolves, content not readable this session]: a graph of the changed classes and methods shown beside the review. Closest prior art to "the diff drawn in a map" that is specifically about review. Results not verified; worth reading in full.

**Does structural diff improve review outcomes?** I found evidence of preference, of fewer lines to read, and one strong result (RefDistiller: 90% versus 13%) that comes from *checking the change against a model of a pure refactoring*, not from displaying structure. I found no controlled study in which an AST or structural diff view raised the number of defects found.

---

## 5. Behavioural differencing

### 5.1 Static and symbolic
- Jackson & Ladd, "Semantic Diff: a tool for summarizing the effects of modifications" (ICSM 1994) [S, existence]: compares input-output dependence relations of two versions of a procedure.
- Person, Dwyer, Elbaum, Păsăreanu, "Differential symbolic execution" (FSE 2008) [S, existence]; Lahiri, Hawblitzel, Kawaguchi, Rebêlo, "SymDiff: a language-agnostic semantic diff tool for imperative programs" (CAV 2012), https://www.microsoft.com/en-us/research/project/symdiff-differential-program-verifier/ [S]; regression verification (Godlin & Strichman, 2009) [U]; shadow symbolic execution (Palikareva, Kuchta, Cadar, ICSE 2016) [U].
- Fate: research tools on C / Boogie / Java PathFinder. No adoption in everyday review. They stop at loops, heap, framework and database boundaries.
- Implication: not usable for a web application whose behaviour passes through SQL and an HTTP framework.

### 5.2 Differential execution on real or generated inputs
- Twitter Diffy (2015), https://github.com/twitter-archive/diffy [V]: proxy sends each request to candidate, primary (known good) and secondary (known good again); differences between the two known-good instances are noise and are subtracted. Ignores POST/PUT/DELETE by default. Archived 2 July 2020; fork Opendiffy.
- SafeRefactor — Soares, Gheyi, Serey, Massoni, "Making program refactoring safer" (IEEE Software 27(4), 2010) [S]: generates unit tests for the methods common to both versions and reports behaviour changes. Used to find 63 behaviour-changing bugs in refactoring engines (TSE 2013).
- DiffGen (Taneja & Xie, ASE 2008) and BERT (Orso & Xie 2008; Jin, Orso, Xie, ISSTA 2010) [U]: generate tests aimed at changed code and report behavioural differences to the developer for classification as intended or regression.
- SemaDiff — Ayub, Konstantinou, Khanfir, Tsantalis, Papadakis (preprint, July 2026), https://arxiv.org/abs/2607.13111 [V abstract]: LLM writes a client class and tests for the changed code; a commit is "semantic-preserving" only if all tests behave identically before and after. 183 hand-labelled Java commits; about 76% accuracy; 100% precision when it says "semantic-changing".
- Meta, Catching Just-in-Time Tests:
  - Harman, O'Hearn, Sengupta, "Harden and catch for just-in-time assured LLM-based software testing: open research challenges" (FSE 2025 companion), https://arxiv.org/abs/2504.16472 [S]: defines a *catching test* — generated for one pull request, passes on the parent, fails on the change.
  - Becker et al., "Just-in-time catching test generation at Meta" (submitted FSE 2026 industry), https://arxiv.org/abs/2601.22832 [V abstract]: 22,126 generated tests; change-aware generation gives about 4× the candidate catches of hardening tests; rule-based and LLM assessors cut human review load by 70%; 41 candidates reported to engineers, 8 confirmed true positives, 4 of them serious.
  - Engineering blog, Feb 2026, https://engineering.fb.com/2026/02/11/developer-tools/the-death-of-traditional-testing-agentic-development-jit-testing-revival/ [V]: the system infers the intent of the change, simulates what could go wrong with mutants, and the engineer is shown an unexpected behaviour change and "rarely needs to read test code".
  - Engineering blog, Oct 2026, https://engineering.fb.com/2026/10/29/security/catching-bugs-before-they-land-jittestings-human-on-the-loop-approach-at-full-scale/ [V]: 589 engineers engaged (64% of those contacted); 60% true-positive rate as reported by those engineers; run overnight on diffs flagged risky.
- Implication: this is the industrial state of the art for our exact question, and its interface is a sentence — "this behaviour changed; was that intended?" — backed by a failing generated test. It is not a view of the diff. The true-positive rates (8 of 41; later 60% self-reported) show how hard the "intended or not" call is even with intent inference.

### 5.3 Tests as the oracle, and their blind spots (mutation testing)
- Petrović & Ivanković, "State of mutation testing at Google" (ICSE-SEIP 2018), https://research.google/pubs/state-of-mutation-testing-at-google/ [V]: mutants are generated only on changed lines and shown as findings in code review; more than 70,000 diffs, 1.1 million mutants, 150,000 findings surfaced; about 87% of mutants killed; suppressing "arid" nodes (logging and the like) raised the rate of findings judged useful from about 20% to about 80%; 75% of findings with feedback were marked useful.
- Petrović, Ivanković, Fraser, Just, "Does mutation testing improve testing practices?" (ICSE 2021), https://arxiv.org/abs/2103.07189 [V via ar5iv]: 14.7 million mutants over 662,584 changes. **Of 1,502 high-priority bugs, 1,043 (70%) would have had a surviving, fault-coupled mutant reported on the bug-introducing change.** At most one mutant per line and seven per file are shown.
- Petrović et al., "Practical mutation testing at scale" (TSE 2021), https://arxiv.org/abs/2102.11378 [V abstract]: over 24,000 developers, over 1,000 projects.
- Foster et al., "Mutation-guided LLM-based test generation at Meta" (FSE 2025 industry), https://arxiv.org/abs/2501.12862 [V abstract]: 9,095 mutants, 571 tests; 73% of tests accepted by engineers; equivalent-mutant detector precision 0.95 / recall 0.96 after preprocessing.
- Tuya, Suárez-Cabal, de la Riva, "Mutating database queries" (Information and Software Technology 49(4), 2007) [S]: SQL mutation operators include clause-level mutants for ORDER BY.
- RefDistiller (section 4.4): 24% of seeded refactoring errors were invisible to the tests.
- Implication: "sort reversed, 22 tests green" is a textbook surviving mutant — a relational / ordering change on a line no assertion depends on. The agent's edit *is* a mutant of the old code. If the edit changes an expression and no test outcome changes, the honest status is "unprotected", not "passed".

### 5.4 Change impact and test impact analysis [U]
- Lehnert, "A review of software change impact analysis" (TU Ilmenau report, 2011); Li, Sun, Leung, Zhang, "A survey of code-based change impact analysis techniques" (STVR 2013). Static call-graph and slicing approaches over-approximate; dynamic ones depend on executed inputs. They answer "what could be affected", never "what did change".
- Test impact analysis (Microsoft TIA; Machalica et al., "Predictive test selection", ICSE-SEIP 2019): selects which tests to run for a change. Useful to answer Tao's I-11; not a behaviour diff.
- Not re-checked this session.

### 5.5 Snapshot, approval, golden-master and characterization tests [U]
- Feathers' characterization tests (2004) and ApprovalTests-style golden files record current output and fail on any difference; the human approves or rejects the new output. Known weakness: approvals become reflexive when diffs are frequent or large.
- These only see the states that were captured. A one-row fixture cannot see order.

---

## 6. Reviewing behaviour instead of text

- Visual regression — Chromatic (https://www.chromatic.com/docs/) [V vendor page], Percy [U]: one snapshot per story or page state, pixel diff against a baseline, reviewer accepts or rejects. Coverage is exactly the set of states someone wrote. Our pilot result (pixel-identical with one row) is the expected failure: the state that distinguishes the two behaviours was never rendered.
- API contract diff — oasdiff (https://github.com/oasdiff/oasdiff) [V]: breaking-change detection on OpenAPI specs, judged "against the contract, not against what a server accepts". Optic (https://github.com/opticdev/optic) [V]: spec diff plus checking captured traffic against the spec; **archived 12 Jan 2026**. Akita (traffic-inferred API models; acquired by Postman, 2023) [U]. None of these sees a change in element order or values under an unchanged schema.
- Preview environments and "review the demo": widely used; I found no study measuring defects caught by preview deployments. [U]
- Database migration review: linters for unsafe schema changes exist; they do not cover query semantics. [U]
- Property-based and metamorphic checks: a stated property ("results are newest first") catches the sort flip directly; the cost is that someone must state it. [U for adoption studies]

Common pattern across this section: every "review the behaviour" product compares **observations at a chosen set of states**. Their blind spot is always the state nobody chose. None of them generates distinguishing states.

---

## 7. Change summaries and descriptions

- Tian, Zhang, Stol, Jiang, Liu, "What makes a good commit message?" (ICSE 2022), https://arxiv.org/abs/2202.02974 [S]: good messages say *what* and *why*; about 44% of sampled messages in five active projects lacked one or both.
- Buse & Weimer, "Automatically documenting program changes" (DeltaDoc, ASE 2010) [U; cited by Tao et al.]: symbolic execution to describe a change as "when X, do Y instead of Z" — a summary of *effect*, not intent. Not adopted.
- Xue et al., "Automated commit message generation with large language models: an empirical study and beyond" (2024), https://arxiv.org/abs/2404.14824 [V abstract]: LLMs evaluated with four manual metrics; GPT-3.5 best overall. No evidence there on reviewer outcomes.
- Gong, Pinna, Bian, Zhang, "Analyzing message-code inconsistency in AI coding agent-authored pull requests" (MSR 2026 mining challenge), https://arxiv.org/abs/2601.04886 [V abstract]: 23,247 agent pull requests; 406 (1.7%) with high description-code inconsistency; most common type (45.4%) is a description claiming changes that were not implemented; such pull requests were accepted 28.3% of the time versus 80.0%, and took 3.5× longer to merge.
- Bacchelli & Bird 2013: descriptions understate ("doing one thing, while they are doing many more").
- Implication: a summary describes intent. The hidden behaviour change is, by definition, absent from intent. Summaries are structurally unable to reveal it and can lend false comfort. I found no controlled study showing that generated change summaries improve defect detection in review.

---

## 8. Automation bias and anchoring in review

- Tufano, Martin-Lopez, Tayeb, Dabić, Haiduc, Bavota, "Deep learning-based code reviews: a paradigm shift or a double-edged sword?" (ICSE 2025), https://arxiv.org/abs/2411.11401 [V abstract; S for the 89% figure]: 29 professionals, 72 reviews, three arms (manual; starting from an LLM review; starting from a simulated perfect review). Reviewers "mostly focused on the code locations pointed out" by the automated review; found more low-severity issues but **not more high-severity issues**; no time saved; no confidence gain; about 89% of LLM-raised issues were kept.
- Cihan et al., "Automated code review in practice" (ICSE-SEIP 2025), https://arxiv.org/abs/2412.18531 [V abstract]: 4,335 pull requests in three projects; 73.8% of automated comments resolved; mean pull-request closure time **rose** from 5 h 52 min to 8 h 20 min; most practitioners saw only minor quality improvement.
- Aðalsteinsson et al., "Rethinking code review workflows with LLM assistance" (2025), https://arxiv.org/abs/2505.16339 [V abstract]: field study at one company; developers want summaries of complex pull requests but cite false positives and trust; preference depended on familiarity with the code.
- Mitropoulos et al. (2026 preprint), https://arxiv.org/abs/2603.18740 [S]: pull-request framing text biases LLM security reviewers; misses induced more easily than false alarms. Details not verified.
- Huang et al., "Biases and differences in code review using medical imaging and eye-tracking" (ESEC/FSE 2020) [U]: reviewers' behaviour changes with the stated author (human or machine). Not re-checked.
- Implication: any highlight redirects attention to itself. If the highlight is drawn from text change, a one-token behavioural flip gets a tiny mark and the reindented block gets a large one, and the reader's attention follows the large one. Highlighting that is incomplete on behaviour is worse than none.

---

## 9. Detecting an unrequested behaviour change hidden inside a requested refactor: every known technique, cost, and what it misses

| # | Technique | Representative work | Cost to apply | What it misses |
|---|---|---|---|---|
| 1 | Human reads the line diff | Baum 2019; di Biase 2019 | Minutes of expert time | 40–65% of seeded defects even unhurried; worse as size grows; worst for readers unfamiliar with the files |
| 2 | Whitespace-insensitive diff, move detection, edits-inside-moves | `git diff -w`, `--color-moved`, difftastic, SemanticDiff | Near zero | Says nothing about behaviour; whitespace is semantic in Python; a real edit can hide among moved lines if the tool does not diff inside moves |
| 3 | AST / syntactic diff | ChangeDistiller, GumTree, srcDiff | Near zero; one parser per language | Produces an edit script, not a verdict; no evidence it raises defect detection |
| 4 | Filter non-essential edits | DiffCat (Kawrykow & Robillard 2011) | Low | Only removes rename-induced and trivial edits |
| 5 | Detect refactorings and show the residue | RefactoringMiner, RAID, ReviewFactor | Low at run time; high to build; Java-centred | Unknown refactoring types fall into the residue (only about a third of behaviour-preserving changes are explained by known operations — Someya 2025) so the residue is noisy |
| 6 | Check the refactoring against a pure one | RefDistiller, PurityChecker | Needs a refactoring engine or purity rules per refactoring type | Limited types (PurityChecker silent on 65% of commits); strongest human result in this survey where it applies (90% vs 13%) |
| 7 | Untangle into concerns | ClusterChanges, Herzig & Zeller, EpiceaUntangler, SmartCommit, ColaUntangle | Low to moderate | Same-method edits stay together; the one controlled experiment found no gain in defects found |
| 8 | Existing regression tests | — | Already paid | Anything no assertion depends on: 24% of refactoring errors (RefDistiller); 70% of Google's high-priority bugs had a surviving coupled mutant |
| 9 | Coverage of changed lines | Google coverage in review | Low | Executed is not asserted |
| 10 | Mutation testing on changed lines | Petrović et al. 2018, 2021 | One test run per mutant, limited to changed covered lines | Tells where tests are blind, not whether the edit changed behaviour; equivalent mutants; needs noise suppression to be tolerated (20% → 80% useful) |
| 11 | Treat the edit itself as the mutant: old vs new under the same tests and inputs, compare every observable, not only pass/fail | BERT, DiffGen, SafeRefactor (idea); my framing | Two runs plus capture of outputs | Limited by inputs and fixtures; one-row data hides order |
| 12 | Generate tests that distinguish old from new | SafeRefactor, SemaDiff, Meta Catching JiTTests | Minutes of compute and LLM calls per change | Generated inputs may not reach the difference; flaky or environment-bound code; still needs the "intended?" judgement (8 of 41 true at Meta's first report) |
| 13 | Replay recorded or live traffic against old and new | Diffy, shadow / dark launch | Needs two runnable instances and traffic; noise baseline needs a third | Inputs absent from traffic; writes; nondeterminism |
| 14 | Snapshot / approval / characterization tests | Feathers; ApprovalTests | Low after capture | Uncaptured states; reflexive approval |
| 15 | Visual regression | Percy, Chromatic | Stories or pages per state | Non-visual effects; data states never rendered |
| 16 | API contract diff | oasdiff, Optic | Low | Same schema, different values or order |
| 17 | Symbolic equivalence / differential symbolic execution | Jackson & Ladd; Person et al.; SymDiff; regression verification | High; language-restricted | Loops, heap, frameworks, databases |
| 18 | Static change impact analysis | Lehnert 2011; Li et al. 2013 | Low to moderate | Over-approximates reach; never says whether anything changed |
| 19 | Stated properties, metamorphic checks | Property-based testing | Someone must write the property | Unstated properties |
| 20 | Compare declared intent with the actual change | Gong et al. 2026 (inconsistency taxonomy); LLM reviewers | Cheap | Unreliable; steerable by framing; anchors the human on what it flags (Tufano 2025) |
| 21 | Process: refactor and behaviour change in separate commits | Google small-CL guidance | Discipline; for an agent, an instruction plus a mechanical check | Only works if the "refactor-only" commit is then verified by 6, 11 or 12 |

Specific to the SQL sort case (my own inference, not from a cited source): capturing the SQL statements issued for the same request before and after the edit and diffing them would show `ASC` → `DESC` at once, with no dependence on fixture size. Query-level mutation operators for ORDER BY exist (Tuya et al. 2007), which supports treating the query text as an observable.

No single technique is sufficient. The combination with the best evidence for our case is: remove the provably non-behavioural part (2, 4, 5), check purity where a refactoring is recognised (6), run old and new side by side on enriched inputs and compare observables (11, 12), and report the test-blind regions honestly (10).

---

## 10. What this says we should do (ranked)

1. **Compute a behaviour delta and show that; stop treating the text delta as the main signal.** Run the pre-edit and post-edit code on the same inputs (existing tests, recorded requests, generated inputs) and compare observables — responses, rendered output, and SQL issued. Mark each map region "behaviour differs", "no difference observed", or "not exercised". Basis: Tao (I-6 and I-9 are the unmet needs), Meta JiTTests, SafeRefactor / SemaDiff, Diffy.
2. **Show the residue after subtracting the non-behavioural part, sized by behavioural relevance and never by line count.** Whitespace, moves, renames and recognised pure refactorings collapse to a small neutral mark; whatever remains is drawn large. Basis: RAID, ReviewFactor (refactorings in 39% of commits), RefDistiller, our own 116/99 → 19/2 observation.
3. **Make the request an explicit contract and test the change against it.** "Refactor only" means expected behaviour delta is empty; any observed delta is out of scope by definition and is the headline. The human's job becomes Meta's question: "this changed — did you intend it?" Basis: Bacchelli & Bird ("doing many more"), Gong et al. (phantom and undeclared changes), JiTTests.
4. **Report test blindness per changed region.** "Changed, executed by N tests, no assertion would notice a change here." Basis: Google mutation results (70% coupling; one finding per line, seven per file, with noise suppression).
5. **Give "unknown" its own loud visual state; absence of a mark must never read as safe.** Basis: Tufano 2025 (reviewers follow the pointers and find no more severe issues), Cihan 2025.
6. **Enrich the data before trusting any observation-based check.** Fixtures with one row cannot show order; duplicate rows with different sort keys, boundary values, empty and multi-element collections. Basis: section 6 pattern — every behaviour-review tool is blind to states nobody chose.
7. **Order by suspicion, keep units small.** The out-of-scope residue first, the requested change second, noise last. Basis: Fregnan 2022 (64% lower odds when last), Baum 2019 (59% vs 35% by size).
8. **Have the agent split its work, then verify the split mechanically.** Commit A: refactor only, must show an empty behaviour delta. Commit B: the behaviour change. Basis: Google small-CL rule; di Biase's null result says splitting alone is not enough, so the value is in the verification of A.
9. **Change the trial.** Baselines must include `git diff -w` with move detection and a structural diff, not only plain Git diff. Use signal-detection scoring (hits and false alarms, with no-change catch trials) and add an untimed arm. Report the one-second arm as "can the verdict be read at a glance", which is a legitimate goal, and not as "can behaviour change be judged at a glance".
10. **Do not put a generated summary in front of the evidence.** If one is shown, each claim should link to the observation that supports it, and unsupported claims should be marked. Basis: section 7.

---

## 11. What we are probably getting wrong

- **Treating this as a display problem.** The controlled experiments on display variables (ordering, decomposition, test-first, checklists, guidance to lower load) show small, unstable or null effects on defects found. The large effects in the literature come from computing something the reader could not have computed: purity checks (90% vs 13%), surviving mutants (70% of bugs), generated distinguishing tests. A map with diffs drawn in it changes where the text delta is shown, which is the variable with the weakest evidence.
- **Believing a person can judge behaviour from one second of code, in any rendering.** Nothing in the review literature supports this; reviewers with unlimited time miss about half of seeded defects, and the known effective strategy begins with a full scan. One second is enough to read a verdict a machine produced. So the product is the verdict's accuracy, and the trial as designed mostly measures how well our renderer pre-digests scripted edits whose answer we already know.
- **Highlight size proportional to text change.** This actively misleads: it is the mechanism by which the reindented block wins attention over the flipped operator, and anchoring results (Tufano) say readers will follow it.
- **Using green tests and identical screenshots as evidence of "no behaviour change".** Both are observation-at-chosen-states oracles. The mutation literature shows such oracles are blind in most bug-introducing changes. Green should be displayed as "not contradicted by N checks covering these regions", with uncovered regions shown.
- **Comparing against plain Git diff.** The fair baseline already ignores whitespace and shows moves; beating plain diff on a reindented file demonstrates what difftastic and SemanticDiff already ship.
- **Expecting untangling to expose the hidden change.** The hidden change usually sits in the same function as the requested one; dependency-based partitioning cannot separate them, and the one experiment on refactor-plus-feature tangling found no gain.
- **Assuming lower effort is the goal.** Gonçalves et al. found higher load associated with better performance. A tool that makes review feel effortless may be removing the checking. The target should be correct accept/reject decisions and calibrated confidence, not speed alone.
- **Trusting the agent's account of what it did.** Descriptions understate when written by people and misstate measurably when written by agents.
- **Possibly overlooking the closest prior art.** Fregnan et al. 2023 (graph view of a merge request) and Critics (2015) are the nearest academic relatives of a change-in-context view; I could not verify their results this session and they should be read before more is built.
