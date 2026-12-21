---
description: Plan fast, no questions: write the concepts' part of the concept doc out in full, then make the code match it
header: "Plan this quickly, without asking me questions. First rewrite the part of my concept doc that {{^several}}this concept touches{{/several}}{{#several}}these concepts touch{{/several}} into the full structure the change needs, as my notes below say. Then make the code match the doc exactly. Keep the rest working. {{tests}}"
requires: [concept]
writes_doc: true
---
{{concept}}

{{#scope}}
{{scope}}

{{/scope}}
The doc is `.aic/docs/{{doc.name}}.aic`. Give the change the child concepts it needs, `// notes` that carry its rules and limits, `{ field }` shapes, and `@NAME` for the settings it uses (their values under `settings`), written in the doc's own style; leave every unrelated line as it is. If you are not allowed to write the doc, don't work around that: put the doc text you propose in your answer and make the code match it. End by telling me what you changed in the doc.

If {{^several}}this{{/several}}{{#several}}one of them{{/several}} adds, renames or removes something I run (a server, a database step, a worker, setup, the tests), update its command in my start file; else leave start alone. If there is no `start` file yet and it adds something runnable, create one.

{{start_rules}}
