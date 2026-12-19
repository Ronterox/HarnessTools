; WebAssembly script (.wast) (written for aic): named functions; `call $f`
(module_field_func identifier: (identifier) @name) @definition.function
((instr_plain (op_index) @_op (index (identifier) @name)) (#eq? @_op "call")) @reference.call
