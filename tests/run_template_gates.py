#!/usr/bin/env python3
"""Stage `assets/` in a throwaway Godot project and run gates G1-G5c.

The templates ship as loose `.gd` and `.gdshader` files. Nothing proves they
parse, compile, or pass the skill's own audits until they are put in a project
and run, which is what this does.

    python3 tests/run_template_gates.py --godot /path/to/godot
    python3 tests/run_template_gates.py                 # static gates only

Gates:
  G1  godot_verify.py --strict --skip-headless [--check-scripts]
  G2  godot_logic_audit.py --strict
  G3  godot_lighting_audit.py --strict
  G4  godot_perf_audit.py --strict
  G5  every .gdshader compiles in headless Godot
  G5c negative control: a deliberately broken shader must be reported

Without a Godot binary G1's parse step and G5 print NOT ASSESSED and never PASS.
`--require-godot` turns that into a failure, so a gate run can never quietly
skip the half that needs the engine.

Usage:
    python3 tests/run_template_gates.py --godot /path/to/godot
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = SKILL_ROOT / "scripts"
ASSETS = SKILL_ROOT / "assets"

PROJECT_GODOT = """config_version=5

[application]
config/name="TemplateGate"
"""

SHADER_GATE = '''extends SceneTree

func _initialize() -> void:
	var dir: DirAccess = DirAccess.open("res://shaders")
	if dir == null:
		print("GATE_SHADERS_NONE")
		quit(0)
		return
	for name in dir.get_files():
		if not name.ends_with(".gdshader"):
			continue
		var path: String = "res://shaders/" + name
		var shader: Shader = load(path) as Shader
		if shader == null:
			print("GATE_SHADER_MISSING ", path)
			continue
		var material: ShaderMaterial = ShaderMaterial.new()
		material.shader = shader
		print("GATE_SHADER_LOADED ", path)
	quit(0)
'''

BROKEN_SHADER = """shader_type spatial;

void fragment() {
	ALBEDO = ;
}
"""

## Godot 4.3 logs this for any primitive mesh, even with no material. Exact match only.
KNOWN_NOISE = ('Parameter "m" is null.', "mesh_get_surface_count")


def run(cmd, timeout=180, env=None):
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
    return proc.returncode, (proc.stdout + proc.stderr)


def stage(root: Path) -> Path:
    project = root / "project"
    for folder in ("templates", "shaders", "economy"):
        (project / folder).mkdir(parents=True, exist_ok=True)
    (project / "project.godot").write_text(PROJECT_GODOT, encoding="utf-8")
    for src in sorted((ASSETS / "templates").glob("*.gd")):
        shutil.copy2(src, project / "templates" / src.name)
    for src in sorted((ASSETS / "shaders").glob("*.gdshader")):
        shutil.copy2(src, project / "shaders" / src.name)
    for src in sorted((ASSETS / "economy").glob("*.json")):
        shutil.copy2(src, project / "economy" / src.name)

    # The v12 build-manifest check wants a handover naming the commit it came from,
    # so the staged project is a real one-commit repo with a real handover. That
    # exercises the check in the passing direction instead of muting it.
    if shutil.which("git") is None:
        raise SystemExit("run_template_gates.py needs git to stage the build manifest; install git or run the audits by hand.")
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    subprocess.run(["git", "add", "-A"], cwd=project, check=True)
    subprocess.run(["git", "-c", "user.email=gate@localhost", "-c", "user.name=TemplateGate",
                    "commit", "-q", "-m", "staged template gate"], cwd=project, check=True)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=project, capture_output=True, text=True).stdout.strip()
    (project / "RELEASE_HANDOVER.md").write_text(
        "# Template gate\n\nCommit: " + head + "\n", encoding="utf-8")
    return project


def gate(label: str, ok: bool, detail: str = "") -> bool:
    print(f"[{'PASS' if ok else 'FAIL'}] {label}{(': ' + detail) if detail else ''}")
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(description="Run gates G1-G5c over the shipped assets.")
    parser.add_argument("--godot", help="Path to a Godot 4 binary")
    parser.add_argument("--require-godot", action="store_true", help="Fail when the engine gates cannot run")
    parser.add_argument("--keep", action="store_true", help="Keep the staged project for inspection")
    args = parser.parse_args()

    godot = args.godot or os.environ.get("GODOT_PATH") or shutil.which("godot") or shutil.which("godot4")
    root = Path(tempfile.mkdtemp(prefix="godot-template-gate-"))
    failures = 0
    try:
        project = stage(root)
        print(f"Staged {len(list((project / 'templates').glob('*.gd')))} templates and "
              f"{len(list((project / 'shaders').glob('*.gdshader')))} shaders in {project}")
        print()

        # G1 static rules, plus a real parse when an engine is available.
        verify = [sys.executable, str(SCRIPTS / "godot_verify.py"), str(project), "--strict", "--skip-headless"]
        if godot:
            verify.append("--check-scripts")
            env = dict(os.environ, GODOT_PATH=str(godot))
        else:
            env = dict(os.environ)
        code, out = run(verify, env=env)
        if not gate("G1 godot_verify.py --strict" + (" --check-scripts" if godot else ""), code == 0,
                    out.strip().splitlines()[-1] if out.strip() else ""):
            failures += 1
            print(out)
        if not godot:
            print("[NOT ASSESSED] G1 parse step: no Godot binary. Pass --godot or set GODOT_PATH.")

        # G2-G4 the skill's own audits over the staged templates.
        for label, script in (
            ("G2 godot_logic_audit.py --strict", "godot_logic_audit.py"),
            ("G3 godot_lighting_audit.py --strict", "godot_lighting_audit.py"),
            ("G4 godot_perf_audit.py --strict", "godot_perf_audit.py"),
        ):
            code, out = run([sys.executable, str(SCRIPTS / script), str(project), "--strict"])
            last = [line for line in out.strip().splitlines() if line.strip()]
            if not gate(label, code == 0, last[-1] if last else ""):
                failures += 1
                print(out)

        # G5 shader compilation, and G5c its negative control.
        if not godot:
            print("[NOT ASSESSED] G5 shader compile: no Godot binary.")
            if args.require_godot:
                failures += 1
        else:
            (project / "_gate_shaders.gd").write_text(SHADER_GATE, encoding="utf-8")
            code, out = run([str(godot), "--headless", "--path", str(project), "-s", "res://_gate_shaders.gd"])
            loaded = [line for line in out.splitlines() if "GATE_SHADER_LOADED" in line]
            errors = [
                line for line in out.splitlines()
                if ("SHADER ERROR" in line or "ERROR:" in line)
                and not any(noise in line for noise in KNOWN_NOISE)
            ]
            expected = len(list((project / "shaders").glob("*.gdshader")))
            if not gate("G5 shaders compile", not errors and len(loaded) == expected,
                        f"{len(loaded)}/{expected} loaded, {len(errors)} error line(s)"):
                failures += 1
                print("\n".join(errors[:20]))

            broken = project / "shaders" / "_gate_broken_control.gdshader"
            broken.write_text(BROKEN_SHADER, encoding="utf-8")
            code, out = run([str(godot), "--headless", "--path", str(project), "-s", "res://_gate_shaders.gd"])
            reported = "SHADER ERROR" in out or "ERROR:" in out
            broken.unlink()
            if not gate("G5c negative control: a broken shader is reported", reported):
                failures += 1
                print(out[:1200])

        print()
        if failures:
            print(f"{failures} gate(s) failed.")
            return 1
        if not godot and args.require_godot:
            print("Gate run incomplete: --require-godot was set and no Godot binary was found.")
            return 1
        print("All runnable gates passed" + ("" if godot else " (engine gates NOT ASSESSED: no Godot binary)."))
        return 0
    finally:
        if args.keep:
            print(f"Kept the staged project at {root}")
        else:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
