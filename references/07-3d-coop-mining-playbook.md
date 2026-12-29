# 07 - 3D Co-op Mining & Calm Progression Playbook

Practical engineering rules for a 3D first-person co-op mining game in Godot 4.x. Choose the renderer, network authority model, crew size, cave depth, and progression tone to fit the project.

## 1. Procedural Cave Geometry & Doorway Normal Rules

Never trust abstract graph connectivity (`BFS`/`flood-fill`) to prove a room is enterable.

- **Single source of truth for doorway orientation**: Compute the doorway normal from `room_center.direction_to(corridor_point)` and orient the wall cutout and frame along that exact basis. Never hardcode `+Z` or `-Z` on a side-room prefab.
- **Physical clearance spec**:
  - Player `CapsuleShape3D`: radius `0.38m`, height `1.8m`.
  - Recommended doorway clearance: `1.6m` wide x `2.4m` tall (adjust to your game's proportions; tighter shafts work fine as long as the capsule passes cleanly).
  - Ramp / stair max slope: `<= 32 deg` (`floor_max_angle = deg_to_rad(45.0)` on `CharacterBody3D`).
- **Safe respawn anchor**: Store `last_safe_floor_pos: Vector3` updated only when `is_on_floor()` is true AND a short downward raycast (`0.4m` behind velocity) hits solid Layer 1 world geometry. Respawning on the raw edge of a pit causes infinite fall loops.
- **Automated physical verification (use waypoints on curved tunnels)**: After every `worldgen.gd` edit, run `assets/templates/physical_walk_test.gd` with a fixed `REGRESSION_SEED = 1337`. Always use `walk_waypoints()` along the tunnel centerline (never a single straight-line `A -> B` vector) when testing curved or bent passages, otherwise a curved tunnel will produce a false negative that looks like a blocked doorway.

## 2. Host-Authoritative ENet Co-op Patterns (`s_*` / `c_*`)

Keep network ownership unambiguous by naming convention:

- **`s_*` methods (`@rpc("any_peer", "call_local", "reliable")`)**: Client-to-host intent requests (e.g. `s_request_mine_hit`, `s_request_place_brace`, `s_request_share_fuel`, `s_request_transfer_ore`).
  - First two lines MUST be:
    ```gdscript
    if not multiplayer.is_server():
        return
    var sender_id: int = multiplayer.get_remote_sender_id()
    if sender_id == 0:
        sender_id = multiplayer.get_unique_id()
    ```
  - Always resolve the acting player's role, position, inventory, and cooldown from `players[sender_id]`, NEVER from local host state.
- **`c_*` methods (`@rpc("authority", "call_local", "reliable")`)**: Host-to-all authoritative state broadcasts (`c_sync_vein_hp`, `c_sync_brace_placed`, `c_sync_player_fuel`).
- **Duplicate-role exploit guard**: Before shipping any team buff or resource-sharing mechanic (e.g. fuel sharing, healing, repair), test with **two players picking the same role**. Ensure total conserved resource cannot increase (e.g. transfer `amount` from giver to receiver with `giver_fuel -= amount; receiver_fuel += amount`, never free refill).
- **Zero-segfault host disconnect**: Attach `assets/templates/coop_disconnect_guard.gd` to your network manager so `multiplayer.server_disconnected` nulls `multiplayer.multiplayer_peer` before deferring scene change to the main menu, and logs a clear recovery line (e.g. `"back to the menu"`). Verify with `scripts/godot_coop_qa.py`, which distinguishes real crash signals (`-11`, `-6`, `-4`, `>128` excluding `143`) from harness `SIGTERM` (`-15`) and checks the client log for the recovery marker.

## 3. Calm Progression & Economy Balance Math

When a game removes combat/monsters and relies on **tool tier**, **carry weight**, and **light/fuel** for tension:

- **Every upgrade must change gameplay immediately**: Never sell an upgrade tier that takes currency without unlocking a visible or mechanical threshold (e.g. Pick Tier 1 -> Tier 2 must break the next rock layer on the very first purchase, not after two purchases).
- **Target coverage ratio**: Compute total haulable ore per trip on layers `N..N+1` vs. next pickaxe upgrade cost:
  - Early progression stage: `2.5x - 3.0x` coverage (fast early dopamine, 1-2 clean runs).
  - Mid progression stage: `1.4x - 2.0x` coverage (2-3 runs, encourages crew specialization).
  - Deep progression stage: `1.1x - 1.4x` coverage (rewarding group hauls, rare pockets, and lift shortcuts).
- **Weight vs. speed curve**: Keep empty carry speed snappy (`5.5 m/s`), apply a smooth non-punishing encumbered floor (`>= 55%` base speed at 100% bag capacity) so carrying ore feels weighty without feeling broken.
- **Diegetic low-fuel feedback**: Drive `assets/shaders/low_fuel_vignette.gdshader` + `lamp_sputter.wav` below 20% fuel so players feel urgency without staring at a HUD percentage.

## 4. Rendering, Lighting, Fog & Material Budgets

For the project's selected hardware and display mode, measure frame time against its frame-rate goal and tune lighting, fog, and materials accordingly:

- **Layer atmosphere progression**: Give each depth band a distinct `WorldEnvironment` fog color, fog density (`0.012` shallow -> `0.038` deep), ambient light energy, and subtle rock `depth_tint` in `low_poly_rock_triplanar.gdshader` so players immediately sense depth.
- **Dynamic shadow budget**: Keep active shadow-casting `OmniLight3D` / `SpotLight3D` nodes `<= 4` per chamber (player lanterns + 1 key lift/brace light). Use non-shadow fill lights or emissive ore materials (`ore_vein_glow.gdshader`) for everything else.
- **Camera & HUD sanity**:
  - Mount first/third-person camera rigs through `assets/templates/camera_rig_3d.gd` (`SpringArm3D` masked to Layer 1 world geometry) so stairs and tight tunnels never clip the camera behind walls.
  - Set `mouse_filter = Control.MOUSE_FILTER_IGNORE` on every non-interactive HUD `ColorRect`, `TextureRect`, and full-screen vignette overlay so mouse look never locks up.
- **Audio sanity**: Generate or load short one-shot WAVs (`0.08s - 0.35s`) via `scripts/godot_sfx_gen.py` and play them through `assets/templates/audio_pool_3d.gd` with slight pitch randomization (`0.92 - 1.08`). Never trigger a multi-second footstep loop clip on every stride.
