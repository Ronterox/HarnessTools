; R (written for aic): `name <- function(...)` (and `=`, `<<-`); calls by name
(binary_operator lhs: (identifier) @name rhs: (function_definition)) @definition.function
(binary_operator lhs: (string) @name rhs: (function_definition)) @definition.function
(call function: (identifier) @name) @reference.call
(call function: (namespace_operator rhs: (identifier) @name)) @reference.call
