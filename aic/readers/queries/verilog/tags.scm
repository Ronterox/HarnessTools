; Verilog / SystemVerilog (written for aic): modules, interfaces, packages, classes; functions and tasks in them;
; a module instantiation and a function / task call are calls
(module_declaration (module_header (simple_identifier) @name)) @definition.module
(interface_declaration (interface_nonansi_header (interface_identifier (simple_identifier) @name))) @definition.interface
(interface_declaration (interface_ansi_header (interface_identifier (simple_identifier) @name))) @definition.interface
(package_declaration (package_identifier (simple_identifier) @name)) @definition.module
(class_declaration (class_identifier (simple_identifier) @name)) @definition.class
(function_declaration (function_body_declaration (function_identifier (function_identifier (simple_identifier) @name)))) @definition.function
(function_declaration (function_body_declaration (function_identifier (simple_identifier) @name))) @definition.function
(task_declaration (task_body_declaration (task_identifier (task_identifier (simple_identifier) @name)))) @definition.function
(task_declaration (task_body_declaration (task_identifier (simple_identifier) @name))) @definition.function
(module_instantiation . (simple_identifier) @name) @reference.call
(tf_call . (simple_identifier) @name) @reference.call
