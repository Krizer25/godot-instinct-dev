#!/usr/bin/env python3
"""
validate_skill.py (v13) - The skill's own lint: budget, links, contracts, and version markers.

A skill is prose an agent loads into a context window, plus scripts it is told to
run. Both fail quietly when nobody checks them: the description grows into a
keyword dump, a reference grows past the budget and gets truncated mid-rule, a
link points at a file that was renamed, a script is advertised in SKILL.md with
no usage line, or a reference quotes a 4.4 idiom with no marker and a reader on
4.3 copies it.

Eleven checks, all cheap, all offline:

    frontmatter        YAML header with name and description
    name-matches-dir   the name is the directory the skill is loaded from
    description        <= 1024 chars (target 400: a description is a trigger, not a summary)
    skill-md-lines     <= 500 lines
    skill-md-bytes     <= 16 KB
    token-budget       SKILL.md <= 5000 est. tokens; each reference near 3000, split at 4500
                       (capabilities.md is an index and carries an 8000 cap)
    references-linked  every reference is reachable from SKILL.md or capabilities.md
    links-resolve      every relative markdown link points at a real file
    script-usage       every script has a module docstring with a Usage line
    session-card       SESSION_CARD.md exists, is marked, and is <= 3 KB
    version-markers    no unmarked post-4.3 symbol in SKILL.md or references/
    assets-referenced  every template and shader is named in the prose

Token counts are estimated at 4 characters per token, which is close enough for
a budget and identical run to run. The numbers are printed so a reader can see
how much room is left instead of trusting a claim.

Exit codes: 0 clean (warnings allowed), 1 errors, 2 usage.

Usage:
    python3 tools/validate_skill.py [--root .] [--strict] [--json]
"""

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

SKILL_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL_ROOT / "scripts"))
import godot_version_scan as version_scan  # noqa: E402

SKILL_MD_MAX_LINES = 500
SKILL_MD_MAX_BYTES = 16 * 1024
SKILL_MD_MAX_TOKENS = 5000
# A reference should sit near the target and must be split at the maximum. The
# index is a directory of what the package contains, not a lesson, so it carries
# its own, larger cap instead of being split into something nobody can navigate.
REFERENCE_TARGET_TOKENS = 3000
REFERENCE_MAX_TOKENS = 4500
INDEX_MAX_TOKENS = 8000
DESCRIPTION_MAX = 1024
DESCRIPTION_TARGET = 400
SESSION_CARD_MAX_BYTES = 3072
CARD_START = "<!-- SESSION-CARD-START -->"
CARD_END = "<!-- SESSION-CARD-END -->"

LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
FRONTMATTER_RE = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)


class Report:
    """Collects findings and prints them in the shape the other gates use."""

    def __init__(self) -> None:
        self.errors: List[str] = []
        self.warnings: List[str] = []
        self.infos: List[str] = []

    def error(self, check: str, message: str) -> None:
        """A finding that fails the lint."""
        self.errors.append(f"[ERROR] {check}: {message}")

    def warn(self, check: str, message: str) -> None:
        """A finding that is reported but does not fail unless --strict."""
        self.warnings.append(f"[WARN] {check}: {message}")

    def info(self, check: str, message: str) -> None:
        """A measured number, printed so nobody has to trust a claim."""
        self.infos.append(f"[INFO] {check}: {message}")


def estimate_tokens(text: str) -> int:
    """Four characters per token, rounded up: the budget unit this skill uses."""
    return math.ceil(len(text) / 4)


def parse_frontmatter(text: str) -> Optional[Dict[str, str]]:
    """Read the small YAML header without a YAML parser: `key: value` and block scalars."""
    match = FRONTMATTER_RE.match(text)
    if not match:
        return None
    data: Dict[str, str] = {}
    key: Optional[str] = None
    for line in match.group(1).splitlines():
        if not line.strip():
            continue
        if line[0] not in " \t" and ":" in line:
            key, _, value = line.partition(":")
            key = key.strip()
            data[key] = value.strip()
        elif key:
            data[key] = (data[key] + " " + line.strip()).strip()
    return data


def markdown_files(root: Path) -> List[Path]:
    """SKILL.md, SESSION_CARD.md and every reference."""
    files = [root / "SKILL.md"]
    card = root / "SESSION_CARD.md"
    if card.exists():
        files.append(card)
    references = root / "references"
    if references.is_dir():
        files.extend(sorted(references.glob("*.md")))
    return [f for f in files if f.exists()]


def check_frontmatter(root: Path, report: Report, expect_name: Optional[str] = None) -> None:
    """frontmatter, name-matches-dir, description budget."""
    skill_md = root / "SKILL.md"
    if not skill_md.exists():
        report.error("frontmatter", "SKILL.md is missing")
        return
    text = skill_md.read_text(encoding="utf-8", errors="replace")
    data = parse_frontmatter(text)
    if data is None:
        report.error("frontmatter", "SKILL.md does not start with a --- header")
        return
    name = data.get("name", "")
    description = data.get("description", "")
    wanted = expect_name or root.name
    if not name:
        report.error("frontmatter", "the header has no name")
    elif name != wanted:
        report.error("name-matches-dir", f"name {name!r} is not the directory name {wanted!r} "
                                         f"(rename the directory, or lint a copy with --expect-name {name})")
    if not description:
        report.error("frontmatter", "the header has no description")
    else:
        length = len(description)
        if length > DESCRIPTION_MAX:
            report.error("description", f"{length} chars, over the {DESCRIPTION_MAX} limit")
        elif length > DESCRIPTION_TARGET:
            report.warn("description", f"{length} chars, over the {DESCRIPTION_TARGET} target "
                                       f"(a description is a trigger, not a summary)")
        else:
            report.info("description", f"{length} chars (target {DESCRIPTION_TARGET})")


def check_skill_md_size(root: Path, report: Report) -> None:
    """skill-md-lines, skill-md-bytes, token-budget."""
    skill_md = root / "SKILL.md"
    if not skill_md.exists():
        return
    text = skill_md.read_text(encoding="utf-8", errors="replace")
    lines = len(text.splitlines())
    size = len(text.encode("utf-8"))
    tokens = estimate_tokens(text)
    if lines > SKILL_MD_MAX_LINES:
        report.error("skill-md-lines", f"{lines} lines, over {SKILL_MD_MAX_LINES}")
    if size > SKILL_MD_MAX_BYTES:
        report.error("skill-md-bytes", f"{size} bytes, over {SKILL_MD_MAX_BYTES}")
    if tokens > SKILL_MD_MAX_TOKENS:
        report.error("token-budget", f"SKILL.md is ~{tokens} tokens, over {SKILL_MD_MAX_TOKENS}")
    elif tokens > SKILL_MD_MAX_TOKENS * 0.9:
        report.warn("token-budget", f"SKILL.md is ~{tokens} tokens, within 10 percent of {SKILL_MD_MAX_TOKENS}")
    report.info("skill-md", f"{lines} lines, {size} bytes, ~{tokens} tokens (budget {SKILL_MD_MAX_TOKENS})")

    references = root / "references"
    if not references.is_dir():
        return
    for path in sorted(references.glob("*.md")):
        ref_text = path.read_text(encoding="utf-8", errors="replace")
        ref_tokens = estimate_tokens(ref_text)
        cap = INDEX_MAX_TOKENS if path.name == "capabilities.md" else REFERENCE_MAX_TOKENS
        if ref_tokens > cap:
            report.error("token-budget", f"references/{path.name} is ~{ref_tokens} tokens, over {cap}")
        elif ref_tokens > REFERENCE_TARGET_TOKENS and cap == REFERENCE_MAX_TOKENS:
            report.warn("token-budget", f"references/{path.name} is ~{ref_tokens} tokens, over the "
                                        f"{REFERENCE_TARGET_TOKENS} target; split it before it reaches {REFERENCE_MAX_TOKENS}")
        else:
            report.info("reference", f"{path.name} ~{ref_tokens} tokens (cap {cap})")


def check_references_linked(root: Path, report: Report) -> None:
    """references-linked: every reference is reachable from SKILL.md or capabilities.md."""
    references = root / "references"
    skill_md = root / "SKILL.md"
    capabilities = references / "capabilities.md"
    if not references.is_dir() or not skill_md.exists():
        return
    haystack = skill_md.read_text(encoding="utf-8", errors="replace")
    if capabilities.exists():
        haystack += "\n" + capabilities.read_text(encoding="utf-8", errors="replace")
    for path in sorted(references.glob("*.md")):
        stem = path.stem
        number = stem.split("-")[0]
        if path.name in haystack or f"`{number}`" in haystack or stem in haystack:
            continue
        report.error("references-linked", f"references/{path.name} is never named in SKILL.md "
                                          f"or references/capabilities.md")


def check_links(root: Path, report: Report) -> None:
    """links-resolve: every relative link points at a file that exists."""
    for path in markdown_files(root):
        text = path.read_text(encoding="utf-8", errors="replace")
        for target in LINK_RE.findall(text):
            if target.startswith(("http://", "https://", "mailto:", "#", "tel:")):
                continue
            clean = target.split("#", 1)[0]
            if not clean:
                continue
            resolved = (path.parent / clean).resolve()
            if not resolved.exists():
                report.error("links-resolve", f"{path.relative_to(root)}: {target} does not exist")


def check_scripts(root: Path, report: Report) -> None:
    """script-usage: every script says how to run it."""
    for directory in ("scripts", "tools", "tests"):
        base = root / directory
        if not base.is_dir():
            continue
        for path in sorted(base.glob("*.py")):
            text = path.read_text(encoding="utf-8", errors="replace")
            match = re.search(r'\A(?:#![^\n]*\n)?\s*("""(.*?)"""|\'\'\'(.*?)\'\'\')', text, re.DOTALL)
            if not match:
                report.error("script-usage", f"{directory}/{path.name} has no module docstring")
                continue
            doc = match.group(2) or match.group(3) or ""
            if "Usage" not in doc:
                report.error("script-usage", f"{directory}/{path.name} has no Usage block in its docstring")


def check_session_card(root: Path, report: Report) -> None:
    """session-card: present, marked, and inside its 3 KB budget."""
    card = root / "SESSION_CARD.md"
    if not card.exists():
        report.error("session-card", "SESSION_CARD.md is missing: the rules a compacted session needs are not "
                                     "in one small file")
        return
    text = card.read_text(encoding="utf-8", errors="replace")
    if CARD_START not in text or CARD_END not in text:
        report.error("session-card", f"the card has no {CARD_START} ... {CARD_END} markers")
        return
    body = text.split(CARD_START, 1)[1].split(CARD_END, 1)[0]
    size = len(body.encode("utf-8"))
    if size > SESSION_CARD_MAX_BYTES:
        report.error("session-card", f"the marked region is {size} bytes, over {SESSION_CARD_MAX_BYTES}")
    else:
        report.info("session-card", f"{size} bytes in the marked region (budget {SESSION_CARD_MAX_BYTES})")


def check_version_markers(root: Path, report: Report) -> None:
    """version-markers: no unmarked post-4.3 symbol in the skill's own prose."""
    target = (4, 3)
    findings: List[Dict[str, object]] = []
    for path in markdown_files(root):
        text = path.read_text(encoding="utf-8", errors="replace")
        findings.extend(version_scan.scan_text(path, text, target, md_mode=True))
    for finding in findings:
        report.error("version-markers",
                     f"{Path(str(finding['path'])).name}:{finding['line']} {finding['message']}")


def check_assets(root: Path, report: Report) -> None:
    """assets-referenced: every template and shader is named somewhere in the prose."""
    assets = root / "assets"
    if not assets.is_dir():
        return
    haystack = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in markdown_files(root))
    for path in sorted(list(assets.rglob("*.gd")) + list(assets.rglob("*.gdshader"))):
        if path.stem in haystack or path.name in haystack:
            continue
        report.error("assets-referenced", f"{path.relative_to(root)} is never named in the prose")


def main() -> int:
    parser = argparse.ArgumentParser(description="Lint this skill: budget, links, contracts, and version markers.")
    parser.add_argument("--root", default=str(SKILL_ROOT), help="Skill directory (default: this repository)")
    parser.add_argument("--expect-name", help="Directory name to expect, for linting a copy that was not cloned into the skill's own folder")
    parser.add_argument("--strict", action="store_true", help="Treat warnings as errors")
    parser.add_argument("--json", action="store_true", help="Machine-readable output")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    if not (root / "SKILL.md").exists():
        print(f"[ERROR] No SKILL.md in {root}")
        return 2

    report = Report()
    check_frontmatter(root, report, args.expect_name)
    check_skill_md_size(root, report)
    check_references_linked(root, report)
    check_links(root, report)
    check_scripts(root, report)
    check_session_card(root, report)
    check_version_markers(root, report)
    check_assets(root, report)

    if args.json:
        print(json.dumps({"errors": report.errors, "warnings": report.warnings,
                          "infos": report.infos}, indent=2))
    else:
        for line in report.errors + report.warnings + report.infos:
            print(line)
        print(f"Summary: {len(report.errors)} error(s), {len(report.warnings)} warning(s).")
        if not report.errors and not report.warnings:
            print("[OK] The skill is inside its budget, every link resolves, and every newer-engine "
                  "mention carries its marker.")
    if report.errors or (args.strict and report.warnings):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
