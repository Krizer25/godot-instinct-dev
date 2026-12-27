#!/usr/bin/env python3
"""Negative controls for the v7 visual-defect checks.

Each fixture is a throwaway Godot project holding exactly one defect, plus a
clean twin that holds none. The point is the same one the skill makes about
shader gates: a check that has never caught its own defect is not a check, and
a check that fires on the fixed version is worse than no check at all.

Run from the skill root:

    python3 tests/run_visual_check_fixtures.py

No Godot binary is needed. These fixtures are only ever read by
godot_verify.py's static checks, so the shader text is never compiled.
"""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
VERIFY = SKILL_ROOT / "scripts" / "godot_verify.py"

PROJECT_GODOT = """config_version=5

[application]
config/name="Visual Fixture"
run/main_scene="res://scenes/main.tscn"
"""

MAIN_TSCN = """[gd_scene load_steps=1 format=3]

[node name="Main" type="Node3D"]
"""

BROKEN_PLAYER = '''extends Node3D
## Defect 1: the third axis is negated, so the basis is inside-out.


func _make_box() -> Basis:
	var right: Vector3 = transform.basis.x
	var up: Vector3 = transform.basis.y
	var fwd: Vector3 = transform.basis.z
	return Basis(right, up, -fwd)
'''

CLEAN_PLAYER = '''extends Node3D
## The same box, right-handed: the third axis is used as it comes.


func _make_box() -> Basis:
	var right: Vector3 = transform.basis.x
	var up: Vector3 = transform.basis.y
	var fwd: Vector3 = transform.basis.z
	return Basis(right, up, fwd)
'''

BROKEN_LOADER = '''extends Node
## Defect 2: no extension. Godot does not append one.


func _load_wall() -> void:
	var tex: Texture2D = load("res://textures/rock_color")
	print(tex)
'''

CLEAN_LOADER = '''extends Node
## The same load, with the file name spelled out.


func _load_wall() -> void:
	var tex: Texture2D = load("res://textures/rock_color.png")
	print(tex)
'''

BROKEN_SHADER = """shader_type spatial;
// Defect 2 (shader side): the fetch is handed a bare name.
uniform sampler2D albedo_tex;

void fragment() {
	ALBEDO = raw_tex("rock_color").rgb;
}
"""

CLEAN_SHADER = """shader_type spatial;
// The same fetch, with the file named in full.
uniform sampler2D albedo_tex;

void fragment() {
	ALBEDO = texture(albedo_tex, UV).rgb;
}
"""

BROKEN_LABEL = """[gd_scene load_steps=1 format=3]

[node name="Sign" type="Label3D"]
text = "Deep Level"
"""

CLEAN_LABEL = """[gd_scene load_steps=1 format=3]

[node name="Sign" type="Label3D"]
text = "Deep Level"
double_sided = false
rotation = Vector3(0, 3.14159, 0)
"""

PNG_BYTES = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d4944415478da63f8cfc0f01f00050001ffabce36890000000049454e44ae426082"
)


def stage(root: Path, player: str, loader: str, shader: str, label: str) -> Path:
    project = root / "project"
    (project / "scenes").mkdir(parents=True)
    (project / "textures").mkdir(parents=True)
    (project / "project.godot").write_text(PROJECT_GODOT, encoding="utf-8")
    (project / "scenes" / "main.tscn").write_text(MAIN_TSCN, encoding="utf-8")
    (project / "player.gd").write_text(player, encoding="utf-8")
    (project / "loader.gd").write_text(loader, encoding="utf-8")
    (project / "wall.gdshader").write_text(shader, encoding="utf-8")
    (project / "sign.tscn").write_text(label, encoding="utf-8")
    (project / "textures" / "rock_color.png").write_bytes(PNG_BYTES)
    return project


def run_verify(project: Path) -> tuple:
    proc = subprocess.run(
        [sys.executable, str(VERIFY), str(project), "--skip-headless"],
        capture_output=True, text=True,
    )
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="godot-visual-fixture-"))
    failures = []
    try:
        broken = stage(tmp / "broken", BROKEN_PLAYER, BROKEN_LOADER, BROKEN_SHADER, BROKEN_LABEL)
        clean = stage(tmp / "clean", CLEAN_PLAYER, CLEAN_LOADER, CLEAN_SHADER, CLEAN_LABEL)

        print("=== FIXTURE A: one defect of each kind, expect three findings ===")
        broken_code, broken_out = run_verify(broken)
        print(broken_out)
        print()

        print("=== FIXTURE B: the same project with all three fixed, expect silence ===")
        clean_code, clean_out = run_verify(clean)
        print(clean_out)
        print()

        checks = [
            ("basis determinant fires on player.gd", "player.gd:9" in broken_out and "negative determinant" in broken_out),
            ("texture extension fires on wall.gdshader", "wall.gdshader:6" in broken_out and "no extension" in broken_out),
            ("texture extension fires on loader.gd", "loader.gd:6" in broken_out and "no extension" in broken_out),
            ("label facing fires on sign.tscn", "sign.tscn:3" in broken_out and "double_sided" in broken_out),
            ("broken fixture exits non-zero", broken_code == 1),
            ("clean fixture reports zero errors", "0 error(s)" in clean_out),
            ("clean fixture reports zero warnings", "0 warning(s)" in clean_out),
            ("clean fixture exits zero", clean_code == 0),
        ]
        for label, ok in checks:
            print(f"[{'PASS' if ok else 'FAIL'}] {label}")
            if not ok:
                failures.append(label)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    if failures:
        print(f"\n{len(failures)} fixture check(s) failed: {', '.join(failures)}")
        return 1
    print("\nAll visual-defect fixture checks passed: each new check caught its own defect and stayed quiet on the fixed copy.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
