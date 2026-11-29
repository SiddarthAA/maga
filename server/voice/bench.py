"""Live voice measurements (spends a little Sarvam credit; Polly makes the clips).

    cd server && [STT_PROVIDER=openai] uv run --env-file ../.env python -m voice.bench stt [--keyterms] [c01 c05 ...]
    cd server && uv run --env-file ../.env python -m voice.bench tts [--fresh]
Clips are synthesized once with Polly (Kajal, hi-IN, 16 kHz) into server/data/voice_clips/ and reused.
"""

from __future__ import annotations

import asyncio
import difflib
import re
import statistics
import sys
import time
from pathlib import Path

from .common import LOUD, peak

CLIPS = Path(__file__).resolve().parents[1] / "data/voice_clips"
KEYTERMS = ["Ravi", "Priya", "Dr. Sharma", "Metformin", "OTP", "bhajan"]
# id, Polly SSML body, English keywords that must survive the pivot ("a|b" = either), expected finals
SET = [
    ("c01", "रवि को फ़ोन लगाओ।", ["ravi", "call"], 1),
    ("c02", "प्रिया का फ़ोन आया था क्या?", ["priya", "call"], 1),
    ("c03", "मैंने अपनी शुगर की दवाई, Metformin, खा ली है।", ["metformin", "sugar|diabet"], 1),
    ("c04", "Dr. Sharma के साथ मेरी appointment कब है?", ["sharma", "appointment"], 1),
    ("c05", "मुझे कोई अच्छा सा भजन सुनाओ।", ["bhajan|devotional"], 1),
    ("c06", "बेटा, मेरा चश्मा कहाँ रखा है, याद नहीं आ रहा।", ["glasses|spectacles"], 1),
    ("c07", "रवि को बोलो कि कल सुबह आ जाए।", ["ravi", "tomorrow", "morning"], 1),
    ("c08", 'आज मैंने <break time="900ms"/> सुबह वाली गोली नहीं खाई।', ["morning", "pill|tablet|medicine"], 1),
    ("c09", "बैंक से फ़ोन आया था, OTP माँग रहे थे।", ["bank", "otp"], 1),
    ("c10", 'प्रिया से कहना कि और <break time="1400ms"/> दूध भी ले आए।', ["priya", "milk"], 1),
]
TAIL_S = 2.5  # trailing silence so the server VAD can endpoint


def clip(cid: str, ssml: str) -> bytes:
    path = CLIPS / f"{cid}.pcm"
    if not path.exists():
        import boto3

        CLIPS.mkdir(parents=True, exist_ok=True)
        r = boto3.client("polly", region_name="us-west-2").synthesize_speech(
            Text=f"<speak>{ssml}</speak>",
            TextType="ssml",
            VoiceId="Kajal",
            Engine="neural",
            LanguageCode="hi-IN",
            OutputFormat="pcm",
            SampleRate="16000",
        )
        path.write_bytes(b"\0" * 9600 + r["AudioStream"].read() + b"\0" * int(32000 * TAIL_S))
    return path.read_bytes()


def plain(ssml: str) -> str:
    return re.sub(r"<[^>]+>", "", ssml)


def norm(s: str) -> str:
    return " ".join(re.sub(r"[^\wऀ-ॿ]", " ", s.lower()).split())


async def run_stt(keyterms: bool, only: list[str]):
    from . import make_stt

    stt, rows = make_stt(), []
    for cid, ssml, keys, want in SET:
        if only and cid not in only:
            continue
        pcm = clip(cid, ssml)
        last = max(i for i in range(0, len(pcm), 320) if peak(pcm[i : i + 320]) >= LOUD)
        first = min(i for i in range(0, len(pcm), 320) if peak(pcm[i : i + 320]) >= LOUD)
        t0 = time.perf_counter() + 0.05
        speech_on, speech_off = t0 + first / 32000, t0 + last / 32000

        async def paced():  # real time: one 100 ms frame per 100 ms
            for k, i in enumerate(range(0, len(pcm), 3200)):
                await asyncio.sleep(max(0, t0 + k * 0.1 - time.perf_counter()))
                yield pcm[i : i + 3200]

        fp, finals = None, []
        async for t in stt.stream(paced(), "hi-IN", session=f"bench-{cid}", keyterms=KEYTERMS if keyterms else None):
            now = time.perf_counter()
            if not t.final and fp is None:
                fp = (now - speech_on) * 1000
            if t.final:
                finals.append((t, (now - speech_off) * 1000))
        nat = " ".join(f.text for f, _ in finals)
        eng = " ".join(f.english or "" for f, _ in finals)
        hits = sum(any(k in eng.lower() for k in key.split("|")) for key in keys)
        rows.append(
            dict(
                id=cid,
                first_partial=fp,
                final=finals[0][1] if finals else None,
                n_finals=len(finals),
                want=want,
                sim=difflib.SequenceMatcher(None, norm(plain(ssml)), norm(nat)).ratio(),
                hits=hits,
                keys=len(keys),
                native=nat,
                english=eng,
            )
        )
        r = rows[-1]
        print(
            f"{cid} first_partial={r['first_partial'] or -1:.0f}ms final_after_speech={r['final'] or -1:.0f}ms "
            f"finals={r['n_finals']}/{want} sim={r['sim']:.2f} keys={hits}/{len(keys)}\n   hi: {nat}\n   en: {eng}"
        )
    fps = [r["first_partial"] for r in rows if r["first_partial"]]
    fin = [r["final"] for r in rows if r["final"] and r["n_finals"] == 1 and r["id"] not in ("c10",)]
    print(
        f"\nSTT keyterms={keyterms}: first partial p50 {statistics.median(fps or [0]):.0f} ms; "
        f"final after end of speech p50 {statistics.median(fin):.0f} ms (max {max(fin):.0f}); "
        f"native similarity mean {statistics.mean(r['sim'] for r in rows):.2f}; "
        f"English keywords {sum(r['hits'] for r in rows)}/{sum(r['keys'] for r in rows)}; "
        f"turns not split {sum(r['n_finals'] == r['want'] for r in rows)}/{len(rows)}"
    )


REPLIES = [
    "हाँ माँ, रवि को फ़ोन लगा रहा हूँ। एक सेकंड रुको।",
    "माँ, आज रात की Metformin अभी बाकी है। खाना खाने के बाद ले लेना।",
    "Dr. Sharma के साथ आपकी appointment कल सुबह दस बजे है। मैं आपको याद दिला दूँगा।",
    "ये मैसेज धोखा लग रहा है, माँ। किसी को भी OTP मत बताना।",
    "अच्छा माँ, भजन लगा देता हूँ। आराम से सुनो।",
]


async def llm_like(text: str):  # ~4-char tokens every 25 ms, like a streaming LLM
    for i in range(0, len(text), 4):
        await asyncio.sleep(0.025)
        yield text[i : i + 4]


async def run_tts(fresh: bool):
    from . import common, make_tts

    if fresh:  # measure the API again without spending the shared cache
        import tempfile

        common.CACHE = Path(tempfile.mkdtemp())
    tts = make_tts()
    await tts.warm("hi-IN")
    for label in ("first run (API)", "second run (cache)"):
        fb, tot = [], []
        for i, r in enumerate(REPLIES):
            t0, first, n = time.perf_counter(), None, 0
            async for pcm in tts.stream(llm_like(r), "hi-IN", None, session=f"bench-tts{i}"):
                first = first or (time.perf_counter() - t0) * 1000
                n += len(pcm)
            fb.append(first)
            tot.append((time.perf_counter() - t0) * 1000)
            print(f"  {label} #{i}: first audio {first:.0f} ms after first token, {n / 32000:.1f} s audio, done {tot[-1]:.0f} ms")
        print(f"TTS {label}: first audio after first LLM token p50 {statistics.median(fb):.0f} ms (min {min(fb):.0f}, max {max(fb):.0f})")
    ts = []
    for _ in range(20):
        t = time.perf_counter()
        pcm = await tts.ack("hi-IN")
        ts.append((time.perf_counter() - t) * 1000)
    print(f"ack cache hit p50 {statistics.median(ts):.2f} ms (max {max(ts):.2f}), {len(pcm) / 32000:.1f} s clip")


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "stt"
    only = [a for a in sys.argv[2:] if not a.startswith("--")]  # e.g. c01 c05
    asyncio.run(run_stt("--keyterms" in sys.argv, only) if what == "stt" else run_tts("--fresh" in sys.argv))
