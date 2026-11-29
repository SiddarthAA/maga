"""Brain vertical: LLM gateway, Maga persona, guard, auto/instruct screen loops.

    from brain import make_brain, make_guard
    brain, guard = make_brain(), make_guard()
    verdict = await guard.check(tenant, user, text, "user")      # or "notification" / "screen"
    async for item in brain.respond(turn, pack, mode, verdict):    # str chunks for TTS, or ToolCall
        ...  # on ToolCall: run it, then brain.tool_result(turn.session, ToolResult(...)) before pulling the next item
Models come from LLM_PROVIDER / LLM_FAST_MODEL / LLM_STRONG_MODEL (see brain/llm.py).

Also: confirm_answer(text) -> True/False/None for a spoken answer to a pending confirm ("हाँ", "ले ली", "I took it", "अभी नहीं");
await summarize_day(elder, events) -> 5-6 English lines for the son's 8 PM Telegram; brain.expects_reply(session);
brain.expert_answers(session) -> health-expert answers with citations for the family view;
await suggest_line(user, nudge, lang) -> one gentle yes/no suggestion in her language for proactive nudges;
fixed_lines(tenant, user, lang, speaker) -> every fixed line for that parent and speaker ('son'|'daughter'), to pre-cache TTS.
"""

from .brain import LLMBrain, confirm_answer, fixed_lines, suggest_line, summarize_day  # noqa: F401  (backend/voice helpers)
from .guard import RuleLLMGuard


def make_brain() -> LLMBrain:
    return LLMBrain()


def make_guard() -> RuleLLMGuard:
    return RuleLLMGuard()
