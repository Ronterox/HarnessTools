---
description: Build the concept on the selected line of a concept doc, where it fits in the app
header: "Please build this concept of my app where it fits, following the code around it. Keep everything else working, and add tests. If this adds, renames or removes something I run (a server, a database step, a worker, setup, the tests), update its command in my start file; else leave start alone."
requires: [concept]
---
{{concept}}

If there is no `start` file yet and this adds something runnable, create one.

{{start_rules}}
