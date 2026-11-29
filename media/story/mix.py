"""The story's soundtrack: the composed track (music.wav) re-cut to the picture, the voices (vox/), the accents (sfx/). numpy, then a
two-pass ffmpeg loudnorm to -14 LUFS.

    ../../server/.venv/bin/python -I mix.py spec.json <seconds> out.wav
      spec: {"music": [[t, from, to, file(, fade_in, fade_out)]], "vox": [[t, name]], "sfx": [[t, name, gain(, seconds)]], "beds": [[t0, t1, name, gain]],
             "lowpass": [[t0, t1]], "lift": [[t0, t1, gain]], "rewind": [t_stop, stop_secs, r0, r1, src0, src1, gain]}
      Lines named s_* (her son, on the phone) get a telephone band (300-3400 Hz).
    STEMS=1 also writes stem-music.wav / stem-vox.wav next to this file, for checking the balance.

Each voice keeps the level of its own take (one gain for all narration, one for all dialogue), so lines stay consistent with each other.
The music ducks ~9 dB under any voice, lifts on the drop and the end card, and is low-passed (a breakdown) in the "lowpass" windows.
Ambience beds loop under their scenes and crossfade, so the sound never drops out between cuts.
"""

import json
import os
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np

RATE = 48000
HERE = Path(__file__).parent
spec, seconds, out = json.load(open(sys.argv[1])), float(sys.argv[2]), sys.argv[3]
N = int(round(seconds * RATE))


def load(path):
    with wave.open(str(path)) as w:
        assert w.getframerate() == RATE, path
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float64) / 32768
        return x.reshape(-1, w.getnchannels()).T  # (channels, n)


def rms(x):
    return np.sqrt((x**2).mean()) + 1e-9


def put(bus, sig, t0, gain=1.0):
    i0 = int(round(t0 * RATE))
    a, b = max(0, -i0), min(sig.shape[1], N - i0)
    if b > a:
        bus[:, i0 + a : i0 + b] += gain * sig[:, a:b]


def fade(x, fin, fout):
    x = x.copy()
    i, o = int(fin * RATE), int(fout * RATE)
    if i:
        x[:, :i] *= np.linspace(0, 1, i)
    if o:
        x[:, -o:] *= np.linspace(1, 0, o)
    return x


def highpass(x, f0=70):
    n = x.shape[-1]
    f = np.fft.rfftfreq(n, 1 / RATE)
    return np.fft.irfft(np.fft.rfft(x) * np.clip((f - f0 / 2) / (f0 / 2), 0, 1), n)


# ---------- music: whole cues (the tension cue enters under a hit and ends in its own silence; the theme runs from the drop to the end) ----------
music = np.zeros((2, N))
for t0, m0, m1, name, *fades in spec["music"]:
    seg = load(HERE / name)[:, int(m0 * RATE) : int(m1 * RATE)]
    put(music, fade(seg, *(fades or (0.02, 0.03))), t0)

# ---------- voices: one level per take ----------
vox = np.zeros((2, N))


def phone(x):  # a telephone line: 300-3400 Hz, a little edge
    f = np.fft.rfftfreq(len(x), 1 / RATE)
    y = np.fft.irfft(np.fft.rfft(x) * ((f > 300) & (f < 3400)), len(x))
    return np.tanh(y * 3) / 3 * 1.6


lines = {name: (phone if name.startswith("s_") else highpass)(load(HERE / "vox" / f"{name}.wav")[0]) for _, name in spec["vox"]}


def take_gain(names, target_db=-20.0):
    x = np.concatenate([lines[n] for n in names])
    frames = x[: len(x) // 480 * 480].reshape(-1, 480)
    rms = np.sqrt((frames**2).mean(axis=1))
    active = rms[rms > rms.max() * 0.05]  # speech, not the gaps
    return 10 ** (target_db / 20) / np.sqrt((active**2).mean())


g_narr = take_gain([n for n in lines if n.startswith("n_")])
g_dia = take_gain([n for n in lines if not n.startswith("n_")])
for t, name in spec["vox"]:
    pan = -0.1 if name.startswith("a_") else 0.1 if name.startswith("m_") else 0.0
    v = lines[name] * (g_narr if name.startswith("n_") else g_dia)
    put(vox, np.vstack([v * np.cos((pan + 1) * np.pi / 4), v * np.sin((pan + 1) * np.pi / 4)]) * np.sqrt(2), t)

# ---------- accents ----------
sfx = np.zeros((2, N))
cache = {}
for t, name, gain, *dur in spec["sfx"]:
    if name not in cache:
        s = load(HERE / "sfx" / f"{name}.wav")
        s = np.vstack([s, s]) if s.shape[0] == 1 else s
        cache[name] = fade(s / max(1e-9, np.abs(s).max()) * 0.9, 0.003, 0.05)
    put(sfx, fade(cache[name][:, : int(dur[0] * RATE)], 0, 0.04) if dur else cache[name], t, gain * 0.5)
for t0, t1, name, gain in spec.get("beds", []):  # looped with 0.5 s crossfades, faded in and out, at ~-36 dB RMS x gain
    b = load(HERE / "sfx" / f"{name}.wav")
    b = np.vstack([b, b]) if b.shape[0] == 1 else b
    b = b / rms(b) * 10 ** (-36 / 20)
    xf, n = int(0.5 * RATE), int((t1 - t0) * RATE)
    bed, pos = np.zeros((2, n)), 0
    while pos < n:
        seg = fade(b, 0.5 if pos else 0, 0.5)[:, : n - pos]
        bed[:, pos : pos + seg.shape[1]] += seg
        pos += b.shape[1] - xf
    put(sfx, fade(bed, 0.6, 0.6), t0, gain)

# ---------- duck the music under voices (fast down, slow up); lift it on the drop and the end card ----------
env = np.abs(vox).max(axis=0)
hop = 240
blk = env[: N // hop * hop].reshape(-1, hop).max(axis=1)
sm = np.zeros_like(blk)
for i in range(1, len(blk)):
    sm[i] = sm[i - 1] + (0.5 if blk[i] > sm[i - 1] else 0.03) * (blk[i] - sm[i - 1])
duck = 1 - (1 - 10 ** (-9 / 20)) * np.clip(sm / 0.04, 0, 1)
duck = np.interp(np.arange(N), np.arange(len(duck)) * hop, duck)
tt = np.arange(N) / RATE
lp = np.zeros(N)  # 0 = full band, 1 = low-passed: ramps 0.6 s in, snaps open at the end
for t0, t1 in spec.get("lowpass", []):
    lp = np.maximum(lp, np.clip((tt - t0) / 0.6, 0, 1) * (tt < t1))
if lp.any():
    f = np.fft.rfftfreq(N, 1 / RATE)
    low = np.fft.irfft(np.fft.rfft(music) * np.clip((700 - f) / 300, 0, 1), N)
    music = music * (1 - lp) + low * lp * 10 ** (4 / 20)
lift = np.ones(N)
for t0, t1, g in spec.get("lift", []):
    lift[(tt >= t0) & (tt < t1)] *= g
if spec.get("rewind"):  # the music tape-stops: rate 1 -> 0 over stop_secs (pitch falls with it)
    ts, sd = spec["rewind"][:2]
    i0, n = int(ts * RATE), int(sd * RATE)
    r = (1 - np.arange(n) / n) ** 2
    src = i0 + np.cumsum(r)
    for c in range(2):
        music[c, i0 : i0 + n] = np.interp(src, np.arange(N), music[c])
    music[:, i0 + n : i0 + n + int(0.05 * RATE)] *= np.linspace(1, 0, int(0.05 * RATE))
music *= duck * lift * 10 ** (-9 / 20)

mix = music + sfx + vox
if spec.get("rewind"):  # ...then everything before it plays backwards, fast, under the rewind
    _, _, r0, r1, s0, s1, g = spec["rewind"]
    seg = mix[:, int(s0 * RATE) : int(s1 * RATE)][:, ::-1]
    n = int((r1 - r0) * RATE)
    pos = np.linspace(0, seg.shape[1] - 1, n)
    rev = np.vstack([np.interp(pos, np.arange(seg.shape[1]), seg[c]) for c in range(2)])
    put(mix, fade(highpass(rev, 200), 0.05, 0.1), r0, g)
if os.environ.get("STEMS"):
    for nm, x in (("stem-music", music + sfx), ("stem-vox", vox)):
        with wave.open(str(HERE / f"{nm}.wav"), "wb") as w:
            w.setnchannels(2), w.setsampwidth(2), w.setframerate(RATE)
            w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").T.copy().tobytes())
k = np.arange(N)
mix *= np.minimum(1, (N - k) / (1.0 * RATE))
mix = np.tanh(mix / 0.7) * 0.7  # soft-limit stray peaks before loudnorm

with tempfile.TemporaryDirectory() as d:
    raw = str(Path(d) / "raw.wav")
    with wave.open(raw, "wb") as w:
        w.setnchannels(2), w.setsampwidth(2), w.setframerate(RATE)
        w.writeframes((np.clip(mix, -1, 1) * 32767).astype("<i2").T.copy().tobytes())
    meas = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", raw, "-af", "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
        capture_output=True,
        text=True,
    ).stderr
    m = json.loads(meas[meas.rindex("{") : meas.rindex("}") + 1])
    af = (
        f"loudnorm=I=-14:TP=-1.5:LRA=11:linear=true:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
        f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}"
    )
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", raw, "-af", af, "-ar", str(RATE), out], check=True)
print("wrote", out)
