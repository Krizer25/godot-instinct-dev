#!/usr/bin/env python3
"""Negative controls for the nine v12 checks (v11's three plus six new ones).

Each fixture is a throwaway Godot project holding exactly one defect of each
kind, plus a clean twin that holds none. The point is the one the skill makes
about shader gates: a check that has never caught its own defect is not a check,
and a check that fires on the fixed version is worse than no check at all.

Run from the skill root:

    python3 tests/run_check_fixtures.py

No Godot binary is needed. These fixtures are only ever read by godot_verify.py
and godot_lighting_audit.py's static checks, so no shader is compiled.

Usage:
    python3 tests/run_check_fixtures.py
"""

import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = SKILL_ROOT / "scripts"
VERIFY = SCRIPTS / "godot_verify.py"
LIGHTING = SCRIPTS / "godot_lighting_audit.py"
PROOF = SCRIPTS / "godot_proof_crop.py"

PROJECT_GODOT = """config_version=5

[application]
config/name="Visual Fixture"
run/main_scene="res://scenes/main.tscn"

[display]
window/size/viewport_width=2048
window/size/viewport_height=1152
"""

BROKEN_PLAYER = '''extends Node3D
## Defect: the third axis is negated, so the basis is inside-out.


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
## Defect: no extension. Godot does not append one.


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
// Defect: the fetch is handed a bare name, and tex_scale 0.16 gives under one
// repeat across a 7 m face.
uniform sampler2D albedo_tex;
uniform float tex_scale = 0.16;

void fragment() {
	ALBEDO = raw_tex("rock_color").rgb;
}
"""

CLEAN_SHADER = """shader_type spatial;
// The same fetch, with the file named in full and a scale that tiles a 7 m face.
uniform sampler2D albedo_tex;
uniform float tex_scale = 0.4;

void fragment() {
	ALBEDO = texture(albedo_tex, UV).rgb;
}
"""

BROKEN_SIGN = """[gd_scene load_steps=1 format=3]

[node name="Sign" type="Label3D"]
text = "Deep Level"
"""

CLEAN_SIGN = """[gd_scene load_steps=1 format=3]

[node name="Sign" type="Label3D"]
text = "Deep Level"
double_sided = false
rotation = Vector3(0, 3.14159, 0)
"""

# The main scene. Every node here is one defect in the broken copy and one fix in
# the clean copy: label collisions, a label that minifies, a 7 m face under a
# low tex_scale, three kinds of missing material, a shot-rig light and a scene
# light, and a camera to measure the label against.
BROKEN_MAIN = """[gd_scene load_steps=8 format=3]

[ext_resource type="ShaderMaterial" path="res://wall_material.tres" id="mat_wall"]
[ext_resource type="ShaderMaterial" path="res://slab_material.tres" id="mat_unset"]
[ext_resource type="Texture2D" path="res://textures/rock_color.png" id="tex_rock"]

[sub_resource type="BoxMesh" id="BoxMesh_wall"]
size = Vector3(7, 4, 7)

[sub_resource type="BoxMesh" id="BoxMesh_slab"]
size = Vector3(2, 2, 2)

[sub_resource type="StandardMaterial3D" id="StandardMaterial3D_flat"]
albedo_color = Color(0.82, 0.78, 0.7, 1)

[node name="Main" type="Node3D"]

[node name="Cam" type="Camera3D" parent="."]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 1.6, 6)

[node name="Sign_A" type="Label3D" parent="."]
text = "Deep Level"
double_sided = false

[node name="Sign_B" type="Label3D" parent="."]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 0.01, 0, 0)
text = "Deep Level"
double_sided = false

[node name="Far_Sign" type="Label3D" parent="."]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 20, 0)
text = "Lamp Oil"
pixel_size = 0.0005
double_sided = false

[node name="Wall_C" type="MeshInstance3D" parent="."]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 4, 2, -8)
mesh = SubResource("BoxMesh_wall")
material_override = ExtResource("mat_wall")

[node name="Bare_Slab" type="MeshInstance3D" parent="."]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, -4, 1, -8)
mesh = SubResource("BoxMesh_slab")

[node name="Flat_Mat" type="MeshInstance3D" parent="."]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, -8, 1, -8)
mesh = SubResource("BoxMesh_slab")
material_override = SubResource("StandardMaterial3D_flat")

[node name="Unset_Sampler" type="MeshInstance3D" parent="."]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 8, 1, -8)
mesh = SubResource("BoxMesh_slab")
material_override = ExtResource("mat_unset")

[node name="ShotRig" type="Node3D" parent="."]

[node name="ShotKey" type="OmniLight3D" parent="ShotRig"]
light_energy = 18.0

[node name="ShotFill" type="OmniLight3D" parent="ShotRig"]
light_energy = 11.0

[node name="Lamp" type="OmniLight3D" parent="."]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 2.5, 0)
light_energy = 18.0
"""

CLEAN_MAIN = """[gd_scene load_steps=8 format=3]

[ext_resource type="ShaderMaterial" path="res://wall_material.tres" id="mat_wall"]
[ext_resource type="ShaderMaterial" path="res://slab_material.tres" id="mat_unset"]
[ext_resource type="Texture2D" path="res://textures/rock_color.png" id="tex_rock"]

[sub_resource type="BoxMesh" id="BoxMesh_wall"]
size = Vector3(7, 4, 7)

[sub_resource type="BoxMesh" id="BoxMesh_slab"]
size = Vector3(2, 2, 2)

[sub_resource type="StandardMaterial3D" id="StandardMaterial3D_flat"]
albedo_color = Color(0.82, 0.78, 0.7, 1)
albedo_texture = ExtResource("tex_rock")
uv1_scale = Vector3(2, 2, 1)

[node name="Main" type="Node3D"]

[node name="Cam" type="Camera3D" parent="."]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 1.6, 6)

[node name="Sign_A" type="Label3D" parent="."]
text = "Deep Level"
pixel_size = 0.01
double_sided = false

[node name="Sign_B" type="Label3D" parent="."]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 0.5, 0, 0)
text = "Lamp Oil"
pixel_size = 0.01
double_sided = false

[node name="Wall_C" type="MeshInstance3D" parent="."]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 4, 2, -8)
mesh = SubResource("BoxMesh_wall")
material_override = ExtResource("mat_wall")

[node name="Bare_Slab" type="MeshInstance3D" parent="."]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, -4, 1, -8)
mesh = SubResource("BoxMesh_slab")
material_override = ExtResource("mat_unset")

[node name="Flat_Mat" type="MeshInstance3D" parent="."]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, -8, 1, -8)
mesh = SubResource("BoxMesh_slab")
material_override = SubResource("StandardMaterial3D_flat")

[node name="ShotRig" type="Node3D" parent="."]

[node name="ShotKey" type="OmniLight3D" parent="ShotRig"]
light_energy = 18.0

[node name="ShotFill" type="OmniLight3D" parent="ShotRig"]
light_energy = 11.0

[node name="Lamp" type="OmniLight3D" parent="."]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 2.5, 0)
light_energy = 2.0
"""

BROKEN_WALL_MATERIAL = """[gd_resource type="ShaderMaterial" load_steps=2 format=3]

[ext_resource type="Shader" path="res://wall.gdshader" id="shader_wall"]

[resource]
shader = ExtResource("shader_wall")
shader_parameter/tex_scale = 0.16
"""

CLEAN_WALL_MATERIAL = """[gd_resource type="ShaderMaterial" load_steps=3 format=3]

[ext_resource type="Shader" path="res://wall.gdshader" id="shader_wall"]
[ext_resource type="Texture2D" path="res://textures/rock_color.png" id="tex_rock"]

[resource]
shader = ExtResource("shader_wall")
shader_parameter/albedo_tex = ExtResource("tex_rock")
shader_parameter/tex_scale = 0.4
"""

# The slab material leaves its sampler uniform unset in the broken copy.
BROKEN_SLAB_MATERIAL = """[gd_resource type="ShaderMaterial" load_steps=2 format=3]

[ext_resource type="Shader" path="res://wall.gdshader" id="shader_wall"]

[resource]
shader = ExtResource("shader_wall")
shader_parameter/tex_scale = 0.4
"""

CLEAN_SLAB_MATERIAL = """[gd_resource type="ShaderMaterial" load_steps=3 format=3]

[ext_resource type="Shader" path="res://wall.gdshader" id="shader_wall"]
[ext_resource type="Texture2D" path="res://textures/rock_color.png" id="tex_rock"]

[resource]
shader = ExtResource("shader_wall")
shader_parameter/albedo_tex = ExtResource("tex_rock")
shader_parameter/tex_scale = 1.0
"""

BROKEN_GATE = '''extends SceneTree
## Defect: the world seeds itself, so the same gate answers differently each run.


func _init() -> void:
	var rng: RandomNumberGenerator = RandomNumberGenerator.new()
	rng.randomize()
	var delta: float = rng.randf_range(0.0, 0.04)
	print("layer 1 delta ", delta)
	if delta > 0.02:
		print("FAIL layer1_delta")
	else:
		print("PASS layer1_delta")
'''

CLEAN_GATE = '''extends SceneTree
## Pinned seed: the gate refuses to run without one and prints the seed it used.

const SEED_DEFAULT: int = 1337


func _init() -> void:
	var seed: int = _read_seed()
	if seed < 0:
		return
	print("seed=", seed)
	var rng: RandomNumberGenerator = RandomNumberGenerator.new()
	rng.seed = seed
	var delta: float = rng.randf_range(0.0, 0.04)
	print("seed=", seed, " layer 1 delta ", delta)
	if delta > 0.02:
		print("seed=", seed, " FAIL layer1_delta")
	else:
		print("seed=", seed, " PASS layer1_delta")


func _read_seed() -> int:
	for arg in OS.get_cmdline_user_args():
		if arg.begins_with("--seed="):
			return int(arg.split("=")[1])
	push_error("refusing to run without --seed: a world gate with no seed changes its answer run to run")
	return -1
'''

PNG_BYTES = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d4944415478da63f8cfc0f01f00050001ffabce36890000000049454e44ae426082"
)


def write_png(path: Path, width: int, height: int, background, subject, box) -> None:
    """Write an 8-bit RGB PNG with one solid subject rectangle on a flat backdrop."""
    bx, by, bw, bh = box
    rows = []
    for y in range(height):
        row = bytearray()
        for x in range(width):
            inside = bx <= x < bx + bw and by <= y < by + bh
            row += bytes(subject if inside else background)
        rows.append(bytes(row))
    raw = b"".join(b"\x00" + row for row in rows)

    def chunk(tag: bytes, body: bytes) -> bytes:
        return (struct.pack(">I", len(body)) + tag + body
                + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
                     + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def git(args, cwd: Path) -> str:
    proc = subprocess.run(
        ["git", "-c", "user.email=fixture@example.invalid", "-c", "user.name=Fixture", *args],
        cwd=str(cwd), capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout.strip()


def stage(root: Path, *, player: str, loader: str, shader: str, sign: str, main: str,
          wall_material: str, slab_material: str, manifest: str, commit: bool,
          gate: str) -> Path:
    project = root / "project"
    (project / "scenes").mkdir(parents=True)
    (project / "textures").mkdir(parents=True)
    (project / "project.godot").write_text(PROJECT_GODOT, encoding="utf-8")
    (project / "scenes" / "main.tscn").write_text(main, encoding="utf-8")
    (project / "player.gd").write_text(player, encoding="utf-8")
    (project / "loader.gd").write_text(loader, encoding="utf-8")
    (project / "wall.gdshader").write_text(shader, encoding="utf-8")
    (project / "sign.tscn").write_text(sign, encoding="utf-8")
    (project / "wall_material.tres").write_text(wall_material, encoding="utf-8")
    (project / "slab_material.tres").write_text(slab_material, encoding="utf-8")
    (project / "textures" / "rock_color.png").write_bytes(PNG_BYTES)
    (project / "tests").mkdir(parents=True)
    (project / "tests" / "world_gate.gd").write_text(gate, encoding="utf-8")

    if commit:
        git(["init", "-q"], project)
        git(["add", "-A"], project)
        git(["commit", "-q", "-m", "fixture tree"], project)
        head = git(["rev-parse", "HEAD"], project)
        if manifest == "HEAD":
            manifest = f"# Release handover\n\nCommit: {head}\n\nExported from this tree.\n"
        (project / "RELEASE_HANDOVER.md").write_text(manifest, encoding="utf-8")
    return project


def run(cmd) -> tuple:
    proc = subprocess.run([sys.executable, *cmd], capture_output=True, text=True)
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="godot-check-fixture-"))
    failures = []
    checks = []

    def expect(label: str, ok: bool) -> None:
        checks.append((label, ok))
        print(f"[{'PASS' if ok else 'FAIL'}] {label}")
        if not ok:
            failures.append(label)

    try:
        broken = stage(
            tmp / "broken", player=BROKEN_PLAYER, loader=BROKEN_LOADER, shader=BROKEN_SHADER,
            sign=BROKEN_SIGN, main=BROKEN_MAIN, wall_material=BROKEN_WALL_MATERIAL,
            slab_material=BROKEN_SLAB_MATERIAL,
            manifest="# Release handover\n\nCommit: abc1234\n\nExported from this tree.\n",
            commit=True, gate=BROKEN_GATE,
        )
        clean = stage(
            tmp / "clean", player=CLEAN_PLAYER, loader=CLEAN_LOADER, shader=CLEAN_SHADER,
            sign=CLEAN_SIGN, main=CLEAN_MAIN, wall_material=CLEAN_WALL_MATERIAL,
            slab_material=CLEAN_SLAB_MATERIAL, manifest="HEAD", commit=True, gate=CLEAN_GATE,
        )

        print("=== FIXTURE A: one defect of each kind, expect every check to fire ===")
        broken_code, broken_out = run([str(VERIFY), str(broken), "--skip-headless"])
        print(broken_out)
        print()

        print("=== FIXTURE B: the same project with every defect fixed, expect silence ===")
        clean_code, clean_out = run([str(VERIFY), str(clean), "--skip-headless"])
        print(clean_out)
        print()

        print("=== FIXTURE C: the lighting audit on both copies, expect scope labels ===")
        _, broken_light = run([str(LIGHTING), str(broken)])
        _, clean_light = run([str(LIGHTING), str(clean)])
        print(broken_light)
        print()

        print("=== FIXTURE D: proof crops, expect a loose crop to fail and a tight one to pass ===")
        loose = tmp / "proof_loose.png"
        tight = tmp / "proof_tight.png"
        write_png(loose, 200, 200, (28, 30, 36), (150, 120, 90), (60, 60, 90, 90))
        write_png(tight, 200, 200, (28, 30, 36), (150, 120, 90), (17, 17, 167, 167))
        loose_code, loose_out = run([str(PROOF), str(loose)])
        tight_code, tight_out = run([str(PROOF), str(tight)])
        bbox_code, bbox_out = run([str(PROOF), str(tight), "--bbox", "0,0,10,10"])
        print(loose_out)
        print(tight_out)
        print(bbox_out)
        print()

        print("=== FIXTURE E: the same proof crop checked through godot_verify ===")
        proof_code, proof_out = run([str(VERIFY), str(broken), "--skip-headless", "--proof-shot", str(loose)])
        print([ln for ln in proof_out.splitlines() if "proof" in ln.lower()])
        print()

        expect("1. build manifest fires when the handover commit is not HEAD",
               "RELEASE_HANDOVER.md:3" in broken_out and "git HEAD is" in broken_out)
        expect("2a. label readability fires on two labels within 0.05 m",
               "draw on top of each other" in broken_out and "Sign_B" in broken_out)
        expect("2b. label readability reports the on-screen glyph height",
               "px on screen" in broken_out and "minifies" in broken_out and "Far_Sign" in broken_out)
        expect("3. texture scale fires on a 7 m face under 1.5 repeats",
               "tex_scale 0.16" in broken_out and "flat colour wash" in broken_out and "Wall_C" in broken_out)
        expect("4a. missing material fires on a surface with no material",
               "Bare_Slab" in broken_out and "no material" in broken_out)
        expect("4b. missing material fires on a flat StandardMaterial3D",
               "Flat_Mat" in broken_out and "no albedo_texture" in broken_out)
        expect("4c. missing material fires on an unset sampler uniform",
               "Unset_Sampler" in broken_out and "sampler uniform" in broken_out)
        expect("5. proof crop fails a loose crop and passes a tight one",
               loose_code == 1 and tight_code == 0 and "only 20%" in loose_out and "70%" in tight_out)
        expect("5b. proof crop honours an explicit bbox and godot_verify fails on it",
               bbox_code == 1 and "only 0%" in bbox_out and proof_code == 1
               and "Visual proof crop" in proof_out)
        expect("6. light scope warns on the scene light and labels the shot-rig lights",
               "[scope: scene]" in broken_out and "light_energy 18" in broken_out
               and "ShotKey` [scope: shot-rig" in broken_out
               and "[WARN]" not in "\n".join(ln for ln in broken_out.splitlines() if "ShotKey" in ln))
        expect("6b. the lighting audit labels scope and spares the shot-rig presets",
               "[scope: shot-rig" in broken_light and "ShotKey" in broken_light
               and "[WARN]" not in "\n".join(ln for ln in broken_light.splitlines() if "ShotKey" in ln)
               and any(ln.startswith("[WARN]") and "light_energy = 18" in ln and "[scope: scene]" in ln
                       for ln in broken_light.splitlines()))
        expect("7. basis handedness fires on player.gd",
               "player.gd:9" in broken_out and "negative determinant" in broken_out)
        expect("8. texture resolution fires on the shader and the loader",
               "wall.gdshader:" in broken_out and "no extension" in broken_out
               and "loader.gd:6" in broken_out)
        expect("10. determinism fires on a gate that seeds itself from the clock",
               "tests/world_gate.gd:" in broken_out and "randomize()" in broken_out
               and "changes its answer run to run" in broken_out)
        expect("9. Label3D facing fires on sign.tscn",
               "sign.tscn:3" in broken_out and "double_sided" in broken_out)
        expect("broken fixture exits non-zero", broken_code == 1)
        expect("clean fixture reports zero errors", "0 error(s)" in clean_out)
        expect("clean fixture reports zero warnings", "0 warning(s)" in clean_out)
        expect("clean fixture exits zero", clean_code == 0)
        expect("clean fixture still labels the shot-rig light it finds",
               "ShotKey` [scope: shot-rig" in clean_out)
        expect("clean fixture accepts the seeded gate",
               "tests/world_gate.gd: gate takes a seed and prints it" in clean_out)
        expect("clean lighting audit reports zero warnings", "0 warning(s)" in clean_light)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n{sum(1 for _, ok in checks if ok)}/{len(checks)} fixture checks passed.")
    if failures:
        print(f"{len(failures)} failed: {', '.join(failures)}")
        return 1
    print("Every v12 check caught its own defect and stayed quiet on the fixed copy.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
