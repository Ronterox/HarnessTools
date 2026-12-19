; Objective-C (written for aic): an @interface and its @implementation are one unit, their methods `Class.method`;
; C functions; C calls and message sends
(class_interface . (identifier) @name) @definition.class
(class_implementation . (identifier) @name) @definition.class
(protocol_declaration . (identifier) @name) @definition.interface
(method_declaration (identifier) @name) @definition.method
(method_definition (identifier) @name) @definition.method
(function_definition declarator: (function_declarator declarator: (identifier) @name)) @definition.function
(call_expression function: (identifier) @name) @reference.call
(message_expression method: (identifier) @name) @reference.send
