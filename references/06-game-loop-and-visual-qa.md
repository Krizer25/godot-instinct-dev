# 06 - Autonomous Game Loop, Instinct VM QA, and Handover Card

This module powers Instinct's iterative improvement engine and bridges the gap between automated tests and real human play.

## 1. Leveraging Instinct's Linux VM and Godot MCP

- **If Godot MCP is connected**: Inspect scene trees, run projects, pull live debug logs, and capture viewport screenshots directly.
- **If running via CLI**:
  - Run `python3 scripts/godot_verify.py . --strict`.
  - Run seeded headless tests (`godot --headless --path . -s res://tests/run_tests.gd`) and scan stdout/stderr for any `ERROR:` / `SCRIPT ERROR:` / `USER ERROR:`.
  - Capture screenshots on Linux via desktop display or `xvfb-run -a godot --path . -- --screenshot-tour`.

## 2. The Iterative Game Loop Protocol

After Pass 0 (first playable vertical slice), run focused passes up to the active Effort Tier (`Quick Play`: 3, `Arcade`: 8, `Overdrive`: 16):

1. **Hypothesize**: Pick ONE concrete weakness.
2. **Modify**: Make ONE complete, self-contained change (never 5 half-done edits at once).
3. **Verify + Seeded Regression**: Run `godot_verify.py --strict` and replay `REGRESSION_SEED = 1337`.
4. **Judge (Keep or Revert)**: Keep only measurable improvements; revert regressions immediately.
5. **Log**: Record the pass in `GAME_LOOP_JOURNAL.md`.

## 3. Battle-Tested Runtime Traps (What Unit Tests Miss)

Explicitly audit these five real-world failure modes before handoff:

1. **Mouse-Eating UI Overlays**: Any `ColorRect`, `TextureRect`, or transparent `Control` overlay in HUD must have `mouse_filter = Control.MOUSE_FILTER_IGNORE` (`2`), or mouse-look will freeze.
2. **Stale HUD Labels**: Verify every HUD counter (fuel, HP, carry load, score) updates live on signals/changes, not only once in `_ready()`.
3. **3D Camera Wall-Clipping**: Use `SpringArm3D` masked to the `world` collision layer so stairs and narrow corridors never push the camera outside geometry.
4. **Looping / Overlapping Footstep Audio**: Never trigger a multi-second walking audio clip on every step; slice into short one-shot clips in an `AudioStreamRandomizer` or pooled bank.
5. **Respawn / Out-of-Bounds Loops**: Respawning on the exact edge where a player fell creates an infinite fall loop; respawn at a verified safe anchor with cleared velocity.

## 4. Visual Anti-Slop Rubric (Agent Eyes)

Score captured screenshots on 5 criteria:

1. **Silhouette & Contrast**: Player, enemies, veins, and hazards readable in 0.5 seconds.
2. **Typography & HUD**: Crisp text, safe edge padding, tabular numbers, zero playfield overlap.
3. **Palette Cohesion**: Deliberate 3-5 color palette per biome/layer, never default raw RGB.
4. **Depth & Grounding**: Contact shadows, fog/lighting depth, clear foreground/background separation.
5. **Identity**: Title screen and play space immediately communicate mood and controls.

## 5. Mandatory Handover Card + 2-Minute Human Playtest Script

Automated tests do not play the game. End every build with an honest Handover Card AND 3 concrete checks for the human tester:

```markdown
## Handover Card - <Game Title>

- **Run Command**: `godot --path .`
- **Controls**: WASD Move | Mouse Look | E Interact | Esc Pause | R Restart
- **Automated Checks**:
  - `godot_verify.py --strict`: PASS (0 errors, 0 warnings)
  - Seeded Headless Tests (`REGRESSION_SEED = 1337`): PASS (X/X assertions, 0 error logs)
  - Physical Walkability Test: PASS (all doorways/pockets traversed by CharacterBody)
  - Two-Process Co-op QA (Host + Client + Host Disconnect): PASS / N/A

### Requirement Status
- [BUILT] ...
- [MISSING] ...
- [BROKEN] ...
- [NOT ASSESSED] ...

### 2-Minute Human Playtest Script (Check These First)
1. **Controls & Camera**: Move, look around, and walk into tight stairs/corners - verify mouse never freezes and camera never clips through walls.
2. **Core Loop & HUD**: Perform the main action and watch HUD numbers, audio cues, and feedback update live.
3. **Edge & Restart**: Trigger failure/restart (and host disconnect if co-op) - verify clean recovery with zero stuck state.

**Playtest Status**: Not yet played by a person.
```
