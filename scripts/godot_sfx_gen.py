#!/usr/bin/env python3
"""
godot_sfx_gen.py - Zero-dependency procedural WAV SFX bank generator for Godot 4 games.

Generates crisp, short one-shot .wav sound effects tailored for 3D exploration & mining games
so footsteps and impacts never suffer from long looping clip bugs:
- step_01.wav .. step_06.wav (6-step rock/gravel footstep bank, ~0.11s each)
- pick_hit_01.wav .. pick_hit_03.wav (metallic pick on rock + grit burst)
- vein_break.wav (deep resonant rock crack + crystal shimmer)
- roof_creak.wav (low timber/stone tension groan)
- lamp_sputter.wav (soft oil-wick sputter cue for <20% fuel)
- lift_bell.wav (warm brass bell chime)
- ui_click.wav (subtle tactile click)

Usage:
    python3 godot_sfx_gen.py <output_dir>
"""

import argparse
import math
import random
import struct
import wave
from pathlib import Path
from typing import Callable, List

SAMPLE_RATE = 22050


def write_wav(path: Path, samples: List[float]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        frames = bytearray()
        for s in samples:
            clamped = max(-1.0, min(1.0, s))
            frames += struct.pack("<h", int(clamped * 32767.0))
        wf.writeframes(bytes(frames))


def synth(duration: float, fn: Callable[[float, float], float]) -> List[float]:
    n = int(duration * SAMPLE_RATE)
    return [fn(i / SAMPLE_RATE, i / max(1, n - 1)) for i in range(n)]


def gen_footstep(seed: int) -> List[float]:
    rng = random.Random(seed)
    thump_f = rng.uniform(75.0, 105.0)
    grit_amp = rng.uniform(0.32, 0.48)
    lp = 0.0

    def sample(t: float, p: float) -> float:
        nonlocal lp
        noise = rng.uniform(-1.0, 1.0)
        lp = lp * 0.72 + noise * 0.28
        env_thump = math.exp(-p * 11.0)
        env_grit = math.exp(-p * 7.5) * (1.0 - math.exp(-p * 45.0))
        return 0.55 * math.sin(2.0 * math.pi * thump_f * t) * env_thump + grit_amp * lp * env_grit

    return synth(0.11, sample)


def gen_pick_hit(seed: int) -> List[float]:
    rng = random.Random(seed)
    ping_f = rng.uniform(1180.0, 1420.0)
    ring_f = ping_f * 1.48

    def sample(t: float, p: float) -> float:
        clink = (math.sin(2 * math.pi * ping_f * t) + 0.5 * math.sin(2 * math.pi * ring_f * t)) * math.exp(-p * 14.0)
        thud = math.sin(2 * math.pi * (150.0 * (1.0 - 0.55 * p)) * t) * math.exp(-p * 10.0)
        grit = rng.uniform(-1.0, 1.0) * math.exp(-p * 8.5) * 0.28
        return 0.42 * clink + 0.42 * thud + grit

    return synth(0.16, sample)


def gen_vein_break() -> List[float]:
    rng = random.Random(909)
    lp = 0.0

    def sample(t: float, p: float) -> float:
        nonlocal lp
        lp = lp * 0.78 + rng.uniform(-1.0, 1.0) * 0.22
        crack = lp * math.exp(-p * 5.0) * 0.65
        sub = math.sin(2 * math.pi * (110.0 - 65.0 * p) * t) * math.exp(-p * 6.5) * 0.55
        shimmer = (math.sin(2 * math.pi * 880.0 * t) + 0.6 * math.sin(2 * math.pi * 1320.0 * t)) * math.exp(-p * 4.2) * 0.22
        return crack + sub + shimmer

    return synth(0.42, sample)


def gen_roof_creak() -> List[float]:
    rng = random.Random(404)

    def sample(t: float, p: float) -> float:
        env = math.sin(math.pi * p) ** 1.3
        groan_f = 62.0 + 18.0 * math.sin(2 * math.pi * 2.4 * t)
        groan = math.sin(2 * math.pi * groan_f * t) * 0.45 + math.sin(2 * math.pi * groan_f * 2.03 * t) * 0.22
        grit = (rng.uniform(-1.0, 1.0) * 0.14) if p > 0.45 else 0.0
        return (groan + grit) * env

    return synth(0.95, sample)


def gen_lamp_sputter() -> List[float]:
    rng = random.Random(707)

    def sample(t: float, p: float) -> float:
        burst = math.exp(-((p - 0.25) ** 2) / 0.012) + 0.7 * math.exp(-((p - 0.68) ** 2) / 0.015)
        return rng.uniform(-1.0, 1.0) * burst * 0.25

    return synth(0.24, sample)


def gen_lift_bell() -> List[float]:
    def sample(t: float, p: float) -> float:
        f = 587.33  # D5 warm brass bell
        env = math.exp(-p * 3.8)
        return (0.55 * math.sin(2 * math.pi * f * t) + 0.28 * math.sin(2 * math.pi * f * 2.0 * t) + 0.12 * math.sin(2 * math.pi * f * 3.01 * t)) * env

    return synth(0.75, sample)


def gen_ui_click() -> List[float]:
    def sample(t: float, p: float) -> float:
        return math.sin(2 * math.pi * 920.0 * t) * math.exp(-p * 18.0) * 0.35

    return synth(0.035, sample)


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate procedural one-shot WAV SFX bank for Godot 4.")
    parser.add_argument("output_dir", help="Directory to write generated .wav files")
    args = parser.parse_args()

    out = Path(args.output_dir)
    for i in range(1, 7):
        write_wav(out / f"step_{i:02d}.wav", gen_footstep(100 + i))
    for i in range(1, 4):
        write_wav(out / f"pick_hit_{i:02d}.wav", gen_pick_hit(200 + i))
    write_wav(out / "vein_break.wav", gen_vein_break())
    write_wav(out / "roof_creak.wav", gen_roof_creak())
    write_wav(out / "lamp_sputter.wav", gen_lamp_sputter())
    write_wav(out / "lift_bell.wav", gen_lift_bell())
    write_wav(out / "ui_click.wav", gen_ui_click())

    print(f"[OK] Generated 14 one-shot WAV SFX files in {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
