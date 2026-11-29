"""The teaser's score: soft piano over a warm pad in a hall, 72 BPM, 11 bars + a tail (37.5 s), plus a few soft accents. numpy only.

    ../../server/.venv/bin/python -I music.py cues.json <seconds> out.wav

  act 1  bars 1-3   Bm G A      sparse piano over the pad: the problem, then she talks (A leads home)
  act 2  bars 4-8   D A Bm G D  the motif enters with the arrival inside maga; broken-chord left hand, a soft felt pulse
  act 3  bars 9-10  G A         the pull back: the pad swells, the melody climbs
         bar 11     D           the end card: home, held, ringing out
Accents (from the picture's cues): an opening swell, an airy whoosh into the orb and under the pull back, a shimmer as maga
appears, a warm chime when the ride is booked, a softer one when her family sees it, and a low soft hit on the end card.
"""

import json
import sys
import wave

import numpy as np

RATE = 48000
BPM = 72
BEAT = 60 / BPM
cues, seconds, out = json.load(open(sys.argv[1])), float(sys.argv[2]), sys.argv[3]
N = int(round(seconds * RATE))
rng = np.random.default_rng(26)
dry, wet = np.zeros((2, N)), np.zeros((2, N))  # wet is the reverb send


def midi(m):
    return 440.0 * 2 ** ((m - 69) / 12)


def place(sig, t0, gain=1.0, pan=0.0, rev=0.0):
    """Add a mono (or stereo) signal at t0 seconds, panned, with a reverb send."""
    if sig.ndim == 1:
        sig = np.vstack([sig * np.cos((pan + 1) * np.pi / 4), sig * np.sin((pan + 1) * np.pi / 4)]) * np.sqrt(2)
    i0 = int(round(t0 * RATE))
    a, b = max(0, -i0), min(sig.shape[1], N - i0)
    if b <= a:
        return
    dry[:, i0 + a : i0 + b] += gain * sig[:, a:b]
    if rev:
        wet[:, i0 + a : i0 + b] += gain * rev * sig[:, a:b]


def fftfilter(x, gain):
    """Zero-phase filter: multiply the spectrum by gain(freqs)."""
    n = x.shape[-1]
    f = np.fft.rfftfreq(n, 1 / RATE)
    return np.fft.irfft(np.fft.rfft(x) * gain(f), n)


def sweep(x, f0, f1, width=1.2):
    """A band-pass whose centre glides f0 -> f1 (log), by overlap-added Hann frames."""
    hop, size = 512, 2048
    out_ = np.zeros(len(x) + size)
    win = np.hanning(size)
    freqs = np.fft.rfftfreq(size, 1 / RATE)
    for i in range(0, len(x), hop):
        seg = np.zeros(size)
        chunk = x[i : i + size]
        seg[: len(chunk)] = chunk
        c = f0 * (f1 / f0) ** min(1.0, i / max(1, len(x)))
        g = np.exp(-0.5 * (np.log2(np.maximum(freqs, 1) / c) / width) ** 2)
        out_[i : i + size] += np.fft.irfft(np.fft.rfft(seg * win) * g, size) * win
    return out_[: len(x)] / 1.5


def piano(m, dur, vel):
    """A soft piano note: slightly inharmonic, detuned unison partials; highs die first; a felt hammer; the damper after dur."""
    f = midi(m)
    n = int((dur + 1.2) * RATE)
    t = np.arange(n) / RATE
    tau0 = 3.4 * (261.6 / f) ** 0.55
    s = np.zeros(n)
    for k in range(1, 12):
        fk = f * k * np.sqrt(1 + 0.00035 * k * k)
        if fk > 9000:
            break
        amp = vel ** (0.5 + 0.18 * k) / k**1.25
        for cents in (-0.35, 0.35):
            s += (
                amp * np.sin(2 * np.pi * fk * 2 ** (cents / 1200) * t + rng.uniform(0, 2 * np.pi)) * np.exp(-t * (1 + 0.5 * (k - 1)) / tau0)
            )
    s *= 0.62 + 0.38 * np.exp(-t / 0.18)
    h = int(0.015 * RATE)
    s[:h] += 0.12 * vel * fftfilter(rng.uniform(-1, 1, h), lambda fr: 1 / (1 + (fr / 1800) ** 2)) * np.exp(-np.arange(h) / RATE / 0.004)
    s[:96] *= np.linspace(0, 1, 96)
    g = int(dur * RATE)
    s[g:] *= np.exp(-np.arange(n - g) / RATE / 0.22)
    return 0.32 * s


def pad(notes, dur, attack=1.1, release=1.6):
    """Warm, slow pad: detuned band-limited saws (different detunes left and right), a gentle swell in and out."""
    n = int((dur + release) * RATE)
    t = np.arange(n) / RATE
    st = np.zeros((2, n))
    for ch, dets in enumerate(((-9, 3), (-3, 9))):
        for m in notes:
            for c in dets:
                f = midi(m) * 2 ** (c / 1200)
                ph = rng.uniform(0, 2 * np.pi)
                for h in range(1, 16):
                    if f * h > 2200:
                        break
                    st[ch] += np.sin(2 * np.pi * f * h * t + ph * h) / h**1.7
    env = np.minimum(1, t / attack) ** 2
    g = int(dur * RATE)
    env[g:] *= np.linspace(1, 0, n - g) ** 2
    lfo = 1 + 0.08 * np.sin(2 * np.pi * 0.17 * t)
    return st * env * lfo / (len(notes) * 4)


def kick():
    n = int(0.6 * RATE)
    t = np.arange(n) / RATE
    ph = 2 * np.pi * np.cumsum(48 + 42 * np.exp(-t / 0.035)) / RATE
    return np.sin(ph) * np.exp(-t / 0.2) * np.minimum(1, t / 0.002)


def shaker():
    n = int(0.12 * RATE)
    t = np.arange(n) / RATE
    return fftfilter(rng.uniform(-1, 1, n), lambda f: (f > 5500) * 1.0) * np.exp(-t / 0.028) * np.minimum(1, t / 0.004)


# ---------- the score ----------
B = BEAT
CHORDS = ["Bm", "G", "A", "D", "A", "Bm", "G", "D", "G", "A", "D"]
VOICE = {"Bm": [59, 62, 66], "G": [55, 59, 62], "A": [57, 61, 64], "D": [62, 66, 69]}
ROOT = {"Bm": 47, "G": 43, "A": 45, "D": 50}
THIRD = {"Bm": 62, "G": 59, "A": 61, "D": 66}
MELODY = [
    [(0.5, 71, 1.5), (2, 74, 1), (3, 78, 1)],  # 1 Bm  amma doesn't use apps
    [(0, 79, 2), (2, 78, 1), (3, 74, 1)],  # 2 G   the apps fade
    [(0, 76, 1), (1, 74, 1), (2, 73, 1.5), (3.5, 76, 0.5)],  # 3 A   she talks; into the orb
    [(0, 78, 1.5), (1.5, 76, 0.5), (2, 74, 1), (3, 81, 1)],  # 4 D   inside maga: the motif
    [(0, 76, 1.5), (1.5, 74, 0.5), (2, 73, 1), (3, 69, 1)],  # 5 A   it remembers
    [(0, 74, 1.5), (1.5, 73, 0.5), (2, 71, 1), (3, 78, 1)],  # 6 Bm  an expert plans
    [(0, 79, 1.5), (1.5, 78, 0.5), (2, 76, 2)],  # 7 G   her yes (held)
    [(0, 78, 1), (1, 81, 1), (2, 86, 2)],  # 8 D   her family sees it
    [(0, 83, 1.5), (1.5, 81, 0.5), (2, 79, 1), (3, 78, 1)],  # 9 G   the pull back
    [(0, 76, 1.5), (1.5, 78, 0.5), (2, 79, 1), (3, 81, 1)],  # 10 A  the numbers
    [(0, 86, 4.5), (0, 78, 4.5), (2, 81, 2.5)],  # 11 D  the end card
]
for bar, ch in enumerate(CHORDS):
    t0 = bar * 4 * B
    act1, act3 = bar < 3, bar in (8, 9)
    # melody
    for b, m, d in MELODY[bar]:
        vel = 0.5 if act1 else 0.62 if bar < 8 else 0.68
        place(piano(m, d * B, vel), t0 + b * B, 1.0, 0.08, rev=0.38)
    # left hand: a soft low dyad in act 1, broken chords after
    r = ROOT[ch]
    if act1:
        for m in (r - 12, r - 5):
            place(piano(m, 4 * B, 0.34), t0, 0.9, -0.15, rev=0.4)
    elif bar < 10:
        pat = [r - 12, r - 5, r, THIRD[ch], r + 7, THIRD[ch], r, r - 5]
        for j, m in enumerate(pat):
            place(piano(m, 4 * B - j * B / 2, 0.3 if j else 0.38), t0 + j * B / 2, 0.85, -0.2 + 0.05 * (j % 3), rev=0.4)
    else:
        for j, m in enumerate([r - 12, r - 5, r, THIRD[ch], r + 7]):
            place(piano(m, 4.5 * B, 0.32), t0 + j * B / 3, 0.85, -0.2, rev=0.45)
    # pad: quiet in act 1, a little warmer inside maga, swelling on the pull back, long on the end
    pg = 0.05 if act1 else 0.11 if act3 else 0.075 if bar < 10 else 0.08
    place(
        pad(VOICE[ch] + [r], 4 * B + (1.5 * B if bar == 10 else 0), attack=1.0 if bar else 2.2, release=1.6 if bar < 10 else 2.2),
        t0,
        pg,
        rev=0.5,
    )
    # sub: a soft sine root from the arrival on
    if bar >= 3:
        n = int((4 * B + 0.4) * RATE)
        tt = np.arange(n) / RATE
        place(np.sin(2 * np.pi * midi(r - 12) * tt) * np.minimum(1, tt / 0.25) * np.minimum(1, (n / RATE - tt) / 0.4), t0, 0.06)
    # the pulse: felt, not heard (a soft kick on 1 and 3 through act 2-3, a shaker joins for the middle)
    if 3 <= bar <= 9:
        for b in (0, 2):
            place(kick(), t0 + b * B, 0.32 if bar != 6 else 0.22, rev=0.05)
    if 5 <= bar <= 9:
        for j in range(8):
            place(shaker(), t0 + j * B / 2, 0.018 if j % 2 else 0.01, 0.35)

# ---------- accents ----------
for t, kind, d in cues:
    if kind == "swell":
        n = int(3.2 * RATE)
        tt = np.arange(n) / RATE
        env = np.sin(np.pi * np.minimum(1, tt / 3.2)) ** 2
        air = sweep(rng.uniform(-1, 1, n), 180, 900, 1.5)
        place(env * (0.6 * air + 0.25 * np.sin(2 * np.pi * midi(38) * tt)), t, 0.5, rev=0.4)
    elif kind == "whoosh":
        n = int(max(d, 0.8) * RATE)
        tt = np.arange(n) / RATE
        env = np.sin(np.pi * tt / tt[-1]) ** 1.5
        s = sweep(rng.uniform(-1, 1, n), 300, 3200 if d < 2 else 1800, 1.0) * env
        pan = np.linspace(-0.4, 0.4, n)
        place(
            np.vstack([s * np.cos((pan + 1) * np.pi / 4), s * np.sin((pan + 1) * np.pi / 4)]) * np.sqrt(2),
            t,
            0.55 if d < 2 else 0.4,
            rev=0.3,
        )
    elif kind in ("bloom", "chime", "chime2", "hit"):
        n = int(3.0 * RATE)
        tt = np.arange(n) / RATE
        if kind == "bloom":  # a shimmer: high D-major partials, soft attack
            s = sum(np.sin(2 * np.pi * midi(m) * tt) * np.exp(-tt / 1.4) / (1 + i) for i, m in enumerate((86, 93, 98, 102)))
            s *= np.minimum(1, tt / 0.12)
            place(s, t, 0.12, rev=0.7)
        elif kind in ("chime", "chime2"):  # a warm bell (inharmonic partials) over its octave
            f = midi(86 if kind == "chime" else 90)
            s = sum(
                a * np.sin(2 * np.pi * f * r * tt) * np.exp(-tt / (2.2 / r**0.7))
                for r, a in ((1, 1), (2.0, 0.35), (2.76, 0.28), (5.4, 0.12), (0.5, 0.4))
            )
            s *= np.minimum(1, tt / 0.003)
            place(s, t, 0.11 if kind == "chime" else 0.07, 0.1, rev=0.55)
        else:  # the end card: a low soft boom and a shimmer
            boom = np.sin(2 * np.pi * np.cumsum(38 + 30 * np.exp(-tt / 0.15)) / RATE) * np.exp(-tt / 1.1) * np.minimum(1, tt / 0.01)
            thud = fftfilter(rng.uniform(-1, 1, n), lambda fr: 1 / (1 + (fr / 160) ** 4)) * np.exp(-tt / 0.25)
            place(0.7 * boom + 0.5 * thud, t, 0.55, rev=0.25)
            s = sum(np.sin(2 * np.pi * midi(m) * tt) * np.exp(-tt / 2.0) / (1 + i) for i, m in enumerate((86, 90, 93, 98)))
            place(s * np.minimum(1, tt / 0.3), t, 0.08, rev=0.7)

# ---------- the hall: convolve the send with a stereo impulse (pre-delay, early bright, late dark) ----------
n_ir = int(3.0 * RATE)
tt = np.arange(n_ir) / RATE
ir = rng.standard_normal((2, n_ir)) * np.exp(-6.9 * tt / 2.6)
dark = fftfilter(ir, lambda f: 1 / (1 + (f / 2200) ** 2))
early = np.exp(-tt / 0.18)
ir = early * ir * 0.5 + (1 - early) * dark
ir = np.hstack([np.zeros((2, int(0.025 * RATE))), ir])
ir /= np.sqrt((ir**2).sum(axis=1, keepdims=True))
size = 1 << int(np.ceil(np.log2(N + ir.shape[1])))
rev = np.fft.irfft(np.fft.rfft(wet, size) * np.fft.rfft(ir, size), size)[:, :N]
mixed = dry + 0.55 * rev
mixed = fftfilter(
    mixed, lambda f: np.clip((f - 25) / 25, 0, 1) * (0.62 + 0.38 * np.clip((f - 70) / 110, 0, 1))
)  # clean lows: high-pass ~35 Hz, -4 dB shelf under ~120 Hz

# ---------- master: gentle glue, peak to -1 dBFS, fades ----------
peak = np.abs(mixed).max()
mixed = np.tanh(1.2 * mixed / peak) / np.tanh(1.2) * 0.89
k = np.arange(N)
mixed *= np.minimum(1, np.minimum(k / (0.01 * RATE), (N - k) / (0.9 * RATE)))
pcm = (np.clip(mixed, -1, 1) * 32767).astype("<i2").T.copy()
with wave.open(out, "wb") as w:
    w.setnchannels(2)
    w.setsampwidth(2)
    w.setframerate(RATE)
    w.writeframes(pcm.tobytes())
