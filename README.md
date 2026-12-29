# Godot Instinct Dev

A skill package for autonomous Godot 4 game development. It guides typed GDScript 2.0 workflows, verification gates, and co-op and lighting playbooks.

Package version: **v13** (skill), with `godot_verify.py` v9 and `godot_lighting_audit.py` v10.

## Contents

- `SKILL.md`: the skill's main workflow and rules.
- `SESSION_CARD.md`: the 3 KB slice that has to survive a compaction (situation -> file, and the red flags). `tools/session_card.py --print` slices it.
- `references/`: architecture, Godot pitfalls, multiplayer testing, visual QA, debugging, co-op mining, lighting, polish, and visual-defect forensics.
- `scripts/`: Python tools for verification, screenshot, co-op, economy, logic, performance, audio, lighting and proof-crop checks. `godot_scene_model.py` parses `.tscn`/`.tres` into nodes and global transforms; `godot_visual_checks.py` holds the v12 checks that `godot_verify.py` calls. v13 adds:
  - `godot_api_lookup.py`: exact signatures from the installed engine's `extension_api.json`
  - `godot_version_scan.py`: the rules table for symbols newer than the pinned 4.3
  - `godot_text_verify.py`: assertions on a running scene from JSON, no GPU needed
  - `godot_framebuffer_probe.py`: prove the box can render before trusting a frame
  - `run_trigger_evals.py`: check and score the trigger eval set
  - `godot_playtest_kit.py`: stage, brief and record a blind playtest
  - `godot_visual_score.py`: 48 named receptors, 0-2 each, 96 total
- `tools/`: `validate_skill.py` (budget, links, script contracts, version markers) and `session_card.py`.
- `evals/`: `triggers.json`, 42 prompts across should, near-miss, combo and none.
- `tests/`: `run_check_fixtures.py` stages one deliberately broken project and one clean twin, and proves every check fires on its defect and stays quiet on the fixed copy. `run_v13_gate_fixtures.py` does the same for the ten v13 gates. `test_snippets.py` parses every `gdscript` block in this package (and proves its own harness fails on a broken document).
- `assets/`: reusable Godot templates, shaders, and example economy data.
- `ATTRIBUTION.md`: which technique came from which project, under which licence, and what was taken.

## Install and run

Copy this folder into a Godot project or a skills directory. Run the helper scripts with `python3`; run the Godot verification gates with Godot 4.3 in headless mode.

```
python3 scripts/godot_verify.py <project> --strict --skip-headless --check-scripts
python3 scripts/godot_api_lookup.py build            # once per engine, needs GODOT_PATH
python3 scripts/godot_api_lookup.py Node3D.look_at
python3 scripts/godot_version_scan.py <project> --strict
python3 scripts/godot_text_verify.py --probe <project>
python3 scripts/godot_framebuffer_probe.py
python3 scripts/godot_lighting_audit.py <project> --strict
python3 scripts/godot_proof_crop.py shots/fixed_crate.png --bbox 420,180,980,700
```

The package's own gates, none of which need a Godot binary:

```
python3 tools/validate_skill.py
python3 tests/run_check_fixtures.py
python3 tests/run_v13_gate_fixtures.py
python3 tests/test_snippets.py            # static pass; add GODOT_PATH for the compile pass
python3 scripts/run_trigger_evals.py --check
```

## License

No license has been chosen yet. All rights reserved until the author chooses one.

`ATTRIBUTION.md` records the provenance of every technique adapted from another
project, with its licence and the notices those licences require. It grants no
rights in this package.
