# 11 - Visual Defect Forensics

A surface that looks wrong has a cause with an address. Find the address before you change anything. This module is the procedure for that, plus the three defects that survived a full green gate run and the rules that would have caught them.

## 1. Read the pixel, do not guess

Do not tune the look, and do not tint materials by category to tell things apart. A tint hides the shading you are trying to diagnose. Instead, take one pixel and interrogate it:

1. **Freeze the frame.** Same camera transform, same light setup, fixed seed. A moving camera turns a defect into an opinion.
2. **Raycast that pixel.** `camera.project_ray_origin(px)` and `project_ray_normal(px)` into `PhysicsDirectSpaceState3D.intersect_ray()`, with `collide_with_areas = true` and `collide_with_bodies = true`.
3. **Print what was hit, by name.** Mesh instance name, `get_path()` (the full scene path), material class (`StandardMaterial3D`, `ORMMaterial3D`, `ShaderMaterial`), and the albedo as it actually is at runtime: `albedo_color`, `albedo_texture.resource_path` (or `<null>`), and for a `ShaderMaterial` the shader path plus every uniform you set.
4. **Name the light that hits it.** For each `Light3D` in the scene: distance to the hit point, energy after its own falloff, and whether a shadow ray from the light to the point is blocked. Print the strongest contributor and the runner-up.

A probe that prints "the wall looks grey" has told you nothing you did not already see. A probe that prints `Crate_A | /root/World/C3/Props/Crate_A | ShaderMaterial res://rock.gdshader | albedo #8a7a68 | lit by OmniLight3D @2.4 m, energy 1.4, shadow on` has told you where to look.

```gdscript
# snippet: skip fragment: a method of the forensics probe class, calling its private helpers
func probe_pixel(px: Vector2) -> void:
	var from: Vector3 = camera.project_ray_origin(px)
	var dir: Vector3 = camera.project_ray_normal(px)
	var query: PhysicsRayQueryParameters3D = PhysicsRayQueryParameters3D.create(from, from + dir * 200.0)
	query.collide_with_areas = true
	query.collide_with_bodies = true
	var hit: Dictionary = camera.get_world_3d().direct_space_state.intersect_ray(query)
	if hit.is_empty():
		print("[probe] pixel ", px, " hit nothing: the camera is looking through a hole or at the sky")
		return
	var node: Node = hit.get("collider") as Node
	var point: Vector3 = hit.get("position", Vector3.ZERO)
	print("[probe] ", node.name, " | ", node.get_path(), " | ", _material_summary(node), " | point ", point)
	for light in _lights():
		var to_light: Vector3 = light.global_position - point
		var blocked: bool = not _light_reaches(light, point)
		print("[probe]   light ", light.name, " d=", snappedf(to_light.length(), 0.01),
			" energy=", light.light_energy, " shadow=", light.shadow_enabled, " blocked=", blocked)
```

## 2. A point sample cannot prove a surface

One ray proves one pixel. A lighting test that samples a handful of points inside a room cannot tell you the room is closed: it never looks at the wall you are not facing. **A chamber needs a ray shell.** Cast N rays from the chamber centre on a Fibonacci sphere and require every one to hit geometry within the chamber radius. Any ray that escapes to infinity is a hole, and a hole is why a chamber reads bright when it should be dark.

```gdscript
# snippet: skip fragment: a method of the forensics probe class, calling its private helpers
func ray_shell(centre: Vector3, radius: float, rays: int) -> int:
	var escapes: int = 0
	for i in range(rays):
		var t: float = (float(i) + 0.5) / float(rays)
		var y: float = 1.0 - 2.0 * t
		var r: float = sqrt(maxf(0.0, 1.0 - y * y))
		var phi: float = float(i) * 2.399963  # golden angle
		var dir: Vector3 = Vector3(cos(phi) * r, y, sin(phi) * r)
		var query: PhysicsRayQueryParameters3D = PhysicsRayQueryParameters3D.create(
			centre, centre + dir * radius * 1.05)
		query.collide_with_areas = false
		var hit: Dictionary = camera.get_world_3d().direct_space_state.intersect_ray(query)
		if hit.is_empty():
			escapes += 1
			print("[shell] ray ", i, " escaped at ", dir)
	return escapes
```

Report `escapes` as a number. Zero escapes is a closed chamber; anything else names the direction of the hole.

## 3. Worked case: the inside-out box

**Symptom.** A whole area looked washed out and pale. Lighting was flat, faces had no shadow of their own, and everything read like it had been lit from inside. Thirty-one gates were green, including parse, RPC, lighting, perf and a walk test.

**Forensics.** The pixel probe hit `Crate_A` at `/root/World/Chambers/C3/Props/Crate_A`, a `ShaderMaterial` on `res://rock.gdshader`, albedo `#8a7a68`, lit by an `OmniLight3D` 2.4 m away at energy 1.4 with shadows on. Every one of those values was correct. The defect was the geometry's handedness.

**Cause.** `Basis(right, up, -fwd)`. The third column was negated, so the determinant was -1. Godot culls back faces, so the camera saw the *inside* of the box lit by the interior light: pale, flat, and shadowless. Nothing failed, because nothing about it is an error.

**Fix.** Drop the negation, or swap two of the three axes. Then make it impossible to ship again: `godot_verify.py` now computes the determinant of every three-vector `Basis()` and fails on a negative one.

```gdscript
# snippet: members right, up, fwd
var basis: Basis = Basis(right, up, -fwd)
assert(basis.determinant() > 0.0)  # a negative determinant is an inside-out box
```

## 4. Worked case: the null texture

**Symptom.** A rock surface rendered flat grey with no grain. Lighting was correct, there was no error in the log, and the material existed.

**Forensics.** The probe printed `albedo_texture = <null>` and `albedo_color = #ffffff` on a material that was supposed to carry a rock texture.

**Cause.** `load("res://textures/rock_color")` and `raw_tex("rock_color")`. Godot does not append an extension, so the call returned null and the surface rendered untextured forever, silently.

**Fix.** Name the file in full (`res://textures/rock_color.png`), and make the failure loud: assert the result is not null, or swap in a visible magenta placeholder so the defect cannot reach a player. `godot_verify.py` now flags extensionless texture names and unresolved `res://` texture paths.

## 5. Worked case: the mirrored label

**Symptom.** A `Label3D` read mirrored when the camera passed it and looked back.

**Cause.** `Label3D.double_sided` defaults to `true`, so the back face is drawn, and text drawn on the back face is mirrored. Nobody had set it.

**Fix.** `double_sided = false`, and if the label must be readable from the far side, turn the node: `rotation.y = PI`. A label that faces away from the approach needs the rotation, not a double-sided material. `godot_verify.py` now warns on every `Label3D` that does not set `double_sided = false`, in `.tscn` and in `.gd`.

## 6. A co-op probe must assert the client is in-game

A probe that measures before the client has spawned reports a false failure: zero bodies, zero meshes, empty state, and a bug report that wastes an hour. Assert the precondition first, print the assertion, and only then measure:

- the peer is connected (`multiplayer.get_peers().size() > 0`),
- the local player node exists, is valid, and is inside the tree,
- the world marker for the current scene exists.

A probe that cannot assert its precondition reports **NOT ASSESSED**, never **FAIL**. A false failure is worse than no measurement, because it sends someone to fix a system that was never broken.

## 7. A machine with no GPU must never quote an FPS number

A headless or virtualised machine has no GPU: it runs a dummy renderer or a software rasteriser, and any frame rate it reports is a number about the harness, not the game. Report **scene cost** instead, from the static audits and the scene tree:

- triangle count, mesh instance count, un-instanced repeats,
- light count and shadow-casting light count,
- particle systems and their budgets,
- per-frame allocations in `_process` / `_physics_process`.

Write `FPS: NOT ASSESSED (no GPU)` in the Handover Card. Quote a frame rate only from a real run on the target hardware, with the hardware named.

## 8. What goes in the Handover Card

| Field | Rule |
| --- | --- |
| Defect | One line, naming the symptom as a player sees it |
| Address | `file:line`, the mesh path, and the material path |
| Evidence | The verbatim probe line, not a summary of it |
| Cause | The mechanism, in one sentence |
| Fix | What changed, and which check now catches it |
| Not assessed | Anything you could not measure, stated plainly |

## 9. Case: a smooth cream slab with a hard edge (check triplanar stretch before a missing material)

**Symptom.** A large flat surface reads as smooth, pale, untextured plastic under a lamp, with a hard edge against the floor. It looks exactly like an untextured `StandardMaterial3D` or a mesh with no material at all.

**What it actually was.** Floor and ramp stone on a triplanar shader with `tex_scale` far too low: the texture repeated every ~6 m, so a 7 m face showed less than one repeat and read as one flat wash. Seen at a grazing angle the projection stretches further still, which is why a *floor* piece looks smoother than a *wall* piece of the same material.

**Order of checks, cheapest first.**
1. Ray the pixel and print the hit's material class. If it is the stone `ShaderMaterial`, a missing material is already ruled out; do not go looking for one.
2. Print the effective material of every mesh whose `material_override` is not the shader: `material_override`, then `get_surface_override_material(0)`, then `mesh.surface_get_material(0)`. A prop can be untextured with an empty `material_override`, and a sweep that only reads `material_override` will miss it.
3. Print the lights within 14 m of the hit with their energy and range. A surface "blown out" by a light nobody named is a real class of defect, but so is a normal lamp on a surface that has no grain.
4. Only then look at the texture scale. If the repeat distance is larger than the face, the face cannot show grain, and the fix is the scale, not the colour.

**Do not** darken the layer palette to compensate. In this case darkening two layers moved the pale surfaces barely at all and broke a contrast gate (camp-to-deep 2.12 against a 2.0 floor) that the palette had already been tuned to pass. A gate going red on a colour change is the gate telling you the palette was right.

**The frame that settles it.** Re-shoot the same camera after the change. Grain visible on the big face = texture scale. No change = something else, and the material and light dumps are where the answer is.
## 10. The proof rule: a fix is not verified until the crop is tight

A frame where the object covers a fifth of the image proves nothing about the object, and that is how a still-broken fix gets reported as verified. The rule:

**A visual fix counts as verified only when a crop of the fixed object, at native resolution, has the object filling at least 60 percent of the frame.**

Native resolution, because a downscaled screenshot hides exactly the grain, the seam and the glyph smear you are trying to see. A tight crop, because at a fifth of the frame a missing texture, a stretched one and a flat one all look the same.

`godot_proof_crop.py` measures it:

```bash
python3 scripts/godot_proof_crop.py shots/fixed_crate.png --bbox 420,180,980,700
python3 scripts/godot_proof_crop.py shots/fixed_crate.png          # estimate from the backdrop
python3 scripts/godot_verify.py <project> --proof-shot shots/fixed_crate.png --proof-bbox 420,180,980,700
```

With `--bbox` the coverage is exact: the object's box against the frame. Without it, the subject is everything not connected to the image border through the border colour, which works for a prop on a flat backdrop or a sky, and reports **NOT ASSESSED** when the frame is one flat colour or the subject merges into the backdrop. An estimate you cannot trust is reported as no measurement, never as a pass.

Report the number in the Handover Card: "object covers 71 percent of the crop, 1440x900, no scaling". A crop under the floor is a failed proof, not a smaller pass.

## 11. A gate that changes its answer is not a gate

**Symptom.** `SKYTEST` passed with layer 1 delta 0.0067, and the same check failed at 0.0289 on the next run. Nothing in the game changed between them. A second test flaked once and passed every run after, and nobody could say which reading was true.

**Cause.** The world generates from a seed, and the gate never passed one, so the world seeded itself. The threshold sits between the two readings, so the gate's answer depended on the seed of the run rather than on the code.

**Why it costs more than the flake.** A gate whose answer moves cannot distinguish a regression from a different world. It trains everyone to re-run a red gate until it goes green, which is the point at which the whole suite stops meaning anything.

**The rule.**

1. Any test or audit that reads generated world state takes an explicit seed.
2. It prints the seed, and every pass and fail line carries it: `seed=1337 FAIL layer1_delta 0.0289`.
3. It refuses to run without a seed, loudly, rather than falling back to the clock. `randomize()` in a gate is the defect, not the default.
4. Re-run a failure with the same seed before you touch the code. If it reproduces, it is a bug; if it does not, the seed was not pinned.

`godot_verify.py` reports `GATE_UNSEEDED` (error) for a gate script that reads generated state with no seed or calls `randomize()`, and `GATE_SEED_UNPRINTED` (warning) when the seed is taken but never printed. Static text cannot prove the seed reaches the generator, so the runtime assertion stays yours to write.
