#!/usr/bin/env python3
"""
godot_version_scan.py (v13) - Find the code that will not run on the pinned engine.

We are pinned at Godot 4.3. The skills we read are written for 4.7 and 4.8, and
the difference is not stylistic: `Dictionary[String, int]` is a parse error on
4.3, `Environment.TONE_MAPPER_AGX` does not exist, and a `uid://` reference
points at a sidecar file 4.3 never writes. A model that learned the newer API
writes it anyway, and the whole script fails to load.

This is the rules table, run against a project or against our own markdown:

    python3 scripts/godot_version_scan.py <project> --strict
    python3 scripts/godot_version_scan.py references SKILL.md --md --strict
    python3 scripts/godot_version_scan.py --rules

The target version comes from `config/features` in project.godot when the path
is a project, and from --target otherwise (default 4.3, our pin).

In `--md` mode a line that names a newer symbol must also carry its marker,
`[4.4+]`, `[4.5+]`, `[4.7+]` or `[4.8+]`. An unmarked mention in a reference is
how a 4.4 idiom ends up copied into a 4.3 project by a reader who had no way to
know. The same marker convention is used in the skill's own prose.

The rules table itself is adapted from EL4CTEO/godot-skills' migration scanner
(MIT - see ATTRIBUTION.md), run the other way round: theirs hunts Godot 3 code
to upgrade, ours hunts post-4.3 code to refuse.

Exit codes: 0 clean, 1 findings at or above the severity gate, 2 bad usage.

Usage:
    python3 scripts/godot_version_scan.py <project_dir> [--strict] [--json]
    python3 scripts/godot_version_scan.py references SKILL.md --md
    python3 scripts/godot_version_scan.py --rules
"""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

CODE_EXTS = {".gd", ".tscn", ".tres", ".godot", ".gdshader", ".cs", ".csproj", ".cfg"}
MARKDOWN_EXTS = {".md"}

# `verified` says whether the release that introduced the symbol is pinned down
# or only bounded. An unpinned rule still refuses the code on 4.3, but its
# message says "a newer engine" instead of naming a release we did not check.
RULES: List[Dict[str, object]] = [
    {
        "id": "typed-dictionary",
        "min": "4.4",
        "verified": True,
        "severity": "error",
        "exts": (".gd", ".cs"),
        "pattern": r"\bDictionary\s*\[",
        "why": "typed dictionaries arrived in 4.4; on 4.3 this is a parse error, not a warning",
        "fix": "declare `var counts: Dictionary = {}` and type the values where they are read",
    },
    {
        "id": "uid-reference",
        "min": "4.4",
        "verified": True,
        "severity": "error",
        "exts": (".gd", ".tscn", ".tres", ".godot"),
        "pattern": r"uid://",
        "why": "uid:// references and .uid sidecars are 4.4+; 4.3 resolves nothing from them",
        "fix": "reference the resource by its res:// path",
    },
    {
        "id": "agx-tonemapper",
        "min": "4.4",
        "verified": True,
        "severity": "error",
        "exts": (".gd", ".tscn", ".tres"),
        "pattern": r"\bEnvironment\.TONE_MAPPER_AGX\b",
        "why": "AgX arrived in 4.4; the constant does not exist on 4.3 and takes the whole script with it",
        "fix": "pick_tonemapper(): guard with ClassDB.class_has_integer_constant(&\"Environment\", &\"TONE_MAPPER_AGX\"), else ACES",
    },
    {
        "id": "export-tool-button",
        "min": "4.4",
        "verified": True,
        "severity": "error",
        "exts": (".gd",),
        "pattern": r"@export_tool_button\b",
        "why": "@export_tool_button is 4.4+; on 4.3 the annotation is unknown and the script will not parse",
        "fix": "expose a plain @export var and an ordinary func the editor can call",
    },
    {
        "id": "jolt-builtin",
        "min": "4.4",
        "verified": False,
        "severity": "warn",
        "exts": (".godot", ".gd"),
        "pattern": r'physics/3d/physics_engine\s*=\s*"Jolt"',
        "why": "the built-in Jolt server is a newer engine than 4.3; on 4.3 Jolt is a GDExtension under its own name",
        "fix": "on 4.3 install the Jolt GDExtension and name the server it registers, or stay on GodotPhysics3D",
    },
    {
        "id": "abstract-class",
        "min": "4.5",
        "verified": False,
        "severity": "error",
        "exts": (".gd",),
        "pattern": r"^\s*@abstract\b",
        "why": "@abstract needs a newer engine than 4.3",
        "fix": "mark the base class with a doc comment and assert in _init() that the script is not the base",
    },
    {
        "id": "variadic-function",
        "min": "4.5",
        "verified": False,
        "severity": "error",
        "exts": (".gd",),
        "pattern": r"\bfunc\s+[\w_]+\s*\([^)\n]*\.\.\.[^)\n]*\)",
        "why": "variadic function parameters need a newer engine than 4.3",
        "fix": "take an Array argument, or a fixed parameter list plus an optional Array",
    },
    {
        "id": "stencil-buffer",
        "min": "4.5",
        "verified": False,
        "severity": "warn",
        "exts": (".gd", ".tscn", ".tres", ".gdshader"),
        "pattern": r"\b(?:use_stencil|stencil_mode|stencil_reference|STENCIL_MODE_\w+)\b",
        "why": "stencil buffer control needs a newer engine than 4.3",
        "fix": "on 4.3 fake the mask with a viewport, a second pass, or a transparent overlay",
    },
    {
        "id": "arealight3d",
        "min": "4.5",
        "verified": False,
        "severity": "error",
        "exts": (".gd", ".tscn", ".tres"),
        "pattern": r"\bAreaLight3D\b",
        "why": "AreaLight3D needs a newer engine than 4.3",
        "fix": "on 4.3 use a wide SpotLight3D plus a soft OmniLight3D, or bake the area into the lightmap",
    },
    {
        "id": "theme-sound",
        "min": "4.7",
        "verified": False,
        "severity": "warn",
        "exts": (".gd", ".tscn", ".tres"),
        "pattern": r"\btheme_sound\b|\bThemeSound\b",
        "why": "theme sounds need a newer engine than 4.3",
        "fix": "play the click/confirm sound from one autoload that every themed control calls",
    },
    {
        "id": "autofit-label",
        "min": "4.7",
        "verified": False,
        "severity": "warn",
        "exts": (".gd", ".tscn", ".tres"),
        "pattern": r"\bfit_content\b",
        "why": "auto-fitting labels need a newer engine than 4.3",
        "fix": "size the Label yourself from font.get_string_size() and clamp the scale",
    },
    {
        "id": "virtual-joystick",
        "min": "4.8",
        "verified": False,
        "severity": "warn",
        "exts": (".gd", ".tscn", ".tres"),
        "pattern": r"\bVirtualJoystick\b",
        "why": "the built-in virtual joystick needs a newer engine than 4.3",
        "fix": "on 4.3 build a TouchScreenButton or a Control that emits an axis vector into the input map",
    },
    {
        "id": "net10-target",
        "min": "4.8",
        "verified": False,
        "severity": "warn",
        "exts": (".csproj", ".cs"),
        "pattern": r"net10\.0|\bnet10\b",
        "why": "the .NET 10 target belongs to a newer engine than 4.3",
        "fix": "target net8.0, which is what the 4.3 .NET build expects",
    },
]

MARKER_RE = re.compile(r"\[(\d+\.\d+)\+\]")


def parse_version(text: str) -> Optional[Tuple[int, int]]:
    """'4.3.stable.official' -> (4, 3); anything unparseable -> None."""
    match = re.match(r"^\s*(\d+)\.(\d+)", text or "")
    return (int(match.group(1)), int(match.group(2))) if match else None


def version_text(version: Tuple[int, int]) -> str:
    """(4, 3) -> '4.3'."""
    return f"{version[0]}.{version[1]}"


def target_from_project(project_dir: Path) -> Optional[str]:
    """Read config/features from project.godot: PackedStringArray("4.3", ...)."""
    cfg = project_dir / "project.godot"
    if not cfg.exists():
        return None
    for line in cfg.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("config/features"):
            start, end = line.find("("), line.rfind(")")
            if start != -1 and end > start:
                for piece in line[start + 1:end].split(","):
                    value = piece.strip().strip('"')
                    if value and value[0].isdigit():
                        return value
    return None


def rule_message(rule: Dict[str, object], target: str) -> str:
    """The finding text: what it needs, what the target is, why, and the fix."""
    minimum = str(rule["min"])
    need = f"needs {minimum}+" if rule.get("verified") else f"needs a newer engine than {target} (at least {minimum})"
    return f"{need}: {rule['why']}. fix: {rule['fix']}"


def scan_text(path: Path, text: str, target: Tuple[int, int], md_mode: bool) -> List[Dict[str, object]]:
    """Run every applicable rule over one file's text, line by line."""
    findings: List[Dict[str, object]] = []
    suffix = path.suffix.lower()
    applicable = [r for r in RULES if md_mode or not r.get("exts") or suffix in r["exts"]]
    compiled = {r["id"]: re.compile(str(r["pattern"]), re.MULTILINE) for r in applicable}
    for lineno, line in enumerate(text.splitlines(), start=1):
        stripped = line.lstrip()
        if not md_mode and (stripped.startswith("#") or stripped.startswith("//")):
            # A comment is prose inside a code file. The 4.3 trap worth catching is
            # the reference the parser sees, not the sentence explaining it.
            continue
        markers = [parse_version(m) for m in MARKER_RE.findall(line)]
        for rule in applicable:
            if not compiled[rule["id"]].search(line):
                continue
            needed = parse_version(str(rule["min"]))
            if needed is None or needed <= target:
                continue
            severity = str(rule["severity"])
            if md_mode:
                if any(marker and marker >= needed for marker in markers):
                    continue
                findings.append({
                    "path": str(path),
                    "line": lineno,
                    "rule": rule["id"],
                    "severity": severity,
                    "message": rule_message(rule, version_text(target))
                               + f" (markdown mention without a [{version_text(needed)}+] marker)",
                })
                continue
            findings.append({
                "path": str(path),
                "line": lineno,
                "rule": rule["id"],
                "severity": severity,
                "message": rule_message(rule, version_text(target)),
            })
    return findings


def iter_files(paths: Iterable[Path], md_mode: bool) -> Iterable[Path]:
    """Every scannable file under the given paths, skipping caches and .git."""
    wanted = MARKDOWN_EXTS if md_mode else CODE_EXTS
    for path in paths:
        if path.is_file():
            yield path
            continue
        for candidate in sorted(path.rglob("*")):
            if not candidate.is_file() or candidate.suffix.lower() not in wanted:
                continue
            parts = set(candidate.parts)
            if parts & {".git", ".godot", "__pycache__", "node_modules"}:
                continue
            yield candidate


def scan_paths(paths: List[Path], target: Tuple[int, int], md_mode: bool) -> List[Dict[str, object]]:
    """Scan a list of files and directories, including the .uid sidecar check."""
    findings: List[Dict[str, object]] = []
    for path in iter_files(paths, md_mode):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        findings.extend(scan_text(path, text, target, md_mode))
    if not md_mode:
        for root in paths:
            if not root.is_dir():
                continue
            for sidecar in sorted(root.rglob("*.uid")):
                if set(sidecar.parts) & {".git", ".godot"}:
                    continue
                findings.append({
                    "path": str(sidecar),
                    "line": 0,
                    "rule": "uid-sidecar",
                    "severity": "error",
                    "message": "a .uid sidecar is a 4.4+ artifact; 4.3 neither writes nor reads it. "
                               "fix: delete it and keep the resource path stable",
                })
    return findings


def format_finding(finding: Dict[str, object]) -> str:
    """`[ERROR] path:line rule-id ...` - the shape every gate in this skill prints."""
    where = f"{finding['path']}:{finding['line']}" if finding["line"] else str(finding["path"])
    return f"[{str(finding['severity']).upper()}] {where} {finding['rule']}: {finding['message']}"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Find code and prose that needs a newer Godot than the pinned target (default 4.3)."
    )
    parser.add_argument("paths", nargs="*", help="Files or directories to scan")
    parser.add_argument("--target", help="Target engine version (default: config/features of the project, else 4.3)")
    parser.add_argument("--md", action="store_true", help="Scan markdown instead of code, and require version markers")
    parser.add_argument("--strict", action="store_true", help="Treat warnings as errors")
    parser.add_argument("--rules", action="store_true", help="Print the rules table and exit")
    parser.add_argument("--json", action="store_true", help="Machine-readable output")
    args = parser.parse_args()

    if args.rules:
        rows = [{"id": r["id"], "min": r["min"], "verified": r["verified"],
                 "severity": r["severity"], "why": r["why"], "fix": r["fix"]} for r in RULES]
        if args.json:
            print(json.dumps(rows, indent=2))
        else:
            for row in rows:
                print(f"{row['id']:20s} {row['min']}+  {row['severity']:5s}  {row['why']}")
        return 0

    if not args.paths:
        parser.print_usage()
        print("[ERROR] Give at least one file or directory.")
        return 2

    paths = [Path(p).resolve() for p in args.paths]
    missing = [str(p) for p in paths if not p.exists()]
    if missing:
        print(f"[ERROR] Not found: {', '.join(missing)}")
        return 2

    target_text = args.target
    if not target_text:
        for path in paths:
            if path.is_dir() and (path / "project.godot").exists():
                target_text = target_from_project(path)
                break
    target_text = target_text or "4.3"
    target = parse_version(target_text)
    if target is None:
        print(f"[ERROR] Cannot read a version from {target_text!r}")
        return 2

    findings = scan_paths(paths, target, md_mode=args.md)
    errors = [f for f in findings if f["severity"] == "error"]
    warnings = [f for f in findings if f["severity"] == "warn"]

    if args.json:
        print(json.dumps({"target": version_text(target), "findings": findings,
                          "errors": len(errors), "warnings": len(warnings)}, indent=2))
    else:
        for finding in findings:
            print(format_finding(finding))
        print(f"Target {version_text(target)}: {len(errors)} error(s), {len(warnings)} warning(s) "
              f"across {len(paths)} path(s).")
        if not findings:
            print("[OK] Nothing here needs a newer engine than the target.")

    if errors or (args.strict and warnings):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
