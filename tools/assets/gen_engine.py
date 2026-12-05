#!/usr/bin/env python3
"""Synthesise the vehicles' engine sound: loops of a running engine at a few
speeds (rpm), each with the throttle open ("on") and shut ("off"). The game
crossfades between the two loops next to the engine's speed and between on
and off with the driver's foot (engine_sound.gd), so the note climbs through
a gear without the chipmunk sound of one loop pitched over three octaves.

    tools/.venv/bin/python tools/assets/gen_engine.py --out godot/assets/audio/engine

The engine is modelled, not recorded. Every cylinder fires once in two turns
of the crankshaft; each firing is a pulse of pressure - not all alike: every
cylinder has its own strength and fires a little early or late, and no two
firings are the same. The pulses go two ways:

    exhaust   smoothed to the width a firing has at that speed, through the
              pipe (an echo that comes back, duller each time) and the
              silencer's resonances, driven into a soft limit the harder the
              engine works - the growl; and a rasp of noise on each pulse
    intake    the same pulses, wider, through the airbox's resonances: the
              hollow roar that comes with an open throttle

and on top the valve gear ticks twice a firing. A loop is a whole number of
engine cycles and is filtered round and round until it repeats, so its end
runs into its start with no click.

    engine_<kind>_<rpm>_on.wav / _off.wav     44.1 kHz mono, 16 bit
"""
import argparse
import wave
from pathlib import Path

import numpy as np
from scipy.signal import lfilter

SR = 44100
SECONDS = 1.6

# kind -> the engine. `cyl`: cylinders; `gain`, `skew`: each cylinder's strength
# and how early or late it fires (parts of the gap between two firings);
# `width`: an exhaust pulse's width, parts of that gap (throttle shut, open);
# `drive`: how hard the exhaust is pushed into the limit (shut, open);
# `lowpass`: where the exhaust's top ends, Hz (shut, open); `pipe`: the
# exhaust pipe's echo (Hz, how much comes back); `ex`, `intake`: resonances
# (Hz, sharpness, dB); `rasp`, `tick`: (Hz, level); `rpm`: the loops made.
ENGINES = {
    "car": dict(cyl=4, gain=[1.0, 0.88, 1.07, 0.93], skew=[0.0, 0.014, -0.009, 0.007],
                width=(0.21, 0.11), drive=(0.5, 2.1), lowpass=(340, 1550), pipe=(33, 0.24),
                ex=[(112, 1.6, 3), (248, 2.0, 4), (530, 2.3, 5), (1120, 2.0, 3)],
                intake=[(220, 2.0, 4), (440, 2.5, 7), (800, 2.5, 6), (1380, 2.2, 4)],
                rasp=(2150, 0.5), tick=(2750, 0.07), rpm=[850, 1700, 3000, 4600, 6200]),
    "heavy": dict(cyl=6, gain=[1.0, 0.8, 0.95, 0.84, 1.05, 0.78], skew=[0.0, 0.03, 0.005, 0.035, -0.005, 0.027],
                  width=(0.26, 0.15), drive=(0.8, 2.6), lowpass=(240, 950), pipe=(24, 0.3),
                  ex=[(78, 1.5, 4), (165, 2.0, 5), (360, 2.2, 5), (800, 1.8, 3)],
                  intake=[(150, 2.0, 4), (310, 2.4, 6), (620, 2.4, 5), (1050, 2.0, 3)],
                  rasp=(1500, 0.45), tick=(2300, 0.2), rpm=[600, 1000, 1500, 2100, 2700]),
    "moto": dict(cyl=1, gain=[1.0], skew=[0.0],
                 width=(0.11, 0.06), drive=(0.9, 3.2), lowpass=(520, 2600), pipe=(52, 0.3),
                 ex=[(170, 1.6, 3), (390, 2.2, 5), (760, 2.5, 6), (1500, 2.4, 4)],
                 intake=[(300, 2.2, 4), (600, 2.8, 7), (1100, 3.0, 7), (1900, 2.4, 4)],
                 rasp=(2900, 0.9), tick=(3300, 0.06), rpm=[1300, 2600, 4200, 6000, 8000]),
}


def peaking(f0, q, db):
    """A resonance: `db` more round `f0`."""
    a = 10 ** (db / 40)
    w = 2 * np.pi * f0 / SR
    al = np.sin(w) / (2 * q)
    b = np.array([1 + al * a, -2 * np.cos(w), 1 - al * a])
    d = np.array([1 + al / a, -2 * np.cos(w), 1 - al / a])
    return b / d[0], d / d[0]


def bandpass(f0, q):
    w = 2 * np.pi * f0 / SR
    al = np.sin(w) / (2 * q)
    b = np.array([al, 0.0, -al])
    d = np.array([1 + al, -2 * np.cos(w), 1 - al])
    return b / d[0], d / d[0]


def lowpass2(f0, q=0.75):
    w = 2 * np.pi * min(f0, SR * 0.4) / SR
    al = np.sin(w) / (2 * q)
    c = np.cos(w)
    b = np.array([(1 - c) / 2, 1 - c, (1 - c) / 2])
    d = np.array([1 + al, -2 * c, 1 - al])
    return b / d[0], d / d[0]


def smooth(x, samples):
    """Two one-pole low-passes: an impulse becomes a pulse `samples` wide."""
    k = 1 - np.exp(-1 / max(samples, 1.2))
    for _ in range(2):
        x = lfilter([k], [1, k - 1], x)
    return x * np.e * max(samples, 1.2)


def unbias(x):
    k = 1 - np.exp(-2 * np.pi * 12 / SR)
    return x - lfilter([k], [1, k - 1], x)


def loop(kind, rpm, load, seed):
    """One loop: the engine `kind` at `rpm`, `load` 0 (throttle shut) .. 1."""
    e = ENGINES[kind]
    cyl = e["cyl"]
    rng = np.random.default_rng(seed)
    cycles = max(2, round(SECONDS * rpm / 120))            # whole engine cycles (two turns each)
    n = int(round(cycles * 120 / rpm * SR))
    gap = n / (cycles * cyl)                               # samples between two firings
    over = 1.0 - (rpm - e["rpm"][0]) / (e["rpm"][-1] - e["rpm"][0])      # 1 at idle .. 0 flat out
    rough = 0.045 + 0.11 * over * (1 - 0.5 * load)         # idle is uneven, the more so off the throttle
    fire = np.zeros(n)
    breathe = np.zeros(n)
    ticks = np.zeros(n)
    for c in range(cycles):
        for k in range(cyl):
            at = ((c * cyl + k + e["skew"][k] + rng.normal(0, 0.006 * (1 + 2 * over))) * gap) % n
            amp = max(0.0, e["gain"][k] * (1 + rough * rng.normal()))
            if rng.random() < 0.05 * over * (1 - load):
                amp *= 0.3                                  # a weak firing now and then at idle
            i = int(at)
            f = at - i
            fire[i % n] += amp * (1 - f)
            fire[(i + 1) % n] += amp * f
            breathe[i % n] += (0.92 + 0.08 * e["gain"][k]) * (1 + 0.5 * rough * rng.normal())
            for h in (0.0, 0.5):                            # the valve gear: twice a firing
                ticks[int(at + h * gap) % n] += 0.55 + 0.45 * rng.random()
    rev = 1.0 - over
    noise = rng.normal(0, 1, n)

    def chain(x, passes=4):
        """The same filters round and round: what comes out repeats like what goes in."""
        ex = smooth(x[0], (e["width"][0] + (e["width"][1] - e["width"][0]) * load ** 0.7) * gap)
        ex = unbias(ex)
        # the pipe: the pulse comes back, duller, after its length
        delay = int(SR / e["pipe"][0])
        back = np.zeros(len(ex))
        back[delay:] = ex[:-delay]
        k = 1 - np.exp(-2 * np.pi * 900 / SR)
        ex = ex - e["pipe"][1] * lfilter([k], [1, k - 1], back)
        for f0, q, db in e["ex"]:
            ex = lfilter(*peaking(f0, q, db), ex)
        # the harder it works the harder the limit: the positive side sooner than the negative
        ex = ex / (np.max(np.abs(ex)) + 1e-9)
        d = e["drive"][0] + (e["drive"][1] - e["drive"][0]) * load
        ex = np.where(ex >= 0, ex * (1 + d) / (1 + d * ex), ex * (1 + 0.6 * d) / (1 - 0.6 * d * ex))
        cut = (e["lowpass"][0] + (e["lowpass"][1] - e["lowpass"][0]) * load ** 0.8) * (0.8 + 0.45 * rev)
        ex = lfilter(*lowpass2(cut), ex)
        env = smooth(x[0], 0.12 * gap)
        env = env / (np.max(env) + 1e-9)
        rasp = lfilter(*bandpass(e["rasp"][0], 0.85), x[3] * env * env) * e["rasp"][1] * load ** 1.4 * (0.15 + 0.85 * rev * rev)
        # the intake: wider pulses through the airbox
        air = unbias(smooth(x[1], 0.22 * gap))
        for f0, q, db in e["intake"]:
            air = lfilter(*peaking(f0, q, db), air)
        air = air / (np.max(np.abs(air)) + 1e-9)
        air = lfilter(*lowpass2((400 + 2800 * load ** 0.7) * (0.85 + 0.3 * rev), 0.8), np.tanh(air * 1.7))
        tick = lfilter(*bandpass(e["tick"][0], 2.2), x[2] * 0.2 + 0.0) * e["tick"][1] * (0.4 + 0.6 * rev) * 6.0
        floor = 0.42 - 0.16 * min(1.0, rev * 3)                # shut, the exhaust still mutters
        level = (floor + (1 - floor) * load ** 1.35) * (0.5 + 0.5 * rev)
        return ex * level + rasp * 0.3 + air * (0.12 + 0.88 * load ** 1.3) * (0.5 + 0.5 * rev) * 0.5 + tick

    y = chain([np.tile(v, 4) for v in (fire, breathe, ticks, noise)])
    return y[2 * n:3 * n], cycles * 120.0 / (n / SR)        # the rpm the loop really has


def write(path, x, level):
    x = x - np.mean(x)
    x = x / (np.sqrt(np.mean(x * x)) + 1e-9) * level
    x = np.tanh(x * 1.2) / 1.2                              # the few peaks over full scale bend, not clip
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default="godot/assets/audio/engine")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for kind, e in ENGINES.items():
        for i, rpm in enumerate(e["rpm"]):
            for name, load in (("on", 1.0), ("off", 0.08)):
                x, real = loop(kind, rpm, load, seed=100 * i + (1 if load > 0.5 else 2))
                write(out / ("engine_%s_%d_%s.wav" % (kind, rpm, name)), x, 0.2 if load > 0.5 else 0.15)
                print("engine_%s_%d_%s.wav  %.2f s, %.0f rpm" % (kind, rpm, name, len(x) / SR, real))


if __name__ == "__main__":
    main()
