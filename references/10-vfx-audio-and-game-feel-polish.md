# 10 - VFX, Audio and Game-Feel Polish (Godot 4.3, Co-op Mining)

Recipes on top of the mining templates (`mining_vfx_pool_3d.gd`, `cave_audio_atmosphere.gd`, `coop_ping_and_callout.gd`, `audio_pool_3d.gd`, `lantern_rig_3d.gd`) and shaders (`ore_vein_glow`, `low_fuel_vignette`, `dust_motes_volumetric`). Each recipe gives the wiring, the rule, and why it matters.

## 0. Ground Rules (Every Recipe)

- **Presentation only.** Hitstop, shake, pings, chips, dust and audio never decide gameplay. The host decides hit results, ore and fuel; peers present replicated values. Anything that freezes or slows time stays local.
- **Build once, reuse.** Nodes, materials and streams are made in `_ready()`. Per-hit code only sets properties or calls `restart()`. Set `AudioPool3D.bus_name` before the pool enters the tree.
- **Direct space state is physics-only.** Query it from `_physics_process()`, never from `_process()` or input handlers.

## 1. Hitstop: Local Frozen Frame

**Rule:** hold the local pick animation for 50-80 ms in real time. Do not change global time.

Why: the engine-wide time-scale global slows every simulated system on that process, including the host's physics and network ticks, so the whole table feels the hit and clients stall. A local hold sells the swing for the person swinging and costs nothing elsewhere. If you use the global anyway, restore it to 1.0 in `reset_run` and never leave it below 1.0. `coop_disconnect_guard.gd` already restores it on teardown.

```gdscript
var _hold_left_s: float = 0.0
@onready var _pick_anim: AnimationPlayer = $Pick/AnimationPlayer

func request_hitstop(duration_s: float) -> void:
	# Swings use 0.05 s, vein breaks 0.08 s. Overlapping requests keep the longer hold.
	_hold_left_s = maxf(_hold_left_s, clampf(duration_s, 0.0, 0.08))

func _process(delta: float) -> void:
	if _hold_left_s > 0.0:
		_hold_left_s = maxf(0.0, _hold_left_s - delta)
		_pick_anim.speed_scale = 0.0
	elif _pick_anim.speed_scale != 1.0:
		_pick_anim.speed_scale = 1.0
```

Why it matters: a 60 ms freeze on the swing reads as weight, and everyone else keeps moving.

## 2. Progressive Crack Visuals

**Rule:** one material copy per vein, made once in `_ready()`. Map remaining health to `crack_progress` in `ore_vein_glow.gdshader` and to the chip burst strength in `MiningVfxPool3D`.

```gdscript
# snippet: members mesh_instance, vfx
var _vein_material: ShaderMaterial

func _ready() -> void:
	var shared: ShaderMaterial = mesh_instance.material_override as ShaderMaterial
	_vein_material = shared.duplicate() as ShaderMaterial   # copy once, never per hit
	mesh_instance.material_override = _vein_material

func on_vein_hp_changed(hp_ratio: float, hit_pos: Vector3, normal: Vector3) -> void:
	var crack: float = 1.0 - clampf(hp_ratio, 0.0, 1.0)
	_vein_material.set_shader_parameter(&"crack_progress", crack)
	vfx.spawn_impact(hit_pos, normal, clampf(0.35 + 0.65 * crack, 0.0, 1.0))
```

Drive it from the replicated HP value the host broadcasts (`c_*`), so no extra RPC is needed. Why it matters: a shared material cracks every vein at once (the shared-stats trap in `02-godot4-pitfalls-and-never-list.md`), and heavier chips on the last hits add feel without a HUD.

## 3. Pitch-Ramping Hits

**API:** `AudioPool3D.play_one_shot(streams: Array[AudioStream], world_pos: Vector3, pitch_min: float = 0.93, pitch_max: float = 1.07, volume_db: float = 0.0)`. There is no pitch multiplier. The ramp is passed as a narrow min/max window.

```gdscript
# snippet: members audio_pool
const PITCH_STEP: float = 0.035
const PITCH_CAP: float = 1.30
const STREAK_RESET_S: float = 0.9
@export var hit_streams: Array[AudioStream] = []
var _streak: int = 0
var _streak_idle_s: float = 0.0

func play_hit(pick_pos: Vector3) -> void:
	_streak = mini(_streak + 1, 20)
	_streak_idle_s = 0.0
	var ramp: float = minf(1.0 + PITCH_STEP * float(_streak - 1), PITCH_CAP)
	audio_pool.play_one_shot(hit_streams, pick_pos, ramp - 0.03, ramp + 0.03, -2.0)

func _process(delta: float) -> void:
	_streak_idle_s += delta
	if _streak_idle_s > STREAK_RESET_S:
		_streak = 0
```

Why it matters: consecutive hits climb in pitch, which tells the miner the rhythm is working. A 0.9 s pause resets the streak, so single taps stay flat. The cap stops long streaks from turning shrill.

## 4. Weight-Scaled Footsteps

**Rule:** each footstep is a one-shot from the pool, never a looping clip. The carry ratio sets the interval, volume and a low-pass on a `Footsteps` bus, so a full sack sounds heavier without a meter.

```gdscript
# snippet: extends CharacterBody3D members audio_pool
const STEP_INTERVAL_EMPTY_S: float = 0.42
const STEP_INTERVAL_FULL_S: float = 0.66
@export var step_streams: Array[AudioStream] = []
@export var carried_kg: float = 0.0
@export var max_carry_kg: float = 20.0
var _step_timer_s: float = 0.0
var _footstep_lowpass: AudioEffectLowPassFilter   # bus "Footsteps", effect 0, defined in default_bus_layout.tres

func _ready() -> void:
	var idx: int = AudioServer.get_bus_index(&"Footsteps")
	if idx != -1:
		_footstep_lowpass = AudioServer.get_bus_effect(idx, 0) as AudioEffectLowPassFilter

func _physics_process(delta: float) -> void:
	var moving: bool = is_on_floor() and Vector2(velocity.x, velocity.z).length() > 0.5
	if not moving:
		_step_timer_s = 0.0
		return
	var ratio: float = clampf(carried_kg / maxf(max_carry_kg, 0.1), 0.0, 1.0)
	_step_timer_s += delta
	if _step_timer_s < lerpf(STEP_INTERVAL_EMPTY_S, STEP_INTERVAL_FULL_S, ratio):
		return
	_step_timer_s = 0.0
	if _footstep_lowpass != null:
		_footstep_lowpass.cutoff_hz = lerpf(9000.0, 2800.0, ratio)
	var pitch_lo: float = lerpf(0.97, 0.90, ratio)
	audio_pool.play_one_shot(step_streams, global_position, pitch_lo, pitch_lo + 0.06, lerpf(-10.0, -4.0, ratio))
```

## 5. Cave Audio in 3D

**Wiring:** call `set_chamber` on a chamber or layer change only.

```gdscript
# snippet: stubs CaveAudioAtmosphere
@onready var cave_audio: CaveAudioAtmosphere = $CaveAudio

func on_chamber_changed(size_m: float, depth_layer: int) -> void:
	cave_audio.set_chamber(size_m, depth_layer)
```

Rules (a 3 m pocket and an 80 m hall should sound different, and rock should muffle what it hides):
- **Reverb.** `set_chamber` maps size to `room_size` on a square-root curve, so small pockets stay dry and halls open up. Depth maps to `damping` and `wet`. Deeper layers damp more and wet slightly more.
- **Drone bands.** Three looping streams: shallow 1-4, mid 5-8, deep 9-11. Volume crossfades toward the active band from a -60 dB floor. `play()` is called once. Import the stream resources as looping.
- **Muffling.** The drone low-pass drops to 900 Hz while a single ray from the active camera to `drone_anchor` hits rock on `occluder_mask`. For a teammate's voice or step, ray from `_physics_process` on a 4 Hz tick and call `set_emitter_occlusion`:

```gdscript
# snippet: extends Node3D members teammate_sfx_source, teammate_sfx, cave_audio
var _occl_timer_s: float = 0.0
var _emitter_ray: PhysicsRayQueryParameters3D   # created once in _ready with PhysicsRayQueryParameters3D.create

func _physics_process(delta: float) -> void:
	_occl_timer_s += delta
	if _occl_timer_s < 0.25:
		return
	_occl_timer_s = 0.0
	var cam: Camera3D = get_viewport().get_camera_3d()
	if cam == null:
		return
	_emitter_ray.from = cam.global_position
	_emitter_ray.to = teammate_sfx_source.global_position
	var hit: Dictionary = get_world_3d().direct_space_state.intersect_ray(_emitter_ray)
	cave_audio.set_emitter_occlusion(teammate_sfx, not hit.is_empty())
```

## 6. Co-op Communication

### 6a. Pings (Intent Only, Host Validates)

```gdscript
# snippet: skip fragment: uses the CoopPingCallout template constants, which live in that script
func _unhandled_input(event: InputEvent) -> void:
	if _menu_open or _is_dead:
		return
	var kind: int = -1
	if event.is_action_pressed(&"ping_ore"):
		kind = CoopPingCallout.PING_KIND_ORE
	elif event.is_action_pressed(&"ping_rare"):
		kind = CoopPingCallout.PING_KIND_RARE
	elif event.is_action_pressed(&"ping_lift"):
		kind = CoopPingCallout.PING_KIND_LIFT
	if kind < 0:
		return
	pings.request_ping(_cached_aim_point, kind)
```

`_cached_aim_point` is written in `_physics_process` by one ray from the camera centre, using the same physics-only pattern as section 5. Input never queries physics directly. The client sends only a position and a kind; the host applies the cooldown (1.5 s), the cap (4 live per peer) and the bounds check.

### 6b. Shared Lantern Glow (No New RPC)

A teammate's lantern is visible through replicated state alone: the remote rig follows the replicated fuel value, so no new RPC is needed. Shadows beyond 18 m are switched off to keep 8 players affordable.

```gdscript
# snippet: extends Node3D members lantern, fuel_ratio, local_camera_pos
var _shadows_on: bool = true

func _process(_delta: float) -> void:
	lantern.set_fuel_ratio(fuel_ratio)   # replicated float; 0.0 means dark
	var near: bool = global_position.distance_to(local_camera_pos) < 18.0
	if near != _shadows_on:
		_shadows_on = near
		lantern.set_shadow_budget_enabled(near)
```

### 6c. Diegetic Low-Fuel Cue

```gdscript
# snippet: members lantern, vignette_material, sputter_streams, audio_pool
const LOW_FUEL_RATIO: float = 0.22
var _was_low: bool = false

func on_local_fuel_changed(ratio: float) -> void:   # call on change, not per frame
	lantern.set_fuel_ratio(ratio)
	vignette_material.set_shader_parameter(&"fuel_ratio", ratio)
	var low: bool = ratio < LOW_FUEL_RATIO
	if low and not _was_low:
		audio_pool.play_one_shot(sputter_streams, lantern.global_position, 0.96, 1.04, -4.0)
	_was_low = low
```

Below 22% the vignette (`low_fuel_vignette.gdshader` on a full-rect ColorRect with `mouse_filter = IGNORE`) and the `LanternRig3D` flicker start together. The `lamp_sputter` one-shot plays once on the crossing, not every frame. Urgency comes from the world, not a HUD percentage.

## 7. Dust Motes

Draw motes with `dust_motes_volumetric.gdshader` on a QuadMesh draw pass. The particle system moves them; the shader makes each one a soft, camera-facing disc. The `preload` path needs the shader at that path in the project.

```gdscript
const DUST_SHADER: Shader = preload("res://assets/shaders/dust_motes_volumetric.gdshader")

func _build_motes(cam_rig: Node3D) -> GPUParticles3D:
	var mat: ShaderMaterial = ShaderMaterial.new()
	mat.shader = DUST_SHADER
	var quad: QuadMesh = QuadMesh.new()
	quad.size = Vector2(0.18, 0.18)
	quad.material = mat
	var pm: ParticleProcessMaterial = ParticleProcessMaterial.new()
	pm.emission_shape = ParticleProcessMaterial.EMISSION_SHAPE_BOX
	pm.emission_box_extents = Vector3(7.0, 3.0, 7.0)
	pm.gravity = Vector3.ZERO
	pm.initial_velocity_min = 0.02
	pm.initial_velocity_max = 0.12
	pm.turbulence_enabled = true
	var motes: GPUParticles3D = GPUParticles3D.new()
	motes.amount = 64
	motes.lifetime = 9.0
	motes.local_coords = true   # motes live in the emitter's frame, so they drift with the camera
	motes.visibility_aabb = AABB(Vector3(-8.0, -4.0, -8.0), Vector3(16.0, 8.0, 16.0))
	motes.process_material = pm
	motes.draw_pass_1 = quad
	cam_rig.add_child(motes)
	return motes
```

**Lighting caveat.** The motes are lit on purpose. They show only where a lantern beam, the proximity fill or an emissive vein reaches them, and vanish in unlit rock. They cast no shadows, so they use no shadow budget. The cost is overdraw: keep 48-72 per local player and use `motes.amount_ratio` on the LOW tier.

## 8. Polish Checklist

| Feature | Budget | Failure mode | Test |
| --- | --- | --- | --- |
| Pickaxe impact (`spawn_impact`) | At most 40 requests/s, 96 chips, 6 dust and 6 spark pools | Node creation mid-hit stutters; chips pop out | Headless: 500 calls, child count unchanged. Playtest at the project's configured crew size for 2 min at its target FPS |
| Vein shatter (`spawn_vein_shatter`) | One burst per break | A replayed break fires twice | Two-process run: replay the same break, expect one burst |
| Hitstop | 50-80 ms, local only | Freeze spreads to other players or stacks | Two processes: remote client keeps moving during the local hold |
| Crack visuals | One material copy per vein | All veins crack together | Break one vein; neighbour stays clean in a screenshot |
| Pitch streak | Cap 1.30; reset after 0.9 s | Runaway pitch, or no feedback | Play 12 hits, idle 1 s; pitch returns to 1.0 |
| Footsteps | One pooled one-shot per step, 0.42-0.66 s | Looping clip; steps while airborne | Walk at 0% and 100% carry; no step in the air |
| Cave reverb and drones | `set_chamber` on layer change only; 3 looped streams | Reverb pumping; silent drone (stream not looped) | Walk from layer 4 to 5; hear the crossfade; check the stream loop flag |
| Occlusion | One ray per physics tick; emitters at 4 Hz | Camera inside rock stays muffled | Stand in a rock pocket: muffled. Step out: open |
| Pings (`request_ping`) | 1.5 s cooldown, 4 live per peer, 16 slots | Spam; flooding; forged positions | Two processes: six pings in one second give one marker; NaN or out-of-bounds gives none |
| Shared lantern glow | Zero extra RPCs | Glow lags the teammate's fuel | Compare remote lantern with the teammate's fuel readout |
| Low-fuel cue | Vignette shader plus one sputter per crossing | Sputter every frame | Drain fuel slowly through 22%: one sputter |
| Dust motes | 48-72 per player, no shadows | Overdraw in fog; blobs at the camera | Screenshot 0.5 m from a wall; frame time with motes on and off |

## Known Limits

- Runtime evidence is limited to what the lead reports from the Godot 4.3 parse, instantiate and shader checks. Feel, audio and visuals were not checked in a running game. Every number is a starting point; tune after playtests.
- The dust shader's billboard math compiles on 4.3; its on-screen alignment is untested.
- `set_emitter_occlusion` strength depends on `attenuation_filter_db` (Godot default unless changed). Occlusion is one ray to one anchor; doorways are not modelled.
- Ping RPCs need matching node names on every peer. Pitch streaks have no automated test yet; the rate cap and ping guards were exercised single-process only, not across two peers.
