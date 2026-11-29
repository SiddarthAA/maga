"""ElevenLabs as a live TTS provider (TTS_PROVIDER=elevenlabs; docs/decisions.md #39).

Streams raw 16 kHz s16le (`output_format=pcm_16000`) clause by clause through the shared ClauseTTS (cache,
normalize_for_tts, per-clause failover to Sarvam, barge-in closes the HTTP stream).
Switch: TTS_PROVIDER=elevenlabs (or sarvam). tts.stream(..., voice='son'|'daughter') speaks with
ELEVENLABS_VOICE_SON (default george) or ELEVENLABS_VOICE_DAUGHTER (default alice) (docs/decisions.md #54); each is a preset
name (george, eric, alice, sarah, raju, amit_gupta: voice + model + settings) or a raw voice id. Single knobs that
override every voice: ELEVENLABS_MODEL, ELEVENLABS_STABILITY, ELEVENLABS_SIMILARITY, ELEVENLABS_SPEED.
Keys: ELEVENLABS_API_KEYS (comma-separated) and/or ELEVENLABS_API_KEY. A key that answers 401/402 or a quota error is
dead for the rest of the process; a 429 rests it for 60 s; the clause moves to the next key, and when every key is
gone Sarvam speaks (ClauseTTS fallback), so she never hears silence. Keys are never logged, only their position.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from collections.abc import AsyncIterator
from contextlib import aclosing

import httpx

from core.latency import mark

from .common import DEFAULT_TONE, ClauseTTS, NoCache

GEORGE, ALICE = "JBFqnCBsd6RMkjVDRZzb", "Xb7hH8MSUJpSbSDYk0k2"
# Round 6 shortlist (docs/research/voice-lab.md): tuned by side-by-side judging; ELEVENLABS_VOICE_ID=<name> picks one
PRESETS = {
    # Sid's pick (son/daughter) now speaks on eleven_v3 with situational audio tags; FLASH below is the fallback
    "george": {"voice": GEORGE, "model": "eleven_v3", "stability": 0.5, "similarity_boost": 0.9},
    "eric": {"voice": "cjVigY5qzO86Huf0OWal", "model": "eleven_flash_v2_5", "stability": 0.7, "similarity_boost": 0.75, "speed": 0.9},
    "alice": {"voice": ALICE, "model": "eleven_v3", "stability": 0.5, "similarity_boost": 0.9},
    "sarah": {"voice": "EXAVITQu4vr4xnSDxMaL", "model": "eleven_multilingual_v2", "stability": 0.7, "similarity_boost": 0.75, "speed": 0.9},
}
# Indian library voices (need a paid plan); `python -m voice.lab el-indian` tunes them and prints the winning env
PRESETS.update(
    {
        # tuned by `voice.lab el-indian` (side by side): multilingual_v2 won for both; TTFA p50 ~428 ms from our server
        "amit_gupta": {
            "voice": "Sxk6njaoa7XLsAFT7WcN",
            "model": "eleven_multilingual_v2",
            "stability": 0.7,
            "similarity_boost": 0.75,
            "speed": 0.9,
        },
        "raju": {
            "voice": "zT03pEAEi0VHKciJODfn",
            "model": "eleven_multilingual_v2",
            "stability": 0.7,
            "similarity_boost": 0.75,
            "speed": 0.9,
        },
    }
)
LANG_CODE_MODELS = {"eleven_flash_v2_5", "eleven_turbo_v2_5"}  # models that take language_code (forces Hindi)
V3, FLASH = "eleven_v3", "eleven_flash_v2_5"
# flash settings per voice (round 6 tuning), used when v3 errors or is slow, or when ELEVENLABS_MODEL forces flash
FLASH_SETTINGS = {"george": (0.85, 0.9, 0.9), "alice": (0.85, 0.9, 0.9)}  # stability, similarity, speed
V3_FIRST_BYTE_S = float(os.environ.get("ELEVENLABS_V3_FIRST_BYTE_S", "2.0"))  # slower than this -> flash speaks it
REST_S = 60  # a rate-limited (429) key rests this long
log = logging.getLogger("voice.eleven")


def api_keys() -> list[str]:
    """ELEVENLABS_API_KEYS (comma-separated) then ELEVENLABS_API_KEY, deduplicated, in order."""
    keys = [k.strip() for k in os.environ.get("ELEVENLABS_API_KEYS", "").split(",")] + [os.environ.get("ELEVENLABS_API_KEY", "")]
    return list(dict.fromkeys(k for k in keys if k))


class KeyDead(Exception):
    pass


def _dead_reason(status: int, body: bytes) -> str | None:
    """Why this response means 'use another key', or None. 401/402/quota: dead for good; 429: rest."""
    text = body.decode(errors="replace").lower()
    if status in (401, 402) or (status >= 400 and ("quota" in text or "credits" in text)):
        return "dead"
    if status == 429:
        return "rest"
    return None


class ElevenTTS(ClauseTTS):
    uses_tone = True
    """voice: 'son' -> ELEVENLABS_VOICE_SON (default george), 'daughter' -> ELEVENLABS_VOICE_DAUGHTER (default
    alice), a preset name, or a raw voice id. Each voice keeps its own model and settings (presets above)."""
    name = "elevenlabs"
    FEMALE = {"alice", "sarah"}

    def __init__(self):
        self.http = httpx.AsyncClient(timeout=30, limits=httpx.Limits(keepalive_expiry=600))
        self.keys = api_keys()
        if not self.keys:
            raise RuntimeError("TTS_PROVIDER=elevenlabs needs ELEVENLABS_API_KEYS or ELEVENLABS_API_KEY")
        self.resting: dict[int, float] = {}  # key index -> usable again at (monotonic); inf = dead
        # ELEVENLABS_VOICE_ID (round 6) still names the son voice if ELEVENLABS_VOICE_SON isn't set
        self.son = os.environ.get("ELEVENLABS_VOICE_SON") or os.environ.get("ELEVENLABS_VOICE_ID") or "george"
        self.daughter = os.environ.get("ELEVENLABS_VOICE_DAUGHTER") or "alice"
        self.voice = self.son
        self.model = self._cfg(self.son)[0]
        if os.environ.get("TTS_FALLBACK", "sarvam") != "none":  # a failed clause is spoken by Sarvam instead
            from .sarvam import SarvamTTS

            self.fallback = SarvamTTS()

    def resolve(self, voice: str | None) -> str:
        if voice == "daughter":
            return self.daughter
        if voice and (voice.lower() in PRESETS or re.fullmatch(r"[A-Za-z0-9]{20}", voice)):
            return voice.lower() if voice.lower() in PRESETS else voice
        return self.son  # 'son', nothing, or a Sarvam speaker name from the user's settings

    def persona(self, voice: str) -> str:
        return "daughter" if voice == self.daughter or voice in self.FEMALE else "son"

    def _cfg(self, voice: str, model: str | None = None) -> tuple[str, str, dict]:
        """(model, voice id, voice_settings) for a resolved voice. ELEVENLABS_MODEL forces the model (eleven_v3 or
        eleven_flash_v2_5); ELEVENLABS_STABILITY/_SIMILARITY/_SPEED override the flash knobs."""
        p = PRESETS.get(voice.lower(), {"voice": voice, "model": FLASH, "stability": 0.7, "similarity_boost": 0.75, "speed": 0.9})
        model = model or os.environ.get("ELEVENLABS_MODEL") or p["model"]
        if model.startswith("eleven_v3"):  # v3: stability 0.5 ('Natural') + similarity, and never `speed`
            return model, p["voice"], {"stability": 0.5, "similarity_boost": 0.9}
        st, sim, sp = FLASH_SETTINGS.get(voice.lower(), (p.get("stability", 0.7), p.get("similarity_boost", 0.75), p.get("speed", 0.9)))
        if p["model"] != V3 and voice.lower() not in FLASH_SETTINGS:
            st, sim, sp = p["stability"], p["similarity_boost"], p.get("speed", 0.9)
        settings = {
            "stability": float(os.environ.get("ELEVENLABS_STABILITY", st)),
            "similarity_boost": float(os.environ.get("ELEVENLABS_SIMILARITY", sim)),
            "style": 0.0,
            "use_speaker_boost": True,
            "speed": float(os.environ.get("ELEVENLABS_SPEED", sp)),
        }  # ~0.9 for elders
        return model, p["voice"], settings

    def cache_key(self, voice: str) -> str:
        return json.dumps(self._cfg(voice), sort_keys=True)

    async def stream(self, text, lang, voice=None, session="voice"):
        async with aclosing(super().stream(text, lang, voice, session)) as g:  # barge-in closes the HTTP stream too
            async for b in g:
                yield b

    async def _api(self, text: str, lang: str, voice: str, tone: str | None = None) -> AsyncIterator[bytes]:
        """v3 with the line's tone tag; if v3 errors or its first byte is slower than V3_FIRST_BYTE_S, the clause is
        spoken by flash instead (not cached as v3). Every key gone raises KeyDead -> ClauseTTS hands it to Sarvam."""
        model = self._cfg(voice)[0]
        if not model.startswith("eleven_v3"):
            async for b in self._post(text, lang, voice, model):
                yield b
            return
        t0 = time.perf_counter()
        gen = self._post(f"{tone or DEFAULT_TONE} {text}", lang, voice, model)
        try:
            first = await asyncio.wait_for(anext(gen), V3_FIRST_BYTE_S)
        except (KeyDead, StopAsyncIteration):
            raise
        except Exception as e:  # an error or a slow first byte (TimeoutError): flash speaks this clause
            await gen.aclose()
            why = "slow" if isinstance(e, TimeoutError) else f"{type(e).__name__}: {e}"[-120:]
            log.warning("eleven_v3 %s after %.0f ms; flash speaks this clause", why, (time.perf_counter() - t0) * 1000)
            mark("voice", "tts_v3_fallback", (time.perf_counter() - t0) * 1000, provider="elevenlabs", why=why[:60])
            async for b in self._post(text, lang, voice, FLASH):
                yield NoCache(b)
            return
        yield first
        async for b in gen:
            yield b

    async def _post(self, text: str, lang: str, voice: str, model: str) -> AsyncIterator[bytes]:
        model, voice_id, settings = self._cfg(voice, model)
        body = {"text": text, "model_id": model, "voice_settings": settings}
        if model in LANG_CODE_MODELS:
            body["language_code"] = lang.split("-")[0]
        for i, key in enumerate(self.keys):
            if self.resting.get(i, 0) > time.monotonic():
                continue
            carry = b""
            async with self.http.stream(
                "POST",
                f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/stream",
                params={"output_format": "pcm_16000"},
                json=body,
                headers={"xi-api-key": key},
            ) as r:
                if r.status_code != 200:
                    err = await r.aread()
                    why = _dead_reason(r.status_code, err)
                    if why is None:  # a real error for this request (bad voice id, bad text): not the key's fault
                        raise RuntimeError(f"elevenlabs {r.status_code}: {err[:200]!r}")
                    self.resting[i] = float("inf") if why == "dead" else time.monotonic() + REST_S
                    log.warning(
                        "elevenlabs key #%d %s (%s); trying the next key",
                        i + 1,
                        "is dead for this session" if why == "dead" else f"rests {REST_S} s",
                        r.status_code,
                    )
                    continue
                async for b in r.aiter_bytes():
                    b = carry + b
                    b, carry = (b, b"") if len(b) % 2 == 0 else (b[:-1], b[-1:])
                    if b:
                        yield b
                return
        raise KeyDead("no usable ElevenLabs key left")  # ClauseTTS hands the clause to Sarvam

    async def warm(self, lang: str = "hi-IN", phrases: list[str] | None = None, voices: tuple = ("son", "daughter")) -> None:
        await self.http.get("https://api.elevenlabs.io/v1/models", headers={"xi-api-key": self.keys[0]})  # TLS, no chars
        await super().warm(lang, phrases, voices)
        if self.fallback:  # so a failover doesn't also pay Sarvam's cold TLS (measured 1.4 s cold)
            await self.fallback.warm(lang, phrases, voices)
