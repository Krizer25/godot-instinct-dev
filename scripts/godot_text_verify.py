#!/usr/bin/env python3
"""
godot_text_verify.py (v13) - Verify a running scene from text, not from a screenshot.

The screenshot gates in this skill need pixels: `godot_proof_crop.py` measures
coverage, `godot_screenshot_qa.py` measures the frame. On a box with no
framebuffer they cannot run, and the honest thing they can do there is stay
silent, which is the same output a passing run gives.

This is the layer underneath them. A scene already knows everything a screenshot
would be used to prove: which Controls exist and how big they are, whether a
visible Control sits off the viewport, which of them overlap, where the camera
is, whether the player is inside its frustum, how many lights the 3D scene has
and whether the player is under the floor. `assets/templates/text_report_probe.gd`
dumps that as JSON; this script turns the JSON into assertions. No GPU, no
image, works in a container.

The probe is adapted from the "verification without vision" approach in
haxqer/godot-skill (MIT - see ATTRIBUTION.md): read the tree, assert on names
that exist, and let a screenshot be the last layer rather than the first.

    python3 scripts/godot_text_verify.py --probe . --scene res://scenes/main.tscn
    python3 scripts/godot_text_verify.py --report report.json --expect /root/Main/HUD=CanvasLayer
    godot --headless --path . -s res://.instinct_text_probe.gd -- --out=/tmp/r.json
    python3 scripts/godot_text_verify.py --report /tmp/r.json --strict

Exit codes: 0 every assertion held, 1 at least one failed, 2 usage error,
3 the probe could not run here (no engine, or the scene did not load) - a skip,
printed as a skip, never as a pass.

Usage:
    python3 scripts/godot_text_verify.py --probe <project> [--scene res://...] [--expect path=Class]
    python3 scripts/godot_text_verify.py --report <report.json> [--fail-on Name] [--strict]
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

SKILL_ROOT = Path(__file__).resolve().parent.parent
PROBE_TEMPLATE = SKILL_ROOT / "assets" / "templates" / "text_report_probe.gd"
PROBE_NAME = ".instinct_text_probe.gd"

MOUSE_STOP = 0
MOUSE_PASS = 1
MOUSE_IGNORE = 2


def load_report(source: str) -> Dict[str, object]:
    """Read the probe's JSON from a file, or from stdin when source is '-'."""
    if source == "-":
        return json.loads(sys.stdin.read())
    return json.loads(Path(source).read_text(encoding="utf-8"))


def visible_controls(report: Dict[str, object]) -> List[Dict[str, object]]:
    """Every Control the player can see, with a usable rect."""
    out: List[Dict[str, object]] = []
    for node in report.get("nodes") or []:
        if "rect" not in node:
            continue
        if node.get("visible") is False:
            continue
        rect = node.get("rect") or [0, 0, 0, 0]
        if len(rect) != 4:
            continue
        out.append(node)
    return out


def rect_of(node: Dict[str, object]) -> Tuple[float, float, float, float]:
    """A node's rect as x, y, w, h floats."""
    x, y, w, h = (float(v) for v in (node.get("rect") or [0, 0, 0, 0]))
    return x, y, w, h


def overlap_area(a: Dict[str, object], b: Dict[str, object]) -> float:
    """Area shared by two node rects, in pixels."""
    ax, ay, aw, ah = rect_of(a)
    bx, by, bw, bh = rect_of(b)
    left = max(ax, bx)
    top = max(ay, by)
    right = min(ax + aw, bx + bw)
    bottom = min(ay + ah, by + bh)
    return max(0.0, right - left) * max(0.0, bottom - top)


def check_report(report: Dict[str, object], expects: List[str], fail_on: List[str],
                 require_player: bool, max_overlap: float) -> Tuple[List[str], List[str], List[str]]:
    """Every assertion over one report. Returns (errors, warnings, infos)."""
    errors: List[str] = []
    warnings: List[str] = []
    infos: List[str] = []

    if report.get("error"):
        errors.append(f"[ERROR] scene {report.get('scene')}: {report['error']}")
        return errors, warnings, infos

    viewport = report.get("viewport") or [0, 0]
    controls = visible_controls(report)

    for node in controls:
        x, y, w, h = rect_of(node)
        if w <= 0 or h <= 0:
            errors.append(f"[ERROR] {node['path']}: zero-size visible Control ({w:g}x{h:g}); "
                          f"nothing can be read or clicked there")
        if node.get("in_viewport") is False:
            errors.append(f"[ERROR] {node['path']}: visible Control sits outside the "
                          f"{viewport[0]:g}x{viewport[1]:g} viewport at {x:g},{y:g} ({w:g}x{h:g})")

    interactive = [n for n in controls if n.get("mouse_filter") in (MOUSE_STOP, MOUSE_PASS)
                   and rect_of(n)[2] > 0 and rect_of(n)[3] > 0]
    for index, first in enumerate(interactive):
        for second in interactive[index + 1:]:
            area = overlap_area(first, second)
            smaller = min(rect_of(first)[2] * rect_of(first)[3], rect_of(second)[2] * rect_of(second)[3])
            if smaller <= 0:
                continue
            share = area / smaller
            if share > max_overlap:
                warnings.append(f"[WARN] {first['path']} and {second['path']}: interactive Controls "
                                f"overlap {share * 100:.0f} percent; the top one eats the other's clicks")

    cameras = report.get("cameras") or []
    meshes = int(report.get("meshes_3d") or 0)
    lights = int(report.get("lights_3d") or 0)
    if meshes and not cameras:
        warnings.append("[WARN] the scene has 3D geometry and no Camera3D; the view is whatever "
                        "the viewport defaults to")
    if meshes and not lights and not report.get("has_world_environment"):
        errors.append("[ERROR] the scene has 3D geometry and zero lights and no WorldEnvironment; "
                      "every surface renders unlit and flat")

    player = report.get("player") or {}
    if not player:
        if require_player:
            errors.append("[ERROR] no CharacterBody3D in the scene; --require-player was set")
    else:
        if player.get("in_frustum") is False and report.get("current_camera"):
            errors.append(f"[ERROR] {player['path']}: the player is outside the current camera "
                          f"frustum at {player.get('position')}")
        ground = report.get("ground") or {}
        if ground and player.get("position"):
            drop = float(ground.get("y", 0.0)) - float(player["position"][1])
            if drop > 0.05:
                errors.append(f"[ERROR] {player['path']}: the player is {drop:.2f} m below "
                              f"{ground['path']}; it fell through the floor")

    by_path = {str(node.get("path")): node for node in report.get("nodes") or []}
    for spec in expects:
        if "=" not in spec:
            errors.append(f"[ERROR] --expect wants path=Class, got {spec!r}")
            continue
        path, wanted = spec.split("=", 1)
        node = by_path.get(path)
        if node is None:
            errors.append(f"[ERROR] --expect {path}: no such node in the running scene")
        elif str(node.get("class")) != wanted:
            errors.append(f"[ERROR] --expect {path}: expected class {wanted}, found {node.get('class')}")

    for name in fail_on:
        hits = [p for p in by_path if p == name or p.endswith("/" + name)]
        if hits:
            errors.append(f"[ERROR] --fail-on {name}: the node exists at {hits[0]}")

    infos.append(f"[INFO] scene {report.get('scene')} on {report.get('engine', 'unknown')}: "
                 f"{len(report.get('nodes') or [])} node(s), {len(controls)} visible Control(s), "
                 f"{len(cameras)} camera(s), {lights} 3D light(s), {meshes} mesh(es)")
    return errors, warnings, infos


def find_engine(explicit: Optional[str]) -> Optional[str]:
    """--engine, then GODOT_PATH, then godot on PATH."""
    for candidate in (explicit, os.environ.get("GODOT_PATH"), shutil.which("godot"), shutil.which("godot4")):
        if candidate and Path(candidate).exists():
            return str(candidate)
    return None


def run_probe(project: Path, scene: Optional[str], engine: str, timeout: int) -> Optional[Dict[str, object]]:
    """Copy the probe into the project, run it headless, and read the JSON it wrote."""
    if not PROBE_TEMPLATE.exists():
        raise RuntimeError(f"probe template missing: {PROBE_TEMPLATE}")
    destination = project / PROBE_NAME
    out_file = Path(tempfile.mkdtemp(prefix="godot-text-report-")) / "report.json"
    try:
        shutil.copyfile(PROBE_TEMPLATE, destination)
        cmd = [engine, "--headless", "--path", str(project), "-s", f"res://{PROBE_NAME}", "--", f"--out={out_file}"]
        if scene:
            cmd.append(f"--scene={scene}")
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            print(f"[SKIP] the probe did not finish in {timeout}s")
            return None
        if out_file.exists():
            return json.loads(out_file.read_text(encoding="utf-8"))
        output = (proc.stdout or "") + (proc.stderr or "")
        for line in output.splitlines():
            if line.startswith("REPORT "):
                return json.loads(line[len("REPORT "):])
        print(f"[SKIP] the probe wrote no report (exit={proc.returncode}): "
              f"{output.strip().splitlines()[:3]}")
        return None
    finally:
        if destination.exists():
            destination.unlink()
        shutil.rmtree(out_file.parent, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Assert on a running Godot scene from the probe's JSON, with no screenshot involved."
    )
    parser.add_argument("--report", help="Report JSON written by the probe ('-' reads stdin)")
    parser.add_argument("--probe", help="Project directory: run the probe and check its report")
    parser.add_argument("--scene", help="Scene to probe (default: the project's main scene)")
    parser.add_argument("--engine", help="Godot binary for --probe (default: GODOT_PATH, then godot on PATH)")
    parser.add_argument("--expect", action="append", default=[], metavar="PATH=CLASS",
                        help="Assert a node exists at PATH with CLASS; repeatable")
    parser.add_argument("--fail-on", action="append", default=[], metavar="NAME",
                        help="Fail if a node with this name exists (a debug label left in, for instance)")
    parser.add_argument("--require-player", action="store_true", help="Fail when the scene has no CharacterBody3D")
    parser.add_argument("--max-overlap", type=float, default=0.40,
                        help="Warn when two interactive Controls overlap more than this share of the smaller (default 0.40)")
    parser.add_argument("--timeout", type=int, default=90, help="Probe timeout in seconds (default 90)")
    parser.add_argument("--strict", action="store_true", help="Treat warnings as errors")
    parser.add_argument("--json", action="store_true", help="Machine-readable output")
    args = parser.parse_args()

    if not args.report and not args.probe:
        parser.print_usage()
        print("[ERROR] Give --report <json> or --probe <project>.")
        return 2

    report: Optional[Dict[str, object]] = None
    if args.report:
        try:
            report = load_report(args.report)
        except (OSError, ValueError) as exc:
            print(f"[ERROR] Cannot read the report: {exc}")
            return 2
    else:
        project = Path(args.probe).resolve()
        if not (project / "project.godot").exists():
            print(f"[ERROR] project.godot not found in {project}")
            return 2
        engine = find_engine(args.engine)
        if not engine:
            print("[SKIP] No Godot binary, so the probe could not run. This is not a pass.")
            return 3
        try:
            report = run_probe(project, args.scene, engine, args.timeout)
        except RuntimeError as exc:
            print(f"[ERROR] {exc}")
            return 2
        if report is None:
            return 3

    errors, warnings, infos = check_report(report, args.expect, args.fail_on,
                                           args.require_player, args.max_overlap)
    if args.json:
        print(json.dumps({"errors": errors, "warnings": warnings, "infos": infos}, indent=2))
    else:
        for line in errors + warnings + infos:
            print(line)
        print(f"Summary: {len(errors)} error(s), {len(warnings)} warning(s).")
    if errors or (args.strict and warnings):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
