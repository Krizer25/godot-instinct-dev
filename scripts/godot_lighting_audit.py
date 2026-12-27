#!/usr/bin/env python3
"""
godot_lighting_audit.py (v10) - Zero-dependency Godot 4 3D professional lighting quality auditor.

Scans .tscn, .tres, .gd and .gdshader files in a Godot 4 project for amateur-lighting traps.
Comments are ignored. Engine note: Environment.TONE_MAPPER_AGX exists only in Godot 4.4+;
on Godot 4.3 use TONE_MAPPER_ACES (the template uses a ClassDB check to pick the right one).

Rules
  1. [WARN] Linear tonemapper (harsh white blowout).                         scenes + .gd
  2. [WARN] No cinematic tonemapper found anywhere (INFO note).              project-wide
  3. [WARN] glow_hdr_threshold < 1.0 (washed-out bloom).                     scenes + .gd
  4. [WARN] light_energy > 8.0 (wall blowout), labelled [scope: scene].       scenes + .gd
     A light under the shot rig is [INFO] with [scope: shot-rig]: it never lights the player, so a capture
     preset at energy 18 is not a playable-scene finding.
  5. [WARN] Pure sterile white light_color = Color(1, 1, 1).                 scenes + .gd
  6. [WARN] More than 4 shadow-casting lights in a .tscn without distance fade.
  7. [v9 WARN] .gd sets shadow_enabled but never sets shadow_bias / shadow_normal_bias (shadow acne).
  8. [v9 WARN] .gd creates OmniLight3D / SpotLight3D at runtime with no distance_fade_enabled (co-op FPS risk).
  9. [v9 WARN] Rock-like material roughness below 0.65 (reads as wet glass) in .gd, .tres/.tscn or .gdshader.

Gate: --strict exits 1 when any WARN exists (0 errors and 0 warnings for templates).

Usage:
    python3 godot_lighting_audit.py <project_dir> [--strict]
"""

import argparse
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import godot_scene_model as sm  # noqa: E402

LIGHT_NODE_TYPES = ("OmniLight3D", "SpotLight3D", "DirectionalLight3D")
SHOT_TOKENS = {
    "shot", "shots", "screenshot", "screenshots", "capture", "captures",
    "photo", "photos", "photoshoot", "preset", "presets", "turntable",
    "showcase", "render", "renders", "cinematic", "beauty",
}

GLOW_THRESH_RE = re.compile(r"glow_hdr_threshold\s*=\s*([0-9.]+)")
LIGHT_ENERGY_RE = re.compile(r"light_energy\s*=\s*([0-9.]+)")
PURE_WHITE_RE = re.compile(r"light_color\s*=\s*Color\(\s*1(?:\.0*)?\s*,\s*1(?:\.0*)?\s*,\s*1(?:\.0*)?(?:\s*,\s*1(?:\.0*)?)?\s*\)")
TONEMAP_RE = re.compile(r"tonemap_mode\s*=\s*(.+)$")
CINEMATIC_TONEMAP_RE = re.compile(r"TONE_MAPPER_(AGX|ACES)\b")
LINEAR_TONEMAP_RE = re.compile(r"^(?:Environment\.)?TONE_MAPPER_LINEAR$|^0$")
NUMERIC_TONEMAP_RE = re.compile(r"^([34])$")
SHADOW_ON_RE = re.compile(r"\bshadow_enabled\s*=\s*(?!false\b)\S")
SHADOW_BIAS_RE = re.compile(r"\bshadow_bias\s*=")
SHADOW_NORMAL_BIAS_RE = re.compile(r"\bshadow_normal_bias\s*=")
DYN_LIGHT_NEW_RE = re.compile(r"\b(OmniLight3D|SpotLight3D)\.new\s*\(")
FADE_ON_RE = re.compile(r"\bdistance_fade_enabled\s*=\s*(?!false\b)\S")
ROUGH_ASSIGN_RE = re.compile(r"\b([A-Za-z_]\w*)\s*\.\s*roughness\s*=\s*([0-9]*\.?[0-9]+)\b")
ROUGH_SECTION_VALUE_RE = re.compile(r"^roughness\s*=\s*([0-9]*\.?[0-9]+)\b")
RESOURCE_NAME_RE = re.compile(r'^resource_name\s*=\s*"([^"]*)"')
SECTION_RE = re.compile(r"^\[(sub_resource|resource)\b([^\]]*)\]")
MATERIAL_TYPE_TAG = 'type="StandardMaterial3D"'
UNIFORM_ROUGH_RE = re.compile(r"uniform\s+float\s+(\w*rough\w*)\s*(?::\s*hint_range\([^)]*\))?\s*=\s*([0-9]*\.?[0-9]+)\s*;")
SHADER_ROUGH_LITERAL_RE = re.compile(r"\bROUGHNESS\s*=\s*([0-9]*\.?[0-9]+)\s*;")
ROCK_WORDS_RE = re.compile(r"rock|stone|cave|wall|boulder|rubble|gravel|terrain")
NOT_ROCK_RE = re.compile(r"(^|_)(ore|ores|crystal|gem|gems|metal|lamp|glass|bulb|water|vein)(_|$)")
ROUGHNESS_FLOOR = 0.65


def _name_tokens(name: str) -> set:
    """Split a node name into words on separators and camelCase, so `ShotRig` gives {shot, rig}."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name)
    return {tok.lower() for tok in re.split(r"[^A-Za-z0-9]+", spaced) if tok}


def _scope_of(node, scene) -> Tuple[str, str]:
    """'shot-rig' when an ancestor names a capture rig, else 'scene'. Also returns the rig path."""
    chain = [node.name] + [a.name for a in scene.ancestors(node)]
    for index, name in enumerate(chain):
        if _name_tokens(name) & SHOT_TOKENS:
            return "shot-rig", "/".join(reversed(chain[index:]))
    return "scene", ""


def light_scope_map(project_root: Path, path: Path, lines: List[str]) -> Dict[int, Tuple[str, str, str]]:
    """Line number -> (scope, rig path, light node name) for every line inside a light node."""
    scene = sm.parse_scene(path, project_root)
    if scene is None:
        return {}
    starts = [i for i, line in enumerate(lines, start=1) if line.strip().startswith("[")]
    out: Dict[int, Tuple[str, str, str]] = {}
    for node in scene.of_type(*LIGHT_NODE_TYPES):
        scope, rig = _scope_of(node, scene)
        end = next((s for s in starts if s > node.line), len(lines) + 1)
        for line_no in range(node.line, end):
            out[line_no] = (scope, rig, node.name)
    return out


def strip_comment(line: str) -> str:
    """Remove a trailing # comment, respecting string literals."""
    quote: Optional[str] = None
    i = 0
    while i < len(line):
        ch = line[i]
        if quote is None:
            if ch == "#":
                return line[:i]
            if ch in "\"'":
                quote = ch
        else:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        i += 1
    return line


def is_rock_like(*names: str) -> bool:
    """Rock context = a rock word appears in a name and no name marks the material as glossy by design."""
    lowered = [name.lower() for name in names]
    has_rock_word = any(ROCK_WORDS_RE.search(n) for n in lowered)
    has_exclusion = any(NOT_ROCK_RE.search(n) for n in lowered)
    return has_rock_word and not has_exclusion


def audit_lighting(project_root: Path) -> Tuple[List[str], List[str], List[str]]:
    errors: List[str] = []
    warnings: List[str] = []
    notes: List[str] = []

    found_cinematic_tonemap = False

    for path in sorted(project_root.rglob("*")):
        rel_parts = path.relative_to(project_root).parts
        if ".godot" in rel_parts or "addons" in rel_parts or "tests" in rel_parts[:-1]:
            continue
        if path.suffix not in (".tscn", ".tres", ".gd", ".gdshader") or not path.is_file():
            continue
        rel = path.relative_to(project_root).as_posix()
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        code_lines = [strip_comment(line) for line in lines]
        stem = path.stem
        scope_by_line = light_scope_map(project_root, path, lines) if path.suffix == ".tscn" else {}

        shadow_light_count = 0
        has_distance_fade = "distance_fade_enabled = true" in "\n".join(code_lines)

        if path.suffix == ".gd":
            first_shadow_line: Optional[int] = None
            has_bias = False
            has_normal_bias = False
            first_dyn_line: Optional[int] = None
            has_fade = False
            for idx, code in enumerate(code_lines, start=1):
                if SHADOW_ON_RE.search(code) and first_shadow_line is None:
                    first_shadow_line = idx
                has_bias = has_bias or SHADOW_BIAS_RE.search(code) is not None
                has_normal_bias = has_normal_bias or SHADOW_NORMAL_BIAS_RE.search(code) is not None
                if DYN_LIGHT_NEW_RE.search(code) and first_dyn_line is None:
                    first_dyn_line = idx
                has_fade = has_fade or FADE_ON_RE.search(code) is not None
            if first_shadow_line is not None and not has_bias:
                warnings.append(
                    f"[WARN] {rel}:{first_shadow_line}: `shadow_enabled` set without `shadow_bias`. Set ~0.03-0.05 or shadow acne stripes appear on rock."
                )
            if first_shadow_line is not None and not has_normal_bias:
                warnings.append(
                    f"[WARN] {rel}:{first_shadow_line}: `shadow_enabled` set without `shadow_normal_bias`. Set ~1.0-1.25 to stop grazing-angle acne."
                )
            if first_dyn_line is not None and not has_fade:
                warnings.append(
                    f"[WARN] {rel}:{first_dyn_line}: Runtime-created light without `distance_fade_enabled = true`. Fade dynamic lights to protect co-op FPS."
                )

        for idx, raw in enumerate(lines, start=1):
            code = code_lines[idx - 1]

            if path.suffix in (".gd", ".tscn", ".tres"):
                tm = TONEMAP_RE.search(code)
                if tm:
                    val = tm.group(1).strip()
                    if CINEMATIC_TONEMAP_RE.search(val) or NUMERIC_TONEMAP_RE.match(val):
                        found_cinematic_tonemap = True
                    elif LINEAR_TONEMAP_RE.match(val):
                        warnings.append(
                            f"[WARN] {rel}:{idx}: Linear tonemapper causes harsh white blowout. Use `TONE_MAPPER_ACES` (4.3) or `TONE_MAPPER_AGX` (4.4+)."
                        )
                if CINEMATIC_TONEMAP_RE.search(code):
                    found_cinematic_tonemap = True

                gt = GLOW_THRESH_RE.search(code)
                if gt and float(gt.group(1)) < 1.0:
                    warnings.append(
                        f"[WARN] {rel}:{idx}: `glow_hdr_threshold = {float(gt.group(1))}` (< 1.0) blooms normal surfaces into a blurry wash. Set >= 1.15."
                    )

                scope, rig, light_name = scope_by_line.get(idx, ("", "", ""))
                le = LIGHT_ENERGY_RE.search(code)
                if le and float(le.group(1)) > 8.0:
                    if scope == "shot-rig":
                        notes.append(
                            f"[INFO] {rel}:{idx} ({light_name} [scope: shot-rig, under `/{rig}`]): "
                            f"`light_energy = {float(le.group(1))}` belongs to the capture rig, not the playable "
                            "scene. It never lights the player, so it is not a playable-scene finding."
                        )
                    else:
                        label = " [scope: scene]" if scope == "scene" else ""
                        warnings.append(
                            f"[WARN] {rel}:{idx}{label}: High `light_energy = {float(le.group(1))}` (> 8.0) "
                            "risks blowing out nearby rock walls; prefer 1.5-4.5 with a cinematic tonemapper."
                        )

                if PURE_WHITE_RE.search(code):
                    if scope == "shot-rig":
                        notes.append(
                            f"[INFO] {rel}:{idx} ({light_name} [scope: shot-rig, under `/{rig}`]): pure white "
                            "`light_color` on a capture-rig light. It does not light the playable scene."
                        )
                    else:
                        label = " [scope: scene]" if scope == "scene" else ""
                        warnings.append(
                            f"[WARN] {rel}:{idx}{label}: Pure sterile white `light_color = Color(1, 1, 1)`. Tint "
                            "lights with Kelvin warmth (e.g. 2800K warm or 5000K cool)."
                        )

            if path.suffix == ".tscn" and "shadow_enabled = true" in code:
                if scope_by_line.get(idx, ("", "", ""))[0] != "shot-rig":
                    shadow_light_count += 1

            if path.suffix == ".gd":
                for m in ROUGH_ASSIGN_RE.finditer(code):
                    target, value = m.group(1), float(m.group(2))
                    if value < ROUGHNESS_FLOOR and is_rock_like(target, stem):
                        warnings.append(
                            f"[WARN] {rel}:{idx}: Rock-like roughness `{target}.roughness = {value}` (< {ROUGHNESS_FLOOR}) reads as wet glass. Use 0.65-0.95 for cave stone."
                        )

        if path.suffix == ".tscn" and shadow_light_count > 4 and not has_distance_fade:
            warnings.append(
                f"[WARN] {rel} [scope: scene]: {shadow_light_count} shadow-casting lights in one scene without `distance_fade_enabled = true` (co-op FPS risk)."
            )

        if path.suffix in (".tscn", ".tres"):
            _scan_material_sections(rel, stem, lines, warnings)

        if path.suffix == ".gdshader":
            for idx, code in enumerate(code_lines, start=1):
                um = UNIFORM_ROUGH_RE.search(code)
                if um and float(um.group(2)) < ROUGHNESS_FLOOR and is_rock_like(stem, um.group(1)):
                    warnings.append(
                        f"[WARN] {rel}:{idx}: Rock shader roughness default `{um.group(1)} = {um.group(2)}` (< {ROUGHNESS_FLOOR}) reads as wet glass."
                    )
                lm = SHADER_ROUGH_LITERAL_RE.search(code)
                if lm and float(lm.group(1)) < ROUGHNESS_FLOOR and is_rock_like(stem):
                    warnings.append(
                        f"[WARN] {rel}:{idx}: Rock shader hard-codes `ROUGHNESS = {lm.group(1)}` (< {ROUGHNESS_FLOOR}) reads as wet glass."
                    )

    if not found_cinematic_tonemap:
        notes.append(
            "[INFO] No explicit cinematic tonemapper (`TONE_MAPPER_ACES` or `TONE_MAPPER_AGX`) found in project files. Attach `CaveAtmosphereController` or set one on your WorldEnvironment."
        )

    return errors, warnings, notes


def _scan_material_sections(rel: str, stem: str, lines: List[str], warnings: List[str]) -> None:
    """Scan .tres/.tscn sub_resource or resource sections for StandardMaterial3D roughness below the floor."""
    sections: List[dict] = []
    current: Optional[dict] = None
    main_is_material = any(l.strip().startswith("[gd_resource") and MATERIAL_TYPE_TAG in l for l in lines)
    for idx, raw in enumerate(lines, start=1):
        line = raw.strip()
        sm = SECTION_RE.match(line)
        if sm or line.startswith("["):
            if current is not None:
                sections.append(current)
            is_material = (sm is not None and MATERIAL_TYPE_TAG in line) or (line == "[resource]" and main_is_material)
            current = {"header": line, "start": idx, "type_ok": is_material,
                       "names": [], "roughness": None, "rough_line": idx}
            if current["type_ok"]:
                id_m = re.search(r'id="([^"]*)"', line)
                current["names"].append(id_m.group(1) if id_m else "")
            continue
        if current is None:
            continue
        if current["type_ok"]:
            rn = RESOURCE_NAME_RE.match(line)
            if rn:
                current["names"].append(rn.group(1))
            rv = ROUGH_SECTION_VALUE_RE.match(line)
            if rv:
                current["roughness"] = float(rv.group(1))
                current["rough_line"] = idx
    if current is not None:
        sections.append(current)

    for sec in sections:
        if not sec["type_ok"] or sec["roughness"] is None:
            continue
        if sec["roughness"] < ROUGHNESS_FLOOR and is_rock_like(stem, *sec["names"]):
            warnings.append(
                f"[WARN] {rel}:{sec['rough_line']}: Rock-like StandardMaterial3D roughness {sec['roughness']} (< {ROUGHNESS_FLOOR}) reads as wet glass. Use 0.65-0.95 for cave stone."
            )


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit Godot 4 project for professional 3D lighting quality (v10).")
    parser.add_argument("project_dir", help="Path to Godot 4 project directory")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero if any warnings exist")
    args = parser.parse_args()

    project_root = Path(args.project_dir).resolve()
    if not (project_root / "project.godot").exists():
        print(f"[ERROR] project.godot not found in {project_root}", file=sys.stderr)
        return 2

    errors, warnings, notes = audit_lighting(project_root)
    print(f"=== Godot 4 Professional Lighting Audit (v10): {project_root.name} ===")
    for line in errors + warnings + notes:
        print(line)
    print(f"Summary: {len(errors)} error(s), {len(warnings)} warning(s), {len(notes)} info note(s).")

    if errors or (args.strict and warnings):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
