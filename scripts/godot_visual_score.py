#!/usr/bin/env python3
"""
godot_visual_score.py (v13) - Score a screen on named receptors instead of arguing about it.

`references/06` §4 carries a binary anti-slop rubric: a screen either passes or
it does not, and "it looks better now" is not a result you can act on twice. A
named, numbered receptor with a 0-2 score turns the loop into something a gate
can read: "TYPE-04 went from 1 to 2" is a change, "the HUD reads better" is a
feeling.

The rubric is 6 families of 8 receptors, 0-2 each, 96 total:

    HIER  hierarchy    what the eye lands on first, and in what order
    CONT  contrast     legibility of text, icons and states
    TYPE  typography   faces, sizes, numerals, casing
    AFFD  affordance   does it look like you can use it, and only if you can
    SPACE layout       safe areas, grid, scaling, overlap
    IDEN  identity     a deliberate look rather than a template's defaults

The receptor taxonomy and its IDs are this skill's own. The idea of scoring a
screen on named receptors rather than pass/fail comes from thedivergentai's
godot-agent-vision (LGPL-3.0), which is why nothing here is copied from it: the
concept is not copyrightable, their text and their receptor list are, and we use
neither. See ATTRIBUTION.md.

    python3 scripts/godot_visual_score.py --list
    python3 scripts/godot_visual_score.py --template > /tmp/scores.json
    python3 scripts/godot_visual_score.py --score /tmp/scores.json --min-total 72
    python3 scripts/godot_visual_score.py --compare /tmp/before.json /tmp/after.json

A score is refused, not guessed: an unknown receptor id is an error, a missing
receptor is an error, and a value outside 0-2 is an error. A partial screen does
not get to look like a good one.

Exit codes: 0 the score is valid and at or above the gate, 1 below the gate or
an invalid score, 2 usage.

Usage:
    python3 scripts/godot_visual_score.py --list
    python3 scripts/godot_visual_score.py --score scores.json [--min-total 72]
    python3 scripts/godot_visual_score.py --compare before.json after.json
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# id, family, what a 2 looks like
RECEPTORS: List[Tuple[str, str, str]] = [
    ("HIER-01", "hierarchy", "the one thing to do next is obvious in under a second"),
    ("HIER-02", "hierarchy", "the focal point sits in the middle third, not in a corner"),
    ("HIER-03", "hierarchy", "no two elements carry equal weight while competing for the same read"),
    ("HIER-04", "hierarchy", "the HUD never covers the reticle path or the next jump"),
    ("HIER-05", "hierarchy", "related elements group by proximity, not by a box drawn around them"),
    ("HIER-06", "hierarchy", "size ordering matches importance ordering"),
    ("HIER-07", "hierarchy", "depth reads: the foreground layer is unmistakably in front"),
    ("HIER-08", "hierarchy", "the main read has empty space around it"),

    ("CONT-01", "contrast", "body text over the scene passes 4.5:1 against its worst backdrop"),
    ("CONT-02", "contrast", "icons stay readable at the smallest supported resolution"),
    ("CONT-03", "contrast", "no pure white on pure black; the range is compressed at both ends"),
    ("CONT-04", "contrast", "every state change survives being viewed in greyscale"),
    ("CONT-05", "contrast", "damage and healing are readable in peripheral vision"),
    ("CONT-06", "contrast", "text over a busy backdrop has a plate, an outline or a scrim"),
    ("CONT-07", "contrast", "a disabled control is visibly disabled, not just dimmer by accident"),
    ("CONT-08", "contrast", "flashes stay under the photosensitivity threshold"),

    ("TYPE-01", "typography", "one display face and one body face, no more"),
    ("TYPE-02", "typography", "no display face on HP, ammo or the timer: those are read, not admired"),
    ("TYPE-03", "typography", "numerals are tabular, so a counter does not jitter as it changes"),
    ("TYPE-04", "typography", "no glyph under 14 px at 1080p, including the fine print"),
    ("TYPE-05", "typography", "line length stays under about 60 characters"),
    ("TYPE-06", "typography", "no fake bold, no outline soup, no drop shadow on top of a stroke"),
    ("TYPE-07", "typography", "casing is consistent across every label of the same kind"),
    ("TYPE-08", "typography", "text is never clipped by its own box, at any supported resolution"),

    ("AFFD-01", "affordance", "anything you can press looks pressable"),
    ("AFFD-02", "affordance", "hover, press and focus each have a state"),
    ("AFFD-03", "affordance", "the cursor or the prompt changes when a target is in range"),
    ("AFFD-04", "affordance", "a locked door looks locked before you walk into it"),
    ("AFFD-05", "affordance", "the same shape means the same action everywhere in the game"),
    ("AFFD-06", "affordance", "every prompt names the key, not just the verb"),
    ("AFFD-07", "affordance", "cooldowns and charges are visible before they block you"),
    ("AFFD-08", "affordance", "no dead zone that looks interactive"),

    ("SPACE-01", "layout", "the safe area is respected on every edge"),
    ("SPACE-02", "layout", "elements align to a grid instead of to each other by eye"),
    ("SPACE-03", "layout", "spacing comes from one scale, so 8 and 12 are not both used for the same gap"),
    ("SPACE-04", "layout", "corners are used before the centre for persistent HUD"),
    ("SPACE-05", "layout", "nothing overlaps at the minimum supported resolution"),
    ("SPACE-06", "layout", "the layout survives both a wide and a narrow aspect ratio"),
    ("SPACE-07", "layout", "nothing interactive is smaller than the minimum comfortable target"),
    ("SPACE-08", "layout", "nothing important sits where a device cutout or system bar will cover it"),

    ("IDEN-01", "identity", "the palette is a deliberate set of a few hues, not a rainbow"),
    ("IDEN-02", "identity", "no default engine theme colours are visible anywhere"),
    ("IDEN-03", "identity", "no gradient soup: gradients mark something, they do not decorate"),
    ("IDEN-04", "identity", "the icon set is one family with one stroke weight"),
    ("IDEN-05", "identity", "the screen could not be mistaken for a template with the logo swapped"),
    ("IDEN-06", "identity", "every effect serves a read the player needs"),
    ("IDEN-07", "identity", "no stock-asset look: no unmodified pack UI, no placeholder art shipped"),
    ("IDEN-08", "identity", "corner radii and stroke widths are consistent across the screen"),
]

FAMILIES = ["hierarchy", "contrast", "typography", "affordance", "layout", "identity"]
MAX_PER_RECEPTOR = 2


def by_id() -> Dict[str, Tuple[str, str]]:
    """id -> (family, what a 2 looks like)."""
    return {ident: (family, two) for ident, family, two in RECEPTORS}


def load_scores(path: Path) -> Dict[str, object]:
    """Read a scores file: either {id: value} or {"scores": {id: value}}."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("scores", data) if isinstance(data, dict) else {}


def validate(scores: Dict[str, object]) -> List[str]:
    """Every way a score file can be wrong, so a partial screen cannot pass as a good one."""
    problems: List[str] = []
    known = by_id()
    for ident, value in scores.items():
        if ident not in known:
            problems.append(f"{ident} is not a receptor in this rubric")
            continue
        if not isinstance(value, int) or isinstance(value, bool) or value < 0 or value > MAX_PER_RECEPTOR:
            problems.append(f"{ident} = {value!r}; a receptor scores 0, 1 or 2")
    missing = [ident for ident in known if ident not in scores]
    if missing:
        problems.append(f"{len(missing)} receptor(s) not scored: {', '.join(missing[:8])}"
                        + (" ..." if len(missing) > 8 else ""))
    return problems


def rollup(scores: Dict[str, object]) -> Dict[str, object]:
    """Per-family subtotals and the total out of 96."""
    families: Dict[str, Dict[str, int]] = {family: {"score": 0, "max": 0} for family in FAMILIES}
    for ident, family, _two in RECEPTORS:
        families[family]["max"] += MAX_PER_RECEPTOR
        value = scores.get(ident)
        if isinstance(value, int) and not isinstance(value, bool):
            families[family]["score"] += value
    total = sum(row["score"] for row in families.values())
    maximum = sum(row["max"] for row in families.values())
    return {"families": families, "total": total, "max": maximum,
            "percent": round(total / maximum * 100, 1) if maximum else 0.0}


def print_rollup(result: Dict[str, object]) -> None:
    """The table a reader can act on: family, score, and the share."""
    for family in FAMILIES:
        row = result["families"][family]
        share = (row["score"] / row["max"] * 100) if row["max"] else 0.0
        bar = "#" * int(share / 5)
        print(f"  {family:11s} {row['score']:2d}/{row['max']:2d}  {share:5.0f} percent  {bar}")
    print(f"  {'TOTAL':11s} {result['total']:2d}/{result['max']:2d}  {result['percent']:5.1f} percent")


def compare(before: Dict[str, object], after: Dict[str, object]) -> int:
    """Per-receptor deltas: the only form of 'it looks better' that a loop can act on."""
    problems = validate(before) + validate(after)
    if problems:
        for problem in problems:
            print(f"[ERROR] {problem}")
        return 1
    first = rollup(before)
    second = rollup(after)
    print(f"before: {first['total']}/{first['max']} ({first['percent']} percent)")
    print(f"after:  {second['total']}/{second['max']} ({second['percent']} percent)")
    moved_up = moved_down = 0
    for ident, _family, _two in RECEPTORS:
        delta = int(after[ident]) - int(before[ident])
        if delta > 0:
            moved_up += 1
            print(f"  +{delta} {ident}")
        elif delta < 0:
            moved_down += 1
            print(f"  {delta} {ident}")
    print(f"{moved_up} receptor(s) improved, {moved_down} got worse.")
    if second["total"] < first["total"]:
        print("[ERROR] the screen scores lower after the change")
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Score a screen on 48 named receptors (0-2 each, 96 total) and gate on the total."
    )
    parser.add_argument("--list", action="store_true", help="Print the rubric")
    parser.add_argument("--template", action="store_true", help="Print an empty scores file")
    parser.add_argument("--score", metavar="SCORES", help="Score file to validate and total")
    parser.add_argument("--compare", nargs=2, metavar=("BEFORE", "AFTER"), help="Two score files to compare")
    parser.add_argument("--min-total", type=int, default=0, help="Fail when the total is below this (default 0)")
    parser.add_argument("--json", action="store_true", help="Machine-readable output")
    args = parser.parse_args()

    if args.list:
        for ident, family, two in RECEPTORS:
            print(f"{ident:9s} {family:11s} 2 = {two}")
        print(f"\n{len(RECEPTORS)} receptors, {len(RECEPTORS) * MAX_PER_RECEPTOR} points total.")
        return 0

    if args.template:
        print(json.dumps({"scores": {ident: None for ident, _f, _t in RECEPTORS}}, indent=2))
        return 0

    if args.compare:
        try:
            return compare(load_scores(Path(args.compare[0])), load_scores(Path(args.compare[1])))
        except (OSError, ValueError) as exc:
            print(f"[ERROR] {exc}")
            return 2

    if not args.score:
        parser.print_usage()
        print("[ERROR] Give --list, --template, --score or --compare.")
        return 2

    try:
        scores = load_scores(Path(args.score))
    except (OSError, ValueError) as exc:
        print(f"[ERROR] {exc}")
        return 2
    problems = validate(scores)
    result = rollup(scores) if not problems else None
    if args.json:
        print(json.dumps({"problems": problems, "result": result}, indent=2))
    else:
        for problem in problems:
            print(f"[ERROR] {problem}")
        if result:
            print_rollup(result)
            weakest = sorted(((result["families"][f]["score"] / max(1, result["families"][f]["max"]), f)
                              for f in FAMILIES))[:2]
            print(f"weakest families: {', '.join(name for _share, name in weakest)}")
    if problems:
        return 1
    if int(result["total"]) < args.min_total:
        print(f"[ERROR] total {result['total']} is below the {args.min_total} gate")
        return 1
    print(f"[OK] {result['total']}/{result['max']} ({result['percent']} percent), gate {args.min_total}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
