"""LLM gateway: one streaming interface over OpenAI and Bedrock (Converse stream).

    async for ev in llm.stream(model, system, messages, tools, force="act"):
        ev is a str (text delta) or a ToolCall (complete, emitted when its arguments are done)

Messages are provider-neutral: {"role": "user"|"assistant", "content": [part, ...]} where a part is
{"text": str} | {"image": jpeg_b64} | {"tool_call": ToolCall} | {"tool_result": (id, text)}.
Tools are {"name", "description", "parameters": JSON schema}. Structured output = a forced tool.
The provider is picked from the model id: anything containing "anthropic" goes to Bedrock.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
from collections.abc import AsyncIterator

from core import agenteye
from core.contracts import ToolCall

# Measured 2026-11-21 from the dev laptop (docs/research/brain.md, `python -m brain.measure`).
DEFAULTS = {
    "openai": ("gpt-5.4-mini", "gpt-5.5"),
    "bedrock": ("us.anthropic.claude-haiku-5-5", "us.anthropic.claude-sonnet-5-5"),
}


def models() -> tuple[str, str]:
    """(fast, strong) from LLM_PROVIDER / LLM_FAST_MODEL / LLM_STRONG_MODEL."""
    fast, strong = DEFAULTS[os.environ.get("LLM_PROVIDER", "openai")]
    return os.environ.get("LLM_FAST_MODEL", fast), os.environ.get("LLM_STRONG_MODEL", strong)


def stream(
    model: str, system: str, messages: list[dict], tools: list[dict] | None = None, force: str | None = None, max_tokens: int = 500
) -> AsyncIterator[str | ToolCall]:
    fn = _bedrock if "anthropic" in model else _openai
    return agenteye.model_stream(model, system, messages, tools, fn(model, system, messages, tools or [], force, max_tokens))


async def structured(model: str, system: str, messages: list[dict], tool: dict, max_tokens: int = 300) -> dict:
    """Force one tool call and return its arguments (falls back to {} if the model answers in text)."""
    async for ev in stream(model, system, messages, [tool], force=tool["name"], max_tokens=max_tokens):
        if isinstance(ev, ToolCall):
            return ev.args
    return {}


# --- OpenAI ------------------------------------------------------------------

_oa = None
_effort: dict[str, str | None] = {}  # per model: the reasoning_effort it accepts ("none" on 5.1+, "minimal" on 5, absent on 4.x)


def _oa_messages(system: str, messages: list[dict]) -> list[dict]:
    out = [{"role": "system", "content": system}]
    for m in messages:
        parts = m["content"]
        if m["role"] == "assistant":
            calls = [p["tool_call"] for p in parts if "tool_call" in p]
            msg = {"role": "assistant", "content": "".join(p.get("text", "") for p in parts) or None}
            if calls:
                msg["tool_calls"] = [
                    {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": json.dumps(c.args, ensure_ascii=False)}}
                    for c in calls
                ]
            out.append(msg)
            continue
        out += [{"role": "tool", "tool_call_id": p["tool_result"][0], "content": p["tool_result"][1]} for p in parts if "tool_result" in p]
        rest = [
            {"type": "text", "text": p["text"]}
            if "text" in p
            else {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{p['image']}"}}
            for p in parts
            if "text" in p or "image" in p
        ]
        if rest:
            out.append({"role": "user", "content": rest})
    return out


async def _openai(model, system, messages, tools, force, max_tokens):
    global _oa
    import openai

    if _oa is None:  # long keep-alive so a pause between her turns doesn't drop the TLS connection
        import httpx

        _oa = openai.AsyncOpenAI(http_client=httpx.AsyncClient(timeout=60, limits=httpx.Limits(keepalive_expiry=600)))
    kw = dict(
        model=model,
        stream=True,
        max_completion_tokens=max_tokens,
        messages=_oa_messages(system, messages),
        stream_options={"include_usage": True},
    )
    if tools:
        kw["tools"] = [{"type": "function", "function": t} for t in tools]
        if force:
            kw["tool_choice"] = {"type": "function", "function": {"name": force}}
    efforts = [_effort[model]] if model in _effort else ["none", "minimal", None]
    for i, effort in enumerate(efforts):
        try:
            s = await _oa.chat.completions.create(**kw, **({"reasoning_effort": effort} if effort else {}))
            _effort[model] = effort
            break
        except openai.BadRequestError as e:
            if i == len(efforts) - 1 or "reasoning" not in str(e):
                raise
    calls: dict[int, list] = {}  # index -> [id, name, args_json]
    meta = {}  # usage + stop reason, for agenteye (llm.stream swallows it)
    async for ch in s:
        if ch.usage:
            meta.update(input_tokens=ch.usage.prompt_tokens, output_tokens=ch.usage.completion_tokens)
        if not ch.choices:
            continue
        meta["stop_reason"] = ch.choices[0].finish_reason or meta.get("stop_reason")
        d = ch.choices[0].delta
        if d.content:
            yield d.content
        for tc in d.tool_calls or []:
            c = calls.setdefault(tc.index, ["", "", ""])
            c[0] = tc.id or c[0]
            if tc.function:
                c[1] += tc.function.name or ""
                c[2] += tc.function.arguments or ""
    for cid, name, args in calls.values():
        yield ToolCall(cid, name, json.loads(args or "{}"))
    yield meta


# --- Bedrock -----------------------------------------------------------------

_br = None
_END = object()


def _br_part(p: dict) -> dict:
    if "text" in p:
        return {"text": p["text"]}
    if "image" in p:
        return {"image": {"format": "jpeg", "source": {"bytes": base64.b64decode(p["image"])}}}
    if "tool_call" in p:
        c = p["tool_call"]
        return {"toolUse": {"toolUseId": c.id, "name": c.name, "input": c.args}}
    tid, text = p["tool_result"]
    return {"toolResult": {"toolUseId": tid, "content": [{"text": text}]}}


async def _bedrock(model, system, messages, tools, force, max_tokens):
    global _br
    import boto3

    _br = _br or boto3.client("bedrock-runtime", region_name=os.environ.get("AWS_REGION", "us-west-2"))
    # Converse rejects empty text blocks, so drop them
    msgs = [{"role": m["role"], "content": [_br_part(p) for p in m["content"] if p.get("text", "x")]} for m in messages]
    kw = dict(modelId=model, system=[{"text": system}], messages=msgs, inferenceConfig={"maxTokens": max_tokens})
    if "haiku" in model:  # Haiku 5.5 thinks by default and returns no text on small budgets
        kw["additionalModelRequestFields"] = {"thinking": {"type": "disabled"}}
    if tools:
        kw["toolConfig"] = {
            "tools": [
                {"toolSpec": {"name": t["name"], "description": t["description"], "inputSchema": {"json": t["parameters"]}}} for t in tools
            ]
        }
        # Sonnet 5.5 rejects a forced toolChoice, so only Haiku gets forced
        if force and "sonnet" not in model:
            kw["toolConfig"]["toolChoice"] = {"tool": {"name": force}}

    loop, q = asyncio.get_running_loop(), asyncio.Queue()

    def pump():  # boto3 streams are sync; read on a thread and hand events to the loop
        try:
            for ev in _br.converse_stream(**kw)["stream"]:
                loop.call_soon_threadsafe(q.put_nowait, ev)
        except Exception as e:
            loop.call_soon_threadsafe(q.put_nowait, e)
        finally:
            loop.call_soon_threadsafe(q.put_nowait, _END)

    # ponytail: an abandoned stream keeps its thread until Bedrock finishes; fine at a few calls per turn
    loop.run_in_executor(None, pump)
    tool, meta = None, {}
    while (ev := await q.get()) is not _END:
        if isinstance(ev, Exception):
            raise ev
        if "contentBlockStart" in ev and "toolUse" in ev["contentBlockStart"]["start"]:
            t = ev["contentBlockStart"]["start"]["toolUse"]
            tool = [t["toolUseId"], t["name"], ""]
        elif "contentBlockDelta" in ev:
            d = ev["contentBlockDelta"]["delta"]
            if d.get("text"):
                yield d["text"]
            elif "toolUse" in d and tool:
                tool[2] += d["toolUse"].get("input", "")
        elif "contentBlockStop" in ev and tool:
            yield ToolCall(tool[0], tool[1], json.loads(tool[2] or "{}"))
            tool = None
        elif "messageStop" in ev:
            meta["stop_reason"] = ev["messageStop"].get("stopReason")
        elif "metadata" in ev:
            u = ev["metadata"].get("usage") or {}
            meta.update(input_tokens=u.get("inputTokens"), output_tokens=u.get("outputTokens"))
    yield meta  # usage + stop reason, for agenteye (llm.stream swallows it)
