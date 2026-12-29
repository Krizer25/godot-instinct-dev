#!/usr/bin/env python3
"""
godot_playtest_kit.py (v13) - Stage a blind playtest: a clean copy, a brief that says nothing, and a record of each round.

The skill already ends with a "2-Minute Human Playtest Checklist", and it asks
the one person who cannot be blind: the owner, who knows the game, the controls
and where the shop is. A fresh reader with none of that finds the real
legibility problems, because the only thing they can use is the screen.

This kit sets that up and keeps the record:

    stage    copy the project to a neutral folder, without README, docs, notes or
             the game's name anywhere the player can read
    brief    write the brief the blind player gets: how to run it, what to press,
             and nothing about the game
    record   write one round file (what was pressed, what was expected, what
             happened, how many places were lost)
    compare  read the rounds and show whether the second round lost fewer places
             than the first - the number that says a fix fixed the legibility

The approach is the one kotaroyamazaki/godot-agent-kit uses in its playtest skill
(MIT - see ATTRIBUTION.md); the commands and the record format are ours.

Exit codes: 0 done, 1 a gate failed (compare found a round that got worse), 2 usage.

Usage:
    python3 scripts/godot_playtest_kit.py stage <project> --out /tmp/playtest/g1
    python3 scripts/godot_playtest_kit.py brief /tmp/playtest/g1 --round 1
    python3 scripts/godot_playtest_kit.py record docs/playtests/01.md --round 1 --lost 4 --notes-file /tmp/notes.md
    python3 scripts/godot_playtest_kit.py compare docs/playtests
"""

import argparse
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Dict, List, Optional

EXCLUDE_NAMES = {
    ".git", ".godot", ".github", ".vscode", "__pycache__",
    "docs", "playtests", "briefs",
}
EXCLUDE_FILES = {
    "README", "README.md", "CLAUDE.md", "AGENTS.md", "CONTRIBUTING.md",
    "GAME_LOOP_JOURNAL.md", "RELEASE_HANDOVER.md", "SESSION_CARD.md",
}
EXCLUDE_SUFFIXES = {".md"}

BRIEF = """# Playtest brief - round {round}

You have a copy of a game at:

    {staged}

Nothing here tells you what it is. Do not read the project's source, its scene
names, or anything outside this file before you have played it.

## Run it

    {engine} --path {staged} --resolution 1280x720

## What to do

1. Start it. Take a screenshot. Write down the first thing you think you are
   supposed to do, and why you think that.
2. Press one key at a time. After each press, write the key, what you expected,
   and what actually happened.
3. Keep going for at least three minutes. Stop when you have either finished
   something or been stuck for a minute.
4. Count the places you were lost: a moment where you did not know what to do
   next, or could not read what the screen was telling you. That count is the
   only number this round produces.

## Report back

    Round: {round}
    Lost: <number of places you were lost>
    Pressed: <key> -> expected <...> -> happened <...>   (one line per press)
    Readable: <what you could read at a glance, and what you could not>

Do not ask anyone about the game. The point of this round is that you do not know.
"""

RECORD = """# Playtest round {round}

- Round: {round}
- Blind player: {player}
- Build: {build}
- Lost: {lost}

## What was pressed

{notes}

## What could be read at a glance

(fill in)

## What could not be read

(fill in)

## What to change before round {next_round}

(fill in)
"""

LOST_RE = re.compile(r"^\s*-?\s*Lost:\s*(\d+)", re.IGNORECASE | re.MULTILINE)


def stage(project: Path, out: Path, label: str, engine: str) -> int:
    """Copy the project without anything that names it, and rename it in project.godot."""
    if not (project / "project.godot").exists():
        print(f"[ERROR] project.godot not found in {project}")
        return 2
    if out.exists():
        shutil.rmtree(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    stripped: List[str] = []

    def ignore(directory: str, names: List[str]) -> List[str]:
        skipped = []
        for name in names:
            path = Path(directory) / name
            if name in EXCLUDE_NAMES or name in EXCLUDE_FILES:
                skipped.append(name)
            elif path.is_file() and path.suffix.lower() in EXCLUDE_SUFFIXES:
                skipped.append(name)
        stripped.extend(skipped)
        return skipped

    shutil.copytree(project, out, ignore=ignore)
    config = out / "project.godot"
    text = config.read_text(encoding="utf-8", errors="replace")
    renamed = re.sub(r'(config/name\s*=\s*)"[^"]*"', rf'\1"{label}"', text, count=1)
    config.write_text(renamed, encoding="utf-8")
    leftovers = [str(p.relative_to(out)) for p in out.rglob("*")
                 if p.is_file() and p.suffix.lower() in EXCLUDE_SUFFIXES]
    print(f"[OK] staged {out} as {label!r} ({len(list(out.rglob('*')))} entries)")
    print(f"[INFO] stripped {len(stripped)} name-bearing item(s): {', '.join(sorted(set(stripped))) or 'none'}")
    if leftovers:
        print(f"[WARN] markdown still inside the staged copy: {', '.join(leftovers[:6])}")
    print(f"[INFO] run it with: {engine} --path {out} --resolution 1280x720")
    return 0


def brief(staged: Path, round_number: int, engine: str) -> int:
    """Write the brief next to the staged copy, so it never lands inside the game."""
    if not (staged / "project.godot").exists():
        print(f"[ERROR] {staged} is not a staged project (no project.godot)")
        return 2
    target = staged.parent / f"brief-round-{round_number}.md"
    target.write_text(BRIEF.format(round=round_number, staged=staged, engine=engine), encoding="utf-8")
    print(f"[OK] brief: {target}")
    print("[INFO] give the player the brief and the staged path, nothing else")
    return 0


def record(out: Path, round_number: int, lost: int, player: str, build: str, notes_file: Optional[Path]) -> int:
    """Write one round file in the fixed shape `compare` reads."""
    notes = "(fill in)"
    if notes_file:
        if not notes_file.exists():
            print(f"[ERROR] no notes at {notes_file}")
            return 2
        notes = notes_file.read_text(encoding="utf-8", errors="replace").strip()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(RECORD.format(round=round_number, lost=lost, player=player, build=build,
                                 notes=notes, next_round=round_number + 1), encoding="utf-8")
    print(f"[OK] round {round_number}: {out} (lost {lost})")
    return 0


def read_rounds(directory: Path) -> List[Dict[str, object]]:
    """Every `NN.md` round file, with its Lost count."""
    rounds: List[Dict[str, object]] = []
    for path in sorted(directory.glob("*.md")):
        match = re.match(r"^(\d+)", path.stem)
        if not match:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        lost = LOST_RE.search(text)
        rounds.append({
            "round": int(match.group(1)),
            "file": path.name,
            "lost": int(lost.group(1)) if lost else None,
        })
    return sorted(rounds, key=lambda r: int(r["round"]))


def compare(directory: Path, strict: bool) -> int:
    """Show the lost-per-round table and fail when a later round lost more than the one before."""
    rounds = read_rounds(directory)
    if not rounds:
        print(f"[ERROR] no round files in {directory}")
        return 2
    for row in rounds:
        print(f"  round {row['round']}: lost {row['lost'] if row['lost'] is not None else 'NOT RECORDED'} ({row['file']})")
    unrecorded = [r for r in rounds if r["lost"] is None]
    if unrecorded:
        print(f"[ERROR] {len(unrecorded)} round(s) have no Lost line: {', '.join(str(r['file']) for r in unrecorded)}")
        return 1
    worse = [(a, b) for a, b in zip(rounds, rounds[1:]) if int(b["lost"]) >= int(a["lost"])]
    for before, after in worse:
        print(f"[WARN] round {after['round']} lost {after['lost']} places, round {before['round']} lost {before['lost']}: "
              f"the fix did not make the screen easier to read")
    if not worse:
        print("[OK] every round after the first lost fewer places: the legibility fixes landed")
    return 1 if (worse and strict) else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Stage a blind playtest, brief the player, and record the rounds.")
    sub = parser.add_subparsers(dest="command", required=True)

    stage_cmd = sub.add_parser("stage", help="Copy a project to a neutral folder with nothing that names it")
    stage_cmd.add_argument("project")
    stage_cmd.add_argument("--out", required=True)
    stage_cmd.add_argument("--label", default="g1", help="Neutral name for the copy (default g1)")
    stage_cmd.add_argument("--engine", default="godot", help="Engine command shown in the brief (default godot)")

    brief_cmd = sub.add_parser("brief", help="Write the blind player's brief")
    brief_cmd.add_argument("staged")
    brief_cmd.add_argument("--round", type=int, default=1)
    brief_cmd.add_argument("--engine", default="godot")

    record_cmd = sub.add_parser("record", help="Write one round file")
    record_cmd.add_argument("out")
    record_cmd.add_argument("--round", type=int, required=True)
    record_cmd.add_argument("--lost", type=int, required=True)
    record_cmd.add_argument("--player", default="blind subagent")
    record_cmd.add_argument("--build", default="local")
    record_cmd.add_argument("--notes-file")

    compare_cmd = sub.add_parser("compare", help="Compare rounds and fail when a round got worse")
    compare_cmd.add_argument("directory")
    compare_cmd.add_argument("--strict", action="store_true", help="Fail on a round that did not improve")

    args = parser.parse_args()
    if args.command == "stage":
        return stage(Path(args.project).resolve(), Path(args.out).resolve(), args.label, args.engine)
    if args.command == "brief":
        return brief(Path(args.staged).resolve(), args.round, args.engine)
    if args.command == "record":
        notes = Path(args.notes_file).resolve() if args.notes_file else None
        return record(Path(args.out), args.round, args.lost, args.player, args.build, notes)
    return compare(Path(args.directory), args.strict)


if __name__ == "__main__":
    sys.exit(main())
