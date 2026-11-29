"""Every sound the story needs from ElevenLabs, cached so a re-run spends no credits:
narration  Hank reads the whole script in ONE take (consistent tone), cut into lines by the returned character timings
dialogue   Amma (Kahani) and Maga (Manav) as text-to-dialogue conversations, cut per line by its voice segments
music      one composed track, section by section to the picture (composition plan); `music 2` makes a second take
sfx        produced accents and ambience beds
captions   vox/lines.js: each line's text, translation and word times (for the one caption bar in story.html)
  ../../server/.venv/bin/python -I gen.py [narration|dialogue|music|sfx|captions ...]   -> vox/<name>.wav, music*.wav, sfx/<name>.wav (48 kHz)
"""

import base64
import hashlib
import json
import re
import subprocess
import sys
import urllib.request
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).parent
ENV = dict(l.split("=", 1) for l in (HERE.parents[1] / ".env").read_text().splitlines() if "=" in l and not l.startswith("#"))
KEY = ENV["ELEVENLABS_API_KEY"].strip().strip('"')
CACHE = HERE / "cache"
HANK, KAHANI, MANAV, SON = (
    "6F5Zhi321D3Oq7v1oNT4",
    "ZthnDvLLxYzM9qeFVSJe",
    "6MoEUz34rbRrmmyxgRm4",
    "alWugLlPyj1LlYQixkjj",
)  # SON: Hemang (v4)

NARRATION = [  # v4: one take, a punchy trailer read; blank lines between give natural pauses
    ("n_rewind", "How did her phone learn to say that?"),
    ("n_one", "She's one of a hundred and forty-nine million Indians over sixty."),
    ("n_built", "Their phones were never built for them."),
    ("n_listens", "So we built one that listens."),
    ("n_son", "Miles away, her son sees her whole day. So when he calls, it's not to check on her. It's just to talk."),
    ("n_last", "Every parent deserves someone who listens."),
]
# v6: the ending, re-read with one more line in its own take ("Mugga" so an American voice says ಮಗ as "muh-guh"; the caption shows "Maga")
NARRATION2 = [
    ("n_last2", "Every parent deserves someone who listens."),
    ("n_maga", "Mugga is that someone."),
]
# v2's conversation (one take, kept: cached) and v3's two new lines for Amma (a second, short take)
DIALOGUE = [
    ("a_hook", KAHANI, "[sighs] बेटा... ये फ़ोन मुझसे नहीं चलता।"),
    ("m_hello", MANAV, "[warmly] तो बस मुझसे बोलिए, माँ।"),
    ("a_bhajan", KAHANI, "भजन लगा दो।"),
    ("m_bhajan", MANAV, "[cheerfully] अभी लगाता हूँ, माँ।"),
    ("m_scam", MANAV, "[urgently] रुको माँ! ये धोखा है। OTP किसी को मत बताना।"),
    ("a_temple", KAHANI, "मुझे मंदिर जाना है, ऑटो बुला दो।"),
    ("m_ride", MANAV, "माँ, मंदिर के लिए ऑटो, लगभग तिरानवे रुपये। बुक कर दूँ?"),
    ("a_haan", KAHANI, "[happily] हाँ, कर दो।"),
    ("m_med", MANAV, "[gently] माँ, रात की दवाई का समय हो गया।"),
    ("a_taken", KAHANI, "हाँ, ले ली।"),
]
DIALOGUE2 = [
    ("a_sms", KAHANI, "[nervously] खाता बंद हो जाएगा? OTP भेज दूँ?"),
    ("a_end", KAHANI, "[warmly] अब ये फ़ोन मुझसे चलता है।"),
]
DIALOGUE3 = [("a_end", KAHANI, "[smiling] अब ये फ़ोन मुझसे चलता है।")]  # replaces DIALOGUE2's a_end (garbled in that take)
DIALOGUE4 = [  # v4: the health question (the real eval pair), her memory, the call home (Amma's arc ends proud)
    ("a_sugar", KAHANI, "[worried] कल रात वाली शुगर की गोली भूल गई थी... आज दो ले लूँ?"),
    ("m_sugar", MANAV, "[gently] माँ, दो गोलियाँ साथ में मत लीजिए। डॉ. शर्मा से पूछ लेते हैं।"),
    ("a_med", KAHANI, "मेरी दवाई कब है?"),
    ("m_med2", MANAV, "रात नौ बजे, खाने के बाद, माँ।"),
    ("s_call", SON, "[warmly] माँ, कैसा रहा दिन?"),
    ("a_call", KAHANI, "[laughing] अरे बेटा, आज तो मैं खुद मंदिर गई... [proudly] और एक फ्रॉड वाले को भी भगा दिया!"),
    ("s_laugh", SON, "[laughs] वाह माँ!"),
]
EN = {  # what the caption bar shows under her Hindi
    "a_sms": "my account will be blocked? should i send the otp?",
    "m_scam": "wait, maa! it's a scam. never tell anyone your otp.",
    "a_hook": "son, i can't work this phone.",
    "m_hello": "then just talk to me, maa.",
    "a_bhajan": "put on my bhajans.",
    "m_bhajan": "putting them on now, maa.",
    "a_temple": "i want to go to the temple. call an auto.",
    "m_ride": "maa, an auto to the temple, about ₹93. shall i book it?",
    "a_haan": "yes, go ahead.",
    "a_end": "now i can work this phone.",
    "a_sugar": "i forgot last night's sugar tablet... should i take two today?",
    "m_sugar": "maa, don't take two together. let's ask dr. sharma.",
    "a_med": "when is my medicine?",
    "m_med2": "nine tonight, after dinner, maa.",
    "s_call": "maa, how was your day?",
    "a_call": "oh beta, today i went to the temple on my own... and i chased off a fraudster too!",
    "s_laugh": "wow, maa!",
}
SHOWN = {
    "m_ride": "माँ, मंदिर के लिए ऑटो, लगभग ₹93। बुक कर दूँ?",
    "n_maga": "Maga is that someone.",
}  # caption text where it reads better than the spoken text
MUSIC = json.loads((HERE / "music-plan.json").read_text()) if (HERE / "music-plan.json").exists() else None
SFX = {  # name: (prompt, seconds)
    "boom": ("Deep cinematic boom impact with a sub-bass drop, trailer hit, clean", 2.5),
    "whoosh": ("Fast clean cinematic whoosh transition, swish past the camera", 0.9),
    "riser": ("Cinematic tension riser building up to a drop, reversed swell, no impact at the end", 3.0),
    "buzz": ("Smartphone vibrating on a wooden table, two short buzzes", 1.4),
    "ping": ("Soft modern phone notification ping, pleasant, clean", 1.0),
    "glitch": ("Short digital glitch stutter, data corruption blip", 0.7),
    "bell": ("Small brass temple bell rung once, soft, warm, ringing out", 2.5),
    "pop": ("Retro pixel game UI pop, soft and satisfying, 8-bit", 0.5),
    "alert": ("Soft warning alert tone, two descending notes, not harsh", 0.9),
    "success": ("Warm success chime, positive and gentle, three rising notes", 1.2),
    "tick": ("Fast digital counter ticking up, numbers rolling, clean UI clicks", 1.6),
    "room": ("Quiet Indian home at night, soft ceiling fan, distant traffic, room tone", 4.0),
    # v3
    "type": ("Thumb typing on a smartphone touchscreen keyboard, three quick soft taps with haptic clicks, close up", 1.5),
    "braam": ("Huge cinematic trailer braam, deep brass blast with a sub boom, dark and powerful, short tail", 3.0),
    "subdrop": ("Deep sub bass drop, cinematic downward sweep, clean, short tail", 2.0),
    "swell": ("Reverse cymbal swell rising into a hit, cinematic, ends abruptly with no impact", 2.0),
    "stopwatch": ("Digital stopwatch running with fast soft ticks, then one crisp click as it stops", 1.5),
    "zoom": ("Deep airy cinematic whoosh as the camera flies forward through a window, fast, smooth", 1.2),
    "dawn": (
        "Early morning inside an Indian home, birds chirping outside the window, very distant temple bell, calm room tone, no music",
        6.0,
    ),
    "office": ("Quiet modern office, soft keyboard typing, air conditioning hum, faint distant chatter, no music", 5.0),
    "street": ("Indian city street at sunset heard from inside a home, distant auto rickshaw horns, soft traffic hum, no music", 6.0),
    "data": ("Soft futuristic data hum, gentle computer processing shimmer, subtle and calm, no music", 5.0),
    "night": ("Peaceful Indian night inside a home, crickets chirping outside, soft ceiling fan, no music", 6.0),
    # v4
    "rewind": ("VHS tape rewinding fast, high pitched squeal and mechanical whir of a cassette deck, vintage", 2.0),
    "ring": ("Smartphone ringtone, soft warm marimba melody, one short cycle", 2.0),
    "sonar": ("Single deep warm heartbeat thump followed by one soft airy sonar ping ringing out", 2.0),
    # v5
    "heartbeat": ("One single deep cinematic heartbeat, a powerful low lub-dub thump, dry, no music", 1.2),
    "slam": ("Short punchy cinematic impact slam for a title card, tight hard transient, deep low end, short tail", 0.8),
    "shimmer": ("Soft magical shimmer of tiny bright chimes spreading outward and rising, gentle and sparkling, no music", 2.0),
    "suck": ("Reverse cinematic whoosh sucking inward, accelerating, ends abruptly", 1.0),
    "burst": ("Bright digital pixel burst, glittery 8-bit sparkle explosion, short", 0.8),
    # v6
    "revswell": ("Short fast reverse cymbal swell sucking inward, rising sharply and ending abruptly, no impact", 0.7),
    "bigdrop": ("Massive deep sub bass drop, an 808 boom sliding down, huge low end, cinematic trailer, short tail", 2.0),
}


def call(path, body, binary=True, tag=""):
    """POST once per distinct request (and tag, for extra takes); the response is cached on disk."""
    CACHE.mkdir(exist_ok=True)
    f = CACHE / (hashlib.sha1((path + json.dumps(body, sort_keys=True) + tag).encode()).hexdigest()[:16] + (".bin" if binary else ".json"))
    if not f.exists():
        req = urllib.request.Request(
            "https://api.elevenlabs.io" + path, json.dumps(body).encode(), {"content-type": "application/json", "xi-api-key": KEY}
        )
        with urllib.request.urlopen(req, timeout=600) as r:
            f.write_bytes(r.read())
        print("  generated", path.split("?")[0], f.stat().st_size, "bytes")
    return f.read_bytes() if binary else json.loads(f.read_text())


def to_wav(src_bytes, out, start=None, end=None, mono=True):
    """Decode (and optionally cut) to 48 kHz wav; cuts get 15 ms fades so they never click."""
    out.parent.mkdir(exist_ok=True)
    af = (
        f"atrim=start={start:.3f}:end={end:.3f},asetpts=PTS-STARTPTS,afade=t=in:d=0.015,afade=t=out:st={max(0, end - start - 0.04):.3f}:d=0.04"
        if start is not None
        else "anull"
    )
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", "pipe:0", "-af", af, "-ar", "48000", *(["-ac", "1"] if mono else ["-ac", "2"]), str(out)],
        input=src_bytes,
        check=True,
    )


def narration(lines=NARRATION):
    text = "\n\n".join(t for _, t in lines)
    r = call(
        f"/v1/text-to-speech/{HANK}/with-timestamps?output_format=mp3_44100_128",
        {
            "text": text,
            "model_id": "eleven_multilingual_v2",
            "voice_settings": {"stability": 0.42, "similarity_boost": 0.85, "style": 0.45, "use_speaker_boost": True, "speed": 1.06},
        },
        binary=False,
    )
    audio, al = base64.b64decode(r["audio_base64"]), r["alignment"]
    starts, ends, pos = al["character_start_times_seconds"], al["character_end_times_seconds"], 0
    spans = []
    for name, t in lines:
        i = text.index(t, pos)
        pos = i + len(t)
        spans.append((name, starts[i], ends[pos - 1]))
    for k, (name, a, b) in enumerate(spans):
        nxt = spans[k + 1][1] if k + 1 < len(spans) else b + 1
        to_wav(audio, HERE / "vox" / f"{name}.wav", max(0, a - 0.06), min(b + 0.22, nxt - 0.03))
    print("narration:", ", ".join(f"{n} {b - a:.2f}s" for n, a, b in spans))


def narration2():
    narration(NARRATION2)


def converse(lines):
    """One text-to-dialogue take, cut per line; the segment times can be off by ~0.5 s, so each edge snaps to the nearest real silence."""
    r = call(
        "/v1/text-to-dialogue/with-timestamps?output_format=mp3_44100_128",
        {"inputs": [{"text": t, "voice_id": v} for _, v, t in lines], "model_id": "eleven_v3"},
        binary=False,
    )
    audio = base64.b64decode(r["audio_base64"])
    by = {}
    for s in r["voice_segments"]:  # a line may come back as several segments: take its whole span
        a, b = by.get(s["dialogue_input_index"], (1e9, 0))
        by[s["dialogue_input_index"]] = (min(a, s["start_time_seconds"]), max(b, s["end_time_seconds"]))
    x = (
        np.frombuffer(
            subprocess.run(
                ["ffmpeg", "-v", "error", "-i", "pipe:0", "-f", "s16le", "-ac", "1", "-ar", "48000", "-"],
                input=audio,
                capture_output=True,
                check=True,
            ).stdout,
            "<i2",
        )
        / 32768
    )
    hop = 480
    quiet = 20 * np.log10(np.sqrt(np.mean(x[: len(x) // hop * hop].reshape(-1, hop) ** 2, axis=1)) + 1e-9) < -45
    runs, j = [], 0
    while j < len(quiet):
        k = j
        while k < len(quiet) and quiet[k] == quiet[j]:
            k += 1
        if quiet[j] and k - j >= 8:
            runs.append((j * hop / 48000, k * hop / 48000))
        j = k
    near = lambda t: min(runs, key=lambda r: 0 if r[0] <= t <= r[1] else min(abs(r[0] - t), abs(r[1] - t)), default=None)
    out = []
    for i, (a, b) in sorted(by.items(), key=lambda kv: kv[1][0]):
        ra, rb = near(a), near(b)
        a, b = (ra[1] if ra and abs(ra[1] - a) < 0.9 else a), (rb[0] if rb and abs(rb[0] - b) < 0.9 else b)
        to_wav(audio, HERE / "vox" / f"{lines[i][0]}.wav", max(0, a - 0.05), b + 0.12)
        out.append(f"{lines[i][0]} {b - a:.2f}s")
    print("dialogue:", ", ".join(out))


def dialogue():
    converse(DIALOGUE)
    converse(DIALOGUE2)
    converse(DIALOGUE3)
    converse(DIALOGUE4)


def music(take="1", name="music"):
    """music-plan.json -> music[N].wav (the tension cue: take B1), music-plan-theme.json -> music-theme[N].wav (the main theme, from the drop)"""
    plan = json.loads((HERE / f"{name}-plan.json".replace("music-music", "music")).read_text()) if name != "music" else MUSIC
    audio = call(
        "/v1/music?output_format=mp3_44100_128",
        {"composition_plan": plan, "respect_sections_durations": True},
        tag="" if take == "1" else f"take{take}",
    )
    out = HERE / f"{name}{'' if take == '1' else take}.wav"
    to_wav(audio, out, mono=False)
    print(
        "music:",
        out.name,
        subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)], capture_output=True, text=True
        ).stdout.strip(),
        "s",
    )


def sfx():
    for name, (prompt, secs) in SFX.items():
        to_wav(
            call("/v1/sound-generation?output_format=mp3_44100_128", {"text": prompt, "duration_seconds": secs, "prompt_influence": 0.5}),
            HERE / "sfx" / f"{name}.wav",
            mono=False,
        )
    print("sfx:", ", ".join(SFX))


def captions():
    """vox/lines.js: per line its length, where the speech sits in the cut, and each word's reveal time (spread by characters over the speech)."""
    text = {n: t for n, t in NARRATION + NARRATION2} | {n: t for n, _, t in DIALOGUE + DIALOGUE2 + DIALOGUE3 + DIALOGUE4}
    out = {}
    for f in sorted((HERE / "vox").glob("*.wav")):
        name = f.stem
        if name not in text:
            continue
        with wave.open(str(f)) as w:
            x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(float) / 32768
        rms = np.sqrt((x[: len(x) // 480 * 480].reshape(-1, 480) ** 2).mean(axis=1))
        on = np.nonzero(rms > rms.max() * 0.08)[0]
        a, b = on[0] / 100, (on[-1] + 1) / 100
        shown = SHOWN.get(name, re.sub(r"\[[^\]]*\]\s*", "", text[name]))
        words = shown.split()
        cum = np.cumsum([0] + [len(wd) + 1 for wd in words])
        out[name] = {
            "d": round(len(x) / 48000, 3),
            "a": round(a, 3),
            "b": round(b, 3),
            "en": EN.get(name, ""),
            "words": [[wd, round(a + (b - a) * cum[i] / cum[-1], 3)] for i, wd in enumerate(words)],
        }
    (HERE / "vox" / "lines.js").write_text("window.LINES = " + json.dumps(out, ensure_ascii=False, indent=0) + ";\n")
    print("captions:", ", ".join(f"{n} {v['d']:.2f}s" for n, v in out.items()))


for part in sys.argv[1:] or ["narration", "dialogue", "sfx", "captions"]:
    if part.startswith("cue:"):  # cue:<name> -> music-<name>-plan.json -> music-<name>.wav
        music("1", "music-" + part[4:])
    elif part.startswith("theme"):
        music(part[5:] or "1", "music-theme")
    elif part.startswith("music"):
        music(part[5:] or "1")
    else:
        globals()[part]()
