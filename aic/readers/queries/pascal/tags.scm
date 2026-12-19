; Pascal (written for aic): procedures, functions, methods (`TFoo.Bar`), classes / records / objects; calls
(defProc header: (declProc name: (identifier) @name)) @definition.function
(defProc header: (declProc name: (genericDot) @name)) @definition.method
(declType name: (identifier) @name (declClass)) @definition.class
(exprCall entity: (identifier) @name) @reference.call
(exprCall entity: (exprDot rhs: (identifier) @name)) @reference.call
(statement (identifier) @name) @reference.call
