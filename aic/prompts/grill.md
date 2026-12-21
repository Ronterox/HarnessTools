---
description: Ask me about details and edge cases first, then plan and build like `plan`
header: "Before you change anything, ask me about the implementation details and edge cases of {{^several}}this concept{{/several}}{{#several}}these concepts{{/several}}, a few questions at a time, until nothing important is open. Change no code and no doc before I answer. Then plan and build as my notes below say. {{tests}}"
requires: [concept]
writes_doc: true
---
{{concept}}

{{#scope}}
{{scope}}

{{/scope}}
Once I have answered: rewrite the part of my concept doc (`.aic/docs/{{doc.name}}.aic`) that this touches into the full structure the change needs: the child concepts it needs, `// notes` that carry its rules and limits, `{ field }` shapes, and `@NAME` for the settings it uses (their values under `settings`), written in the doc's own style; leave every unrelated line as it is. Then make the code match the doc exactly, keeping the rest working. If you are not allowed to write the doc, don't work around that: put the doc text you propose in your answer and make the code match it. End by telling me what you changed in the doc.

If {{^several}}this{{/several}}{{#several}}one of them{{/several}} adds, renames or removes something I run (a server, a database step, a worker, setup, the tests), update its command in my start file; else leave start alone. If there is no `start` file yet and it adds something runnable, create one.

{{start_rules}}
