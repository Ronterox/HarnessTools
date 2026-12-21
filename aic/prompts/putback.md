---
description: Ask the worker to put one reviewed change back, with your reason (`aic review back` renders it)
header: "Please put back one change of a recent turn, for the reason below: only the edits my notes below list, nothing else."
requires: [change]
input: Reason
---
Why I want it put back: {{input}}

{{change}}

Put back only this: make that code what it was before these edits. Keep everything else as it is, including my own edits and later changes to the same files. If something else depends on it, don't break it: leave that part and tell me what depends on it.
