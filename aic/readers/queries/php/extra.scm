; additions to the vendored tags.scm (written for aic): calls and `new` of an unqualified name (the grammar's newer shape)

(function_call_expression function: (name) @name) @reference.call
(object_creation_expression (name) @name) @reference.class
