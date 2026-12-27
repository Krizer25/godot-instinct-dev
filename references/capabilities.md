# Capabilities Index: godot-instinct-dev (v9)

Project-specific targets: choose these for the game being built. Examples include pinning a Godot 4.x version, selecting a renderer, setting a resolution and frame-rate target for the intended hardware, choosing a co-op player cap, and setting the number of cave layers. These are design and test targets, not fixed requirements of this skill. The skill supports Godot 4.3 and later; newer APIs are gated at runtime.

Run every command from the skill root (`skills/godot-instinct-dev/`) unless a path says otherwise. Set `GODOT_PATH` to a Godot 4 binary to enable real parse and shader checks.

## Hero Scenarios

| Scenario | Start here | Deep dive |
| --- | --- | --- |
| Typed GDScript 2.0 and Layer Cake | `SKILL.md` | `references/01-godot4-architecture-and-gdscript.md` |
| Godot 4 pitfalls, `.uid` and `.tscn` hygiene | `scripts/godot_verify.py` | `references/02-godot4-pitfalls-and-never-list.md` |
| Physics, layers, TileMapLayer, 3D rendering | `references/03-2d-3d-physics-and-rendering.md` | same |
| Game feel, UI, audio, AI | `references/04-disciplines-feel-ui-audio-ai.md` | `references/10-vfx-audio-and-game-feel-polish.md` (v9) |
| ENet co-op, `s_*`/`c_*` RPCs, two-process QA | `references/05-multiplayer-export-and-testing.md` | `scripts/godot_coop_qa.py` |
| Co-op mining geometry and economy | `references/07-3d-coop-mining-playbook.md` | `scripts/godot_economy_sim.py` (v9) |
| Logic bugs, RPC races, reset_run omissions | `scripts/godot_logic_audit.py` | `references/08-deep-logic-debugging-and-state-auditor.md` |
| Lighting, AgX/ACES, shadows, rock materials | `scripts/godot_lighting_audit.py` | `references/09-3d-lighting-and-atmosphere-bible.md` |
| Performance budgets | `scripts/godot_perf_audit.py` (v9) | `references/07-3d-coop-mining-playbook.md` |
| Iteration, Handover Card | `SKILL.md` | `references/06-game-loop-and-visual-qa.md` |

## Executable Tools (`scripts/`)

| Script | Usage | Purpose |
| --- | --- | --- |
| `godot_verify.py` (v6) | `python3 scripts/godot_verify.py <project> --strict --skip-headless --check-scripts` | Static rules (legacy APIs, broken `res://`, `.uid` orphans, `.tscn` references, God-files, RPC sender, HUD mouse traps). `--check-scripts` runs `godot --headless --check-only` on every `.gd` (v9). Add `--run-tests` or omit `--skip-headless` for a boot check. |
| `godot_logic_audit.py` (v9) | `python3 scripts/godot_logic_audit.py <project> --strict` (or `--high-only`) | Rules below. `--strict` fails on HIGH or MEDIUM. `--high-only` is the v8 gate. |
| `godot_lighting_audit.py` (v9) | `python3 scripts/godot_lighting_audit.py <project> --strict` | Tonemapper, glow threshold, light energy, pure-white lights, shadow budget, shadow bias (`.gd`), runtime light fade (`.gd`), rock roughness (`.gd`, `.tres`/`.tscn`, `.gdshader`). |
| `godot_perf_audit.py` (v9) | `python3 scripts/godot_perf_audit.py <project> --strict [--mesh-tri-budget 15000] [--instance-threshold 16] [--light-budget 24] [--particle-budget 1500] [--json]` | Static budgets: triangles in `.obj`/`.glb`/`.gltf`, un-instanced meshes, light and particle counts per scene, per-frame allocations in `_process`/`_physics_process`, unpooled audio players. |
| `godot_economy_sim.py` (v9) | `python3 scripts/godot_economy_sim.py --config assets/economy/example_economy.json --seed 1337 --runs 500 --strict` | Seeded Monte Carlo of ore haul, carry slowdown, lamp fuel, and tier costs across layers 1-10. Flags dead tiers, snowballing roles, and stalled progression. Same seed gives the same digest. |
| `godot_coop_qa.py` | `python3 scripts/godot_coop_qa.py <project> [--disconnect-marker "back to the menu"] [--kill-host-after N]` | Two real headless processes (host and client). Separates real crashes from harness SIGTERM (-15). Checks menu recovery. Not changed in v9. |
| `godot_sfx_gen.py` | `python3 scripts/godot_sfx_gen.py <output_dir>` | Writes 14 procedural one-shot WAVs. Not changed in v9. |
| `godot_screenshot_qa.py` | `python3 scripts/godot_screenshot_qa.py <project> --out <dir>` | Screenshot tour under `xvfb-run`. Not changed in v9. |

### Logic audit rules (`godot_logic_audit.py`)

| Rule | Severity | Fires when |
| --- | --- | --- |
| `UNGUARDED_INPUT` | MEDIUM | Input handler with no visible state, menu, or dead guard |
| `RESOURCE_CONSERVATION` | MEDIUM | `+=` on a resource in an input or RPC path with no clamp, cost, or cooldown |
| `RPC_AUTHORITY` | HIGH | `@rpc("any_peer")` never calls `multiplayer.is_server()` |
| `RPC_SENDER_IDENTITY` | HIGH | `@rpc("any_peer")` never reads `get_remote_sender_id()` |
| `RPC_CLAIM_RACE` (v9) | HIGH | `@rpc("any_peer")` mutates shared state (`erase`, `queue_free`, `add_child`, `+=`, subscript or member assignment) without an earlier `if` + `return` that mentions a claim, lock, limit, cooldown, or `has()`, or the same state. Double-pickup and double-grant bugs. |
| `HUD_STALE_VALUE` (v9) | MEDIUM | Label or bar value set from dynamic data only in `_ready()`, with no update anywhere else in the project |
| `RESET_TIME_SCALE` (v9) | HIGH | `Engine.time_scale` set to a value other than 1.0 with no assignment in `reset_run()` |
| `RESET_TIMER` (v9) | MEDIUM | A Timer is started but `reset_run()` never mentions it |
| `RESET_POOL` (v9) | MEDIUM | A pool-like collection is mutated during play but `reset_run()` never mentions it |
| `RESET_PEER_STATE` (v9) | MEDIUM | A peer roster or player collection (collection-typed, with `peer` or `multiplayer` context) is mutated during play but not reset |
| `RESET_RUN_MISSING` (v9) | MEDIUM | Timers, pools, or peer state exist and the project has no `reset_run()` |
| `END_STATE_MAP` | INFO | Map of win, death, respawn, and scene-change sites |

Comments and string contents are ignored, so `print("_items.erase(")` does not fire. Files under `tests/` and `addons/` are skipped.

## Drop-In GDScript Templates (`assets/templates/`)

| Template | Usage | Notes |
| --- | --- | --- |
| `lantern_rig_3d.gd` | Attach to a lantern `Node3D` | Dual light, frosted-lens projector, Kelvin fuel curve, distance fade |
| `cave_atmosphere_controller.gd` | Attach to a `Node` with a `WorldEnvironment` export | Filmic tonemap via `pick_tonemapper()` (AgX on 4.4+, ACES on 4.3), SSIL bounce, depth palettes, quality tiers. v9 fixes the v8 parse failure on 4.3. |
| `practical_light_fixture.gd` | Cage lamp or lift beacon | Emissive bulb synced with a distance-faded `OmniLight3D` |
| `camera_rig_3d.gd` | Camera root with `SpringArm3D` | Layer 1 wall-clip guard, trauma shake |
| `audio_pool_3d.gd` | `AudioStreamPlayer3D` bank | Pooled one-shots with pitch jitter. Never load per step. |
| `physical_walk_test.gd` | `CharacterBody3D` test harness | Walks real waypoints through doorways, ramps, and curves |
| `coop_disconnect_guard.gd` | Client-side autoload or node | Safe `server_disconnected` teardown and menu-return log line |
| `invariant_monitor.gd` | Debug autoload | Runtime invariant checks and recent-action ring buffer |
| `save_io.gd` | Save service | Atomic versioned JSON save and load |
| `mining_vfx_pool_3d.gd` (v9) | `MiningVfxPool3D` under the world root, call `spawn_impact()` or `spawn_vein_shatter()` | Zero per-hit allocation. One `MultiMeshInstance3D` for chips, pooled `GPUParticles3D` for dust and sparks, and a per-second rate cap. |
| `cave_audio_atmosphere.gd` (v9) | `CaveAudioAtmosphere` node, call `set_chamber()` and `set_emitter_occlusion()` | Creates `CaveReverb` and `CaveDrone` buses at runtime. Reverb scales with chamber size and depth. Depth-band drones cross-fade. Ray-cast occlusion drops the low-pass cutoff. |
| `coop_ping_and_callout.gd` (v9) | `CoopPingCallout` node, clients call `request_ping()` | Host-validated `s_request_ping` (is_server, sender id, kind, finite and bounds checks, cooldown, per-peer cap) and `c_spawn_ping` broadcast with dedupe, expiry, and `clear_all()` for reset. |

## Drop-In Shaders (`assets/shaders/`)

| Shader | Type | Usage |
| --- | --- | --- |
| `ore_vein_glow.gdshader` | spatial | Rock with pulsing emissive ore and a `crack_progress` uniform |
| `low_poly_rock_triplanar.gdshader` | spatial | Triplanar stylized cave rock with `depth_tint`. Default roughness 0.92. |
| `low_fuel_vignette.gdshader` | canvas_item | Diegetic low-fuel vignette |
| `hit_flash_2d.gdshader` | canvas_item | 2D hit flash driven by a tween |
| `dust_motes_volumetric.gdshader` (v9) | spatial | Soft floating dust motes for a `GPUParticles3D` quad draw pass. Lit by lanterns, not unshaded. Compile-checked only; visual result unverified. |

## Economy Data (`assets/economy/`)

| File | Usage |
| --- | --- |
| `example_economy.json` (v9) | `--config` input for `godot_economy_sim.py`. Its defaults match the script's built-in defaults (a test checks this). Numbers are placeholders from playbook 07, not measured from the game. |

## References (`references/`)

| File | Contents |
| --- | --- |
| `capabilities.md` | This index |
| `01`-`09` | As listed in `SKILL.md` |
| `10-vfx-audio-and-game-feel-polish.md` (v9) | Hitstop (local frozen frame), progressive cracks, pitch-ramped hits, weight-scaled footsteps, cave audio, co-op pings, shared lantern glow, diegetic low-fuel cues, dust motes, polish checklist |
| `non-hero-scenarios.md` | ENet RPC, shaders, atomic saves, seeded regression |

## Tests (`tests/`)

| Command | What it proves | Result on v9 (Godot 4.3 set) |
| --- | --- | --- |
| `python3 -m unittest discover -s tests -p 'test_*.py'` | All fixture tests | 111 tests OK |
| `python3 -m unittest discover -s tests -p 'test_godot_audits.py'` | Each v9 logic and lighting rule fires on a positive fixture and stays quiet on a negative one, plus a real Godot parse test (needs `GODOT_PATH`, otherwise one test is skipped) | 44 OK |
| `python3 -m unittest discover -s tests -p 'test_perf_audit.py'` | Perf rules, GLB and OBJ triangle counting, CLI exit codes | 53 OK |
| `python3 -m unittest discover -s tests -p 'test_economy_sim.py'` | Determinism, dead tier, snowball, stall, config errors | 14 OK |
| `python3 tests/run_template_gates.py --godot <path> --require-godot` | Stages `assets/` in a throwaway project and runs gates G1-G5 | PASS on 4.3 and 4.4 |
| `python3 tests/run_scenario_checks.py` | SKILL.md token budget (max 1500, enforced in v9) and canned-text scenarios | Budget and scenario checks pass |

### Gates (`tests/run_template_gates.py`)

- **G1** `godot_verify.py --strict --skip-headless --check-scripts`: static rules plus a real Godot parse of every `.gd`.
- **G2** `godot_logic_audit.py --strict`
- **G3** `godot_lighting_audit.py --strict`
- **G4** `godot_perf_audit.py --strict`
- **G5** Compiles every `.gdshader` in headless Godot. Known Godot 4.3 headless noise is skipped by an exact match: `ERROR: Parameter "m" is null.` followed by `mesh_get_surface_count`. It is logged for any primitive mesh, even with no material. Any other error fails.
- **G5c** Negative control: a deliberately broken shader must be reported. This proves G5 is live.

Without a Godot binary, G1's parse step and G5 print `NOT ASSESSED` and never `PASS`. `--require-godot` turns that into a failure.

## Version History

### v9
- **Fixed:** `cave_atmosphere_controller.gd` failed to parse on Godot 4.3 (`Environment.TONE_MAPPER_AGX` is 4.4+). It now uses `pick_tonemapper()`. The v8 static gates could not see this.
- **Fixed:** `run_scenario_checks.py` printed "TOKEN BUDGET VERIFIED" at about 3000 tokens against a 1500 max. The budget is now enforced, and SKILL.md is brought under it.
- **Fixed:** the v8 logic-audit docstring listed stale-HUD and double-pickup rules that did not exist in the code. They are implemented now.
- **Changed:** `godot_logic_audit.py --strict` and `godot_lighting_audit.py --strict` now fail on MEDIUM and on warnings, matching the "0 errors and 0 warnings" gate. `--high-only` restores the v8 logic gate.
- **Changed:** `godot_verify.py` is v6, with `--check-scripts`. Its report header says v6.
- **Added:** `godot_perf_audit.py`, `godot_economy_sim.py`, `mining_vfx_pool_3d.gd`, `cave_audio_atmosphere.gd`, `coop_ping_and_callout.gd`, `dust_motes_volumetric.gdshader`, `references/10-vfx-audio-and-game-feel-polish.md`, `assets/economy/example_economy.json`, tests, and `tests/run_template_gates.py`.

### v8
Lighting, logic audit, co-op QA, SFX and screenshot tools, 9 templates, 4 shaders, and references 01-09.

## Known Gaps and Scope Limits

- **No gameplay, visual, or audio verification.** Godot was run headless only, to parse scripts, compile shaders, and instantiate templates. Nothing was seen or heard in a running game. Dust motes, cave audio, pings, and the VFX pool still need a playtest.
- **Two-peer RPC routing is untested.** The ping handler was tested single-process. Real routing needs `godot_coop_qa.py` or a manual two-client session.
- **AgX needs Godot 4.4+.** The game is pinned to 4.3, so it currently gets ACES Filmic. Upgrading the engine is a team decision.
- **Economy model is simplified.** It has 10 layers (the game has 11), one shared pool, independent yields, no vein depletion, and no deaths. The reference config was tuned to playbook bands after its first draft already had zero flags. No thresholds were changed. The dead-tier and snowball paths are exercised only by synthetic configs.
- **Perf audit is static.** It counts triangles in `.obj`, `.glb` and `.gltf` (embedded data only). It cannot measure FPS, draw calls, or GPU time, and it does not follow the `invariant_monitor.gd` `.duplicate()` path.
- **Logic heuristics.** Claim guards are accepted when an earlier `if` with a `return` mentions a claim token or the mutated state. Multi-line strings are not parsed. Inner-class methods are not split. HUD writes are matched by widget name across the project.
- **Lighting scope.** The shadow-bias and fade checks cover `.gd` files only. `.tscn` light sections are not checked per node for bias.
- **Scenario checks are text checks.** `run_scenario_checks.py` checks canned mock text against patterns. It does not evaluate model behaviour.
- **Not re-run in v9:** `godot_coop_qa.py`, `godot_sfx_gen.py`, `godot_screenshot_qa.py`. They were syntax-checked only.
