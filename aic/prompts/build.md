---
description: Build what the concept doc says and the code does not do yet (or the concepts on the selected lines)
header: "Please build {{^several}}this concept of my app where it fits{{/several}}{{#several}}these concepts of my app, one change each, where they fit{{/several}}, following the code around it and my notes below. Keep the rest working. {{tests}}"
requires: [concept]
---
{{concept}}

{{#scope}}
{{scope}}

{{/scope}}
A `@NAME` on a concept is a setting it uses, with its value under `settings` in `.aic/docs/{{doc.name}}.aic` (`$NAME` there: an environment variable).

If {{^several}}this{{/several}}{{#several}}one of them{{/several}} adds, renames or removes something I run (a server, a database step, a worker, setup, the tests), update its command in my start file; else leave start alone. If there is no `start` file yet and it adds something runnable, create one.

{{start_rules}}
