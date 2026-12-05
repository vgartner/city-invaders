#!/usr/bin/env python3
"""Synthesise vehicle crashes (WAV, 44.1 kHz mono), three variants: the thump
of the bodies meeting (a low tone falling fast), sheet metal crumpling (a
burst of noise that rattles as it dies), a few ringing panels and, in one
variant, glass. The game plays one where a driven vehicle hits another
vehicle or a wall, louder the harder the hit (car.gd, `crashed`).

    tools/.venv/bin/python tools/assets/gen_crash.py --out godot/assets/audio
"""
import argparse
import wave
from pathlib import Path

import numpy as np

SR = 44100


def band(x, lo, hi):
    spec = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / SR)
    spec[(f < lo) | (f > hi)] = 0
    return np.fft.irfft(spec, len(x))


def crash(seed, glass):
    rng = np.random.default_rng(seed)
    n = int(1.1 * SR)
    t = np.arange(n) / SR
    # the thump: 125 Hz falling to 44 Hz
    freq = 44 + 81 * np.exp(-t * 14)
    thump = np.sin(2 * np.pi * np.cumsum(freq) / SR) * np.exp(-t * 9)
    # metal crumpling: band-limited noise, its level rattling
    rattle = 0.55 + 0.45 * np.abs(np.sin(2 * np.pi * rng.uniform(22, 38) * t + rng.uniform(0, 6)))
    crunch = band(rng.standard_normal(n), 250, 5200) * np.exp(-t * rng.uniform(6.5, 9.0)) * rattle
    crunch /= np.abs(crunch).max()
    # panels ringing
    ring = np.zeros(n)
    for _ in range(5):
        f0 = rng.uniform(380, 2300)
        ring += np.sin(2 * np.pi * f0 * t + rng.uniform(0, 6)) * np.exp(-t * rng.uniform(9, 22)) * rng.uniform(0.3, 1.0)
    ring /= np.abs(ring).max()
    x = 1.0 * thump + 0.75 * crunch + 0.22 * ring
    if glass:
        for _ in range(26):
            at = int(rng.uniform(0.03, 0.55) * SR)
            length = int(rng.uniform(0.02, 0.09) * SR)
            k = np.arange(length) / SR
            x[at:at + length] += np.sin(2 * np.pi * rng.uniform(3200, 9000) * k) * np.exp(-k * 70) * rng.uniform(0.04, 0.16)
    x[:int(0.002 * SR)] *= np.linspace(0, 1, int(0.002 * SR))
    return np.tanh(x * 1.6)


def write(path, x):
    x = x / max(np.abs(x).max(), 1e-6) * 0.9
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((x * 32767).astype(np.int16).tobytes())
    print(path)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default="godot/assets/audio")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for i, glass in enumerate([False, True, False]):
        write(out / ("crash_%03d.wav" % i), crash(31 + i, glass))


if __name__ == "__main__":
    main()
