#!/usr/bin/env python3
"""
session_card.py (v13) - Print the session card, and refuse a card that grew past its budget.

A skill's rules live in a file the harness may have dropped after a compaction.
The card is the slice that has to survive: the seventeen survival rules
compressed to one line each, the "situation -> file" table, and the red flags
that catch an agent talking itself into a shortcut.

It is a slice of SESSION_CARD.md between two markers, never a copy of the rules,
so it cannot drift from the file it summarises. A harness that injects context at
session start runs this and gets the same bytes every time:

    python3 tools/session_card.py --print
    python3 tools/session_card.py --print --json

The budget is 3072 bytes. Over it, the card stops being a card and starts being
another document nobody reads, so this exits 1 instead of printing a wall.

Exit codes: 0 printed, 1 over budget or malformed, 2 usage.

Usage:
    python3 tools/session_card.py --print [--max-bytes 3072] [--json]
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, Optional

SKILL_ROOT = Path(__file__).resolve().parent.parent
CARD = SKILL_ROOT / "SESSION_CARD.md"
START = "<!-- SESSION-CARD-START -->"
END = "<!-- SESSION-CARD-END -->"
DEFAULT_MAX_BYTES = 3072


def slice_card(path: Path) -> Optional[str]:
    """The text between the markers, or None when they are missing."""
    if not path.exists():
        return None
    text = path.read_text(encoding="utf-8", errors="replace")
    if START not in text or END not in text:
        return None
    return text.split(START, 1)[1].split(END, 1)[0].strip() + "\n"


def report(path: Path, body: Optional[str], max_bytes: int) -> Dict[str, object]:
    """Size, budget and verdict for one card."""
    if body is None:
        return {"ok": False, "bytes": 0, "max_bytes": max_bytes,
                "reason": f"no marked region in {path} (needs {START} ... {END})"}
    size = len(body.encode("utf-8"))
    ok = size <= max_bytes
    return {"ok": ok, "bytes": size, "max_bytes": max_bytes,
            "reason": "inside budget" if ok else f"{size} bytes, over {max_bytes}"}


def main() -> int:
    parser = argparse.ArgumentParser(description="Print the session card slice, and gate it on its byte budget.")
    parser.add_argument("--card", default=str(CARD), help="Card file (default: SESSION_CARD.md)")
    parser.add_argument("--print", dest="do_print", action="store_true", help="Print the marked region")
    parser.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES, help="Budget in bytes (default 3072)")
    parser.add_argument("--json", action="store_true", help="Machine-readable output")
    args = parser.parse_args()

    path = Path(args.card)
    body = slice_card(path)
    state = report(path, body, args.max_bytes)

    if args.json:
        print(json.dumps({"state": state, "body": body if state["ok"] else None}, indent=2))
    elif state["ok"]:
        if args.do_print:
            print(body, end="")
        else:
            print(f"[OK] {path.name}: {state['bytes']} bytes, budget {state['max_bytes']}")
    else:
        print(f"[ERROR] {state['reason']}")

    return 0 if state["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
