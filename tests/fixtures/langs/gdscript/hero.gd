extends CharacterBody2D
class_name Hero

## Emitted when health reaches zero.
signal defeated(cause)
signal healed

const SPEED := 220.0
const Projectile = preload("res://combat/projectile.gd")

enum Stance { IDLE, RUN, GUARD }

@export var health: int = 5
var _stance := Stance.IDLE


func _init() -> void:
	name = "hero"


## Moves the hero one physics step.
func _physics_process(delta: float) -> void:
	velocity.x = SPEED * delta
	move_and_slide()


@rpc("any_peer")
func sync_health(value: int) -> void:
	health = value


static func spawn() -> Hero:
	return load("res://actors/hero.tscn").instantiate()


class Shield extends RefCounted:
	const MAX_CHARGE = 3
	var charge = 0

	func absorb(amount: int) -> int:
		return max(amount - charge, 0)

	class Shard:
		func glint():
			pass
