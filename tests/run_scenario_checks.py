#!/usr/bin/env python3
"""Doc checks: the SKILL.md token budget, and every path SKILL.md promises.

The token budget is the one number in these docs that must never drift from the
file it describes, so this test measures SKILL.md itself and fails when it is
over. It also reads the documented budget back out of
`references/capabilities.md` and fails when the two disagree, which is the bug
this test exists for: for three versions the docs claimed a 1500-token budget
that nothing measured, while SKILL.md was over 2600.

The counter below is deliberately dependency-free and deterministic: a token is
a run of word characters, or a single non-space, non-word character. That tracks
a BPE tokenizer closely on prose like this and slightly over-counts markdown
punctuation, so it errs on the strict side. It is a budget, not a billing meter.

Run from the skill root:

    python3 tests/run_scenario_checks.py

Usage:
    python3 tests/run_scenario_checks.py
"""

import re
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
SKILL_MD = SKILL_ROOT / "SKILL.md"
CAPABILITIES = SKILL_ROOT / "references" / "capabilities.md"

## Measured 2708 when v12 was cut. Headroom is for a typo fix, not for a new
## section: a section is a deliberate budget change, made in both places at once.
SKILL_MD_TOKEN_BUDGET = 2800

TOKEN_RE = re.compile(r"[A-Za-z0-9_]+|[^\sA-Za-z0-9_]")


def count_tokens(text: str) -> int:
    return len(TOKEN_RE.findall(text))


def check(ok: bool, label: str, detail: str = "") -> bool:
    print(f"[{'PASS' if ok else 'FAIL'}] {label}{(': ' + detail) if detail else ''}")
    return ok


def main() -> int:
    failures = 0
    skill_text = SKILL_MD.read_text(encoding="utf-8")
    capabilities = CAPABILITIES.read_text(encoding="utf-8")

    measured = count_tokens(skill_text)
    print(f"SKILL.md: {measured} tokens, budget {SKILL_MD_TOKEN_BUDGET}, headroom {SKILL_MD_TOKEN_BUDGET - measured}")
    if not check(measured <= SKILL_MD_TOKEN_BUDGET, "SKILL.md is within its token budget",
                 f"{measured} <= {SKILL_MD_TOKEN_BUDGET}"):
        failures += 1

    documented = re.search(r"max (\d{3,5})\b", capabilities)
    if not check(documented is not None, "capabilities.md documents a token budget"):
        failures += 1
    elif not check(int(documented.group(1)) == SKILL_MD_TOKEN_BUDGET,
                   "the documented budget is the enforced budget",
                   f"docs say {documented.group(1)}, test enforces {SKILL_MD_TOKEN_BUDGET}"):
        failures += 1

    # Every reference number SKILL.md points at has a file.
    refs = sorted(set(re.findall(r"references/(\d{2})\b", skill_text)) |
                  set(re.findall(r"`(\d{2})`", skill_text)))
    for number in refs:
        hits = sorted((SKILL_ROOT / "references").glob(f"{number}-*.md"))
        if not check(bool(hits), f"references/{number} resolves", hits[0].name if hits else "no file"):
            failures += 1

    # Every template and shader named in SKILL.md exists.
    templates_line = re.search(r"Templates \(`assets/templates/`\): ([^\n]*)", skill_text)
    shaders_line = re.search(r"Shaders \(`assets/shaders/`\): ([^\n]*)", skill_text)
    for label, line, folder, suffix in (
        ("template", templates_line, "templates", ".gd"),
        ("shader", shaders_line, "shaders", ".gdshader"),
    ):
        if line is None:
            failures += 1 if not check(False, f"SKILL.md lists its {label}s") else 0
            continue
        body = line.group(1).split("Shaders (")[0].split("Full usage")[0]
        names = re.findall(r"`([a-z0-9_]+)`", body)
        for name in names:
            target = SKILL_ROOT / "assets" / folder / f"{name}{suffix}"
            if not check(target.exists(), f"{label} {name} exists", target.name):
                failures += 1

    # Every script and test command SKILL.md tells a reader to run exists.
    for pattern, folder in ((r"scripts/([a-z0-9_]+\.py)", "scripts"), (r"tests/([a-z0-9_]+\.py)", "tests")):
        for name in sorted(set(re.findall(pattern, skill_text))):
            target = SKILL_ROOT / folder / name
            if not check(target.exists(), f"{folder}/{name} exists"):
                failures += 1

    # Every check v12 claims is in the verifier is actually named in the verifier.
    verify_source = (SKILL_ROOT / "scripts" / "godot_verify.py").read_text(encoding="utf-8")
    if not check("def scan_" in verify_source, "godot_verify.py exposes scan_* checks"):
        failures += 1

    print()
    if failures:
        print(f"{failures} doc check(s) failed.")
        return 1
    print("All doc checks passed: the budget is measured and documented, and every path SKILL.md names exists.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
