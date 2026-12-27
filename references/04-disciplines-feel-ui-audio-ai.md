# 04 - Cross-Engine Disciplines in Godot 4 (Feel, UI, Audio, AI, Saves)

## 1. Game Feel ("Juice") and Combat Readability

- **3-Phase Telegraph**: Every enemy attack or hazard runs `WINDUP` (0.30-0.60s bright visual tell + ground indicator + rising audio cue) -> `ACTIVE` (crisp hitbox + impact SFX + hitstop) -> `RECOVERY` (punish window).
- **Hitstop**: Temporarily set `Engine.time_scale = 0.05` for `0.04` to `0.07` real seconds using `await get_tree().create_timer(duration, true, false, true).timeout` (notice `ignore_time_scale = true` as the 4th arg!), then restore `Engine.time_scale = 1.0`.
- **Trauma Camera Shake**: Maintain `trauma: float` in `[0.0, 1.0]`, decay `trauma = maxf(0.0, trauma - decay * delta)`, and apply `offset = Vector2(randf_range(-1, 1), randf_range(-1, 1)) * max_offset * (trauma * trauma)`.
- **Squash & Stretch**: Tween `sprite.scale` on jump (`Vector2(0.82, 1.22)`) and landing (`Vector2(1.24, 0.78)`) back to `Vector2.ONE` with `Tween.EASE_OUT` + `Tween.TRANS_BACK`.

## 2. Control UI and UX Discipline

- Put HUD inside a `CanvasLayer` so camera movement and shake never shift UI elements.
- Use `MarginContainer`, `VBoxContainer`, `HBoxContainer`, and Anchor Presets (`Full Rect`, `Top Left`, `Bottom Right`). Never position buttons with raw pixel offsets that break at 1280x720 vs 1920x1080.
- Use `Theme` resources (`.tres`) for consistent fonts, colors, and `StyleBoxFlat` button states (`normal`, `hover`, `pressed`, `focus`).
- Wire `grab_focus()` when opening menus so keyboard and gamepad players can navigate immediately without touching a mouse.
- Keep HUD event-driven: connect HUD labels/bars to `EventBus` or player signals; never poll player stats in `_process()`.

## 3. AudioBus and Dynamic SFX

- Configure three buses in `default_bus_layout.tres`: `Master`, `Music`, and `SFX`.
- Convert linear volume sliders (`0.0` to `1.0`) to decibels using `AudioServer.set_bus_volume_db(bus_idx, linear_to_db(val))` (mute at `val <= 0.001`).
- Prevent repetitive ear fatigue by randomizing `pitch_scale = randf_range(0.92, 1.08)` on repeated footsteps, shots, and hits.
- Pool `AudioStreamPlayer` nodes in `AudioManager` so rapid impacts never clip or cut off previous sounds.

## 4. Enemy AI and Navigation

- Choose the simplest AI that reads clearly to the player:
  - **FSM**: Best for action/platformer enemies (Patrol -> Chase -> Telegraph -> Attack -> Recover).
  - **Utility / Scoring**: Best for tactical/strategy AI choosing between cover, heal, flank, or focus-fire.
  - **Attack Tokens**: Limit concurrent melee attackers (e.g., max 2 at once) while others circle/flank so combat stays readable.
- Use `NavigationAgent2D` / `NavigationAgent3D` with `NavigationRegion2D/3D`, update target paths on a `0.2s` timer (not every physics frame), and enable RVO avoidance only when crowds clump.

## 5. Procedural Generation and Seeded Runs

- Always use a dedicated `RandomNumberGenerator.new()` with an explicit `rng.seed` (never global `randf()`) so runs and bug reports are 100% reproducible.
- Validate every procedurally generated room/map with a BFS flood-fill from player spawn to goal; regenerate automatically if unreachable.

## 6. Versioned Atomic Save Systems

- Save to `user://save_slot_1.json` with an explicit `"schema_version": 1`.
- Write to `user://save_slot_1.tmp` first, verify write success, then rename (`DirAccess.rename_absolute`) so a mid-save crash never corrupts the player's save file.
- Run migration functions (`_migrate_v1_to_v2(data)`) on load when older schemas are detected.
