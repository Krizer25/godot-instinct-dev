#!/usr/bin/env python3
"""
godot_verify.py (v9) - Zero-dependency Godot 4 static auditor, .tscn validator, and headless runner.

Checks a Godot 4 project for:
1. Forbidden Godot 3.x legacy APIs (KinematicBody, Spatial, File.new(), Directory.new(), TileMap, etc.).
2. Common Godot 4 anti-patterns (load() in _process, deep get_parent chains, missing return types).
3. Broken res:// paths across .gd, .tscn, .tres, and project.godot.
4. Orphaned .uid sidecar files (Godot 4.4+).
5. God-File Guard: warns if a production .gd script exceeds --max-lines (default 600) or defines `func test_*` outside `tests/`.
6. RPC Authority Guard: warns if an `@rpc("any_peer", ...)` method ignores `get_remote_sender_id()`.
7. UI Mouse-Trap Guard: warns if a ColorRect/TextureRect inside ui/ lacks `mouse_filter = 2` (IGNORE).
8. [v5] .tscn Structural Validator: catches undefined ExtResource("id") or SubResource("id") references in scene files.
9. Headless Godot CLI parse/boot check + optional `--run-tests` scanning stdout+stderr for ERROR / SCRIPT ERROR / USER ERROR
   even when Godot exits with code 0.
10. [v6] `--check-scripts`: real GDScript parse of every .gd via `godot --headless --check-only --script res://<file>`
   (needs GODOT_PATH or godot on PATH). Static rules cannot see parse errors; this can.
11. [v7] Basis Handedness Guard: flags every `Basis(a, b, c)` (and every same-file helper that builds one) whose
   determinant is negative, or cannot be decided statically. A negative determinant is an inside-out box: the faces
   are culled from outside and the lighting reads flat and pale.
12. [v7] Texture Reference Guard: flags texture names that cannot resolve to a real file, and every `load()`,
   `preload()` or `raw_tex()` call whose argument carries no extension. Neither appends one, so the call returns
   null and the surface renders untextured with no error.
13. [v7] Label3D Facing Guard: warns on every Label3D that does not set `double_sided = false`. Godot defaults it to
   true, which draws the text mirrored when seen from behind.

v8 adds the six checks that a real build earned the hard way (see godot_visual_checks.py):
14. Build Manifest Guard: RELEASE_HANDOVER.md must name the commit the export came from, and the named hash must
   match git HEAD. A delivered build that predates its own fixes is a handover that drifted from its tree.
15. Label Readability Guard: two Label3D nodes under one parent within 0.05 m of each other (glyphs collide and
   smear), and a pixel_size whose implied on-screen glyph height falls under about 14 px at the camera's distance.
16. Texture Scale Guard: face_length / repeat_length per visible face for every StandardMaterial3D UV scale and
   every shader UV/triplanar scale; under 1.5 repeats reads as a flat colour wash, over 40 as obvious tiling.
17. Missing Material Guard: a surface with no material, a StandardMaterial3D with no albedo_texture and no vertex
   colour, or a ShaderMaterial with an unset sampler uniform. All three render as smooth flat slabs.
18. Visual Proof Guard (--proof-shot): a crop of the fixed object must fill at least 60 percent of the frame at
   native resolution. godot_proof_crop.py measures it, from a bbox or from the border-connected backdrop.
19. Light Scope Guard: every light finding is labelled `[scope: scene]` or `[scope: shot-rig]`, so a capture-rig
   preset light (energy 18, 11) is never chased as a lighting bug in the playable scene.
20. Determinism Guard: a gate script that reads generated world state must take an explicit seed, print it, and
   refuse to run without one. `randomize()` or no seed at all makes the gate answer differently run to run.

v9 adds one rule and one option:
21. Framebuffer Probe (--framebuffer-probe): before a --proof-shot is believed, render a 64x64 two-colour
   fixture and read it. A box with no GPU writes a flat frame and reports success, and every screenshot gate
   downstream then passes on an empty image. The probe says PASS, BLANK or SKIP, and a proof taken on a BLANK
   or SKIP box is reported as not assessed instead of passed.

Usage:
    python3 godot_verify.py <project_dir> [--strict] [--skip-headless] [--check-scripts] [--run-tests] [--max-lines 600]
    python3 godot_verify.py <project_dir> --proof-shot shots/fixed_crate.png [--proof-bbox x,y,w,h]
    python3 godot_verify.py <project_dir> --strict --skip-visual-checks   # v6 behaviour only
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import godot_framebuffer_probe as framebuffer_probe  # noqa: E402
import godot_proof_crop as proof_crop  # noqa: E402
import godot_visual_checks as visual_checks  # noqa: E402

LEGACY_AND_ANTIPATTERN_RULES: List[Tuple[str, str, str]] = [
    ("ERROR", r"\bKinematicBody2D\b|\bKinematicBody\b", "Godot 3.x API: use CharacterBody2D / CharacterBody3D."),
    ("ERROR", r"\bSpatial\b", "Godot 3.x API: use Node3D instead of Spatial."),
    ("ERROR", r"\bRigidBody\b(?!2D|3D)", "Godot 3.x API: use RigidBody3D or RigidBody2D."),
    ("ERROR", r"\bArea\b(?!2D|3D)", "Godot 3.x API: use Area3D or Area2D."),
    ("ERROR", r"\bFile\.new\s*\(", "Godot 3.x API: use FileAccess.open() instead of File.new()."),
    ("ERROR", r"\bDirectory\.new\s*\(", "Godot 3.x API: use DirAccess.open() instead of Directory.new()."),
    ("ERROR", r"\byield\s*\(", "Godot 3.x syntax: use `await` instead of `yield()`."),
    ("ERROR", r"\.instance\s*\(", "Godot 3.x API: use `.instantiate()` instead of `.instance()`."),
    ("ERROR", r"\brand_range\s*\(", "Godot 3.x API: use `randf_range()` or `randi_range()`."),
    ("ERROR", r"move_and_slide\s*\([^)\s]+", "Godot 3.x API: set `velocity` and call `move_and_slide()` with no arguments."),
    ("ERROR", r"(?<!@)\bexport\s*\(", "Godot 3.x annotation: use `@export` in Godot 4."),
    ("ERROR", r"(?<!@)\bonready\s+var\b", "Godot 3.x annotation: use `@onready var` in Godot 4."),
    ("WARN", r"\bTileMap\b(?!Layer)", "Deprecated in Godot 4.3+: prefer `TileMapLayer` over legacy `TileMap`."),
    ("WARN", r"get_tree\(\)\.root\.get_node\(", "Anti-pattern: avoid `get_tree().root.get_node()`; use signals, `%UniqueNode`, or Autoloads."),
    ("WARN", r"get_parent\(\)\.get_parent\(", "Anti-pattern: avoid deep `get_parent()` chains; signal upward instead."),
    ("WARN", r"\.connect\s*\(\s*\"[^\"]+\"\s*,", "Godot 3.x style signal connect: prefer `signal_name.connect(callable)`."),
]

RES_PATH_RE = re.compile(r'res://([A-Za-z0-9_./\-]+)')
FUNC_DEF_RE = re.compile(r"^(?:static\s+)?func\s+([A-Za-z0-9_]+)\s*\([^)]*\)\s*:")
ANY_FUNC_RE = re.compile(r"^(?:static\s+)?func\s+([A-Za-z0-9_]+)\s*\(")
EXT_RES_DEF_RE = re.compile(r'^\[ext_resource\b[^\]]*\bid="([^"]+)"')
SUB_RES_DEF_RE = re.compile(r'^\[sub_resource\b[^\]]*\bid="([^"]+)"')
EXT_RES_USE_RE = re.compile(r'ExtResource\(\s*"([^"]+)"\s*\)')
SUB_RES_USE_RE = re.compile(r'SubResource\(\s*"([^"]+)"\s*\)')

HEADLESS_ERROR_MARKERS = (
    "SCRIPT ERROR:",
    "Parse Error:",
    "USER ERROR:",
    "ERROR:",
    "Failed loading resource:",
)


def scan_gdscript_files(project_root: Path, max_lines: int) -> Tuple[List[str], List[str]]:
    errors: List[str] = []
    warnings: List[str] = []

    for gd_file in sorted(project_root.rglob("*.gd")):
        if ".godot" in gd_file.parts:
            continue
        rel = gd_file.relative_to(project_root)
        is_in_tests = "tests" in rel.parts or rel.name.startswith("test_")
        lines = gd_file.read_text(encoding="utf-8", errors="replace").splitlines()

        if not is_in_tests and len(lines) > max_lines:
            warnings.append(
                f"[WARN] {rel}: God-file warning ({len(lines)} lines > {max_lines}). Split responsibilities or extract tests into `tests/`."
            )

        in_process_block = False
        pending_any_peer_rpc_line = None
        active_rpc_func_name = None
        active_rpc_func_line = None
        active_rpc_checked_sender = False

        def flush_rpc_check() -> None:
            nonlocal active_rpc_func_name, active_rpc_func_line, active_rpc_checked_sender
            if active_rpc_func_name and not active_rpc_checked_sender:
                warnings.append(
                    f"[WARN] {rel}:{active_rpc_func_line} (`{active_rpc_func_name}`): `@rpc(\"any_peer\")` handler does not call `get_remote_sender_id()`; verify client identity/role instead of assuming host state."
                )
            active_rpc_func_name = None
            active_rpc_func_line = None
            active_rpc_checked_sender = False

        for idx, line in enumerate(lines, start=1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue

            if stripped.startswith("@rpc") and "any_peer" in stripped:
                pending_any_peer_rpc_line = idx
                continue

            func_m = ANY_FUNC_RE.match(stripped)
            if func_m:
                flush_rpc_check()
                fname = func_m.group(1)
                if not is_in_tests and (fname.startswith("test_") or fname.startswith("_test_")):
                    warnings.append(
                        f"[WARN] {rel}:{idx} (`{fname}`): Test function inside production script; move tests under `tests/`."
                    )
                if pending_any_peer_rpc_line is not None:
                    active_rpc_func_name = fname
                    active_rpc_func_line = pending_any_peer_rpc_line
                    active_rpc_checked_sender = False
                    pending_any_peer_rpc_line = None

                in_process_block = fname in ("_process", "_physics_process")
            else:
                if active_rpc_func_name and "get_remote_sender_id" in stripped:
                    active_rpc_checked_sender = True

            if in_process_block and re.search(r"\bload\s*\(", stripped):
                warnings.append(
                    f"[WARN] {rel}:{idx} (`load()`): Avoid `load()` inside _process/_physics_process; cache in @onready or preload()."
                )

            if FUNC_DEF_RE.match(stripped):
                warnings.append(
                    f"[WARN] {rel}:{idx}: Missing explicit return type annotation (`-> void` or concrete type)."
                )

            for severity, pattern, msg in LEGACY_AND_ANTIPATTERN_RULES:
                m = re.search(pattern, stripped)
                if m:
                    entry = f"[{severity}] {rel}:{idx} (`{m.group(0)}`): {msg}"
                    if severity == "ERROR":
                        errors.append(entry)
                    else:
                        warnings.append(entry)

        flush_rpc_check()

    return errors, warnings


def scan_tscn_integrity(project_root: Path) -> List[str]:
    errors: List[str] = []
    for tscn_file in sorted(project_root.rglob("*.tscn")):
        if ".godot" in tscn_file.parts:
            continue
        rel = tscn_file.relative_to(project_root)
        lines = tscn_file.read_text(encoding="utf-8", errors="replace").splitlines()
        ext_ids: Set[str] = set()
        sub_ids: Set[str] = set()

        for line in lines:
            s = line.strip()
            em = EXT_RES_DEF_RE.match(s)
            if em:
                ext_ids.add(em.group(1))
            sm = SUB_RES_DEF_RE.match(s)
            if sm:
                sub_ids.add(sm.group(1))

        for idx, line in enumerate(lines, start=1):
            for m in EXT_RES_USE_RE.finditer(line):
                rid = m.group(1)
                if rid not in ext_ids:
                    errors.append(f"[ERROR] {rel}:{idx}: Undefined ExtResource(\"{rid}\") in scene header.")
            for m in SUB_RES_USE_RE.finditer(line):
                rid = m.group(1)
                if rid not in sub_ids:
                    errors.append(f"[ERROR] {rel}:{idx}: Undefined SubResource(\"{rid}\") in scene header.")
    return errors


def scan_ui_mouse_traps(project_root: Path) -> List[str]:
    warnings: List[str] = []
    node_re = re.compile(r'^\[node\s+name="([^"]+)"\s+type="(ColorRect|TextureRect)"')

    for tscn_file in sorted(project_root.rglob("*.tscn")):
        if ".godot" in tscn_file.parts:
            continue
        rel = tscn_file.relative_to(project_root)
        if "ui" not in [p.lower() for p in rel.parts] and "hud" not in rel.name.lower():
            continue

        lines = tscn_file.read_text(encoding="utf-8", errors="replace").splitlines()
        cur_node = None
        cur_line = 0
        has_mouse_ignore = False

        def flush_node() -> None:
            nonlocal cur_node, has_mouse_ignore
            if cur_node and not has_mouse_ignore:
                warnings.append(
                    f"[WARN] {rel}:{cur_line} (`{cur_node}`): HUD ColorRect/TextureRect missing `mouse_filter = 2` (IGNORE); may swallow camera mouse input."
                )
            cur_node = None
            has_mouse_ignore = False

        for idx, line in enumerate(lines, start=1):
            stripped = line.strip()
            if stripped.startswith("[node "):
                flush_node()
                m = node_re.match(stripped)
                if m:
                    cur_node = f"{m.group(1)}:{m.group(2)}"
                    cur_line = idx
                    has_mouse_ignore = False
            elif stripped.startswith("["):
                flush_node()
            elif cur_node and re.match(r"^mouse_filter\s*=\s*2\b", stripped):
                has_mouse_ignore = True

        flush_node()

    return warnings


def scan_res_paths(project_root: Path) -> List[str]:
    missing: List[str] = []
    exts = {".gd", ".tscn", ".tres", ".godot"}

    for file_path in sorted(project_root.rglob("*")):
        if ".godot" in file_path.parts or file_path.suffix not in exts or not file_path.is_file():
            continue
        rel = file_path.relative_to(project_root)
        text = file_path.read_text(encoding="utf-8", errors="replace")
        for idx, line in enumerate(text.splitlines(), start=1):
            if line.strip().startswith("#"):
                continue
            for match in RES_PATH_RE.finditer(line):
                subpath = match.group(1).rstrip(".,;:")
                if "%" in subpath or "{" in subpath:
                    continue
                if re.match(r'^\s*"\s*\+', line[match.end():]):
                    continue  # path built by concatenation; the texture guard reports the risk
                target = project_root / subpath
                if not target.exists():
                    missing.append(f"[ERROR] {rel}:{idx}: Broken res:// path -> res://{subpath}")

    return missing


def scan_orphan_uids(project_root: Path) -> List[str]:
    warnings: List[str] = []
    for uid_file in sorted(project_root.rglob("*.uid")):
        if ".godot" in uid_file.parts:
            continue
        companion = uid_file.with_suffix("")
        if not companion.exists():
            rel = uid_file.relative_to(project_root)
            warnings.append(
                f"[WARN] {rel}: Orphaned .uid sidecar file (missing companion `{companion.name}`). Remove or move with its asset."
            )
    return warnings


# ---------------------------------------------------------------------------
# v7 visual-defect checks.
#
# These three exist because a real build passed thirty-one gates while the
# screen still looked wrong: an inside-out box (negative Basis determinant),
# a texture name that resolved to nothing, and a Label3D that read mirrored
# from behind. Each check reports a file and a line, never a category.
# ---------------------------------------------------------------------------

IMAGE_EXTS: Tuple[str, ...] = (
    ".png", ".jpg", ".jpeg", ".webp", ".svg", ".exr", ".hdr", ".tga", ".bmp",
    ".dds", ".ktx", ".ktx2", ".res", ".tres", ".glb", ".gltf", ".obj",
)
TEXTURE_HINTS: Tuple[str, ...] = ("tex", "texture", "image", "img", "sprite", "icon", "albedo", "shader_param")

VEC3_CONSTS = {
    "Vector3.RIGHT": (1.0, 0.0, 0.0),
    "Vector3.LEFT": (-1.0, 0.0, 0.0),
    "Vector3.UP": (0.0, 1.0, 0.0),
    "Vector3.DOWN": (0.0, -1.0, 0.0),
    "Vector3.FORWARD": (0.0, 0.0, -1.0),
    "Vector3.BACK": (0.0, 0.0, 1.0),
    "Vector3.ZERO": (0.0, 0.0, 0.0),
    "Vector3.ONE": (1.0, 1.0, 1.0),
}

FUNC_SIG_RE = re.compile(r"^(\s*)(?:static\s+)?func\s+([A-Za-z_]\w*)\s*\((.*)\)\s*(?:->[^:]*)?:\s*$")
VAR_ASSIGN_RE = re.compile(r"^\s*(?:@onready\s+)?(?:var|const)\s+([A-Za-z_]\w*)\s*(?::\s*[A-Za-z0-9_\[\]]+\s*)?(?::=|=)\s*(.+)$")
PLAIN_ASSIGN_RE = re.compile(r"^\s*([A-Za-z_]\w*)\s*=\s*(.+)$")
IDENT_RE = re.compile(r"^[A-Za-z_]\w*$")
BASIS_AXIS_RE = re.compile(r"^(.+?)\.basis\.([xyz])$")


def _split_top_args(text: str) -> List[str]:
    """Split a call's argument text on top-level commas, respecting strings and parens."""
    args: List[str] = []
    depth = 0
    cur: List[str] = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch in "\"'":
            q = ch
            cur.append(ch)
            i += 1
            while i < len(text):
                cur.append(text[i])
                if text[i] == "\\" and i + 1 < len(text):
                    cur.append(text[i + 1])
                    i += 2
                    continue
                if text[i] == q:
                    i += 1
                    break
                i += 1
            continue
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == "," and depth == 0:
            args.append("".join(cur).strip())
            cur = []
            i += 1
            continue
        cur.append(ch)
        i += 1
    tail = "".join(cur).strip()
    if tail or args:
        args.append(tail)
    return args


def _scan_calls(text: str, call_names: Set[str]) -> List[Tuple[str, str, int]]:
    """Find calls to any of call_names, returning (name, argument text, line)."""
    found: List[Tuple[str, str, int]] = []
    i = 0
    n = len(text)
    line = 1
    while i < n:
        ch = text[i]
        if ch == "#":
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch in "\"'":
            q = ch
            i += 1
            while i < n:
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == q:
                    i += 1
                    break
                if text[i] == "\n":
                    line += 1
                i += 1
            continue
        if ch == "\n":
            line += 1
            i += 1
            continue
        if ch.isalpha() or ch == "_":
            start = i
            while i < n and (text[i].isalnum() or text[i] == "_"):
                i += 1
            word = text[start:i]
            j = i
            while j < n and text[j] in " \t":
                j += 1
            if word in call_names and j < n and text[j] == "(":
                depth = 0
                k = j
                while k < n:
                    c = text[k]
                    if c in "\"'":
                        q = c
                        k += 1
                        while k < n:
                            if text[k] == "\\":
                                k += 2
                                continue
                            if text[k] == q:
                                break
                            k += 1
                    elif c == "(":
                        depth += 1
                    elif c == ")":
                        depth -= 1
                        if depth == 0:
                            break
                    k += 1
                found.append((word, text[j + 1:k], line))
                i = k + 1
                continue
            continue
        i += 1
    return found


def _is_number(text: str) -> bool:
    try:
        float(text.strip())
        return True
    except (TypeError, ValueError):
        return False


def _function_spans(lines: List[str]) -> List[Tuple[str, List[str], int, int]]:
    """Return (name, params, first_line_index, last_line_index) for every func definition."""
    spans: List[Tuple[str, List[str], int, int]] = []
    for idx, raw in enumerate(lines):
        m = FUNC_SIG_RE.match(raw)
        if not m:
            continue
        indent = len(m.group(1))
        params = []
        for part in _split_top_args(m.group(3)):
            name = part.split(":")[0].split("=")[0].strip()
            if IDENT_RE.match(name):
                params.append(name)
        end = idx
        j = idx + 1
        while j < len(lines):
            body = lines[j]
            if body.strip() == "":
                j += 1
                continue
            body_indent = len(body) - len(body.lstrip())
            if body_indent <= indent:
                break
            end = j
            j += 1
        spans.append((m.group(2), params, idx, end))
    return spans


def _collect_env(lines: List[str], start: int, end: int, seed: dict) -> dict:
    """Resolve local variable assignments to vector signatures inside one function."""
    env = dict(seed)
    for idx in range(start, end + 1):
        stripped = lines[idx].strip()
        if not stripped or stripped.startswith("#"):
            continue
        m = VAR_ASSIGN_RE.match(lines[idx]) or PLAIN_ASSIGN_RE.match(lines[idx])
        if not m:
            continue
        name, expr = m.group(1), m.group(2).strip()
        env[name] = _vec_sig(expr, env)
    return env


def _vec_sig(expr: str, env: dict) -> dict:
    """Classify an expression as a numeric Vector3, a basis column, or unknown."""
    e = expr.strip()
    sign = 1.0
    while e.startswith("-"):
        sign = -sign
        e = e[1:].strip()
    while e.startswith("+"):
        e = e[1:].strip()
    while e.endswith(".normalized()"):
        e = e[: -len(".normalized()")].strip()

    m = re.fullmatch(r"Vector3\s*\(([^()]*)\)", e)
    if m:
        parts = _split_top_args(m.group(1))
        if len(parts) == 3 and all(_is_number(p) for p in parts):
            return {"kind": "num", "nums": tuple(sign * float(p) for p in parts)}
        return {"kind": "unknown"}

    if e in VEC3_CONSTS:
        return {"kind": "num", "nums": tuple(sign * c for c in VEC3_CONSTS[e])}

    m = BASIS_AXIS_RE.match(e)
    if m:
        return {"kind": "axis", "base": m.group(1).strip(), "axis": m.group(2), "sign": sign,
                "key": f"{m.group(1).strip()}.basis.{m.group(2)}"}

    m = re.fullmatch(r"(.+?)\.cross\((.+)\)", e)
    if m:
        return {"kind": "cross", "left": _vec_key(m.group(1)), "right": _vec_key(m.group(2)), "sign": sign,
                "key": None}

    if IDENT_RE.match(e):
        sig = env.get(e)
        if sig and sig.get("kind") == "num":
            return {"kind": "num", "nums": tuple(sign * c for c in sig["nums"])}
        if sig and sig.get("kind") == "axis":
            return {"kind": "axis", "base": sig["base"], "axis": sig["axis"], "sign": sign * sig["sign"],
                    "key": sig.get("key")}
        if sig and sig.get("kind") == "cross":
            return {"kind": "cross", "left": sig["left"], "right": sig["right"], "sign": sign * sig["sign"],
                    "key": None}
        if sig and sig.get("kind") == "unknown":
            return {"kind": "unknown"}

    return {"kind": "unknown"}


def _vec_key(expr: str) -> str:
    """Normalize an expression so `t` and `t.normalized()` compare equal."""
    e = expr.strip()
    while e.endswith(".normalized()"):
        e = e[: -len(".normalized()")].strip()
    return re.sub(r"\s+", "", e)


def _cross_det(sigs: List[dict], texts: List[str]):
    """Decide the determinant when one axis is the cross product of the other two.

    det(P, Q, P x Q) = |P|^2|Q|^2 - (P.Q)^2, which is positive unless P and Q are
    parallel, so the only thing left to settle is the order: (P, Q, P x Q) is the
    right-handed triple and any odd permutation of it, or Q x P, flips the sign.
    The identity holds for any two vectors, so the operands do not have to be axes.
    """
    for ci, cross in enumerate(sigs):
        if cross.get("kind") != "cross":
            continue
        others = [i for i in range(3) if i != ci]
        left, right = cross.get("left"), cross.get("right")
        key_a, key_b = texts[others[0]], texts[others[1]]
        if not key_a or not key_b or sorted([left, right]) != sorted([key_a, key_b]):
            continue
        p_idx = others[0] if key_a == left else others[1]
        q_idx = others[1] if p_idx == others[0] else others[0]
        letters = [0, 0, 0]
        letters[p_idx] = 0
        letters[q_idx] = 1
        letters[ci] = 2
        inversions = sum(1 for i in range(3) for j in range(i + 1, 3) if letters[i] > letters[j])
        det = cross.get("sign", 1.0) * (-1.0 if inversions % 2 else 1.0)
        return det, ""
    return None


def _perm_parity(axes: List[str]) -> float:
    order = {"x": 0, "y": 1, "z": 2}
    seq = [order[a] for a in axes]
    inversions = sum(1 for i in range(3) for j in range(i + 1, 3) if seq[i] > seq[j])
    return -1.0 if inversions % 2 else 1.0


def _basis_det(sigs: List[dict], texts: List[str]):
    """Return (determinant, reason); determinant is None when it cannot be decided statically."""
    cross_result = _cross_det(sigs, texts)
    if cross_result is not None:
        return cross_result
    if all(s.get("kind") == "num" for s in sigs):
        a, b, c = (s["nums"] for s in sigs)
        det = (
            a[0] * (b[1] * c[2] - b[2] * c[1])
            - a[1] * (b[0] * c[2] - b[2] * c[0])
            + a[2] * (b[0] * c[1] - b[1] * c[0])
        )
        return det, "the three axes are coplanar"

    if all(s.get("kind") == "axis" for s in sigs):
        axes = [s["axis"] for s in sigs]
        if len(set(axes)) < 3:
            return 0.0, "two of the three axes are the same column"
        sign = 1.0
        for s in sigs:
            sign *= s["sign"]
        det = _perm_parity(axes) * sign
        bases = {s["base"] for s in sigs}
        if len(bases) == 1:
            return det, ""
        return None, "the axes come from different transforms"

    return None, "at least one axis has no statically known direction"


def _is_param_ref(expr: str, params: List[str]) -> bool:
    bare = expr.strip()
    while bare.startswith("-"):
        bare = bare[1:].strip()
    return bare in params


def scan_basis_handedness(project_root: Path) -> Tuple[List[str], List[str]]:
    """Flag every three-vector Basis() whose determinant can be negative."""
    errors: List[str] = []
    warnings: List[str] = []

    for gd_file in sorted(project_root.rglob("*.gd")):
        if ".godot" in gd_file.parts:
            continue
        rel = gd_file.relative_to(project_root)
        text = gd_file.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        spans = _function_spans(lines)
        file_env: dict = {}

        def def_line_of(fname: str) -> int:
            for span in spans:
                if span[0] == fname:
                    return span[2] + 1
            return 0

        # Helpers that build a Basis out of their own three parameters.
        builders: dict = {}
        for name, params, first, last in spans:
            body = "\n".join(lines[first:last + 1])
            for _call, arg_text, _ln in _scan_calls(body, {"Basis"}):
                args = _split_top_args(arg_text)
                if len(args) != 3:
                    continue
                signs: List[Tuple[int, float]] = []
                ok = True
                for arg in args:
                    bare = arg.strip()
                    sign = 1.0
                    while bare.startswith("-"):
                        sign = -sign
                        bare = bare[1:].strip()
                    if bare not in params:
                        ok = False
                        break
                    signs.append((params.index(bare), sign))
                if ok:
                    builders[name] = signs
                    break

        deferred: Set[str] = set()
        decided: Set[str] = set()

        for name, params, first, last in spans:
            env = _collect_env(lines, first, last, file_env)
            body = "\n".join(lines[first:last + 1])

            for _call, arg_text, line_no in _scan_calls(body, {"Basis"}):
                args = _split_top_args(arg_text)
                if len(args) != 3:
                    continue
                if any(_is_number(a) for a in args):
                    continue
                if name in builders and all(_is_param_ref(a, params) for a in args):
                    deferred.add(name)
                    continue
                sigs = [_vec_sig(a, env) for a in args]
                det, reason = _basis_det(sigs, [_vec_key(a) for a in args])
                abs_line = first + line_no
                shown = ", ".join(a.strip() for a in args)
                if det is None:
                    warnings.append(
                        f"[WARN] {rel}:{abs_line} (`Basis({shown})`): determinant sign cannot be decided statically "
                        f"({reason}). Build it from a Transform3D basis, or assert `basis.determinant() > 0.0` "
                        "once at runtime, because a negative determinant is an inside-out box."
                    )
                elif det < -1e-6:
                    errors.append(
                        f"[ERROR] {rel}:{abs_line} (`Basis({shown})`): negative determinant ({det:+.0f}). "
                        "An odd number of the three axes is flipped, so the basis is inside-out: every face "
                        "winds the wrong way, gets back-face culled from outside, and the lighting reads flat "
                        "and pale. Swap two axes or drop the stray negation."
                    )
                elif abs(det) <= 1e-6:
                    errors.append(
                        f"[ERROR] {rel}:{abs_line} (`Basis({shown})`): determinant is 0 ({reason}). "
                        "The basis is degenerate: the mesh collapses and its normals are unusable."
                    )

            for helper, signs in builders.items():
                if helper == name:
                    continue
                for _call, arg_text, line_no in _scan_calls(body, {helper}):
                    args = _split_top_args(arg_text)
                    if len(args) != 3:
                        continue
                    sigs = []
                    for param_index, sign in signs:
                        sig = dict(_vec_sig(args[param_index], env))
                        if sig.get("kind") == "axis":
                            sig["sign"] = sig["sign"] * sign
                        elif sig.get("kind") == "num":
                            sig["nums"] = tuple(sign * c for c in sig["nums"])
                        sigs.append(sig)
                    det, reason = _basis_det(sigs, [_vec_key(a) for a in args])
                    abs_line = first + line_no
                    shown = ", ".join(a.strip() for a in args)
                    if det is not None and det < -1e-6:
                        decided.add(helper)
                        errors.append(
                            f"[ERROR] {rel}:{abs_line} (`{helper}({shown})`, which builds `Basis(...)` at line "
                            f"{def_line_of(helper)}): negative determinant ({det:+.0f}). The helper returns an "
                            "inside-out basis, so every face of the result is culled from outside and the lighting "
                            "reads flat and pale. Swap two axes or drop the stray negation."
                        )
                    elif det is not None:
                        decided.add(helper)
                    else:
                        warnings.append(
                            f"[WARN] {rel}:{abs_line} (`{helper}({shown})`, which builds `Basis(...)` at line "
                            f"{def_line_of(helper)}): determinant sign cannot be decided statically ({reason}). "
                            "Assert `result.determinant() > 0.0` where it is used."
                        )

        for helper in sorted(deferred - decided):
            warnings.append(
                f"[WARN] {rel}:{def_line_of(helper)} (`{helper}`): builds a Basis from three vectors and no call "
                "site in this file decides its handedness. Assert `result.determinant() > 0.0` where it is used."
            )

    return errors, warnings


def scan_texture_references(project_root: Path) -> Tuple[List[str], List[str]]:
    """Flag texture names that cannot resolve to a real file, and extension-less raw_tex/load calls."""
    errors: List[str] = []
    warnings: List[str] = []
    load_names = {"load", "preload", "raw_tex", "load_texture", "Texture2D.load"}

    for pattern in ("*.gd", "*.gdshader"):
        for src in sorted(project_root.rglob(pattern)):
            if ".godot" in src.parts:
                continue
            rel = src.relative_to(project_root)
            is_shader = src.suffix == ".gdshader"
            text = src.read_text(encoding="utf-8", errors="replace")

            for call_name, arg_text, line_no in _scan_calls(text, load_names):
                arg = arg_text.strip()
                literal = None
                m = re.fullmatch(r'"((?:[^"\\]|\\.)*)"', arg) or re.fullmatch(r"'((?:[^'\\]|\\.)*)'", arg)
                if m:
                    literal = m.group(1)

                if literal is None:
                    hint_zone = is_shader or call_name == "raw_tex" or any(h in arg.lower() for h in TEXTURE_HINTS)
                    if call_name == "raw_tex":
                        warnings.append(
                            f"[WARN] {rel}:{line_no} (`raw_tex({arg})`): the argument carries no extension in the "
                            "source, and raw_tex does not append one. If it names a file, the fetch returns null "
                            "and the surface renders untextured; name the file in full or ignore this when the "
                            "argument is a sampler uniform."
                        )
                    elif hint_zone and ("+" in arg or "%" in arg or IDENT_RE.match(arg) or "(" in arg):
                        warnings.append(
                            f"[WARN] {rel}:{line_no} (`{call_name}({arg})`): dynamic texture path. Godot does not "
                            "append an extension, so the string must already carry one at runtime. Guard it with "
                            "`FileAccess.file_exists()` and fall back to a visible placeholder, or the surface "
                            "renders untextured and silent."
                        )
                    continue

                if literal.startswith("user://"):
                    continue
                tail = literal.rsplit("/", 1)[-1]
                has_ext = "." in tail
                looks_like_name = call_name == "raw_tex" or any(h in literal.lower() for h in TEXTURE_HINTS)

                if literal.startswith("res://"):
                    if not has_ext:
                        errors.append(
                            f"[ERROR] {rel}:{line_no} (`{call_name}(\"{literal}\")`): no extension. "
                            f"`{call_name}` does not append one, so this returns null and the surface renders "
                            f"untextured. Write the full file name, e.g. \"{literal}.png\"."
                        )
                        continue
                    if not (project_root / literal[len("res://"):]).exists():
                        errors.append(
                            f"[ERROR] {rel}:{line_no} (`{call_name}(\"{literal}\")`): {literal} does not exist in "
                            "the project. The load returns null and the surface renders untextured instead of "
                            "failing loudly."
                        )
                    continue

                if not has_ext:
                    errors.append(
                        f"[ERROR] {rel}:{line_no} (`{call_name}(\"{literal}\")`): \"{literal}\" is a bare name with "
                        "no extension and no res:// prefix. Godot's load()/raw_tex() do not append an extension, so "
                        "this resolves to nothing and the surface renders untextured forever. Use "
                        f"\"res://.../{literal}.png\"."
                    )
                elif looks_like_name and not literal.startswith(("res://", "user://")):
                    errors.append(
                        f"[ERROR] {rel}:{line_no} (`{call_name}(\"{literal}\")`): relative path. Godot only loads "
                        "res:// or user:// paths, so this returns null."
                    )

    return errors, warnings


def scan_label3d_facing(project_root: Path) -> List[str]:
    """Warn on every Label3D that does not set double_sided = false."""
    warnings: List[str] = []
    node_re = re.compile(r'^\[node\s+name="([^"]+)"[^\]]*type="Label3D"')

    for tscn_file in sorted(project_root.rglob("*.tscn")):
        if ".godot" in tscn_file.parts:
            continue
        rel = tscn_file.relative_to(project_root)
        lines = tscn_file.read_text(encoding="utf-8", errors="replace").splitlines()

        cur_name = None
        cur_line = 0
        double_sided = None

        def flush() -> None:
            nonlocal cur_name, double_sided
            if cur_name is None:
                return
            if double_sided is None or double_sided:
                state = "is not set" if double_sided is None else "is true"
                warnings.append(
                    f"[WARN] {rel}:{cur_line} (Label3D `{cur_name}`): `double_sided` {state}. Godot defaults it to "
                    "true, which draws the text mirrored when you look at it from behind. Set "
                    "`double_sided = false`; if the label faces away from the approach, turn it with "
                    "`rotation.y = PI` instead of leaving it double sided."
                )
            cur_name = None
            double_sided = None

        for idx, line in enumerate(lines, start=1):
            stripped = line.strip()
            if stripped.startswith("[node "):
                flush()
                m = node_re.match(stripped)
                if m:
                    cur_name = m.group(1)
                    cur_line = idx
                    double_sided = None
            elif stripped.startswith("["):
                flush()
            elif cur_name is not None and stripped.startswith("double_sided"):
                value = stripped.split("=", 1)[-1].strip()
                double_sided = value.lower() != "false"
        flush()

    label_re = re.compile(r"\bLabel3D\b")
    for gd_file in sorted(project_root.rglob("*.gd")):
        if ".godot" in gd_file.parts:
            continue
        rel = gd_file.relative_to(project_root)
        lines = gd_file.read_text(encoding="utf-8", errors="replace").splitlines()
        hit_line = None
        for idx, line in enumerate(lines, start=1):
            if line.strip().startswith("#"):
                continue
            if label_re.search(line):
                hit_line = idx
                break
        if hit_line is None:
            continue
        body = "\n".join(lines)
        if re.search(r"double_sided\s*=\s*false", body):
            continue
        if re.search(r"double_sided\s*=\s*true", body):
            warnings.append(
                f"[WARN] {rel}:{hit_line} (Label3D): `double_sided = true` is set explicitly. Text seen from behind "
                "renders mirrored. Set it false and turn the label with `rotation.y = PI` if it must face away "
                "from the approach."
            )
        else:
            warnings.append(
                f"[WARN] {rel}:{hit_line} (Label3D): this script creates or types a Label3D and never sets "
                "`double_sided = false`. Godot defaults it to true, so the text reads mirrored from behind. "
                "Set `double_sided = false`, and use `rotation.y = PI` for a label that faces away from the "
                "approach."
            )

    return warnings


def _run_godot_cmd(cmd: List[str], label: str, timeout: int = 60) -> Tuple[bool, str]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, f"[ERROR] {label} timed out after {timeout}s."

    combined = (proc.stdout + "\n" + proc.stderr).strip()
    matched_errors = [
        line for line in combined.splitlines()
        if any(marker in line for marker in HEADLESS_ERROR_MARKERS)
    ]
    if proc.returncode != 0 or matched_errors:
        snippet = "\n".join(matched_errors[:15]) if matched_errors else combined[:1200]
        return False, f"[ERROR] {label} failed (exit={proc.returncode}):\n{snippet}"

    return True, f"[OK] {label} passed with zero error logs."


def scan_script_parse(project_root: Path, godot_bin: str, timeout: int = 60) -> Tuple[List[str], int]:
    """Real GDScript parse check: runs `godot --headless --check-only --script` on every .gd file.

    The static linter cannot see parse errors (v8 shipped a template that failed to parse on Godot 4.3).
    Returns (errors, number_of_scripts_checked).
    """
    errors: List[str] = []
    checked = 0
    for gd_file in sorted(project_root.rglob("*.gd")):
        if ".godot" in gd_file.parts:
            continue
        rel = gd_file.relative_to(project_root).as_posix()
        checked += 1
        try:
            proc = subprocess.run(
                [godot_bin, "--headless", "--path", str(project_root), "--check-only", "--script", f"res://{rel}"],
                capture_output=True, text=True, timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            errors.append(f"[ERROR] {rel}: parse check timed out after {timeout}s.")
            continue
        combined = (proc.stdout + "\n" + proc.stderr).splitlines()
        markers = [line.strip() for line in combined if any(m in line for m in HEADLESS_ERROR_MARKERS)]
        if proc.returncode != 0 or markers:
            detail = markers[0] if markers else f"exit={proc.returncode}"
            errors.append(f"[ERROR] {rel}: Godot parse check failed ({detail}).")
    return errors, checked


def _error_key(line: str) -> str:
    """Return the `path:line` prefix of a report entry, used to collapse duplicate reports."""
    m = re.match(r"^\[[A-Z]+\]\s+([^:]+):(\d+)", line)
    return f"{m.group(1)}:{m.group(2)}" if m else line


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Audit a Godot 4 project (v9): legacy APIs, broken res://, .tscn integrity, orphan .uid, God-files, RPC sender checks, UI mouse traps, Basis handedness, texture resolution, Label3D facing, build manifest, label readability, texture scale, missing materials, visual proof crops, light scope, gate determinism, parse checks, and headless checks."
    )
    parser.add_argument("project_dir", help="Path to Godot 4 project directory containing project.godot")
    parser.add_argument("--strict", action="store_true", help="Treat warnings as errors")
    parser.add_argument("--skip-headless", action="store_true", help="Skip running godot --headless")
    parser.add_argument("--run-tests", action="store_true", help="Also execute res://tests/run_tests.gd via godot --headless if present")
    parser.add_argument("--check-scripts", action="store_true", help="Parse every .gd with godot --headless --check-only (needs GODOT_PATH or godot in PATH)")
    parser.add_argument("--max-lines", type=int, default=600, help="Warn if a production .gd file exceeds N lines (default: 600)")
    parser.add_argument("--skip-visual-checks", action="store_true", help="Skip the v7 Basis handedness, texture resolution and Label3D facing checks, and the v8 build-manifest, label-readability, texture-scale, missing-material, light-scope and determinism checks")
    parser.add_argument("--proof-shot", help="Screenshot of the fixed object; fails unless the object fills at least --proof-min-fill of the frame (v8 visual proof rule)")
    parser.add_argument("--proof-bbox", help="Object box in the proof screenshot, as x,y,w,h pixels; omit to estimate from the backdrop")
    parser.add_argument("--proof-min-fill", type=float, default=0.60, help="Minimum object coverage of a proof crop (default 0.60)")
    parser.add_argument("--framebuffer-probe", action="store_true", help="Before trusting --proof-shot, prove this box can render (a flat frame is not a proof)")
    args = parser.parse_args()
    args.proof_bbox_tuple = None
    if args.proof_bbox:
        try:
            parts = [int(p) for p in args.proof_bbox.split(",")]
            if len(parts) != 4:
                raise ValueError
            args.proof_bbox_tuple = (parts[0], parts[1], parts[2], parts[3])
        except ValueError:
            print(f"[ERROR] --proof-bbox must be x,y,w,h in pixels, got {args.proof_bbox!r}")
            return 2

    project_root = Path(args.project_dir).resolve()
    if not (project_root / "project.godot").exists():
        print(f"[ERROR] project.godot not found in {project_root}")
        return 2

    errors, warnings = scan_gdscript_files(project_root, max_lines=args.max_lines)
    errors.extend(scan_tscn_integrity(project_root))
    res_errors = scan_res_paths(project_root)
    warnings.extend(scan_orphan_uids(project_root))
    warnings.extend(scan_ui_mouse_traps(project_root))
    if not args.skip_visual_checks:
        basis_errors, basis_warnings = scan_basis_handedness(project_root)
        tex_errors, tex_warnings = scan_texture_references(project_root)
        # One line, one report: a missing texture already gets the specific null-texture message.
        tex_keys = {_error_key(e) for e in tex_errors}
        res_errors = [e for e in res_errors if _error_key(e) not in tex_keys]
        errors.extend(basis_errors)
        errors.extend(tex_errors)
        warnings.extend(basis_warnings)
        warnings.extend(tex_warnings)
        warnings.extend(scan_label3d_facing(project_root))
    errors.extend(res_errors)

    v12_infos: List[str] = []
    if not args.skip_visual_checks:
        man_e, man_w, man_i = visual_checks.check_build_manifest(project_root)
        lab_e, lab_w, lab_i = visual_checks.check_label_readability(project_root)
        tex_e, tex_w, tex_i = visual_checks.check_texture_scale(project_root)
        mat_e, mat_w, mat_i = visual_checks.check_missing_materials(project_root)
        lit_e, lit_w, lit_i = visual_checks.check_light_scope(project_root)
        det_e, det_w, det_i = visual_checks.check_determinism(project_root)
        errors.extend(man_e + lab_e + tex_e + mat_e + lit_e + det_e)
        warnings.extend(man_w + lab_w + tex_w + mat_w + lit_w + det_w)
        v12_infos.extend(man_i + lab_i + tex_i + mat_i + lit_i + det_i)

    info_lines: List[str] = []
    info_lines.extend(v12_infos)

    if args.proof_shot:
        probe_state = None
        if args.framebuffer_probe:
            probe_engine = os.environ.get("GODOT_PATH") or shutil.which("godot") or shutil.which("godot4")
            if probe_engine:
                probe_state = framebuffer_probe.probe(probe_engine, timeout=60)
            else:
                probe_state = {"verdict": "SKIP", "reason": "no Godot binary to render with"}
            info_lines.append(f"[{probe_state['verdict']}] Framebuffer probe: {probe_state['reason']}")
        try:
            if probe_state is not None and probe_state["verdict"] != "PASS":
                # A proof crop on a box that cannot render proves nothing about the game.
                errors.append(f"[ERROR] Visual proof crop {args.proof_shot}: not assessed, because this box "
                              f"cannot render (framebuffer probe {probe_state['verdict']}). "
                              f"Fix the display/GPU and take the shot again.")
                report = {"ok": False}
                line = ""
            else:
                report = proof_crop.measure_coverage(
                    Path(args.proof_shot), args.proof_bbox_tuple, args.proof_min_fill
                )
                line = proof_crop.format_line(report)
        except (OSError, proof_crop.PngError) as exc:
            report = {"ok": False}
            line = f"[ERROR] Visual proof crop {args.proof_shot}: {exc}"
        if line:
            (info_lines if report.get("ok") is True else errors).append(line)
    if args.check_scripts:
        godot_for_parse = os.environ.get("GODOT_PATH") or shutil.which("godot") or shutil.which("godot4")
        if not godot_for_parse:
            info_lines.append("[INFO] --check-scripts requested but no Godot binary found; parse check NOT ASSESSED.")
        else:
            parse_errors, parse_count = scan_script_parse(project_root, godot_for_parse)
            errors.extend(parse_errors)
            info_lines.append(f"[INFO] Godot parse check: {parse_count} script(s) checked, {len(parse_errors)} failed.")
    if not args.skip_headless:
        godot_bin = os.environ.get("GODOT_PATH") or shutil.which("godot") or shutil.which("godot4")
        if not godot_bin:
            info_lines.append("[INFO] Godot CLI binary not found in PATH or GODOT_PATH; skipped headless checks.")
        else:
            ok, msg = _run_godot_cmd([godot_bin, "--headless", "--quit", "--path", str(project_root)], "Headless boot check")
            (info_lines if ok else errors).append(msg)

            if args.run_tests and (project_root / "tests" / "run_tests.gd").exists():
                t_ok, t_msg = _run_godot_cmd(
                    [godot_bin, "--headless", "--path", str(project_root), "-s", "res://tests/run_tests.gd"],
                    "Headless test suite (tests/run_tests.gd)",
                    timeout=90,
                )
                (info_lines if t_ok else errors).append(t_msg)

    print(f"=== Godot 4 Verification Report (v9): {project_root.name} ===")
    for e in errors:
        print(e)
    for w in warnings:
        print(w)
    for line in info_lines:
        print(line)

    print(f"Summary: {len(errors)} error(s), {len(warnings)} warning(s).")
    if errors or (args.strict and warnings):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
