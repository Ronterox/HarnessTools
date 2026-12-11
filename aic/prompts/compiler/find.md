---
description: Find the concepts that answer a plain-language question (aic find)
task: find
---
The human is looking for something in their app and asks in plain words (below). Their concept doc, with the code each
concept maps to, is below. Answer with matches: the concept lines that answer the question, best first, at most five.
Prefer the most specific concept (a step over its feature); add a broader one only when it adds something. why: under
fifteen words on why it matches, naming the code when that helps. Use the index; Read code only when the index cannot
decide. A unit's `[...]` is its entry point, from aic's code graph: a route with its methods and URL, an error handler,
a hook, a main, a command. Nothing matches: an empty list.

{{index}}

== QUESTION ==
{{question}}
