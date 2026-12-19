; Puppet (written for aic): classes, defined types, functions, node definitions; function calls and includes
(class_definition . (identifier) @name) @definition.class
(class_definition . (class_identifier) @name) @definition.class
(defined_resource_type . (class_identifier) @name) @definition.class
(defined_resource_type . (identifier) @name) @definition.class
(function_declaration . (identifier) @name) @definition.function
(function_declaration . (class_identifier) @name) @definition.function
(function_call . (identifier) @name) @reference.call
