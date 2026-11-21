"""Brain.respond with a scripted LLM (no network): text chunking, tool round trips, the auto gate, instruct pointing."""
import asyncio
import time

from core.contracts import ContextPack, ToolCall, ToolResult, Turn, Verdict
from brain import brain as B


def scripted(monkeypatch, fn):
    async def stream(model, system, messages, tools, force=None, max_tokens=500):
        for ev in fn(model, [t["name"] for t in tools], force, messages):
            yield ev
    monkeypatch.setattr(B.llm, "stream", stream)
    monkeypatch.setattr(B, "mark", lambda *a, **k: None)


def run(brain, mode, device, text="x"):
    """Drive respond() the way the backend does; returns the items it produced."""
    async def go():
        out = []
        turn = Turn("maga", "amma", "s1", text, "hi-IN", time.time())
        async for item in brain.respond(turn, ContextPack(), mode, Verdict("safe")):
            out.append(item)
            if isinstance(item, ToolCall):
                brain.tool_result("s1", device(item))
        return out
    return asyncio.run(go())


def test_chunks_and_tool(monkeypatch):
    def fn(model, tools, force, msgs):
        if "strong" in model:  # the speculative strong call: must be ignored
            yield "WRONG"
            return
        yield from ["अम्मा, अभी Ravi को ", "call कर रहा हूँ। ", "ठीक है"]
        yield ToolCall("c1", "call_contact", {"name": "Ravi"})
    scripted(monkeypatch, fn)
    b = B.LLMBrain()
    b.fast, b.strong = "fast", "strong"
    out = run(b, "auto", lambda c: ToolResult(c.id, True))
    assert out == ["अम्मा, अभी Ravi को call कर रहा हूँ।", " ठीक है", ToolCall("c1", "call_contact", {"name": "Ravi"})]
    assert len(b.history["s1"]) == 2


def test_handover_to_strong(monkeypatch):
    def fn(model, tools, force, msgs):
        if model == "fast":
            yield ToolCall("d", "think_deeper", {})
        else:
            yield "मैं यहीं हूँ।"
    scripted(monkeypatch, fn)
    b = B.LLMBrain()
    b.fast, b.strong = "fast", "strong"
    assert run(b, "auto", lambda c: ToolResult(c.id, True)) == ["मैं यहीं हूँ।"]


CAB = {"app": "com.ubercab", "nodes": [{"id": 1, "text": "Temple", "clickable": True},
                                        {"id": 2, "text": "Confirm UberGo ₹182", "clickable": True}]}
PICKED = {"app": "com.ubercab", "nodes": [{"id": 2, "text": "Confirm UberGo ₹182", "clickable": True}]}


def test_auto_gate_stops_at_payment(monkeypatch):
    def fn(model, tools, force, msgs):
        if force == "act":
            screen = msgs[-1]["content"][0]["text"].split("Screen:")[1]
            yield ToolCall("a", "act", {"action": "tap", "node_id": "1" if "Temple" in screen else "2", "risk": "none", "say": "बुक करूँ?"})
        elif "ui_task" in tools and len(msgs) == 1:
            yield ToolCall("u", "ui_task", {"goal": "book a cab to the temple"})
    scripted(monkeypatch, fn)
    b = B.LLMBrain()
    b.fast, b.strong = "fast", "strong"
    screens = iter([CAB, PICKED])

    def device(c):
        if c.name == "read_screen":
            return ToolResult(c.id, True, next(screens))
        if c.name == "confirm":
            return ToolResult(c.id, True, {"confirmed": False})  # she says no
        return ToolResult(c.id, True)
    names = [x.name if isinstance(x, ToolCall) else "say" for x in run(b, "auto", device)]
    # tap Temple, then the ₹ button is gated: ring it, ask, she says no, so it is never tapped
    assert names == ["read_screen", "say", "ui_action", "read_screen", "highlight", "confirm", "say"], names


def test_instruct_points(monkeypatch):
    def fn(model, tools, force, msgs):
        if force == "point":
            done = "Font size" not in msgs[-1]["content"][0]["text"].split("Screen:")[1]
            yield ToolCall("p", "point", {"node_id": "7", "say": "नीचे Font size दबाइए।", "hint": "यहाँ", "done": done})
        elif "guide" in tools and len(msgs) == 1:
            yield ToolCall("g", "guide", {"goal": "make the text bigger"})
    scripted(monkeypatch, fn)
    b = B.LLMBrain()
    b.fast, b.strong = "fast", "strong"
    screens = iter([{"app": "settings", "nodes": [{"id": 7, "text": "Font size"}]}, {"app": "settings", "nodes": [{"id": 8, "text": "Done"}]}])
    out = run(b, "instruct", lambda c: ToolResult(c.id, True, next(screens) if c.name == "read_screen" else {}))
    calls = [x for x in out if isinstance(x, ToolCall)]
    assert [c.name for c in calls] == ["read_screen", "highlight", "read_screen"]
    assert calls[1].args == {"node_id": "7", "hint": "यहाँ"}
