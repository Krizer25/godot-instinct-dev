# 05 - Multiplayer, Physical Walkability, Two-Process QA, and CLI Export

## 1. Godot 4 High-Level Multiplayer (ENet + `@rpc`)

- **Host-Authoritative Rule**: The server/host (`multiplayer.is_server()`) owns authoritative damage, economy, placements, drops, and win/loss checks. Clients send intent RPCs (`s_*`); server validates and broadcasts (`c_*`).
- **Always Identify the Caller (Never Assume Host State)**:
  ```gdscript
# snippet: stubs Player helpers _get_player_by_peer
  @rpc("any_peer", "call_local", "reliable")
  func s_place_brace(world_pos: Vector3) -> void:
  	if not multiplayer.is_server():
  		return
  	var sender_id: int = multiplayer.get_remote_sender_id()
  	if sender_id == 0:
  		sender_id = multiplayer.get_unique_id() # local host call
  	var actor: Player = _get_player_by_peer(sender_id)
  	if actor == null:
  		return
  	# Compute cost/radius from `actor.role`, NEVER from host's local player!
  ```
- **Replication**: Use `MultiplayerSpawner` for dynamic entities and `MultiplayerSynchronizer` for continuous transform/state sync (~20 Hz) with client visual interpolation.

## 2. Two-Process Real Co-op QA (Mandatory for Multiplayer)

Single-process unit tests will NEVER catch client-only bugs or disconnect crashes. Always launch **two real Godot processes** (`host` + `client`) on `127.0.0.1` and assert:

1. **Client-Side Parity Matrix**: Execute EVERY player verb as the **non-host client** (move, interact, place buildable, buy/bank, pick up dropped loot, repair/share resources) and verify state replicates cleanly to both peers.
2. **Duplicate-Role Exploit Check**: Spawn two peers with the same support/utility role (e.g., two Fixers) and verify resource sharing cannot generate infinite fuel/HP/currency out of thin air.
3. **Abrupt Host Disconnect Recovery**: Kill the host process mid-session and assert the client handles `server_disconnected` cleanly (clears `multiplayer.multiplayer_peer = null`, frees world cleanly, returns to Main Menu) with **zero segfaults or orphan node crashes**.

## 3. Physical Body Walkability Test (Never Trust Graph Flood-Fill Alone)

Data-graph flood-fill can pass 100% while every doorway or side room is physically sealed by a reversed wall or lip.

Always write a headless **Physical Walkability Test** that spawns a real `CharacterBody2D` / `CharacterBody3D` (with the player's actual collision capsule/shape and `floor_max_angle`) and steps `move_and_slide()` along every corridor, ramp, doorway, and pocket:

```gdscript
# Conceptual physical doorway/pocket check inside physics steps
func _walk_body_to(body: CharacterBody3D, target: Vector3, max_steps: int = 300) -> bool:
	for _i in range(max_steps):
		var delta_xz := Vector3(target.x - body.global_position.x, 0.0, target.z - body.global_position.z)
		if delta_xz.length() < 0.6:
			return true
		var dir := delta_xz.normalized()
		body.velocity.x = dir.x * 5.0
		body.velocity.z = dir.z * 5.0
		body.velocity.y -= 18.0 * (1.0 / 60.0)
		body.move_and_slide()
	return false
```

If `_walk_body_to` stalls against a wall or falls through a floor seam, fail the test with exit code `1`.

## 4. Headless GDScript Test Runner (`res://tests/run_tests.gd`)

Keep ALL test code inside `tests/` (never inside `core/game.gd`). Extend `SceneTree`, use a fixed `const REGRESSION_SEED := 1337`, print explicit failure lines, and call `quit(1)` on any failure and `quit(0)` only when every assertion passes.

Run via CLI and ALWAYS scan stdout/stderr for `ERROR:` / `SCRIPT ERROR:` / `USER ERROR:`:

```bash
godot --headless --path . -s res://tests/run_tests.gd
```

## 5. CLI Export and Platform Notes

- **Desktop**: `godot --headless --path . --export-release "Windows Desktop" build/win/game.exe`
- **Web (HTML5 / itch.io)**: Use `Compatibility` renderer; enable single-threaded web export (Godot 4.3+) for zero-header hosting or configure `COOP` / `COEP` headers for threaded builds.
