"""Provider-agnostic voice helpers: clause splitting for streamed TTS, the TTS cache, endpointing heuristics."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import random
import re
import time
from array import array
from contextlib import aclosing
from pathlib import Path
from typing import AsyncIterator

from core.latency import mark

CACHE = Path(__file__).resolve().parents[1] / "data/voice_cache"

# Instant acknowledgements, spoken while the brain thinks (a son's voice: masculine verb forms).
ACKS = {
    "hi-IN": ["हाँ माँ", "एक मिनट माँ", "अच्छा", "देखता हूँ"],
    "en-IN": ["Yes Maa", "One minute, Maa", "Okay", "Let me check"],
}

# A turn that ends on one of these is probably unfinished ("aur...", "toh..."): hold the final a bit longer.
FILLERS = {
    "और", "तो", "फिर", "मतलब", "कि", "वो", "लेकिन", "पर", "क्योंकि", "जैसे", "या", "अम्म", "हम्म", "उम्म", "आ",
    "aur", "toh", "to", "phir", "matlab", "ki", "wo", "woh", "lekin", "par", "kyunki", "jaise", "ya",
    "and", "so", "but", "because", "or", "um", "umm", "uh", "hmm",
}

_SENT = "।?!\n"          # always a sentence end
_CLAUSE = ",;:—"         # a clause end
_ABBR = {"dr", "mr", "mrs", "ms", "st", "no", "डॉ"}
FIRST_MIN = 6            # first clause: speak as soon as a boundary shows up (low time-to-first-audio)
LATER_MIN = 40           # later clauses: only cut at a comma once this long (fewer, more natural chunks)
HARD_MAX = 220           # no boundary at all: cut at a space
LOUD = 800               # peak amplitude that counts as voice; latency marks only (the server VAD endpoints)


def cut(buf: str, first: bool) -> tuple[str, str] | None:
    """Return (clause, rest) if buf holds a speakable clause, else None (wait for more text)."""
    for i, ch in enumerate(buf):
        n = i + 1
        if ch in _SENT or (ch == "." and _period_ends(buf, i)):
            return buf[:n].strip(), buf[n:]
        if ch in _CLAUSE and n >= (FIRST_MIN if first else LATER_MIN):
            return buf[:n].strip(), buf[n:]
    if len(buf) > HARD_MAX and (sp := buf.rfind(" ", 0, HARD_MAX)) > 0:
        return buf[:sp].strip(), buf[sp:]
    return None


def _period_ends(buf: str, i: int) -> bool:
    # "Dr. Sharma", "2.5", or a period at the very end of the buffer (the next token may be "5") are not ends.
    if i + 1 >= len(buf) or not buf[i + 1].isspace():
        return False
    word = buf[:i].split()[-1:] or [""]
    return word[0].lower() not in _ABBR


async def split_clauses(text: AsyncIterator[str]) -> AsyncIterator[str]:
    """LLM text chunks in, speakable clauses out (first one as early as possible)."""
    buf, first = "", True
    async for chunk in text:
        buf += chunk
        while (got := cut(buf, first)) is not None:
            clause, buf = got
            if clause:
                yield clause
                first = False
    if buf.strip():
        yield buf.strip()


def cache_path(*key) -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    return CACHE / (hashlib.sha1("|".join(map(str, key)).encode()).hexdigest() + ".pcm")


def peak(pcm: bytes) -> int:
    """Peak amplitude of s16le PCM (0..32767)."""
    a = array("h", pcm[: len(pcm) & ~1])
    return max(max(a), -min(a)) if a else 0


def ends_with_filler(text: str) -> bool:
    words = re.findall(r"[\w\u0900-\u0963\u0966-\u097F]+", text.lower())  # Devanagari minus the dandas
    return bool(words) and words[-1] in FILLERS


class ClauseTTS:
    """Shared TTS behaviour: clause-by-clause streaming, disk cache, acks, per-clause failover.
    Providers set name/model/voice/pace and implement `_api(text, lang, voice)` -> raw 16 kHz s16le chunks."""
    name, model, voice, pace, fallback = "?", "", "", 1.0, None

    async def stream(self, text: AsyncIterator[str], lang: str, voice: str | None = None,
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
                            mark(session, "tts_first_byte", (time.perf_counter() - t0) * 1000, provider=self.name,
                                 model=self.model, chars=len(clause))
                            first = False
                        yield pcm
            await task  # re-raise if the text iterator failed
        finally:
            task.cancel()

    async def _synth(self, text: str, lang: str, voice: str) -> AsyncIterator[bytes]:
        path = cache_path(self.name, self.model, voice, lang, self.pace, text)
        if path.exists():
            yield path.read_bytes()
            return
        out = bytearray()
        try:
            async with aclosing(self._api(text, lang, voice)) as chunks:
                async for b in chunks:
                    out += b
                    yield b
        except Exception as e:
            if out or not self.fallback:
                raise
            logging.getLogger("voice").warning("%s tts failed (%s), clause spoken by %s",
                                               self.name, str(e)[-160:], self.fallback.name)
            async with aclosing(self.fallback._synth(text, lang, self.fallback.voice)) as chunks:
                async for b in chunks:
                    yield b
            return
        path.write_bytes(bytes(out))  # only reached when the clause synthesized completely

    async def _api(self, text: str, lang: str, voice: str) -> AsyncIterator[bytes]:
        raise NotImplementedError
        yield b""

    async def ack(self, lang: str = "hi-IN", text: str | None = None) -> bytes:
        """A short acknowledgement ('haan maa') as PCM. Instant (disk cache) once `warm()` ran."""
        text = text or random.choice(ACKS.get(lang, ACKS["hi-IN"]))
        return b"".join([b async for b in self._synth(text, lang, self.voice)])

    async def warm(self, lang: str = "hi-IN", phrases: list[str] | None = None) -> None:
        """Pre-synthesize the acknowledgements (one API call each the first time ever, free afterwards).
        Call once at startup."""
        for p in phrases or ACKS.get(lang, []):
            await self.ack(lang, p)
