#!/usr/bin/env python3
"""Synthesise the sound of tyres rolling on asphalt (WAV, 44.1 kHz mono, a
loop that closes on itself): a low rumble, the broad roar of the tread and a
hiss on top. The game plays it under every moving vehicle, louder and higher
with speed (car.gd).

    tools/.venv/bin/python tools/assets/gen_tyres.py --out godot/assets/audio

The loop is made in the frequency domain - a spectrum of the wanted shape
with random phases - so its end runs into its start with no click.
"""
import argparse
import wave
from pathlib import Path

import numpy as np

SR = 44100
SECONDS = 4.0


def bump(f, centre, width):
    """A band round `centre` (Hz), `width` octaves wide."""
    return np.exp(-0.5 * (np.log2(np.maximum(f, 1.0) / centre) / width) ** 2)


def roll(seed=7):
    n = int(SECONDS * SR)
    f = np.fft.rfftfreq(n, 1 / SR)
    shape = 1.0 * bump(f, 95, 0.55) + 0.55 * bump(f, 520, 1.1) + 0.16 * bump(f, 2600, 1.0)
    shape[f < 30] = 0
    rng = np.random.default_rng(seed)
    x = np.fft.irfft(shape * np.exp(2j * np.pi * rng.random(len(f))), n)
    # the tread's slow unevenness: the level swells and falls a little, in whole cycles of the loop
    t = np.arange(n) / n
    x *= 1.0 + 0.12 * np.sin(2 * np.pi * 3 * t + 1.0) + 0.07 * np.sin(2 * np.pi * 7 * t)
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
    write(out / "tyre_roll.wav", roll())


if __name__ == "__main__":
    main()
