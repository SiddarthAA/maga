"""Synthesize the soundtrack from experts.html's cue list (window.CUES / OVCUES), stdlib only.

    python3 -I sfx.py cues.json <seconds> out.wav

Soft and short on purpose: key clicks while titles type, a rising note per thing that appears,
a little whoosh when a chip hops, a chord when something lights, ticks while numbers count and a
ding when they land, a low thud for a dropped link, and a quiet pad under all of it. Same palette as
video 1 (../context-engine/sfx.py), plus: two quick notes for a page that loads, a low buzz for a 404,
a stamp, a screen tap, and the safety gate's slam. A small stereo echo glues it together.
Present mode plays the same cues live with WebAudio.
"""

import json
import math
import random
import struct
import sys
import wave

RATE = 48000
PENTATONIC = [523.25, 587.33, 659.25, 783.99, 880.0]
DINGS = [1046.5, 1318.5]

cues, seconds, out = json.load(open(sys.argv[1])), float(sys.argv[2]), sys.argv[3]
n = int(seconds * RATE)
mix = [0.0] * n
rnd = random.Random(7)


def add(t0, samples, gain):
    i0 = int(t0 * RATE)
    for k, s in enumerate(samples[: max(0, n - i0)]):
        mix[i0 + k] += s * gain


def tone(freqs, dur, decay, glide=1.0):
    """Sines with a 2 ms attack and an exponential tail; the first one glides by `glide`x."""
    m, phase, out = int(dur * RATE), [0.0] * len(freqs), []
    for k in range(m):
        s = 0.0
        for j, f in enumerate(freqs):
            if j == 0:
                f *= 1 + (glide - 1) * k / m
            phase[j] += 2 * math.pi * f / RATE
            s += math.sin(phase[j])
        out.append(s / len(freqs) * math.exp(-k / RATE / decay) * min(1.0, k / 96))
    return out


def noise(dur, decay, cutoff, cutoff_end=None, swell=False):
    """One-pole low-passed noise; the cutoff can sweep, and `swell` rises before it falls."""
    m, y, out = int(dur * RATE), 0.0, []
    for k in range(m):
        c = cutoff if cutoff_end is None else cutoff + (cutoff_end - cutoff) * k / m
        a = math.exp(-2 * math.pi * c / RATE)
        y = (1 - a) * rnd.uniform(-1, 1) + a * y
        env = math.sin(math.pi * k / m) if swell else math.exp(-k / RATE / decay) * min(1.0, k / 48)
        out.append(y * env)
    return out


for t, kind, i in cues:
    if kind == "key":
        add(t, noise(0.03, 0.005, 3200 + rnd.uniform(-400, 400)), 0.9)
        add(t, tone([1700 + rnd.uniform(-150, 150)], 0.02, 0.004), 0.05)
    elif kind == "tick":
        add(t, tone([2400], 0.03, 0.006), 0.08)
    elif kind == "pop":
        f = PENTATONIC[i % 5]
        add(t, tone([f], 0.2, 0.05, glide=1.25), 0.14)
        add(t, tone([f * 2], 0.1, 0.025), 0.03)
    elif kind == "hop":
        add(t - 0.05, noise(0.35, 0, 400, 2400, swell=True), 0.9)
    elif kind == "light":
        add(t, tone([523.25, 783.99], 0.8, 0.2), 0.13)
    elif kind == "ding":
        f = DINGS[i % 2]
        add(t, tone([f, f * 2.01], 1.0, 0.25), 0.13)
    elif kind == "thud":
        add(t, tone([160.0], 0.3, 0.07, glide=0.5), 0.35)
    elif kind == "ok":
        add(t, tone([1318.5], 0.12, 0.04), 0.07)
        add(t + 0.06, tone([1760.0], 0.16, 0.05), 0.07)
    elif kind == "deny":
        add(t, tone([196.0, 207.65], 0.3, 0.1), 0.16)
    elif kind == "stamp":
        add(t, noise(0.06, 0.012, 900), 0.8)
        add(t, tone([180.0], 0.12, 0.03, glide=0.7), 0.22)
    elif kind == "tap":
        add(t, tone([1900.0], 0.04, 0.008), 0.07)
        add(t, noise(0.02, 0.004, 4000), 0.25)
    elif kind == "slam":
        add(t, noise(0.25, 0.05, 500), 1.3)
        add(t, tone([70.0], 0.45, 0.12, glide=0.6), 0.5)
        add(t + 0.12, tone([90.0], 0.2, 0.05), 0.14)
    elif kind == "pad":
        fade = 1.5 * RATE
        for k in range(n):
            x = k / RATE
            env = min(1.0, k / fade, (n - k) / fade) * (0.75 + 0.25 * math.sin(2 * math.pi * 0.25 * x))
            mix[k] += (
                0.03
                * env
                * (math.sin(2 * math.pi * 110 * x) + 0.6 * math.sin(2 * math.pi * 164.81 * x) + 0.4 * math.sin(2 * math.pi * 220.5 * x))
            )

# stereo echo (a little wider on the right), then normalise and soft-clip
left, right = mix[:], mix[:]
for ch, d in ((left, int(0.113 * RATE)), (right, int(0.137 * RATE))):
    for k in range(d, n):
        ch[k] += 0.22 * ch[k - d]
peak = max(1e-9, max(abs(s) for s in left + right))
with wave.open(out, "wb") as w:
    w.setnchannels(2)
    w.setsampwidth(2)
    w.setframerate(RATE)
    w.writeframes(
        b"".join(struct.pack("<hh", *(int(30000 * math.tanh(1.2 * s / peak) / math.tanh(1.2)) for s in pair)) for pair in zip(left, right))
    )
