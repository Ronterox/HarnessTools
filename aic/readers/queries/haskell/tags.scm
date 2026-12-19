; Haskell (written for aic): a function's signature and equations are one unit; data / newtype / class
(function name: (variable) @name) @definition.function
(bind name: (variable) @name) @definition.function
(signature name: (variable) @name) @definition.function
(data_type name: (name) @name) @definition.class
(newtype name: (name) @name) @definition.class
(class name: (name) @name) @definition.interface
(apply function: (variable) @name) @reference.call
(apply function: (qualified (variable) @name)) @reference.call
