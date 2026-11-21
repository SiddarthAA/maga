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
    """One user utterance after STT."""
    tenant: str
    user: str
    session: str
    text: str
    lang: Lang
    ts: float


# --- voice -------------------------------------------------------------------

@dataclass
class Transcript:
    text: str
    final: bool
    lang: Lang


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
