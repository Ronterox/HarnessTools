; Nix (written for aic): a binding whose value is a function; applications of a name are calls
(binding attrpath: (attrpath . (identifier) @name .) expression: (function_expression)) @definition.function
(apply_expression function: (variable_expression name: (identifier) @name)) @reference.call
(apply_expression function: (select_expression attrpath: (attrpath (identifier) @name .))) @reference.call
