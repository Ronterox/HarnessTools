; Scheme (written for aic): (define (f args) ...) and define-syntax; a list's head symbol is a call
((list . (symbol) @_def . (list . (symbol) @name)) (#eq? @_def "define")) @definition.function
((list . (symbol) @_def . (symbol) @name . (list . (symbol) @_lambda))
  (#eq? @_def "define") (#any-of? @_lambda "lambda" "case-lambda")) @definition.function
((list . (symbol) @_def . (symbol) @name) (#any-of? @_def "define-syntax" "define-record-type")) @definition.macro
(list . (symbol) @name) @reference.call
