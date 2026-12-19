; CMake (written for aic): function() / macro() by their first argument; every command is a call
(function_def (function_command (argument_list . (argument (unquoted_argument) @name)))) @definition.function
(macro_def (macro_command (argument_list . (argument (unquoted_argument) @name)))) @definition.macro
(normal_command (identifier) @name) @reference.call
