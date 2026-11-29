"""Provider-agnostic voice helpers: clause splitting for streamed TTS, the TTS cache, endpointing heuristics."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import random
import re
import time
from array import array
from collections.abc import AsyncIterator
from contextlib import aclosing
from pathlib import Path

from core.latency import mark

CACHE = Path(__file__).resolve().parents[1] / "data/voice_cache"

# Instant acknowledgements, spoken while the brain thinks; Maga's own verbs follow the voice (docs/decisions.md #54)
ACKS = {
    "hi-IN": ["हाँ माँ", "एक मिनट माँ", "अच्छा", "देखता हूँ"],
    "en-IN": ["Yes Maa", "One minute, Maa", "Okay", "Let me check"],
}
ACKS_F = {**ACKS, "hi-IN": ["हाँ माँ", "एक मिनट माँ", "अच्छा", "देखती हूँ"]}  # the daughter voice

# A turn that ends on one of these is probably unfinished ("aur...", "toh..."): hold the final a bit longer.
FILLERS = {
    "और",
    "तो",
    "फिर",
    "मतलब",
    "कि",
    "वो",
    "लेकिन",
    "पर",
    "क्योंकि",
    "जैसे",
    "या",
    "अम्म",
    "हम्म",
    "उम्म",
    "आ",
    "aur",
    "toh",
    "to",
    "phir",
    "matlab",
    "ki",
    "wo",
    "woh",
    "lekin",
    "par",
    "kyunki",
    "jaise",
    "ya",
    "and",
    "so",
    "but",
    "because",
    "or",
    "um",
    "umm",
    "uh",
    "hmm",
}

_SENT = "।?!\n"  # always a sentence end
_CLAUSE = ",;:—"  # a clause end
_ABBR = {"dr", "mr", "mrs", "ms", "st", "no", "डॉ"}
FIRST_MIN = 6  # first clause: speak as soon as a boundary shows up (low time-to-first-audio)
LATER_MIN = 40  # later clauses: only cut at a comma once this long (fewer, more natural chunks)
HARD_MAX = 220  # no boundary at all: cut at a space
WARM_CAP = 150  # lines pre-synthesized by warm() (acks + fixed lines, both voices)
LOUD = 800  # peak amplitude that counts as voice; latency marks only (the server VAD endpoints)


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


class NoCache(bytes):
    """Audio from a stand-in (e.g. flash after a slow v3 first byte): play it, but don't cache it as the real voice."""


# --- situational tone (docs/decisions.md: Maga on ElevenLabs v3): one small table, first match wins, Hindi and English ---
TONES = [
    ("[calm, reassuring, slow]", r"घबराइए|सीने|चक्कर|दर्द|गिर|साँस|सांस|saans|emergency|chest pain|breath"),
    ("[gently]", r"दवाई का समय|दवा का समय|दवा लीजिए|दवाई लीजिए|time for your medicine|take your medicine"),
    ("[serious, firm but kind]", r"धोखा|मत खोलिए|स्कैम|fraud|scam|don'?t open"),
    ("[softly, apologetic]", r"माफ़ कीजिए|माफ कीजिए|नहीं हो पाया|sorry"),
    ("[cheerfully]", r"गाड़ी आ रही|बुक हो गई|पहुँचेगी|पहुंचेगी|is on the way|has been booked"),
    ("[warmly, happy]", r"बहुत अच्छा|बहुत बढ़िया|शाबाश|लिख लिया|well done|great job"),
    ("[warmly, curious]", r"\?\s*$|दूँ\s*[?।]?\s*$"),
]
DEFAULT_TONE = "[warmly]"


def tone_for(text: str) -> str:
    """The v3 audio tag for a line, from its first clause. Rule-based and instant; never spoken."""
    t = text.lower()
    return next((tag for tag, rx in TONES if re.search(rx, t)), DEFAULT_TONE)


class ClauseTTS:
    """Shared TTS behaviour: clause-by-clause streaming, disk cache, acks, per-clause failover.
    Providers set name/model/voice/pace and implement `_api(text, lang, voice)` -> raw 16 kHz s16le chunks.
    `voice` may be 'son' / 'daughter' (Maga's voice per parent, docs/decisions.md #54) or a provider voice; `resolve` maps it."""

    name, model, voice, pace, temperature, fallback = "?", "", "", 1.0, None, None
    uses_tone = False  # providers that take a v3-style audio tag set this; their _api gets tone=

    def resolve(self, voice: str | None) -> str:
        """'son' / 'daughter' / None / a provider voice -> the provider voice to speak with."""
        return voice if voice and voice not in ("son", "daughter") else self.voice

    def persona(self, voice: str) -> str:
        """'son' or 'daughter' for a resolved voice (picks the fallback voice and the ack forms)."""
        return "son"

    async def stream(self, text: AsyncIterator[str], lang: str, voice: str | None = None, session: str = "voice") -> AsyncIterator[bytes]:
        """LLM text chunks in; 16 kHz mono s16le PCM out. Text is drained eagerly (so the caller's LLM stream and
        tool calls aren't held up) and spoken clause by clause; the first clause goes out as soon as it's complete."""
        voice = self.resolve(voice)
        q: asyncio.Queue = asyncio.Queue()

        async def drain():
            try:
                async for clause in split_clauses(text):
                    await q.put((clause, time.perf_counter()))
            finally:
                await q.put(None)

        task = asyncio.create_task(drain())
        first, tone = True, None
        try:
            while (item := await q.get()) is not None:
                clause, t0 = item
                tone = tone or (tone_for(clause) if self.uses_tone else None)  # the first clause sets the line's tone
                async with aclosing(self._synth(clause, lang, voice, tone)) as audio:  # barge-in closes the HTTP stream
                    async for pcm in audio:
                        if first:
                            mark(
                                session,
                                "tts_first_byte",
                                (time.perf_counter() - t0) * 1000,
                                provider=self.name,
                                model=self.model,
                                chars=len(clause),
                                tone=tone,
                            )
                            first = False
                        yield pcm
            await task  # re-raise if the text iterator failed
        finally:
            task.cancel()

    async def _synth(self, text: str, lang: str, voice: str, tone: str | None = None) -> AsyncIterator[bytes]:
        text = normalize_for_tts(text, lang)
        tone = tone if self.uses_tone else None
        path = cache_path(self.name, voice, lang, self.cache_key(voice), *([tone] if self.uses_tone else []), text)
        if path.exists():
            yield path.read_bytes()
            return
        out, keep = bytearray(), True
        try:
            api = self._api(text, lang, voice, tone) if self.uses_tone else self._api(text, lang, voice)
            async with aclosing(api) as chunks:
                async for b in chunks:
                    keep = keep and not isinstance(b, NoCache)
                    out += b
                    yield bytes(b)
        except Exception as e:
            if out or not self.fallback:
                raise
            logging.getLogger("voice").warning("%s tts failed (%s), clause spoken by %s", self.name, str(e)[-160:], self.fallback.name)
            fb = self.fallback.resolve(self.persona(voice))  # a daughter voice falls back to the fallback's daughter
            async with aclosing(self.fallback._synth(text, lang, fb)) as chunks:
                async for b in chunks:
                    yield b
            return
        if keep:
            path.write_bytes(bytes(out))  # only reached when the clause synthesized completely

    def cache_key(self, voice: str) -> str:
        """Model and settings that change the sound of `voice`; part of the cache key (with the voice itself)."""
        return f"{self.model}|{self.pace}|{self.temperature}"

    async def _api(self, text: str, lang: str, voice: str) -> AsyncIterator[bytes]:
        raise NotImplementedError
        yield b""

    def acks(self, lang: str, voice: str | None = None) -> list[str]:
        v = self.resolve(voice)
        table = ACKS_F if self.persona(v) == "daughter" else ACKS
        return table.get(lang, table["hi-IN"])

    async def ack(self, lang: str = "hi-IN", text: str | None = None, voice: str | None = None) -> bytes:
        """A short acknowledgement ('haan maa') as PCM, in `voice` ('son' / 'daughter'). Instant once `warm()` ran."""
        text = text or random.choice(self.acks(lang, voice))
        tone = tone_for(text) if self.uses_tone else None
        return b"".join([b async for b in self._synth(text, lang, self.resolve(voice), tone)])

    async def precache(self, lines: list[str], lang: str = "hi-IN", voice: str | None = None) -> None:
        """Synthesize fixed lines now (split into clauses exactly as tts.stream will) so they play from disk later."""
        for line in lines:

            async def once(line=line):
                yield line

            async for _ in self.stream(once(), lang, voice, session="precache"):
                pass

    async def warm(self, lang: str = "hi-IN", phrases: list[str] | None = None, voices: tuple = ("son", "daughter")) -> None:
        """Pre-synthesize the acknowledgements, and the brain's fixed lines if it exposes them, for both voices (one
        API call per clause the first time ever, free afterwards). Call once at startup."""
        try:
            from brain import fixed_lines  # soft hook: brain renders its fixed lines per parent and speaker
        except Exception:
            fixed_lines = None
        budget = WARM_CAP  # ~150 lines in all: common lines instant, the first warm still bounded
        for v in voices:
            for p in (phrases or self.acks(lang, v))[:budget]:
                await self.ack(lang, p, v)
                budget -= 1
            if fixed_lines and not phrases and budget > 0:
                try:
                    lines = fixed_lines(lang=lang, speaker=self.persona(self.resolve(v)))
                    lines = [x for x in (lines.values() if isinstance(lines, dict) else lines) if x and "{" not in x]
                    await self.precache(lines[:budget], lang, v)  # {name} etc. vary per turn
                    budget -= len(lines[:budget])
                except Exception as e:
                    logging.getLogger("voice").warning("fixed-line precache skipped: %s", str(e)[-160:])


# --- normalize_for_tts: a safety net so Hindi TTS never reads Latin loanwords or digits in an English voice ----------
LOANWORDS = {
    "whatsapp": "व्हाट्सऐप",
    "youtube": "यूट्यूब",
    "otp": "ओटीपी",
    "video": "वीडियो",
    "videos": "वीडियो",
    "phone": "फ़ोन",
    "mobile": "मोबाइल",
    "mg": "एमजी",
    "ml": "एमएल",
    "message": "मैसेज",
    "messages": "मैसेज",
    "sms": "एसएमएस",
    "call": "कॉल",
    "app": "ऐप",
    "apps": "ऐप",
    "bank": "बैंक",
    "upi": "यूपीआई",
    "pin": "पिन",
    "link": "लिंक",
    "google": "गूगल",
    "photo": "फ़ोटो",
    "photos": "फ़ोटो",
    "doctor": "डॉक्टर",
    "dr": "डॉक्टर",
    "ok": "ओके",
    "okay": "ओके",
    "tablet": "टैबलेट",
    "bp": "बीपी",
    "sugar": "शुगर",
    "kyc": "केवाईसी",
    "atm": "एटीएम",
    "online": "ऑनलाइन",
    "internet": "इंटरनेट",
    "wifi": "वाईफ़ाई",
    "camera": "कैमरा",
    "hello": "हैलो",
    "sorry": "सॉरी",
    "please": "प्लीज़",
    "maga": "मगा",
    "uber": "उबर",
    "ola": "ओला",
    "metformin": "मेटफॉर्मिन",
    "paracetamol": "पैरासिटामोल",
    "insulin": "इंसुलिन",
}
_MONEY = re.compile(r"(?:₹|\brs\.?)\s*(\d[\d,]*)(?:\s*[-–]\s*(?:₹|\brs\.?)?\s*(\d[\d,]*))?", re.I)
_LOAN_RE = re.compile(r"\b(" + "|".join(sorted(LOANWORDS, key=len, reverse=True)) + r")\b\.?", re.I)
_HI_0_99 = """शून्य एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस बीस
इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस इकतीस बत्तीस तैंतीस चौंतीस पैंतीस छत्तीस सैंतीस
अड़तीस उनतालीस चालीस इकतालीस बयालीस तैंतालीस चौवालीस पैंतालीस छियालीस सैंतालीस अड़तालीस उनचास पचास इक्यावन बावन
तिरेपन चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ साठ इकसठ बासठ तिरेसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर सत्तर
इकहत्तर बहत्तर तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर उन्यासी अस्सी इक्यासी बयासी तिरासी चौरासी पचासी
छियासी सत्तासी अट्ठासी नवासी नब्बे इक्यानबे बानबे तिरानबे चौरानबे पचानबे छियानबे सत्तानबे अट्ठानबे निन्यानबे""".split()


def hindi_number(n: int) -> str:
    """Indian grouping: करोड़ (10^7), लाख (10^5), हज़ार, सौ."""
    if n < 100:
        return _HI_0_99[n]
    for size, word in ((10**7, "करोड़"), (10**5, "लाख"), (1000, "हज़ार"), (100, "सौ")):
        if n >= size:
            head, rest = divmod(n, size)
            return f"{hindi_number(head)} {word}" + (f" {hindi_number(rest)}" if rest else "")
    return str(n)


def _digits(m: re.Match) -> str:
    raw = m.group(0).replace(",", "")
    whole, _, frac = raw.partition(".")
    if len(whole) >= 5 or whole.startswith("0"):  # phone numbers, OTPs, PINs: digit by digit
        return " ".join(_HI_0_99[int(d)] for d in whole)
    out = hindi_number(int(whole))
    return out + (" दशमलव " + " ".join(_HI_0_99[int(d)] for d in frac) if frac else "")


def normalize_for_tts(text: str, lang: str = "hi-IN") -> str:
    """Latin loanwords -> Devanagari, digits -> Hindi words (Hindi only). The brain writes Devanagari already
    (docs/decisions.md #33); this catches what slips through: WhatsApp, OTP, 500 mg, 9840950950."""
    if not lang.startswith("hi"):
        return text
    text = _LOAN_RE.sub(lambda m: LOANWORDS[m.group(1).lower()], text)
    # money and ranges first, so '₹140-190' is read 'एक सौ चालीस से एक सौ नब्बे रुपये', not 'rupee 140 minus 190'
    text = _MONEY.sub(lambda m: f"{m.group(1)} से {m.group(2)} रुपये" if m.group(2) else f"{m.group(1)} रुपये", text)
    text = re.sub(r"(?<![\d.])(\d{1,4})\s*[-–]\s*(\d{1,4})(?![\d.])", r"\1 से \2", text)
    return re.sub(r"\d[\d,]*(?:\.\d+)?", _digits, text)


def stt_lang(lang: str) -> str:
    """The language the STT sockets are opened with. 'auto' means Hindi or English (docs/decisions.md #35): a hi-IN codemix
    socket captions English in Latin and Hindi in Devanagari. Measured: Sarvam's own language_code=auto
    took the short Hindi 'रवि को फ़ोन लगाओ' for English ('Ravi ko phone lagao.'), so we don't use it."""
    return "hi-IN" if not lang or lang == "auto" else lang


def detect_lang(text: str, default: str = "hi-IN") -> str:
    """Per-turn language from a codemix transcript: English if (almost) no word is in Devanagari, else `default`.
    Hinglish ('D. R. Sharma के साथ मेरी appointment कब है?') stays Hindi."""
    words = re.findall(r"[A-Za-z\u0900-\u0963\u0966-\u097F]+", text)
    deva = sum(bool(re.search(r"[\u0900-\u097F]", w)) for w in words)
    return "en-IN" if words and deva / len(words) < 0.2 else stt_lang(default)
