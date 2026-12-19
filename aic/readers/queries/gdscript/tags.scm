; GDScript tags, written for aic (no upstream tags.scm in PrestonKnopp/tree-sitter-gdscript at the pack's rev)

(function_definition name: (name) @name) @definition.function
(constructor_definition "_init" @name) @definition.constructor
(class_definition name: (name) @name) @definition.class
(enum_definition name: (name) @name) @definition.enum

(call (identifier) @name) @reference.call
(attribute_call (identifier) @name) @reference.call
(extends_statement (type (identifier) @name)) @reference.class
