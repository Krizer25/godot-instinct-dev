#!/usr/bin/env python3
"""
godot_screenshot_qa.py - Linux VM screenshot tour runner for Godot 4 visual anti-slop QA.

Runs a Godot 4 project under `xvfb-run` (when DISPLAY is unset) with a custom tour flag
(e.g., `--screenshot-tour`) and verifies that expected PNG screenshots were written and are non-empty.

Usage:
    python3 godot_screenshot_qa.py <project_dir> --out-dir <shots_dir> [--tour-arg "--screenshot-tour"]
"""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="Capture Godot 4 screenshots on Linux VM for visual anti-slop QA.")
    parser.add_argument("project_dir", help="Path to Godot 4 project directory")
    parser.add_argument("--out-dir", required=True, help="Directory where the project writes PNG screenshots")
    parser.add_argument("--tour-arg", default="--screenshot-tour", help="User arg passed after `--` to trigger screenshot capture")
    parser.add_argument("--timeout", type=int, default=60, help="Max seconds to wait for screenshot tour")
    args = parser.parse_args()

    project_root = Path(args.project_dir).resolve()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    godot_bin = os.environ.get("GODOT_PATH") or shutil.which("godot") or shutil.which("godot4")
    if not godot_bin:
        print("[ERROR] Godot CLI binary not found in PATH or GODOT_PATH.")
        return 2

    cmd = [godot_bin, "--path", str(project_root), "--", args.tour_arg, f"--shots-dir={out_dir}"]
    if not os.environ.get("DISPLAY"):
        xvfb = shutil.which("xvfb-run")
        if not xvfb:
            print("[ERROR] DISPLAY is unset and `xvfb-run` is not installed.")
            return 2
        cmd = [xvfb, "-a", "-s", "-screen 0 1600x900x24"] + cmd

    print(f"[INFO] Running screenshot tour: {' '.join(cmd)}")
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=args.timeout)
    except subprocess.TimeoutExpired:
        print(f"[ERROR] Screenshot tour timed out after {args.timeout}s.")
        return 1

    combined = (proc.stdout + "\n" + proc.stderr).strip()
    pngs = sorted(p for p in out_dir.glob("*.png") if p.stat().st_size > 1024)
    print(f"[INFO] Exit={proc.returncode} | Valid PNGs captured: {len(pngs)}")
    for p in pngs:
        print(f" - {p.name} ({p.stat().st_size} bytes)")

    if proc.returncode != 0 or not pngs:
        print("[FAIL] Screenshot tour failed or produced no valid PNGs.")
        if combined:
            print(combined[:1500])
        return 1

    print("[PASS] Visual QA screenshots captured cleanly.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
