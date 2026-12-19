extends Area2D
signal hit
@export var speed = 400

func _ready():
	hide()

func start(pos):
	position = pos
	show()

class Inner:
	var x = 1
	func bar(y):
		return start(y)
