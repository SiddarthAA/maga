"""Interfaces between the verticals. Owned by lead; see context/contracts.md.

Each layer is a Protocol so providers swap by config (.env), never by editing callers.
Everything is scoped by (tenant, user): the engine is multi-tenant, Maga is one tenant.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import AsyncIterator, Literal, Protocol

Mode = Literal["instruct", "auto"]
Lang = str  # BCP-47, e.g. "hi-IN", "kn-IN", "en-IN"


@dataclass
class Turn:
    """One user utterance after STT. `text` is the English pivot (what brain and context see);
    `native` is what she actually said (captions, logs). The reply is generated in `lang`."""
    tenant: str
    user: str
    session: str
    text: str
    lang: Lang
    ts: float
    native: str = ""
    speaker: str = "son"  # who Maga speaks as for this parent: "son" | "daughter" (settings.maga_voice); drives Hindi self-gender


# --- voice -------------------------------------------------------------------

@dataclass
class Transcript:
    text: str                 # in her language (captions)
    final: bool
    lang: Lang
    english: str | None = None  # English pivot; set on finals (Sarvam speech-to-English)


class STT(Protocol):
    def stream(self, audio: AsyncIterator[bytes], lang: Lang) -> AsyncIterator[Transcript]:
        """16 kHz mono s16le PCM in; partial and final transcripts out."""
        ...


class TTS(Protocol):
    def stream(self, text: AsyncIterator[str], lang: Lang, voice: str) -> AsyncIterator[bytes]:
        """Text chunks in (as the LLM streams); 16 kHz mono s16le PCM out."""
        ...


# --- context -----------------------------------------------------------------

@dataclass
class ContextItem:
    text: str
    kind: str          # "person" | "routine" | "preference" | "episode" | "fact" | ...
    source: str        # id of the node/edge/chunk it came from
    score: float


@dataclass
class ContextPack:
    items: list[ContextItem] = field(default_factory=list)
    tokens: int = 0
    ms: float = 0.0

    def render(self) -> str:
        return "\n".join(f"- [{i.kind}] {i.text}" for i in self.items)


class ContextEngine(Protocol):
    async def retrieve(self, tenant: str, user: str, query: str, budget_tokens: int = 800) -> ContextPack: ...
    async def write(self, tenant: str, user: str, text: str, kind: str = "episode", meta: dict | None = None) -> None: ...


# --- guard -------------------------------------------------------------------

Risk = Literal["safe", "suspicious", "scam", "emergency"]
Source = Literal["user", "notification", "screen"]


@dataclass
class Verdict:
    risk: Risk
    reason: str = ""
    confidence: float = 1.0   # guard's confidence in `risk`; unsure scams are downgraded to silent 'suspicious'


class Guard(Protocol):
    async def check(self, tenant: str, user: str, text: str, source: Source) -> Verdict:
        """Runs on every input before the brain acts on it."""
        ...


# --- brain -------------------------------------------------------------------

@dataclass
class ToolCall:
    id: str
    name: str          # see the tool table in context/contracts.md
    args: dict


@dataclass
class ToolResult:
    id: str
    ok: bool
    data: dict = field(default_factory=dict)


class Brain(Protocol):
    def respond(self, turn: Turn, context: ContextPack, mode: Mode, verdict: Verdict) -> AsyncIterator[str | ToolCall]:
        """Streams text chunks (for TTS) interleaved with tool calls.
        The caller runs each ToolCall and passes results back via `tool_result`."""
        ...

    def tool_result(self, session: str, result: ToolResult) -> None: ...


# --- factories (how backend plugs the verticals in; selected by .env) ----------
# voice.make_stt() -> STT        voice.make_tts() -> TTS
# brain.make_brain() -> Brain    brain.make_guard() -> Guard
# context.make_engine() -> ContextEngine
# Each package exposes these from its __init__.py. Backend falls back to stubs if one is missing.
