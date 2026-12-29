# 02 - Godot 4 Pitfalls and Never-List

Avoid the top bugs AI agents introduce in Godot 4 projects.

## 1. Godot 3.x vs Godot 4.x API Traps

| Broken Godot 3.x Habit | Correct Godot 4.x Equivalent |
| --- | --- |
| `KinematicBody2D` / `KinematicBody` | `CharacterBody2D` / `CharacterBody3D` |
| `Spatial` / `Area` / `RigidBody` | `Node3D` / `Area3D` / `RigidBody3D` |
| `File.new()` / `Directory.new()` | `FileAccess.open(...)` / `DirAccess.open(...)` |
| `move_and_slide(vel, Vector2.UP)` | Set `velocity = vel` then call `move_and_slide()` |
| `yield(timer, "timeout")` | `await timer.timeout` |
| `scene.instance()` | `scene.instantiate()` |
| `connect("died", self, "_on_died")` | `died.connect(_on_died)` |
| `export(int) var hp = 10` | `@export var hp: int = 10` |
| `onready var anim = $Anim` | `@onready var anim: AnimationPlayer = $Anim` |
| `rand_range(a, b)` | `randf_range(a, b)` or `randi_range(a, b)` |
| `TileMap` (deprecated in 4.3+) | `TileMapLayer` (one layer node per logical plane) |
| `OS.window_size` | `DisplayServer.window_get_size()` or `get_viewport_rect().size` |
| `Tween` node | `create_tween()` (SceneTreeTween) |

## 2. The Exit-Code-0 Headless Trap

Godot CLI (`godot --headless --quit --path .`) frequently exits with **status code `0`** even when a script fails at runtime or throws `SCRIPT ERROR:` / `USER ERROR:` / `ERROR:`.

- Never assume exit code `0` means a clean run.
- Always parse both `stdout` and `stderr` for `SCRIPT ERROR:`, `Parse Error:`, `USER ERROR:`, `ERROR:`, and `Failed loading resource:` (automated in `scripts/godot_verify.py`).

## 3. Physics Flushing and `call_deferred`

Changing physics state (`collision_shape.disabled = true`, `area.monitoring = false`, `add_child()` of a physics body) inside an `area_entered` or `body_entered` signal callback throws a Godot physics flushing error.

Always defer physics mutations triggered by collision callbacks:

```gdscript
func _on_hurtbox_area_entered(hitbox: Area2D) -> void:
	hitbox.set_deferred("monitoring", false)
	call_deferred("_spawn_loot_drop")
```

## 4. Shared Resource Mutation Trap

Two enemies sharing `res://resources/goblin_stats.tres` point to the **same object in memory**. Subtracting `stats.hp` directly kills every goblin on screen simultaneously.

- Keep immutable base data in `.tres` (`max_hp`, `move_speed`).
- Keep mutable runtime state (`current_hp`, `cooldown_left`) on the node or on a `.duplicate(true)` / `.duplicate_deep()` copy.

## 5. `await` on Freed Nodes

If a node is freed (`queue_free()`) while suspended at `await get_tree().create_timer(0.5).timeout`, resuming can access invalid properties.

Always guard post-`await` code when destruction is possible:

```gdscript
await get_tree().create_timer(0.4).timeout
if not is_instance_valid(self) or not is_inside_tree():
	return
```

## 6. `res://` Paths and `.uid` Sidecar Hygiene `[4.4+]`

- `[4.4+]` Godot 4.4+ stores `.uid` sidecar files beside scripts and resources (`player.gd.uid`). Whenever you move, rename, or delete a file via shell/filesystem tools, move or delete its `.uid` file alongside it. On 4.3 there is no sidecar to move, so `scripts/godot_version_scan.py` fails on one: it is a 4.4 artifact.
- `[4.4+]` Never invent fake `uid://` strings when authoring `.tscn` or `.tres` files manually; omit `uid="..."` on hand-authored `ext_resource` lines so Godot assigns valid UIDs cleanly on import, and verify exact `path="res://..."` paths.
- Run `python3 scripts/godot_verify.py . --strict` immediately after any file move or scene edit.

## 7. Performance Traps

- **No `load()` in `_process` / `_physics_process`**: Cache `PackedScene` and `Resource` with `const` `preload()` or `@onready`.
- **No `get_nodes_in_group()` per-bullet per-frame**: Cache targets or use `Area2D/3D` overlap queries.
- **GPUParticles2D/3D First-Frame Stutter**: Pre-warm particle shaders on scene boot so the first explosion never hitches.
- **Unbounded Nodes**: Cap active projectiles/particles or pool them; always attach `VisibleOnScreenNotifier2D` or a lifetime timer to projectiles.
