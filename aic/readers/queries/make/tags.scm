; Make (written for aic): a rule is a unit named by its (first) target, a `define` by its name; no calls
; (prerequisites are files as often as rules)
(rule (targets . (word) @name)) @definition.function
(define_directive name: (word) @name) @definition.macro
