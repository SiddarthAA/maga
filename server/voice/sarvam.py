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

from .common import LOUD, ClauseTTS, detect_lang, ends_with_filler, peak, stt_lang

log = logging.getLogger("voice.sarvam")
CHUNK = 3200       # 100 ms at 16 kHz s16le: Sarvam's recommended frame
PAIR_WAIT = 1.5    # s to wait for the other socket's final; a partial is never used as the final text
CONNECT_TIMEOUT = 3.0  # s for both handshakes; a hung Sarvam fails over to OpenAI instead of stalling 10 s


def _client() -> AsyncSarvamAI:
    # long keepalive: httpx's default 5 s drops the TLS connection between turns (~150 ms back on every reply)
    http = httpx.AsyncClient(timeout=30, limits=httpx.Limits(keepalive_expiry=600))
    return AsyncSarvamAI(api_subscription_key=os.environ["SARVAM_API_KEY"], httpx_client=http)


class SarvamSTT:
    """Two realtime sockets get the same audio: mode=translate gives the English pivot, mode=codemix gives her own
    words (Hindi in Devanagari, English in Latin, so the turn's language can be read off it; DECISIONS #35) (partials for live captions, a clean final for the caption). Translate-mode partials are always native
    script, but its last partial is rough ("फोन लगाओ फोन लगाओ"), hence the second socket (STT is ₹0.49/min each).
    Partials are a sliding-window re-decode: once VAD hears the end of speech they drop the first words and repeat the
    last ("को फ़ोन लगाओ लगाओ"), so those late partials are not forwarded and never become the final text."""

    def __init__(self):
        self.client = _client()
        self.silence_ms = int(os.environ.get("STT_SILENCE_MS", "1000"))   # end-of-turn silence (server VAD)
        self.hold_ms = int(os.environ.get("STT_FILLER_HOLD_MS", "1500"))  # extra wait after a trailing filler
        self.stream_type = os.environ.get("STT_STREAM_TYPE", "fast")
        self.fallback = None
        if os.environ.get("STT_FALLBACK", "openai") == "openai" and os.environ.get("OPENAI_API_KEY"):
            from .openai_stt import OpenAISTT
            self.fallback = OpenAISTT()

    async def stream(self, audio: AsyncIterator[bytes], lang: Lang, session: str = "voice",
                     keyterms: list[str] | None = None) -> AsyncIterator[Transcript]:
        """16 kHz mono s16le in; partials (her words) and one final per turn (her words + English) out.
        Runs for as long as `audio` yields; ending the iterator finalizes the last turn. `keyterms`: names and
        medicines to bias recognition (up to 50). If Sarvam fails to connect or errors mid-turn, the current turn's
        audio is replayed into the OpenAI fallback, which handles the rest of the stream."""
        src: asyncio.Queue = asyncio.Queue()
        turn = bytearray()               # audio since the last final, replayed on failover

        async def reader():              # the only consumer of `audio`, so a failover never cancels it mid-read
            try:
                async for c in audio:
                    await src.put(c)
            finally:
                await src.put(None)

        eof = False

        async def chunks(replay: bool):
            nonlocal eof
            if replay and turn:
                yield bytes(turn)
            while not eof:
                if (c := await src.get()) is None:
                    eof = True
                    break
                if not replay:           # the fallback doesn't need a replay buffer
                    turn.extend(c)
                yield c

        task = asyncio.create_task(reader())
        try:
            try:
                async with aclosing(self._stream(chunks(False), lang, session, keyterms, turn)) as out:
                    async for tr in out:
                        yield tr
            except Exception as e:
                if not self.fallback:
                    raise
                err = f"{type(e).__name__}: {e}"[-200:]
                log.warning("sarvam stt failed (%s); OpenAI takes over", err)
                mark(session, "stt_failover", 0, provider="sarvam", to="openai", error=err)
                async for tr in self.fallback.stream(chunks(True), lang, session, keyterms):
                    yield tr
        finally:
            task.cancel()

    async def _stream(self, audio, lang, session, keyterms, turn) -> AsyncIterator[Transcript]:
        t = {"voice": None, "last_voice": None, "end": None, "partial": False, "sent": time.monotonic(), "turn": turn,
             "eos": False}
        q: asyncio.Queue = asyncio.Queue()
        kw = dict(language_code=stt_lang(lang), model="saaras:v4", stream_type=self.stream_type, encoding="linear16",
                  sample_rate="16000", silence_duration_ms=str(self.silence_ms),
                  keyterms=json.dumps(keyterms[:50], ensure_ascii=False) if keyterms else None)
        connect = self.client.speech_to_text_realtime_streaming.connect
        async with AsyncExitStack() as stack:  # open both sockets in parallel (~300 ms handshake each)
            async with asyncio.timeout(CONNECT_TIMEOUT):
                en, hi = both = await asyncio.gather(*(stack.enter_async_context(connect(mode=m, **kw))
                                                       for m in ("translate", "codemix")))

            async def push(pcm: bytes):
                now = time.perf_counter()
                if peak(pcm) >= LOUD:
                    t["voice"] = t["voice"] or now
                    t["last_voice"] = now
                msg = RealtimeAudioInput(audio=base64.b64encode(pcm).decode())
                await asyncio.gather(*(ws.send_realtime_audio_input(msg) for ws in both))
                t["sent"] = time.monotonic()

            async def send():
                try:
                    buf = b""
                    async for chunk in audio:
                        buf += chunk
                        while len(buf) >= CHUNK:
                            await push(buf[:CHUNK])
                            buf = buf[CHUNK:]
                    if buf:
                        await push(buf)
                    t["eos"] = True
                    await asyncio.gather(*(ws.send_realtime_end(RealtimeEnd()) for ws in both))
                except Exception as e:     # socket died under us: fail the stream (-> failover)
                    await q.put(("send", e))

            async def recv(tag, ws):
                ended = False
                try:
                    async for m in ws:
                        await q.put((tag, m))
                        if getattr(m, "event", None) == "session.end":  # the server doesn't close the socket itself
                            ended = True
                            break
                except Exception as e:
                    await q.put((tag, e))
                finally:
                    await q.put((tag, None if ended else ConnectionError(f"sarvam {tag} socket closed early")))

            async def keepalive():  # the server closes after 60 s without audio (e.g. mic paused during TTS)
                while True:
                    await asyncio.sleep(20)
                    if time.monotonic() - t["sent"] > 20:
                        await asyncio.gather(*(ws.send_realtime_ping(RealtimePing()) for ws in both))

            tasks = [asyncio.create_task(c) for c in (send(), recv("en", en), recv("hi", hi), keepalive())]
            finals: dict[str, dict[int, str]] = {"en": {}, "hi": {}}
            seen: dict[int, float] = {}            # utterance_idx -> when its first final arrived
            done: set[int] = set()                 # utterances already emitted (a late final must not re-emit)
            settled: set[int] = set()              # utterances whose speech ended on the caption socket
            held, held_until, merging = None, 0.0, False   # a turn that ended on a filler ("aur...")
            partial, live = "", 2
            try:
                while True:
                    now = time.perf_counter()
                    due = [s + PAIR_WAIT for s in seen.values()] + ([held_until] if held and not merging else [])
                    try:
                        tag, m = await asyncio.wait_for(q.get(), max(0, min(due) - now) if due else None)
                    except TimeoutError:
                        tag = m = None
                    ev = getattr(m, "event", None)
                    if isinstance(m, Exception):
                        raise m
                    if tag and m is None:
                        live -= 1
                    elif ev == "transcript.partial" and tag == "hi" and m.text and not t["eos"] \
                            and m.utterance_idx not in settled and m.utterance_idx not in done \
                            and len(m.text) >= len(partial):   # a shorter re-decode would make the caption flicker back
                        if not t["partial"] and t["voice"]:
                            mark(session, "stt_first_partial", (time.perf_counter() - t["voice"]) * 1000, provider="sarvam")
                        t["partial"], partial, merging = True, m.text, held is not None
                        yield Transcript(text=_join(held and held[0], partial), final=False, lang=stt_lang(lang))
                    elif ev == "vad.speech_end" and tag == "hi":
                        settled.add(m.utterance_idx)
                    elif ev == "vad.speech_end" and tag == "en":
                        t["end"] = time.perf_counter()
                        if t["last_voice"]:
                            mark(session, "endpoint", (t["end"] - t["last_voice"]) * 1000, provider="sarvam",
                                 silence_ms=self.silence_ms)
                    elif ev == "transcript.final" and m.utterance_idx not in done:
                        finals[tag][m.utterance_idx] = m.text.strip()
                        seen.setdefault(m.utterance_idx, time.perf_counter())
                    elif ev == "error":
                        log.warning("sarvam stt %s: %s", m.code, m.message)
                        if m.is_fatal:
                            raise RuntimeError(f"sarvam stt {m.code}: {m.message}")
                    now = time.perf_counter()
                    for idx in sorted(seen):       # a turn is done when both sockets finalized it (or the wait ran out)
                        if not (idx in finals["en"] and idx in finals["hi"]) and now < seen[idx] + PAIR_WAIT and live:
                            continue
                        del seen[idx]
                        done.add(idx)
                        nat, eng = finals["hi"].pop(idx, ""), finals["en"].pop(idx, "")
                        if not nat:                # no caption final: English beats a garbled partial
                            log.warning("sarvam stt: no transcribe final for utterance %s", idx)
                        nat, eng = nat or eng, eng or nat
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
        t["turn"].clear()  # ponytail: also drops the next turn's first ~1 s if she resumed before this final
        return Transcript(text=native, final=True, lang=detect_lang(native, lang), english=english)


def _join(a: str | None, b: str) -> str:
    return f"{a} {b}".strip() if a else b


class SarvamTTS(ClauseTTS):
    name = "sarvam"

    def __init__(self):
        self.client = _client()
        self.model = os.environ.get("TTS_MODEL", "bulbul:v4-flash")
        # voice lab (context/research/voice-lab.md): shubh_enhi_companion sounded breathy to Sid; rahul_hi_conversational
        # at temperature 0.3 won the side-by-side son final. TTS_VOICE=kavya_hi_conversational TTS_PACE=1.0 for the daughter.
        self.voice = os.environ.get("TTS_VOICE", "rahul_hi_conversational")
        self.pace = float(os.environ.get("TTS_PACE", "0.9"))  # calibration knob: slower can help elderly ears
        self.temperature = float(os.environ.get("TTS_TEMPERATURE", "0.3"))
        if os.environ.get("TTS_FALLBACK", "aws") == "aws":   # a failed Sarvam clause is spoken by Polly instead
            from .aws import PollyTTS
            self.fallback = PollyTTS()

    async def _api(self, text: str, lang: Lang, voice: str) -> AsyncIterator[bytes]:
        carry = b""
        async with aclosing(self.client.text_to_speech.convert_stream(
            text=text, language_code=lang, speaker=voice, model=self.model, pace=self.pace,
            temperature=self.temperature, speech_sample_rate=16000, output_audio_codec="linear16",
        )) as chunks:
            async for b in chunks:
                b, carry = _even(carry + b)
                if b:
                    yield b

    async def warm(self, lang: Lang = "hi-IN", phrases: list[str] | None = None) -> None:
        await self.client._client_wrapper.httpx_client.httpx_client.get("https://api.sarvam.ai/")  # 404, warms TLS
        await super().warm(lang, phrases)


def _even(b: bytes) -> tuple[bytes, bytes]:
    """Keep chunks sample-aligned: HTTP chunks can split a 2-byte sample."""
    return (b, b"") if len(b) % 2 == 0 else (b[:-1], b[-1:])
