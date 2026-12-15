extends CharacterBody2D
class_name Player
## Moves a player and updates the HUD when health changes.

@export var speed: float = 200.0
@export_range(0, 100) var health := 100
@onready var sprite: Sprite2D = $Sprite2D
@onready var hud := %Hud

signal died(reason: String)
enum State { IDLE, RUN }
const MAX := 3
var items: Array[Node] = []
var scores: Dictionary[String, int] = {}
var state := State.IDLE

class Counter:
	var count := 0
	func reset() -> void:
		count = 0

class RoundCounter extends Counter:
	func reset() -> void:
		super()
		count = 1

static func make() -> Player:
	return Player.new()

#region Health
func take_damage(amount: int) -> void:
	# Count only positive damage.
	health = maxi(0, health - maxi(0, amount)) # never negative
	match health:
		0:
			died.emit("Out of health")
		1, 2, 3:
			sprite.modulate = Color.RED
		_:
			sprite.modulate = Color.WHITE
	await get_tree().create_timer(0.5).timeout
	if hud is Label:
		(hud as Label).text = str(health)

func wait_for_death() -> void:
	await died
	hide()
#endregion

func examples() -> Array:
	var twice := func(x): return x * 2
	var message := """First line
# still in the string
Last line"""
	return ["# not a comment", &"StringName", ^"Node/Path", r"raw\string",
		message, 0x1F, 0b1010, 1_000_000, 1e-3, twice.call(MAX)]
