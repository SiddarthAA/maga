"""Sarvam voice chain (DECISIONS #10).

STT: realtime WebSocket `/speech-to-text-realtime/ws`, saaras:v4, mode=translate. Partials stream her own words
(captions); the final of each utterance is the English pivot. Server VAD endpoints the turn after
STT_SILENCE_MS of silence; a turn ending on a filler ("aur...", "toh...") is held STT_FILLER_HOLD_MS more and
merged with what she says next, so a slow speaker isn't cut off mid-thought.

TTS: bulbul HTTP stream (`/text-to-speech/stream`), raw 16 kHz s16le PCM, one request per clause, cached on disk.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import random
import time
from contextlib import AsyncExitStack, aclosing
from typing import AsyncIterator

import httpx
from sarvamai import AsyncSarvamAI
from sarvamai.types.realtime_audio_input import RealtimeAudioInput
from sarvamai.types.realtime_end import RealtimeEnd
from sarvamai.types.realtime_ping import RealtimePing

from core.contracts import Lang, Transcript
from core.latency import mark

from .common import ACKS, LOUD, cache_path, ends_with_filler, peak, split_clauses

log = logging.getLogger("voice.sarvam")
CHUNK = 3200       # 100 ms at 16 kHz s16le: Sarvam's recommended frame
PAIR_GRACE = 0.4   # s to wait for the second socket's final before using what we have


def _client() -> AsyncSarvamAI:
    # long keepalive: httpx's default 5 s drops the TLS connection between turns (~150 ms back on every reply)
    http = httpx.AsyncClient(timeout=30, limits=httpx.Limits(keepalive_expiry=600))
    return AsyncSarvamAI(api_subscription_key=os.environ["SARVAM_API_KEY"], httpx_client=http)


class SarvamSTT:
    """Two realtime sockets get the same audio: mode=translate gives the English pivot, mode=transcribe gives her own
    words (partials for live captions, a clean final for the caption). Translate-mode partials are always native
    script, but its last partial is rough ("फोन लगाओ फोन लगाओ"), hence the second socket (STT is ₹0.49/min each)."""

    def __init__(self):
        self.client = _client()
        self.silence_ms = int(os.environ.get("STT_SILENCE_MS", "1000"))   # end-of-turn silence (server VAD)
        self.hold_ms = int(os.environ.get("STT_FILLER_HOLD_MS", "1500"))  # extra wait after a trailing filler
        self.stream_type = os.environ.get("STT_STREAM_TYPE", "fast")

    async def stream(self, audio: AsyncIterator[bytes], lang: Lang, session: str = "voice",
                     keyterms: list[str] | None = None) -> AsyncIterator[Transcript]:
        """16 kHz mono s16le in; partials (her words) and one final per turn (her words + English) out.
        Runs for as long as `audio` yields; ending the iterator finalizes the last turn. `keyterms`: names and
        medicines to bias recognition (up to 50)."""
        t = {"voice": None, "last_voice": None, "end": None, "partial": False, "sent": time.monotonic()}
        q: asyncio.Queue = asyncio.Queue()
        kw = dict(language_code=lang, model="saaras:v4", stream_type=self.stream_type, encoding="linear16",
                  sample_rate="16000", silence_duration_ms=str(self.silence_ms),
                  keyterms=json.dumps(keyterms[:50], ensure_ascii=False) if keyterms else None)
        connect = self.client.speech_to_text_realtime_streaming.connect
        async with AsyncExitStack() as stack:  # open both sockets in parallel (~300 ms handshake each)
            en, hi = both = await asyncio.gather(*(stack.enter_async_context(connect(mode=m, **kw))
                                                   for m in ("translate", "transcribe")))

            async def push(pcm: bytes):
                now = time.perf_counter()
                if peak(pcm) >= LOUD:
                    t["voice"] = t["voice"] or now
                    t["last_voice"] = now
                msg = RealtimeAudioInput(audio=base64.b64encode(pcm).decode())
                await asyncio.gather(*(ws.send_realtime_audio_input(msg) for ws in both))
                t["sent"] = time.monotonic()

            async def send():
                buf = b""
                async for chunk in audio:
                    buf += chunk
                    while len(buf) >= CHUNK:
                        await push(buf[:CHUNK])
                        buf = buf[CHUNK:]
                if buf:
                    await push(buf)
                await asyncio.gather(*(ws.send_realtime_end(RealtimeEnd()) for ws in both))

            async def recv(tag, ws):
                try:
                    async for m in ws:
                        await q.put((tag, m))
                        if getattr(m, "event", None) == "session.end":  # the server doesn't close the socket itself
                            break
                finally:
                    await q.put((tag, None))

            async def keepalive():  # the server closes after 60 s without audio (e.g. mic paused during TTS)
                while True:
                    await asyncio.sleep(20)
                    if time.monotonic() - t["sent"] > 20:
                        await asyncio.gather(*(ws.send_realtime_ping(RealtimePing()) for ws in both))

            tasks = [asyncio.create_task(c) for c in (send(), recv("en", en), recv("hi", hi), keepalive())]
            finals: dict[str, dict[int, str]] = {"en": {}, "hi": {}}
            seen: dict[int, float] = {}            # utterance_idx -> when its first final arrived
            held, held_until, merging = None, 0.0, False   # a turn that ended on a filler ("aur...")
            partial, live = "", 2
            try:
                while True:
                    now = time.perf_counter()
                    due = [s + PAIR_GRACE for s in seen.values()] + ([held_until] if held and not merging else [])
                    try:
                        tag, m = await asyncio.wait_for(q.get(), max(0, min(due) - now) if due else None)
                    except TimeoutError:
                        tag = m = None
                    ev = getattr(m, "event", None)
                    if tag and m is None:
                        live -= 1
                    elif ev == "transcript.partial" and tag == "hi" and m.text:
                        if not t["partial"] and t["voice"]:
                            mark(session, "stt_first_partial", (time.perf_counter() - t["voice"]) * 1000, provider="sarvam")
                        t["partial"], partial, merging = True, m.text, held is not None
                        yield Transcript(text=_join(held and held[0], partial), final=False, lang=lang)
                    elif ev == "vad.speech_end" and tag == "en":
                        t["end"] = time.perf_counter()
                        if t["last_voice"]:
                            mark(session, "endpoint", (t["end"] - t["last_voice"]) * 1000, provider="sarvam",
                                 silence_ms=self.silence_ms)
                    elif ev == "transcript.final":
                        finals[tag][m.utterance_idx] = m.text
                        seen.setdefault(m.utterance_idx, time.perf_counter())
                    elif ev == "error":
                        log.warning("sarvam stt %s: %s", m.code, m.message)
                        if m.is_fatal:
                            raise RuntimeError(f"sarvam stt {m.code}: {m.message}")
                    now = time.perf_counter()
                    for idx in sorted(seen):       # a turn is done when both sockets finalized it (or grace ran out)
                        if not (idx in finals["en"] and idx in finals["hi"]) and now < seen[idx] + PAIR_GRACE and live:
                            continue
                        del seen[idx]
                        nat = finals["hi"].pop(idx, None) or partial
                        eng = finals["en"].pop(idx, None) or nat
                        nat, eng = _join(held and held[0], nat), _join(held and held[1], eng)
                        held, merging, partial = None, False, ""
                        if ends_with_filler(nat) and self.hold_ms:
                            held, held_until = (nat, eng), now + self.hold_ms / 1000
                            t.update(voice=None, partial=False)
                        else:
                            yield self._final(session, lang, nat, eng, t)
                    if held and not seen and (not live or (not merging and now >= held_until)):
                        yield self._final(session, lang, *held, t, held=True)
                        held = None
                    if not live and not seen and not held:
                        break
                if tasks[0].done() and not tasks[0].cancelled() and tasks[0].exception():
                    raise tasks[0].exception()     # a failed sender (bad audio iterator)
            finally:
                for task in tasks:
                    task.cancel()

    @staticmethod
    def _final(session, lang, native, english, t, held=False) -> Transcript:
        now = time.perf_counter()
        if t["last_voice"]:
            mark(session, "stt_final", (now - t["last_voice"]) * 1000, provider="sarvam",
                 finalize_ms=round((now - t["end"]) * 1000, 1) if t["end"] else None, held=held)
        t.update(voice=None, last_voice=None, end=None, partial=False)
        return Transcript(text=native, final=True, lang=lang, english=english)


def _join(a: str | None, b: str) -> str:
    return f"{a} {b}".strip() if a else b


class SarvamTTS:
    def __init__(self):
        self.client = _client()
        self.model = os.environ.get("TTS_MODEL", "bulbul:v4-flash")
        self.voice = os.environ.get("TTS_VOICE", "shubh_enhi_companion")
        self.pace = float(os.environ.get("TTS_PACE", "1.0"))  # calibration knob: slower can help elderly ears

    async def stream(self, text: AsyncIterator[str], lang: Lang, voice: str | None = None,
                     session: str = "voice") -> AsyncIterator[bytes]:
        """LLM text chunks in; 16 kHz mono s16le PCM out. Text is drained eagerly (so the caller's LLM stream and
        tool calls aren't held up) and spoken clause by clause; the first clause goes out as soon as it's complete."""
        voice = voice or self.voice
        q: asyncio.Queue = asyncio.Queue()

        async def drain():
            try:
                async for clause in split_clauses(text):
                    await q.put((clause, time.perf_counter()))
            finally:
                await q.put(None)

        task = asyncio.create_task(drain())
        first = True
        try:
            while (item := await q.get()) is not None:
                clause, t0 = item
                async with aclosing(self._synth(clause, lang, voice)) as audio:  # barge-in closes the HTTP stream
                    async for pcm in audio:
                        if first:
                            mark(session, "tts_first_byte", (time.perf_counter() - t0) * 1000, provider="sarvam",
                                 model=self.model, chars=len(clause))
                            first = False
                        yield pcm
            await task  # re-raise if the text iterator failed
        finally:
            task.cancel()

    async def _synth(self, text: str, lang: Lang, voice: str) -> AsyncIterator[bytes]:
        path = cache_path("sarvam", self.model, voice, lang, self.pace, text)
        if path.exists():
            yield path.read_bytes()
            return
        out, carry = bytearray(), b""
        async with aclosing(self.client.text_to_speech.convert_stream(
            text=text, language_code=lang, speaker=voice, model=self.model, pace=self.pace,
            speech_sample_rate=16000, output_audio_codec="linear16",
        )) as chunks:
            async for b in chunks:
                b, carry = _even(carry + b)
                if b:
                    out += b
                    yield b
        path.write_bytes(bytes(out))  # only reached when the clause synthesized completely

    async def ack(self, lang: Lang = "hi-IN", text: str | None = None) -> bytes:
        """A short acknowledgement ('haan maa') as PCM. Instant (disk cache) once `warm()` ran."""
        text = text or random.choice(ACKS.get(lang, ACKS["hi-IN"]))
        return b"".join([b async for b in self._synth(text, lang, self.voice)])

    async def warm(self, lang: Lang = "hi-IN", phrases: list[str] | None = None) -> None:
        """Open the TLS connection and pre-synthesize the acknowledgements (one API call each the first time ever,
        free afterwards). Call once at startup."""
        await self.client._client_wrapper.httpx_client.httpx_client.get("https://api.sarvam.ai/")  # 404, warms TLS
        for p in phrases or ACKS.get(lang, []):
            await self.ack(lang, p)


def _even(b: bytes) -> tuple[bytes, bytes]:
    """Keep chunks sample-aligned: HTTP chunks can split a 2-byte sample."""
    return (b, b"") if len(b) % 2 == 0 else (b[:-1], b[-1:])
