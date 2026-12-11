# 8 — Finding the right code and reading less of it

Prior-work survey: code search, feature location, summarization, naming, documentation, navigation.
Date of survey: 2026-12-04.

## How to read this report

Each entry has a verification tag:

- **[V-text]** — I read the paper/page text in this session (PDF converted to text, or full HTML) and the numbers come from it.
- **[V-abs]** — confirmed from the abstract, the publisher/author page, or a search-result extract of the source. Numbers are from there; body details were not read.
- **[M]** — from my memory of the literature. **Unverified in this session.** Citation is believed correct; treat every number as unconfirmed.

The shared web-search budget for the session ran out after roughly 40 searches. After that I could only fetch URLs I already knew. Consequence: the classic navigation tools (Team Tracks, NavTracks, FEAT, Hipikat, Suade), several pre-LLM summarization papers, Codelets, Adamite, BDD/DDD and Starke et al.'s five observations are **[M]**. Three author sites timed out (the Delaware NLPA pages and researchr.org).

---

## 1. The vocabulary problem and how developers really search

### Furnas, Landauer, Gomez, Dumais — "The Vocabulary Problem in Human-System Communication" (1987) [V-abs]
- CACM 30(11):964–971. https://dblp1.uni-trier.de/rec/journals/cacm/FurnasLGD87.html (DOI 10.1145/32206.32212)
- Studied spontaneous word choice for objects in five application domains.
- Evidence: in every domain two people favoured the same term with probability < 0.20. Access through one designer-chosen word gives 80–90% failure rates in many common situations. "Unlimited aliasing" (accept every word anyone uses, store many names per object) is derived as the optimal strategy and gives several-fold improvements.
- Fate: the founding citation for query expansion, latent semantic indexing, adaptive indexing and tagging. Never refuted.
- Implication: the "visitor" failure is the expected case, not an accident. One label per code unit cannot work, however good the label. Each unit needs many names, and the cheapest names are the ones real users already typed.

### Feitelson et al. — "How Developers Choose Names" (2022) [V-abs]
- IEEE TSE 48(1):37–52. https://arxiv.org/abs/2103.07487
- 334 subjects chose names in programming scenarios. Median probability that two developers choose the same name: **6.9%** (47 instances). Once a name is chosen, most developers understand it.
- Replicated: Alpern et al. 2024, https://arxiv.org/abs/2402.10022 — confirms diversity and low same-name probability.
- Implication: the vocabulary problem is worse inside code than Furnas measured for commands. Recognition works, recall does not. Design for the user recognising a term in a list, never for them guessing it.

### Sadowski, Stolee, Elbaum — "How Developers Search for Code: A Case Study" (2015) [V-text]
- ESEC/FSE 2015, 191–201. https://research.google/pubs/how-developers-search-for-code-a-case-study/
- Google; in-browser surveys triggered at search time plus logs of 27 developers over 2 weeks (a secondary source gives 396 survey responses; the paper's question table categorises 259).
- Evidence: 5 search sessions and 12 queries per workday on average (median 6). Questions being answered: example code 33.5%, exploring/reading code 26%, code localisation ("where") 16%, determining impact ("why") 16%, metadata 8.5%. Almost a third of searches are performed incrementally by reformulation. 39% of searches happen while working on a change. In 35% of cases developers search code they are not familiar with.
- Implication: "where is X" is only one sixth of search. Most queries are about code the developer half knows. Your case (zero familiarity, AI-written code) is the hard minority these tools were not tuned for.

### Stolee, Welp, Sadowski, Elbaum — "10 Years Later: Revisiting How Developers Search for Code" (2025) [V-text]
- Proc. ACM Softw. Eng. 2(FSE), FSE055. https://kstolee.github.io/assets/papers/stolee2025FSE.pdf
- Three surveys, 1,945 responses; usage statistics for over 100,000 users.
- Evidence: code-search frequency did not change with the arrival of AI assistance. "Exploring or reading code for understanding" rose from 26% to 37% of searches; example-seeking fell from about 34% to 28%.
- Implication: with AI writing the code, search is shifting from "find an example" to "understand what is here". That is your use case, and it is growing.

### Ko, Myers, Coblenz, Aung — "An Exploratory Study of How Developers Seek, Relate, and Collect Relevant Information during Software Maintenance Tasks" (2006) [V-text]
- IEEE TSE 32(12):971–987. https://faculty.washington.edu/ajko/papers/Ko2006SeekRelateCollect.pdf
- 10 developers, five maintenance tasks on an unfamiliar system in Eclipse.
- Evidence: 35% of time went to the mechanics of navigation. **88% (±11) of searches led to nothing of later use.** About 36% of time (25 ±9 min) was spent inspecting irrelevant code. Failed searches started from misleading cues — names that looked relevant (`PencilPaint`) while the relevant file had a generic name (`PaintWindow`).
- Implication: a label or name that looks relevant and is not costs more than no label. Your labels and emoji are cues of exactly this kind. Their false-positive rate matters more than their coverage.

### Starke, Luce, Sillito — "Searching and Skimming: An Exploratory Study" (2009) [V-abs for existence; findings M]
- ICSM 2009, 157–166. https://dx.doi.org/10.1109/ICSM.2009.5306335
- Programmers doing corrective tasks in an unfamiliar system; analysis of how they choose what to search for and how they judge results. Reports five observations.
- From memory, unverified: participants formed queries from guesses about identifiers, looked at only a handful of results, judged them from very little surrounding information, and reformulated instead of reading further down the list.
- Implication: matches your pilot (reuse of question words, choice by elimination). Results must be judgeable from the result row itself.

### Damevski, Shepherd, Pollock — "A Field Study of How Developers Locate Features in Source Code" (2016) [V-text, from the ICSE 2016 journal-first slides]
- Empirical Software Engineering 21(2):724–747. https://damevski.github.io/files/icse-2016-field-study.pdf
- Two field datasets: 67 developers at ABB (all IDE events, about two months) and 596 users of the Sando search tool (about a year).
- Evidence: queries are mostly one term; some are copy-pasted from code. Only 8.35% of Sando queries (672 of 8,025) were part of a reformulation chain, and reformulation was mostly adding one term. The Visual Studio "NavigateTo" symbol search was used by 2 of 67 developers. Structured navigation commonly follows a search; 20% of multi-modal sessions alternate between search and navigation or debugging.
- Implication: people type one word and will not type more. Any technique that needs a well-formed query fails in the field. Symbol search alone is not used.

### Rahman et al. — "Evaluating How Developers Use General-Purpose Web-Search for Code Retrieval" (2018) [V-abs]
- MSR 2018. https://arxiv.org/abs/1803.08612
- 310 developers, about 150,000 Google queries. Code-related searches need more time, more clicks and more query modifications than non-code searches.

### Sim, Clarke, Holt — "Archetypal Source Code Searches" (1998); Bajracharya & Lopes — Koders log analyses (2009–2012) [M]
- Sim et al. (IWPC 1998): survey yielding 11 search archetypes; definitions and uses of functions and variables dominate; grep was the main tool.
- Bajracharya & Lopes (MSR 2009; EMSE 2012): mined a public code search engine's log; many sessions end without a download. Numbers unverified.

---

## 2. Feature/concept location with text retrieval, and query reformulation

### Marcus, Sergeyev, Rajlich, Maletic — "An Information Retrieval Approach to Concept Location in Source Code" (2004) [M]
- WCRE 2004. Latent semantic indexing over identifiers and comments, queried in natural language. Started the IR-based feature location line. Poshyvanyk et al. (TSE 2007, "PROMESIR") combined LSI with execution-scenario ranking and beat either alone.
- Fate: LSI/LDA were replaced by learned embeddings after 2018. The finding that survived: text retrieval plus a second signal (structure, execution, history) beats text alone.

### Dit, Revelle, Gethers, Poshyvanyk — "Feature Location in Source Code: A Taxonomy and Survey" (2013) [V-abs]
- J. Softw. Evol. Process 25(1):53–95. https://www.cs.wm.edu/~denys/pubs/JSME-FL-SurveyCRCV1.pdf
- 89 articles from 25 venues, classified on nine dimensions. Feature location is defined as finding the *starting point* of a change. Open issue named by the authors: lack of comparisons and benchmarks.
- Implication: twenty-five years of this field optimised ranking on bug-report queries, not on one-word queries from a newcomer. Do not expect an off-the-shelf answer.

### Haiduc et al. — "Automatic Query Reformulations for Text Retrieval in Software Engineering" (Refoqus, 2013) [V-abs]
- ICSE 2013, 842–851. https://people.lu.usi.ch/bavotg/papers/icse2013_QueryReformulation.pdf
- Predicts which reformulation strategy (expand, reduce, replace) suits a query from the query's properties; trained on past queries. Improved or preserved retrieval in 84% of cases; beat four baselines.
- Implication: there is no single best reformulation. Sometimes the fix is *removing* words.

### Kevic & Fritz — "Automatic Search Term Identification for Change Tasks" (2014) [V-abs]
- ICSE NIER 2014. https://www.ifi.uzh.ch/en/seal/people/kevic/researchprojects/SearchTermIdentification.html
- Exploratory study with 10 developers: developers are poor at picking good search terms from a task description. A recommender based on text features of change tasks did better than participants. A follow-up (MSR 2014, "A dictionary to translate change tasks to source code") mined task-to-code word mappings from history [M].
- Implication: precedent for learning a task-word → code-word dictionary from history. Your equivalent of "history" is the agent transcript.

### Ge, Shepherd, Damevski, Murphy-Hill — "Design and Evaluation of a Multi-Recommendation System for Local Code Search" (2017) [V-text] — the most useful field result in this survey
- J. Visual Languages & Computing 39. https://damevski.github.io/files/sando-rec.pdf
- Built "Coronado" query recommendations into Sando. Pre-search: identifier completion, **verb–direct-object pairs**, co-occurring-term tag cloud. Post-search: synonyms from a software-engineering thesaurus and WordNet, typo correction. Field data from about 590 users over 24 months.
- Evidence:
  - 34% of all queries were adopted from a recommendation.
  - Failure rate (no interaction with results): manual queries 49%; recommended queries 38%; **verb–direct-object 21%** (23 of 112); identifier 19% (84 of 441); **tag cloud 73%** (84 of 115); post-search synonym-type suggestions 43%, no better than manual.
  - Authors' conclusions: identifier and verb–object recommendations were the most successful; verb–object pairs work for exploratory searches where the developer has no specific element in mind; "the readability of the recommended queries matters" — fragmentary term displays were not adopted; explicit selection by the developer beat silent expansion.
- Implication: this is field confirmation of your "object + operation" finding, at small n. It also says synonym expansion after the fact did not help, and a cloud of fragmentary related terms actively failed.

---

## 3. Action–object indexing: AOIG → Find-Concept → Dora → SWUM → Sando

This line of work is nearly exactly your "object + operation" finding. What it was and what became of it:

### Shepherd, Fry, Hill, Pollock, Vijay-Shanker — "Using Natural Language Program Analysis to Locate and Understand Action-Oriented Concerns" (2007) [V-abs + V-text of a lecture deck summarising the paper]
- AOSD 2007, 212–224. https://sites.udel.edu/se-research/2007/04/06/natural-language-program-analysis-to-locate-concerns/ ; summary slides https://cs.wlu.edu/~sprenkles/cs297/lectures/08-conceptsearch.pdf
- Built an action-oriented identifier graph (AOIG): verb–direct-object pairs extracted from method signatures and comments ("remove item", "add auction"). The Find-Concept tool takes a verb query and an object query separately, suggests expansions for each, and shows a result graph.
- Evidence: nine concern-location tasks; compared with Eclipse lexical search and a Google-Desktop-based Eclipse search. Find-Concept beat Eclipse search with statistical significance, was at least as good as the Google-based search on 7 of 9 tasks and more consistent, at equal user effort. Number of subjects not confirmed (I recall 18 — unverified).
- Limits noted in the lecture critique: assumes names and comments are descriptive and accurate.

### Hill, Pollock, Vijay-Shanker — "Exploring the Neighborhood with Dora to Expedite Software Maintenance" (2007) [V-abs]
- ASE 2007, 14–23. https://sites.udel.edu/se-research/2007/11/06/exploring-the-neighborhood-with-dora-to-expedite-maintenance/
- Starts from a seed method and a natural-language query; walks the call graph and keeps only neighbours lexically relevant to the query. Motivating numbers from Pollock's 2012 keynote [V-text, https://www.eecis.udel.edu/~pollock/879tainsef13/icsmkeynote2012.pdf]: a seed with 38 callees of which 2 were relevant; a regex for "add*auction" matching 50 of 1,812 methods of which 2 were relevant. Dora outperformed Suade (structure only) with statistical significance.
- Implication: neither the call graph nor text is enough; text prunes the graph. Useful for your "ordered calls" list — most callees are noise.

### Hill, Pollock, Vijay-Shanker — "Automatically Capturing Source Code Context of NL-Queries for Software Maintenance and Reuse" (2009) [M]
- ICSE 2009. Extracts natural-language phrases from signatures and shows results grouped in a hierarchy of phrases containing the query word, so the user sees "add auction", "add item", "add listener" as siblings and picks. I recall a 22-developer evaluation where it beat the verb–object approach on effort and effectiveness — unverified.
- Implication: this is the direct answer to your issue/read/revoke sibling problem: show the phrase family, let the user discriminate.

### Hill — SWUM, the Software Word Usage Model (PhD 2010; ASE 2011 search paper) [V-abs]
- https://sites.udel.edu/se-research/2010/08/05/natural-language-to-improve-software-search ; https://hiper.cis.udel.edu/doku.php/projects/nlpa/swum
- Generalises verb–object extraction: for each method, identify action, theme (object) and secondary arguments from the name, parameter types and class, using part-of-speech rules tuned to identifiers. Used for search scoring and for Sridhara's comment generation (section 6).

### Sando (Shepherd, Damevski, Ropski, Fritz, FSE 2012 demo) [V-abs]
- Visual Studio extension from ABB research; the Marketplace listing shows 49,331 installs: https://marketplace.visualstudio.com/vsgallery/06f39a31-20ce-408c-afee-8a02b484db1c
- Carried the verb–object idea into the field (see Ge et al. above). About 20% of Sando queries returned nothing at all.

### What became of it
- The idea was never refuted; it was bypassed. From 2018 the research community moved to learned embeddings (NCS, CodeSearchNet, CodeBERT), which absorb action/object information implicitly and need no part-of-speech rules. The Delaware group moved on; Sando targeted old Visual Studio versions and appears unmaintained (unverified).
- The rule-based extraction was the weak part: it depends on Java-style `verbObject` method names. It does nothing for a route handler named `handler`, an anonymous callback, or a name like `g`.
- Nobody, as far as I found, rebuilt the action–object index with an LLM doing the extraction. An LLM can produce (actor, operation, object) from the body even when the name is opaque. That gap is your opening. (Absence claim — I could not search for it after the budget ran out.)

---

## 4. Natural-language and semantic code search; what 2024–2026 says about semantic vs keyword

### Sachdev et al. — NCS (2018) and Cambronero et al. — "When Deep Learning Met Code Search" / UNIF (2019) [V-abs]
- MAPL 2018, https://people.eecs.berkeley.edu/~ksen/papers/ncs.pdf ; FSE 2019, https://arxiv.org/abs/1905.03813
- Facebook. NCS: unsupervised word embeddings over code tokens. UNIF adds supervision.
- Evidence (abstract): supervision improves things "though not necessarily by much"; simple networks beat sequence models; "there is a sizeable gap between the effectiveness of docstrings and a more query-appropriate supervision corpus". A secondary source says NCS was comparable to BM25 on Stack-Overflow-derived queries (unverified).
- Implication: models trained on docstrings learn the author's vocabulary, not the asker's. Same disease as your labels.

### Husain et al. — CodeSearchNet (2019) [V-abs]
- https://arxiv.org/abs/1909.09436 . About 6M functions, 99 queries, about 4k expert relevance annotations. The paper states the core difficulty: code uses abbreviated technical language while queries use everyday descriptions. CoIR (below) later argued that many models overfit to this benchmark.

### CoIR benchmark (ACL 2025) [V-text]
- https://arxiv.org/abs/2407.02883 . Ten datasets. Average NDCG@10: BM25 29.79; BGE-base 42.77; E5-base (110M parameters) 50.90; Voyage-code-002 56.26. "No single model dominates across all tasks."
- Implication: on benchmark natural-language-to-code retrieval, even a 110M-parameter embedding model clearly beats BM25. That is a different setting from an agent or a person iterating with grep.

### Industry evidence, 2024–2026

| Source | What was measured | Result | Tag |
|---|---|---|---|
| Cursor research post on semantic search (Nov 2025) https://cursor.com/blog/semsearch | Own offline benchmark; online A/B | Semantic search + grep vs grep only: +12.5% answer accuracy on average (6.5–23.5% by model). Online: code retention +0.3% overall, +2.6% on codebases with 1,000+ files; 2.2% more dissatisfied follow-ups without it. "The combination of these two leads to the best outcomes." Embedding model trained on agent session traces. | V-text, vendor |
| Claude Code (Cherny, Latent Space podcast, May 2025) https://www.latent.space/p/claude-code | None formal | Started with a local vector index, dropped it. Agentic search "outperformed everything. By a lot" — and "this was just vibes, so internal vibes". Reasons given: index drifts out of sync; security of storing an index. | V-text, anecdote |
| Sourcegraph Cody https://sourcegraph.com/blog/how-cody-understands-your-codebase | None reported | Dropped embeddings for the enterprise product; replaced by keyword search with an adapted BM25 ranking. Reasons were operational (code sent to a third party, index maintenance, scale), not retrieval quality. | V-text, vendor |
| Rogut, "Benchmarking semantic code retrieval on Claude" (AI Engineer Europe 2026) https://ai.engineer/talks/zKk7sDMGDEQ-benchmarking-semantic-code-retrieval-on-claude | About 50 tasks with human-annotated targets | File precision 65% (stock) → 87% (windowed reads + semantic search); recall mixed, sometimes lower. Semantic search helped "where related behavior used different keywords"; grep won when an identifier was known. Speaker works for a vector-database vendor. | V-text, vendor |
| GitHub Copilot embedding model (Sept 2025) https://github.blog/news-insights/product-news/copilot-new-embedding-model-vs-code/ | Internal benchmarks | +37.6% relative retrieval quality (0.362 → 0.498); index 8x smaller. Hard negatives ("near misses") gave the biggest gain. | V-text, vendor |

Blunt reading:
- No independent, controlled 2024–2026 study settles semantic vs keyword for humans. Everything above is vendor data or anecdote.
- The consistent pattern: **hybrid wins; semantic search earns its keep exactly when the asker's word is not in the code and the codebase is large; lexical wins when an identifier is known.** The online effect on real work is small (0.3–2.6%).
- Hard negatives matter most. Your issue/read/revoke triple is a hard-negative set. A generic embedding model will rank the three siblings almost identically.
- At 118 units none of the scaling arguments apply. You can let a model read every label for every query.

---

## 5. Where the user's vocabulary lives

### Tests ↔ code traceability [V-abs]
- White & Krinke, TCTracer (ICSE 2020; EMSE 2022) https://link.springer.com/article/10.1007/s10664-021-10079-1 . Links tests to the functions/classes they test using a combination of static name similarity and dynamic call information, on five systems. Naming conventions alone are precise when followed but have poor recall, and fail when projects do not follow them.
- Implication: your pilot already found that the test text held the user-side phrase ("anonymous visitors"). Test names and `describe`/`it` strings are the one place in a repository written in behaviour vocabulary. Link each test to the units it exercises (name match plus the calls it makes) and index the units under the test's sentence.

### Requirements ↔ code traceability [V-abs]
- Zou et al. 2025, "Natural Language–Programming Language Software Traceability Link Recovery Needs More than Textual Similarity" https://arxiv.org/abs/2509.05585 . Textual similarity is insufficient across the NL–code gap; adding structural/auxiliary information raised F1 by 3.68% (graph model) and 8.84% (Gemini 2.5 Pro with extra input) over the prior best on twelve projects.
- Thirty years of traceability research say the same thing: the requirement's words and the code's words differ, and a second signal is needed.

### Behaviour-driven specs (Gherkin) and ubiquitous language (Evans, Domain-Driven Design, 2003) [M]
- Both are *prescriptions* for a shared vocabulary: Gherkin scenarios ("Given an anonymous visitor / When they open a shared note / Then …") bound to step definitions; DDD asks that domain terms be used identically in speech, docs and code.
- Evidence that they improve findability: I know of none that is rigorous. Studies of BDD practice (e.g. Binamungu et al., SANER 2018) mostly report maintenance pain with large scenario suites. Unverified.
- Implication: do not wait for the author (an agent) to follow DDD. But a Gherkin-style sentence is a good *generated* alias format: actor + action + object + outcome.

### Change-history and transcript mining
- Kevic & Fritz (section 2) learned task-word → code-word mappings from past change tasks.
- Cursor trains its embedding model on agent session traces (query → what the agent eventually needed).
- I found no published work that mines the *user's own prompts in the agent transcript* as aliases for the code the agent then wrote. It is the obvious move for your tool: the prompt that caused a function to exist is a description of it in the user's words, with a ground-truth link (the edits that followed). Absence unverified.

---

## 6. Retrieval from a remembered behaviour when the user's word is not in the code: every known technique

Ordered roughly from cheapest to most expensive. "Evidence" is the best I found, not a guarantee it transfers.

| # | Technique | What it does | Evidence | Verdict for a 100–1,000-unit, local-model tool |
|---|---|---|---|---|
| 1 | **Unlimited aliasing at index time** | Store many names per unit, from many people/sources | Furnas 1987: several-fold improvement; single name fails 80–90% | Do it. The foundation. |
| 2 | **Document expansion by predicted queries** (doc2query) | A model writes the questions each unit answers; they are indexed with the unit | Nogueira et al. 2019, https://arxiv.org/abs/1904.08375 : state of the art on two retrieval tasks at the time; all cost is at index time | Do it. This is aliasing with a generator. Generate questions in user language ("who can open a shared note?"), not descriptions. |
| 3 | **Chunk context prepended before indexing** | A model writes 50–100 tokens situating the chunk; indexed for both BM25 and embeddings | Anthropic 2024, https://www.anthropic.com/news/contextual-retrieval : top-20 retrieval failures 5.7% → 3.7% (embeddings), 2.9% (+BM25), 1.9% (+reranker). Not code-specific | Do it; your labels already are this. Index them lexically too. |
| 4 | **Action–object (and actor) indexing** | Index by (operation, object) pairs; query the two slots separately; show siblings | Shepherd 2007 (beat lexical search); Ge et al. 2017 (21% vs 49% failure in the field, n=112 queries) | Do it, with the model doing extraction. Add the *actor* slot — your failing query was an actor word. |
| 5 | **Pre-search suggestion / autocomplete from the index vocabulary** | User sees the project's terms and phrases while typing | Ge et al.: 34% of queries adopted; identifier 19% and verb–object 21% failure vs 49% manual | Do it. Converts recall into recognition. |
| 6 | **Phrase-family result grouping** | Results grouped under phrases containing the query word, siblings side by side | Hill et al. 2009 [M] | Do it. The fix for issue/read/revoke. |
| 7 | **Mine user-side text: tests, UI strings, routes, error messages, commit messages, README** | Attach those strings to the units they reach | TCTracer; your own pilot | Do it. Tests and UI strings first. |
| 8 | **Mine the agent transcript and the user's prompts** | Prompt text becomes an alias for the code edited in response | Cursor trains on session traces; Kevic & Fritz dictionary. No direct study found | Do it. Unique to your setting and nearly free. |
| 9 | **Hybrid lexical + embedding retrieval** | BM25 for exact terms, vectors for paraphrase, fused | CoIR: embeddings ≫ BM25 on NL→code; Cursor/Anthropic: combination best | Do it, small embedding model. Keep the lexical side. |
| 10 | **Model reads all candidates (rerank / agentic search)** | A model judges each candidate label against the question | Claude Code anecdote; rerankers in #3 | Do it at this scale: 118 labels fit in one prompt of a 4B model. Likely the single biggest immediate gain. |
| 11 | **Query expansion with a thesaurus** (WordNet, SE-specific synonyms) | Add synonyms to the query | Ge et al.: post-search synonym suggestions 43% failure, no better than manual; general-English thesauri known to hurt on code | Weak. Only with a project-specific synonym list, and shown to the user. |
| 12 | **Query reformulation recommenders** (Refoqus) | Predict expand/reduce/replace | Haiduc 2013: 84% improved or preserved | Too heavy; needs training queries. Take the lesson: offer "remove a word" too. |
| 13 | **Hypothetical-document / generated-code query expansion** (HyDE, GACR, ReCo) | Model writes a fake answer (code) for the query; search with that | HyDE https://arxiv.org/abs/2212.10496 ; GACR https://arxiv.org/abs/2212.10692 ; ReCo https://arxiv.org/abs/2401.04514 — gains on benchmarks | Poor fit. A small model guessing code for an unfamiliar project guesses the wrong identifiers; adds a model call per query. |
| 14 | **Rewriting the corpus into natural language/pseudocode and indexing only that** | Replace code with NL before embedding | Gurioli et al. 2026, https://arxiv.org/abs/2605.08299 : corpus-only rewriting **degraded retrieval in 56 of 90 configurations**; rewriting both query and corpus gave the largest gains, mostly for lightweight encoders | Do not replace; *add*. Keep code tokens in the index next to the generated text. |
| 15 | **Hierarchical summaries (function → file → module) as retrieval units** | Query can land on a module description | HCGS, https://arxiv.org/abs/2504.08975 : up to 82% relative top-1 improvement on a large codebase; self-reported | Useful once repos exceed a few hundred units. |
| 16 | **Latent semantic indexing / topic models** | Co-occurrence-based term association | Marcus 2004 onward | Obsolete; subsumed by embeddings. |
| 17 | **Structure-guided expansion from a seed** (Dora, Suade) | From one hit, follow calls filtered by query relevance | Dora beat structure-only | Do it as the step *after* landing. |
| 18 | **Adaptive indexing from use** | When a user's failed query ends at a unit, store the query as an alias for it | Furnas's "adaptive indexing" [M]; Cursor's trace-trained embeddings | Do it. One reviewer's failures today are tomorrow's aliases. |
| 19 | **Dynamic/feature-trace location** (run the behaviour, see what executes) | Software reconnaissance | Out of scope here (another agent) | Strongest signal when the behaviour can be triggered. |
| 20 | **Ask a model that can read the code** (chat) | No index | GILT (section 7): more sub-tasks completed, no better understanding | Fallback, not a map. |

What none of them solve: **discrimination between siblings.** Every technique above improves recall. Your failure after "share" was a precision failure among three units that share an object. Only #4/#6 (show operations of the same object side by side) and hard-negative training (GitHub) address it.

---

## 7. Code summarization

### Pre-LLM

- **Sridhara, Hill, Muppaneni, Pollock, Vijay-Shanker — "Towards Automatically Generating Summary Comments for Java Methods" (ASE 2010)** [V-abs]. https://www.doi.org/10.1145/1858996.1859006 . Selects important statements with SWUM and generates verb phrases; judged by developers on accuracy, content adequacy and conciseness. Numbers not retrieved. Later work by the same group detected "high-level actions" inside methods (ICSE 2011) [M] — the ancestor of section-level outlines.
- **Haiduc, Aponte, Moreno, Marcus — "On the Use of Automated Text Summarization Techniques for Summarizing Source Code" (WCRE 2010)** [M]. Term-based summaries; simple positional heuristics (terms from the name and signature) were competitive with LSI.
- **De Lucia et al. — "Labeling Source Code with Information Retrieval Methods" (ICPC 2012; EMSE 2014)** [M]. Compared automatic keyword labels with labels developers wrote; simple heuristics (words from class name, signatures, attribute names) overlapped with human labels better than LSI/LDA topic labels. Unverified numbers. Relevant to your short labels: for most code, the best automatic label is close to a cleaned-up name.
- **Moreno et al. — class summaries from stereotypes (ICPC 2013); Dragan, Collard, Maletic — method stereotypes (ICSM 2006)** [M]. Classify methods as accessor/mutator/collaborator/controller/factory and classes as entity/boundary/data-provider, then fill templates. Cheap, deterministic, never hallucinates. Stereotypes are a ready-made source for an icon per unit that means something fixed.
- **McBurney & McMillan — context-aware summaries (ICPC 2014; TSE 2016)** [M; PDF location seen, not read]. https://www3.nd.edu/~cmc/papers/mcburney_tse15.pdf . Summaries that say how a method is *used* (who calls it, why) instead of what its body does; I recall readers rated them higher than body-only summaries. Unverified.

### What programmers read in order to summarise

- **Rodeghero et al. (ICSE 2014; TSE 2015)** [V-abs]. Eye tracking of 10 professional Java programmers summarising short methods shown as images: they read the signature most (confirmed through Abid et al.'s description of the study). I recall invocations next and control flow least — unverified. https://www3.nd.edu/~cmc/papers/rodeghero_tse15.pdf
- **Abid, Sharif, Dragan, Alrasheed, Maletic — "Developer Reading Behavior While Summarizing Java Methods: Size and Context Matters" (ICSE 2019)** [V-text]. https://par.nsf.gov/servlets/purl/10148763 . 18 developers, 63 methods, real IDE with scrolling and navigation. Contradicts Rodeghero: developers focus on the body more than the signature, more so as methods grow; much gaze goes to call terms; control-flow terms are revisited briefly, not read at length; experts write summaries from the lines they read most.
- Implication: both studies agree that **calls carry the meaning and control-flow keywords do not**. A summary that mirrors the control structure is spending words on what readers skip.

### LLM era

- **Sun et al. — "Source Code Summarization in the Era of Large Language Models" (ICSE 2025)** [V-text]. https://arxiv.org/abs/2407.07959
  - BLEU/METEOR/ROUGE correlate weakly or negatively with human ratings; a GPT-4 judge correlates best. Human ratings of the *reference* (developer-written) summaries were 3.05–3.56 out of 5, against 4.06–4.25 for GPT-4's.
  - No prompting technique wins everywhere; fancier prompts do not reliably beat zero-shot.
  - By comment intent category: **CodeLlama-Instruct 7B matched or beat GPT-4 on "Why" (4.29 vs 4.28) and "Property" (4.19 vs 4.06)**, and was weakest on "How-it-is-done" (3.85).
- **Haldar & Hockenmaier — "Analyzing the Performance of Large Language Models on Code Summarization" (2024)** [V-abs]. https://arxiv.org/abs/2404.08018 . LLM summary quality tracks token overlap between code and reference, and that overlap is concentrated in the **function name**. Summaries lean on names.
- **Khatib, Pu, Vasilescu, Nagappan — "Using Mutation-Analysis to Examine an LLM's Ability to Summarize Code" (2026)** [V-abs]. https://arxiv.org/abs/2602.17838 . Inject a behaviour-changing mutation and see whether the summary changes. 624 evaluations, 62 programs. Summary accuracy fell from 76.5% (single functions) to 17.3% (multi-threaded systems); on 150 mutated human-written programs GPT-4 reflected the change 49.3% of the time, GPT-5.2 85.3%. Conclusion: models describe "what the code looks like it should do", not what it does.
- **Wan et al. — "Hallucinations in LLM-based Code Summarization: Unveiling, Detection and Mitigation" (FSE 2026)** [V-abs]. https://conf.researchr.org/details/fse-2026/fse-2026-research-papers/66/Hallucinations-in-LLM-based-Code-Summarization-Unveiling-Detection-and-Mitigation . Hallucination rate of Qwen2.5-Coder-7B rises from 17% to 97% on semantically perturbed code; DeepSeek-Coder-6.7B sits at 66% (59% after mitigation). Entity-level detector reaches F1 0.95.
- **"ETF: An Entity Tracing Framework for Hallucination Detection in Code Summaries" (2024; authors not confirmed here)** [V-abs]. https://arxiv.org/abs/2410.14748 . Checks each entity mentioned in a summary against entities found by static analysis; 73% F1 at spotting hallucinated summaries; about 10k labelled samples.
- **Repository-level documentation generators** — RepoAgent (EMNLP 2024 demos, https://arxiv.org/abs/2402.16667): in a blind preference test three evaluators preferred generated docs over human-written for 70% (Transformers) and 91% (LlamaIndex) of 150 items [V-abs]. CodeWiki (2025, https://arxiv.org/abs/2510.24428): 68.79% vs 64.06% for DeepWiki on an LLM-judged rubric [V-abs]. **Neither measures whether a reader understands or changes the code faster.** I found no task-based evaluation of DeepWiki-style output.

---

## 8. Do generated summaries help, and in what form?

**Short answer: they are liked far more reliably than they help. The form that has evidence is short, anchored to the code, about intent and effect, and attached to the real code rather than replacing it.**

Evidence that measures comprehension or task outcome (not preference):

| Study | Design | Outcome | Tag |
|---|---|---|---|
| Stapleton et al., "A Human Study of Comprehension and Code Summarization", ICPC 2020. https://maiziezhoulab.github.io/paper/huang-icpc2020.pdf | n=45 students and professionals; each Java method shown with a human-written or a machine-generated summary; comprehension questions and a coding task | Human-written summaries gave significantly better comprehension (p=0.029). Participants' *perception* of summary quality did not differ and **did not correlate with their comprehension**. BLEU/ROUGE did not correlate with comprehension. Pre-LLM generator. | V-text |
| Nam et al., "Using an LLM to Help With Code Understanding" (GILT), ICSE 2024. https://arxiv.org/abs/2307.08177 | n=32, within-subjects, in-IDE GPT-3.5 explanations vs web search, unfamiliar APIs | +0.47 sub-tasks completed (p<0.01); gain came from professionals, not students. **No significant difference in time or in a code-understanding quiz.** Rated more useful (TAM 33.5 vs 27.3). Participants reported having to read a lot of text, wanting "a simpler view", and "comprehension outsourcing". | V-text |
| Yan, Hwang, Wu, Head, "Ivie: Lightweight Anchored Explanations of Just-Generated Code", CHI 2024. https://arxiv.org/abs/2403.02491 | n=32, mostly graduate students; 1–2 sentence labels placed beside expressions and blocks of generated code vs a chatbot | Comprehension questions 90.2% vs 65.0% correct (p<0.001); answers faster (2.8 s vs 3.6 s); distraction rating 1 vs 3 of 7. Participants called chatbot answers "long paragraphs of general ideas". | V-text |
| Shi et al., "Natural Language Outlines for Code", FSE 2025 industry track. https://arxiv.org/abs/2408.04820 | 30 Python functions, 300 outlines, rated by 6 engineers (5 of them authors) | Best model: about 60% excellent, 90% acceptable or better, 80% completely correct; **about 4.2 statements per function**. Too many statements was treated as a failure of abstraction. Usefulness for search/navigation was *not* evaluated. | V-text |
| Kruse, Puhlfürß, Maalej, "Can Developers Prompt?", ICSME 2024. https://arxiv.org/abs/2408.00686 | 20 professionals, 30 students | Generated documentation was rarely judged perfect; seen as a draft to refine. | V-abs |
| Khatib et al. 2026; Wan et al. 2026; Haldar 2024 (section 7) | Automated | Summaries follow names and apparent intent; 15–50% miss a real behaviour change; 7B models hallucinate in 17–66% of summaries | V-abs |

What follows from it:

1. **Preference is not evidence.** Every generator paper reports that people like the output. The two studies that tested understanding found no gain from long explanations (GILT) or a loss against human text (Stapleton), and found that liking did not predict understanding.
2. **Form matters more than model.** Ivie's short labels beside the code beat a chatbot on the same model by 25 points. NL outlines aim at about four statements per function. Long, detached prose is the form that fails.
3. **Content: intent, effect and properties — not a paraphrase of the body.** Small models are as good as large ones on "why" and "property" and worst on "how it is done" (Sun). Readers skip control flow (Rodeghero, Abid). Robillard and DeLine's developers listed *intent documentation* first among five obstacle themes (section 10). A summary of "how" is the code again, in a worse notation — which is what your reviewer told you.
4. **Summaries inherit the names.** If the agent named something misleadingly, the summary will repeat the mistake fluently (Haldar; Khatib). The summary is not an independent witness.
5. **A wrong summary is worse than none.** Ko's failed searches began with plausible, misleading cues. Wrong code comments were the documentation issue practitioners most often flagged as important (49%, Aghajani 2020).
6. **Multi-level works if the reader chooses the level.** Ivie (block label → hover for expression labels) and NL outlines (section headers that fold the code beneath) both keep the real code one gesture away. No study I found supports a separate summary document as a replacement for code.

---

## 9. Naming and identifiers

- **Lawrie, Morrell, Feild, Binkley — "What's in a Name? A Study of Identifiers" (ICPC 2006)** [M]. Full words > abbreviations > single letters for comprehension; well-chosen abbreviations were often nearly as good as full words.
- **Hofmeister, Siegmund, Holt — "Shorter Identifier Names Take Longer to Comprehend" (SANER 2017)** [V-text]. https://www.se.cs.uni-saarland.de/publications/docs/HoSeHo17.pdf . 72 professional C# developers, within-subjects, defect finding. Words gave 19% faster comprehension than letters and abbreviations; no significant difference between letters and abbreviations.
- **Avidan & Feitelson — "Effects of Variable Names on Comprehension" (ICPC 2017)** [V-text]. https://www.cs.huji.ac.il/~feit/papers/Names17ICPC.pdf . 9 professionals, 6 production methods, original names vs single letters. Parameter names matter more than locals. In 3 of 6 methods the original names gave **no advantage over meaningless letters**, because the original names were poor or misleading. Feitelson's group later summarises this as "misleading names are worse than meaningless names".
- **Arnaoudova, Di Penta, Antoniol — "Linguistic Antipatterns" (EMSE 2016)** [V-abs]. https://doi.org/10.1007/s10664-014-9350-8 . Catalogue of name/behaviour contradictions ("get" that sets, "is" that returns a list, names that say one and return many). 69% of external and 51% of internal developers saw them as poor practice; only 10% of the instances shown to project developers (5 of 47) were then removed.
- **Feitelson et al. 2022** (section 1): 6.9% same-name probability.

Implications:
- "file map" is a textbook case: the name was fine for its author and misleading for a reader with a different prior. Names cannot be made reader-independent; the 6.9% figure says so.
- Opaque names (`g`, `ctx`, `fmap`) are the *lesser* problem — they are honestly opaque and a hint fixes them. Names that collide with a common meaning (`map`, `id`, `token`, `share`) are the dangerous ones. A tool can detect these mechanically: a project term whose local referent (a dictionary of path → version) differs from its dominant general meaning.
- Linguistic-antipattern checks (name says X, code does Y) are cheap, deterministic, and exactly the warning a reader of AI-written code needs. Authors rarely fix them; so show them to readers.

---

## 10. Documentation developers actually use, and documentation in place

- **Lethbridge, Singer, Forward — "How Software Engineers Use Documentation: The State of the Practice" (IEEE Software 2003)** [V-abs]. https://courses.cs.duke.edu//cps196.1/fall11/classwork/Lethbridge-Singer-Forward-2003.pdf . Three industrial studies. Documentation is not kept up to date; out-of-date documentation can still be useful; engineers use simple, cheap forms.
- **Robillard — "What Makes APIs Hard to Learn?" (IEEE Software 2009); Robillard & DeLine — "A Field Study of API Learning Obstacles" (EMSE 2011)** [V-text for 2011]. https://www.cs.mcgill.ca/~martin/papers/ese2011.pdf . Microsoft: exploratory survey (80 respondents), 28 interviews, follow-up survey (334 respondents). The worst obstacles concern learning resources. Five themes: **documentation of intent**; code examples; **matching APIs with scenarios**; penetrability (being able to see inside); format.
  - Implication: "matching APIs with scenarios" is your retrieval problem, raised in a study with over 400 survey respondents. "Intent" is what they wanted written down.
- **Aghajani et al. — "Software Documentation Issues Unveiled" (ICSE 2019)** [V-abs], https://emadpres.github.io/pdfs/icse2019.pdf : 878 artifacts, taxonomy of 162 issue types. **"Software Documentation: The Practitioners' Perspective" (ICSE 2020)** [V-text], https://www.inf.usi.ch/faculty/lanza/PUBS/P/Agha2020a.pdf : 146 practitioners. Clarity was the readability issue rated important by most (88%); wrong code comments were rated important by almost half (49%); missing code comments 28%.
- **Robillard et al. — "On-Demand Developer Documentation" (ICSME 2017)** [M]. Vision paper by about 15 researchers: documentation should be generated in response to a developer's query, for their task, instead of written ahead of time. No evaluation; it is the agenda that LLM tools then carried out.
- **Nam, Macvean, Myers, Vasilescu — documentation log analysis (CHI 2024)** [V-abs]. https://arxiv.org/abs/2310.10817 . Page-view logs of four cloud services tie documentation use to user characteristics and adoption.

### Definitions and explanations in place
- **Head et al. — ScholarPhi (CHI 2021)** [V-abs]. https://arxiv.org/abs/2009.14237 . Click a term or symbol in a paper and get its definition *as it applies at that position*, without leaving the passage. n=27, within-subjects against a normal PDF reader; quantitative and subjective results strongly favoured it with one exception (not retrieved); readers wanted it for everyday reading.
  - Implication: this is the direct fix for "five glossary look-ups, 96 seconds". The definition must come to the reader, scoped to where they are, in one line.
- **Ivie** (section 8): the same idea for generated code, with a 25-point comprehension gain.
- **Oney & Brandt — Codelets (CHI 2012)** [M]: examples that stay linked to the code they were pasted into; I recall a lab study showing faster task completion. **Horvath et al. — Adamite (CHI 2022) and Meta-Manager (2024)** [M]: annotations anchored to documentation or code, and capture of provenance (where code came from, including AI chat) so later readers can ask "why is this here". Numbers unverified.
- **CodeTour (VS Code extension), Swimm (commercial)** [M]: guided walkthroughs anchored to lines, with Swimm detecting drift when the code changes. I know of no rigorous evaluation of either. Literate programming (Knuth 1984) has the same status: admired, rarely adopted, not shown to help readers in controlled studies.
- Hover/tooltip documentation: I found no controlled evidence specific to IDE hovers. The closest are ScholarPhi and Ivie, both positive.

---

## 11. Navigation aids that reduce reading

- **Kersten & Murphy — "Using Task Context to Improve Programmer Productivity" (Mylar/Mylyn, FSE 2006)** [V-text]. https://www.st.cs.uni-saarland.de/edu/softmine2007/Papers/mylar.pdf
  - Degree-of-interest model built from the programmer's own interaction; views filtered to the task context.
  - Field study: 99 signed up, **16** met the activity threshold. Edit ratio (edits ÷ selections) improved for 13 of 16; paired t-test on log ratios p = 0.003. 84% of selections were of elements already in the task context. The "Active Search" feature that proposed related elements was used repeatedly by only five people — confusing UI, too many matches.
  - Limits: self-selected sample, no control over tasks, proxy metric.
  - Fate: shipped in Eclipse as Mylyn for years; founded Tasktop. The most successful research-to-practice transfer in this list.
  - Implication: filtering to what the task touched works. You get the task context for free — the agent's transcript lists exactly which units it read and edited. That is a degree-of-interest model nobody had to instrument.
- **DeLine, Czerwinski, Robertson — Team Tracks (VL/HCC 2005); Singer, Elves, Storey — NavTracks (ICSM 2005)** [M]. Recommend "files visited together" from navigation history. Small studies, positive for newcomers. Same asset: the agent's navigation is such a history.
- **Robillard & Murphy — Concern Graphs / FEAT (ICSE 2002); Robillard — Suade (FSE 2005)** [M]. Represent a concern as a set of program elements and relations; Suade ranks structurally related elements by specificity. Dora (section 3) beat Suade by adding text.
- **Čubranić & Murphy — Hipikat (ICSE 2003; TSE 2005)** [M]. Project memory linking code, issues, mail and commits to recommend artefacts to newcomers. Helped newcomers find starting points; recommendations were not always trusted.
- **Jakobsen & Hornbæk — "Evaluating a Fisheye View of Source Code" (CHI 2006)** [V-text]. https://www.kasperhornbaek.dk/papers/CHI2006_FisheyeView.pdf . 16 participants, Eclipse editor that keeps a context area of high-interest lines above and below the focus. Overall faster (p=.047) with a task interaction: about 51% faster on tasks about delocalised code, 18% faster on another task type, slower on some; correctness equal (89% vs 91%); preferred. **"Fisheyes in the Field" (CHI 2009)** [V-abs], DOI 10.1145/1518701.1518943: 10 programmers in real work used it about as often as other IDE tools; several designed features went unused.
  - Implication: elision helps when the needed information is delocalised and hurts when the elided line was the one needed. Folding by semantic relatedness to the focus, not by syntax.
- **Karrer et al. — Stacksplorer (UIST 2011); Krämer et al. — Blaze (2012), "How Tools in IDEs Shape Developers' Navigation Behavior" (CHI 2013)** [V-abs]. https://hci.rwth-aachen.de/stacksplorer . Callers in a left column, callees in a right column, always visible. Three of four maintenance tasks significantly faster with higher success; usability score 85.4. Never shipped beyond a beta.
  - Implication: always-visible one-hop neighbours beat on-demand call hierarchy. Your "ordered calls" belong beside the code, not in a summary document.
- **"Peek definition", breadcrumbs, call hierarchy, code folding** — universal in IDEs; I found no controlled evidence specific to them beyond the above.

### Abstracted or pseudocode views instead of real code
- **Oda et al. — "Learning to Generate Pseudo-code from Source Code" (ASE 2015)** [M]: line-by-line natural-language pseudocode improved comprehension for programmers unfamiliar with the language. The benefit was for novices in that language; unverified.
- **Yakdan et al. — "Helping Johnny to Analyze Malware" (IEEE S&P 2016)** [M]: a decompiler tuned for readability (fewer gotos, better names) improved analysts' task success over a standard one. Supports "cleaner real code helps"; does not support "prose instead of code".
- Block-based views (Weintrop & Wilensky) help beginners and are not used by professionals [M].
- **NL outlines** (section 8): the one professional-audience design in this family, and it keeps the code.
- Verdict: I found no evidence that experienced developers want, trust or use a simplified *replacement* view of code they must then edit. Evidence favours annotation of real code (Ivie, outlines, fisheye context) over substitution. Your reviewer's "still felt like reading code" fits.

---

## 12. Small local models

What the 2024–2026 evidence supports for models of 8B parameters or fewer:

- **Summaries of intent and properties: adequate.** CodeLlama-Instruct 7B equals GPT-4 on "why" and "property" summaries and trails on "how it is done" (Sun et al., ICSE 2025).
- **Faithfulness: poor and uneven.** Natural hallucination rate 17% for Qwen2.5-Coder-7B and 66% for DeepSeek-Coder-6.7B (Wan et al., FSE 2026). Model choice within the size class changes the rate fourfold. Under misleading surface cues the rate goes to 97%.
- **They lean on names** (Haldar & Hockenmaier). On agent-written code with decent names this flatters them; on a misnamed unit they will confirm the wrong name.
- **Fine-tuning small code models with QLoRA for summarisation is feasible** on modest hardware (https://arxiv.org/abs/2502.03617) [V-abs]. Not needed at your stage.
- **Embeddings: small is fine.** E5-base at 110M parameters already beats BM25 by 21 NDCG points on CoIR. Code-specific small models exist: jina-code-embeddings at 0.5B and 1.5B (https://arxiv.org/abs/2508.21290) [V-abs]; Qodo-Embed-1 1.5B, vendor-reported CoIR 68.53 (https://www.qodo.ai/blog/qodo-embed-1-code-embedding-code-retrieval) [V-abs, vendor]. Lightweight encoders benefit most from natural-language rewriting of both query and corpus (Gurioli et al. 2026).
- **Cheap checks instead of a bigger model:** entity tracing — every identifier or entity a label mentions must exist in the unit (ETF, F1 73%; Wan et al.'s detector 0.95). This is static, runs in milliseconds, and catches the commonest small-model failure.

Cheap sources of user-vocabulary aliases, in order of value per unit of effort:
1. The user's prompts in the agent transcript, linked to the edits that followed.
2. Test names and `describe`/`it` strings, linked by call.
3. UI strings, route paths, CLI help text, error messages reachable from the unit.
4. Commit messages and PR descriptions touching the unit.
5. Model-generated questions per unit (doc2query style), written from the actor's point of view.
6. Failed queries from real use, attached to wherever the user ended up.

---

## What this says we should do

Ranked by expected effect on "find the starting point in seconds".

1. **Index every unit under many user-side names, not one label.** Sources: user prompts from the transcript, test sentences, UI strings, generated actor-voice questions, past failed queries. Keep the code tokens in the same index; add, never replace (Furnas; doc2query; Gurioli: replacing hurt in 56 of 90 configurations).
2. **Make (actor, operation, object) the retrieval unit and the display unit.** Have the model extract the triple per unit. Show results grouped by object with the operations side by side (issue / read / revoke), so the user discriminates by recognition (Shepherd 2007; Hill 2009; Ge 2017: 21% vs 49% failure).
3. **At your scale, let the model read all labels for each query** and return a short ranked list with a reason. 118 labels fit in one prompt of a 4B model. Add a small embedding model plus BM25 when repositories exceed what fits (Cursor, Anthropic: hybrid is best).
4. **Suggest while typing from the project's own vocabulary** — identifiers and operation–object phrases — and show readable phrases, never a cloud of fragments (Ge 2017: tag cloud failed 73%).
5. **Put a one-line "here this means…" on every result and every project term, in place.** Detect project terms that collide with a common meaning (`map`, `id`, `token`) and flag those first (ScholarPhi; Ivie; Avidan & Feitelson).
6. **Rewrite branch summaries as: one intent line, the observable effect, the guards as properties — about four statements — attached to the real code as foldable section headers.** Drop the paraphrase of calls and control flow; show calls as always-visible neighbours instead (Sun; Abid; NL outlines; Stacksplorer).
7. **Check every generated label and summary mechanically** (entities exist; name-vs-behaviour antipatterns) and show the source of each claim: from the name, from a test, from the user's prompt. Suppress labels that fail (Wan; ETF; Khatib; Ko).
8. **Use the transcript as the task context.** Units the agent read and edited for a change are the degree-of-interest set; show those and their one-hop neighbours first (Kersten & Murphy; Dora).
9. **Learn from failure.** Store each failed query against the unit the user finally opened (adaptive indexing).
10. **Measure outcomes, not liking.** Time to the correct unit, correctness of a prediction about behaviour, false-lead count. Liking does not predict comprehension (Stapleton; GILT).

## What we are probably getting wrong

1. **Treating retrieval as a ranking problem.** The reviewer could not *produce* a query term. That is a recall-versus-recognition problem; the fix is showing vocabulary (facets, suggestions, phrase families), not a better ranker.
2. **One label per unit.** Furnas's 80–90% failure applies to any single name, including a model's. Model labels are in the author's vocabulary, because the model reads the author's names.
3. **Labelling units independently.** Sibling units get near-identical labels ("manages share token"). Labels must be written contrastively, with the siblings in the prompt, stating what differs.
4. **Trusting labels as cues.** A plausible wrong cue is the most expensive thing in code search (Ko: 88% of searches useless, begun from misleading cues). Emoji and short labels are high-salience cues with no error bars. Coverage is being optimised where precision matters.
5. **Summaries that restate the body.** "Signature, ordered calls with inputs, guards" is a transcription of structure. Small models are worst at exactly that content, readers skip it, and it "still felt like reading code" because it is.
6. **Summaries as a separate artefact.** The evidence for explanation is all for short text anchored to real code. A parallel document doubles what must be read and trusted.
7. **A glossary as a place to go.** 96 seconds for five look-ups is the cost of a detached glossary. Definitions must arrive at the point of reading.
8. **Assuming an embedding index is the answer.** Vendor results show modest real-world gains, mostly at scale, and embeddings do not separate siblings without hard-negative training. At 100–1,000 units it is the wrong first investment.
9. **Ignoring the transcript.** The user's own words for each piece of code, the agent's reading path, and the reason each unit exists are already recorded. No surveyed tool had that; most of this literature is about reconstructing it.
10. **Judging by one reviewer's impressions.** Useful for finding problems; cannot tell you a redesign worked. The literature's main methodological lesson is that preference and comprehension come apart.
11. **Expecting the common term "id" to be a retrieval problem.** A term in half the units carries no information; inverse document frequency removes it. The real problem is terms in three units — the siblings.

---

## Sources

Verified in this session (text or abstract):

- Furnas et al. 1987 — https://dblp1.uni-trier.de/rec/journals/cacm/FurnasLGD87.html
- Sadowski et al. 2015 — https://research.google/pubs/how-developers-search-for-code-a-case-study/
- Stolee et al. 2025 — https://kstolee.github.io/assets/papers/stolee2025FSE.pdf
- Ko et al. 2006 — https://faculty.washington.edu/ajko/papers/Ko2006SeekRelateCollect.pdf
- Starke et al. 2009 (existence only) — https://dx.doi.org/10.1109/ICSM.2009.5306335
- Damevski et al. 2016 — https://damevski.github.io/files/icse-2016-field-study.pdf
- Ge et al. 2017 — https://damevski.github.io/files/sando-rec.pdf
- Sando listing — https://marketplace.visualstudio.com/vsgallery/06f39a31-20ce-408c-afee-8a02b484db1c
- Shepherd et al. 2007 — https://sites.udel.edu/se-research/2007/04/06/natural-language-program-analysis-to-locate-concerns/ ; https://cs.wlu.edu/~sprenkles/cs297/lectures/08-conceptsearch.pdf
- Hill et al. 2007 (Dora) — https://sites.udel.edu/se-research/2007/11/06/exploring-the-neighborhood-with-dora-to-expedite-maintenance/
- Pollock keynote 2012 — https://www.eecis.udel.edu/~pollock/879tainsef13/icsmkeynote2012.pdf
- Hill thesis / SWUM — https://sites.udel.edu/se-research/2010/08/05/natural-language-to-improve-software-search ; https://hiper.cis.udel.edu/doku.php/projects/nlpa/swum
- Haiduc et al. 2013 — https://people.lu.usi.ch/bavotg/papers/icse2013_QueryReformulation.pdf
- Dit et al. 2013 — https://www.cs.wm.edu/~denys/pubs/JSME-FL-SurveyCRCV1.pdf
- Kevic & Fritz 2014 — https://www.ifi.uzh.ch/en/seal/people/kevic/researchprojects/SearchTermIdentification.html
- Rahman et al. 2018 — https://arxiv.org/abs/1803.08612
- NCS — https://people.eecs.berkeley.edu/~ksen/papers/ncs.pdf ; UNIF — https://arxiv.org/abs/1905.03813
- CodeSearchNet — https://arxiv.org/abs/1909.09436 ; CoIR — https://arxiv.org/abs/2407.02883
- Cursor — https://cursor.com/blog/semsearch
- Latent Space interview — https://www.latent.space/p/claude-code
- Sourcegraph — https://sourcegraph.com/blog/how-cody-understands-your-codebase
- Rogut talk — https://ai.engineer/talks/zKk7sDMGDEQ-benchmarking-semantic-code-retrieval-on-claude
- GitHub — https://github.blog/news-insights/product-news/copilot-new-embedding-model-vs-code/
- Anthropic contextual retrieval — https://www.anthropic.com/news/contextual-retrieval
- doc2query — https://arxiv.org/abs/1904.08375 ; HyDE — https://arxiv.org/abs/2212.10496 ; GACR — https://arxiv.org/abs/2212.10692 ; ReCo — https://arxiv.org/abs/2401.04514
- Gurioli et al. 2026 — https://arxiv.org/abs/2605.08299 ; HCGS — https://arxiv.org/abs/2504.08975
- TCTracer — https://link.springer.com/article/10.1007/s10664-021-10079-1 ; Zou et al. 2025 — https://arxiv.org/abs/2509.05585
- Sridhara et al. 2010 — https://www.doi.org/10.1145/1858996.1859006
- Rodeghero et al. — https://www3.nd.edu/~cmc/papers/rodeghero_tse15.pdf ; Abid et al. 2019 — https://par.nsf.gov/servlets/purl/10148763
- McBurney & McMillan — https://www3.nd.edu/~cmc/papers/mcburney_tse15.pdf
- Stapleton et al. 2020 — https://maiziezhoulab.github.io/paper/huang-icpc2020.pdf
- Sun et al. 2025 — https://arxiv.org/abs/2407.07959
- Haldar & Hockenmaier 2024 — https://arxiv.org/abs/2404.08018
- Khatib et al. 2026 — https://arxiv.org/abs/2602.17838
- Wan et al. 2026 — https://conf.researchr.org/details/fse-2026/fse-2026-research-papers/66/Hallucinations-in-LLM-based-Code-Summarization-Unveiling-Detection-and-Mitigation
- ETF — https://arxiv.org/abs/2410.14748
- RepoAgent — https://arxiv.org/abs/2402.16667 ; CodeWiki — https://arxiv.org/abs/2510.24428
- NL Outlines — https://arxiv.org/abs/2408.04820
- GILT — https://arxiv.org/abs/2307.08177 ; Ivie — https://arxiv.org/abs/2403.02491 ; Kruse et al. — https://arxiv.org/abs/2408.00686
- ScholarPhi — https://arxiv.org/abs/2009.14237
- Hofmeister et al. 2017 — https://www.se.cs.uni-saarland.de/publications/docs/HoSeHo17.pdf
- Avidan & Feitelson 2017 — https://www.cs.huji.ac.il/~feit/papers/Names17ICPC.pdf
- Feitelson et al. 2022 — https://arxiv.org/abs/2103.07487 ; replication — https://arxiv.org/abs/2402.10022
- Arnaoudova et al. 2016 — https://doi.org/10.1007/s10664-014-9350-8
- Aghajani et al. 2019 — https://emadpres.github.io/pdfs/icse2019.pdf ; 2020 — https://www.inf.usi.ch/faculty/lanza/PUBS/P/Agha2020a.pdf
- Lethbridge et al. 2003 — https://courses.cs.duke.edu//cps196.1/fall11/classwork/Lethbridge-Singer-Forward-2003.pdf
- Robillard & DeLine 2011 — https://www.cs.mcgill.ca/~martin/papers/ese2011.pdf
- Nam et al. 2024 (doc logs) — https://arxiv.org/abs/2310.10817
- Kersten & Murphy 2006 — https://www.st.cs.uni-saarland.de/edu/softmine2007/Papers/mylar.pdf
- Jakobsen & Hornbæk 2006 — https://www.kasperhornbaek.dk/papers/CHI2006_FisheyeView.pdf
- Stacksplorer / Blaze — https://hci.rwth-aachen.de/stacksplorer
- Small models: https://arxiv.org/abs/2502.03617 ; https://arxiv.org/abs/2508.21290 ; https://www.qodo.ai/blog/qodo-embed-1-code-embedding-code-retrieval

From memory, not verified in this session (no URL retrieved): Sim et al. 1998; Bajracharya & Lopes 2009/2012; Marcus et al. 2004; Poshyvanyk et al. 2007; Hill et al. ICSE 2009 and ASE 2011; Haiduc et al. WCRE 2010; De Lucia et al. 2012/2014; Moreno et al. 2013; Dragan et al. 2006; Lawrie et al. 2006; Robillard et al. ICSME 2017; Oney & Brandt 2012; Horvath et al. 2022/2024; CodeTour; Swimm; Team Tracks; NavTracks; FEAT; Suade; Hipikat; Oda et al. 2015; Yakdan et al. 2016; Binamungu et al. 2018; Evans 2003; Hu et al. ICSE 2022 "Practitioners' Expectations on Automated Code Comment Generation" (page found at https://www.microsoft.com/en-us/research/?p=842068, details not retrieved).
