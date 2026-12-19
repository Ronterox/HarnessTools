; Flask in Python (reader extension flask; the capture vocabulary: aic/readers/README.md). What a query can
; say alone; reader.py does the rest (routes, blueprints, endpoints, hooks, codes, session/g/config).

; `abort(404)`, `flask.abort(403)`: the unit aborts with that status (its error handler handles it)
(call
  function: [(identifier) @_f (attribute attribute: (identifier) @_f)]
  arguments: (argument_list . (integer) @error.abort)
  (#eq? @_f "abort")
  (#match? @error.abort "^[1-5][0-9][0-9]$"))

; `render_template("notes/index.html", ...)`: the template it renders
(call
  function: [(identifier) @_f (attribute attribute: (identifier) @_f)]
  arguments: (argument_list . (string) @link.template)
  (#eq? @_f "render_template"))
