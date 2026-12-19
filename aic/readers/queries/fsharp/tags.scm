; F# (written for aic): let functions and values, types and their members, nested modules; applications
(function_or_value_defn (function_declaration_left . (identifier) @name)) @definition.function
(function_or_value_defn (value_declaration_left (identifier_pattern (long_identifier_or_op (identifier) @name)))) @definition.function
(type_definition (_ (type_name type_name: (identifier) @name))) @definition.class
(member_defn (method_or_prop_defn name: (property_or_ident method: (identifier) @name))) @definition.method
(member_defn (method_or_prop_defn name: (property_or_ident . (identifier) @name .))) @definition.method
(module_defn (identifier) @name) @definition.module
(application_expression . (long_identifier_or_op (identifier) @name)) @reference.call
(application_expression . (long_identifier_or_op (long_identifier (identifier) @name .))) @reference.call
