; SQL (written for aic): functions, tables, views, triggers by their names; function calls
(create_function (object_reference name: (identifier) @name)) @definition.function
(create_table (object_reference name: (identifier) @name)) @definition.class
(create_view (object_reference name: (identifier) @name)) @definition.class
(create_trigger (object_reference name: (identifier) @name)) @definition.function
(invocation (object_reference name: (identifier) @name)) @reference.call
