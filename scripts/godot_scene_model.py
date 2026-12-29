#!/usr/bin/env python3
"""
godot_scene_model.py (v12) - Zero-dependency reader for .tscn and .tres files.

The v12 visual checks need more than line matching: a duplicate Label3D is a
distance between two global positions, and a light belongs to the shot rig or
to the playable scene depending on its ancestors. Both need the node tree and
the transforms, which is what this module builds.

Nothing here renders or validates; it only turns text into nodes, resources and
global transforms.

Usage:
    Imported, not run. From a check in this directory:

        import godot_scene_model as sm
        nodes = sm.load_scene(Path("scenes/main.tscn"))
"""

import math
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

SECTION_RE = re.compile(r"^\[(\w+)([^\]]*)\]$")
ATTR_RE = re.compile(r'(\w+)=("([^"]*)"|[^\s\]]+)')
PROP_RE = re.compile(r"^([A-Za-z0-9_/]+)\s*=\s*(.*)$")

Vec3 = Tuple[float, float, float]
Mat3 = Tuple[Vec3, Vec3, Vec3]  # rows


def parse_attrs(text: str) -> Dict[str, str]:
    """Parse the `key="value"` attributes of a section header."""
    attrs: Dict[str, str] = {}
    for m in ATTR_RE.finditer(text):
        attrs[m.group(1)] = m.group(3) if m.group(3) is not None else m.group(2)
    return attrs


def floats(text: str) -> Optional[List[float]]:
    """Pull every number out of a Vector3/Color/Transform3D literal."""
    try:
        return [float(tok) for tok in re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", text)]
    except ValueError:
        return None


def vec3(text: str) -> Optional[Vec3]:
    m = re.fullmatch(r"\s*Vector3\s*\(([^()]*)\)\s*", text)
    if not m:
        return None
    parts = floats(m.group(1))
    if not parts or len(parts) != 3:
        return None
    return (parts[0], parts[1], parts[2])


def vec2(text: str) -> Optional[Tuple[float, float]]:
    m = re.fullmatch(r"\s*Vector2\s*\(([^()]*)\)\s*", text)
    if not m:
        return None
    parts = floats(m.group(1))
    if not parts or len(parts) != 2:
        return None
    return (parts[0], parts[1])


class Resource:
    """A [sub_resource], [ext_resource] or [resource] block."""

    __slots__ = ("kind", "type", "id", "path", "props", "line")

    def __init__(self, kind: str, rtype: str, rid: str, path: str, line: int) -> None:
        self.kind = kind
        self.type = rtype
        self.id = rid
        self.path = path
        self.props: Dict[str, str] = {}
        self.line = line

    def prop(self, key: str, default: Optional[str] = None) -> Optional[str]:
        return self.props.get(key, default)

    def float_prop(self, key: str, default: float) -> float:
        raw = self.props.get(key)
        if raw is None:
            return default
        got = floats(raw)
        if not got:
            return default
        return got[0]


class SceneNode:
    """One [node] block, with its parent path and its own properties."""

    __slots__ = ("name", "type", "parent", "props", "line", "path", "instanced")

    def __init__(self, name: str, ntype: str, parent: str, line: int) -> None:
        self.name = name
        self.type = ntype
        self.parent = parent
        self.props: Dict[str, str] = {}
        self.line = line
        self.instanced = False
        self.path = "."

    def prop(self, key: str, default: Optional[str] = None) -> Optional[str]:
        return self.props.get(key, default)

    def float_prop(self, key: str, default: float) -> float:
        raw = self.props.get(key)
        if raw is None:
            return default
        got = floats(raw)
        if not got:
            return default
        return got[0]

    def bool_prop(self, key: str, default: bool) -> bool:
        raw = self.props.get(key)
        if raw is None:
            return default
        return raw.strip().lower() == "true"

    def res_ref(self, key: str) -> Optional[str]:
        """Return the resource id a property points at: SubResource("x") or ExtResource("y")."""
        raw = self.props.get(key)
        if raw is None:
            return None
        m = re.search(r'(?:Sub|Ext)Resource\(\s*"([^"]+)"\s*\)', raw)
        return m.group(1) if m else None


class Scene:
    """A parsed .tscn or .tres file."""

    def __init__(self, path: Path, rel: str) -> None:
        self.path = path
        self.rel = rel
        self.nodes: List[SceneNode] = []
        self.sub: Dict[str, Resource] = {}
        self.ext: Dict[str, Resource] = {}
        self.main: Optional[Resource] = None
        self.main_type = ""
        self.project_root: Optional[Path] = None

    def by_path(self) -> Dict[str, SceneNode]:
        return {n.path: n for n in self.nodes}

    def of_type(self, *types: str) -> List[SceneNode]:
        wanted = {t.lower() for t in types}
        return [n for n in self.nodes if n.type.lower() in wanted]

    def ancestors(self, node: SceneNode) -> List[SceneNode]:
        """Every ancestor of a node, nearest first."""
        index = self.by_path()
        out: List[SceneNode] = []
        cur = node.parent
        while cur and cur != ".":
            parent_node = index.get(cur)
            if parent_node is None:
                out.append(SceneNode(cur.rsplit("/", 1)[-1], "", ".", 0))
                cur = cur.rsplit("/", 1)[0] if "/" in cur else "."
                continue
            out.append(parent_node)
            cur = parent_node.parent
        return out

    def resource(self, rid: Optional[str]) -> Optional[Resource]:
        if not rid:
            return None
        return self.sub.get(rid) or self.ext.get(rid)


def parse_sections(text: str, rel: str, path: Path) -> Scene:
    scene = Scene(path, rel)
    lines = text.splitlines()
    current_res: Optional[Resource] = None
    current_node: Optional[SceneNode] = None

    for idx, raw in enumerate(lines, start=1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("["):
            current_res = None
            current_node = None
            m = SECTION_RE.match(line)
            if not m:
                continue
            kind = m.group(1)
            attrs = parse_attrs(m.group(2))
            if kind == "node":
                parent = attrs.get("parent", "")
                node = SceneNode(attrs.get("name", ""), attrs.get("type", ""), parent, idx)
                if "instance" in attrs or "instance_placeholder" in attrs:
                    node.instanced = True
                current_node = node
                scene.nodes.append(node)
            elif kind == "sub_resource":
                current_res = Resource("sub_resource", attrs.get("type", ""), attrs.get("id", ""), "", idx)
                scene.sub[current_res.id] = current_res
            elif kind == "ext_resource":
                current_res = Resource("ext_resource", attrs.get("type", ""), attrs.get("id", ""),
                                       attrs.get("path", ""), idx)
                scene.ext[current_res.id] = current_res
            elif kind == "resource":
                current_res = Resource("resource", attrs.get("type", "") or attrs.get("path", ""), "", "", idx)
                scene.main = current_res
                scene.main_type = current_res.type
            elif kind in ("gd_scene", "gd_resource"):
                scene.main_type = attrs.get("type", "")
            continue
        pm = PROP_RE.match(line)
        if not pm:
            continue
        key, value = pm.group(1), pm.group(2)
        if current_res is not None:
            current_res.props[key] = value
        elif current_node is not None:
            current_node.props[key] = value

    # Resolve node paths once the whole file is read: parent paths appear before children.
    known: Dict[str, SceneNode] = {}
    for node in scene.nodes:
        if node.parent in ("", "."):
            node.path = node.name
        elif node.parent in known:
            node.path = f"{node.parent}/{node.name}"
        else:
            node.path = f"{node.parent}/{node.name}" if node.parent else node.name
        known[node.path] = node
    return scene


def parse_scene(path: Path, project_root: Optional[Path] = None) -> Optional[Scene]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    rel = path.relative_to(project_root).as_posix() if project_root else path.name
    scene = parse_sections(text, rel, path)
    scene.project_root = project_root
    return scene


# ---------------------------------------------------------------------------
# Transforms. Godot writes a Transform3D as its three basis rows followed by the
# origin, so the matrix is used row-wise here and everything stays consistent.
# ---------------------------------------------------------------------------

IDENTITY: Mat3 = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


def _mul(a: Mat3, b: Mat3) -> Mat3:
    return tuple(
        tuple(sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3))  # type: ignore[arg-type]
        for i in range(3)
    )  # type: ignore[return-value]


def _apply(m: Mat3, v: Vec3) -> Vec3:
    return (
        m[0][0] * v[0] + m[0][1] * v[1] + m[0][2] * v[2],
        m[1][0] * v[0] + m[1][1] * v[1] + m[1][2] * v[2],
        m[2][0] * v[0] + m[2][1] * v[1] + m[2][2] * v[2],
    )


def _euler_yxz(rot: Vec3) -> Mat3:
    rx, ry, rz = rot
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)
    mx: Mat3 = ((1.0, 0.0, 0.0), (0.0, cx, -sx), (0.0, sx, cx))
    my: Mat3 = ((cy, 0.0, sy), (0.0, 1.0, 0.0), (-sy, 0.0, cy))
    mz: Mat3 = ((cz, -sz, 0.0), (sz, cz, 0.0), (0.0, 0.0, 1.0))
    return _mul(_mul(my, mx), mz)


def local_transform(node: SceneNode) -> Tuple[Mat3, Vec3]:
    """The node's local basis and origin, from `transform` when present."""
    raw = node.props.get("transform")
    if raw:
        m = re.search(r"Transform3D\s*\(([^()]*)\)", raw)
        if m:
            parts = floats(m.group(1))
            if parts and len(parts) >= 12:
                basis: Mat3 = (
                    (parts[0], parts[1], parts[2]),
                    (parts[3], parts[4], parts[5]),
                    (parts[6], parts[7], parts[8]),
                )
                return basis, (parts[9], parts[10], parts[11])
    basis = IDENTITY
    rot = vec3(node.props.get("rotation", ""))
    if rot:
        basis = _euler_yxz(rot)
    scale = vec3(node.props.get("scale", ""))
    if scale:
        basis = tuple(
            tuple(basis[i][j] * scale[j] for j in range(3)) for i in range(3)
        )  # type: ignore[assignment]
    origin = vec3(node.props.get("position", "")) or (0.0, 0.0, 0.0)
    return basis, origin


def global_transforms(scene: Scene) -> Dict[str, Tuple[Mat3, Vec3]]:
    """Global basis and origin for every node, chained through the parent paths."""
    out: Dict[str, Tuple[Mat3, Vec3]] = {}
    for node in scene.nodes:
        local_basis, local_origin = local_transform(node)
        if node.parent in ("", "."):
            out[node.path] = (local_basis, local_origin)
            continue
        parent = out.get(node.parent)
        if parent is None:
            # Parent lives in another scene (an instance); its transform is unknown.
            out[node.path] = (local_basis, local_origin)
            continue
        p_basis, p_origin = parent
        moved = _apply(p_basis, local_origin)
        origin = (p_origin[0] + moved[0], p_origin[1] + moved[1], p_origin[2] + moved[2])
        out[node.path] = (_mul(p_basis, local_basis), origin)
    return out


def axis_scales(basis: Mat3) -> Vec3:
    """Length of each basis row, which is the node's scale on that axis."""
    return tuple(math.sqrt(sum(c * c for c in row)) for row in basis)  # type: ignore[return-value]


def distance(a: Vec3, b: Vec3) -> float:
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))
