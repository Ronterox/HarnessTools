; Clojure (written for aic): defn / defn- / defmacro / defmulti / deftest; a list's head symbol is a call
((list_lit . value: (sym_lit name: (sym_name) @_def) . value: (sym_lit name: (sym_name) @name))
  (#any-of? @_def "defn" "defn-" "defmacro" "defmulti" "deftest")) @definition.function
(list_lit . value: (sym_lit name: (sym_name) @name)) @reference.call
