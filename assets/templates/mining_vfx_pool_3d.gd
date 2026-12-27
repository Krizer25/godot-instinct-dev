class_name MiningVfxPool3D
extends Node3D
## Zero-allocation impact VFX for pickaxe hits and vein shatters.
## - Rock chips: ONE MultiMeshInstance3D (chip_capacity instances, ring buffer). Ballistic motion and
##   the shrink-to-zero at end of life are integrated in _process from pre-sized packed arrays.
## - Dust puffs and spark bursts: fixed pools of one-shot GPUParticles3D, re-triggered with restart().
## - Orientation: every burst is aligned to the surface normal (basis built from the normal).
## - Rate cap: at most max_active_per_second burst requests per second; extra requests are dropped.
##
## Wiring: add one instance under the mining scene root. The node sets itself top_level, so every
## position passed in is a world coordinate. Call spawn_impact() from each peer's presentation of a
## confirmed pickaxe hit (remote peers trigger it from the host's c_* hit broadcast). This is
## presentation only: never gate gameplay on this node. Call clear_all() from the reset_run hook.
## Optional: dust_material (for example a ShaderMaterial using dust_motes_volumetric.gdshader).
## When unset, a built-in billboard material is created in _ready.
## Expects: nothing from other systems. All child nodes and materials are built once in _ready.
## Public: spawn_impact(world_pos, normal, strength), spawn_vein_shatter(world_pos, normal, size_m), clear_all().

const SPARK_COLOR: Color = Color(1.0, 0.74, 0.38)
const SECOND_WINDOW_S: float = 1.0
const CHIP_SHRINK_FRACTION: float = 0.35
const CHIP_BOUNDS_M: float = 200.0

@export_group("Rock Chips")
@export var chip_capacity: int = 96
@export var chip_lifetime: float = 0.9
@export var chip_gravity: float = -9.8
@export var chip_size_m: float = 0.07
@export var rock_color: Color = Color(0.46, 0.42, 0.37)

@export_group("Particle Pools")
@export var dust_pool_size: int = 6
@export var spark_pool_size: int = 6
@export var dust_material: Material

@export_group("Rate Cap")
@export var max_active_per_second: int = 40

var _multimesh: MultiMesh
var _chip_capacity_active: int = 0
var _chip_pos: PackedVector3Array = PackedVector3Array()
var _chip_vel: PackedVector3Array = PackedVector3Array()
var _chip_spin: PackedFloat32Array = PackedFloat32Array()
var _chip_life: PackedFloat32Array = PackedFloat32Array()
var _chip_cursor: int = 0
var _hidden_transform: Transform3D = Transform3D()
var _rng: RandomNumberGenerator = RandomNumberGenerator.new()

var _dust_nodes: Array[GPUParticles3D] = []
var _spark_nodes: Array[GPUParticles3D] = []
var _dust_cursor: int = 0
var _spark_cursor: int = 0
var _dust_quad: QuadMesh
var _spark_quad: QuadMesh
var _dust_process: ParticleProcessMaterial
var _spark_process: ParticleProcessMaterial

var _spawns_this_window: int = 0
var _window_elapsed_s: float = 0.0


func _ready() -> void:
	top_level = true
	_rng.randomize()
	_hidden_transform = Transform3D(Basis.from_scale(Vector3.ZERO), Vector3.ZERO)
	_build_chips()
	_build_particle_pools()


func _process(delta: float) -> void:
	_window_elapsed_s += delta
	if _window_elapsed_s >= SECOND_WINDOW_S:
		_window_elapsed_s = 0.0
		_spawns_this_window = 0
	_integrate_chips(delta)


func spawn_impact(world_pos: Vector3, normal: Vector3, strength: float) -> void:
	if _multimesh == null:
		return
	if _spawns_this_window >= max_active_per_second:
		return
	_spawns_this_window += 1
	_emit_burst(world_pos, normal, clampf(strength, 0.0, 1.0), 1.0)


func spawn_vein_shatter(world_pos: Vector3, normal: Vector3, size_m: float) -> void:
	if _multimesh == null:
		return
	if _spawns_this_window >= max_active_per_second:
		return
	_spawns_this_window += 1
	var size_t: float = clampf(size_m / 1.5, 0.5, 3.0)
	_emit_burst(world_pos, normal, 1.0, size_t)


func clear_all() -> void:
	_chip_life.fill(0.0)
	_spawns_this_window = 0
	_window_elapsed_s = 0.0
	if _multimesh != null:
		for i in range(_chip_capacity_active):
			_multimesh.set_instance_transform(i, _hidden_transform)
	for node in _dust_nodes:
		node.restart()
		node.emitting = false
	for node in _spark_nodes:
		node.restart()
		node.emitting = false


func _build_chips() -> void:
	var box: BoxMesh = BoxMesh.new()
	box.size = Vector3.ONE * chip_size_m
	var chip_mat: StandardMaterial3D = StandardMaterial3D.new()
	chip_mat.vertex_color_use_as_albedo = true
	chip_mat.roughness = 0.92
	box.material = chip_mat

	_chip_capacity_active = maxi(chip_capacity, 1)
	_multimesh = MultiMesh.new()
	_multimesh.transform_format = MultiMesh.TRANSFORM_3D
	_multimesh.use_colors = true
	_multimesh.instance_count = _chip_capacity_active
	_multimesh.mesh = box
	_multimesh.custom_aabb = AABB(Vector3.ONE * -CHIP_BOUNDS_M, Vector3.ONE * CHIP_BOUNDS_M * 2.0)

	var chip_node: MultiMeshInstance3D = MultiMeshInstance3D.new()
	chip_node.name = "Chips"
	chip_node.multimesh = _multimesh
	add_child(chip_node)

	_chip_pos.resize(_chip_capacity_active)
	_chip_vel.resize(_chip_capacity_active)
	_chip_spin.resize(_chip_capacity_active)
	_chip_life.resize(_chip_capacity_active)
	_chip_life.fill(0.0)
	for i in range(_chip_capacity_active):
		_multimesh.set_instance_transform(i, _hidden_transform)
		_multimesh.set_instance_color(i, rock_color)


func _build_particle_pools() -> void:
	_dust_process = _make_process_material(55.0, 0.4, 1.4, -1.2, 0.6, 1.4)
	_spark_process = _make_process_material(70.0, 2.0, 4.6, -9.8, 0.25, 0.5)

	_dust_quad = QuadMesh.new()
	_dust_quad.size = Vector2(0.5, 0.5)
	if dust_material != null:
		_dust_quad.material = dust_material
	else:
		_dust_quad.material = _make_dust_fallback_material()

	_spark_quad = QuadMesh.new()
	_spark_quad.size = Vector2(0.05, 0.05)
	_spark_quad.material = _make_spark_material()

	for _i in range(maxi(dust_pool_size, 0)):
		_dust_nodes.append(_make_particles(_dust_process, _dust_quad, 16, 0.9))
	for _i in range(maxi(spark_pool_size, 0)):
		_spark_nodes.append(_make_particles(_spark_process, _spark_quad, 14, 0.45))


func _make_process_material(spread_deg: float, speed_min: float, speed_max: float, gravity_y: float, scale_min: float, scale_max: float) -> ParticleProcessMaterial:
	var pm: ParticleProcessMaterial = ParticleProcessMaterial.new()
	pm.direction = Vector3.UP
	pm.spread = spread_deg
	pm.initial_velocity_min = speed_min
	pm.initial_velocity_max = speed_max
	pm.gravity = Vector3(0.0, gravity_y, 0.0)
	pm.scale_min = scale_min
	pm.scale_max = scale_max
	pm.damping_min = 0.8
	pm.damping_max = 1.6
	return pm


func _make_particles(process_mat: ParticleProcessMaterial, quad: QuadMesh, amount: int, lifetime: float) -> GPUParticles3D:
	var gp: GPUParticles3D = GPUParticles3D.new()
	gp.one_shot = true
	gp.explosiveness = 1.0
	gp.amount = amount
	gp.lifetime = lifetime
	gp.local_coords = false
	gp.process_material = process_mat
	gp.draw_pass_1 = quad
	gp.visibility_aabb = AABB(Vector3(-4.0, -4.0, -4.0), Vector3(8.0, 8.0, 8.0))
	gp.emitting = false
	add_child(gp)
	return gp


func _make_dust_fallback_material() -> StandardMaterial3D:
	var m: StandardMaterial3D = StandardMaterial3D.new()
	m.billboard_mode = BaseMaterial3D.BILLBOARD_PARTICLES
	m.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	m.depth_draw_mode = BaseMaterial3D.DEPTH_DRAW_DISABLED
	m.cull_mode = BaseMaterial3D.CULL_DISABLED
	m.albedo_color = Color(0.62, 0.58, 0.52, 0.55)
	m.roughness = 1.0
	return m


func _make_spark_material() -> StandardMaterial3D:
	var m: StandardMaterial3D = StandardMaterial3D.new()
	m.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	m.billboard_mode = BaseMaterial3D.BILLBOARD_PARTICLES
	m.albedo_color = SPARK_COLOR
	m.emission_enabled = true
	m.emission = SPARK_COLOR
	m.emission_energy_multiplier = 2.4
	return m


func _emit_burst(world_pos: Vector3, normal: Vector3, strength: float, scale_t: float) -> void:
	if _chip_capacity_active <= 0:
		return
	var frame: Basis = _basis_from_normal(normal)
	var n: Vector3 = frame.y

	var chips: int = clampi(roundi(lerpf(3.0, 10.0, strength) * scale_t), 1, _chip_capacity_active)
	for _c in range(chips):
		var lift: float = _rng.randf_range(0.6, 1.0)
		var sideways: Vector3 = frame.x * _rng.randf_range(-0.7, 0.7) + frame.z * _rng.randf_range(-0.7, 0.7)
		var speed: float = lerpf(1.6, 4.2, strength) * _rng.randf_range(0.7, 1.2) * sqrt(scale_t)
		var jitter: float = _rng.randf_range(0.8, 1.15)
		_spawn_chip(world_pos + n * 0.03, (n * lift + sideways) * speed, jitter)

	if not _dust_nodes.is_empty():
		var dust_ratio: float = clampf(lerpf(0.5, 1.0, strength) * scale_t, 0.1, 1.0)
		_dust_cursor = _fire(_dust_nodes, _dust_cursor, frame, world_pos, dust_ratio)
	if not _spark_nodes.is_empty():
		var spark_ratio: float = clampf(lerpf(0.4, 1.0, strength) * scale_t, 0.1, 1.0)
		_spark_cursor = _fire(_spark_nodes, _spark_cursor, frame, world_pos, spark_ratio)


func _fire(pool: Array[GPUParticles3D], cursor: int, frame: Basis, pos: Vector3, ratio: float) -> int:
	var node: GPUParticles3D = pool[cursor]
	node.global_transform = Transform3D(frame, pos)
	node.amount_ratio = ratio
	node.restart()
	node.emitting = true
	return (cursor + 1) % pool.size()


func _spawn_chip(pos: Vector3, vel: Vector3, jitter: float) -> void:
	var idx: int = _chip_cursor
	_chip_cursor = (idx + 1) % _chip_capacity_active
	_chip_pos[idx] = pos
	_chip_vel[idx] = vel
	_chip_spin[idx] = _rng.randf_range(-9.0, 9.0)
	_chip_life[idx] = maxf(chip_lifetime, 0.05)
	_multimesh.set_instance_color(idx, Color(
		minf(rock_color.r * jitter, 1.0),
		minf(rock_color.g * jitter, 1.0),
		minf(rock_color.b * jitter, 1.0),
		1.0))
	_multimesh.set_instance_transform(idx, Transform3D(Basis.IDENTITY, pos))


func _integrate_chips(delta: float) -> void:
	if _multimesh == null:
		return
	var life_total: float = maxf(chip_lifetime, 0.05)
	var shrink_window: float = life_total * CHIP_SHRINK_FRACTION
	for i in range(_chip_capacity_active):
		var life: float = _chip_life[i]
		if life <= 0.0:
			continue
		life -= delta
		if life <= 0.0:
			_chip_life[i] = 0.0
			_multimesh.set_instance_transform(i, _hidden_transform)
			continue
		_chip_life[i] = life

		var vel: Vector3 = _chip_vel[i]
		vel.y += chip_gravity * delta
		_chip_vel[i] = vel
		var pos: Vector3 = _chip_pos[i] + vel * delta
		_chip_pos[i] = pos

		var age: float = life_total - life
		var scale_now: float = clampf(life / shrink_window, 0.0, 1.0)
		var spin: Basis = Basis.IDENTITY.rotated(Vector3.UP, _chip_spin[i] * age)
		_multimesh.set_instance_transform(i, Transform3D(spin.scaled(Vector3.ONE * scale_now), pos))


func _basis_from_normal(normal: Vector3) -> Basis:
	var n: Vector3 = Vector3.UP
	if normal.length_squared() > 0.0001:
		n = normal.normalized()
	var t: Vector3 = Vector3.UP.cross(n)
	if t.length_squared() < 0.0001:
		t = Vector3.RIGHT.cross(n)
	t = t.normalized()
	# Columns must stay right-handed: det(t, n, n.cross(t)) is -1, which culls every chip face.
	var b: Vector3 = t.cross(n)
	return Basis(t, n, b)
