#!/usr/bin/env python3
"""
run_v13_gate_fixtures.py (v13) - Prove every gate added in v13 fails on a broken copy.

`tests/run_check_fixtures.py` does this for the v12 visual checks: one deliberately
broken project, one clean twin, and the same check must fire on the first and stay
quiet on the second. This is the same discipline for the ten gates added in v13,
because a check nobody has seen fail is a check nobody can trust.

Each group below stages its own broken input and its own fixed twin:

    version scan      post-4.3 code and a .uid sidecar, then the same project without them
    text verify       a report with a zero-size HUD, an offscreen panel, no lights, a player under the floor
    framebuffer       a stub engine that returns a flat frame, one that returns a real one, one that returns nothing
    api lookup        a fixture extension_api.json: exact member, near-name miss, search hit, missing index
    skill lint        a broken copy of the skill (no session card, unmarked marker, dead link, script with no usage)
    trigger evals     a thin eval set, a perfect run, a run that fires on everything
    snippets          an unmarked newer-engine block must fail the static pass
    playtest kit      a project whose name and docs must be stripped, and two rounds that got worse
    visual score      a partial score, an unknown receptor, and a comparison that dropped
    session card      a card inside its budget, and one that outgrew it

Usage:
    python3 tests/run_v13_gate_fixtures.py
"""

import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path
from typing import List, Tuple

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = SKILL_ROOT / "scripts"
TOOLS = SKILL_ROOT / "tools"
TESTS = SKILL_ROOT / "tests"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TESTS))

VERSION_SCAN = SCRIPTS / "godot_version_scan.py"
TEXT_VERIFY = SCRIPTS / "godot_text_verify.py"
FRAMEBUFFER = SCRIPTS / "godot_framebuffer_probe.py"
API_LOOKUP = SCRIPTS / "godot_api_lookup.py"
LINT = TOOLS / "validate_skill.py"
TRIGGERS = SCRIPTS / "run_trigger_evals.py"
SNIPPETS = TESTS / "test_snippets.py"
PLAYTEST = SCRIPTS / "godot_playtest_kit.py"
VISUAL = SCRIPTS / "godot_visual_score.py"
CARD = TOOLS / "session_card.py"

PROJECT_GODOT = """config_version=5

[application]
config/name="Fixture"

[rendering]
renderer/rendering_method="forward_plus"
"""

BROKEN_GD = '''extends Node3D
## Two defects: a typed dictionary, and the AgX constant referenced by literal.

var counts: Dictionary[String, int] = {}


func _ready() -> void:
	var env: Environment = Environment.new()
	env.tonemap_mode = Environment.TONE_MAPPER_AGX
'''

CLEAN_GD = '''extends Node3D
## The same intent, on 4.3: an untyped dictionary, and the tonemapper looked up at runtime.

var counts: Dictionary = {}


func _ready() -> void:
	var env: Environment = Environment.new()
	if ClassDB.class_has_integer_constant("Environment", "TONE_MAPPER_AGX"):
		env.tonemap_mode = ClassDB.class_get_integer_constant("Environment", "TONE_MAPPER_AGX")
	else:
		env.tonemap_mode = Environment.TONE_MAPPER_ACES
'''


def run(cmd: List[str]) -> Tuple[int, str]:
    """Run a command with the current interpreter and return (exit code, combined output)."""
    proc = subprocess.run([sys.executable, *cmd], capture_output=True, text=True)
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def write_png(path: Path, width: int, height: int, pixels: List[int]) -> None:
    """A minimal RGB PNG, the same writer the check fixtures use."""
    raw = b"".join(b"\x00" + bytes(pixels[y * width * 3:(y + 1) * width * 3]) for y in range(height))

    def chunk(tag: bytes, data: bytes) -> bytes:
        body = struct.pack(">I", len(data)) + tag + data
        return body + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def flat_png(path: Path) -> None:
    """One colour: what a dummy renderer returns."""
    write_png(path, 64, 64, [13, 15, 20] * 64 * 64)


def content_png(path: Path) -> None:
    """Two colours: what a working framebuffer returns."""
    pixels = [13, 15, 20] * 64 * 64
    for y in range(16, 48):
        for x in range(16, 48):
            offset = (y * 64 + x) * 3
            pixels[offset:offset + 3] = [242, 115, 26]
    write_png(path, 64, 64, pixels)


STUB_ENGINE = '''#!/usr/bin/env python3
"""A stand-in engine: writes the frame named by --out=, or nothing when told to fail."""
import struct
import sys
import zlib
from pathlib import Path

MODE = "{mode}"


def write_png(path, width, height, pixels):
    raw = b"".join(b"\\x00" + bytes(pixels[y * width * 3:(y + 1) * width * 3]) for y in range(height))

    def chunk(tag, data):
        body = struct.pack(">I", len(data)) + tag + data
        return body + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    path.write_bytes(b"\\x89PNG\\r\\n\\x1a\\n"
                     + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw))
                     + chunk(b"IEND", b""))


out = ""
for arg in sys.argv:
    if arg.startswith("--out="):
        out = arg[len("--out="):]
if MODE == "none" or not out:
    print("PROBE no image")
    raise SystemExit(0)
if MODE == "flat":
    write_png(Path(out), 64, 64, [13, 15, 20] * 64 * 64)
else:
    pixels = [13, 15, 20] * 64 * 64
    for y in range(16, 48):
        for x in range(16, 48):
            offset = (y * 64 + x) * 3
            pixels[offset:offset + 3] = [242, 115, 26]
    write_png(Path(out), 64, 64, pixels)
print("PROBE saved=True")
'''


def stub_engine(directory: Path, mode: str) -> Path:
    """Write one stub engine for one framebuffer outcome."""
    path = directory / f"stub_{mode}.py"
    path.write_text(STUB_ENGINE.replace("{mode}", mode), encoding="utf-8")
    path.chmod(0o755)
    return path


API_FIXTURE = {
    "header": {"version_major": 4, "version_minor": 3, "version_patch": 0},
    "classes": [
        {
            "name": "Node3D",
            "is_refcounted": False,
            "inherits": "Node",
            "api_type": "core",
            "methods": [
                {
                    "name": "look_at",
                    "is_const": False,
                    "is_vararg": False,
                    "is_static": False,
                    "is_virtual": False,
                    "arguments": [
                        {"name": "target", "type": "Vector3"},
                        {"name": "up", "type": "Vector3", "default_value": "Vector3(0, 1, 0)"},
                        {"name": "use_model_front", "type": "bool", "default_value": "false"},
                    ],
                    "return_value": {"type": "void"},
                },
                {
                    "name": "get_global_transform",
                    "is_const": True,
                    "is_vararg": False,
                    "is_static": False,
                    "is_virtual": False,
                    "arguments": [],
                    "return_value": {"type": "Transform3D"},
                },
            ],
            "properties": [{"name": "position", "type": "Vector3", "getter": "get_position", "setter": "set_position"}],
            "signals": [{"name": "visibility_changed", "arguments": []}],
            "constants": [{"name": "NOTIFICATION_ENTER_TREE", "value": 10}],
            "enums": [{"name": "RotationEditMode", "values": [{"name": "ROTATION_EDIT_MODE_EULER", "value": 0}]}],
        },
        {"name": "Node", "is_refcounted": False, "inherits": "", "api_type": "core", "methods": [],
         "properties": [], "signals": [], "constants": [], "enums": []},
    ],
}

CLEAN_REPORT = {
    "scene": "res://scenes/main.tscn",
    "engine": "4.3.stable",
    "viewport": [1280, 720],
    "has_world_environment": False,
    "nodes": [
        {"path": "/root/Main", "class": "Node3D", "name": "Main"},
        {"path": "/root/Main/HUD", "class": "CanvasLayer", "name": "HUD"},
        {"path": "/root/Main/HUD/Bar", "class": "ProgressBar", "name": "Bar", "visible": True,
         "rect": [40, 40, 200, 24], "mouse_filter": 2, "in_viewport": True},
        {"path": "/root/Main/Camera3D", "class": "Camera3D", "name": "Camera3D"},
        {"path": "/root/Main/Ground", "class": "StaticBody3D", "name": "Ground"},
        {"path": "/root/Main/Player", "class": "CharacterBody3D", "name": "Player"},
    ],
    "cameras": [{"path": "/root/Main/Camera3D", "position": [0, 2, 4], "fov": 70, "current": True}],
    "current_camera": "/root/Main/Camera3D",
    "lights_3d": 1,
    "meshes_3d": 3,
    "player": {"path": "/root/Main/Player", "position": [0, 0.1, 0], "in_frustum": True},
    "ground": {"path": "/root/Main/Ground", "y": 0.0},
}

BROKEN_REPORT = {
    "scene": "res://scenes/main.tscn",
    "engine": "4.3.stable",
    "viewport": [1280, 720],
    "has_world_environment": False,
    "nodes": [
        {"path": "/root/Main", "class": "Node3D", "name": "Main"},
        {"path": "/root/Main/HUD", "class": "CanvasLayer", "name": "HUD"},
        {"path": "/root/Main/HUD/Collapsed", "class": "Label", "name": "Collapsed", "visible": True,
         "rect": [40, 80, 0, 0], "mouse_filter": 2, "in_viewport": True},
        {"path": "/root/Main/HUD/Offscreen", "class": "Panel", "name": "Offscreen", "visible": True,
         "rect": [1600, 40, 200, 120], "mouse_filter": 0, "in_viewport": False},
        {"path": "/root/Main/HUD/Play", "class": "Button", "name": "Play", "visible": True,
         "rect": [40, 200, 160, 48], "mouse_filter": 0, "in_viewport": True},
        {"path": "/root/Main/HUD/Quit", "class": "Button", "name": "Quit", "visible": True,
         "rect": [60, 210, 160, 48], "mouse_filter": 0, "in_viewport": True},
        {"path": "/root/Main/Camera3D", "class": "Camera3D", "name": "Camera3D"},
        {"path": "/root/Main/Ground", "class": "StaticBody3D", "name": "Ground"},
        {"path": "/root/Main/Player", "class": "CharacterBody3D", "name": "Player"},
        {"path": "/root/Main/DebugLabel", "class": "Label", "name": "DebugLabel", "visible": True,
         "rect": [0, 0, 120, 20], "mouse_filter": 2, "in_viewport": True},
    ],
    "cameras": [{"path": "/root/Main/Camera3D", "position": [0, 2, 4], "fov": 70, "current": True}],
    "current_camera": "/root/Main/Camera3D",
    "lights_3d": 0,
    "meshes_3d": 5,
    "player": {"path": "/root/Main/Player", "position": [0, -2.5, 0], "in_frustum": False},
    "ground": {"path": "/root/Main/Ground", "y": 0.0},
}


def stage_project(root: Path, gd: str, uid: bool) -> Path:
    """One throwaway Godot project holding one script."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "project.godot").write_text(PROJECT_GODOT.replace(
        'config/name="Fixture"', 'config/name="Fixture"'), encoding="utf-8")
    (root / "player.gd").write_text(gd, encoding="utf-8")
    if uid:
        (root / "player.gd.uid").write_text("uid://b7f2kq1m3n4p5\n", encoding="utf-8")
    return root


def copy_skill(destination: Path) -> Path:
    """A working copy of the skill, for the lint to judge."""
    def ignore(directory: str, names: List[str]) -> List[str]:
        return [n for n in names if n in {".git", ".godot-api", "__pycache__"}]

    shutil.copytree(SKILL_ROOT, destination, ignore=ignore)
    return destination


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="godot-v13-fixtures-"))
    checks: List[Tuple[str, bool]] = []

    def expect(label: str, ok: bool, detail: str = "") -> None:
        checks.append((label, ok))
        print(f"[{'PASS' if ok else 'FAIL'}] {label}")
        if not ok and detail:
            print("       " + detail.replace("\n", "\n       ")[:1200])

    try:
        # ---- 1. version scan
        print("=== version scan ===")
        broken = stage_project(tmp / "vs_broken", BROKEN_GD, uid=True)
        clean = stage_project(tmp / "vs_clean", CLEAN_GD, uid=False)
        code, out = run([str(VERSION_SCAN), str(broken), "--strict"])
        print(out)
        expect("version scan fails the broken project", code == 1, out)
        expect("version scan names the typed dictionary", "typed-dictionary" in out, out)
        expect("version scan names the AgX literal", "agx-tonemapper" in out, out)
        expect("version scan names the .uid sidecar", "uid-sidecar" in out, out)
        clean_code, clean_out = run([str(VERSION_SCAN), str(clean), "--strict"])
        print(clean_out)
        expect("version scan stays quiet on the fixed project", clean_code == 0, clean_out)

        unmarked = tmp / "unmarked.md"
        unmarked.write_text("Use `Dictionary[String, int]` here.\n", encoding="utf-8")
        marked = tmp / "marked.md"
        marked.write_text("Use `Dictionary[String, int]` `[4.4+]` here.\n", encoding="utf-8")
        md_code, md_out = run([str(VERSION_SCAN), str(unmarked), "--md"])
        md_ok, md_ok_out = run([str(VERSION_SCAN), str(marked), "--md"])
        expect("an unmarked 4.4 mention fails the markdown scan", md_code == 1 and "marker" in md_out, md_out)
        expect("the same mention with its marker passes", md_ok == 0, md_ok_out)

        # ---- 2. text verification
        print("\n=== text verification ===")
        broken_report = tmp / "broken_report.json"
        clean_report = tmp / "clean_report.json"
        broken_report.write_text(json.dumps(BROKEN_REPORT), encoding="utf-8")
        clean_report.write_text(json.dumps(CLEAN_REPORT), encoding="utf-8")
        code, out = run([str(TEXT_VERIFY), "--report", str(broken_report),
                         "--expect", "/root/Main/HUD/Play=Label", "--fail-on", "DebugLabel"])
        print(out)
        expect("text verify fails the broken report", code == 1, out)
        expect("it catches the zero-size Control", "zero-size" in out, out)
        expect("it catches the offscreen Control", "outside the" in out, out)
        expect("it warns on overlapping interactive Controls", "overlap" in out, out)
        expect("it catches geometry with no light", "zero lights" in out, out)
        expect("it catches the player under the floor", "below" in out, out)
        expect("it catches the player outside the frustum", "frustum" in out, out)
        expect("it catches a wrong --expect class", "expected class Label" in out, out)
        expect("it catches a --fail-on node", "DebugLabel" in out, out)
        clean_code, clean_out = run([str(TEXT_VERIFY), "--report", str(clean_report), "--strict"])
        print(clean_out)
        expect("text verify passes the fixed report", clean_code == 0, clean_out)

        # ---- 3. framebuffer probe
        print("\n=== framebuffer probe ===")
        for mode, wanted, exit_code in (("flat", "BLANK", 1), ("content", "PASS", 0), ("none", "SKIP", 3)):
            engine = stub_engine(tmp, mode)
            code, out = run([str(FRAMEBUFFER), "--engine", str(engine), "--json"])
            print(out)
            try:
                verdict = json.loads(out).get("verdict")
            except ValueError:
                verdict = None
            expect(f"a {mode} frame reports {wanted}", verdict == wanted and code == exit_code,
                   f"verdict={verdict} exit={code}\n{out}")
        engine = stub_engine(tmp, "none")
        required_code, _ = run([str(FRAMEBUFFER), "--engine", str(engine), "--require"])
        expect("--require turns the skip into a failure", required_code == 1)

        # ---- 4. api lookup
        print("\n=== api lookup ===")
        index = tmp / "extension_api.json"
        index.write_text(json.dumps(API_FIXTURE), encoding="utf-8")
        code, out = run([str(API_LOOKUP), "Node3D.look_at", "--index", str(index)])
        print(out)
        expect("api lookup finds the exact signature", code == 0 and "look_at(target: Vector3" in out, out)
        expect("api lookup prints the real defaults", "use_model_front: bool = false" in out, out)
        miss_code, miss_out = run([str(API_LOOKUP), "Node3D.look_att", "--index", str(index)])
        expect("a miss exits 1 and suggests the near name", miss_code == 1 and "look_at" in miss_out, miss_out)
        search_code, search_out = run([str(API_LOOKUP), "--search", "transform", "--index", str(index)])
        expect("search finds a member by substring", search_code == 0 and "Node3D.get_global_transform" in search_out, search_out)
        missing_code, missing_out = run([str(API_LOOKUP), "Node3D", "--index", str(tmp / "nope.json")])
        expect("a missing index is a usage error, not a fake answer", missing_code == 2, missing_out)

        # The build path itself: a stub engine that refuses the with-docs flag and
        # dumps the plain one, which is what a 4.3 binary is expected to do.
        skill_copy = tmp / "skill_for_api" / "godot-instinct-dev"
        (skill_copy / "scripts").mkdir(parents=True)
        shutil.copy2(SCRIPTS / "godot_api_lookup.py", skill_copy / "scripts" / "godot_api_lookup.py")
        (skill_copy / "fixture_api.json").write_text(json.dumps(API_FIXTURE), encoding="utf-8")
        dump_stub = skill_copy / "stub_dump_engine.py"
        dump_stub.write_text(
            "#!/usr/bin/env python3\n"
            "import shutil, sys\n"
            "from pathlib import Path\n"
            "args = sys.argv[1:]\n"
            "if '--version' in args:\n"
            "    print('4.3.stub.official.abc123')\n"
            "    raise SystemExit(0)\n"
            "if '--dump-extension-api-with-docs' in args:\n"
            "    print('Error: unknown option --dump-extension-api-with-docs', file=sys.stderr)\n"
            "    raise SystemExit(1)\n"
            "shutil.copyfile(Path(__file__).with_name('fixture_api.json'), 'extension_api.json')\n"
            "raise SystemExit(0)\n",
            encoding="utf-8",
        )
        dump_stub.chmod(0o755)
        build_code, build_out = run([str(skill_copy / "scripts" / "godot_api_lookup.py"),
                                     "build", "--godot", str(dump_stub)])
        print(build_out)
        expect("build falls back to the plain dump when the docs flag is unknown",
               build_code == 0 and "--dump-extension-api," in build_out and "4.3" in build_out, build_out)
        cache_meta = skill_copy / ".godot-api" / "api-version.json"
        expect("build stamps the index with the engine version", cache_meta.exists(), build_out)
        if cache_meta.exists():
            meta = json.loads(cache_meta.read_text(encoding="utf-8"))
            expect("the stamp records which dump flag worked",
                   meta.get("dump_flag") == "--dump-extension-api", json.dumps(meta))
        cached_code, cached_out = run([str(skill_copy / "scripts" / "godot_api_lookup.py"), "Node3D.look_at"])
        expect("the cached index answers a query without --index",
               cached_code == 0 and "look_at(target: Vector3" in cached_out, cached_out)

        # The same build with a relative --godot: the dump runs from a scratch
        # directory, so a relative binary path must be resolved first or the engine
        # is simply not there. That was a real CI failure.
        relative_engine = os.path.relpath(str(dump_stub), str(Path.cwd()))
        relative_code, relative_out = run([str(skill_copy / "scripts" / "godot_api_lookup.py"),
                                          "build", "--godot", relative_engine])
        expect("a relative --godot path still builds the index",
               relative_code == 0 and "API index" in relative_out, relative_out)

        # ---- 5. skill lint
        print("\n=== skill lint ===")
        good = copy_skill(tmp / "skill_good" / "godot-instinct-dev")
        good_code, good_out = run([str(LINT), "--root", str(good)])
        print(good_out)
        expect("the lint passes on this skill", good_code == 0, good_out)

        bad = copy_skill(tmp / "skill_bad" / "godot-instinct-dev")
        (bad / "SESSION_CARD.md").unlink()
        (bad / "references" / "99-broken.md").write_text(
            "# Broken\n\nSee [the missing file](does-not-exist.md).\n\nUse `uid://abc` freely.\n", encoding="utf-8")
        (bad / "scripts" / "no_docstring.py").write_text("print('hi')\n", encoding="utf-8")
        bad_code, bad_out = run([str(LINT), "--root", str(bad)])
        print(bad_out)
        expect("the lint fails the broken copy", bad_code == 1, bad_out)
        expect("it catches the missing session card", "SESSION_CARD.md is missing" in bad_out, bad_out)
        expect("it catches the dead link", "does-not-exist.md does not exist" in bad_out, bad_out)
        expect("it catches the unmarked uid mention", "version-markers" in bad_out, bad_out)
        expect("it catches a script with no docstring", "no module docstring" in bad_out, bad_out)
        expect("it catches a reference nobody links", "99-broken.md is never named" in bad_out, bad_out)

        # ---- 6. trigger evals
        print("\n=== trigger evals ===")
        check_code, check_out = run([str(TRIGGERS), "--check"])
        print(check_out)
        expect("the shipped eval set passes --check", check_code == 0, check_out)
        thin = tmp / "thin.json"
        thin.write_text(json.dumps({"skill": "godot-instinct-dev", "prompts": [
            {"id": "s1", "kind": "should", "prompt": "fix my godot scene"}]}), encoding="utf-8")
        thin_code, thin_out = run([str(TRIGGERS), "--evals", str(thin), "--check"])
        expect("a thin eval set fails --check", thin_code == 1 and "at least" in thin_out, thin_out)
        eval_data = json.loads((SKILL_ROOT / "evals" / "triggers.json").read_text(encoding="utf-8"))
        perfect = {"decisions": {p["id"]: (["godot-instinct-dev"] if p["kind"] in ("should", "combo") else [])
                                 for p in eval_data["prompts"]}}
        perfect_path = tmp / "perfect.json"
        perfect_path.write_text(json.dumps(perfect), encoding="utf-8")
        perfect_code, perfect_out = run([str(TRIGGERS), "--score", str(perfect_path), "--json"])
        perfect_result = json.loads(perfect_out) if perfect_out.startswith("{") else {}
        expect("a perfect run scores 1.0 precision and recall",
               perfect_code == 0 and perfect_result.get("precision") == 1.0 and perfect_result.get("recall") == 1.0,
               perfect_out)
        noisy = {"decisions": {p["id"]: ["godot-instinct-dev"] for p in eval_data["prompts"]}}
        noisy_path = tmp / "noisy.json"
        noisy_path.write_text(json.dumps(noisy), encoding="utf-8")
        noisy_code, noisy_out = run([str(TRIGGERS), "--score", str(noisy_path)])
        print(noisy_out)
        expect("firing on everything fails the precision gate", noisy_code == 1 and "precision" in noisy_out, noisy_out)

        # ---- 7. snippet compile gate
        print("\n=== snippet compile gate ===")
        snippet_code, snippet_out = run([str(SNIPPETS)])
        print(snippet_out.splitlines()[-3:])
        expect("the real skill has no unmarked newer-engine block", snippet_code == 0, snippet_out)
        self_code, self_out = run([str(SNIPPETS), "--self-test"])
        print(self_out)
        expect("the snippet harness self-test passes", self_code == 0, self_out)

        # ---- 8. playtest kit
        print("\n=== playtest kit ===")
        project = tmp / "game" / "TheDescent"
        project.mkdir(parents=True)
        (project / "project.godot").write_text('config_version=5\n\n[application]\nconfig/name="The Descent"\n', encoding="utf-8")
        (project / "README.md").write_text("# The Descent\n", encoding="utf-8")
        (project / "CLAUDE.md").write_text("project notes\n", encoding="utf-8")
        (project / "docs").mkdir()
        (project / "docs" / "design.md").write_text("the map\n", encoding="utf-8")
        staged = tmp / "playtest" / "g1"
        stage_code, stage_out = run([str(PLAYTEST), "stage", str(project), "--out", str(staged)])
        print(stage_out)
        expect("staging strips the readme, the notes and the docs",
               stage_code == 0 and not (staged / "README.md").exists()
               and not (staged / "CLAUDE.md").exists() and not (staged / "docs").exists(), stage_out)
        expect("staging renames the project",
               "The Descent" not in (staged / "project.godot").read_text(encoding="utf-8"), stage_out)
        brief_code, brief_out = run([str(PLAYTEST), "brief", str(staged), "--round", "1"])
        brief_text = (tmp / "playtest" / "brief-round-1.md").read_text(encoding="utf-8")
        expect("the brief never names the game", brief_code == 0 and "Descent" not in brief_text, brief_out)

        rounds = tmp / "rounds"
        rounds.mkdir()
        run([str(PLAYTEST), "record", str(rounds / "01.md"), "--round", "1", "--lost", "2"])
        run([str(PLAYTEST), "record", str(rounds / "02.md"), "--round", "2", "--lost", "5"])
        worse_code, worse_out = run([str(PLAYTEST), "compare", str(rounds), "--strict"])
        print(worse_out)
        expect("compare fails when a later round lost more places", worse_code == 1, worse_out)
        run([str(PLAYTEST), "record", str(rounds / "02.md"), "--round", "2", "--lost", "1"])
        better_code, better_out = run([str(PLAYTEST), "compare", str(rounds), "--strict"])
        expect("compare passes when the next round lost fewer", better_code == 0, better_out)

        # ---- 9. visual score
        print("\n=== visual score ===")
        import godot_visual_score as visual  # noqa: E402

        ids = [ident for ident, _family, _two in visual.RECEPTORS]
        partial = tmp / "partial.json"
        partial.write_text(json.dumps({"scores": {ids[0]: 2, "NOPE-01": 1}}), encoding="utf-8")
        partial_code, partial_out = run([str(VISUAL), "--score", str(partial)])
        print(partial_out)
        expect("a partial score is refused", partial_code == 1 and "not scored" in partial_out, partial_out)
        expect("an unknown receptor is refused", "NOPE-01 is not a receptor" in partial_out, partial_out)
        full = tmp / "full.json"
        full.write_text(json.dumps({"scores": {ident: 2 for ident in ids}}), encoding="utf-8")
        full_code, full_out = run([str(VISUAL), "--score", str(full), "--min-total", "72"])
        expect("a full score totals 96 and passes the gate", full_code == 0 and "96/96" in full_out, full_out)
        before = tmp / "before.json"
        before.write_text(json.dumps({"scores": {ident: 2 for ident in ids}}), encoding="utf-8")
        after = tmp / "after.json"
        after.write_text(json.dumps({"scores": {ident: (0 if ident == "TYPE-04" else 2) for ident in ids}}), encoding="utf-8")
        drop_code, drop_out = run([str(VISUAL), "--compare", str(before), str(after)])
        print(drop_out)
        expect("compare fails when the score dropped", drop_code == 1 and "TYPE-04" in drop_out, drop_out)

        # ---- 10. session card
        print("\n=== session card ===")
        card_code, card_out = run([str(CARD)])
        print(card_out)
        expect("the shipped card is inside its budget", card_code == 0, card_out)
        big = tmp / "BIG_CARD.md"
        big.write_text("<!-- SESSION-CARD-START -->\n" + ("rule line\n" * 400) + "<!-- SESSION-CARD-END -->\n",
                       encoding="utf-8")
        big_code, big_out = run([str(CARD), "--card", str(big)])
        print(big_out)
        expect("an oversized card fails", big_code == 1 and "over" in big_out, big_out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    failed = [label for label, ok in checks if not ok]
    print(f"\n{len(checks) - len(failed)}/{len(checks)} v13 gate checks passed.")
    if failed:
        print(f"{len(failed)} failed: {', '.join(failed)}")
        return 1
    print("Every v13 gate caught its own defect and stayed quiet on the fixed copy.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
