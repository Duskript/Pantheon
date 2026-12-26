#!/usr/bin/env python3
"""Deterministic SFX generator for HyperFrames promos (stdlib only).

Writes mono 16-bit / 48 kHz WAVs into the given output dir:
  bed.wav      <seconds>  low warm pad (55 / 82.4 / 110 / 164.8 Hz, slow LFO + air)
  hit.wav       0.6 s     soft sub thud for headline landings
  whoosh.wav    0.65 s    filtered-noise sweep for scene cuts
  countup.wav   0.9 s     accelerating ticks for a counter roll
  riser.wav     1.3 s     rising tone into the end card
  ding.wav      1.3 s     small bell for the logo / tagline landing

Usage:  python3 sfx_bed_generator.py <out_dir> [bed_seconds]

Each file is normalised to its own target peak (pad 0.20, hits 0.85, whoosh 0.42, ticks 0.45,
riser 0.5, bell 0.5) so the mix on the composition root can use plain data-volume values.
"""

from __future__ import annotations

import math
import random
import struct
import sys
import wave
from pathlib import Path

SR = 48000


def write(out: Path, name: str, samples: list[float], target: float = 0.9) -> None:
    peak = max(1e-9, max(abs(s) for s in samples))
    scale = target / peak
    data = b"".join(struct.pack("<h", int(max(-1.0, min(1.0, s * scale)) * 32767)) for s in samples)
    out.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out / name), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(data)


def bed(seconds: float) -> list[float]:
    rng = random.Random(7)
    n = int(seconds * SR)
    out = []
    lp = 0.0
    for i in range(n):
        t = i / SR
        slow = 0.5 - 0.5 * math.cos(2 * math.pi * t / seconds)
        lfo = 0.85 + 0.15 * math.sin(2 * math.pi * 0.08 * t)
        s = (
            0.55 * math.sin(2 * math.pi * 55.0 * t)
            + 0.30 * math.sin(2 * math.pi * 82.4 * t + 0.4 * math.sin(2 * math.pi * 0.05 * t))
            + 0.20 * math.sin(2 * math.pi * 110.0 * t)
            + 0.08 * math.sin(2 * math.pi * 164.8 * t)
        ) * lfo
        lp = lp * 0.995 + (rng.random() * 2 - 1) * 0.005
        out.append((s * 0.16 + lp * 3.0 * 0.05) * (0.35 + 0.55 * slow))
    return out


def hit(seconds: float = 0.6) -> list[float]:
    rng = random.Random(11)
    out = []
    for i in range(int(seconds * SR)):
        t = i / SR
        env = math.exp(-t / 0.16)
        body = (
            0.7 * math.sin(2 * math.pi * 70.0 * t)
            + 0.35 * math.sin(2 * math.pi * 118.0 * t)
            + 0.15 * rng.uniform(-1, 1) * math.exp(-t / 0.012)
        )
        out.append(body * env)
    return out


def whoosh(seconds: float = 0.65) -> list[float]:
    rng = random.Random(23)
    out = []
    lp = 0.0
    n = int(seconds * SR)
    for i in range(n):
        u = i / n
        cut = 0.02 + 0.5 * math.sin(math.pi * u) ** 1.5
        lp = lp + cut * (rng.uniform(-1, 1) - lp)
        out.append(lp * math.sin(math.pi * u) ** 2)
    return out


def countup(seconds: float = 0.9, ticks: int = 14) -> list[float]:
    n = int(seconds * SR)
    out = [0.0] * n
    rng = random.Random(31)
    for k in range(ticks):
        start = int(((k / ticks) ** 0.72 * seconds * 0.94) * SR)
        for j in range(int(0.03 * SR)):
            if start + j >= n:
                break
            t = j / SR
            env = math.exp(-t / 0.006)
            tone = 0.6 * math.sin(2 * math.pi * (1500 + 9 * k) * t) + 0.25 * rng.uniform(-1, 1)
            out[start + j] += tone * env * 0.6
    return out


def riser(seconds: float = 1.3) -> list[float]:
    rng = random.Random(41)
    out = []
    phase = 0.0
    lp = 0.0
    n = int(seconds * SR)
    for i in range(n):
        u = i / n
        f = 110.0 * (1.0 + 7.2 * u ** 1.6)
        phase += 2 * math.pi * f / SR
        lp = lp + (0.02 + 0.25 * u) * (rng.uniform(-1, 1) - lp)
        tone = 0.5 * math.sin(phase) + 0.1 * math.sin(2 * phase)
        out.append((tone + lp * 0.9) * (u ** 2.2))
    return out


def ding(seconds: float = 1.3) -> list[float]:
    partials = [(880.0, 1.0, 0.42), (1320.0, 0.5, 0.30), (1760.0, 0.28, 0.22), (2640.0, 0.12, 0.15)]
    out = []
    for i in range(int(seconds * SR)):
        t = i / SR
        s = 0.0
        for f, a, d in partials:
            s += a * math.sin(2 * math.pi * f * t) * math.exp(-t / d)
        out.append(s)
    return out


def main() -> int:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "assets/sfx").expanduser().resolve()
    seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 30.0
    targets = {
        "bed.wav": (bed(seconds), 0.20),
        "hit.wav": (hit(), 0.85),
        "whoosh.wav": (whoosh(), 0.42),
        "countup.wav": (countup(), 0.45),
        "riser.wav": (riser(), 0.5),
        "ding.wav": (ding(), 0.5),
    }
    for name, (samples, target) in targets.items():
        write(out, name, samples, target)
        print(f"wrote {out / name}: {len(samples) / SR:.2f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
