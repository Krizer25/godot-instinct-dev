#!/usr/bin/env python3
"""
test_snippets.py (v13) - Compile every ```gdscript block in this skill.

The skill's own examples were the one thing nothing tested. `tests/` proved the
gates fire, `tests/run_template_gates.py` parsed the templates, and the code
blocks inside SKILL.md and references/ were read by humans and models only. They
are also the first thing to break, because they are written for whatever engine
the writer had in mind.

Two passes, and the cheap one runs everywhere:

1. Static (no engine needed): every block is checked against
   scripts/godot_version_scan.py's rules. A block that uses a post-4.3 symbol
   must say so in its first lines, with `# snippet: 4.4+`, or carry
   `# snippet: skip <reason>`. An unmarked 4.4 example is a trap for a reader
   on 4.3.
2. Compile (needs a Godot binary): each remaining block becomes a real script in
   a throwaway 4.3 project and is parsed with
   `godot --headless --path <proj> --check-only --script res://snippets/...`.

Directives, in the first lines of a block:

    # snippet: skip <reason>   do not compile this block (and say why)
    # snippet: 4.4+            needs a newer engine than the pin; skipped on 4.3
    # snippet: full            already a complete script (default when it starts with `extends`)

Without a binary the compile pass prints one loud SKIP line per block and the
run still checks the static pass; `--require-godot` turns that skip into a
failure for CI where an engine is installed.

`--self-test` proves the harness can fail: it stages a document with one clean
block, one broken block, one skipped broken block and one 4.4 block, and asserts
the harness catches exactly the broken one. With no engine present the
self-test drives a stub engine that rejects the sentinel the broken block
contains, so the plumbing (extraction, wrapping, skip handling, exit codes) is
proven even on a box without Godot. That is plumbing, not parsing, and the
output says so.

Exit codes: 0 everything compiled, 1 at least one block failed, 2 usage or
--require-godot with no engine.

Usage:
    python3 tests/test_snippets.py [--require-godot] [--list] [--json]
    python3 tests/test_snippets.py --self-test
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

SKILL_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL_ROOT / "scripts"))
import godot_version_scan as version_scan  # noqa: E402

DOCS = ["SKILL.md", "SESSION_CARD.md"]
DOC_DIRS = ["references"]

LANGS = {"gdscript", "gd"}
FENCE_RE = re.compile(r"^(\s*)```(\S*)\s*$")
SKIP_RE = re.compile(r"#\s*snippet:\s*skip\b[:\s-]*(.*)", re.IGNORECASE)
MINVER_RE = re.compile(r"#\s*snippet:\s*(\d+\.\d+)\+")
FULL_RE = re.compile(r"#\s*snippet:\s*full\b", re.IGNORECASE)

DECLARATIONS = ("const ", "signal ", "@export", "@onready", "@tool", "@rpc", "class ", "class_name",
                "enum ", "var ", "func ", "static ", "extends ")

PROJECT_GODOT = """config_version=5

[application]
config/name="Snippet Compile Fixture"

[display]
window/size/viewport_width=640
window/size/viewport_height=360

[rendering]
renderer/rendering_method="forward_plus"
"""


class Block:
    """One fenced gdscript block, with where it came from and how to treat it."""

    def __init__(self, path: Path, line: int, lang: str, code: str) -> None:
        self.path = path
        self.line = line
        self.lang = lang
        self.code = code
        self.skip_reason: Optional[str] = None
        self.min_version: Optional[str] = None
        self.forced_full = bool(FULL_RE.search(code[:400]))
        self.static_findings: List[Dict[str, object]] = []
        self.result = "pending"
        self.detail = ""

    def where(self) -> str:
        """`references/02-...md:41`, relative to the skill root."""
        try:
            rel = self.path.resolve().relative_to(SKILL_ROOT)
        except ValueError:
            rel = self.path
        return f"{rel}:{self.line}"

    def label(self) -> str:
        """A short, stable name for logs."""
        return self.where()

    def wrapped(self) -> str:
        """The block as a standalone script: as-is when it declares itself, else wrapped."""
        body = self.code.rstrip("\n")
        if self.forced_full or re.search(r"^extends\s+\w+", body, re.MULTILINE):
            return body + "\n"
        first = ""
        for line in body.splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("#"):
                first = stripped
                break
        if first.startswith(DECLARATIONS):
            return "extends Node\n\n\n" + body + "\n"
        indented = "\n".join(("\t" + line) if line.strip() else line for line in body.splitlines())
        return "extends Node\n\n\nfunc _snippet() -> void:\n" + indented + "\n"


def docs_to_scan() -> List[Path]:
    """Every markdown file whose examples a reader will copy."""
    found: List[Path] = []
    for name in DOCS:
        path = SKILL_ROOT / name
        if path.exists():
            found.append(path)
    for directory in DOC_DIRS:
        base = SKILL_ROOT / directory
        if base.is_dir():
            found.extend(sorted(base.glob("*.md")))
    return found


def extract_blocks(path: Path) -> List[Block]:
    """Every ```gdscript / ```gd block in one markdown file."""
    blocks: List[Block] = []
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    index = 0
    while index < len(lines):
        fence = FENCE_RE.match(lines[index])
        if not fence:
            index += 1
            continue
        lang = fence.group(2).lower()
        start = index + 1
        body: List[str] = []
        index += 1
        while index < len(lines) and not FENCE_RE.match(lines[index]):
            body.append(lines[index])
            index += 1
        index += 1
        if lang not in LANGS or not body:
            continue
        block = Block(path, start + 1, lang, "\n".join(body))
        head = "\n".join(body[:4])
        skip = SKIP_RE.search(head)
        if skip:
            block.skip_reason = skip.group(1).strip() or "no reason given"
        minver = MINVER_RE.search(head)
        if minver:
            block.min_version = minver.group(1)
        blocks.append(block)
    return blocks


def static_pass(blocks: List[Block], target: Tuple[int, int]) -> List[str]:
    """Version rules over every block: a post-4.3 example must be marked as one."""
    failures: List[str] = []
    for block in blocks:
        # The block's text is GDScript even though its file is markdown, so the rule
        # table must judge it as .gd: passing the .md path would apply no rule at all.
        findings = version_scan.scan_text(block.path.with_suffix(".gd"), block.code, target, md_mode=False)
        block.static_findings = findings
        if block.skip_reason:
            # A skip is a decision about compiling, not only about the rules: honour it
            # even when the block would have passed, so one directive means one thing.
            block.result = "skipped"
            block.detail = f"skip: {block.skip_reason}"
            continue
        if not findings:
            continue
        if block.min_version:
            needed = version_scan.parse_version(block.min_version)
            if needed and needed > target:
                block.result = "skipped"
                block.detail = f"marked {block.min_version}+, target {version_scan.version_text(target)}"
                continue
        block.result = "failed"
        rules = ", ".join(sorted({str(f["rule"]) for f in findings}))
        block.detail = f"unmarked newer-engine symbol ({rules})"
        failures.append(f"[ERROR] {block.label()} {block.detail}: add `# snippet: 4.4+` or `# snippet: skip <reason>`")
    return failures


def find_engine(explicit: Optional[str]) -> Optional[str]:
    """--engine, then GODOT_PATH, then godot on PATH."""
    for candidate in (explicit, os.environ.get("GODOT_PATH"), shutil.which("godot"), shutil.which("godot4")):
        if candidate and Path(candidate).exists():
            return str(candidate)
    return None


def compile_pass(blocks: List[Block], engine: str, timeout: int) -> Tuple[List[str], List[str]]:
    """Parse each compilable block as a real script in a throwaway 4.3 project."""
    failures: List[str] = []
    notes: List[str] = []
    pending = [b for b in blocks if b.result == "pending"]
    if not pending:
        return failures, notes
    scratch = Path(tempfile.mkdtemp(prefix="godot-snippets-"))
    try:
        (scratch / "project.godot").write_text(PROJECT_GODOT, encoding="utf-8")
        (scratch / "snippets").mkdir()
        for number, block in enumerate(pending, start=1):
            name = f"s{number:03d}.gd"
            target = scratch / "snippets" / name
            target.write_text(block.wrapped(), encoding="utf-8")
            try:
                proc = subprocess.run(
                    [engine, "--headless", "--path", str(scratch), "--check-only", "--script", f"res://snippets/{name}"],
                    capture_output=True, text=True, timeout=timeout,
                )
            except subprocess.TimeoutExpired:
                block.result = "failed"
                block.detail = f"parse timed out after {timeout}s"
                failures.append(f"[ERROR] {block.label()} {block.detail}")
                continue
            output = (proc.stdout or "") + (proc.stderr or "")
            bad = [ln.strip() for ln in output.splitlines()
                   if any(marker in ln for marker in ("SCRIPT ERROR", "Parse Error", "ERROR:"))]
            if proc.returncode != 0 or bad:
                block.result = "failed"
                block.detail = bad[0] if bad else f"exit={proc.returncode}"
                failures.append(f"[ERROR] {block.label()} does not parse on {engine}: {block.detail}")
            else:
                block.result = "compiled"
                block.detail = "parsed"
                notes.append(f"[OK] {block.label()} parsed")
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    return failures, notes


STUB_ENGINE = '''#!/usr/bin/env python3
"""A stand-in engine for the self-test: rejects the sentinel `var = `, accepts everything else.

It proves the harness's plumbing (extraction, wrapping, skip handling, exit
codes). It proves nothing about GDScript, which is why the real pass needs a
real binary.
"""
import sys
from pathlib import Path

args = sys.argv[1:]
if "--version" in args:
    print("4.3.stub")
    raise SystemExit(0)
script = args[args.index("--script") + 1] if "--script" in args else ""
project = args[args.index("--path") + 1] if "--path" in args else "."
path = Path(project) / script.replace("res://", "")
text = path.read_text(encoding="utf-8") if path.exists() else ""
if "var = " in text:
    print("SCRIPT ERROR: Parse Error: Expected identifier after var", file=sys.stderr)
    raise SystemExit(1)
raise SystemExit(0)
'''

SELF_TEST_DOC = """# Self-test document

A clean block:

```gdscript
extends Node


func _ready() -> void:
	print("clean")
```

A block that cannot parse:

```gdscript
extends Node


func _ready() -> void:
	var = 1
```

The same broken block, skipped on purpose:

```gdscript
# snippet: skip fixture: this one is broken on purpose
extends Node


func _ready() -> void:
	var = 2
```

A newer-engine example that is marked as one:

```gdscript
# snippet: 4.4+
var counts: Dictionary[String, int] = {}
```
"""

SELF_TEST_UNMARKED = """# Unmarked newer-engine block

```gdscript
var counts: Dictionary[String, int] = {}
```
"""


def run_self_test(timeout: int) -> int:
    """Stage a document with known-good and known-bad blocks and prove the harness reacts."""
    scratch = Path(tempfile.mkdtemp(prefix="godot-snippet-selftest-"))
    checks: List[Tuple[str, bool]] = []
    engine = find_engine(None)
    stub = scratch / "stub_engine.py"
    stub.write_text(STUB_ENGINE, encoding="utf-8")
    stub.chmod(0o755)
    engine_kind = "the real engine" if engine else "a stub engine (no Godot here: plumbing only)"
    engine_cmd = engine or str(stub)
    try:
        doc = scratch / "doc.md"
        doc.write_text(SELF_TEST_DOC, encoding="utf-8")
        unmarked = scratch / "unmarked.md"
        unmarked.write_text(SELF_TEST_UNMARKED, encoding="utf-8")

        blocks = extract_blocks(doc)
        checks.append(("the harness found all four blocks", len(blocks) == 4))
        checks.append(("the skip directive was read", blocks[2].skip_reason is not None
                       and "on purpose" in str(blocks[2].skip_reason)))
        checks.append(("the 4.4 directive was read", blocks[3].min_version == "4.4"))
        checks.append(("the clean block wraps into a script", blocks[0].wrapped().startswith("extends Node")))
        checks.append(("the bare declaration wraps at class level",
                       not blocks[3].wrapped().startswith("extends Node\n\n\nfunc")))

        target = (4, 3)
        static_failures = static_pass(blocks, target)
        checks.append(("the marked 4.4 block does not fail the static pass", not static_failures))
        checks.append(("the marked 4.4 block is skipped, not compiled", blocks[3].result == "skipped"))

        compile_failures, _ = compile_pass(blocks, engine_cmd, timeout)
        checks.append(("exactly one block fails to compile", len(compile_failures) == 1))
        checks.append(("the failing block is the broken one", bool(compile_failures)
                       and compile_failures[0].startswith(f"[ERROR] {blocks[1].label()}")))
        checks.append(("the skipped block was never compiled", blocks[2].result == "skipped"))
        checks.append(("the clean block compiled", blocks[0].result == "compiled"))

        unmarked_blocks = extract_blocks(unmarked)
        unmarked_failures = static_pass(unmarked_blocks, target)
        checks.append(("an unmarked 4.4 block fails the static pass", len(unmarked_failures) == 1))
        checks.append(("the static failure names the rule",
                       bool(unmarked_failures) and "typed-dictionary" in unmarked_failures[0]))

        print(f"[SELF-TEST] engine: {engine_kind}")
        for label, ok in checks:
            print(f"[{'PASS' if ok else 'FAIL'}] {label}")
        failed = [label for label, ok in checks if not ok]
        print(f"\n{len(checks) - len(failed)}/{len(checks)} self-test checks passed.")
        return 1 if failed else 0
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Compile every gdscript block in the skill, and refuse an unmarked newer-engine example."
    )
    parser.add_argument("--engine", help="Path to the Godot binary (default: GODOT_PATH, then godot on PATH)")
    parser.add_argument("--require-godot", action="store_true", help="Fail instead of skipping when no engine is available")
    parser.add_argument("--target", default="4.3", help="Target engine version for the static pass (default 4.3)")
    parser.add_argument("--timeout", type=int, default=60, help="Per-block parse timeout in seconds (default 60)")
    parser.add_argument("--list", action="store_true", help="List every block and what will happen to it")
    parser.add_argument("--self-test", action="store_true", help="Prove the harness fails on a deliberately broken document")
    parser.add_argument("--json", action="store_true", help="Machine-readable output")
    args = parser.parse_args()

    if args.self_test:
        return run_self_test(args.timeout)

    target = version_scan.parse_version(args.target)
    if target is None:
        print(f"[ERROR] Cannot read a version from {args.target!r}")
        return 2

    blocks: List[Block] = []
    for path in docs_to_scan():
        blocks.extend(extract_blocks(path))

    failures = static_pass(blocks, target)
    engine = find_engine(args.engine)
    notes: List[str] = []
    if engine:
        compile_failures, notes = compile_pass(blocks, engine, args.timeout)
        failures.extend(compile_failures)
        compile_state = f"parsed with {engine}"
    else:
        compile_state = "NOT RUN (no Godot binary; set GODOT_PATH or pass --engine)"
        for block in blocks:
            if block.result == "pending":
                block.result = "skipped"
                block.detail = "no engine"
        if args.require_godot:
            failures.append("[ERROR] --require-godot was set and no Godot binary was found.")

    if args.json:
        print(json.dumps({
            "target": version_scan.version_text(target),
            "engine": engine,
            "blocks": [{"where": b.label(), "result": b.result, "detail": b.detail} for b in blocks],
            "failures": failures,
        }, indent=2))
    else:
        for block in blocks:
            print(f"[{block.result.upper():8s}] {block.label():48s} {block.detail}")
        for note in notes:
            print(note)
        for failure in failures:
            print(failure)
        counts = {}
        for block in blocks:
            counts[block.result] = counts.get(block.result, 0) + 1
        summary = ", ".join(f"{n} {state}" for state, n in sorted(counts.items()))
        print(f"\n{len(blocks)} block(s): {summary or 'none'}. Compile pass: {compile_state}.")
        if not engine and not args.require_godot:
            print("[SKIP] The compile pass did not run. A skip is not a pass: install Godot 4.3 to close this.")

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
