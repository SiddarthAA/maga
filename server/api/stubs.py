"""Stand-ins for voice/brain/context so the pipeline runs before those packages land.

`load()` imports the real factories and falls back to these per vertical.
MAGA_STUBS=all (or a comma list like "stt,brain") forces stubs, e.g. in tests.
A vertical whose provider key is missing from the environment is stubbed too (mock mode for keyless review);
MAGA_STUBS=none turns that off.
"""

from __future__ import annotations

import array
import importlib
import logging
import math
import os
import uuid
from types import SimpleNamespace

from core.contracts import ContextPack, ToolCall, ToolResult, Transcript, Verdict

log = logging.getLogger("api.stubs")
RATE = 16000


class StubSTT:
    """Emits one partial, then a fixed final when the utterance ends (end_of_speech) or after 2 s of audio."""

    native, english = "नमस्ते मागा", "Hello Maga"

    async def stream(self, audio, lang):
        n = 0
        async for chunk in audio:
            if not n:
                yield Transcript(text=self.native.split()[0], final=False, lang=lang)
            n += len(chunk)
            if n >= 2 * RATE * 2:
                yield Transcript(text=self.native, final=True, lang=lang, english=self.english)
                n = 0
        if n:
            yield Transcript(text=self.native, final=True, lang=lang, english=self.english)


_TONE = array.array("h", (int(6000 * math.sin(2 * math.pi * 440 * i / RATE)) for i in range(RATE // 10))).tobytes()


class StubTTS:
    """100 ms of a 440 Hz tone per text chunk."""

    async def stream(self, text, lang, voice):
        async for _ in text:
            yield _TONE


class StubBrain:
    """Says "namaste amma". If the turn mentions calling, it calls Ravi (exercises the tool path)."""

    def __init__(self):
        self.results: dict[str, ToolResult] = {}

    async def respond(self, turn, context, mode, verdict):
        if "call" not in turn.text.lower():
            yield "namaste amma"
            return
        yield "Ravi ko phone laga rahi hoon."
        call = ToolCall(id=uuid.uuid4().hex[:8], name="call_contact", args={"name": "Ravi"})
        yield call
        ok = self.results.pop(call.id, ToolResult(call.id, False)).ok
        yield "Phone lag gaya." if ok else "Phone nahi laga."

    def tool_result(self, session, result):
        self.results[result.id] = result


class StubGuard:
    WORDS = ("otp", "kyc", "lottery", "blocked")

    async def check(self, tenant, user, text, source):
        hit = next((w for w in self.WORDS if w in text.lower()), None)
        return Verdict("scam", f"stub rule: '{hit}'") if hit else Verdict("safe")


class StubEngine:
    def __init__(self):
        self.written: list[tuple] = []
        self.households: dict[tuple, list] = {}

    def set_household(self, tenant, household, members, share_personal=True):
        self.households[(tenant, household)] = list(members)

    async def retrieve(self, tenant, user, query, budget_tokens=800):
        return ContextPack()

    async def write(self, tenant, user, text, kind="episode", meta=None):
        self.written.append((tenant, user, text, kind, meta))


FACTORIES = {  # name -> (module, factory, stub)
    "stt": ("voice", "make_stt", StubSTT),
    "tts": ("voice", "make_tts", StubTTS),
    "brain": ("brain", "make_brain", StubBrain),
    "guard": ("brain", "make_guard", StubGuard),
    "engine": ("context", "make_engine", StubEngine),
}


def keyless() -> set[str]:
    """The verticals whose selected provider has no key in the environment (aws uses ~/.aws, so never counted)."""
    e = os.environ.get
    key = {"openai": e("OPENAI_API_KEY"), "sarvam": e("SARVAM_API_KEY"), "elevenlabs": e("ELEVENLABS_API_KEY") or e("ELEVENLABS_API_KEYS")}
    pick = {
        "brain": e("LLM_PROVIDER", "openai"),
        "guard": e("LLM_PROVIDER", "openai"),
        "stt": e("STT_PROVIDER", "sarvam"),
        "tts": e("TTS_PROVIDER", "sarvam"),
    }
    return {v for v, p in pick.items() if p in key and not key[p]}


def load() -> SimpleNamespace:
    forced = {s.strip() for s in os.environ.get("MAGA_STUBS", "").split(",") if s.strip()}
    if "none" not in forced and (missing := keyless()):
        log.warning("mock mode: no key for %s, using stubs (set the keys in .env, or MAGA_STUBS=none)", sorted(missing))
        forced |= missing
    out = {}
    for name, (mod, fn, stub) in FACTORIES.items():
        if "all" in forced or name in forced:
            out[name] = stub()
            continue
        try:
            out[name] = getattr(importlib.import_module(mod), fn)()
            log.warning("vertical %s: real %s.%s", name, mod, fn)
        except Exception as e:  # missing package or broken provider: keep the pipeline alive
            log.warning("vertical %s: STUB (%s.%s unavailable: %r)", name, mod, fn, e)
            out[name] = stub()
    return SimpleNamespace(**out, real={k: not isinstance(v, FACTORIES[k][2]) for k, v in out.items()})
