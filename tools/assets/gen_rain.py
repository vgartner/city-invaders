#!/usr/bin/env python3
"""Synthesise the sound of rain on a street (WAV, 44.1 kHz mono, a loop that
closes on itself): the steady hiss of the fall, a lower wash from roofs and
gutters, and single drops ticking near the listener. The game plays it while
it rains, louder the harder it does (main.gd).

    tools/.venv/bin/python tools/assets/gen_rain.py --out godot/assets/audio

The hiss is made in the frequency domain (a spectrum of the wanted shape
with random phases), so the loop has no seam; the drops wrap round its end.
"""
import argparse
import wave
from pathlib import Path

import numpy as np

SR = 44100
SECONDS = 6.0


def bump(f, centre, width):
    """A band round `centre` (Hz), `width` octaves wide."""
    return np.exp(-0.5 * (np.log2(np.maximum(f, 1.0) / centre) / width) ** 2)


def rain(seed=11):
    n = int(SECONDS * SR)
    f = np.fft.rfftfreq(n, 1 / SR)
    shape = 1.0 * bump(f, 4200, 1.3) + 0.5 * bump(f, 900, 1.0) + 0.25 * bump(f, 220, 0.8)
    shape[f < 60] = 0
    rng = np.random.default_rng(seed)
    x = np.fft.irfft(shape * np.exp(2j * np.pi * rng.random(len(f))), n)
    x /= np.abs(x).max()
    t = np.arange(n) / n
    x *= 1.0 + 0.1 * np.sin(2 * np.pi * 2 * t) + 0.06 * np.sin(2 * np.pi * 5 * t + 2.0)
    # drops near by: short decaying ticks, each at its own pitch
    for _ in range(int(SECONDS * 55)):
        at = rng.integers(n)
        length = int(SR * rng.uniform(0.004, 0.014))
        k = np.arange(length)
        tick = np.sin(2 * np.pi * rng.uniform(1500, 6500) * k / SR) * np.exp(-k / (length * 0.25))
        x[(at + k) % n] += tick * rng.uniform(0.05, 0.3)
    return x


def write(path, x):
    x = x / max(np.abs(x).max(), 1e-6) * 0.85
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
    write(out / "amb_rain.wav", rain())


if __name__ == "__main__":
    main()
