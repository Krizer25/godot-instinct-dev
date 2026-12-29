#!/usr/bin/env python3
"""
godot_economy_sim.py - seeded Monte Carlo progression and role-balance simulator
for a configurable 3D first-person co-op mining game. Crew size and progression depth are project-defined. Pure stdlib. Same seed + config + run count => identical output.

MODEL (one run = one simulated team descent)
  Crew      One actor per role per `count` (default 1 each). Actors work trips back to
            back inside each session of `minutes_per_session`, each on its own clock.
  Trip      sample  = max(0, gauss(vein_yield_mean, vein_yield_spread * vein_yield_mean))
            haul    = min(capacity, sample * haul_rate)     (leftover vein yield is lost)
            load    = haul / capacity
            speed   = speed_base * speed_mul * (1 - min(max_slowdown, load * slow_factor))
            minutes = trip_minutes * reference_speed / speed
            A trip starts only if it finishes inside the session.
  Lamp      Burn per trip = fuel_burn_per_min * minutes / fuel_eff. Fuel_burn_per_min is
            set per layer, so depth scaling lives in the layer table. An empty lamp is
            refilled before the next trip: refuel_minutes pass and refuel_cost_ore is paid
            from the team pool. If the pool cannot pay, that actor's lamp stays dark for
            the rest of the session (dark_events).
  Pool      Every load goes into ONE shared team pool (no per-player wallets). Layer
            progress counts ore deposited while on that layer, so spending never blocks
            progress. Clearing a layer's ore_quota advances the whole team; clearing
            layer 10's quota ends the run.
  Shop      Between sessions, unowned tiers with unlock_layer <= current layer are bought
            in (unlock_layer, id) order when pool >= cost + reserve, where reserve =
            refuel_cost_ore * crew size (lamps are never starved by shopping). Tiers that
            cannot be afforded are skipped, not blocking.
  Effects   capacity_add adds to capacity; speed_mul multiplies speed; fuel_eff_mul
            multiplies lamp efficiency. role "shared" applies to every role.
  Session   Sessions run until layer 10 is cleared or max_sessions is used up.

METRICS
  reached[L]              share of runs that entered layer L (layer 10 = completion)
  median session / minutes on layer L, over runs that entered L (a stalled layer is
                          timed until the run ends)
  ore_share / mean_haul_per_trip per role, over all runs (sum haul / sum trips)
  bought_rate             share of runs that bought the tier
  affordable_by_unlock    share of runs whose pool first covered cost + reserve at or
                          before the tier's unlock_layer

FLAGS
  DEAD_UPGRADE_TIER    HIGH    bought_rate < dead-tier-rate, or affordable_by_unlock <
                               dead-tier-rate
  SNOWBALL_ROLE        MEDIUM  a role's ore_share > snowball-share, or best/worst
                               mean_haul_per_trip > snowball-ratio (attached to the best role)
  STALLED_PROGRESSION  HIGH    share reaching layer 10 < min-completion
                       MEDIUM  median minutes on layer L+1 / layer L > stall-factor
                               (both layers need >= 5 entering runs)

DEFAULTS
  snowball-share: 0.40 with 4+ roles; with fewer roles, min(0.9, 1.6 / roles).

EXIT CODES
  0  finished, or flags found without --strict
  1  --strict and at least one flag (HIGH or MEDIUM)
  2  config or usage error (message on stderr)

USAGE
  python3 godot_economy_sim.py --seed 1337 --runs 500
  python3 godot_economy_sim.py --config assets/economy/example_economy.json --json

Usage:
    python3 scripts/godot_economy_sim.py --config assets/economy/example_economy.json --seed 1337 --runs 500 --strict
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import heapq
import json
import math
import random
import statistics
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

MAX_LAYER = 10
MIN_ROLES = 2
MAX_ROLES = 8
MAX_CREW = 8
MIN_STALL_SAMPLE = 5
MIN_TRIP_MINUTES = 0.05  # floor so an extreme speed config cannot spin the event loop
SHARED = "shared"
DEFAULT_SEED = 1337
DEFAULT_RUNS = 300
DEFAULT_DEAD_TIER_RATE = 0.05
DEFAULT_SNOWBALL_RATIO = 1.8
DEFAULT_MIN_COMPLETION = 0.50
DEFAULT_STALL_FACTOR = 2.5
EXIT_OK, EXIT_STRICT_FLAGS, EXIT_CONFIG = 0, 1, 2

# Built-in defaults. Must equal assets/economy/example_economy.json (checked by tests).
DEFAULT_CONFIG: Dict[str, Any] = {
    "meta": {
        "name": "Example Co-op Mining Game reference economy",
        "notes": "Tier costs = team ore per session on layers U..U+1 / coverage target, "
                 "coverage per playbook 07 (unlock 1-2: 2.5-3.0x, 3-6: 1.4-2.0x, 7-10: 1.1-1.4x).",
    },
    "reference_speed_mps": 5.5,
    "carry": {"slow_factor": 0.45, "max_slowdown": 0.6},
    "session": {
        "minutes_per_session": 30, "max_sessions": 40, "lamp_fuel_capacity": 20,
        "refuel_cost_ore": 4, "refuel_minutes": 1.0,
    },
    "layers": [
        {"depth": 1, "vein_yield_mean": 10.0, "vein_yield_spread": 0.30, "trip_minutes": 2.0, "fuel_burn_per_min": 0.30, "ore_quota": 240},
        {"depth": 2, "vein_yield_mean": 10.5, "vein_yield_spread": 0.30, "trip_minutes": 2.2, "fuel_burn_per_min": 0.34, "ore_quota": 260},
        {"depth": 3, "vein_yield_mean": 11.5, "vein_yield_spread": 0.30, "trip_minutes": 2.4, "fuel_burn_per_min": 0.38, "ore_quota": 300},
        {"depth": 4, "vein_yield_mean": 12.0, "vein_yield_spread": 0.30, "trip_minutes": 2.6, "fuel_burn_per_min": 0.42, "ore_quota": 320},
        {"depth": 5, "vein_yield_mean": 12.5, "vein_yield_spread": 0.32, "trip_minutes": 2.8, "fuel_burn_per_min": 0.46, "ore_quota": 350},
        {"depth": 6, "vein_yield_mean": 13.0, "vein_yield_spread": 0.32, "trip_minutes": 3.0, "fuel_burn_per_min": 0.50, "ore_quota": 380},
        {"depth": 7, "vein_yield_mean": 13.5, "vein_yield_spread": 0.34, "trip_minutes": 3.2, "fuel_burn_per_min": 0.56, "ore_quota": 410},
        {"depth": 8, "vein_yield_mean": 14.0, "vein_yield_spread": 0.34, "trip_minutes": 3.4, "fuel_burn_per_min": 0.62, "ore_quota": 440},
        {"depth": 9, "vein_yield_mean": 14.5, "vein_yield_spread": 0.36, "trip_minutes": 3.6, "fuel_burn_per_min": 0.68, "ore_quota": 470},
        {"depth": 10, "vein_yield_mean": 15.0, "vein_yield_spread": 0.36, "trip_minutes": 3.8, "fuel_burn_per_min": 0.75, "ore_quota": 500},
    ],
    "roles": [
        {"id": "digger", "count": 1, "capacity_base": 10, "speed_base": 5.5, "haul_rate": 1.00},
        {"id": "hauler", "count": 1, "capacity_base": 16, "speed_base": 5.0, "haul_rate": 0.80},
        {"id": "prospector", "count": 1, "capacity_base": 8, "speed_base": 6.0, "haul_rate": 1.10},
        {"id": "fixer", "count": 1, "capacity_base": 12, "speed_base": 5.2, "haul_rate": 0.90},
    ],
    "tiers": [
        {"id": "digger_pan", "role": "digger", "cost": 100, "unlock_layer": 2, "effects": {"capacity_add": 2}},
        {"id": "hauler_sling", "role": "hauler", "cost": 100, "unlock_layer": 2, "effects": {"capacity_add": 4}},
        {"id": "prospector_mount", "role": "prospector", "cost": 100, "unlock_layer": 2, "effects": {"fuel_eff_mul": 1.15}},
        {"id": "fixer_brace_kit", "role": "fixer", "cost": 150, "unlock_layer": 3, "effects": {"fuel_eff_mul": 1.10}},
        {"id": "shared_wick", "role": "shared", "cost": 150, "unlock_layer": 3, "effects": {"fuel_eff_mul": 1.12}},
        {"id": "digger_carbide", "role": "digger", "cost": 160, "unlock_layer": 4, "effects": {"speed_mul": 1.10}},
        {"id": "prospector_scanner", "role": "prospector", "cost": 160, "unlock_layer": 4, "effects": {"speed_mul": 1.08, "fuel_eff_mul": 1.05}},
        {"id": "hauler_harness", "role": "hauler", "cost": 165, "unlock_layer": 5, "effects": {"speed_mul": 1.12}},
        {"id": "fixer_spare_wick", "role": "fixer", "cost": 165, "unlock_layer": 5, "effects": {"capacity_add": 2}},
        {"id": "digger_drill", "role": "digger", "cost": 185, "unlock_layer": 7, "effects": {"capacity_add": 2, "speed_mul": 1.05}},
        {"id": "prospector_deep_scope", "role": "prospector", "cost": 185, "unlock_layer": 7, "effects": {"fuel_eff_mul": 1.20}},
        {"id": "hauler_cradle", "role": "hauler", "cost": 180, "unlock_layer": 8, "effects": {"capacity_add": 6}},
        {"id": "fixer_lift_relay", "role": "fixer", "cost": 180, "unlock_layer": 8, "effects": {"speed_mul": 1.06, "fuel_eff_mul": 1.10}},
        {"id": "shared_lift_shortcut", "role": "shared", "cost": 185, "unlock_layer": 9, "effects": {"speed_mul": 1.08}},
    ],
}


class ConfigError(Exception):
    """Raised for any invalid config; main() turns it into exit code 2."""


# ---------------------------------------------------------------------------
# Config validation
# ---------------------------------------------------------------------------

def _obj(raw: Any, where: str, required: Tuple[str, ...], optional: Tuple[str, ...] = ()) -> Dict[str, Any]:
    if not isinstance(raw, dict):
        raise ConfigError(f"{where} must be a JSON object")
    for key in required:
        if key not in raw:
            raise ConfigError(f"{where}: missing required key '{key}'")
    unknown = sorted(set(raw) - set(required) - set(optional))
    if unknown:
        raise ConfigError(f"{where}: unknown key(s) {', '.join(unknown)}")
    return raw


def _num(value: Any, where: str, lo: Optional[float] = None, hi: Optional[float] = None,
         lo_open: bool = False, integer: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{where} must be a number, got {value!r}")
    if integer and not isinstance(value, int):
        raise ConfigError(f"{where} must be an integer, got {value!r}")
    if lo is not None and (value <= lo if lo_open else value < lo):
        raise ConfigError(f"{where} must be {'>' if lo_open else '>='} {lo}, got {value!r}")
    if hi is not None and value > hi:
        raise ConfigError(f"{where} must be <= {hi}, got {value!r}")
    if isinstance(value, float) and not math.isfinite(value):
        raise ConfigError(f"{where} must be finite")
    return value


def _ident(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{where} must be a non-empty string")
    return value


def validate_config(raw: Any) -> Dict[str, Any]:
    """Return a normalised copy of the config. Raises ConfigError on any problem."""
    top = _obj(raw, "config", ("layers", "roles", "tiers", "session"),
               ("meta", "reference_speed_mps", "carry"))
    ref_speed = float(_num(top.get("reference_speed_mps", DEFAULT_CONFIG["reference_speed_mps"]),
                           "reference_speed_mps", lo=0, lo_open=True))
    carry_raw = _obj(top.get("carry", {}), "carry", (), ("slow_factor", "max_slowdown"))
    carry = {
        "slow_factor": float(_num(carry_raw.get("slow_factor", DEFAULT_CONFIG["carry"]["slow_factor"]),
                                  "carry.slow_factor", lo=0, hi=1)),
        "max_slowdown": float(_num(carry_raw.get("max_slowdown", DEFAULT_CONFIG["carry"]["max_slowdown"]),
                                   "carry.max_slowdown", lo=0, hi=0.95)),
    }

    s = _obj(top["session"], "session",
             ("minutes_per_session", "max_sessions", "lamp_fuel_capacity", "refuel_cost_ore"),
             ("refuel_minutes",))
    session = {
        "minutes_per_session": float(_num(s["minutes_per_session"], "session.minutes_per_session", lo=0, lo_open=True)),
        "max_sessions": int(_num(s["max_sessions"], "session.max_sessions", lo=1, integer=True)),
        "lamp_fuel_capacity": float(_num(s["lamp_fuel_capacity"], "session.lamp_fuel_capacity", lo=0, lo_open=True)),
        "refuel_cost_ore": float(_num(s["refuel_cost_ore"], "session.refuel_cost_ore", lo=0)),
        "refuel_minutes": float(_num(s.get("refuel_minutes", 1.0), "session.refuel_minutes", lo=0)),
    }

    layers_raw = top["layers"]
    if not isinstance(layers_raw, list) or len(layers_raw) != MAX_LAYER:
        raise ConfigError(f"layers must be a list of exactly {MAX_LAYER} entries (depth 1..{MAX_LAYER})")
    layers = []
    for i, item in enumerate(layers_raw):
        where = f"layers[{i}]"
        d = _obj(item, where, ("depth", "vein_yield_mean", "vein_yield_spread",
                               "trip_minutes", "fuel_burn_per_min", "ore_quota"))
        depth = int(_num(d["depth"], f"{where}.depth", lo=1, hi=MAX_LAYER, integer=True))
        if depth != i + 1:
            raise ConfigError(f"{where}.depth must be {i + 1} (layers must be listed as 1..{MAX_LAYER})")
        layers.append({
            "depth": depth,
            "vein_yield_mean": float(_num(d["vein_yield_mean"], f"{where}.vein_yield_mean", lo=0)),
            "vein_yield_spread": float(_num(d["vein_yield_spread"], f"{where}.vein_yield_spread", lo=0)),
            "trip_minutes": float(_num(d["trip_minutes"], f"{where}.trip_minutes", lo=0, lo_open=True)),
            "fuel_burn_per_min": float(_num(d["fuel_burn_per_min"], f"{where}.fuel_burn_per_min", lo=0)),
            "ore_quota": float(_num(d["ore_quota"], f"{where}.ore_quota", lo=0, lo_open=True)),
        })

    roles_raw = top["roles"]
    if not isinstance(roles_raw, list) or not (MIN_ROLES <= len(roles_raw) <= MAX_ROLES):
        raise ConfigError(f"roles must be a list of {MIN_ROLES} to {MAX_ROLES} entries")
    roles: List[Dict[str, Any]] = []
    role_ids = set()
    for i, item in enumerate(roles_raw):
        where = f"roles[{i}]"
        d = _obj(item, where, ("id", "capacity_base", "speed_base", "haul_rate"), ("count",))
        rid = _ident(d["id"], f"{where}.id")
        if rid in role_ids or rid == SHARED:
            raise ConfigError(f"{where}.id '{rid}' is duplicated or reserved")
        role_ids.add(rid)
        roles.append({
            "id": rid,
            "count": int(_num(d.get("count", 1), f"{where}.count", lo=1, integer=True)),
            "capacity_base": float(_num(d["capacity_base"], f"{where}.capacity_base", lo=0, lo_open=True)),
            "speed_base": float(_num(d["speed_base"], f"{where}.speed_base", lo=0, lo_open=True)),
            "haul_rate": float(_num(d["haul_rate"], f"{where}.haul_rate", lo=0, lo_open=True)),
        })
    crew = sum(r["count"] for r in roles)
    if not (1 <= crew <= MAX_CREW):
        raise ConfigError(f"crew size (sum of roles[].count) must be 1..{MAX_CREW}, got {crew}")

    tiers_raw = top["tiers"]
    if not isinstance(tiers_raw, list):
        raise ConfigError("tiers must be a list")
    tiers: List[Dict[str, Any]] = []
    tier_ids = set()
    for i, item in enumerate(tiers_raw):
        where = f"tiers[{i}]"
        d = _obj(item, where, ("id", "role", "cost", "unlock_layer"), ("effects",))
        tid = _ident(d["id"], f"{where}.id")
        if tid in tier_ids:
            raise ConfigError(f"{where}.id '{tid}' is duplicated")
        tier_ids.add(tid)
        if d["role"] != SHARED and d["role"] not in role_ids:
            raise ConfigError(f"{where}.role '{d['role']}' is not a known role id or 'shared'")
        eff = _obj(d.get("effects", {}), f"{where}.effects", (),
                   ("capacity_add", "speed_mul", "fuel_eff_mul"))
        tiers.append({
            "id": tid,
            "role": d["role"],
            "cost": float(_num(d["cost"], f"{where}.cost", lo=0)),
            "unlock_layer": int(_num(d["unlock_layer"], f"{where}.unlock_layer", lo=1, hi=MAX_LAYER, integer=True)),
            "capacity_add": float(_num(eff.get("capacity_add", 0), f"{where}.effects.capacity_add", lo=0)),
            "speed_mul": float(_num(eff.get("speed_mul", 1.0), f"{where}.effects.speed_mul", lo=0, lo_open=True)),
            "fuel_eff_mul": float(_num(eff.get("fuel_eff_mul", 1.0), f"{where}.effects.fuel_eff_mul", lo=0, lo_open=True)),
        })
    tiers.sort(key=lambda t: (t["unlock_layer"], t["id"]))

    return {
        "reference_speed_mps": ref_speed,
        "carry": carry,
        "session": session,
        "layers": layers,
        "roles": roles,
        "tiers": tiers,
        "crew_size": crew,
    }


# ---------------------------------------------------------------------------
# Simulation
# ---------------------------------------------------------------------------

def _effective_stats(cfg: Dict[str, Any], owned: set) -> List[Dict[str, float]]:
    """Per-role capacity, speed multiplier and lamp efficiency given owned tiers."""
    stats = []
    for role in cfg["roles"]:
        capacity = role["capacity_base"]
        speed_mul = 1.0
        fuel_eff = 1.0
        for tier in cfg["tiers"]:
            if tier["id"] in owned and tier["role"] in (role["id"], SHARED):
                capacity += tier["capacity_add"]
                speed_mul *= tier["speed_mul"]
                fuel_eff *= tier["fuel_eff_mul"]
        stats.append({"capacity": capacity, "speed_mul": speed_mul, "fuel_eff": fuel_eff})
    return stats


def simulate_run(cfg: Dict[str, Any], rng: random.Random) -> Dict[str, Any]:
    """Simulate one team descent. cfg must come from validate_config()."""
    layers = cfg["layers"]
    roles = cfg["roles"]
    tiers = cfg["tiers"]
    session = cfg["session"]
    carry = cfg["carry"]
    ref_speed = cfg["reference_speed_mps"]
    minutes_per_session = session["minutes_per_session"]
    fuel_cap = session["lamp_fuel_capacity"]
    refuel_cost = session["refuel_cost_ore"]
    refuel_minutes = session["refuel_minutes"]

    crew = [ri for ri, role in enumerate(roles) for _ in range(role["count"])]
    reserve = refuel_cost * len(crew)
    lamp = [fuel_cap] * len(crew)
    owned: set = set()
    stats = _effective_stats(cfg, owned)
    pool = 0.0
    layer = 1
    layer_earned = 0.0
    entered: Dict[int, Dict[str, Any]] = {1: {"session": 1, "start": 0.0, "end": None}}
    pending = list(tiers)
    affordable_at: Dict[str, int] = {}
    bought_at: Dict[str, int] = {}
    haul_by_role = [0.0] * len(roles)
    trips_by_role = [0] * len(roles)
    refuels = 0
    dark_events = 0
    finished = False
    finish_minute: Optional[float] = None
    sessions_used = 0

    for session_no in range(1, session["max_sessions"] + 1):
        sessions_used = session_no
        base = (session_no - 1) * minutes_per_session
        heap = [(0.0, a) for a in range(len(crew))]
        heapq.heapify(heap)
        while heap:
            t, a = heapq.heappop(heap)
            ri = crew[a]
            role = roles[ri]
            st = stats[ri]

            if lamp[a] <= 0.0:
                if t + refuel_minutes > minutes_per_session:
                    continue
                if pool < refuel_cost:
                    dark_events += 1
                    continue
                pool -= refuel_cost
                refuels += 1
                lamp[a] = fuel_cap
                heapq.heappush(heap, (t + refuel_minutes, a))
                continue

            seg = layers[layer - 1]
            mean = seg["vein_yield_mean"]
            sample = max(0.0, rng.gauss(mean, seg["vein_yield_spread"] * mean))
            capacity = st["capacity"]
            haul = min(capacity, sample * role["haul_rate"])
            load = haul / capacity
            slowdown = min(carry["max_slowdown"], load * carry["slow_factor"])
            speed = role["speed_base"] * st["speed_mul"] * (1.0 - slowdown)
            trip = max(MIN_TRIP_MINUTES, seg["trip_minutes"] * ref_speed / speed)
            if t + trip > minutes_per_session:
                continue  # this actor's session is over

            lamp[a] = max(0.0, lamp[a] - seg["fuel_burn_per_min"] * trip / st["fuel_eff"])
            t += trip
            pool += haul
            layer_earned += haul
            haul_by_role[ri] += haul
            trips_by_role[ri] += 1
            if pending:
                still = []
                for tier in pending:
                    if pool >= tier["cost"] + reserve:
                        affordable_at.setdefault(tier["id"], layer)
                    else:
                        still.append(tier)
                pending = still
            heapq.heappush(heap, (t, a))

            if layer_earned >= seg["ore_quota"]:
                now = base + t
                entered[layer]["end"] = now
                if layer == MAX_LAYER:
                    finished = True
                    finish_minute = now
                    break
                layer += 1
                layer_earned = 0.0
                entered[layer] = {"session": session_no, "start": now, "end": None}

        if finished:
            break

        # Shop between sessions: greedy in (unlock_layer, id) order, skip what is unaffordable.
        for tier in tiers:
            if tier["id"] in owned or tier["unlock_layer"] > layer:
                continue
            if pool >= tier["cost"] + reserve:
                affordable_at.setdefault(tier["id"], layer)
                pool -= tier["cost"]
                owned.add(tier["id"])
                bought_at[tier["id"]] = layer
                stats = _effective_stats(cfg, owned)

    end_minute = finish_minute if finished else sessions_used * minutes_per_session
    layer_rows = {}
    for depth, info in entered.items():
        end = info["end"] if info["end"] is not None else end_minute
        layer_rows[depth] = {
            "session": info["session"],
            "minutes": end - info["start"],
            "left": info["end"] is not None,
        }
    return {
        "layers": layer_rows,
        "finished": finished,
        "sessions": sessions_used,
        "haul_by_role": haul_by_role,
        "trips_by_role": trips_by_role,
        "affordable_at": affordable_at,
        "bought_at": bought_at,
        "refuels": refuels,
        "dark_events": dark_events,
    }


# ---------------------------------------------------------------------------
# Aggregation, flags, output
# ---------------------------------------------------------------------------

def _r(value: float, places: int = 4) -> float:
    return round(float(value), places)


def _med(values: List[float]) -> Optional[float]:
    return _r(statistics.median(values), 2) if values else None


def _flag(code: str, severity: str, subject: str, message: str) -> Dict[str, str]:
    return {"code": code, "severity": severity, "subject": subject, "message": message}


def _default_snowball_share(n_roles: int) -> float:
    return 0.40 if n_roles >= 4 else min(0.9, 1.6 / n_roles)


def _aggregate(cfg: Dict[str, Any], runs: List[Dict[str, Any]], th: Dict[str, float]) -> Dict[str, Any]:
    n = len(runs)

    layers_out = []
    for depth in range(1, MAX_LAYER + 1):
        rows = [r["layers"][depth] for r in runs if depth in r["layers"]]
        layers_out.append({
            "depth": depth,
            "reached": _r(len(rows) / n),
            "entered_runs": len(rows),
            "median_session": _med([x["session"] for x in rows]),
            "median_minutes": _med([x["minutes"] for x in rows]),
            "left_share": _r(sum(1 for x in rows if x["left"]) / len(rows)) if rows else None,
        })

    total_haul = sum(sum(r["haul_by_role"]) for r in runs)
    roles_out = []
    for i, role in enumerate(cfg["roles"]):
        haul = sum(r["haul_by_role"][i] for r in runs)
        trips = sum(r["trips_by_role"][i] for r in runs)
        roles_out.append({
            "id": role["id"],
            "count": role["count"],
            "trips_per_run": _r(trips / n),
            "mean_haul_per_trip": _r(haul / trips) if trips else 0.0,
            "ore_share": _r(haul / total_haul) if total_haul else 0.0,
        })

    tiers_out = []
    for tier in cfg["tiers"]:
        tid = tier["id"]
        unlock = tier["unlock_layer"]
        bought = [r["bought_at"][tid] for r in runs if tid in r["bought_at"]]
        aff = sum(1 for r in runs
                  if tid in r["affordable_at"] and r["affordable_at"][tid] <= unlock)
        reached_unlock = sum(1 for r in runs if unlock in r["layers"])
        tiers_out.append({
            "id": tid,
            "role": tier["role"],
            "cost": tier["cost"],
            "unlock_layer": unlock,
            "reached_unlock_rate": _r(reached_unlock / n),
            "bought_rate": _r(len(bought) / n),
            "affordable_by_unlock_rate": _r(aff / n),
            "median_buy_layer": _med(bought),
        })

    finished = [r for r in runs if r["finished"]]
    completion = {
        "reach_layer_10": _r(sum(1 for r in runs if MAX_LAYER in r["layers"]) / n),
        "finish_layer_10": _r(len(finished) / n),
        "median_sessions_to_finish": _med([r["sessions"] for r in finished]),
        "refuels_per_run": _r(sum(r["refuels"] for r in runs) / n),
        "dark_events_per_run": _r(sum(r["dark_events"] for r in runs) / n),
    }

    flags: List[Dict[str, str]] = []

    for row in tiers_out:
        reasons = []
        if row["bought_rate"] < th["dead_tier_rate"]:
            reasons.append(f"bought in {row['bought_rate'] * 100:.1f}% of runs")
        if row["affordable_by_unlock_rate"] < th["dead_tier_rate"]:
            reasons.append(f"affordable by unlock layer {row['unlock_layer']} in "
                           f"{row['affordable_by_unlock_rate'] * 100:.1f}% of runs")
        if reasons:
            flags.append(_flag(
                "DEAD_UPGRADE_TIER", "HIGH", row["id"],
                f"tier '{row['id']}' ({row['role']}, cost {row['cost']:g}, unlock layer "
                f"{row['unlock_layer']}; layer reached by {row['reached_unlock_rate'] * 100:.1f}% of runs): "
                f"{'; '.join(reasons)} (threshold {th['dead_tier_rate'] * 100:.1f}%)"))

    role_reasons: Dict[str, List[str]] = {}
    for row in roles_out:
        if row["ore_share"] > th["snowball_share"]:
            role_reasons.setdefault(row["id"], []).append(
                f"hauls {row['ore_share'] * 100:.1f}% of all ore "
                f"(threshold {th['snowball_share'] * 100:.1f}%)")
    best = max(roles_out, key=lambda r: (r["mean_haul_per_trip"], r["id"]))
    worst = min(roles_out, key=lambda r: (r["mean_haul_per_trip"], r["id"]))
    ratio = math.inf if worst["mean_haul_per_trip"] <= 0 else best["mean_haul_per_trip"] / worst["mean_haul_per_trip"]
    if ratio > th["snowball_ratio"]:
        ratio_txt = "inf" if math.isinf(ratio) else f"{ratio:.2f}"
        role_reasons.setdefault(best["id"], []).append(
            f"best/worst mean haul per trip {ratio_txt} ({best['id']} vs {worst['id']}, "
            f"threshold {th['snowball_ratio']:.2f})")
    for row in roles_out:
        if row["id"] in role_reasons:
            flags.append(_flag("SNOWBALL_ROLE", "MEDIUM", row["id"], "; ".join(role_reasons[row["id"]])))

    if completion["reach_layer_10"] < th["min_completion"]:
        flags.append(_flag(
            "STALLED_PROGRESSION", "HIGH", "layer_10",
            f"only {completion['reach_layer_10'] * 100:.1f}% of runs reach layer 10 "
            f"(minimum {th['min_completion'] * 100:.1f}%)"))
    for prev, cur in zip(layers_out, layers_out[1:]):
        if prev["entered_runs"] < MIN_STALL_SAMPLE or cur["entered_runs"] < MIN_STALL_SAMPLE:
            continue
        if not prev["median_minutes"] or prev["median_minutes"] <= 0:
            continue
        growth = cur["median_minutes"] / prev["median_minutes"]
        if growth > th["stall_factor"]:
            flags.append(_flag(
                "STALLED_PROGRESSION", "MEDIUM", f"layer_{cur['depth']}",
                f"median minutes on layer {cur['depth']} ({cur['median_minutes']:.1f}) is "
                f"{growth:.2f}x layer {prev['depth']} ({prev['median_minutes']:.1f}); "
                f"limit {th['stall_factor']:.2f}x"))

    return {
        "layers": layers_out,
        "roles": roles_out,
        "tiers": tiers_out,
        "completion": completion,
        "flags": flags,
    }


def evaluate(raw: Any, seed: int, runs: int, *, config_source: str,
             dead_tier_rate: float = DEFAULT_DEAD_TIER_RATE,
             snowball_share: Optional[float] = None,
             snowball_ratio: float = DEFAULT_SNOWBALL_RATIO,
             min_completion: float = DEFAULT_MIN_COMPLETION,
             stall_factor: float = DEFAULT_STALL_FACTOR) -> Dict[str, Any]:
    """Validate raw config, run `runs` seeded simulations and return the full result dict."""
    cfg = validate_config(raw)
    th = {
        "dead_tier_rate": dead_tier_rate,
        "snowball_share": snowball_share if snowball_share is not None
        else _default_snowball_share(len(cfg["roles"])),
        "snowball_ratio": snowball_ratio,
        "min_completion": min_completion,
        "stall_factor": stall_factor,
    }
    run_data = [simulate_run(cfg, random.Random(seed * 1000003 + i)) for i in range(runs)]
    agg = _aggregate(cfg, run_data, th)
    config_sha = hashlib.sha256(json.dumps(raw, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    body = {
        "meta": {
            "tool": "godot_economy_sim",
            "seed": seed,
            "runs": runs,
            "config_source": config_source,
            "config_sha256": config_sha,
            "thresholds": {k: _r(v) for k, v in th.items()},
            "crew_size": cfg["crew_size"],
        },
        "layers": agg["layers"],
        "roles": agg["roles"],
        "tiers": agg["tiers"],
        "completion": agg["completion"],
        "flags": agg["flags"],
    }
    digest = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    body["meta"]["digest"] = digest
    return body


def _pct(value: Optional[float]) -> str:
    return "-" if value is None else f"{value * 100:6.1f}%"


def _num_str(value: Optional[float], width: int, places: int = 1) -> str:
    return "-".rjust(width) if value is None else f"{value:{width}.{places}f}"


def render_text(res: Dict[str, Any]) -> str:
    meta = res["meta"]
    th = meta["thresholds"]
    out = [
        f"Example Co-op Mining Game economy sim | seed {meta['seed']} | runs {meta['runs']} | "
        f"crew {meta['crew_size']} | config: {meta['config_source']}",
        f"digest sha256:{meta['digest'][:16]} (full digest: --json meta.digest)",
        f"thresholds: dead-tier-rate {th['dead_tier_rate']:g}, snowball-share {th['snowball_share']:g}, "
        f"snowball-ratio {th['snowball_ratio']:g}, min-completion {th['min_completion']:g}, "
        f"stall-factor {th['stall_factor']:g}",
        "",
        "LAYERS (median over the runs that entered the layer)",
        f"{'layer':>5} {'reached':>8} {'med sess':>9} {'med min':>8} {'left':>8}",
    ]
    for row in res["layers"]:
        out.append(f"{row['depth']:>5} {_pct(row['reached']):>8} {_num_str(row['median_session'], 9)} "
                   f"{_num_str(row['median_minutes'], 8)} {_pct(row['left_share']):>8}")
    comp = res["completion"]
    out += [
        f"completion: {_pct(comp['reach_layer_10']).strip()} reach layer 10, "
        f"{_pct(comp['finish_layer_10']).strip()} finish it, median sessions to finish "
        f"{_num_str(comp['median_sessions_to_finish'], 0, 0).strip()}; refuels/run "
        f"{comp['refuels_per_run']:.2f}, dark lamps/run {comp['dark_events_per_run']:.2f}",
        "",
        "ROLES (over all runs)",
        f"{'role':<12} {'count':>5} {'trips/run':>10} {'haul/trip':>10} {'ore share':>10}",
    ]
    for row in res["roles"]:
        out.append(f"{row['id']:<12} {row['count']:>5} {row['trips_per_run']:>10.1f} "
                   f"{row['mean_haul_per_trip']:>10.2f} {_pct(row['ore_share']):>10}")
    out += [
        "",
        "UPGRADE TIERS",
        f"{'tier':<22} {'role':<11} {'cost':>5} {'unlock':>6} {'reached':>8} {'bought':>8} "
        f"{'afford<=unlock':>14} {'med buy L':>9}",
    ]
    for row in res["tiers"]:
        out.append(f"{row['id']:<22} {row['role']:<11} {row['cost']:>5g} {row['unlock_layer']:>6} "
                   f"{_pct(row['reached_unlock_rate']):>8} {_pct(row['bought_rate']):>8} "
                   f"{_pct(row['affordable_by_unlock_rate']):>14} {_num_str(row['median_buy_layer'], 9)}")
    out += ["", "FLAGS"]
    if not res["flags"]:
        out.append("  none")
    for flag in res["flags"]:
        out.append(f"  [{flag['severity']}] {flag['code']} ({flag['subject']}): {flag['message']}")
    high = sum(1 for f in res["flags"] if f["severity"] == "HIGH")
    medium = sum(1 for f in res["flags"] if f["severity"] == "MEDIUM")
    out.append(f"Summary: {len(res['flags'])} flag(s) ({high} high, {medium} medium).")
    return "\n".join(out)


def load_config(path: Optional[str]) -> Tuple[Any, str]:
    if path is None:
        return copy.deepcopy(DEFAULT_CONFIG), "built-in defaults"
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        if isinstance(exc, UnicodeDecodeError):
            reason = f"not UTF-8 text ({exc.reason})"
        else:
            reason = exc.strerror or str(exc)
        raise ConfigError(f"cannot read config '{path}': {reason}") from exc
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"config '{path}' is not valid JSON: {exc}") from exc
    return raw, str(path)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Seeded Monte Carlo economy and role-balance sim for Example Co-op Mining Game.")
    parser.add_argument("--config", metavar="PATH", help="economy JSON (default: built-in defaults)")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="base seed (default %(default)s)")
    parser.add_argument("--runs", type=int, default=DEFAULT_RUNS, help="number of simulated runs (default %(default)s)")
    parser.add_argument("--dead-tier-rate", type=float, default=DEFAULT_DEAD_TIER_RATE)
    parser.add_argument("--snowball-share", type=float, default=None,
                        help="default 0.40 with 4+ roles, else min(0.9, 1.6 / roles)")
    parser.add_argument("--snowball-ratio", type=float, default=DEFAULT_SNOWBALL_RATIO)
    parser.add_argument("--min-completion", type=float, default=DEFAULT_MIN_COMPLETION)
    parser.add_argument("--stall-factor", type=float, default=DEFAULT_STALL_FACTOR)
    parser.add_argument("--json", action="store_true", help="print the full structured result")
    parser.add_argument("--strict", action="store_true", help="exit 1 when any HIGH or MEDIUM flag exists")
    args = parser.parse_args(argv)

    if args.seed < 0:
        parser.error("--seed must be >= 0")
    if args.runs < 1:
        parser.error("--runs must be >= 1")
    if not 0.0 <= args.dead_tier_rate <= 1.0:
        parser.error("--dead-tier-rate must be in [0, 1]")
    if args.snowball_share is not None and not 0.0 < args.snowball_share <= 1.0:
        parser.error("--snowball-share must be in (0, 1]")
    if args.snowball_ratio < 1.0:
        parser.error("--snowball-ratio must be >= 1")
    if not 0.0 <= args.min_completion <= 1.0:
        parser.error("--min-completion must be in [0, 1]")
    if args.stall_factor <= 1.0:
        parser.error("--stall-factor must be > 1")

    try:
        raw, source = load_config(args.config)
        res = evaluate(raw, args.seed, args.runs, config_source=source,
                       dead_tier_rate=args.dead_tier_rate, snowball_share=args.snowball_share,
                       snowball_ratio=args.snowball_ratio, min_completion=args.min_completion,
                       stall_factor=args.stall_factor)
    except ConfigError as exc:
        print(f"godot_economy_sim: config error: {exc}", file=sys.stderr)
        return EXIT_CONFIG

    if args.json:
        print(json.dumps(res, indent=2, sort_keys=True))
    else:
        print(render_text(res))

    if args.strict and res["flags"]:
        return EXIT_STRICT_FLAGS
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
