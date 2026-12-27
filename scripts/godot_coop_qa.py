#!/usr/bin/env python3
"""
godot_coop_qa.py (v5.1) - Zero-dependency two-process Godot 4 Host + Client QA runner.

Launches a real headless Godot host and a real headless Godot client against localhost,
scans BOTH logs for ERROR / SCRIPT ERROR / USER ERROR (catching Godot's exit-code-0 trap),
and optionally kills the host abruptly mid-session to verify:
1. The client does NOT crash with a real fatal signal (-11 SIGSEGV, -6 SIGABRT, -4 SIGILL, -8 SIGFPE, -7 SIGBUS, or > 128 excluding 143 SIGTERM).
   Note: -15 (SIGTERM) when the harness itself stops a healthy client sitting on the main menu is NOT a crash.
2. The client log confirms graceful recovery by matching a disconnect/menu log marker (e.g. "back to the menu") rather than guessing from exit codes alone.

Usage:
    python3 godot_coop_qa.py <project_dir> [--host-args "--host"] [--client-args "--join=127.0.0.1"] [--kill-host-after 6] [--disconnect-marker "back to the menu"]
"""

import argparse
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Optional, Sequence

ERROR_MARKERS = (
    "SCRIPT ERROR:",
    "Parse Error:",
    "USER ERROR:",
    "ERROR:",
    "CRASH HANDLER",
    "Segmentation fault",
)

DEFAULT_DISCONNECT_MARKERS = (
    "back to the menu",
    "returned to menu",
    "return to menu",
    "returning to menu",
    "main menu",
    "server_disconnected",
)

# Fatal POSIX crash signals (negated by Python subprocess) plus shell-style >128 (excluding 143 = 128+SIGTERM).
FATAL_NEG_SIGNALS = {-11, -6, -4, -8, -7}


def find_errors(log_text: str) -> List[str]:
    return [line for line in log_text.splitlines() if any(m in line for m in ERROR_MARKERS)]


def find_disconnect_marker(log_text: str, markers: Sequence[str]) -> Optional[str]:
    lowered_markers = [m.lower() for m in markers if m.strip()]
    for line in log_text.splitlines():
        low = line.lower()
        for m in lowered_markers:
            if m in low:
                return line.strip()
    return None


def is_real_crash(returncode: Optional[int], terminated_by_harness: bool) -> bool:
    if returncode is None:
        return False
    if terminated_by_harness and returncode in (-15, 143, 0):
        return False
    if returncode in FATAL_NEG_SIGNALS:
        return True
    if returncode > 128 and returncode != 143:
        return True
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a two-process Godot 4 Host + Client headless QA check.")
    parser.add_argument("project_dir", help="Path to Godot 4 project directory")
    parser.add_argument("--host-args", default="--host", help="Extra user args passed to host after `--`")
    parser.add_argument("--client-args", default="--join=127.0.0.1", help="Extra user args passed to client after `--`")
    parser.add_argument("--boot-delay", type=float, default=1.5, help="Seconds to wait after starting host before starting client")
    parser.add_argument("--kill-host-after", type=float, default=6.0, help="Seconds before terminating host to test client disconnect recovery (0 to disable)")
    parser.add_argument("--client-grace", type=float, default=5.0, help="Seconds to wait after host stops so client returns to menu and logs recovery")
    parser.add_argument(
        "--disconnect-marker",
        action="append",
        default=[],
        help="Case-insensitive substring expected in client log after host disconnect (repeatable; defaults to standard menu-return markers)",
    )
    parser.add_argument(
        "--no-require-disconnect-marker",
        action="store_true",
        help="Do not fail if no disconnect/menu log marker is found (still checks for real crashes and log errors)",
    )
    args = parser.parse_args()

    project_root = Path(args.project_dir).resolve()
    if not (project_root / "project.godot").exists():
        print(f"[ERROR] project.godot not found in {project_root}")
        return 2

    godot_bin = os.environ.get("GODOT_PATH") or shutil.which("godot") or shutil.which("godot4")
    if not godot_bin:
        print("[ERROR] Godot CLI binary not found in PATH or GODOT_PATH.")
        return 2

    markers = tuple(args.disconnect_marker) if args.disconnect_marker else DEFAULT_DISCONNECT_MARKERS
    host_cmd = [godot_bin, "--headless", "--path", str(project_root), "--"] + shlex.split(args.host_args)
    client_cmd = [godot_bin, "--headless", "--path", str(project_root), "--"] + shlex.split(args.client_args)

    print(f"[INFO] Starting Host:   {' '.join(host_cmd)}")
    host_proc = subprocess.Popen(host_cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    time.sleep(args.boot_delay)

    print(f"[INFO] Starting Client: {' '.join(client_cmd)}")
    client_proc = subprocess.Popen(client_cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    host_killed = False
    if args.kill_host_after > 0:
        time.sleep(args.kill_host_after)
        if host_proc.poll() is None:
            print("[INFO] Simulating abrupt host disconnect (SIGTERM)...")
            host_proc.terminate()
            host_killed = True

    client_terminated_by_harness = False
    try:
        client_out, _ = client_proc.communicate(timeout=args.client_grace if host_killed else 30.0)
    except subprocess.TimeoutExpired:
        # Healthy client is still alive (e.g. sitting safely on the main menu) -> stop it gracefully.
        client_terminated_by_harness = True
        client_proc.terminate()
        try:
            client_out, _ = client_proc.communicate(timeout=5.0)
        except subprocess.TimeoutExpired:
            client_proc.kill()
            client_out, _ = client_proc.communicate(timeout=5.0)

    try:
        host_out, _ = host_proc.communicate(timeout=5.0)
    except subprocess.TimeoutExpired:
        host_proc.kill()
        host_out, _ = host_proc.communicate(timeout=5.0)

    host_errors = find_errors(host_out)
    client_errors = find_errors(client_out)
    client_crashed = is_real_crash(client_proc.returncode, client_terminated_by_harness)
    matched_marker = find_disconnect_marker(client_out, markers) if host_killed else None

    print("=== Two-Process Co-op QA Report ===")
    print(f"Host exit={host_proc.returncode} (simulated_kill={host_killed}) | log_errors={len(host_errors)}")
    print(
        f"Client exit={client_proc.returncode} (stopped_by_harness={client_terminated_by_harness}, "
        f"real_crash={client_crashed}) | log_errors={len(client_errors)}"
    )
    if host_killed:
        if matched_marker:
            print(f"Client disconnect recovery confirmed in log: {matched_marker}")
        else:
            print(f"Client disconnect recovery marker NOT found in log (looked for: {', '.join(markers)})")

    for line in host_errors[:10]:
        print(f"[HOST ERROR] {line}")
    for line in client_errors[:10]:
        print(f"[CLIENT ERROR] {line}")

    if client_crashed:
        print("[FAIL] Client crashed/segfaulted on host disconnect!")
        return 1
    if host_errors or client_errors:
        print("[FAIL] Runtime/script errors detected in co-op logs!")
        return 1
    if host_killed and not args.no_require_disconnect_marker and not matched_marker:
        print("[FAIL] Client did not log disconnect recovery (e.g. 'back to the menu') after host closed!")
        return 1

    print("[PASS] Two-process Host + Client QA passed cleanly.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
