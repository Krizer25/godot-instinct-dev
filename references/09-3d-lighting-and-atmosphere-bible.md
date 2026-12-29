# 09 - Professional 3D Lighting & Atmosphere Bible (Godot 4.3+ Forward+)

What separates amateur 3D game lighting from studio-grade professional lighting (*Deep Rock Galactic*, *Subnautica*, *Firewatch*) is **not** cranking up light brightness — it is **color temperature contrast, optical lens shape, indirect light bounce, and controlled tonemapping**.

Run `python3 scripts/godot_lighting_audit.py . --strict` to catch amateur lighting traps automatically.

## 1. The 5 Pillars of Professional Godot 4 Lighting

### Pillar 1: Filmic Tonemapper (AgX on Godot 4.4+, ACES Filmic on 4.3) — Never Linear
Default `TONE_MAPPER_LINEAR` clips bright warm lanterns and glowing ore into ugly flat white/neon yellow.
- `[4.4+]` `Environment.TONE_MAPPER_AGX` exists only in **Godot 4.4+**. A literal reference to it fails to parse on 4.3 and breaks the whole script (found in v8's `cave_atmosphere_controller.gd`). Pick it at runtime instead: `env.tonemap_mode = pick_tonemapper()` where `pick_tonemapper()` returns `ClassDB.class_get_integer_constant("Environment", "TONE_MAPPER_AGX")` when `ClassDB.class_has_integer_constant("Environment", "TONE_MAPPER_AGX")` is true, else `Environment.TONE_MAPPER_ACES`. The project's pinned engine decides which one you get: 4.3 gets ACES, 4.4+ gets AgX.
- Set `tonemap_exposure = 1.02`, `tonemap_white = 6.0`.
- Add subtle filmic color grading: `adjustment_enabled = true`, `adjustment_contrast = 1.06`, `adjustment_saturation = 1.06`.
- Set `glow_hdr_threshold = 1.15` (never `< 1.0`), `glow_intensity = 0.42`, `glow_bloom = 0.07`, `glow_blend_mode = GLOW_BLEND_MODE_SOFTLIGHT`. Only emissive ore (`EMISSION > 1.2`) and lamp bulbs should bloom.

### Pillar 2: Warm-Key vs. Cool-Shadow Color Temperature (Never Pure White)
Pure `Color(1, 1, 1)` lights look synthetic and flat. Always pair **warm key lights** against **cool shadow/ambient floors**:

| Light Role | Kelvin Equivalent | Godot `Color(...)` | Where to Use |
| --- | --- | --- | --- |
| Carbide / Oil Lantern (Full) | ~2800K | `Color(1.0, 0.87, 0.68)` | Player primary `SpotLight3D` + fill |
| Industrial Lift / Yard Lamp | ~2500K | `Color(1.0, 0.80, 0.48)` | Safe hubs, lift cage, tool rack |
| Low-Fuel Wick Warning | ~2000K | `Color(1.0, 0.58, 0.22)` | `< 22%` lamp fuel |
| Critical Ember / Heart Core | ~1500K | `Color(1.0, 0.28, 0.08)` | `< 8%` fuel, deep-cave core |
| Shallow Cave Shadow Floor | Cool Slate | `Color(0.10, 0.13, 0.18)` @ `0.13` | `ambient_light_color` in shallow layers |
| Mid Cave Shadow Floor | Damp Teal | `Color(0.07, 0.13, 0.17)` @ `0.10` | `ambient_light_color` in mid-depth layers |
| Deep Cave Shadow Floor | Deep Indigo | `Color(0.06, 0.075, 0.14)` @ `0.075` | `ambient_light_color` in deep layers |

### Pillar 3: Optical Lens Cookies (`light_projector`) & Practical Fixtures
- A naked `SpotLight3D` projects a sterile geometric circle. `assets/templates/lantern_rig_3d.gd` generates a procedural frosted-glass + subtle lantern-cage `light_projector` texture so beams have realistic optical hot cores and soft feathered edges.
- Never float an invisible `OmniLight3D` in midair. Always pair world lights with a visible glowing bulb/cage mesh using `assets/templates/practical_light_fixture.gd`.

### Pillar 4: Indirect Colored Bounce (SSIL) + Crevice Grounding (SSAO) + Volumetric Cones
- **SSIL (`ssil_enabled = true`, `radius = 4.0`, `intensity = 0.85`)**: Makes warm player lanterns and glowing ore veins bounce real colored light onto nearby cave walls and teammates. This is the single biggest "AAA leap" in Godot 4 Forward+.
- **SSAO (`ssao_enabled = true`, `radius = 1.25`, `intensity = 1.45`)**: Grounds rock seams, stairs, crates, and pillars so geometry never looks like it is floating.
- **Volumetric Fog (`volumetric_fog_enabled = true`, `anisotropy = 0.58`)**: Gives tangible light beams through dusty cave air when paired with `light_volumetric_fog_energy = 1.35` on player lanterns.

### Pillar 5: Distance-Fade LODs & Co-op Shadow Budget
- **Shadow cap**: Keep active shadow-casting lights in view `<= 4` (local player + 3 nearest teammates; disable shadows on teammates `> 18m` away via `LanternRig3D.set_shadow_budget_enabled(false)`).
- **Smooth `distance_fade`**: Set `distance_fade_enabled = true`, `distance_fade_begin = 22.0`, `distance_fade_shadow = 14.0`, `distance_fade_length = 8.0` on all world fixtures and remote player lights.
- **Shadow acne & wall-leak guard**: `shadow_bias = 0.035`, `shadow_normal_bias = 1.25`, `shadow_blur = 1.5`, and ensure cave walls are `>= 0.4m` thick.
- **Scalable Quality Tiers (`CaveAtmosphereController.apply_quality_tier`)**:
  - `LOW`: AgX + Exponential Fog + HDR Bloom (no SSAO/SSIL/Volumetric).
  - `MEDIUM`: + SSAO.
  - `HIGH` (choose for the target hardware and performance budget): + SSIL + Volumetric Fog (`length = 32m`).
  - `ULTRA`: + Volumetric Fog (`length = 42m`) + 4096 shadow atlas.

## 2. Visual Lighting QA Checklist (4 Mandatory Screenshots)

Capture screenshots via `scripts/godot_screenshot_qa.py` and verify:
1. **1m from a rock wall**: Textured warm rock with zero pure-white AgX blowout and no shadow acne stripes.
2. **20m tunnel view**: Smooth warm-lantern-to-cool-fog depth gradient (not muddy gray, not hard black wall cutout).
3. **Beside a glowing ore vein**: Visible colored bounce on adjacent rock (SSIL) + subtle bloom halo without washing out the frame.
4. **Co-op chamber**: Overlapping lanterns look cohesive, distant fixtures fade smoothly, and frame time stays `< 16.6ms` (60+ FPS).
