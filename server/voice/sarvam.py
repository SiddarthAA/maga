"""Sarvam voice chain (docs/decisions.md #10).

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
import re
import time
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, aclosing

import httpx
from sarvamai import AsyncSarvamAI
from sarvamai.types.realtime_audio_input import RealtimeAudioInput
from sarvamai.types.realtime_end import RealtimeEnd
from sarvamai.types.realtime_ping import RealtimePing

from core.contracts import Lang, Transcript
from core.latency import mark

from .common import LOUD, ClauseTTS, detect_lang, ends_with_filler, peak, stt_lang

log = logging.getLogger("voice.sarvam")
ELEVEN_NAMES = {"george", "eric", "alice", "sarah", "raju", "amit_gupta"}  # ElevenLabs presets a setting may still name
CHUNK = 3200  # 100 ms at 16 kHz s16le: Sarvam's recommended frame
PAIR_WAIT = 1.5  # s to wait for the other socket's final; a partial is never used as the final text
CONNECT_TIMEOUT = 3.0  # s for both handshakes; a hung Sarvam fails over to OpenAI instead of stalling 10 s


def _client() -> AsyncSarvamAI:
    # long keepalive: httpx's default 5 s drops the TLS connection between turns (~150 ms back on every reply)
    http = httpx.AsyncClient(timeout=30, limits=httpx.Limits(keepalive_expiry=600))
    return AsyncSarvamAI(api_subscription_key=os.environ["SARVAM_API_KEY"], httpx_client=http)


NAME_TERMS = [t.strip().lower() for t in os.environ.get("STT_NAME_TERMS", "maga,मगा,मागा").split(",") if t.strip()]


def _name_term(t: str) -> bool:
    """The assistant's own name in any form ('Maga', 'Hey Maga', 'नमस्ते मगा')."""
    return any(n in t.lower() for n in NAME_TERMS)


def kw_terms(kw: dict) -> list[str]:
    return json.loads(kw["keyterms"]) if kw.get("keyterms") else []


class ListenReset(Exception):
    """A new listen window started while an utterance from the previous one was still pending."""


class SessionLimit(RuntimeError):
    """Sarvam's 1800 s per-session cap (or a spare that died): reconnect and replay, don't fail over."""


class _Pair:
    """One translate + one codemix socket, opened ahead of time. Idle pairs ping so Sarvam keeps them."""

    def __init__(self, stack: AsyncExitStack, en, hi):
        self.stack, self.en, self.hi, self.born, self.dead = stack, en, hi, time.monotonic(), False
        self.pinger = asyncio.create_task(self._ping())

    async def _ping(self):
        try:
            while True:
                await asyncio.sleep(20)
                await asyncio.gather(*(ws.send_realtime_ping(RealtimePing()) for ws in (self.en, self.hi)))
        except asyncio.CancelledError:
            raise
        except Exception:
            self.dead = True

    def age(self) -> float:
        return time.monotonic() - self.born

    async def close(self):
        self.pinger.cancel()
        try:
            await self.stack.aclose()
        except Exception:
            pass


class SarvamSTT:
    """Two realtime sockets get the same audio: mode=translate gives the English pivot, mode=codemix gives her own
    words (Hindi in Devanagari, English in Latin, so the turn's language can be read off it; docs/decisions.md #35).
    Partials are a sliding-window re-decode: once VAD hears the end of speech they drop the first words and repeat the
    last ("को फ़ोन लगाओ लगाओ"), so those late partials are not forwarded and never become the final text.

    Sessions are per utterance: a pre-opened spare pair is taken when her audio starts and closed after the final,
    so connecting is never on the critical path and Sarvam's 1800 s session cap never bites. A failure moves only
    that utterance to OpenAI; after 3 failures in a row OpenAI is preferred for 60 s, then Sarvam is tried again."""

    RECYCLE_S = 20 * 60  # replace a spare well before Sarvam's 1800 s session cap
    OPEN_TIMEOUT = 8.0  # background opens can take their time; the critical path never waits on them
    BREAKER = (3, 60.0)  # consecutive failures -> prefer OpenAI for this many seconds

    def __init__(self):
        self.client = _client()
        self.silence_ms = int(os.environ.get("STT_SILENCE_MS", "1000"))  # end-of-turn silence (server VAD)
        self.hold_ms = int(os.environ.get("STT_FILLER_HOLD_MS", "1500"))  # extra wait after a trailing filler
        self.stream_type = os.environ.get("STT_STREAM_TYPE", "fast")
        self.fallback = None
        if os.environ.get("STT_FALLBACK", "openai") == "openai" and os.environ.get("OPENAI_API_KEY"):
            from .openai_stt import OpenAISTT

            self.fallback = OpenAISTT()
        self._spares: dict[str, asyncio.Task] = {}  # config key -> task opening (or holding) the next pair
        self._users: dict[str, int] = {}
        self._fails, self._breaker_until = 0, 0.0

    # --- socket pool ----------------------------------------------------------------------------------------

    def _kw(self, lang, keyterms) -> dict:
        return dict(
            language_code=stt_lang(lang),
            model="saaras:v4",
            stream_type=self.stream_type,
            encoding="linear16",
            sample_rate="16000",
            silence_duration_ms=str(self.silence_ms),
            keyterms=json.dumps(keyterms[:50], ensure_ascii=False) if keyterms else None,
        )

    async def _open(self, kw: dict, timeout: float) -> _Pair:
        connect = self.client.speech_to_text_realtime_streaming.connect
        stack = AsyncExitStack()
        try:
            async with asyncio.timeout(timeout):  # both handshakes in parallel (~300 ms each)
                en, hi = await asyncio.gather(*(stack.enter_async_context(connect(mode=m, **kw)) for m in ("translate", "codemix")))
        except BaseException:
            await stack.aclose()
            raise
        return _Pair(stack, en, hi)

    def _spare(self, key: str, kw: dict):
        self._spares[key] = asyncio.create_task(self._open(kw, self.OPEN_TIMEOUT))

    async def _take(self, key: str, kw: dict, session: str) -> _Pair:
        t0, task, pair = time.perf_counter(), self._spares.pop(key, None), None
        if task:
            try:
                pair = await asyncio.shield(task) if not task.done() else task.result()
            except Exception as e:
                log.warning("sarvam spare failed to open: %s", f"{type(e).__name__}: {e}"[-120:])
        if pair and (pair.dead or pair.age() > self.RECYCLE_S):
            asyncio.create_task(pair.close())
            pair = None
        self._spare(key, kw)  # the next utterance's pair starts opening now
        if pair is None:  # no healthy spare: open one on the spot
            pair = await self._open(kw, CONNECT_TIMEOUT)
        mark(session, "stt_connect", (time.perf_counter() - t0) * 1000, provider="sarvam", spare_age_s=round(pair.age()))
        pair.pinger.cancel()  # in use now: the utterance streams audio
        return pair

    async def _maintain(self, key: str, kw: dict):
        """Keep this config's spare fresh: replace it when it died or is older than RECYCLE_S."""
        while True:
            await asyncio.sleep(30)
            task = self._spares.get(key)
            if task is None or not task.done():
                continue
            pair = None if task.exception() else task.result()
            if pair is None or pair.dead or pair.age() > self.RECYCLE_S:
                if pair:
                    asyncio.create_task(pair.close())
                self._spare(key, kw)

    # --- the stream -----------------------------------------------------------------------------------------

    async def stream(
        self, audio: AsyncIterator[bytes], lang: Lang, session: str = "voice", keyterms: list[str] | None = None, listen=None
    ) -> AsyncIterator[Transcript]:
        """16 kHz mono s16le in; partials (her words) and one final per turn (her words + English) out.
        Runs for as long as `audio` yields; ending the iterator finalizes the last turn. `keyterms`: names, places and
        medicines to bias recognition (up to 50). Each utterance gets its own Sarvam session (see the class doc).
        `listen`: optional callable -> (listen id, expects_reply). A new listen id starts a fresh transcript: audio
        still pending from an older listen is dropped, never merged in ('नहीं' + her next sentence). In a window
        opened by Maga's question (expects_reply) the assistant's own name is dropped from the keyterms, so a short
        answer ('मॉल।') isn't pulled to 'मगा।'."""
        terms = list(keyterms or [])
        variants = {False: self._kw(lang, terms), True: self._kw(lang, [t for t in terms if not _name_term(t)])}
        keys = {k: json.dumps(v, sort_keys=True) for k, v in variants.items()}
        for k in set(keys.values()):  # both variants get a warm spare, so neither window pays a connect
            self._users[k] = self._users.get(k, 0) + 1
        for expecting, key in keys.items():
            if key not in self._spares:
                self._spare(key, variants[expecting])
        upkeep = [asyncio.create_task(self._maintain(keys[e], variants[e])) for e in {keys[True]: True, keys[False]: False}.values()]
        src: asyncio.Queue = asyncio.Queue()
        turn = bytearray()  # this utterance's audio so far: replayed on reconnect or failover
        state = {"eof": False, "cut": 0, "lid": None, "reset": False, "carry": None, "q": None}

        def now_listen():
            r = listen() if listen else None
            return r if isinstance(r, tuple) else (r, False)

        async def reader():  # the only consumer of `audio`, so a failover never cancels it mid-read
            try:
                async for c in audio:
                    await src.put(c)
            finally:
                await src.put(None)

        async def chunks():
            if turn:
                yield bytes(turn)
            while not state["eof"]:
                if (c := await src.get()) is None:
                    state["eof"] = True
                    break
                if listen and now_listen()[0] != state["lid"]:  # a new listen began: this utterance is stale
                    state["reset"], state["carry"] = True, c
                    if state["q"]:
                        state["q"].put_nowait(("reset", ListenReset()))
                    return
                turn.extend(c)
                yield c

        task = asyncio.create_task(reader())
        pending = None
        try:
            while not state["eof"]:
                c, pending = (pending, None) if pending is not None else (await src.get(), None)
                if c is None:  # no socket while she's silent: wait for the next utterance's first voice
                    break
                lid, expecting = now_listen()
                if lid != state["lid"]:  # audio left over from an older listen is not part of this one
                    turn.clear()
                    state["lid"] = lid
                turn.extend(c)
                if peak(c) < LOUD // 2:  # silence or room noise: keep the last second as pre-roll and wait
                    del turn[:-32000]
                    continue
                state.update(cut=0, reset=False, carry=None, q=None)
                key, kw = keys[expecting], variants[expecting]
                via = "sarvam"
                if time.monotonic() < self._breaker_until:
                    via = "openai (breaker)"
                else:
                    try:
                        async with aclosing(self._sarvam_turn(key, kw, chunks, lang, session, state, turn)) as g:
                            async for tr in g:
                                yield tr
                        self._fails = 0
                    except ListenReset:
                        pass
                    except Exception as e:
                        if not self.fallback:
                            raise
                        self._fails += 1
                        if self._fails >= self.BREAKER[0]:
                            self._breaker_until = time.monotonic() + self.BREAKER[1]
                        err = f"{type(e).__name__}: {e}"[-200:]
                        log.warning("sarvam stt failed (%s); OpenAI takes this utterance", err)
                        mark(session, "stt_failover", 0, provider="sarvam", to="openai", error=err, fails=self._fails)
                        via = "openai (failover)"
                if via != "sarvam" and not state["reset"]:  # OpenAI for this one utterance only
                    async with aclosing(self.fallback.stream(chunks(), lang, session, kw_terms(kw))) as g:
                        async for tr in g:
                            if state["reset"]:
                                break
                            yield tr
                            if tr.final:
                                mark(session, "stt_provider", 0, provider="openai", via=via)
                                state["cut"] = len(turn)
                                break
                if state["reset"]:  # drop the stale utterance; the new listen starts with the chunk that showed it
                    mark(session, "stt_listen_reset", 0, provider=via.split()[0], dropped_s=round(len(turn) / 32000, 2))
                    turn.clear()
                    pending = state["carry"]
                    continue
                del turn[: state["cut"] or len(turn)]  # keep only audio that arrived after the final
        finally:
            task.cancel()
            for u in upkeep:
                u.cancel()
            for key in set(keys.values()):
                self._users[key] -= 1
                if not self._users[key]:  # the last stream on this config: drop its spare
                    spare = self._spares.pop(key, None)
                    if spare:
                        spare.add_done_callback(lambda t: t.exception() or asyncio.ensure_future(t.result().close()))

    async def _sarvam_turn(self, key, kw, chunks, lang, session, state, turn) -> AsyncIterator[Transcript]:
        """One utterance on a fresh pair. Sarvam's session cap (or a spare that died before any output) reconnects
        once and replays the utterance's audio instead of failing over."""
        for attempt in (1, 2):
            pair, out = await self._take(key, kw, session), False
            try:
                async with aclosing(self._utterance(pair, chunks(), lang, session, state, turn)) as g:
                    async for tr in g:
                        out = True
                        yield tr
                return
            except (SessionLimit, ConnectionError) as e:
                if attempt == 2 or (out and not isinstance(e, SessionLimit)):
                    raise
                mark(session, "stt_reconnect", 0, provider="sarvam", error=f"{type(e).__name__}: {e}"[-120:])
            finally:
                asyncio.create_task(pair.close())

    async def _utterance(self, pair: _Pair, audio, lang, session, state, turn) -> AsyncIterator[Transcript]:
        t = {"voice": None, "last_voice": None, "end": None, "partial": False, "sent": time.monotonic(), "eos": False}
        q: asyncio.Queue = asyncio.Queue()
        state["q"] = q  # chunks() posts a ListenReset here when a new listen starts
        en, hi = both = pair.en, pair.hi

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
            except Exception as e:  # socket died under us: fail this utterance (-> reconnect or failover)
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

        async def keepalive():  # the server closes after 60 s without audio
            while True:
                await asyncio.sleep(20)
                if time.monotonic() - t["sent"] > 20:
                    await asyncio.gather(*(ws.send_realtime_ping(RealtimePing()) for ws in both))

        tasks = [asyncio.create_task(c) for c in (send(), recv("en", en), recv("hi", hi), keepalive())]
        finals: dict[str, dict[int, str]] = {"en": {}, "hi": {}}
        seen: dict[int, float] = {}  # utterance_idx -> when its first final arrived
        done: set[int] = set()  # utterances already emitted (a late final must not re-emit)
        settled: set[int] = set()  # utterances whose speech ended on the caption socket
        held, held_until, merging = None, 0.0, False  # a turn that ended on a filler ("aur...")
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
                elif (
                    ev == "transcript.partial"
                    and tag == "hi"
                    and m.text
                    and not t["eos"]
                    and m.utterance_idx not in settled
                    and m.utterance_idx not in done
                    and len(m.text) >= len(partial)
                ):  # a shorter re-decode would make the caption flicker back
                    if not t["partial"] and t["voice"]:
                        mark(session, "stt_first_partial", (time.perf_counter() - t["voice"]) * 1000, provider="sarvam")
                    t["partial"], partial, merging = True, m.text, held is not None
                    yield Transcript(text=_join(held and held[0], partial), final=False, lang=stt_lang(lang))
                elif ev == "vad.speech_end" and tag == "hi":
                    settled.add(m.utterance_idx)
                elif ev == "vad.speech_end" and tag == "en":
                    t["end"] = time.perf_counter()
                    if t["last_voice"]:
                        mark(session, "endpoint", (t["end"] - t["last_voice"]) * 1000, provider="sarvam", silence_ms=self.silence_ms)
                elif ev == "transcript.final" and m.utterance_idx not in done:
                    finals[tag][m.utterance_idx] = m.text.strip()
                    seen.setdefault(m.utterance_idx, time.perf_counter())
                elif ev == "error":
                    log.warning("sarvam stt %s: %s", m.code, m.message)
                    if m.code == "session_time_limit_exceeded":
                        raise SessionLimit(m.message)
                    if m.is_fatal:
                        raise RuntimeError(f"sarvam stt {m.code}: {m.message}")
                now = time.perf_counter()
                for idx in sorted(seen):  # a turn is done when both sockets finalized it (or the wait ran out)
                    if not (idx in finals["en"] and idx in finals["hi"]) and now < seen[idx] + PAIR_WAIT and live:
                        continue
                    del seen[idx]
                    done.add(idx)
                    nat, eng = finals["hi"].pop(idx, ""), finals["en"].pop(idx, "")
                    if not nat:  # no caption final: English beats a garbled partial
                        log.warning("sarvam stt: no transcribe final for utterance %s", idx)
                    nat, eng = nat or eng, eng or nat
                    nat, eng = _join(held and held[0], nat), _join(held and held[1], eng)
                    held, merging, partial = None, False, ""
                    if ends_with_filler(nat) and self.hold_ms:
                        held, held_until = (nat, eng), now + self.hold_ms / 1000
                        t.update(voice=None, partial=False)
                    elif nat or eng:
                        state["cut"] = len(turn)
                        yield self._final(session, lang, nat, eng, t)
                        return  # one utterance per session: the pair is closed by the caller
                if held and not seen and (not live or (not merging and now >= held_until)):
                    state["cut"] = len(turn)
                    yield self._final(session, lang, *held, t, held=True)
                    return
                if not live and not seen and not held:
                    return
        finally:
            for task in tasks:
                task.cancel()

    @staticmethod
    def _final(session, lang, native, english, t, held=False) -> Transcript:
        now = time.perf_counter()
        if t["last_voice"]:
            mark(
                session,
                "stt_final",
                (now - t["last_voice"]) * 1000,
                provider="sarvam",
                finalize_ms=round((now - t["end"]) * 1000, 1) if t["end"] else None,
                held=held,
            )
        mark(session, "stt_provider", 0, provider="sarvam", via="sarvam")
        t.update(voice=None, last_voice=None, end=None, partial=False)
        return Transcript(text=native, final=True, lang=detect_lang(native, lang), english=english)


def _join(a: str | None, b: str) -> str:
    return f"{a} {b}".strip() if a else b


class SarvamTTS(ClauseTTS):
    name = "sarvam"

    def __init__(self):
        self.client = _client()
        self.model = os.environ.get("TTS_MODEL", "bulbul:v4-flash")
        # voice lab (docs/research/voice-lab.md): shubh_enhi_companion sounded breathy to Sid; rahul_hi_conversational
        # at temperature 0.3 won the side-by-side son final. TTS_VOICE=kavya_hi_conversational TTS_PACE=1.0 for the daughter.
        self.voice = os.environ.get("TTS_VOICE", "rahul_hi_conversational")
        self.pace = float(os.environ.get("TTS_PACE", "0.9"))  # calibration knob: slower can help elderly ears
        self.temperature = float(os.environ.get("TTS_TEMPERATURE", "0.3"))
        # the daughter voice (docs/decisions.md #54): kavya_hi_conversational at pace 1.0 led the lab's Sarvam daughters
        self.daughter = os.environ.get("TTS_VOICE_DAUGHTER", "kavya_hi_conversational")
        self.settings = {
            self.voice: (self.pace, self.temperature),
            self.daughter: (float(os.environ.get("TTS_PACE_DAUGHTER", "1.0")), None),
        }
        if os.environ.get("TTS_FALLBACK", "aws") == "aws":  # a failed Sarvam clause is spoken by Polly instead
            from .aws import PollyTTS

            self.fallback = PollyTTS()

    def resolve(self, voice: str | None) -> str:
        if voice == "daughter":
            return self.daughter
        if not voice or voice == "son" or re.fullmatch(r"[A-Za-z0-9]{20}", voice) or voice in ELEVEN_NAMES:
            return self.voice  # 'son', nothing, or an ElevenLabs voice the user's settings still name
        return voice

    def persona(self, voice: str) -> str:
        return "daughter" if voice == self.daughter else "son"

    def cache_key(self, voice: str) -> str:
        pace, temp = self.settings.get(voice, (self.pace, self.temperature))
        return f"{self.model}|{pace}|{temp}"

    async def _api(self, text: str, lang: Lang, voice: str) -> AsyncIterator[bytes]:
        carry = b""
        pace, temp = self.settings.get(voice, (self.pace, self.temperature))
        async with aclosing(
            self.client.text_to_speech.convert_stream(
                text=text,
                language_code=lang,
                speaker=voice,
                model=self.model,
                pace=pace,
                **({"temperature": temp} if temp is not None else {}),
                speech_sample_rate=16000,
                output_audio_codec="linear16",
            )
        ) as chunks:
            async for b in chunks:
                b, carry = _even(carry + b)
                if b:
                    yield b

    async def warm(self, lang: Lang = "hi-IN", phrases: list[str] | None = None, voices: tuple = ("son", "daughter")) -> None:
        await self.client._client_wrapper.httpx_client.httpx_client.get("https://api.sarvam.ai/")  # 404, warms TLS
        await super().warm(lang, phrases, voices)


def _even(b: bytes) -> tuple[bytes, bytes]:
    """Keep chunks sample-aligned: HTTP chunks can split a 2-byte sample."""
    return (b, b"") if len(b) % 2 == 0 else (b[:-1], b[-1:])
