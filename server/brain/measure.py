"""First-token and total latency for a short Hindi reply, per candidate model, from this machine.

    cd server && uv run --env-file ../.env python -m brain.measure [n]
Prints one line per model; results are recorded in docs/research/brain.md.
"""

import asyncio
import statistics as st
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import boto3
import openai

SYS = "You are Maga, a warm, patient helper for an elderly Indian woman. Reply in Hindi (Devanagari), code-mixed like she speaks, in one or two short spoken sentences."
USER = "Good morning Maga, I couldn't sleep well last night."
OPENAI = [
    "gpt-4o-mini",
    "gpt-4.1-mini",
    "gpt-5-nano",
    "gpt-5-mini",
    "gpt-5.4-nano",
    "gpt-5.4-mini",
    "gpt-5.6-luna",
    "gpt-6-luna",
    "gpt-4.1",
    "gpt-4o",
    "gpt-5.5",
    "gpt-6.2-sol",
    "gpt-6.1-terra",
]
BEDROCK = ["us.anthropic.claude-haiku-5-5", "us.anthropic.claude-sonnet-5-5"]

oa, br = openai.OpenAI(), boto3.client("bedrock-runtime", region_name="us-west-2")


def run_openai(model):
    t, first, text = time.perf_counter(), None, ""
    for effort in ("none", "minimal", None):  # newest models take "none", gpt-5 takes "minimal", 4.x takes nothing
        try:
            s = oa.chat.completions.create(
                model=model,
                stream=True,
                max_completion_tokens=200,
                messages=[{"role": "system", "content": SYS}, {"role": "user", "content": USER}],
                **({"reasoning_effort": effort} if effort else {}),
            )
            break
        except openai.BadRequestError:
            continue
    for ch in s:
        d = ch.choices[0].delta.content if ch.choices else None
        if d:
            first = first or time.perf_counter()
            text += d
    return first - t, time.perf_counter() - t, text


def run_bedrock(model):
    t, first, text = time.perf_counter(), None, ""
    r = br.converse_stream(
        modelId=model,
        system=[{"text": SYS}],
        messages=[{"role": "user", "content": [{"text": USER}]}],
        inferenceConfig={"maxTokens": 200},
        # Haiku 5.5 thinks by default; Sonnet 5.5 rejects "disabled" and doesn't think unless asked
        **({"additionalModelRequestFields": {"thinking": {"type": "disabled"}}} if "haiku" in model else {}),
    )
    for ev in r["stream"]:
        d = ev.get("contentBlockDelta", {}).get("delta", {}).get("text")
        if d:
            first = first or time.perf_counter()
            text += d
    return first - t, time.perf_counter() - t, text


def bench(model, n):
    fn = run_bedrock if model.startswith("us.") else run_openai
    try:
        xs = [fn(model) for _ in range(n)]
    except Exception as e:
        return f"{model:32s} ERR {str(e)[:120]}"
    ft, tot = [x[0] * 1000 for x in xs], [x[1] * 1000 for x in xs]
    hi = sum(any("\u0900" <= c <= "\u097f" for c in x[2]) for x in xs)  # replies in Devanagari
    return f"{model:32s} first p50={st.median(ft):5.0f}ms min={min(ft):5.0f}  total p50={st.median(tot):5.0f}ms  hi={hi}/{n}  | {xs[0][2][:60]!r}"


async def bench_tool(model, n):
    """Time until a complete tool call for "call Ravi" through the gateway (routing latency)."""
    from brain import llm
    from core.contracts import ToolCall

    tools = [
        {
            "name": "call_contact",
            "description": "Phone someone.",
            "parameters": {"type": "object", "properties": {"name": {"type": "string"}}},
        },
        {
            "name": "play_youtube",
            "description": "Play a video.",
            "parameters": {"type": "object", "properties": {"query": {"type": "string"}}},
        },
    ]
    msgs = [{"role": "user", "content": [{"text": "Please call Ravi for me."}]}]

    async def one():
        t = time.perf_counter()
        async for ev in llm.stream(model, SYS, msgs, tools):
            if isinstance(ev, ToolCall):
                assert ev.name == "call_contact", ev
                return (time.perf_counter() - t) * 1000

    xs = [await one() for _ in range(n)]
    return f"{model:32s} tool call p50={st.median(xs):5.0f}ms min={min(xs):5.0f} n={n}"


if __name__ == "__main__":
    tool = sys.argv[1:2] == ["tools"]  # `python -m brain.measure tools 5 gpt-5.4-mini ...` times a tool call instead
    args = sys.argv[1 + tool :]
    n = int(args[0]) if args else 3
    models = args[1:] or OPENAI + BEDROCK
    if tool:  # sequential: the gateway's async clients live on one event loop

        async def all_tools():
            for m in models:
                print(await bench_tool(m, n), flush=True)

        asyncio.run(all_tools())
    else:
        with ThreadPoolExecutor(4) as ex:  # 4 models at a time; runs within a model stay sequential
            for line in ex.map(lambda m: bench(m, n), models):
                print(line, flush=True)
