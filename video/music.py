"""Synthesise an original, royalty-free ambient bed for the demo video (no samples, no licensed audio).

    python video/music.py OUT.wav SECONDS
"""
import sys
import wave

import numpy as np
from scipy.signal import lfilter

SR = 44100
BPM = 84
BEAT = 60 / BPM
BAR = 4 * BEAT


def hz(midi):
    return 440.0 * 2 ** ((midi - 69) / 12)


# D major: Dmaj9 - Bm9 - Gmaj9 - Asus2/6, two bars each
CHORDS = [
    (50, [62, 66, 69, 73, 76]),
    (47, [59, 62, 66, 69, 73]),
    (43, [59, 62, 66, 67, 71]),
    (45, [57, 61, 64, 66, 71]),
]
CHORD_LEN = 2 * BAR


def env_segment(n, attack, release):
    e = np.ones(n)
    a, r = int(attack * SR), int(release * SR)
    e[:a] = 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, a))
    e[-r:] *= 0.5 + 0.5 * np.cos(np.linspace(0, np.pi, r))
    return e


def soft_tone(f, t, harmonics=6, tilt=1.7, detune=0.0):
    out = np.zeros_like(t)
    for k in range(1, harmonics + 1):
        out += np.sin(2 * np.pi * f * k * (1 + detune) * t + k * 0.7) / k ** tilt
    return out


def reverb(x, mix=0.32):
    y = np.zeros_like(x)
    for d, g in ((1557, 0.84), (1617, 0.83), (1491, 0.82), (1422, 0.81), (1277, 0.8), (1356, 0.8)):
        a = np.zeros(d + 1); a[0] = 1; a[d] = -g
        y += lfilter([1], a, x)
    y /= 6
    for d, g in ((225, 0.5), (556, 0.5), (441, 0.5)):
        b = np.zeros(d + 1); b[0] = -g; b[d] = 1
        a = np.zeros(d + 1); a[0] = 1; a[d] = -g
        y = lfilter(b, a, y)
    return (1 - mix) * x + mix * y


def render(seconds):
    n = int(seconds * SR)
    L, R = np.zeros(n), np.zeros(n)
    rng = np.random.default_rng(7)
    seg = int(CHORD_LEN * SR)
    over = int(0.9 * SR)                     # chords overlap for a smooth crossfade
    i = 0
    while i * seg < n:
        root, notes = CHORDS[i % len(CHORDS)]
        start = i * seg
        m = min(seg + over, n - start)
        t = np.arange(m) / SR
        e = env_segment(m, 1.1, min(1.3, m / SR / 2))
        pad_l = sum(soft_tone(hz(p), t, detune=-0.0016) for p in notes) / len(notes)
        pad_r = sum(soft_tone(hz(p), t, detune=+0.0016) for p in notes) / len(notes)
        swell = 0.85 + 0.15 * np.sin(2 * np.pi * t / CHORD_LEN)
        L[start:start + m] += 0.30 * pad_l * e * swell
        R[start:start + m] += 0.30 * pad_r * e * swell
        bass = np.sin(2 * np.pi * hz(root - 12) * t) + 0.25 * np.sin(2 * np.pi * hz(root) * t)
        L[start:start + m] += 0.17 * bass * e
        R[start:start + m] += 0.17 * bass * e
        i += 1

    # plucked arpeggio in eighth notes, entering after the intro
    step = BEAT / 2
    k = int(8 * BAR / step) // 2
    while k * step < seconds - 2:
        ci = int(k * step // CHORD_LEN) % len(CHORDS)
        _, notes = CHORDS[ci]
        pattern = [0, 2, 4, 2, 1, 3, 4, 3]
        p = notes[pattern[k % 8]] + 12
        s0 = int(k * step * SR)
        m = min(int(1.4 * SR), n - s0)
        t = np.arange(m) / SR
        tone = (np.sin(2 * np.pi * hz(p) * t) + 0.3 * np.sin(4 * np.pi * hz(p) * t)) * np.exp(-t / 0.42)
        tone *= np.minimum(1, t / 0.004)
        vel = 0.075 * (1.0 if k % 2 == 0 else 0.72) * rng.uniform(0.85, 1.0)
        pan = 0.5 + 0.32 * np.sin(k * 0.9)
        L[s0:s0 + m] += vel * tone * (1 - pan)
        R[s0:s0 + m] += vel * tone * pan
        k += 1

    L, R = reverb(L), reverb(R)

    # soft pulse: a round kick on beats 1 and 3, quiet hats on the off-beats, after 16 bars
    beat0 = 16 * BAR
    b = 0
    while beat0 + b * BEAT < seconds - BAR:
        s0 = int((beat0 + b * BEAT) * SR)
        if b % 2 == 0:
            m = min(int(0.35 * SR), n - s0)
            t = np.arange(m) / SR
            f = 46 + 70 * np.exp(-t / 0.03)
            kick = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.14)
            L[s0:s0 + m] += 0.22 * kick
            R[s0:s0 + m] += 0.22 * kick
        h0 = s0 + int(BEAT / 2 * SR)
        m = min(int(0.06 * SR), n - h0)
        if m > 0:
            noise = np.diff(rng.standard_normal(m + 1)) * np.exp(-np.arange(m) / SR / 0.012)
            L[h0:h0 + m] += 0.012 * noise
            R[h0:h0 + m] += 0.014 * noise
        b += 1

    fade_in, fade_out = int(2.0 * SR), int(5.0 * SR)
    g = np.ones(n)
    g[:fade_in] = np.linspace(0, 1, fade_in) ** 2
    g[-fade_out:] = np.linspace(1, 0, fade_out) ** 1.5
    st = np.stack([L * g, R * g], axis=1)
    st /= np.abs(st).max() / 0.89
    return st


def main(path, seconds):
    st = render(seconds)
    pcm = (st * 32767).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


if __name__ == "__main__":
    main(sys.argv[1], float(sys.argv[2]))
