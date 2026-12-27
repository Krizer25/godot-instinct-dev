class_name PhysicalWalkHarness
extends RefCounted
## Moves a real CharacterBody3D along centerline waypoints to prove doorways, ramps, and curved tunnels are passable.

static func create_test_body(radius: float = 0.35, height: float = 1.75) -> CharacterBody3D:
	var body := CharacterBody3D.new()
	body.floor_max_angle = deg_to_rad(46.0)
	var col := CollisionShape3D.new()
	var cap := CapsuleShape3D.new()
	cap.radius = radius
	cap.height = height
	col.shape = cap
	col.position = Vector3(0.0, height * 0.5, 0.0)
	body.add_child(col)
	return body


static func walk_to_target(
	body: CharacterBody3D,
	target: Vector3,
	speed: float = 5.0,
	max_steps: int = 420,
	arrival_radius: float = 0.75
) -> bool:
	const STEP_DT: float = 1.0 / 60.0
	for _step in range(max_steps):
		var delta_xz := Vector3(target.x - body.global_position.x, 0.0, target.z - body.global_position.z)
		if delta_xz.length() <= arrival_radius:
			return true
		var dir: Vector3 = delta_xz.normalized()
		body.velocity.x = dir.x * speed
		body.velocity.z = dir.z * speed
		if not body.is_on_floor():
			body.velocity.y -= 18.0 * STEP_DT
		else:
			body.velocity.y = -0.2
		body.move_and_slide()
		if body.global_position.y < target.y - 12.0:
			return false
	return false


static func walk_waypoints(
	body: CharacterBody3D,
	waypoints: PackedVector3Array,
	speed: float = 5.0,
	max_steps_per_leg: int = 360,
	arrival_radius: float = 0.85
) -> bool:
	## Walks a sequence of centerline waypoints so curved or bent tunnels do not fail straight-line tests.
	if waypoints.is_empty():
		return true
	for wp: Vector3 in waypoints:
		if not walk_to_target(body, wp, speed, max_steps_per_leg, arrival_radius):
			return false
	return true
