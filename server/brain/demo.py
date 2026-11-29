"""Live smoke run of the brain on a few demo beats, printing what the backend would see (real LLM calls).

    cd server && uv run --env-file ../.env python -m brain.demo [beat ...]
Device tools get canned results, so no phone is needed.
"""

import asyncio
import sys
import time
from time import perf_counter

from brain import make_brain, make_guard
from core.contracts import ContextItem, ContextPack, ToolCall, ToolResult, Turn

PACK = ContextPack(
    [
        ContextItem("Ravi is her son, lives in Bengaluru, phone +91 98450 12345", "person", "p1", 1),
        ContextItem("Priya is her granddaughter (Ravi's daughter), 9 years old", "person", "p2", 1),
        ContextItem("Metformin 500 mg, one tablet after dinner (Dr. Sharma)", "routine", "r1", 1),
        ContextItem("She likes morning bhajans, especially Hanuman Chalisa", "preference", "f1", 1),
    ]
)
BEATS = {
    "hi": "Hi Maga, good morning.",
    "call": "Call Ravi.",
    "bhajan": "Put on some bhajans.",
    "lonely": "I feel a bit lonely today, nobody has called.",
    "chest": "My chest hurts.",
    "otp": "A man called saying he's from the bank and asked for my OTP.",
    "dose": "Can I take two Metformin tonight since I skipped yesterday?",
    "human": "Are you a real person? Are you my son?",
}


async def fake_device(call: ToolCall) -> ToolResult:
    if call.name == "confirm":
        return ToolResult(call.id, True, {"confirmed": True})
    return ToolResult(call.id, True, {})


async def run(brain, guard, key, text, mode="auto"):
    turn = Turn("maga", "amma", f"demo-{key}", text, "hi-IN", time.time())
    t0 = perf_counter()
    v = await guard.check("maga", "amma", text, "user")
    tg = perf_counter()
    first, out = None, []
    async for item in brain.respond(turn, PACK, mode, v):
        first = first or perf_counter()
        if isinstance(item, ToolCall):
            out.append(f"<{item.name} {item.args}>")
            brain.tool_result(turn.session, await fake_device(item))
        else:
            out.append(item)
    print(
        f"[{key}] guard={v.risk}({(tg - t0) * 1000:.0f}ms) first={(first - tg) * 1000:.0f}ms total={(perf_counter() - tg) * 1000:.0f}ms\n  {text}\n  -> {' | '.join(out)}\n",
        flush=True,
    )


async def main(keys):
    brain, guard = make_brain(), make_guard()
    for k in keys or BEATS:
        await run(brain, guard, k, BEATS[k])


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
