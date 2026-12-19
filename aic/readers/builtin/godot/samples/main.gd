extends Node

signal hit(body)

func _ready():
	$Timer.timeout.connect(_on_timer_timeout)
	connect("hit", self, "game_over")


func new_game():
	$HUD.show_message("Get Ready")


func _on_timer_timeout():
	emit_signal("hit", null)


func game_over():
	pass
