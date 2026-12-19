; Elm (written for aic): a value's annotation and declaration are one unit; type aliases and custom types
(value_declaration (function_declaration_left . (lower_case_identifier) @name)) @definition.function
(type_annotation name: (lower_case_identifier) @name) @definition.function
(type_declaration name: (upper_case_identifier) @name) @definition.class
(type_alias_declaration name: (upper_case_identifier) @name) @definition.class
(function_call_expr target: (value_expr name: (value_qid (lower_case_identifier) @name .))) @reference.call
