#!/usr/bin/env python3
"""
godot_verify.py (v6) - Zero-dependency Godot 4 static auditor, .tscn validator, and headless runner.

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

Usage:
    python3 godot_verify.py <project_dir> [--strict] [--skip-headless] [--check-scripts] [--run-tests] [--max-lines 600]
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Set, Tuple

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


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Audit a Godot 4 project (v6): legacy APIs, broken res://, .tscn integrity, orphan .uid, God-files, RPC sender checks, UI mouse traps, parse checks, and headless checks."
    )
    parser.add_argument("project_dir", help="Path to Godot 4 project directory containing project.godot")
    parser.add_argument("--strict", action="store_true", help="Treat warnings as errors")
    parser.add_argument("--skip-headless", action="store_true", help="Skip running godot --headless")
    parser.add_argument("--run-tests", action="store_true", help="Also execute res://tests/run_tests.gd via godot --headless if present")
    parser.add_argument("--check-scripts", action="store_true", help="Parse every .gd with godot --headless --check-only (needs GODOT_PATH or godot in PATH)")
    parser.add_argument("--max-lines", type=int, default=600, help="Warn if a production .gd file exceeds N lines (default: 600)")
    args = parser.parse_args()

    project_root = Path(args.project_dir).resolve()
    if not (project_root / "project.godot").exists():
        print(f"[ERROR] project.godot not found in {project_root}")
        return 2

    errors, warnings = scan_gdscript_files(project_root, max_lines=args.max_lines)
    errors.extend(scan_tscn_integrity(project_root))
    errors.extend(scan_res_paths(project_root))
    warnings.extend(scan_orphan_uids(project_root))
    warnings.extend(scan_ui_mouse_traps(project_root))

    info_lines: List[str] = []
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

    print(f"=== Godot 4 Verification Report (v6): {project_root.name} ===")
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
