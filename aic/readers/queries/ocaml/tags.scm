; OCaml (written for aic): top-level lets (functions and values), modules; applications are calls
(let_binding pattern: (value_name) @name) @definition.function
(module_binding (module_name) @name) @definition.module
(class_binding name: (class_name) @name) @definition.class
(method_definition name: (method_name) @name) @definition.method
(application_expression function: (value_path (value_name) @name)) @reference.call
