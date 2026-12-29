#!/usr/bin/env python3
"""
run_trigger_evals.py (v13) - Measure whether this skill fires when it should, and stays quiet when it should not.

A skill's description is the only thing a router reads. Ours was a list of
keywords that nobody had measured: nine lines of "godot, gdscript, tscn,
gdshader" and no evidence that a prompt like "the game shakes when I move" or
"the UI is unreadable" ever reaches it. The eval set in evals/triggers.json is
the measurement: prompts that must select this skill, near-misses that share its
words but need something else, combos that need it plus another skill, and
prompts that are not game work at all.

This script has two jobs, and it never calls a model:

    --check     the eval set itself is sound: enough prompts, unique ids, every
                near-miss says what it actually needs, and no "none" prompt
                smuggles in one of the skill's trigger words
    --score     a recorded run is scored: precision, recall, and the near-miss
                false-positive rate, per kind and overall

The shape follows gamedev-skills/awesome-gamedev-agent-skills' trigger evals
(Apache-2.0 - see ATTRIBUTION.md); the prompt set is ours.

Recording a run: give a harness evals/triggers.json, have it record which skill
each prompt selected, and save it as

    {"skill": "godot-instinct-dev", "model": "…", "date": "…",
     "decisions": {"should-01": ["godot-instinct-dev"], "none-01": []}}

`--template` writes that skeleton with every decision empty so a harness can
fill it in. An empty decision counts as "selected nothing", which is a real
answer for `none` and a miss for `should`.

Exit codes: 0 the set is sound / the run passed its thresholds, 1 it is not,
2 usage.

Usage:
    python3 scripts/run_trigger_evals.py --check
    python3 scripts/run_trigger_evals.py --template > /tmp/decisions.json
    python3 scripts/run_trigger_evals.py --score /tmp/decisions.json --min-recall 0.9
"""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

SKILL_ROOT = Path(__file__).resolve().parent.parent
EVALS = SKILL_ROOT / "evals" / "triggers.json"
SKILL_MD = SKILL_ROOT / "SKILL.md"
KINDS = ("should", "near-miss", "combo", "none")


def load_evals(path: Path) -> Dict[str, object]:
    """Parse the eval set."""
    return json.loads(path.read_text(encoding="utf-8"))


def trigger_keywords() -> List[str]:
    """The trigger words the skill's own description claims, lowercased."""
    if not SKILL_MD.exists():
        return []
    text = SKILL_MD.read_text(encoding="utf-8", errors="replace")
    match = re.search(r"Triggers:\s*(.+)", text)
    if not match:
        return []
    words = re.findall(r'"([^"]+)"', match.group(1))
    return [w.lower() for w in words if w.strip()]


def check_set(data: Dict[str, object]) -> List[str]:
    """Every structural rule the eval set has to hold to be worth scoring."""
    problems: List[str] = []
    skill = data.get("skill")
    prompts = data.get("prompts") or []
    if not skill:
        problems.append("the set names no skill")
    if not prompts:
        problems.append("the set has no prompts")
        return problems

    seen_ids: Dict[str, int] = {}
    seen_text: Dict[str, str] = {}
    counts: Dict[str, int] = {kind: 0 for kind in KINDS}
    keywords = trigger_keywords()

    for index, prompt in enumerate(prompts, start=1):
        ident = str(prompt.get("id") or f"#{index}")
        kind = str(prompt.get("kind") or "")
        text = str(prompt.get("prompt") or "").strip()
        if not text:
            problems.append(f"{ident}: empty prompt")
        if kind not in KINDS:
            problems.append(f"{ident}: kind {kind!r} is not one of {', '.join(KINDS)}")
            continue
        counts[kind] += 1
        if ident in seen_ids:
            problems.append(f"{ident}: duplicate id (also at position {seen_ids[ident]})")
        seen_ids[ident] = index
        key = text.lower()
        if key in seen_text:
            problems.append(f"{ident}: duplicate prompt text (also {seen_text[key]})")
        seen_text[key] = ident

        if kind == "near-miss" and not prompt.get("needs"):
            problems.append(f"{ident}: a near-miss must say what it actually needs")
        if kind == "combo":
            skills = prompt.get("skills") or []
            if len(skills) < 2:
                problems.append(f"{ident}: a combo needs at least two skills")
            elif skill not in skills:
                problems.append(f"{ident}: a combo that does not include {skill} is not a combo for it")
        if kind == "none" and keywords:
            hit = [w for w in keywords if re.search(rf"\b{re.escape(w)}\b", key)]
            if hit:
                problems.append(f"{ident}: a 'none' prompt carries trigger word(s) {hit}; "
                                f"it belongs in should or near-miss")

    minimum_should = int(data.get("min_should_per_skill") or 3)
    minimum_near = int(data.get("min_near_miss_per_skill") or 1)
    if counts["should"] < minimum_should:
        problems.append(f"only {counts['should']} 'should' prompt(s); at least {minimum_should} are required")
    if counts["near-miss"] < minimum_near:
        problems.append(f"only {counts['near-miss']} 'near-miss' prompt(s); at least {minimum_near} are required")
    if counts["none"] == 0:
        problems.append("no 'none' prompts: nothing tests that the skill stays quiet")
    return problems


def score(data: Dict[str, object], decisions: Dict[str, object], skill: str) -> Dict[str, object]:
    """Precision, recall and per-kind accuracy for one recorded run."""
    prompts = data.get("prompts") or []
    per_kind: Dict[str, Dict[str, int]] = {kind: {"total": 0, "correct": 0} for kind in KINDS}
    true_positive = false_positive = false_negative = 0
    misses: List[str] = []
    for prompt in prompts:
        ident = str(prompt.get("id"))
        kind = str(prompt.get("kind"))
        selected = decisions.get(ident) or []
        if isinstance(selected, str):
            selected = [selected]
        fired = skill in selected
        per_kind[kind]["total"] += 1
        if kind in ("should", "combo"):
            if fired:
                true_positive += 1
                per_kind[kind]["correct"] += 1
            else:
                false_negative += 1
                misses.append(f"{ident} ({kind}): not selected")
        else:
            if fired:
                false_positive += 1
                misses.append(f"{ident} ({kind}): selected, but this prompt needs {prompt.get('needs') or 'something else'}")
            else:
                per_kind[kind]["correct"] += 1
    precision = 1.0 if true_positive + false_positive == 0 else true_positive / (true_positive + false_positive)
    recall = 1.0 if true_positive + false_negative == 0 else true_positive / (true_positive + false_negative)
    return {
        "skill": skill,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "true_positive": true_positive,
        "false_positive": false_positive,
        "false_negative": false_negative,
        "per_kind": per_kind,
        "misses": misses,
    }


def template(data: Dict[str, object]) -> Dict[str, object]:
    """A decisions skeleton for a harness to fill in."""
    return {
        "skill": data.get("skill"),
        "model": "",
        "date": "",
        "decisions": {str(p.get("id")): [] for p in data.get("prompts") or []},
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check the trigger eval set, or score a recorded routing run. Never calls a model."
    )
    parser.add_argument("--evals", default=str(EVALS), help="Eval set (default: evals/triggers.json)")
    parser.add_argument("--check", action="store_true", help="Validate the eval set's structure and counts")
    parser.add_argument("--score", metavar="DECISIONS", help="Score a recorded decisions file")
    parser.add_argument("--template", action="store_true", help="Print an empty decisions file")
    parser.add_argument("--min-precision", type=float, default=0.90, help="Fail below this precision (default 0.90)")
    parser.add_argument("--min-recall", type=float, default=0.90, help="Fail below this recall (default 0.90)")
    parser.add_argument("--json", action="store_true", help="Machine-readable output")
    args = parser.parse_args()

    path = Path(args.evals)
    if not path.exists():
        print(f"[ERROR] No eval set at {path}")
        return 2
    try:
        data = load_evals(path)
    except ValueError as exc:
        print(f"[ERROR] {path} is not valid JSON: {exc}")
        return 2

    if args.template:
        print(json.dumps(template(data), indent=2))
        return 0

    if args.check:
        problems = check_set(data)
        counts = {kind: sum(1 for p in data.get("prompts") or [] if p.get("kind") == kind) for kind in KINDS}
        if args.json:
            print(json.dumps({"ok": not problems, "counts": counts, "problems": problems}, indent=2))
        else:
            print(f"Eval set: {path} ({sum(counts.values())} prompts: "
                  + ", ".join(f"{n} {kind}" for kind, n in counts.items()) + ")")
            for problem in problems:
                print(f"[ERROR] {problem}")
            if not problems:
                print("[OK] The set is sound: enough shoulds, at least one near-miss, and no trigger word "
                      "hiding in a 'none' prompt.")
        return 1 if problems else 0

    if args.score:
        decisions_path = Path(args.score)
        if not decisions_path.exists():
            print(f"[ERROR] No decisions file at {decisions_path}")
            return 2
        try:
            recorded = json.loads(decisions_path.read_text(encoding="utf-8"))
        except ValueError as exc:
            print(f"[ERROR] {decisions_path} is not valid JSON: {exc}")
            return 2
        skill = str(data.get("skill"))
        result = score(data, recorded.get("decisions") or {}, skill)
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print(f"Scoring {recorded.get('model') or 'an unnamed run'} against {skill}")
            for kind, row in result["per_kind"].items():
                share = (row["correct"] / row["total"] * 100) if row["total"] else 0.0
                print(f"  {kind:10s} {row['correct']}/{row['total']} ({share:.0f} percent)")
            print(f"  precision {result['precision']:.3f}  recall {result['recall']:.3f}")
            for miss in result["misses"]:
                print(f"[MISS] {miss}")
        ok = result["precision"] >= args.min_precision and result["recall"] >= args.min_recall
        if not ok and not args.json:
            print(f"[ERROR] below the gate: precision {result['precision']:.3f} (need {args.min_precision}), "
                  f"recall {result['recall']:.3f} (need {args.min_recall})")
        return 0 if ok else 1

    parser.print_usage()
    print("[ERROR] Give --check, --template or --score <decisions.json>.")
    return 2


if __name__ == "__main__":
    sys.exit(main())
