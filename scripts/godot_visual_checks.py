#!/usr/bin/env python3
"""
godot_visual_checks.py (v12) - The six checks that a real build earned the hard way.

Each one exists because a build shipped a defect that every earlier gate passed:

1. Build manifest    - RELEASE_HANDOVER.md must name the commit the export came
                       from, and git HEAD must match it. A delivered build that
                       predated two fixes drifted from its handover.
2. Label readability - two Label3D nodes within 0.05 m of each other (smeared,
                       colliding glyphs), and a pixel_size so small the glyph
                       atlas minifies below ~14 px on screen.
3. Texture scale     - a texture that resolves can still show under 1.5 or over
                       40 repeats on a face, which reads as a flat colour wash
                       or as obvious tiling. tex_scale 0.16 on a 7 m face looked
                       like cream paint and was chased as a lighting bug.
4. Missing material  - a surface with no material, a StandardMaterial3D with no
                       texture and no vertex colour, or a ShaderMaterial whose
                       sampler uniform is unset, renders as a smooth flat slab.
5. Visual proof      - handled by godot_proof_crop.py: a crop counts only when
                       the object fills at least 60 percent of the frame.
6. Light audit scope - a light under the shot rig never lights the player, so
                       its energy is not a finding about the playable scene.

Every finding carries a file and a line, and every light finding says which
scope it belongs to.

Usage:
    Imported, not run: `godot_verify.py` calls the check functions directly.

        import godot_visual_checks as visual_checks
        errors, warnings, infos = visual_checks.check_light_scope(project_root)
"""

import math
import re
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import godot_scene_model as sm

MIN_LABEL_SEPARATION = 0.05      # metres; closer than this and two labels overlap
MIN_ONSCREEN_PX = 14.0           # below this the glyph atlas minifies into mush
TEXTURE_MIN_REPEATS = 1.5        # fewer repeats than this reads as a flat wash
TEXTURE_MAX_REPEATS = 40.0       # more than this reads as obvious tiling
LIGHT_ENERGY_CEILING = 8.0       # above this a scene light blows out nearby faces

MANIFEST_NAMES = ("RELEASE_HANDOVER.md", "release_handover.md", "RELEASE-HANDOVER.md")
STRICT_COMMIT_RE = re.compile(
    r"(?im)^\s*[-*|>\s]*\**\s*(?:commit(?:\s+hash)?|git\s+head|head\s+commit)\s*\**\s*[:=]?\s*\**\s*`?([0-9a-f]{7,40})`?"
)
LOOSE_COMMIT_RE = re.compile(r"(?im)^(?=[^\n]*\bcommit\b)[^\n]*?\b([0-9a-f]{7,40})\b")

SHOT_TOKENS = {
    "shot", "shots", "screenshot", "screenshots", "capture", "captures",
    "photo", "photos", "photoshoot", "preset", "presets", "turntable",
    "showcase", "render", "renders", "cinematic", "beauty",
}
LIGHT_TYPES = ("OmniLight3D", "SpotLight3D", "DirectionalLight3D")
PRIMITIVE_SINGLE_SURFACE = {
    "BoxMesh", "PlaneMesh", "QuadMesh", "SphereMesh", "CylinderMesh",
    "PrismMesh", "CapsuleMesh", "TorusMesh",
}
PER_FACE_SCALE_KEYS = {"uv1_scale", "uv2_scale", "uv_scale", "detail_uv_scale", "albedo_uv_scale"}
PER_METRE_SCALE_KEYS = {
    "tex_scale", "texture_scale", "triplanar_scale", "world_uv_scale",
    "uv_world_scale", "world_scale", "tile_scale", "repeat_scale", "scale",
}
SHADER_SCALE_UNIFORM_RE = re.compile(
    r"uniform\s+float\s+([A-Za-z_]\w*)\s*(?::\s*hint_range\([^)]*\))?\s*(?:=\s*([-0-9.]+))?\s*;"
)
SHADER_SAMPLER_UNIFORM_RE = re.compile(r"uniform\s+sampler\w*\s+([A-Za-z_]\w*)\s*(?::[^;]*)?;")
VIEWPORT_HEIGHT_RE = re.compile(r"(?:display/)?window/size/viewport_height\s*=\s*(\d+)")


def _scenes(project_root: Path):
    for path in sorted(project_root.rglob("*.tscn")):
        if ".godot" in path.parts:
            continue
        scene = sm.parse_scene(path, project_root)
        if scene is not None:
            yield scene


def _read_project_viewport_height(project_root: Path) -> int:
    try:
        text = (project_root / "project.godot").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return 1152
    m = VIEWPORT_HEIGHT_RE.search(text)
    return int(m.group(1)) if m else 1152


# ---------------------------------------------------------------------------
# 1. Build manifest
# ---------------------------------------------------------------------------

def _git(project_root: Path, *args: str) -> Tuple[Optional[str], str]:
    try:
        proc = subprocess.run(
            ["git", "-C", str(project_root), *args],
            capture_output=True, text=True, timeout=15,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"git could not run ({exc.__class__.__name__})"
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip().splitlines()
        return None, detail[0][:200] if detail else f"git exited {proc.returncode}"
    return proc.stdout.strip(), ""


def check_build_manifest(project_root: Path) -> Tuple[List[str], List[str], List[str]]:
    """The handover must name the commit the export came from, and HEAD must be that commit."""
    errors: List[str] = []
    warnings: List[str] = []
    infos: List[str] = []

    manifest = None
    for name in MANIFEST_NAMES:
        candidate = project_root / name
        if candidate.exists():
            manifest = candidate
            break

    head, head_error = _git(project_root, "rev-parse", "HEAD")

    if manifest is None:
        warnings.append(
            "[WARN] Build manifest: no RELEASE_HANDOVER.md at the project root. An export with no recorded "
            "commit cannot be tied to the tree it came from, which is how a delivered build predates its own "
            "fixes. Add RELEASE_HANDOVER.md with a `Commit: <git rev-parse HEAD>` line."
        )
        return errors, warnings, infos

    rel = manifest.name
    text = manifest.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    recorded: Optional[str] = None
    recorded_line = 0
    for idx, line in enumerate(lines, start=1):
        m = STRICT_COMMIT_RE.search(line) or LOOSE_COMMIT_RE.search(line)
        if m:
            recorded = m.group(1).lower()
            recorded_line = idx
            break

    if recorded is None:
        errors.append(
            f"[ERROR] {rel}: the handover carries no commit hash. Add a line `Commit: <git rev-parse HEAD>` "
            "so the export can be tied to the tree it came from."
        )
        return errors, warnings, infos

    if head is None:
        warnings.append(
            f"[WARN] {rel}:{recorded_line}: names commit {recorded}, but the tree's commit cannot be read "
            f"({head_error}). Build manifest NOT ASSESSED: export inside a git checkout so HEAD can be compared."
        )
        return errors, warnings, infos

    if not (head.startswith(recorded) or recorded.startswith(head)):
        errors.append(
            f"[ERROR] {rel}:{recorded_line}: the handover names commit {recorded} but git HEAD is {head[:12]}. "
            "The export came from a different tree than the handover claims, so the delivered build predates "
            "every commit made after the named one. Re-export from HEAD, or correct the handover if the hash "
            "is wrong."
        )
    else:
        infos.append(f"[INFO] Build manifest: handover commit {recorded[:12]} matches git HEAD {head[:12]}.")

    status, status_error = _git(project_root, "status", "--porcelain")
    if status:
        paths = [ln[3:].strip() for ln in status.splitlines() if ln.strip()]
        other = [p for p in paths if p != rel]
        if other:
            infos.append(
                f"[INFO] Build manifest: {len(other)} uncommitted change(s) beyond the handover "
                f"({', '.join(other[:4])}). The export carries work that HEAD ({head[:12]}) does not contain, "
                "so the recorded commit understates the build."
            )
        else:
            infos.append(
                f"[INFO] Build manifest: only {rel} is uncommitted, which is expected when the handover is "
                f"written at release time for HEAD {head[:12]}."
            )
    elif status_error and not status_error.startswith("git could not run"):
        infos.append(f"[INFO] Build manifest: working-tree state not read ({status_error}).")

    return errors, warnings, infos


# ---------------------------------------------------------------------------
# 2. Label readability
# ---------------------------------------------------------------------------

def _label_font_size(node: sm.SceneNode) -> float:
    return node.float_prop("font_size", 32.0)


def _label_pixel_size(node: sm.SceneNode) -> float:
    return node.float_prop("pixel_size", 0.005)


def check_label_readability(project_root: Path) -> Tuple[List[str], List[str], List[str]]:
    """Duplicate Label3D positions, and glyphs that shrink below 14 px on screen."""
    warnings: List[str] = []
    infos: List[str] = []
    viewport_h = _read_project_viewport_height(project_root)

    for scene in _scenes(project_root):
        labels = scene.of_type("Label3D")
        if not labels:
            continue
        transforms = sm.global_transforms(scene)

        # (a) two labels in the same place: the glyphs collide and read as a smear.
        for i in range(len(labels)):
            for j in range(i + 1, len(labels)):
                a, b = labels[i], labels[j]
                if a.parent != b.parent:
                    continue
                pa = transforms.get(a.path, (sm.IDENTITY, (0.0, 0.0, 0.0)))[1]
                pb = transforms.get(b.path, (sm.IDENTITY, (0.0, 0.0, 0.0)))[1]
                gap = sm.distance(pa, pb)
                if gap < MIN_LABEL_SEPARATION:
                    parent = a.parent if a.parent not in ("", ".") else "the scene root"
                    warnings.append(
                        f"[WARN] {scene.rel}:{b.line} (Label3D `{b.name}`): {gap:.3f} m from Label3D "
                        f"`{a.name}` at line {a.line} under `{parent}`. Two labels that close draw on top of "
                        "each other, so the glyphs collide and read as one smear. Move one, or merge the text "
                        "into a single label."
                    )

        # (b) a pixel_size so small the glyph atlas minifies at the viewing distance.
        cameras = [c for c in scene.of_type("Camera3D") if not c.instanced]
        for label in labels:
            if label.bool_prop("fixed_size", False):
                infos.append(
                    f"[INFO] {scene.rel}:{label.line} (Label3D `{label.name}`): `fixed_size` is on, so the "
                    "label is drawn at a constant screen size and the pixel-size check does not apply."
                )
                continue
            world_h = _label_font_size(label) * _label_pixel_size(label)
            if not cameras:
                infos.append(
                    f"[INFO] {scene.rel}:{label.line} (Label3D `{label.name}`): no Camera3D in this scene, so "
                    f"the on-screen height of its {world_h:.3f} m glyphs is NOT ASSESSED."
                )
                continue
            best: Optional[Tuple[float, str, float, float, bool]] = None
            for cam in cameras:
                basis, origin = transforms.get(cam.path, (sm.IDENTITY, (0.0, 0.0, 0.0)))
                label_origin = transforms.get(label.path, (sm.IDENTITY, (0.0, 0.0, 0.0)))[1]
                dist = sm.distance(origin, label_origin)
                if dist < 0.01:
                    dist = 0.01
                if cam.float_prop("projection", 0.0) >= 0.5:
                    infos.append(
                        f"[INFO] {scene.rel}:{label.line} (Label3D `{label.name}`): Camera3D `{cam.name}` is "
                        "orthographic, so its on-screen glyph height is NOT ASSESSED by this check."
                    )
                    continue
                fov = math.radians(cam.float_prop("fov", 75.0))
                if fov <= 0.001:
                    fov = math.radians(75.0)
                px = world_h * viewport_h / (2.0 * math.tan(fov / 2.0) * dist)
                if best is None or px > best[0]:
                    best = (px, cam.name, dist, math.degrees(fov), True)
            if best is None:
                continue
            px, cam_name, dist, fov_deg, _ = best
            if px < MIN_ONSCREEN_PX:
                need = MIN_ONSCREEN_PX * 2.0 * math.tan(math.radians(fov_deg) / 2.0) * dist / (
                    _label_font_size(label) * viewport_h)
                warnings.append(
                    f"[WARN] {scene.rel}:{label.line} (Label3D `{label.name}`): pixel_size "
                    f"{_label_pixel_size(label):.4f} with font_size {_label_font_size(label):.0f} gives "
                    f"{world_h:.3f} m glyphs, which is {px:.1f} px on screen from Camera3D `{cam_name}` at "
                    f"{dist:.1f} m (viewport {viewport_h} px, fov {fov_deg:.0f}). Under about "
                    f"{MIN_ONSCREEN_PX:.0f} px the glyph atlas minifies and the text smears into mush. Raise "
                    f"pixel_size to at least {need:.4f}, or read the label from closer."
                )
            else:
                infos.append(
                    f"[INFO] {scene.rel}:{label.line} (Label3D `{label.name}`): {px:.0f} px on screen from "
                    f"Camera3D `{cam_name}` at {dist:.1f} m."
                )

    return [], warnings, infos


# ---------------------------------------------------------------------------
# 3. Texture scale per face
# ---------------------------------------------------------------------------

def mesh_faces(mesh: Optional[sm.Resource]) -> List[Tuple[str, float, float]]:
    """Face label and the two in-plane lengths of each distinct face, in metres."""
    if mesh is None:
        return []
    mtype = mesh.type
    if mtype == "BoxMesh":
        size = sm.vec3(mesh.prop("size", "") or "") or (2.0, 2.0, 2.0)
        return [("X", size[1], size[2]), ("Y", size[0], size[2]), ("Z", size[0], size[1])]
    if mtype in ("PlaneMesh", "QuadMesh"):
        size2 = sm.vec2(mesh.prop("size", "") or "") or (2.0, 2.0)
        return [("front", size2[0], size2[1])]
    if mtype == "PrismMesh":
        size = sm.vec3(mesh.prop("size", "") or "") or (2.0, 2.0, 2.0)
        return [("front", size[0], size[1]), ("side", size[2], size[1])]
    if mtype in ("CylinderMesh", "SphereMesh"):
        radius = max(mesh.float_prop("top_radius", 0.5), mesh.float_prop("bottom_radius", 0.5))
        if mtype == "SphereMesh":
            radius = mesh.float_prop("radius", 0.5)
        height = mesh.float_prop("height", 2.0 if mtype == "CylinderMesh" else 1.0)
        return [("side", 2.0 * math.pi * radius, height)]
    return []


class MaterialView:
    """A material's effective type and properties, read through to an external .tres."""

    __slots__ = ("type", "props", "scene", "label")

    def __init__(self, rtype: str, props: Dict[str, str], scene: Optional[sm.Scene], label: str) -> None:
        self.type = rtype
        self.props = props
        self.scene = scene
        self.label = label

    def prop(self, key: str, default: Optional[str] = None) -> Optional[str]:
        return self.props.get(key, default)

    def bool_prop(self, key: str, default: bool) -> bool:
        raw = self.props.get(key)
        return default if raw is None else raw.strip().lower() == "true"

    def res_ref(self, key: str) -> Optional[str]:
        raw = self.props.get(key)
        if raw is None:
            return None
        m = re.search(r'(?:Sub|Ext)Resource\(\s*"([^"]+)"\s*\)', raw)
        return m.group(1) if m else None

    def resource(self, rid: Optional[str]) -> Optional[sm.Resource]:
        return self.scene.resource(rid) if self.scene is not None else None


def _material_view(scene: sm.Scene, mat: sm.Resource, project_root: Path,
                   cache: Dict[Tuple[str, str, str], MaterialView]) -> MaterialView:
    """Resolve a material, following an ExtResource into its .tres so its own properties count."""
    key = (scene.rel, mat.id, mat.path)
    if key in cache:
        return cache[key]
    view: Optional[MaterialView] = None
    if mat.kind == "ext_resource" and mat.path.startswith("res://") and mat.path.endswith(".tres"):
        tres_path = project_root / mat.path[len("res://"):]
        file_key = ("file", str(tres_path), "")
        tres = cache.get(file_key)
        if tres is None:
            tres_scene = sm.parse_scene(tres_path, project_root)
            tres = (MaterialView(tres_scene.main.type or mat.type, tres_scene.main.props, tres_scene, mat.path)
                    if tres_scene is not None and tres_scene.main is not None
                    else MaterialView(mat.type, {}, None, mat.path))
            cache[file_key] = tres
        view = tres
    if view is None:
        view = MaterialView(mat.type, mat.props, scene, _material_path(scene, mat))
    cache[key] = view
    return view


def _shader_uniforms(shader_path: Path) -> Dict[str, str]:
    """Uniform name -> declared default text, for one .gdshader file."""
    try:
        text = shader_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    out: Dict[str, str] = {}
    for line in text.splitlines():
        code = line.split("//", 1)[0]
        m = SHADER_SCALE_UNIFORM_RE.search(code)
        if m:
            out[m.group(1)] = (m.group(2) or "").strip()
    return out


def _shader_samplers(shader_path: Path) -> List[str]:
    try:
        text = shader_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    names: List[str] = []
    for line in text.splitlines():
        code = line.split("//", 1)[0]
        m = SHADER_SAMPLER_UNIFORM_RE.search(code)
        if m:
            names.append(m.group(1))
    return names


def _resolve_material(scene: sm.Scene, node: sm.SceneNode, mesh: Optional[sm.Resource],
                      surface: int) -> Optional[sm.Resource]:
    """The material resource a surface actually uses."""
    override = node.res_ref("material_override")
    if override:
        return scene.resource(override)
    if mesh is not None:
        per_surface = mesh.prop(f"surface_material_{surface}")
        if per_surface:
            rid = re.search(r'(?:Sub|Ext)Resource\(\s*"([^"]+)"\s*\)', per_surface)
            if rid:
                return scene.resource(rid.group(1))
        shared = mesh.prop("material")
        if shared:
            rid = re.search(r'(?:Sub|Ext)Resource\(\s*"([^"]+)"\s*\)', shared)
            if rid:
                return scene.resource(rid.group(1))
    return None


def _material_path(scene: sm.Scene, mat: sm.Resource) -> str:
    if mat.kind == "ext_resource" and mat.path:
        return mat.path
    return f"sub_resource {mat.id}" if mat.id else "inline resource"


def _scale_rate(view: MaterialView, project_root: Path) -> Tuple[Optional[float], str, str]:
    """Return (rate, mode, description); mode is 'per-metre' or 'per-face'."""
    if view.type in ("StandardMaterial3D", "ORMMaterial3D"):
        raw = view.prop("uv1_scale")
        if not raw:
            return None, "", ""
        scale = sm.vec3(raw) or (1.0, 1.0, 1.0)
        if abs(scale[0] - 1.0) < 1e-6 and abs(scale[1] - 1.0) < 1e-6:
            return None, "", ""
        return scale[0], "per-face", f"uv1_scale {scale[0]:.3g} repeats per face"

    if view.type == "ShaderMaterial":
        shader = view.resource(view.res_ref("shader"))
        if shader is None or not shader.path.startswith("res://"):
            return None, "", ""
        shader_file = project_root / shader.path[len("res://"):]
        if not _shader_samplers(shader_file):
            return None, "", ""
        defaults = _shader_uniforms(shader_file)
        best: Optional[Tuple[float, str, str]] = None
        for name, default in defaults.items():
            set_raw = view.prop(f"shader_parameter/{name}") or view.prop(f"shader_param/{name}")
            value_text = set_raw if set_raw is not None else default
            if not value_text:
                continue
            nums = sm.floats(value_text)
            if not nums or nums[0] <= 0.0:
                continue
            value = nums[0]
            mode = "per-face" if name in PER_FACE_SCALE_KEYS else "per-metre"
            label = f"{name} {value:.3g} " + ("repeats/m" if mode == "per-metre" else "repeats/face")
            if best is None or value < best[0]:
                best = (value, mode, label)
        if best is None:
            return None, "", ""
        return best[0], best[1], best[2]
    return None, "", ""


def check_texture_scale(project_root: Path) -> Tuple[List[str], List[str], List[str]]:
    """Warn when a face shows under 1.5 or over 40 texture repeats."""
    warnings: List[str] = []
    infos: List[str] = []
    cache: Dict[Tuple[str, str, str], MaterialView] = {}

    for scene in _scenes(project_root):
        transforms = sm.global_transforms(scene)
        for node in scene.of_type("MeshInstance3D"):
            mesh = scene.resource(node.res_ref("mesh"))
            faces = mesh_faces(mesh)
            if not faces:
                continue
            mat = _resolve_material(scene, node, mesh, 0)
            if mat is None:
                continue
            view = _material_view(scene, mat, project_root, cache)
            rate, mode, label = _scale_rate(view, project_root)
            if rate is None:
                continue
            basis = transforms.get(node.path, (sm.IDENTITY, (0.0, 0.0, 0.0)))[0]
            scales = sm.axis_scales(basis)
            if mode == "per-face":
                scales = (1.0, 1.0, 1.0)

            low: List[str] = []
            high: List[str] = []
            for name, a, b in faces:
                if mode == "per-metre":
                    if name == "X":
                        dims = (a * scales[2], b * scales[1])
                    elif name == "Y":
                        dims = (a * scales[0], b * scales[2])
                    elif name == "Z":
                        dims = (a * scales[0], b * scales[1])
                    else:
                        dims = (a, b)
                    repeats = (dims[0] * rate, dims[1] * rate)
                    shown = f"{name} face {dims[0]:.1f}x{dims[1]:.1f} m shows {min(repeats):.2f}"
                else:
                    repeats = (a * rate, b * rate)
                    shown = f"{name} face {a:.1f}x{b:.1f} m shows {min(repeats):.2f}"
                if min(repeats) < TEXTURE_MIN_REPEATS:
                    low.append(shown)
                elif max(repeats) > TEXTURE_MAX_REPEATS:
                    high.append(shown)

            mesh_type = mesh.type if mesh is not None else "mesh"
            if low:
                warnings.append(
                    f"[WARN] {scene.rel}:{node.line} (MeshInstance3D `{node.name}`, {mesh_type} on "
                    f"{view.label}, {label}): {', '.join(low)} repeats. Under {TEXTURE_MIN_REPEATS:.1f} "
                    "repeats a texture reads as a flat colour wash, which is exactly what gets chased as a "
                    "lighting fault. Raise the scale or split the face."
                )
            if high:
                warnings.append(
                    f"[WARN] {scene.rel}:{node.line} (MeshInstance3D `{node.name}`, {mesh_type} on "
                    f"{view.label}, {label}): {', '.join(high)} repeats. Over {TEXTURE_MAX_REPEATS:.0f} "
                    "repeats the tiling is obvious at any distance. Lower the scale."
                )

    return [], warnings, infos


# ---------------------------------------------------------------------------
# 4. Missing material
# ---------------------------------------------------------------------------

def check_missing_materials(project_root: Path) -> Tuple[List[str], List[str], List[str]]:
    """Flag surfaces that will render as smooth flat slabs."""
    warnings: List[str] = []
    infos: List[str] = []
    cache: Dict[Tuple[str, str, str], MaterialView] = {}

    for scene in _scenes(project_root):
        for node in scene.of_type("MeshInstance3D"):
            if node.instanced:
                continue
            mesh = scene.resource(node.res_ref("mesh"))
            mesh_type = mesh.type if mesh is not None else "no mesh resource"
            surfaces = 1 if (mesh is not None and mesh.type in PRIMITIVE_SINGLE_SURFACE) else None

            if surfaces is None:
                if _resolve_material(scene, node, mesh, 0) is None and node.res_ref("material_override") is None:
                    warnings.append(
                        f"[WARN] {scene.rel}:{node.line} (MeshInstance3D `{node.name}`): no material on the "
                        f"mesh ({mesh_type}) and no material_override. Every surface renders as a smooth "
                        "flat slab that reads as a lighting fault. Assign a material."
                    )
                continue

            for surface in range(surfaces):
                mat = _resolve_material(scene, node, mesh, surface)
                if mat is None:
                    warnings.append(
                        f"[WARN] {scene.rel}:{node.line} (MeshInstance3D `{node.name}`): surface {surface} has "
                        f"no material (no material_override, no {mesh_type} material). It renders as a smooth "
                        "flat slab with no texture and no grain, which looks like a lighting fault. Assign a "
                        "material."
                    )
                    continue
                view = _material_view(scene, mat, project_root, cache)
                if view.type in ("StandardMaterial3D", "ORMMaterial3D"):
                    raw_tex = view.prop("albedo_texture")
                    has_tex = bool(raw_tex) and raw_tex.strip() != "null"
                    vcol = view.bool_prop("vertex_color_use_as_albedo", False)
                    if not has_tex and not vcol:
                        albedo = view.prop("albedo_color", "")
                        tint = f", albedo_color {albedo}" if albedo else ""
                        warnings.append(
                            f"[WARN] {scene.rel}:{node.line} (MeshInstance3D `{node.name}` surface {surface}, "
                            f"{view.type} {view.label}{tint}): no albedo_texture and "
                            "`vertex_color_use_as_albedo` is off, so the surface is one flat colour with no "
                            "grain. That reads as a smooth slab and gets mistaken for a lighting fault. Add a "
                            "texture, or turn on vertex colour if the mesh paints itself."
                        )
                elif view.type == "ShaderMaterial":
                    shader = view.resource(view.res_ref("shader"))
                    if shader is None or not shader.path.startswith("res://"):
                        continue
                    shader_file = project_root / shader.path[len("res://"):]
                    for name in _shader_samplers(shader_file):
                        raw = view.prop(f"shader_parameter/{name}") or view.prop(f"shader_param/{name}")
                        if raw is None or raw.strip() == "null":
                            warnings.append(
                                f"[WARN] {scene.rel}:{node.line} (MeshInstance3D `{node.name}` surface "
                                f"{surface}, ShaderMaterial {view.label}): the sampler uniform `{name}` of "
                                f"{shader.path} is unset. The shader samples nothing, so the surface renders "
                                f"as a flat slab. Set `shader_parameter/{name}`."
                            )
    return [], warnings, infos


# ---------------------------------------------------------------------------
# 6. Light audit scope
# ---------------------------------------------------------------------------

def _name_tokens(name: str) -> set:
    """Split a node name into words on separators and camelCase, so `ShotRig` gives {shot, rig}."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name)
    return {tok.lower() for tok in re.split(r"[^A-Za-z0-9]+", spaced) if tok}


def _scope_of(node: sm.SceneNode, scene: sm.Scene) -> Tuple[str, str]:
    """'shot-rig' when an ancestor names a capture rig, else 'scene'. Also returns the rig path."""
    chain = [node.name] + [a.name for a in scene.ancestors(node)]
    for index, name in enumerate(chain):
        tokens = _name_tokens(name)
        if tokens & SHOT_TOKENS:
            rig_path = "/".join(reversed(chain[index:]))
            return "shot-rig", rig_path
    return "scene", ""


def check_light_scope(project_root: Path) -> Tuple[List[str], List[str], List[str]]:
    """Label every light finding with the scope it belongs to."""
    warnings: List[str] = []
    infos: List[str] = []

    for scene in _scenes(project_root):
        lights = scene.of_type(*LIGHT_TYPES)
        if not lights:
            continue
        for light in lights:
            scope, rig = _scope_of(light, scene)
            energy = light.float_prop("light_energy", 1.0)
            if scope == "shot-rig":
                infos.append(
                    f"[INFO] {scene.rel}:{light.line} ({light.type} `{light.name}` [scope: shot-rig, under "
                    f"`/{rig}`]): light_energy {energy:g} belongs to the capture rig, not the playable scene. "
                    "It never lights the player, so it is excluded from the playable lighting audit."
                )
                if light.bool_prop("visible", True):
                    infos.append(
                        f"[INFO] {scene.rel}:{light.line} ({light.type} `{light.name}` [scope: shot-rig]): "
                        "also visible in the playable scene. Disable it outside capture, or the rig lights "
                        "the game too."
                    )
                continue
            if energy > LIGHT_ENERGY_CEILING:
                warnings.append(
                    f"[WARN] {scene.rel}:{light.line} ({light.type} `{light.name}` [scope: scene]): "
                    f"light_energy {energy:g} lights the playable scene and is above "
                    f"{LIGHT_ENERGY_CEILING:g}; it blows out every face near it. Prefer 1.5-4.5 with a "
                    "cinematic tonemapper."
                )
            else:
                infos.append(
                    f"[INFO] {scene.rel}:{light.line} ({light.type} `{light.name}` [scope: scene]): "
                    f"light_energy {energy:g}."
                )
    return [], warnings, infos


# ---------------------------------------------------------------------------
# 7. Determinism
# ---------------------------------------------------------------------------

GATE_NAME_HINTS = ("test", "gate", "audit", "check", "probe", "verify", "suite")
RANDOM_CALL_RE = re.compile(
    r"\b(?:randi|randf|randi_range|randf_range|rand_from_seed|randomize|shuffle|RandomNumberGenerator)\b"
)
RANDOMIZE_RE = re.compile(r"\brandomize\s*\(\s*\)")
SEED_INPUT_RE = re.compile(
    r"(--seed\b|\bconst\s+SEED\b|\bvar\s+seed\b|\bSEED\s*[:=]|\bseed\s*[:=]|"
    r"get_cmdline_user_args|get_cmdline_args|argparse|add_argument\(\s*[\"']--seed)",
    re.IGNORECASE,
)
SEED_PRINT_RE = re.compile(
    r"(?:print|prints|printerr|push_error|push_warning|log_info|logger)\w*\s*\([^\n]*\bseed\b",
    re.IGNORECASE,
)


def _is_gate_file(path: Path, project_root: Path) -> bool:
    parts = [p.lower() for p in path.relative_to(project_root).parts[:-1]]
    if "tests" in parts or "test" in parts or "gates" in parts:
        return True
    return any(hint in path.stem.lower() for hint in GATE_NAME_HINTS)


def _strip_code(line: str) -> str:
    return line.split("#", 1)[0]


def check_determinism(project_root: Path) -> Tuple[List[str], List[str], List[str]]:
    """A gate that reads generated world state must take, print, and honour a seed."""
    errors: List[str] = []
    warnings: List[str] = []
    infos: List[str] = []

    for pattern in ("*.gd", "*.py"):
        for path in sorted(project_root.rglob(pattern)):
            if ".godot" in path.parts or "addons" in path.parts:
                continue
            if not _is_gate_file(path, project_root):
                continue
            rel = path.relative_to(project_root).as_posix()
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            code = [_strip_code(ln) for ln in lines]
            random_lines = [(i, ln) for i, ln in enumerate(code, start=1) if RANDOM_CALL_RE.search(ln)]
            if not random_lines:
                continue
            randomize_line = next(
                (i for i, ln in random_lines if RANDOMIZE_RE.search(ln)), None
            )
            has_seed_input = any(SEED_INPUT_RE.search(ln) for ln in code)
            prints_seed = any(SEED_PRINT_RE.search(ln) for ln in code)

            if randomize_line is not None:
                errors.append(
                    f"[ERROR] {rel}:{randomize_line}: `randomize()` seeds from the clock, so this gate "
                    "changes its answer run to run: the same check read 0.0067 and then 0.0289 across the "
                    "threshold. Take the seed from `--seed`, print it, and refuse to run without one."
                )
            elif not has_seed_input:
                first = random_lines[0][0]
                errors.append(
                    f"[ERROR] {rel}:{first}: this gate reads generated world state with no explicit seed. "
                    "Without one the world seeds itself, so a threshold check swings across the line between "
                    "runs and hides real regressions. Accept `--seed`, print it, and refuse to run without it."
                )
            elif not prints_seed:
                first = random_lines[0][0]
                warnings.append(
                    f"[WARN] {rel}:{first}: the seed is taken but never printed. Every pass and fail line "
                    "must carry the seed, or a failure cannot be reproduced."
                )
            else:
                infos.append(f"[INFO] {rel}: gate takes a seed and prints it.")
    return errors, warnings, infos
