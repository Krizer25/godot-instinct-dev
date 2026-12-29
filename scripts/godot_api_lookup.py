#!/usr/bin/env python3
"""
godot_api_lookup.py (v13) - Ask the installed engine what its API actually is.

Every "never do this" rule in this skill rests on a signature: does
`Node3D.look_at` take an up vector in 4.3, is `RayCast3D.force_raycast_update`
still there, what does `CharacterBody3D.move_and_slide` return. A model writing
code remembers one version's API; the binary in front of you does not guess.

The method is the one EL4CTEO/godot-skills uses (MIT, see ATTRIBUTION.md): dump
the engine's extension API once, keep it next to the skill, query the dump.

    python3 scripts/godot_api_lookup.py build                  # needs GODOT_PATH or --godot
    python3 scripts/godot_api_lookup.py Node3D.look_at          # exact signature
    python3 scripts/godot_api_lookup.py Node3D --members        # every member of one class
    python3 scripts/godot_api_lookup.py --search look_at        # who owns this name
    python3 scripts/godot_api_lookup.py --project . Node3D      # warn when the dump is not the project's version

Godot 4.3 note: `--dump-extension-api` exists in 4.3 and writes
`extension_api.json`. `--dump-extension-api-with-docs` is tried first because it
also carries the descriptions, but 4.3 does not document that flag, so its
failure is expected and this tool falls back to the plain dump. Nothing here
needs 4.4 or later.

Exit codes: 0 found, 1 name not found, 2 no engine or no index.

Usage:
    python3 scripts/godot_api_lookup.py build [--godot /path/to/godot]
    python3 scripts/godot_api_lookup.py Node3D.look_at [--json]
    python3 scripts/godot_api_lookup.py --search texture [--limit 20]
"""

import argparse
import difflib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

CACHE_DIRNAME = ".godot-api"
INDEX_META = "api-version.json"

# Only the types a GDScript author meets in practice. Everything else keeps the
# engine's own name, which is what the GDScript side prints anyway.
CSHARP_TYPES = {
    "void": "void",
    "bool": "bool",
    "int": "int",
    "float": "float",
    "String": "string",
    "StringName": "StringName",
    "NodePath": "NodePath",
    "Vector2": "Vector2",
    "Vector2i": "Vector2i",
    "Vector3": "Vector3",
    "Vector3i": "Vector3i",
    "Vector4": "Vector4",
    "Rect2": "Rect2",
    "Transform2D": "Transform2D",
    "Transform3D": "Transform3D",
    "Basis": "Basis",
    "Quaternion": "Quaternion",
    "Color": "Color",
    "Array": "Godot.Collections.Array",
    "Dictionary": "Godot.Collections.Dictionary",
    "Variant": "Variant",
    "Object": "GodotObject",
    "RefCounted": "RefCounted",
    "Resource": "Resource",
    "Callable": "Callable",
    "Signal": "Signal",
    "RID": "Rid",
    "PackedStringArray": "string[]",
    "PackedInt32Array": "int[]",
    "PackedFloat32Array": "float[]",
    "PackedByteArray": "byte[]",
    "PackedVector3Array": "Vector3[]",
}


def skill_root() -> Path:
    """The skill directory this script lives in."""
    return Path(__file__).resolve().parent.parent


def find_engine(explicit: Optional[str]) -> Optional[str]:
    """Resolve the Godot binary: --godot, then GODOT_PATH, then PATH."""
    for candidate in (explicit, os.environ.get("GODOT_PATH"), shutil.which("godot"), shutil.which("godot4")):
        if candidate and Path(candidate).exists():
            # Absolute, always: the dump runs with its working directory set to a
            # scratch folder, and `./godot` does not exist there. That is exactly how
            # the CI step failed while the same command worked by hand.
            return str(Path(candidate).resolve())
    return None


def engine_version(godot_bin: str) -> str:
    """`godot --version` prints one line such as 4.3.stable.official.77dcf97d8."""
    try:
        proc = subprocess.run([godot_bin, "--version"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    line = (proc.stdout or proc.stderr).strip().splitlines()
    return line[0].strip() if line else "unknown"


def short_version(version: str) -> str:
    """'4.3.stable.official.77dcf97d8' -> '4.3'."""
    parts = version.split(".")
    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
        return f"{parts[0]}.{parts[1]}"
    return version


PROBE_PROJECT = """config_version=5

[application]
config/name="API Dump Fixture"
"""


def dump_api(godot_bin: str, workdir: Path, with_docs: bool) -> Tuple[Optional[Path], str]:
    """Run the dump in a scratch directory; the engine writes ./extension_api.json.

    The directory gets a minimal project.godot first: a 4.3 binary told to open a
    path with no project refuses before it dumps anything, which is how the first
    CI run of this tool failed. The engine is run with its working directory set
    to the scratch dir and no --path, and the dump is looked for in both places.
    """
    (workdir / "project.godot").write_text(PROBE_PROJECT, encoding="utf-8")
    flag = "--dump-extension-api-with-docs" if with_docs else "--dump-extension-api"
    cmd = [godot_bin, "--headless", flag]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180, cwd=str(workdir))
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"{flag}: {exc}"
    output = ((proc.stdout or "") + (proc.stderr or "")).strip()
    for candidate in (workdir / "extension_api.json", Path.cwd() / "extension_api.json"):
        if candidate.exists() and candidate.stat().st_size > 1024:
            return candidate, output
    tail = " | ".join(output.splitlines()[-4:]) or f"exit={proc.returncode}, no output"
    return None, f"{flag}: no extension_api.json ({tail})"


def build_index(godot_bin: str, cache: Path, with_docs: bool) -> Tuple[Path, Dict[str, object]]:
    """Dump, probe the docs flag, and store the index with a version stamp."""
    godot_bin = str(Path(godot_bin).resolve())
    version = engine_version(godot_bin)
    scratch = Path(tempfile.mkdtemp(prefix="godot-api-dump-"))
    used_flag = "none"
    dumped: Optional[Path] = None
    attempts: List[str] = []
    try:
        if with_docs:
            dumped, note = dump_api(godot_bin, scratch, with_docs=True)
            if dumped is not None:
                used_flag = "--dump-extension-api-with-docs"
            else:
                attempts.append(note)
        if dumped is None:
            dumped, note = dump_api(godot_bin, scratch, with_docs=False)
            if dumped is not None:
                used_flag = "--dump-extension-api"
            else:
                attempts.append(note)
        if dumped is None:
            raise RuntimeError("the engine produced no extension_api.json: " + "; ".join(attempts))
        cache.mkdir(parents=True, exist_ok=True)
        target = cache / f"api-{short_version(version)}.json"
        shutil.copyfile(dumped, target)
        meta = {
            "engine_version": version,
            "engine_short": short_version(version),
            "dump_flag": used_flag,
            "index": target.name,
            "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "bytes": target.stat().st_size,
        }
        (cache / INDEX_META).write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        return target, meta
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def index_path(cache: Path, explicit: Optional[str]) -> Optional[Path]:
    """The index to read: --index, else the newest one the cache holds."""
    if explicit:
        path = Path(explicit)
        return path if path.exists() else None
    meta = cache / INDEX_META
    if meta.exists():
        try:
            named = cache / json.loads(meta.read_text(encoding="utf-8")).get("index", "")
            if named.exists():
                return named
        except (OSError, ValueError):
            pass
    found = sorted(cache.glob("api-*.json"))
    return found[-1] if found else None


def load_index(path: Path) -> Dict[str, object]:
    """Parse the dump into {class name: class record}."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return {entry["name"]: entry for entry in data.get("classes", [])}


def class_line(record: Dict[str, object]) -> str:
    """One-line summary of a class record."""
    inherits = record.get("inherits") or "-"
    counts = []
    for key, label in (("methods", "methods"), ("signals", "signals"), ("properties", "properties"), ("enums", "enums")):
        n = len(record.get(key) or [])
        if n:
            counts.append(f"{n} {label}")
    api_type = record.get("api_type") or "core"
    return f"{record['name']} extends {inherits} ({api_type}; {', '.join(counts) or 'no members'})"


def format_args(args: List[Dict[str, object]]) -> str:
    """Render an argument list as GDScript parameters, defaults included."""
    parts = []
    for arg in args:
        text = f"{arg.get('name', 'arg')}: {arg.get('type', 'Variant')}"
        default = arg.get("default_value")
        if default is not None and default != "":
            text += f" = {default}"
        parts.append(text)
    return ", ".join(parts)


def format_csharp_args(args: List[Dict[str, object]]) -> str:
    """Render the same list as C# parameters. Derived, never authoritative."""
    parts = []
    for arg in args:
        cs = CSHARP_TYPES.get(str(arg.get("type", "Variant")), str(arg.get("type", "Variant")))
        # The dump carries the GDScript default, not the C# one. Printing it here as
        # `= default` would be an invented signature, so the C# line shows types only.
        parts.append(f"{cs} {arg.get('name', 'arg')}")
    return ", ".join(parts)


def describe_member(cls: str, record: Dict[str, object], member: str) -> Optional[Dict[str, object]]:
    """Find a method, property, signal, constant or enum member on one class."""
    for method in record.get("methods") or []:
        if method.get("name") == member:
            ret = (method.get("return_value") or {}).get("type", "void")
            return {
                "kind": "method",
                "class": cls,
                "name": member,
                "signature": f"{member}({format_args(method.get('arguments') or [])}) -> {ret}",
                "csharp": f"{''.join(p.capitalize() for p in member.split('_'))}"
                          f"({format_csharp_args(method.get('arguments') or [])}) -> "
                          f"{CSHARP_TYPES.get(ret, ret)}",
                "is_static": bool(method.get("is_static")),
                "is_const": bool(method.get("is_const")),
                "is_virtual": bool(method.get("is_virtual")),
                "is_vararg": bool(method.get("is_vararg")),
            }
    for prop in record.get("properties") or []:
        if prop.get("name") == member:
            return {
                "kind": "property",
                "class": cls,
                "name": member,
                "signature": f"{member}: {prop.get('type', 'Variant')}",
                "csharp": f"{CSHARP_TYPES.get(str(prop.get('type')), str(prop.get('type')))} {member}",
                "getter": prop.get("getter"),
                "setter": prop.get("setter"),
            }
    for signal in record.get("signals") or []:
        if signal.get("name") == member:
            return {
                "kind": "signal",
                "class": cls,
                "name": member,
                "signature": f"signal {member}({format_args(signal.get('arguments') or [])})",
            }
    for constant in record.get("constants") or []:
        if constant.get("name") == member:
            return {
                "kind": "constant",
                "class": cls,
                "name": member,
                "signature": f"const {member} = {constant.get('value')}",
            }
    for enum in record.get("enums") or []:
        if enum.get("name") == member:
            values = ", ".join(f"{v['name']}={v.get('value')}" for v in (enum.get("values") or []))
            return {"kind": "enum", "class": cls, "name": member, "signature": f"enum {member} {{ {values} }}"}
        for value in enum.get("values") or []:
            if value.get("name") == member:
                return {
                    "kind": "enum value",
                    "class": cls,
                    "name": member,
                    "signature": f"{enum['name']}.{member} = {value.get('value')}",
                }
    return None


def all_member_names(classes: Dict[str, Dict[str, object]]) -> List[str]:
    """Every `Class.member` string, for suggestions and for --search."""
    names: List[str] = []
    for cls, record in classes.items():
        for key in ("methods", "properties", "signals", "constants", "enums"):
            for item in record.get(key) or []:
                names.append(f"{cls}.{item['name']}")
    return names


def search(classes: Dict[str, Dict[str, object]], term: str, limit: int) -> List[str]:
    """Case-insensitive substring search over class and member names."""
    needle = term.lower()
    hits: List[str] = []
    for cls in sorted(classes):
        if needle in cls.lower():
            hits.append(cls)
        for key in ("methods", "properties", "signals"):
            for item in classes[cls].get(key) or []:
                if needle in str(item.get("name", "")).lower():
                    hits.append(f"{cls}.{item['name']}")
    return hits[:limit]


def project_version(project_dir: Path) -> Optional[str]:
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


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Query the installed Godot engine's real API: exact signatures, defaults, and nearest names."
    )
    parser.add_argument("query", nargs="?", help="Class, Class.member, or 'build' to rebuild the index")
    parser.add_argument("--build", action="store_true", help="Dump the engine API and rebuild the local index")
    parser.add_argument("--godot", help="Path to the Godot binary (default: GODOT_PATH, then godot on PATH)")
    parser.add_argument("--index", help="Read this extension_api.json instead of the cached one")
    parser.add_argument("--search", metavar="TERM", help="Search class and member names for TERM")
    parser.add_argument("--members", action="store_true", help="List every member of the named class")
    parser.add_argument("--limit", type=int, default=20, help="Maximum search hits (default 20)")
    parser.add_argument("--project", help="Project directory: warn when the index version is not its version")
    parser.add_argument("--no-docs", action="store_true", help="Skip the with-docs dump probe")
    parser.add_argument("--json", action="store_true", help="Machine-readable output")
    args = parser.parse_args()

    cache = skill_root() / CACHE_DIRNAME
    wants_build = args.build or (args.query == "build" and args.search is None)
    if wants_build:
        godot_bin = find_engine(args.godot)
        if not godot_bin:
            print("[ERROR] No Godot binary. Pass --godot, or set GODOT_PATH. Nothing was built.")
            return 2
        try:
            target, meta = build_index(godot_bin, cache, with_docs=not args.no_docs)
        except RuntimeError as exc:
            print(f"[ERROR] {exc}. Nothing was built.")
            return 2
        print(f"[OK] API index: {target}")
        print(f"[INFO] engine {meta['engine_version']} via {meta['dump_flag']}, {meta['bytes']} bytes")
        return 0

    index = index_path(cache, args.index)
    if index is None:
        print("[ERROR] No API index yet. Build one: python3 scripts/godot_api_lookup.py build")
        return 2
    try:
        classes = load_index(index)
    except (OSError, ValueError) as exc:
        print(f"[ERROR] {index} is not a readable extension API dump: {exc}")
        return 2

    if args.project:
        want = project_version(Path(args.project))
        meta_file = cache / INDEX_META
        have = None
        if meta_file.exists():
            try:
                have = json.loads(meta_file.read_text(encoding="utf-8")).get("engine_short")
            except (OSError, ValueError):
                have = None
        if want and have and want != have:
            print(f"[WARN] The index was dumped by {have}; this project declares {want}. "
                  f"Rebuild with that engine before trusting a signature.")

    if args.search:
        hits = search(classes, args.search, args.limit)
        if args.json:
            print(json.dumps({"term": args.search, "hits": hits}, indent=2))
        else:
            for hit in hits:
                print(hit)
            if not hits:
                print(f"[MISS] Nothing matches {args.search!r} in this engine.")
                return 1
        return 0 if hits else 1

    if not args.query:
        parser.print_usage()
        print("[ERROR] Give a class, Class.member, or --search TERM.")
        return 2

    target = args.query.strip()
    cls_name, _, member = target.rpartition(".")
    if cls_name and cls_name in classes:
        found = describe_member(cls_name, classes[cls_name], member)
        if found is None:
            close = difflib.get_close_matches(member, [m.get("name", "") for m in classes[cls_name].get("methods") or []], 3)
            print(f"[MISS] {cls_name} has no member {member!r}. Closest: {', '.join(close) or 'none'}")
            return 1
        found["engine"] = index_engine(cache, index)
        if args.json:
            print(json.dumps(found, indent=2))
        else:
            print(f"{found['class']}.{found['name']} - {found['kind']} (engine {found['engine']})")
            print(f"  gds: {found['signature']}")
            if found.get("csharp"):
                print(f"  c#:  {found['csharp']}   [derived from the dump, not printed by the engine]")
            flags = [k.replace("is_", "") for k in ("is_static", "is_const", "is_virtual", "is_vararg") if found.get(k)]
            if flags:
                print(f"  flags: {', '.join(flags)}")
        return 0

    if target in classes:
        record = classes[target]
        if args.members:
            lines = []
            for key in ("properties", "methods", "signals", "constants", "enums"):
                for item in record.get(key) or []:
                    lines.append(f"{item['name']}  ({key[:-1]})")
            if args.json:
                print(json.dumps({"class": target, "members": lines}, indent=2))
            else:
                print(class_line(record))
                for line in lines:
                    print(f"  {line}")
            return 0
        if args.json:
            print(json.dumps({"class": target, "summary": class_line(record)}, indent=2))
        else:
            print(class_line(record))
            print("  (use --members for the full list)")
        return 0

    suggestions = difflib.get_close_matches(target, list(classes), 5)
    print(f"[MISS] No class or member {target!r} in this engine. Closest classes: {', '.join(suggestions) or 'none'}")
    return 1


def index_engine(cache: Path, index: Path) -> str:
    """Engine string recorded when the index was built, else the index filename."""
    meta = cache / INDEX_META
    if meta.exists():
        try:
            return str(json.loads(meta.read_text(encoding="utf-8")).get("engine_version", index.stem))
        except (OSError, ValueError):
            pass
    return index.stem


if __name__ == "__main__":
    sys.exit(main())
