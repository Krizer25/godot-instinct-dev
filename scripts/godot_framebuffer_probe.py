#!/usr/bin/env python3
"""
godot_framebuffer_probe.py (v13) - Find out whether this box can render at all, before trusting a frame.

The failure this exists for is quiet and expensive. A machine with no GPU or no
display still runs Godot: the renderer comes up with a dummy backend, the
screenshot call succeeds, the file it writes is a single flat colour, and every
downstream gate reads that as a scene that rendered. `references/11` §7 has the
rule ("a machine with no GPU must never quote an FPS number"); this is the tool
that enforces it instead of trusting the reader to remember.

Method, adapted from haxqer/godot-skill's `confirm_framebuffer.sh` (MIT - see
ATTRIBUTION.md): render the smallest thing that can prove a framebuffer exists,
look at the pixels, and say PASS, BLANK or SKIP out loud.

    python3 scripts/godot_framebuffer_probe.py            # probe this box
    python3 scripts/godot_framebuffer_probe.py --json
    python3 scripts/godot_framebuffer_probe.py --require  # a SKIP fails the run

The fixture is a 64x64 project holding two flat rectangles of different colours.
A working framebuffer returns both colours; a dummy renderer returns one colour
or nothing at all.

Exit codes: 0 the box rendered (PASS), 1 it produced a blank frame (BLANK) or
--require turned a skip into a failure, 3 the probe could not run here (SKIP:
no engine, or the engine wrote no PNG).

Usage:
    python3 scripts/godot_framebuffer_probe.py [--engine /path/to/godot] [--require] [--json]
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
sys.path.insert(0, str(SKILL_ROOT / "scripts"))
import godot_proof_crop as proof_crop  # noqa: E402

SIZE = 64
BACKGROUND = (13, 15, 20)
CHIP = (242, 115, 26)

PROJECT_GODOT = f"""config_version=5

[application]
config/name="Framebuffer Probe"

[display]
window/size/viewport_width={SIZE}
window/size/viewport_height={SIZE}
window/size/resizable=false

[rendering]
renderer/rendering_method="forward_plus"
"""

PROBE_GD = f'''extends SceneTree
## Draws two flat rectangles and saves the frame. Two colours back means a real framebuffer.

var _frames: int = 0
var _out: String = ""


func _initialize() -> void:
\tfor arg in OS.get_cmdline_user_args():
\t\tif arg.begins_with("--out="):
\t\t\t_out = arg.trim_prefix("--out=")
\tvar background: ColorRect = ColorRect.new()
\tbackground.color = Color({BACKGROUND[0] / 255.0:.4f}, {BACKGROUND[1] / 255.0:.4f}, {BACKGROUND[2] / 255.0:.4f}, 1.0)
\tbackground.size = Vector2({SIZE}, {SIZE})
\tget_root().add_child(background)
\tvar chip: ColorRect = ColorRect.new()
\tchip.color = Color({CHIP[0] / 255.0:.4f}, {CHIP[1] / 255.0:.4f}, {CHIP[2] / 255.0:.4f}, 1.0)
\tchip.position = Vector2(16, 16)
\tchip.size = Vector2(32, 32)
\tget_root().add_child(chip)


func _process(_delta: float) -> bool:
\t_frames += 1
\tif _frames < 3:
\t\treturn false
\tvar image: Image = get_root().get_texture().get_image()
\tif image == null:
\t\tprint("PROBE no image")
\t\treturn true
\tvar error: int = image.save_png(_out)
\tprint("PROBE saved=" + str(error == OK) + " size=" + str(image.get_width()) + "x" + str(image.get_height()))
\treturn true
'''


def find_engine(explicit: Optional[str]) -> Optional[str]:
    """--engine, then GODOT_PATH, then godot on PATH."""
    for candidate in (explicit, os.environ.get("GODOT_PATH"), shutil.which("godot"), shutil.which("godot4")):
        if candidate and Path(candidate).exists():
            return str(candidate)
    return None


def measure(path: Path) -> Dict[str, object]:
    """Two numbers that separate a rendered frame from a flat one."""
    width, height, rgb, has_alpha = proof_crop.read_png(path)
    total = width * height
    counts: Dict[Tuple[int, int, int], int] = {}
    for index in range(total):
        offset = index * 3
        pixel = (rgb[offset], rgb[offset + 1], rgb[offset + 2])
        counts[pixel] = counts.get(pixel, 0) + 1
    modal = max(counts.values()) if counts else total
    return {
        "width": width,
        "height": height,
        "has_alpha": has_alpha,
        "colours": len(counts),
        "content_ratio": 0.0 if not total else round((total - modal) / total, 4),
        "top": [{"rgb": list(k), "count": v} for k, v in sorted(counts.items(), key=lambda kv: -kv[1])[:3]],
    }


def probe(engine: str, timeout: int) -> Dict[str, object]:
    """Stage the fixture, render it once, and judge the pixels."""
    scratch = Path(tempfile.mkdtemp(prefix="godot-framebuffer-probe-"))
    shot = scratch / "probe.png"
    try:
        (scratch / "project.godot").write_text(PROJECT_GODOT, encoding="utf-8")
        (scratch / "probe.gd").write_text(PROBE_GD, encoding="utf-8")
        cmd = [engine, "--path", str(scratch), "-s", "res://probe.gd",
               "--resolution", f"{SIZE}x{SIZE}", "--position", "0,0", "--", f"--out={shot}"]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return {"verdict": "SKIP", "reason": f"the render did not finish in {timeout}s"}
        output = ((proc.stdout or "") + (proc.stderr or "")).strip()
        if not shot.exists():
            first = next((ln for ln in output.splitlines() if ln.strip()), "no output")
            return {"verdict": "SKIP",
                    "reason": f"the engine wrote no PNG (exit={proc.returncode}): {first}",
                    "engine_output": output[:600]}
        stats = measure(shot)
        if stats["colours"] < 2 or float(stats["content_ratio"]) < 0.05:
            return {"verdict": "BLANK",
                    "reason": f"{stats['colours']} distinct colour(s), {float(stats['content_ratio']) * 100:.0f} percent "
                              f"non-background pixels: this frame carries no scene, so no gate may read it",
                    "stats": stats}
        return {"verdict": "PASS",
                "reason": f"{stats['colours']} colours, {float(stats['content_ratio']) * 100:.0f} percent "
                          f"non-background pixels at {stats['width']}x{stats['height']}",
                "stats": stats}
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Prove this machine can render a frame before any screenshot gate or FPS number relies on it."
    )
    parser.add_argument("--engine", help="Godot binary (default: GODOT_PATH, then godot on PATH)")
    parser.add_argument("--timeout", type=int, default=60, help="Render timeout in seconds (default 60)")
    parser.add_argument("--require", action="store_true", help="Treat SKIP as a failure (for a box that must render)")
    parser.add_argument("--json", action="store_true", help="Machine-readable output")
    args = parser.parse_args()

    engine = find_engine(args.engine)
    if not engine:
        result = {"verdict": "SKIP", "reason": "no Godot binary (set GODOT_PATH or pass --engine)"}
    else:
        result = probe(engine, args.timeout)

    verdict = result["verdict"]
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"[{verdict}] framebuffer probe: {result['reason']}")
        if verdict == "PASS":
            print("[INFO] Screenshot gates and frame-time numbers are readable on this box.")
        elif verdict == "BLANK":
            print("[INFO] A frame with no scene in it is not evidence. Fix the display/GPU before "
                  "trusting any screenshot gate, and never quote an FPS number from here.")
        else:
            print("[INFO] The probe did not run. That is a skip, not a pass: nothing about this "
                  "box's rendering is known.")

    if verdict == "PASS":
        return 0
    if verdict == "BLANK":
        return 1
    return 1 if args.require else 3


if __name__ == "__main__":
    sys.exit(main())
