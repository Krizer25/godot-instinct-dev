# 12 - Verification Without a Screen

A screenshot is the most expensive proof in this skill and the least portable.
`godot_proof_crop.py` needs a crop at native resolution, `godot_screenshot_qa.py`
needs a frame, and a box with no GPU produces a flat image and a successful exit
code. This is the layer underneath them: the scene already knows everything a
screenshot would be used to prove, and it will say it as text.

## The ladder, cheapest first

1. **Static** - `godot_verify.py --skip-headless`, `godot_version_scan.py`. Seconds, no engine.
2. **Parse** - `godot_verify.py --check-scripts`, `tests/test_snippets.py`. Needs a binary, no GPU.
3. **Text assertions** - `godot_text_verify.py --probe`. Needs a binary, no GPU, no frame.
4. **Rendered frame** - `godot_proof_crop.py`, `godot_screenshot_qa.py`. Needs a working framebuffer.
5. **Human** - the 2-minute playtest, or `references/13`'s blind player.

Each rung fails before the next one runs, so the expensive rung never gets asked
to catch what a cheap one could have.

## Prove the box can render before you trust a frame

```bash
python3 scripts/godot_framebuffer_probe.py          # PASS, BLANK or SKIP
python3 scripts/godot_verify.py . --proof-shot shots/fix.png --framebuffer-probe
```

The probe draws a 64x64 two-colour fixture and reads the pixels back. A dummy
renderer returns one colour; that is `BLANK`, and a proof crop taken on a `BLANK`
or `SKIP` box is reported as not assessed instead of passed. This is the rule in
`references/11` §7 ("a machine with no GPU must never quote an FPS number") as a
tool rather than a sentence.

`SKIP` is not a pass. It exits 3, and the line says what is unknown.

## Assert on the scene, not the image

```bash
godot --headless --path . -s res://.instinct_text_probe.gd -- --out=/tmp/r.json
python3 scripts/godot_text_verify.py --report /tmp/r.json \
    --expect /root/Main/HUD=CanvasLayer --fail-on DebugLabel
```

Or let the verifier stage and run the probe itself:

```bash
python3 scripts/godot_text_verify.py --probe . --scene res://scenes/main.tscn --require-player
```

What the report carries, and what the verifier fails on:

| Field | Fails when |
| --- | --- |
| `nodes[].rect` for visible Controls | width or height is zero, or the rect misses the viewport |
| `nodes[].mouse_filter` | two interactive Controls overlap more than 40 percent (warning) |
| `cameras`, `current_camera` | 3D geometry exists with no camera (warning) |
| `lights_3d`, `has_world_environment` | geometry with no light and no environment: everything renders flat |
| `player.in_frustum` | the player is outside the current camera |
| `player.position` vs `ground.y` | the player is more than 0.05 m under the floor |
| `nodes[].path` + `class` | a `--expect path=Class` does not hold, or `--fail-on Name` exists |

Node paths in assertions must come from the report, never from memory: the point
of dumping the tree first is that you assert on names that exist.

## What this layer cannot do

- It cannot see colour, shading, or whether a texture resolved. Those stay with the pixel gates.
- Layout in a headless run comes from the project's configured viewport size, not the player's window.
- `ground` is the first node whose name contains ground, floor or terrain. A project that names it something else gets no below-floor check, and the verifier says so by omission rather than by guessing.
- Physics is not stepped, so nothing here tests collision or movement. `physical_walk_test.gd` does that.

Godot 4.3 note: the probe uses `SceneTree`, `Control.get_global_rect()`,
`Camera3D.is_position_in_frustum()` and `Image.save_png()`, all present in 4.3.
Nothing in this layer needs a newer engine.
