# 03 - 2D/3D Physics, TileMapLayer, Animation, and Rendering

## 1. CharacterBody2D Movement (Platformer & Top-Down)

### Responsive 2D Platformer Pattern
Include variable jump height, coyote time (0.10s), jump buffer (0.12s), and heavier fall gravity (1.4x) inside `_physics_process(delta)`:

```gdscript
extends CharacterBody2D

@export var max_speed: float = 280.0
@export var accel: float = 2200.0
@export var friction: float = 1900.0
@export var jump_velocity: float = -460.0
@export var rise_gravity: float = 1200.0
@export var fall_gravity: float = 1750.0
@export var coyote_time: float = 0.10
@export var jump_buffer_time: float = 0.12

var _coyote_timer: float = 0.0
var _jump_buffer_timer: float = 0.0

func _physics_process(delta: float) -> void:
	if is_on_floor():
		_coyote_timer = coyote_time
	else:
		_coyote_timer = maxf(0.0, _coyote_timer - delta)
		var g: float = rise_gravity if velocity.y < 0.0 else fall_gravity
		velocity.y += g * delta

	if Input.is_action_just_pressed(&"jump"):
		_jump_buffer_timer = jump_buffer_time
	else:
		_jump_buffer_timer = maxf(0.0, _jump_buffer_timer - delta)

	if _jump_buffer_timer > 0.0 and _coyote_timer > 0.0:
		velocity.y = jump_velocity
		_jump_buffer_timer = 0.0
		_coyote_timer = 0.0

	if Input.is_action_just_released(&"jump") and velocity.y < 0.0:
		velocity.y *= 0.48

	var axis: float = Input.get_axis(&"move_left", &"move_right")
	if not is_zero_approx(axis):
		velocity.x = move_toward(velocity.x, axis * max_speed, accel * delta)
	else:
		velocity.x = move_toward(velocity.x, 0.0, friction * delta)

	move_and_slide()
```

### Top-Down Movement
Always use `Input.get_vector(&"move_left", &"move_right", &"move_up", &"move_down")` (automatically normalizes diagonals and handles stick deadzones) and set `motion_mode = CharacterBody2D.MOTION_MODE_FLOATING`.

## 2. Collision Layers and Masks Discipline

Name every layer in `project.godot` (`[layer_names]`):

- Layer 1: `world` (static walls, floors)
- Layer 2: `player`
- Layer 3: `enemies`
- Layer 4: `player_hitboxes`
- Layer 5: `enemy_hitboxes`
- Layer 6: `pickups_interactables`

Keep Hitbox (`Area2D`/`Area3D`) `monitoring = false`, `monitorable = true` on its attack layer; keep Hurtbox `monitoring = true`, `monitorable = false` masking only incoming attack layers. This cuts collision checks in half and prevents friendly-fire bugs.

## 3. TileMapLayer (Godot 4.3+ Standard)

- Use separate `TileMapLayer` nodes (`BackgroundLayer`, `TerrainLayer`, `DecorLayer`) sharing one `TileSet` resource instead of deprecated `TileMap`.
- Attach physics polygons and custom data layers (e.g., `is_hazard: bool`, `surface_type: String`) directly in the `TileSet`.
- For runtime edits, call `tile_layer.set_cell(coords, source_id, atlas_coords)` and `tile_layer.erase_cell(coords)`.

## 4. 3D Essentials (Lighting, Physics, MultiMesh)

- **Physics**: Prefer Godot Jolt (`physics/3d/physics_engine="Jolt Physics"`) when available in Godot 4.4+ for stable 3D contacts and performance.
- **Lighting & Mood**: Pair a `DirectionalLight3D` (key light with shadow cascades) + `WorldEnvironment` (`ProceduralSkyMaterial`, ACES/AgX tonemapping, subtle `volumetric_fog` or distance fog, and `glow` for emissive accents).
- **Draw-Call Batching**: Use `MultiMeshInstance3D` (or `MultiMeshInstance2D`) for 100+ repeated props, foliage, coins, or projectiles.
- **Raycasting**: For instant hitscan or LOS queries in `_physics_process`, use `get_world_3d().direct_space_state.intersect_ray(PhysicsRayQueryParameters3D.create(from, to, mask))`.

## 5. Animation and Shaders

- Use `AnimationPlayer` with a `RESET` track so properties always return to clean defaults.
- Use `AnimationTree` (`AnimationNodeStateMachine` or `BlendSpace2D`) for complex character locomotion.
- Use `create_tween()` for procedural juice (hit scale, UI pop, color flash, knockback bounce). Kill any active tween before creating a replacement on the same property.
- **Hit-Flash Shader (`canvas_item`)**:
```glsl
shader_type canvas_item;
uniform float flash_amount : hint_range(0.0, 1.0) = 0.0;
uniform vec4 flash_color : source_color = vec4(1.0, 1.0, 1.0, 1.0);

void fragment() {
	vec4 tex = texture(TEXTURE, UV);
	COLOR = vec4(mix(tex.rgb, flash_color.rgb, flash_amount), tex.a);
}
```
