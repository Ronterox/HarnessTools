; Ada (written for aic): subprograms (a nested one stays in its body), packages; calls
(subprogram_body (procedure_specification name: (_) @name)) @definition.function
(subprogram_body (function_specification name: (_) @name)) @definition.function
(package_body name: (_) @name) @definition.module
(package_declaration name: (_) @name) @definition.module
(procedure_call_statement name: (identifier) @name) @reference.call
(procedure_call_statement name: (selected_component selector_name: (identifier) @name)) @reference.call
(function_call name: (identifier) @name) @reference.call
(function_call name: (selected_component selector_name: (identifier) @name)) @reference.call
