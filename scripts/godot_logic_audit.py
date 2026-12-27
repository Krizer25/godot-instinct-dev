#!/usr/bin/env python3
"""
godot_logic_audit.py (v9) - Zero-dependency Godot 4 deep logic, invariant, and state-flow auditor.

Statically scans a Godot 4 project's .gd files for high-risk logic bugs before runtime.
Comments and string contents are ignored by the rules (a string that says "win" is not a win).

Rules
  1. UNGUARDED_INPUT         (MEDIUM) Input handler with no visible state/menu/dead guard.
  2. RESOURCE_CONSERVATION   (MEDIUM) Positive resource mutation in an input/RPC path without clamp/cost/cooldown.
  3. RPC_AUTHORITY           (HIGH)   @rpc("any_peer") handler that never calls multiplayer.is_server().
     RPC_SENDER_IDENTITY     (HIGH)   @rpc("any_peer") handler that never reads get_remote_sender_id().
  4. RPC_CLAIM_RACE          (HIGH)   [v9] @rpc("any_peer") handler that mutates shared state without an
                                      earlier claim / lock / limit / cooldown / has() guard that is
                                      tied to that state. Double-pickup and double-grant bugs live here.
  5. HUD_STALE_VALUE         (MEDIUM) [v9] Label/ProgressBar-style value written with dynamic data only in
                                      _ready() and never updated by any other function in the project.
  6. RESET_TIME_SCALE        (HIGH)   [v9] Engine.time_scale set to a non-1.0 value and never reset in reset_run().
     RESET_TIMER             (MEDIUM) [v9] A Timer is started but reset_run() never stops or resets it.
     RESET_POOL              (MEDIUM) [v9] A pool-like collection mutated during play but not reset in reset_run().
     RESET_PEER_STATE        (MEDIUM) [v9] A peer/player/roster collection mutated during play but not reset.
     RESET_RUN_MISSING       (MEDIUM) [v9] Timers, pools or peer state exist but the project has no reset_run().
  7. END_STATE_MAP           (INFO)   Map of win / death / respawn / scene-change sites for causal-chain review.

Gate semantics
  --strict     exit 1 when any HIGH or MEDIUM finding exists (v9 default gate, "0 errors and 0 warnings").
  --high-only  exit 1 only for HIGH findings (the v8 gate, kept for legacy projects).

Usage:
    python3 godot_logic_audit.py <project_dir> [--strict | --high-only] [--json]
"""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

# Regexes run on "code" (comments removed, string literals kept) or on "blank" (comments removed,
# string contents removed). Blank text is used for rule matching; code text is used when a value matters.
INPUT_RE = re.compile(r"Input\.is_action_(?:just_)?pressed\(\s*&?[\"']([^\"']+)[\"']\s*\)|KEY_[A-Z0-9_]+")
STATE_GUARD_RE = re.compile(r"\b(state|is_dead|dead|paused|in_menu|menu_open|ui_open|can_\w*|locked|disabled|is_active|is_interacting|busy)\b")
RESOURCE_MUT_RE = re.compile(r"\b([a-zA-Z0-9_]*(?:fuel|ore|money|gold|cash|coin|hp|health|ammo|stamina|energy|brace|battery|light)[a-zA-Z0-9_]*)\s*(\+=|-=)\s*(.+)")
GUARD_HINTS_RE = re.compile(r"\b(clamp|clampf|clampi|min|minf|mini|max|maxf|maxi|cost|price|cooldown|cd|timer|is_server)\b")
END_STATE_RE = re.compile(r"\b(win|victory|escape|escaped|game_over|die|died|death|respawn|reset_run|end_run|change_scene_to_file|change_scene_to_packed)\b")
FUNC_RE = re.compile(r"^(?:static\s+)?func\s+([A-Za-z0-9_]+)\s*\(")
RPC_RE = re.compile(r"^@rpc\b\s*(?:\(([^)]*)\))?")
CLASS_VAR_RE = re.compile(r"^(?:@\w+(?:\([^)]*\))?\s+)*var\s+([A-Za-z_]\w*)")
TIMER_DECL_RE = re.compile(r"^(?:@\w+(?:\([^)]*\))?\s+)*var\s+([A-Za-z_]\w*)\s*(?::\s*Timer\b|=\s*Timer\.new\()")
TIME_SCALE_SITE_RE = re.compile(r"\bEngine\.time_scale\s*=(?!=)\s*(.+)$")
TIME_SCALE_TRIVIAL_RE = re.compile(r"^1(?:\.0*)?$")
TIMER_START_RE = re.compile(r"(?<![\w.])([$%][\w/]+|[A-Za-z_]\w*)\s*\.\s*start\s*\(")
MUT_CALL_RE = re.compile(r"([A-Za-z_]\w*)(?:\[[^\]]*\])?\s*\.\s*(erase|remove_at|pop_back|pop_front|pop_at|clear|append|append_array|push_back|push_front|insert|remove_child|add_child|queue_free|free)\s*\(")
MUT_BARE_RE = re.compile(r"(?<![\w.])(add_child|queue_free)\s*\(")
ASSIGN_RE = re.compile(r"^\s*([A-Za-z_]\w*)(?:\[[^\]]*\])?(?:\.[A-Za-z_]\w*)*\s*(\+=|-=|\*=|=)(?!=)")
CLAIM_TOKEN_RE = re.compile(
    r"\b(claim\w*|lock\w*|taken|picked\w*|collected|consumed|owner\w*|owned|in_use|busy|pending\w*|"
    r"available\w*|already\w*|seen|dedup\w*|cool\w*|limit\w*|max\w*|quota\w*|cap|has|can_\w+)\b"
)
HUD_WRITE_RE = re.compile(r"^\s*([$%]?[A-Za-z_][\w$%/.]*)\s*\.\s*(text|value)\s*=(?!=)\s*(.+)$")
HUD_SETTER_RE = re.compile(r"^\s*([$%]?[A-Za-z_][\w$%/.]*)\s*\.\s*(set_text|set_value)\s*\((.*)\)\s*$")
HUD_NAME_RE = re.compile(r"(label|bar|meter|hud|counter|text|progress|gauge|display|status|score|ore|fuel|hp|health|timer)", re.I)
STATIC_RHS_RE = re.compile(r"^(?:&?\"\"|-?[0-9.]+|true|false|null)$")
POOL_NAME_RE = re.compile(r"(^|_)(pool|pools|free_list|freelist|recycle\w*|available)(_|$)|_pool$")
PEER_NAME_RE = re.compile(r"(^|_)(peers?|roster|clients?|connected)(_|$)|peer")
PLAYER_NAME_RE = re.compile(r"(^|_)players?(_|$)")
COLLECTION_DECL_RE = re.compile(r":\s*(?:Array|Dictionary|Packed\w*Array)\b|=\s*(?:\[|\{|Array\(|Dictionary\(|Packed\w*Array\(|Array\[)")
COLLECTION_CALL_RE = re.compile(r"\s*(?:\[[^\]]*\])?\s*\.\s*(append|append_array|push_back|push_front|pop_back|pop_front|erase|clear|insert|remove_at)\s*\(")
COLLECTION_SUBSCRIPT_ASSIGN_RE = re.compile(r"\s*\[[^\]]*\]\s*(\+=|-=|=)(?!=)")
COLLECTION_REASSIGN_RE = re.compile(r"\s*=(?!=)")


def collection_mutated(name: str, blank: str) -> bool:
    """True when `name` is mutated on this line: container call, subscript assignment, or reassignment."""
    if not mentions(name, blank):
        return False
    for pattern in (COLLECTION_CALL_RE, COLLECTION_SUBSCRIPT_ASSIGN_RE, COLLECTION_REASSIGN_RE):
        if re.search(r"\b" + re.escape(name) + r"\b" + pattern.pattern, blank):
            return True
    return False


def split_code(line: str) -> Tuple[str, str]:
    """Return (code with strings kept, code with string contents removed), both without comments."""
    keep: List[str] = []
    blank: List[str] = []
    quote: Optional[str] = None
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if quote is None:
            if ch == "#":
                break
            keep.append(ch)
            blank.append(ch)
            if ch in "\"'":
                quote = ch
        else:
            if ch == "\\" and i + 1 < n:
                keep.append(line[i:i + 2])
                i += 2
                continue
            if ch == quote:
                quote = None
                keep.append(ch)
                blank.append(ch)
            else:
                keep.append(ch)
        i += 1
    return "".join(keep), "".join(blank)


def extract_functions(lines: List[str]) -> List[Dict[str, Any]]:
    """Split top-level functions. Column-0 statements other than func/@rpc end the current function."""
    funcs: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None
    pending_rpc: Optional[str] = None

    for idx, raw in enumerate(lines, start=1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            if current is not None:
                current["body"].append((idx, raw))
            continue
        if raw[0].isspace():
            if current is not None:
                current["body"].append((idx, raw))
            continue
        rpc_m = RPC_RE.match(stripped)
        if rpc_m:
            if current is not None:
                funcs.append(current)
                current = None
            pending_rpc = rpc_m.group(1) or ""
            continue
        fn_m = FUNC_RE.match(stripped)
        if fn_m:
            if current is not None:
                funcs.append(current)
            current = {
                "name": fn_m.group(1),
                "start_line": idx,
                "is_rpc": pending_rpc is not None,
                "rpc_args": pending_rpc or "",
                "body": [(idx, raw)],
            }
            pending_rpc = None
            continue
        if current is not None:
            funcs.append(current)
            current = None
        pending_rpc = None

    if current is not None:
        funcs.append(current)
    return funcs


def load_units(project_root: Path) -> List[Dict[str, Any]]:
    units: List[Dict[str, Any]] = []
    for gd_file in sorted(project_root.rglob("*.gd")):
        rel_path = gd_file.relative_to(project_root)
        if ".godot" in rel_path.parts or "addons" in rel_path.parts:
            continue
        if "tests" in rel_path.parts[:-1] or gd_file.name.startswith("test_"):
            continue
        lines = gd_file.read_text(encoding="utf-8", errors="replace").splitlines()
        code = [split_code(line) for line in lines]
        class_vars: Dict[str, int] = {}
        collection_vars: Set[str] = set()
        timer_vars: Set[str] = set()
        for idx, (keep, blank) in enumerate(code, start=1):
            if not lines[idx - 1][:1].isspace():
                cm = CLASS_VAR_RE.match(blank.strip())
                if cm:
                    class_vars.setdefault(cm.group(1), idx)
                    if COLLECTION_DECL_RE.search(blank):
                        collection_vars.add(cm.group(1))
                tm = TIMER_DECL_RE.match(blank.strip())
                if tm:
                    timer_vars.add(tm.group(1))
        units.append({
            "rel": rel_path.as_posix(),
            "lines": lines,
            "code": code,
            "funcs": extract_functions(lines),
            "class_vars": class_vars,
            "collection_vars": collection_vars,
            "timer_vars": timer_vars,
            "multiplayer_context": re.search(r"multiplayer|peer", "\n".join(lines)) is not None,
        })
    return units


def body_code(unit: Dict[str, Any], fn: Dict[str, Any]) -> List[Tuple[int, str, str]]:
    return [(idx, unit["code"][idx - 1][0], unit["code"][idx - 1][1]) for idx, _ in fn["body"]]


def hud_key(target: str) -> str:
    cleaned = target.replace("$", "").replace("%", "")
    parts = [p for p in re.split(r"[/.]", cleaned) if p]
    return parts[-1] if parts else ""


def mentions(name: str, text: str) -> bool:
    return re.search(r"\b" + re.escape(name) + r"\b", text) is not None


def claim_race_gap(bcode: List[Tuple[int, str, str]], class_vars: Dict[str, int]) -> Optional[int]:
    """Return the line of the first mutation that lacks an earlier claim/limit guard, else None."""
    mutations: List[Tuple[int, Set[str]]] = []
    for pos, (idx, _keep, blank) in enumerate(bcode):
        if pos == 0:
            continue  # signature line
        names: Set[str] = set(m.group(1) for m in MUT_CALL_RE.finditer(blank))
        if MUT_BARE_RE.search(blank):
            names.add("<bare-call>")
        flat = re.sub(r"\bself\.", "", blank)
        am = ASSIGN_RE.match(flat)
        if am and am.group(1) in class_vars:
            names.add(am.group(1))
        if names:
            mutations.append((pos, names))
    if not mutations:
        return None

    first_pos, _ = mutations[0]
    shared: Set[str] = set()
    for _, names in mutations:
        shared |= {n for n in names if not n.startswith("<")}

    for pos in range(1, first_pos):
        idx, _keep, blank = bcode[pos]
        if not re.match(r"^\s*(if|elif)\b", blank):
            continue
        tied = CLAIM_TOKEN_RE.search(blank) is not None or any(mentions(n, blank) for n in shared)
        if not tied:
            continue
        follow = [bcode[k][2] for k in range(pos + 1, min(pos + 4, len(bcode)))]
        if any(re.match(r"^\s*(return|continue|break)\b", f) for f in follow):
            return None
    return bcode[first_pos][0]


def audit_project(project_root: Path) -> Dict[str, Any]:
    report: Dict[str, Any] = {
        "project": project_root.name,
        "findings": [],
        "rpc_map": [],
        "end_state_map": [],
        "input_action_map": [],
        "reset_map": {},
        "summary": {"high": 0, "medium": 0, "info": 0},
    }
    findings: List[Dict[str, Any]] = report["findings"]

    def add(severity: str, category: str, location: str, func: str, message: str) -> None:
        findings.append({"severity": severity, "category": category, "location": location, "func": func, "message": message})

    units = load_units(project_root)

    # --- Pass 1: per-function rules (RPC, input, resource, end-state) ---------------------------
    hud_writes: List[Dict[str, Any]] = []
    for unit in units:
        rel = unit["rel"]
        class_vars: Dict[str, int] = unit["class_vars"]
        for fn in unit["funcs"]:
            fn_name: str = fn["name"]
            fn_start: int = fn["start_line"]
            bcode = body_code(unit, fn)
            blank_text = "\n".join(b for _, _, b in bcode)

            if fn["is_rpc"]:
                rpc_args = fn["rpc_args"]
                is_any_peer = "any_peer" in rpc_args
                has_server_check = "is_server()" in blank_text
                has_sender_id = "get_remote_sender_id()" in blank_text
                report["rpc_map"].append({
                    "file": rel, "line": fn_start, "func": fn_name, "rpc_args": rpc_args,
                    "is_any_peer": is_any_peer, "checks_is_server": has_server_check,
                    "uses_sender_id": has_sender_id,
                    "mutates_resource": bool(RESOURCE_MUT_RE.search(blank_text)),
                })
                if is_any_peer and not has_server_check:
                    add("HIGH", "RPC_AUTHORITY", f"{rel}:{fn_start}", fn_name,
                        f"@rpc({rpc_args}) `{fn_name}` does not check `multiplayer.is_server()` before mutating state.")
                if is_any_peer and not has_sender_id:
                    add("HIGH", "RPC_SENDER_IDENTITY", f"{rel}:{fn_start}", fn_name,
                        f"@rpc({rpc_args}) `{fn_name}` does not read `get_remote_sender_id()` (risk of applying client action to host state).")
                if is_any_peer:
                    gap_line = claim_race_gap(bcode, class_vars)
                    if gap_line is not None:
                        add("HIGH", "RPC_CLAIM_RACE", f"{rel}:{gap_line}", fn_name,
                            f"@rpc({rpc_args}) `{fn_name}` mutates shared state with no earlier claim/lock/limit guard tied to it. Two clients can both be granted the same pickup or action.")

            for line_no, keep, blank in bcode:
                in_m = INPUT_RE.search(keep)
                if in_m:
                    action_name = in_m.group(1) or in_m.group(0)
                    has_guard = STATE_GUARD_RE.search(blank_text) is not None
                    report["input_action_map"].append({
                        "file": rel, "line": line_no, "func": fn_name,
                        "action": action_name, "has_state_guard": has_guard,
                    })
                    if not has_guard:
                        add("MEDIUM", "UNGUARDED_INPUT", f"{rel}:{line_no}", fn_name,
                            f"Input `{action_name}` in `{fn_name}` has no visible state guard (e.g. dead/menu/paused check). Verify what happens if pressed in invalid states.")

                res_m = RESOURCE_MUT_RE.search(blank)
                if res_m:
                    var_name, op, rhs = res_m.group(1), res_m.group(2), res_m.group(3).strip()
                    in_sensitive_ctx = bool(fn["is_rpc"]) or fn_name in ("_input", "_unhandled_input", "_process", "_physics_process") or "input" in fn_name.lower()
                    if op == "+=" and in_sensitive_ctx and not GUARD_HINTS_RE.search(blank_text):
                        add("MEDIUM", "RESOURCE_CONSERVATION", f"{rel}:{line_no}", fn_name,
                            f"Positive resource mutation `{var_name} += {rhs}` in `{fn_name}` lacks visible clamp/cost/cooldown guard (check for free refill or spam exploit).")

                if END_STATE_RE.search(blank) and not FUNC_RE.match(blank.strip()):
                    report["end_state_map"].append({
                        "file": rel, "line": line_no, "func": fn_name, "snippet": keep.strip()[:120],
                    })

                hm = HUD_WRITE_RE.match(blank) or HUD_SETTER_RE.match(blank)
                if hm:
                    target = hm.group(1)
                    rhs_blank = hm.group(3).strip()
                    dynamic = not (STATIC_RHS_RE.match(rhs_blank) or rhs_blank.startswith("tr("))
                    hud_writes.append({"rel": rel, "func": fn_name, "key": hud_key(target), "line": line_no, "dynamic": dynamic})

    # --- Pass 2: HUD stale values ---------------------------------------------------------------
    outside_ready_keys = {w["key"] for w in hud_writes if w["func"] != "_ready"}
    for w in hud_writes:
        if w["func"] == "_ready" and w["dynamic"] and HUD_NAME_RE.search(w["key"]) and w["key"] not in outside_ready_keys:
            add("MEDIUM", "HUD_STALE_VALUE", f"{w['rel']}:{w['line']}", "_ready",
                f"HUD `{w['key']}` gets dynamic data only in `_ready()`; no other function in the project updates it, so it goes stale after the first change. Connect a signal or update per change.")

    # --- Pass 3: reset_run coverage -------------------------------------------------------------
    reset_text_parts: List[str] = []
    reset_files: List[str] = []
    for unit in units:
        for fn in unit["funcs"]:
            if fn["name"] == "reset_run":
                reset_files.append(unit["rel"])
                reset_text_parts.append("\n".join(b for _, _, b in body_code(unit, fn)))
    has_reset = bool(reset_files)
    reset_text = "\n".join(reset_text_parts)

    time_sites: List[Tuple[str, int, str]] = []
    timer_starts: List[Tuple[str, int, str]] = []
    pool_hits: List[Tuple[str, int, str]] = []
    peer_hits: List[Tuple[str, int, str]] = []

    for unit in units:
        rel = unit["rel"]
        for idx, (keep, blank) in enumerate(unit["code"], start=1):
            tsm = TIME_SCALE_SITE_RE.search(keep)
            if tsm:
                time_sites.append((rel, idx, tsm.group(1).strip()))
            for sm in TIMER_START_RE.finditer(blank):
                recv = sm.group(1)
                key = hud_key(recv)
                if recv.startswith(("$", "%")) or key in unit["timer_vars"]:
                    timer_starts.append((rel, idx, key))

        for name, decl_line in unit["class_vars"].items():
            if name not in unit["collection_vars"]:
                continue  # scalars (bools, counters) are not pools or peer rosters
            is_pool = POOL_NAME_RE.search(name) is not None
            is_peer = PEER_NAME_RE.search(name) is not None or (
                unit["multiplayer_context"] and PLAYER_NAME_RE.search(name) is not None
            )
            if not (is_pool or is_peer):
                continue
            mutated = False
            for fn in unit["funcs"]:
                if fn["name"] == "reset_run":
                    continue
                for _idx, _keep, blank in body_code(unit, fn):
                    if collection_mutated(name, blank):
                        mutated = True
                        break
                if mutated:
                    break
            if mutated:
                (pool_hits if is_pool else peer_hits).append((rel, decl_line, name))

    time_nontrivial = [s for s in time_sites if not TIME_SCALE_TRIVIAL_RE.match(s[2])]
    time_covered = re.search(r"\bEngine\.time_scale\s*=", reset_text) is not None
    for rel, idx, rhs in time_nontrivial:
        if not time_covered:
            add("HIGH", "RESET_TIME_SCALE", f"{rel}:{idx}", "-",
                f"`Engine.time_scale = {rhs}` is never reset to 1.0 in `reset_run()`. A restart or disconnect can leave the whole game slowed or frozen.")

    seen_timers: Set[str] = set()
    for rel, idx, key in timer_starts:
        if key and key not in seen_timers and not mentions(key, reset_text):
            seen_timers.add(key)
            add("MEDIUM", "RESET_TIMER", f"{rel}:{idx}", "-",
                f"Timer `{key}` is started but `reset_run()` never stops or resets it. A stale timeout can fire into the next run.")
    for rel, idx, name in pool_hits:
        if not mentions(name, reset_text):
            add("MEDIUM", "RESET_POOL", f"{rel}:{idx}", "-",
                f"Pool-like collection `{name}` is mutated during play but `reset_run()` does not reset it. Active items may leak across runs.")
    for rel, idx, name in peer_hits:
        if not mentions(name, reset_text):
            add("MEDIUM", "RESET_PEER_STATE", f"{rel}:{idx}", "-",
                f"Peer/player collection `{name}` is mutated during play but `reset_run()` does not reset it. Stale peers can survive a restart.")

    if not has_reset and (timer_starts or pool_hits or peer_hits):
        add("MEDIUM", "RESET_RUN_MISSING", "project", "-",
            "Timers, pools or peer state exist but no `reset_run()` function was found. Centralize run-state reset (see SKILL.md Best Practices).")

    report["reset_map"] = {
        "has_reset_run": has_reset,
        "reset_run_files": reset_files,
        "time_scale_sites": [{"file": f, "line": l, "value": v} for f, l, v in time_sites],
        "timer_starts": [{"file": f, "line": l, "timer": k} for f, l, k in timer_starts],
    }

    for f in findings:
        sev = f["severity"].lower()
        if sev in report["summary"]:
            report["summary"][sev] += 1
    return report


def print_human_report(report: Dict[str, Any]) -> None:
    s = report["summary"]
    print(f"=== Godot 4 Deep Logic & State Audit (v9): {report['project']} ===")
    print(f"Findings: {s['high']} HIGH, {s['medium']} MEDIUM | Mapped: {len(report['rpc_map'])} RPCs, {len(report['input_action_map'])} inputs, {len(report['end_state_map'])} end-state sites")

    if report["findings"]:
        print("\n--- Logic Risk Findings ---")
        for f in report["findings"]:
            print(f"[{f['severity']}][{f['category']}] {f['location']} ({f['func']}): {f['message']}")

    if report["rpc_map"]:
        print("\n--- Multiplayer RPC Authority Map ---")
        for r in report["rpc_map"]:
            print(
                f"  {r['file']}:{r['line']} {r['func']} ({r['rpc_args']}) "
                f"[is_server={r['checks_is_server']}, sender_id={r['uses_sender_id']}, mutates_res={r['mutates_resource']}]"
            )

    if report["end_state_map"]:
        print("\n--- End-State / Win / Respawn / Scene Transition Sites (Trace Causal Chains!) ---")
        for e in report["end_state_map"][:25]:
            print(f"  {e['file']}:{e['line']} ({e['func']}): {e['snippet']}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Deep logic, invariant, and state-flow auditor for Godot 4 projects (v9).")
    parser.add_argument("project_dir", help="Path to Godot 4 project directory")
    gate = parser.add_mutually_exclusive_group()
    gate.add_argument("--strict", action="store_true", help="Exit 1 on any HIGH or MEDIUM finding")
    gate.add_argument("--high-only", action="store_true", help="Exit 1 only on HIGH findings (v8 gate)")
    parser.add_argument("--json", action="store_true", help="Output structured JSON report")
    args = parser.parse_args()

    project_root = Path(args.project_dir).resolve()
    if not (project_root / "project.godot").exists():
        print(f"[ERROR] project.godot not found in {project_root}", file=sys.stderr)
        return 2

    report = audit_project(project_root)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print_human_report(report)

    high = report["summary"]["high"]
    medium = report["summary"]["medium"]
    if args.strict and (high > 0 or medium > 0):
        return 1
    if args.high_only and high > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
