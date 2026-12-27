# Godot Instinct Dev

A skill package for autonomous Godot 4 game development. It guides typed GDScript 2.0 workflows, verification gates, and co-op and lighting playbooks.

Package version: **v12** (skill), with `godot_verify.py` v8 and `godot_lighting_audit.py` v10.

## Contents

- `SKILL.md`: the skill's main workflow and rules.
- `references/`: architecture, Godot pitfalls, multiplayer testing, visual QA, debugging, co-op mining, lighting, polish, and visual-defect forensics.
- `scripts/`: Python tools for verification, screenshot, co-op, economy, logic, performance, audio, lighting and proof-crop checks. `godot_scene_model.py` parses `.tscn`/`.tres` into nodes and global transforms; `godot_visual_checks.py` holds the v12 checks that `godot_verify.py` calls.
- `tests/`: `run_check_fixtures.py` stages one deliberately broken project and one clean twin, and proves every check fires on its defect and stays quiet on the fixed copy.
- `assets/`: reusable Godot templates, shaders, and example economy data.

## Install and run

Copy this folder into a Godot project or a skills directory. Run the helper scripts with `python3`; run the Godot verification gates with Godot 4.3 in headless mode.

```
python3 scripts/godot_verify.py <project> --strict --skip-headless
python3 scripts/godot_lighting_audit.py <project> --strict
python3 scripts/godot_proof_crop.py shots/fixed_crate.png --bbox 420,180,980,700
python3 tests/run_check_fixtures.py
```

## License

No license has been chosen yet. All rights reserved until the author chooses one.
