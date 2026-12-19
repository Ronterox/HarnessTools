; PureScript (written for aic): a function's signature and equations are one unit
(function name: (variable) @name) @definition.function
(signature name: (variable) @name) @definition.function
(exp_apply . (exp_name (variable) @name)) @reference.call
(exp_apply . (exp_name (qualified_variable (variable) @name))) @reference.call
