"""Provider-agnostic voice helpers: clause splitting for streamed TTS, the TTS cache, endpointing heuristics."""
from __future__ import annotations

import hashlib
import re
from array import array
from pathlib import Path
from typing import AsyncIterator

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
