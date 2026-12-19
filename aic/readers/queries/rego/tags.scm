; Rego (written for aic): rules and functions (a rule's bodies are one unit); a function call or a rule named
; in a body is a call
(rule (rule_head . (var) @name)) @definition.function
(expr_call (fn_name (var) @name .)) @reference.call
(literal (expr (term (ref . (var) @name .)))) @reference.call
