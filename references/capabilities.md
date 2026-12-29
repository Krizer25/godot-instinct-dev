# Capabilities Index: godot-instinct-dev (v12)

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
| A surface looks wrong: pale, untextured, mirrored | `references/11-visual-defect-forensics.md` | `scripts/godot_verify.py` |
| Client acting for another player's body | `assets/templates/net_guard.gd` | `references/05-multiplayer-export-and-testing.md` |
| Save corruption and recovery | `assets/templates/save_rotating.gd` | `references/02-godot4-pitfalls-and-never-list.md` |

## Executable Tools (`scripts/`)

| Script | Usage | Purpose |
| --- | --- | --- |
| `godot_verify.py` (v8) | `python3 scripts/godot_verify.py <project> --strict --skip-headless --check-scripts [--proof-shot <png>] [--proof-bbox x,y,w,h]` | Static rules (legacy APIs, broken `res://`, `.uid` orphans, `.tscn` references, God-files, RPC sender, HUD mouse traps). `--check-scripts` runs `godot --headless --check-only` on every `.gd` (v9). v11 adds Basis handedness, texture resolution and Label3D facing; v12 adds build manifest, label readability, texture scale, missing material, light scope and gate determinism, plus `--proof-shot`. `--skip-visual-checks` restores v6 behaviour. Add `--run-tests` or omit `--skip-headless` for a boot check. |
| `godot_lighting_audit.py` (v10) | `python3 scripts/godot_lighting_audit.py <project> --strict` | Tonemapper, glow threshold, light energy, pure-white lights, shadow budget, shadow bias (`.gd`), runtime light fade (`.gd`), rock roughness (`.gd`, `.tres`/`.tscn`, `.gdshader`). v10 labels every light finding `[scope: scene]` or `[scope: shot-rig]`; a capture-rig preset is an INFO note, never a warning. |
| `godot_proof_crop.py` (v12) | `python3 scripts/godot_proof_crop.py <shot.png> [--bbox x,y,w,h] [--min-fill 0.60] [--json]` | Visual proof rule: the fixed object must fill at least 60 percent of the crop at native resolution. Measures an explicit object box, or estimates the subject as everything not connected to the border colour, and reports NOT ASSESSED when the estimate cannot be trusted. |
| `godot_scene_model.py`, `godot_visual_checks.py` (v12) | imported by `godot_verify.py` and `godot_lighting_audit.py` | `.tscn`/`.tres` node tree and global transforms, and the six new checks as functions. Run them through `godot_verify.py`; they are not separate CLIs. |
| `godot_logic_audit.py` (v9) | `python3 scripts/godot_logic_audit.py <project> --strict` (or `--high-only`) | Rules below. `--strict` fails on HIGH or MEDIUM. `--high-only` is the v8 gate. |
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

### Visual-defect rules (`godot_verify.py`, v11)

| Rule | Severity | Fires when |
| --- | --- | --- |
| `BASIS_DETERMINANT_NEGATIVE` | ERROR | A three-vector `Basis(a, b, c)`, or a same-file helper that builds one, has a negative determinant. The columns are left-handed: every face winds backwards and is culled from outside, so the box reads inside-out, flat and pale. |
| `BASIS_DETERMINANT_ZERO` | ERROR | The determinant is 0: two columns are the same axis, or all three are coplanar. The mesh collapses and its normals are unusable. |
| `BASIS_DETERMINANT_UNKNOWN` | WARN | The sign cannot be decided statically, e.g. three vectors with no known direction, or axes from different transforms. Names the file and line so a human looks, or asserts `determinant() > 0.0` at runtime. |
| `BASIS_CROSS_ORDER` | ERROR | The third axis is the cross product of the other two and the order is inverted: `det(u, v, v x u) <= 0` for any two vectors. This is how the shipped VFX pool template was caught in v11. |
| `TEXTURE_NO_EXTENSION` | ERROR | A `load()`/`preload()`/`raw_tex()` argument is a literal name with no extension. Neither appends one, so it returns null and the surface renders untextured. |
| `TEXTURE_UNRESOLVED` | ERROR | A `res://` texture path does not exist in the project, in a `.gd` or a `.gdshader`. |
| `TEXTURE_RELATIVE_PATH` | ERROR | A texture name with an extension but no `res://` or `user://` prefix. Godot only loads those two. |
| `TEXTURE_DYNAMIC_PATH` | WARN | A load argument is built at runtime (concatenation, format, variable). The string must already carry an extension; guard it with `FileAccess.file_exists()`. |
| `RAW_TEX_NO_EXTENSION` | WARN | A `raw_tex()` argument carries no extension in the source. If it names a file, the fetch returns null; ignore it when the argument is a sampler uniform. |
| `LABEL3D_DOUBLE_SIDED` | WARN | A `Label3D` in a `.tscn`, or one created in a `.gd`, does not set `double_sided = false`. The default true draws the text mirrored from behind. Use `rotation.y = PI` for a label that faces away from the approach. |
| `BUILD_MANIFEST_COMMIT_MISMATCH` | ERROR | `RELEASE_HANDOVER.md` names a commit that is not git HEAD. The export came from another tree, so the build predates every commit after the named one. |
| `BUILD_MANIFEST_NO_COMMIT` | ERROR | The handover exists but carries no commit hash. |
| `BUILD_MANIFEST_MISSING` | WARN | No `RELEASE_HANDOVER.md` at the project root, so an export cannot be tied to a tree. |
| `LABEL3D_DUPLICATE_POSITION` | WARN | Two `Label3D` nodes under the same parent sit within 0.05 m: the glyphs collide and read as one smear. |
| `LABEL3D_MINIFIED` | WARN | `pixel_size * font_size` gives under ~14 px of on-screen glyph height at the scene camera's distance. Reports the implied pixel height, the camera, the distance and the `pixel_size` needed. |
| `TEXTURE_SCALE_LOW` | WARN | A face shows under 1.5 texture repeats (`face_length / repeat_length`), which reads as a flat colour wash. |
| `TEXTURE_SCALE_HIGH` | WARN | A face shows over 40 repeats, which reads as obvious tiling. |
| `MATERIAL_MISSING` | WARN | A `MeshInstance3D` surface has no material: no `material_override`, no mesh `material`, no `surface_material_N`. |
| `MATERIAL_FLAT` | WARN | A `StandardMaterial3D`/`ORMMaterial3D` with no `albedo_texture` and `vertex_color_use_as_albedo` off: one flat colour with no grain. |
| `MATERIAL_UNSET_SAMPLER` | WARN | A `ShaderMaterial` leaves a sampler uniform declared by its shader unset, so the surface samples nothing. |
| `VISUAL_PROOF_LOOSE` | ERROR | `--proof-shot` crop where the object covers under 60 percent of the frame. |
| `LIGHT_SCOPE` | WARN / INFO | A light finding is labelled `[scope: scene]` (lights the player) or `[scope: shot-rig]` (never does). Energy over 8 is a warning only in the scene scope. |
| `GATE_UNSEEDED` | ERROR | A gate script reads generated world state with no explicit seed, or calls `randomize()`: its answer changes run to run. |
| `GATE_SEED_UNPRINTED` | WARN | The gate takes a seed but never prints it, so a failure cannot be reproduced. |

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
| `save_rotating.gd` (v11) | `RotatingSave`, static calls | Atomic write to a temp file, parse it back, rotate three backups, and recover from the newest good one with the damaged file kept aside as `<slot>.corrupt-<unix>` |
| `net_guard.gd` (v11) | `NetGuard` node on the server world root | A client may only act for its own body. The transport sender id decides, never the pid in the payload: `allows(sender_id, claimed_body_id)`, `claim_once()` for one-per-round resources, `reset_run()` |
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
| `11-visual-defect-forensics.md` (v12) | Read the pixel before changing anything: raycast the exact pixel and print the mesh, its scene path, its material and its albedo, and name the light. A chamber needs a ray shell. Worked cases: the inside-out box, the null texture, the mirrored label, the cream slab that was triplanar stretch. The proof rule (60 percent crop) and the determinism gate. Co-op probes must assert the client is in-game; a machine with no GPU must never quote FPS. |
| `non-hero-scenarios.md` | ENet RPC, shaders, atomic saves, seeded regression |

## Tests (`tests/`)

| Command | What it proves | Last result |
| --- | --- | --- |
| `python3 tests/run_check_fixtures.py` (v12) | Every check, v11's three and the seven new ones, fires on a deliberately broken project and stays quiet on the clean twin; the lighting audit labels scope; proof crops pass and fail as they should | 22/22 PASS, no Godot binary needed |
| `python3 tests/run_template_gates.py --godot <path> --require-godot` | Stages `assets/` in a throwaway one-commit project, with a handover that names that commit, and runs gates G1-G5c | PASS on Godot 4.3 |
| `python3 tests/run_scenario_checks.py` | SKILL.md token budget (max 2800, measured by the test's own counter) and that every path SKILL.md names exists | 2708 tokens, all paths resolve |

### Gates (`tests/run_template_gates.py`)

- **G1** `godot_verify.py --strict --skip-headless --check-scripts`: static rules plus a real Godot parse of every `.gd`.
- **G2** `godot_logic_audit.py --strict`
- **G3** `godot_lighting_audit.py --strict`
- **G4** `godot_perf_audit.py --strict`
- **G5** Compiles every `.gdshader` in headless Godot. Known Godot 4.3 headless noise is skipped by an exact match: `ERROR: Parameter "m" is null.` followed by `mesh_get_surface_count`. It is logged for any primitive mesh, even with no material. Any other error fails.
- **G5c** Negative control: a deliberately broken shader must be reported. This proves G5 is live.

Without a Godot binary, G1's parse step and G5 print `NOT ASSESSED` and never `PASS`. `--require-godot` turns that into a failure.

## Version History

### v12
- **Added:** six checks from one build day, in `godot_verify.py` v8 and `godot_visual_checks.py`: build manifest (handover commit against git HEAD), label readability (duplicate positions, minified glyphs), texture scale per face (under 1.5 or over 40 repeats), missing material (no material, flat StandardMaterial3D, unset sampler), light audit scope (`[scope: scene]` against `[scope: shot-rig]`), and gate determinism (a world gate must take, print and honour a seed). With `--proof-shot`, the visual proof rule is the tenth.
- **Added:** `godot_proof_crop.py`, the 60 percent crop rule as a tool: an explicit object box or a border-connected estimate, with NOT ASSESSED when neither can be trusted.
- **Changed:** `godot_lighting_audit.py` is v10 and no longer reports a capture-rig preset light (energy 18, 11) as a playable-scene warning.
- **Added:** `godot_scene_model.py`, a `.tscn`/`.tres` reader with node paths and global transforms, shared by the checks that need positions rather than lines.
- **Changed:** `references/11` gains case 9 (a smooth cream slab was triplanar stretch, not a missing material, with the cheapest-first check order), the proof rule and the determinism gate.
- **Changed:** the fixture runner is `tests/run_check_fixtures.py`, covering all ten checks, both audits and the proof crops; `run_visual_check_fixtures.py` is retired.
- **Fixed (second v12 commit):** the docs claimed a 1500-token SKILL.md budget that nothing measured, while SKILL.md was 2708. The budget is now 2800, measured by `tests/run_scenario_checks.py`, which also fails if this file quotes a different number. `tests/run_template_gates.py` and `tests/run_scenario_checks.py` were referenced here but absent from the repo; both are now real and passing, and the unittest commands that never existed are gone.
- **v13:** `text_report_probe.gd` prints the scene as JSON (nodes, Control rects, camera, lights, player height) so `godot_text_verify.py` can assert on it with no GPU. See `references/12`.
- **Not changed:** the logic, perf and economy audits, the shaders, and the templates.

### v11
- **Added:** `godot_verify.py` v7 with three automatic checks: Basis handedness (negative, zero, undecidable, and cross-product order), texture resolution (missing extension, unresolved `res://`, relative path, dynamic path, `raw_tex` without an extension), and Label3D facing (`double_sided` unset or true). Each one names a file and a line.
- **Fixed:** `mining_vfx_pool_3d.gd` built `Basis(t, n, n.cross(t))`, whose determinant is -1. Every chip in the pool was inside-out. The new check found it on the first run against the shipped templates; the binormal is now `t.cross(n)`.
- **Added:** `references/11-visual-defect-forensics.md`, `assets/templates/net_guard.gd`, `assets/templates/save_rotating.gd`.
- **Added:** `tests/run_visual_check_fixtures.py`, a negative control that stages one deliberately broken project and one clean twin, then proves each new check fires on its defect and stays quiet on the fixed copy. No Godot binary needed.
- **Changed:** SKILL.md survival rules 8-10 are the three checks, and Best Practice 8 is the pixel-first rule.
- **Not changed:** `godot_logic_audit.py`, `godot_lighting_audit.py`, `godot_perf_audit.py`, `godot_economy_sim.py`, the shaders, and the other ten templates.

### v9
- **Fixed:** `cave_atmosphere_controller.gd` failed to parse on Godot 4.3 (`Environment.TONE_MAPPER_AGX` `[4.4+]` does not exist there). It now uses `pick_tonemapper()`. The v8 static gates could not see this.
- **Fixed (in part):** `run_scenario_checks.py` printed "TOKEN BUDGET VERIFIED" at about 3000 tokens against a 1500 max. The v9 fix never reached the public repo, so the claim stayed unmeasured until the v12 second commit, which measures it for real.
- **Fixed:** the v8 logic-audit docstring listed stale-HUD and double-pickup rules that did not exist in the code. They are implemented now.
- **Changed:** `godot_logic_audit.py --strict` and `godot_lighting_audit.py --strict` now fail on MEDIUM and on warnings, matching the "0 errors and 0 warnings" gate. `--high-only` restores the v8 logic gate.
- **Changed:** `godot_verify.py` is v6, with `--check-scripts`. Its report header says v6.
- **Added:** `godot_perf_audit.py`, `godot_economy_sim.py`, `mining_vfx_pool_3d.gd`, `cave_audio_atmosphere.gd`, `coop_ping_and_callout.gd`, `dust_motes_volumetric.gdshader`, `references/10-vfx-audio-and-game-feel-polish.md`, `assets/economy/example_economy.json`, tests, and `tests/run_template_gates.py`.

### v8
Lighting, logic audit, co-op QA, SFX and screenshot tools, 9 templates, 4 shaders, and references 01-09.

## Known Gaps and Scope Limits

- **No gameplay, visual, or audio verification.** Godot was run headless only, to parse scripts, compile shaders, and instantiate templates. Nothing was seen or heard in a running game. Dust motes, cave audio, pings, and the VFX pool still need a playtest.
- **Two-peer RPC routing is untested.** The ping handler was tested single-process. Real routing needs `godot_coop_qa.py` or a manual two-client session.
- **AgX needs Godot 4.4+.** A project pinned to 4.3 gets ACES Filmic from `pick_tonemapper()`. Upgrading the engine is a project decision.
- **Economy model is simplified.** It runs a configurable band count with one shared ore pool, independent yields, no vein depletion, and no deaths. The reference config's thresholds are playbook bands, not measurements; the dead-tier and snowball paths are exercised only by synthetic configs.
- **Perf audit is static.** It counts triangles in `.obj`, `.glb` and `.gltf` (embedded data only). It cannot measure FPS, draw calls, or GPU time, and it does not follow the `invariant_monitor.gd` `.duplicate()` path.
- **Logic heuristics.** Claim guards are accepted when an earlier `if` with a `return` mentions a claim token or the mutated state. Multi-line strings are not parsed. Inner-class methods are not split. HUD writes are matched by widget name across the project.
- **Lighting scope.** The shadow-bias and fade checks cover `.gd` files only. `.tscn` light sections are not checked per node for bias.
- **Doc checks are text checks.** `run_scenario_checks.py` measures SKILL.md against its budget and confirms every reference, template, shader, script and test path SKILL.md names exists. It does not evaluate model behaviour, and its token counter is a word-and-punctuation estimate, not a tokenizer.
- **Not re-run in v9:** `godot_coop_qa.py`, `godot_sfx_gen.py`, `godot_screenshot_qa.py`. They were syntax-checked only.
- **Basis analysis is static and same-file.** Handedness is decided from literal vectors, `Vector3` constants, `Transform3D` basis columns, and cross products of the other two arguments. A helper defined in another file, or a basis built from arithmetic on unknown vectors, degrades to a warning naming its file and line rather than a decision.
- **Texture check reads names, not runtime values.** A path assembled at runtime is a warning, not a resolved file.
- **Label3D check is per node and per script.** It does not follow a `double_sided` set through a shared `LabelSettings` or a theme.
- **`raw_tex` is treated as the project's raw texture fetch.** In Godot 4.3 the shader language has no built-in `raw_tex`; the check matches the call by name in `.gd` and `.gdshader` so it covers whatever loader a project uses. A sampler-uniform argument is a warning, not an error.

## Full command lines (v13)

- Static + real parse: `python3 scripts/godot_verify.py <project> --strict --skip-headless --check-scripts` (set `GODOT_PATH`). v9 runs the checks above and adds `--framebuffer-probe`: a proof crop taken on a box that cannot render is reported as not assessed, never passed (`--skip-visual-checks` restores v6).
- Exact API: `python3 scripts/godot_api_lookup.py build` once per engine, then `python3 scripts/godot_api_lookup.py Node3D.look_at`, `--search look_at`, `Node3D --members`. Signature, defaults, deprecation flags, nearest names on a miss.
- Version truth: `python3 scripts/godot_version_scan.py <project> --strict` hunts post-4.3 code (`Dictionary[` `[4.4+]`, `uid://` `[4.4+]`, AgX `[4.4+]`, `AreaLight3D` `[4.5+]`, `@abstract` `[4.5+]`, Jolt-as-builtin `[4.4+]`); `--md` also refuses an unmarked newer-engine mention in the prose.
- Text verification: `python3 scripts/godot_text_verify.py --probe <project> [--expect /root/Main/HUD=CanvasLayer]`, and `python3 scripts/godot_framebuffer_probe.py` (PASS, BLANK or SKIP; SKIP is not a pass).
- Visual proof crop: `python3 scripts/godot_proof_crop.py <shot.png> [--bbox x,y,w,h] [--min-fill 0.60]`, or `godot_verify.py <project> --proof-shot <shot.png>` to gate a whole run on it.
- Logic, RPC race, reset_run: `python3 scripts/godot_logic_audit.py <project> --strict` (`--high-only` keeps the v8 gate)
- Lighting: `python3 scripts/godot_lighting_audit.py <project> --strict`
- Performance budgets: `python3 scripts/godot_perf_audit.py <project> --strict`
- Economy Monte Carlo: `python3 scripts/godot_economy_sim.py --config assets/economy/example_economy.json --seed 1337 --runs 500 --strict`
- Two-process co-op: `python3 scripts/godot_coop_qa.py <project> [--disconnect-marker "back to the menu"]`
- SFX and screenshots: `python3 scripts/godot_sfx_gen.py <dir>`, `python3 scripts/godot_screenshot_qa.py <project> --out <dir>`
- Skill self-test: `python3 tests/run_check_fixtures.py`, `python3 tests/run_template_gates.py --godot <path>`, `python3 tests/run_scenario_checks.py`, `python3 tests/run_v13_gate_fixtures.py`
- Snippet compile gate: `python3 tests/test_snippets.py` parses every ```gdscript block in this package on a real engine and refuses an unmarked 4.4 example. `--self-test` proves it fails on a broken document.
- Skill lint: `python3 tools/validate_skill.py` (budget, links, script usage blocks, session card, version markers). Trigger evals: `python3 scripts/run_trigger_evals.py --check`, then `--score` a recorded run.
- Blind playtest: `python3 scripts/godot_playtest_kit.py stage . --out /tmp/playtest/g1`, then `brief`, `record`, `compare --strict` (`references/13`).
- Visual score: `python3 scripts/godot_visual_score.py --score scores.json --min-total 72`, or `--compare before.json after.json` (`references/14`).
- Check fixtures: `python3 tests/run_check_fixtures.py` proves every v12 check fires on a deliberately broken project and stays quiet on the clean twin. No Godot binary needed.
