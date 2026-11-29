"""STT fallback: OpenAI on locally VAD-split turns (STT_PROVIDER=openai, or automatic when Sarvam fails).

Per turn: `gpt-transcribe` (OpenAI's current STT model; `keywords` bias names) gives her own words, then
gpt-5.4-mini (reasoning off) translates them into the English pivot. Measured, `whisper-1` translations (the only
OpenAI file model that outputs English; deprecated, shutdown 2027-02-26) often returned romanized Hindi instead
("Mujhe koi accha sa bhajan sunao."), so it isn't used. No partials (captions appear with the final) and no filler
hold: this is the safety net, not the main path.
"""

from __future__ import annotations

import io
import logging
import os
import time
import wave
from array import array
from collections import deque
from collections.abc import AsyncIterator

import httpx
import openai

from core.contracts import Lang, Transcript
from core.latency import mark

from .common import detect_lang

log = logging.getLogger("voice.openai")
FRAME = 3200  # 100 ms at 16 kHz s16le
MIN_VOICED = 3  # frames (300 ms) of voice before a turn counts; shorter blips are dropped


def rms(pcm: bytes) -> float:
    a = array("h", pcm[: len(pcm) & ~1])
    return (sum(x * x for x in a) / len(a)) ** 0.5 if a else 0.0


async def turns(audio: AsyncIterator[bytes], silence_ms: int, min_rms: float) -> AsyncIterator[tuple[bytes, float | None]]:
    """Energy VAD. Yields (turn_pcm, perf time of its last voiced frame) once `silence_ms` of silence follows speech,
    or when `audio` ends. Silence is counted in audio time, so replayed (faster than real time) audio splits the same."""
    buf, turn, pre = b"", bytearray(), deque(maxlen=3)  # 300 ms of pre-roll so the first syllable isn't clipped
    voiced = silent = 0
    last = None
    async for chunk in audio:
        buf += chunk
        while len(buf) >= FRAME:
            f, buf = buf[:FRAME], buf[FRAME:]
            loud = rms(f) >= min_rms
            if not turn and not loud:
                pre.append(f)
                continue
            if not turn:
                turn += b"".join(pre)
                pre.clear()
            turn += f
            if loud:
                voiced, silent, last = voiced + 1, 0, time.perf_counter()
            else:
                silent += 1
            if silent * 100 >= silence_ms:
                if voiced >= MIN_VOICED:
                    yield bytes(turn), last
                turn, voiced, silent = bytearray(), 0, 0
    turn += buf
    if voiced >= MIN_VOICED:
        yield bytes(turn), last


def _wav(pcm: bytes) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(pcm)
    return out.getvalue()


class OpenAISTT:
    name = "openai"

    def __init__(self):
        http = httpx.AsyncClient(timeout=30, limits=httpx.Limits(keepalive_expiry=600))
        self.client = openai.AsyncOpenAI(http_client=http)
        self.model = os.environ.get("OPENAI_STT_MODEL", "gpt-transcribe")
        self.translate_model = os.environ.get("OPENAI_TRANSLATE_MODEL", "gpt-5.4-mini")
        # energy VAD is cruder than Sarvam's (soft syllables read as silence), so give it 200 ms more hangover
        self.silence_ms = int(os.environ.get("STT_SILENCE_MS", "1000")) + 200
        self.min_rms = float(os.environ.get("STT_VAD_RMS", "300"))  # calibration knob: raise it on a noisy mic

    async def stream(
        self, audio: AsyncIterator[bytes], lang: Lang, session: str = "voice", keyterms: list[str] | None = None
    ) -> AsyncIterator[Transcript]:
        kw = [k for k in (keyterms or []) if k and not any(c in k for c in "<>\r\n")][:50]
        async for pcm, last in turns(audio, self.silence_ms, self.min_rms):
            t_end = time.perf_counter()
            if last:
                mark(session, "endpoint", (t_end - last) * 1000, provider="openai", silence_ms=self.silence_ms)
            native, english = await self._recognize(_wav(pcm), lang, kw)
            if last:
                mark(
                    session,
                    "stt_final",
                    (time.perf_counter() - last) * 1000,
                    provider="openai",
                    finalize_ms=round((time.perf_counter() - t_end) * 1000, 1),
                    model=self.model,
                )
            if native or english:
                yield Transcript(text=native or english, final=True, lang=detect_lang(native or english, lang), english=english or native)

    async def _recognize(self, wav: bytes, lang: Lang, kw: list[str]) -> tuple[str, str]:
        iso = lang.split("-")[0]
        langs = {"languages": ["hi", "en"]} if lang == "auto" else {"language": iso}  # auto: Hindi or English
        r = await self.client.audio.transcriptions.create(
            model=self.model, file=("turn.wav", wav, "audio/wav"), **langs, **({"keywords": kw} if kw else {})
        )
        native = r.text.strip()
        if iso == "en" or not native or detect_lang(native, lang) == "en-IN":
            return native, native
        try:
            c = await self.client.chat.completions.create(
                model=self.translate_model,
                reasoning_effort="none",
                max_completion_tokens=200,
                messages=[
                    {
                        "role": "system",
                        "content": "Translate what an elderly Indian mother said to her son into natural "
                        "English. Keep names as they are. Output only the translation.",
                    },
                    {"role": "user", "content": native},
                ],
            )
            return native, c.choices[0].message.content.strip()
        except Exception as e:  # the brain reads Hindi fine; only the English memory suffers
            log.warning("openai translate failed: %s", str(e)[-200:])
            return native, native
