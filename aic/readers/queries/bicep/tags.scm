; Bicep (written for aic): resources, modules and user functions by their symbolic names; function calls
(resource_declaration . (identifier) @name) @definition.class
(module_declaration . (identifier) @name) @definition.module
(user_defined_function name: (identifier) @name) @definition.function
(call_expression function: (identifier) @name) @reference.call
