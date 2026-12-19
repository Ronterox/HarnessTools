; Fortran (written for aic): modules, programs, functions and subroutines (a module's are `mod.f`); calls
(module (module_statement (name) @name)) @definition.module
(program (program_statement (name) @name)) @definition.function
(function (function_statement name: (_) @name)) @definition.function
(subroutine (subroutine_statement name: (_) @name)) @definition.function
(subroutine_call subroutine: (identifier) @name) @reference.call
(call_expression . (identifier) @name) @reference.call
