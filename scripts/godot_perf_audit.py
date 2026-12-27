#!/usr/bin/env python3
"""
godot_perf_audit.py (v9) - Zero-dependency static performance budget auditor for Godot 4 projects.

Statically scans a Godot 4 project for cost patterns that may exceed its chosen renderer, frame-rate, hardware, co-op size, and world-depth targets before they reach a profiler:
1. MESH_TRIANGLE_BUDGET: .obj/.gltf/.glb mesh whose triangle count exceeds --mesh-tri-budget
   (OBJ faces fan-triangulated; glTF/GLB counted from index or position accessor counts).
2. UNINSTANCED_MESH: one mesh (.glb/.obj/.gltf/.tres) placed by >= --instance-threshold
   MeshInstance3D nodes in one scene. Scattered repeats belong in a MultiMeshInstance3D.
3. SCENE_LIGHT_BUDGET: a .tscn with >= --light-budget light nodes (Omni/Spot/Directional).
4. PARTICLE_BUDGET: a .tscn whose summed GPUParticles3D + CPUParticles3D `amount` exceeds --particle-budget.
5. PER_FRAME_ALLOCATION: inside _process/_physics_process, load(), .new(), .instantiate() are HIGH;
   get_nodes_in_group(), find_children(), get_children(), duplicate(), get_overlapping_bodies() are MEDIUM.
6. UNPOOLED_AUDIO: AudioStreamPlayer(2D|3D).new() inside a function other than _ready/_init, in a .gd
   file that never mentions "pool" (case-insensitive).
7. BUDGET_SUMMARY: INFO line per .tscn with lights, particle emitters or mesh nodes (counts only).
8. UNREADABLE_FILE: INFO when a mesh, scene or script cannot be read or parsed (never hidden silently).

Skips .godot/, addons/, tests/ and other hidden directories. Comments and string literal contents are
ignored when matching code patterns. Only HIGH and MEDIUM findings affect --strict; INFO never does.

Usage:
    python3 godot_perf_audit.py <project_dir> [--strict] [--json] [--mesh-tri-budget N]
                                [--instance-threshold N] [--light-budget N] [--particle-budget N]
"""

import argparse
import json
import os
import re
import struct
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

DEFAULT_MESH_TRI_BUDGET = 15000
DEFAULT_INSTANCE_THRESHOLD = 16
DEFAULT_LIGHT_BUDGET = 24
DEFAULT_PARTICLE_BUDGET = 1500
DEFAULT_PARTICLE_AMOUNT = 8  # Godot default `amount` when the key is absent from the node

GL_TRIANGLES = 4
GLB_MAGIC = 0x46546C67  # "glTF" read as a little-endian u32
GLB_CHUNK_JSON = 0x4E4F534A  # "JSON"

MESH_SUFFIXES = (".obj", ".gltf", ".glb")
SCENE_MESH_SUFFIXES = (".glb", ".obj", ".gltf", ".tres")
SCAN_SUFFIXES = (".gd", ".tscn") + MESH_SUFFIXES
SKIP_DIR_NAMES = ("addons", "tests")
LIGHT_TYPES = ("OmniLight3D", "SpotLight3D", "DirectionalLight3D")
PARTICLE_TYPES = ("GPUParticles3D", "CPUParticles3D")
PER_FRAME_FUNCS = ("_process", "_physics_process")
AUDIO_OK_FUNCS = ("_ready", "_init")
SEVERITY_ORDER = {"HIGH": 0, "MEDIUM": 1, "INFO": 2}

FUNC_DEF_RE = re.compile(r"^(?:static\s+)?func\s+([A-Za-z_]\w*)\s*\(")
PER_FRAME_PATTERNS = [
    ("load()", re.compile(r"\bload\("), "HIGH"),
    (".new()", re.compile(r"\.new\("), "HIGH"),
    (".instantiate()", re.compile(r"\.instantiate\("), "HIGH"),
    ("get_nodes_in_group()", re.compile(r"\bget_nodes_in_group\("), "MEDIUM"),
    ("find_children()", re.compile(r"\bfind_children\("), "MEDIUM"),
    ("get_children()", re.compile(r"\bget_children\("), "MEDIUM"),
    ("duplicate()", re.compile(r"\bduplicate\("), "MEDIUM"),
    ("get_overlapping_bodies()", re.compile(r"\bget_overlapping_bodies\("), "MEDIUM"),
]
AUDIO_NEW_RE = re.compile(r"\b(AudioStreamPlayer(?:2D|3D)?)\.new\(")
SECTION_RE = re.compile(r"^\[(\w+)(.*)\]\s*$")
ATTR_RE = re.compile(r'(\w+)=("(?:[^"\\]|\\.)*"|[^\s\]]+)')
MESH_REF_RE = re.compile(r'^mesh\s*=\s*ExtResource\(\s*"?([^")\s]+)"?\s*\)')
AMOUNT_RE = re.compile(r"^amount\s*=\s*(\d+)\b")
PROJECT_NAME_RE = re.compile(r'^config/name\s*=\s*"(.*)"\s*$', re.MULTILINE)


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def add_finding(report: Dict[str, Any], severity: str, category: str, file: str,
                line: int, func: str, message: str) -> None:
    report["findings"].append({
        "severity": severity,
        "category": category,
        "file": file,
        "line": line,
        "func": func,
        "message": message,
    })


def _as_list(value: Any) -> List[Any]:
    return value if isinstance(value, list) else []


def _as_dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _skip_dir(name: str) -> bool:
    return name.startswith(".") or name in SKIP_DIR_NAMES


def iter_scan_files(project_root: Path) -> List[Path]:
    found: List[Path] = []
    for dirpath, dirnames, filenames in os.walk(project_root):
        dirnames[:] = [d for d in dirnames if not _skip_dir(d)]
        for name in filenames:
            if Path(name).suffix.lower() in SCAN_SUFFIXES:
                found.append(Path(dirpath) / name)
    return sorted(found)


def read_project_name(project_root: Path) -> str:
    try:
        text = (project_root / "project.godot").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return project_root.name
    match = PROJECT_NAME_RE.search(text)
    if match and match.group(1).strip():
        return match.group(1)
    return project_root.name


def code_only(line: str) -> str:
    """Return the line without its trailing comment, with string literal contents blanked.

    Quotes are kept so the shape survives, but text inside "..." or '...' can never match a
    call pattern, and a '#' inside a string does not start a comment.
    """
    out: List[str] = []
    quote: Optional[str] = None
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if quote is not None:
            if ch == "\\" and i + 1 < n:
                out.append("  ")
                i += 2
                continue
            if ch == quote:
                quote = None
                out.append(ch)
            else:
                out.append(" ")
            i += 1
            continue
        if ch == "#":
            break
        if ch in ("'", '"'):
            quote = ch
        out.append(ch)
        i += 1
    return "".join(out)


# ---------------------------------------------------------------------------
# Rule 1: mesh triangle counting
# ---------------------------------------------------------------------------

def count_obj_triangles(path: Path) -> int:
    triangles = 0
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            parts = raw.split("#", 1)[0].split()
            if parts and parts[0] == "f":
                # A face with n vertices is a fan of max(0, n - 2) triangles.
                triangles += max(0, len(parts) - 3)
    return triangles


def read_glb_json(path: Path) -> Any:
    """Return the JSON chunk of a GLB container. The BIN chunk is never read."""
    size = path.stat().st_size
    with path.open("rb") as fh:
        header = fh.read(12)
        if len(header) < 12:
            raise ValueError("file too small for a GLB header")
        magic, _version, total_len = struct.unpack("<III", header)
        if magic != GLB_MAGIC:
            raise ValueError("bad GLB magic")
        limit = min(total_len, size)
        offset = 12
        while offset + 8 <= limit:
            fh.seek(offset)
            chunk_head = fh.read(8)
            if len(chunk_head) < 8:
                break
            chunk_len, chunk_type = struct.unpack("<II", chunk_head)
            body_start = offset + 8
            if body_start + chunk_len > size:
                raise ValueError("chunk runs past end of file")
            if chunk_type == GLB_CHUNK_JSON:
                return json.loads(fh.read(chunk_len).decode("utf-8"))
            offset = body_start + chunk_len
    raise ValueError("no JSON chunk found")


def count_gltf_triangles(doc: Any) -> int:
    """Triangles from a glTF JSON document. External buffers are never opened."""
    root = _as_dict(doc)
    accessors = _as_list(root.get("accessors"))

    def accessor_count(index: Any) -> int:
        if isinstance(index, bool) or not isinstance(index, int):
            return 0
        if not 0 <= index < len(accessors):
            return 0
        count = _as_dict(accessors[index]).get("count")
        return count if isinstance(count, int) and not isinstance(count, bool) else 0

    triangles = 0
    for mesh in _as_list(root.get("meshes")):
        for prim in _as_list(_as_dict(mesh).get("primitives")):
            prim_d = _as_dict(prim)
            if prim_d.get("mode", GL_TRIANGLES) != GL_TRIANGLES:
                continue
            if "indices" in prim_d:
                count = accessor_count(prim_d["indices"])
            else:
                count = accessor_count(_as_dict(prim_d.get("attributes")).get("POSITION"))
            triangles += count // 3
    return triangles


def count_mesh_triangles(path: Path) -> int:
    suffix = path.suffix.lower()
    if suffix == ".obj":
        return count_obj_triangles(path)
    if suffix == ".glb":
        return count_gltf_triangles(read_glb_json(path))
    if suffix == ".gltf":
        with path.open("r", encoding="utf-8-sig") as fh:
            return count_gltf_triangles(json.load(fh))
    raise ValueError(f"unsupported mesh type {suffix}")


def audit_mesh(rel: str, path: Path, mesh_tri_budget: int, report: Dict[str, Any]) -> None:
    try:
        triangles = count_mesh_triangles(path)
    except (OSError, ValueError, struct.error) as exc:
        add_finding(report, "INFO", "UNREADABLE_FILE", rel, 1, "mesh",
                    f"could not count triangles ({exc}); mesh is excluded from the budget check.")
        return
    report["mesh_triangles"].append({"file": rel, "triangles": triangles})
    if triangles > mesh_tri_budget:
        add_finding(report, "MEDIUM", "MESH_TRIANGLE_BUDGET", rel, 1, "mesh",
                    f"mesh has {triangles} triangles, over the {mesh_tri_budget} budget; decimate it or split it into LODs.")


# ---------------------------------------------------------------------------
# Rules 2, 3, 4, 7: .tscn scene parsing and budgets
# ---------------------------------------------------------------------------

def _parse_attrs(text: str) -> Dict[str, str]:
    attrs: Dict[str, str] = {}
    for key, value in ATTR_RE.findall(text):
        if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
            value = value[1:-1]
        attrs[key] = value
    return attrs


def parse_tscn(text: str) -> Dict[str, Any]:
    """Collect ext_resource paths and [node] sections (type, mesh id, particle amount)."""
    ext_paths: Dict[str, str] = {}
    nodes: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None
    for line_no, raw in enumerate(text.splitlines(), start=1):
        if raw.startswith("["):
            current = None
            match = SECTION_RE.match(raw.rstrip())
            if not match:
                continue
            kind, attrs = match.group(1), _parse_attrs(match.group(2))
            if kind == "ext_resource" and "id" in attrs and "path" in attrs:
                ext_paths[attrs["id"]] = attrs["path"]
            elif kind == "node":
                current = {
                    "name": attrs.get("name", ""),
                    "type": attrs.get("type", ""),
                    "line": line_no,
                    "mesh_ext": None,
                    "amount": None,
                }
                nodes.append(current)
            continue
        if current is None:
            continue
        prop = raw.strip()
        mesh_match = MESH_REF_RE.match(prop)
        if mesh_match and current["mesh_ext"] is None:
            current["mesh_ext"] = mesh_match.group(1)
        amount_match = AMOUNT_RE.match(prop)
        if amount_match:
            current["amount"] = int(amount_match.group(1))
    return {"ext_paths": ext_paths, "nodes": nodes}


def audit_scene(rel: str, text: str, report: Dict[str, Any], instance_threshold: int,
                light_budget: int, particle_budget: int) -> None:
    parsed = parse_tscn(text)
    ext_paths: Dict[str, str] = parsed["ext_paths"]
    nodes: List[Dict[str, Any]] = parsed["nodes"]

    lights = [n for n in nodes if n["type"] in LIGHT_TYPES]
    particles = [n for n in nodes if n["type"] in PARTICLE_TYPES]
    mesh_nodes = [n for n in nodes if n["type"] == "MeshInstance3D"]
    particle_total = sum(
        DEFAULT_PARTICLE_AMOUNT if n["amount"] is None else n["amount"] for n in particles
    )

    # Rule 2: one mesh resource placed many times as separate MeshInstance3D nodes.
    by_mesh: Dict[str, List[Dict[str, Any]]] = {}
    for node in mesh_nodes:
        ext_id = node["mesh_ext"]
        if ext_id is None:
            continue
        if ext_paths.get(ext_id, "").lower().endswith(SCENE_MESH_SUFFIXES):
            by_mesh.setdefault(ext_id, []).append(node)
    for ext_id, group in by_mesh.items():
        if len(group) >= instance_threshold:
            add_finding(report, "MEDIUM", "UNINSTANCED_MESH", rel, group[0]["line"], "scene",
                        f"{len(group)} MeshInstance3D nodes share mesh {ext_paths[ext_id]}; "
                        "use a MultiMeshInstance3D for scattered repeats.")

    # Rule 3: total light count.
    if lights and len(lights) >= light_budget:
        add_finding(report, "MEDIUM", "SCENE_LIGHT_BUDGET", rel, lights[0]["line"], "scene",
                    f"{len(lights)} light nodes (Omni/Spot/Directional), at or over the {light_budget} budget; "
                    "bake, cull or share fixtures.")

    # Rule 4: summed particle amount across GPU and CPU emitters.
    if particles and particle_total > particle_budget:
        add_finding(report, "MEDIUM", "PARTICLE_BUDGET", rel, particles[0]["line"], "scene",
                    f"particle amount totals {particle_total} across {len(particles)} emitter(s), "
                    f"over the {particle_budget} budget.")

    # Rule 7: counts for every scene that carries lights, particles or meshes.
    if lights or particles or mesh_nodes:
        add_finding(report, "INFO", "BUDGET_SUMMARY", rel, 1, "scene",
                    f"lights={len(lights)} particles_amount={particle_total} mesh_nodes={len(mesh_nodes)}")


# ---------------------------------------------------------------------------
# Rules 5 and 6: GDScript function splitting and call matching
# ---------------------------------------------------------------------------

def extract_functions(lines: List[str]) -> List[Dict[str, Any]]:
    """Split a GDScript file into top-level (column-0) functions.

    A body runs until the next column-0 non-empty, non-comment line. That ends it for
    annotations (@rpc, @export, @onready), var, const, signal, enum, class_name and the next func.
    """
    funcs: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None
    for idx, raw in enumerate(lines, start=1):
        match = FUNC_DEF_RE.match(raw)
        if match:
            if current is not None:
                funcs.append(current)
            current = {"name": match.group(1), "start_line": idx, "body": []}
            continue
        if current is None:
            continue
        if not raw.strip() or raw[0] in (" ", "\t") or raw.startswith("#"):
            current["body"].append((idx, raw))
            continue
        funcs.append(current)
        current = None
    if current is not None:
        funcs.append(current)
    return funcs


def audit_script(rel: str, text: str, report: Dict[str, Any]) -> None:
    has_pool_word = "pool" in text.lower()
    for fn in extract_functions(text.splitlines()):
        name = fn["name"]
        body: List[Tuple[int, str]] = fn["body"]

        if name in PER_FRAME_FUNCS:
            for line_no, raw in body:
                hits = [(label, sev) for label, pattern, sev in PER_FRAME_PATTERNS
                        if pattern.search(code_only(raw))]
                if not hits:
                    continue
                severity = "HIGH" if any(sev == "HIGH" for _, sev in hits) else "MEDIUM"
                callees = ", ".join(label for label, _ in hits)
                add_finding(report, severity, "PER_FRAME_ALLOCATION", rel, line_no, name,
                            f"{callees} inside `{name}` runs every frame; cache it or hoist it to `_ready`.")

        if name in AUDIO_OK_FUNCS or has_pool_word:
            continue
        for line_no, raw in body:
            match = AUDIO_NEW_RE.search(code_only(raw))
            if match:
                add_finding(report, "MEDIUM", "UNPOOLED_AUDIO", rel, line_no, name,
                            f"per-hit audio player allocation `{match.group(1)}.new()` in `{name}`; "
                            "use a pooled bank.")


# ---------------------------------------------------------------------------
# Orchestration and output
# ---------------------------------------------------------------------------

def audit_project(project_root: Path,
                  mesh_tri_budget: int = DEFAULT_MESH_TRI_BUDGET,
                  instance_threshold: int = DEFAULT_INSTANCE_THRESHOLD,
                  light_budget: int = DEFAULT_LIGHT_BUDGET,
                  particle_budget: int = DEFAULT_PARTICLE_BUDGET) -> Dict[str, Any]:
    report: Dict[str, Any] = {
        "project": read_project_name(project_root),
        "findings": [],
        "mesh_triangles": [],
        "scanned": {"gd": 0, "tscn": 0, "mesh": 0},
        "summary": {"high": 0, "medium": 0, "info": 0},
    }

    for path in iter_scan_files(project_root):
        rel = path.relative_to(project_root).as_posix()
        suffix = path.suffix.lower()
        if suffix in MESH_SUFFIXES:
            report["scanned"]["mesh"] += 1
            audit_mesh(rel, path, mesh_tri_budget, report)
            continue
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError as exc:
            add_finding(report, "INFO", "UNREADABLE_FILE", rel, 1, "file",
                        f"could not read file ({exc.strerror or exc}).")
            continue
        if suffix == ".gd":
            report["scanned"]["gd"] += 1
            audit_script(rel, text, report)
        elif suffix == ".tscn":
            report["scanned"]["tscn"] += 1
            audit_scene(rel, text, report, instance_threshold, light_budget, particle_budget)

    report["findings"].sort(key=lambda f: (SEVERITY_ORDER.get(f["severity"], 9), f["file"], f["line"]))
    for finding in report["findings"]:
        report["summary"][finding["severity"].lower()] += 1
    return report


def print_human_report(report: Dict[str, Any]) -> None:
    s = report["summary"]
    print(f"=== Godot 4 Performance Budget Audit: {report['project']} ===")
    for f in report["findings"]:
        print(f"[{f['severity']}][{f['category']}] {f['file']}:{f['line']} ({f['func']}): {f['message']}")
    print(f"Summary: {s['high']} high, {s['medium']} medium, {s['info']} info.")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Static performance budget auditor for Godot 4 projects (meshes, scenes, particles, per-frame allocations)."
    )
    parser.add_argument("project_dir", help="Path to Godot 4 project directory")
    parser.add_argument("--strict", action="store_true",
                        help="Exit 1 if any HIGH or MEDIUM finding exists (INFO never fails)")
    parser.add_argument("--json", action="store_true", help="Output structured JSON report")
    parser.add_argument("--mesh-tri-budget", type=int, default=DEFAULT_MESH_TRI_BUDGET,
                        help=f"Max triangles per mesh file (default {DEFAULT_MESH_TRI_BUDGET})")
    parser.add_argument("--instance-threshold", type=int, default=DEFAULT_INSTANCE_THRESHOLD,
                        help=f"MeshInstance3D nodes sharing one mesh per scene before flagging (default {DEFAULT_INSTANCE_THRESHOLD})")
    parser.add_argument("--light-budget", type=int, default=DEFAULT_LIGHT_BUDGET,
                        help=f"Light nodes per scene before flagging (default {DEFAULT_LIGHT_BUDGET})")
    parser.add_argument("--particle-budget", type=int, default=DEFAULT_PARTICLE_BUDGET,
                        help=f"Summed particle amount per scene before flagging (default {DEFAULT_PARTICLE_BUDGET})")
    args = parser.parse_args()

    project_root = Path(args.project_dir).resolve()
    if not (project_root / "project.godot").is_file():
        print(f"[ERROR] project.godot not found in {project_root}", file=sys.stderr)
        return 2

    report = audit_project(
        project_root,
        mesh_tri_budget=args.mesh_tri_budget,
        instance_threshold=args.instance_threshold,
        light_budget=args.light_budget,
        particle_budget=args.particle_budget,
    )
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print_human_report(report)

    if args.strict and (report["summary"]["high"] > 0 or report["summary"]["medium"] > 0):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
