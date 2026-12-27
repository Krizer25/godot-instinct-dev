# Non-Hero Scenarios: godot-instinct-dev

Concrete, copy-pastable implementations for secondary production scenarios intentionally kept out of `SKILL.md`.

## 1. Atomic Versioned Save & Migration (`FileAccess` + `DirAccess`)

```gdscript
class_name SaveIO
extends RefCounted

const SAVE_PATH := "user://save_slot_1.json"
const TMP_PATH := "user://save_slot_1.tmp"
const CURRENT_SCHEMA := 2

static func save_game(payload: Dictionary) -> Error:
	var data := payload.duplicate(true)
	data["schema_version"] = CURRENT_SCHEMA
	var file := FileAccess.open(TMP_PATH, FileAccess.WRITE)
	if file == null:
		return FileAccess.get_open_error()
	file.store_string(JSON.stringify(data))
	file.flush()
	file.close()
	return DirAccess.rename_absolute(
		ProjectSettings.globalize_path(TMP_PATH),
		ProjectSettings.globalize_path(SAVE_PATH)
	)

static func load_game() -> Dictionary:
	if not FileAccess.file_exists(SAVE_PATH):
		return {"schema_version": CURRENT_SCHEMA, "high_score": 0, "unlocks": []}
	var raw := FileAccess.get_file_as_string(SAVE_PATH)
	var parsed: Variant = JSON.parse_string(raw)
	if typeof(parsed) != TYPE_DICTIONARY:
		return {"schema_version": CURRENT_SCHEMA, "high_score": 0, "unlocks": []}
	var data := parsed as Dictionary
	if int(data.get("schema_version", 1)) < 2:
		data["unlocks"] = data.get("unlocks", [])
		data["schema_version"] = 2
	return data
```

## 2. Host-Authoritative ENet RPC Validation

```gdscript
extends Node

@rpc("any_peer", "call_local", "reliable")
func request_fire_weapon(aim_dir: Vector2) -> void:
	if not multiplayer.is_server():
		return
	var sender_id: int = multiplayer.get_remote_sender_id()
	if sender_id == 0:
		sender_id = multiplayer.get_unique_id()
	var dir: Vector2 = aim_dir.normalized()
	if dir.is_zero_approx():
		return
	_broadcast_projectile.rpc(sender_id, dir)

@rpc("authority", "call_local", "unreliable_ordered")
func _broadcast_projectile(owner_id: int, dir: Vector2) -> void:
	# Spawn cosmetic/replicated projectile locally
	pass
```

## 3. Physics-Safe Deferred Hitbox Disable + Hitstop

```gdscript
func _on_hurtbox_area_entered(hitbox: Area2D) -> void:
	hitbox.set_deferred("monitoring", false)
	call_deferred("_apply_hit_feedback", hitbox.global_position)

func _apply_hit_feedback(_hit_pos: Vector2) -> void:
	Engine.time_scale = 0.05
	await get_tree().create_timer(0.05, true, false, true).timeout
	Engine.time_scale = 1.0
	if not is_instance_valid(self) or not is_inside_tree():
		return
```
