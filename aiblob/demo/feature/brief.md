# Recover an accidental clear

This is a local to-do list. Add two items, click one to mark it done, switch between the list filters, and try clearing completed items. You can run the app with `PORT=3187 node server.js` and visit http://localhost:3187. Use any free port.

**Build one level of undo for a bulk clear.** After a clear that removed items, show an **Undo clear (N)** action with the number removed, even under a filter. Using it should restore the same items with their original IDs, completion states and order, preserve other items, and dismiss the offer. Switching filters keeps the offer. Other edits made through this page dismiss its offer. Reloading the page may dismiss it.

Other clients can request the same operation with `POST /api/undo-clear`. Return 204 on success or 409 when nothing can be restored. Another client's additions must survive. The most recent nonempty clear replaces the previous opportunity. A clear that removes nothing preserves the existing one. Restarting the service expires an unused opportunity. Restored items survive restart, old saves still load, and IDs continue moving forward.

Two examples fix the scope of Undo:

- Clear A. Another client adds C. Undo restores A, and C is still there.
- Clear A. Later clear B. Undo restores B. A second Undo returns 409, and A stays cleared.

Before editing, inspect the project and record your design in `../design.md`. Name the existing boundaries involved, where each piece of state should live, one plausible alternative, and a concrete sequence that would distinguish the two. Then run `../trial plan` to save that prediction. Implement the feature in this directory with your usual tools. You can add files and update tests, including their fixtures. Run `../trial check` to exercise the behavior. Run `../trial finish` to record the final result and your reflection, even if the feature is incomplete.

The study records elapsed wall time between checkpoints, commands run through the trial, and your plan and patch. It does not observe keystrokes in your editor. Record interruptions and any help you used in your reflection.
