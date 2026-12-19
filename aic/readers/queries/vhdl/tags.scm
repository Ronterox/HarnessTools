; VHDL (written for aic): entities, architectures, packages; functions and procedures in them; a name applied
; to arguments (`inv(a)`: a call or an index) and a component / entity instantiation are calls
(entity_declaration name: (identifier) @name) @definition.module
(architecture_body name: (identifier) @name) @definition.module
(package_declaration name: (identifier) @name) @definition.module
(package_body package: (simple_name) @name) @definition.module
(function_body designator: (identifier) @name) @definition.function
(procedure_body designator: (identifier) @name) @definition.function
(ambiguous_name prefix: (simple_name) @name) @reference.call
(component_instantiation_statement (_ (simple_name) @name .)) @reference.call
