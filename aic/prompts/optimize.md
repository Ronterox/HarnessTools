---
description: Look for optimizations in the code of the selected concepts; build those that keep behaviour identical
header: "Please look through the code of {{^several}}this concept{{/several}}{{#several}}these concepts{{/several}} of my app for optimizations, as my notes below say. Build the ones that keep behaviour identical; ask me before any that changes behaviour. Existing tests must keep passing. {{tests}}"
requires: [concept, selection]
---
{{concept}}

{{#scope}}
{{scope}}

{{/scope}}
Look for: speed, repeated queries, needless work, memory. Tell me what you found, and measure it before and after where it can be measured (time it, count the queries). The meaning of my concept doc must not change: what each concept says the app does stays true.
