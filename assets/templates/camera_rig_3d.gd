class_name CameraRig3D
extends Node3D
## 3D camera rig with SpringArm3D wall-clip protection and trauma-based shake.

@export var max_shake_deg: float = 1.6
@export var max_shake_offset: float = 0.04
@export var trauma_decay: float = 2.8

@onready var spring_arm: SpringArm3D = %SpringArm3D
@onready var camera: Camera3D = %Camera3D

var _trauma: float = 0.0
var _rng: RandomNumberGenerator = RandomNumberGenerator.new()


func _ready() -> void:
	_rng.randomize()
	if spring_arm != null:
		# Mask strictly to world geometry (Layer 1) so walls/stairs pull the camera in cleanly.
		spring_arm.collision_mask = 1


func _process(delta: float) -> void:
	if _trauma <= 0.0:
		camera.h_offset = 0.0
		camera.v_offset = 0.0
		camera.rotation_degrees.z = 0.0
		return

	var shake: float = _trauma * _trauma
	camera.h_offset = _rng.randf_range(-1.0, 1.0) * max_shake_offset * shake
	camera.v_offset = _rng.randf_range(-1.0, 1.0) * max_shake_offset * shake
	camera.rotation_degrees.z = _rng.randf_range(-1.0, 1.0) * max_shake_deg * shake
	_trauma = maxf(0.0, _trauma - trauma_decay * delta)


func add_trauma(amount: float) -> void:
	_trauma = clampf(_trauma + amount, 0.0, 1.0)
