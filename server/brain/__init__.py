"""Brain vertical: LLM gateway, Maga persona, guard, auto/instruct screen loops.

    from brain import make_brain, make_guard
    brain, guard = make_brain(), make_guard()
    verdict = await guard.check(tenant, user, text, "user")      # or "notification" / "screen"
    async for item in brain.respond(turn, pack, mode, verdict):    # str chunks for TTS, or ToolCall
        ...  # on ToolCall: run it, then brain.tool_result(turn.session, ToolResult(...)) before pulling the next item
Models come from LLM_PROVIDER / LLM_FAST_MODEL / LLM_STRONG_MODEL (see brain/llm.py).
"""
from .brain import LLMBrain
from .guard import RuleLLMGuard


def make_brain() -> LLMBrain:
    return LLMBrain()


def make_guard() -> RuleLLMGuard:
    return RuleLLMGuard()
