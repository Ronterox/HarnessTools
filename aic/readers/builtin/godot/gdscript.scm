; Godot signals in GDScript (reader extension godot; the capture vocabulary: aic/readers/README.md).

; `signal start_game`, `signal hit(body)`
(signal_statement name: (name) @fact.signal)

; Godot 4: `$StartButton.pressed.connect(_on_start)`, `timer.timeout.connect(self._on_timeout)`
(attribute
  (identifier) @fact.signal
  .
  (attribute_call
    (identifier) @_connect (#eq? @_connect "connect")
    arguments: (arguments . [(identifier) @fact.signal @ref
                             (attribute (identifier) @_self (#eq? @_self "self") . (identifier) @fact.signal @ref)])))

; Godot 3 / Object.connect: `connect("pressed", self, "_on_pressed")`, `connect("pressed", _on_pressed)`
(call
  (identifier) @_connect (#eq? @_connect "connect")
  arguments: (arguments . (string) @fact.signal . (_) . (string) @fact.signal @ref))
(call
  (identifier) @_connect (#eq? @_connect "connect")
  arguments: (arguments . (string) @fact.signal . (identifier) @fact.signal @ref .))

; emitting one: `start_game.emit()`, `emit_signal("hit")` (reader.py links them to the handlers scenes connect)
(attribute
  (identifier) @fact.emits
  .
  (attribute_call (identifier) @_emit (#eq? @_emit "emit")))
(call
  (identifier) @_emit (#eq? @_emit "emit_signal")
  arguments: (arguments . (string) @fact.emits))
