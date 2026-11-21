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


CAB = {"app": "com.ubercab", "nodes": [{"id": 0, "text": "Where to?"}, {"id": 1, "text": "Temple", "clickable": True},
                                        {"id": 2, "text": "Confirm UberGo ₹182", "clickable": True}]}
PICKED = {"app": "com.ubercab", "nodes": [{"id": 2, "text": "Confirm UberGo ₹182", "clickable": True}]}


def test_auto_gate_stops_at_payment(monkeypatch):
    def fn(model, tools, force, msgs):
        if force == "act":
            screen = msgs[-1]["content"][0]["text"].split("Screen:")[1]
            yield ToolCall("a", "act", {"action": "tap", "node_id": "1" if "Temple" in screen else "[2]", "risk": "none", "say": "बुक करूँ?"})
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
    out = run(b, "auto", device)
    names = [x.name if isinstance(x, ToolCall) else "say" for x in out]
    assert next(x for x in out if isinstance(x, ToolCall) and x.name == "ui_action").args == {"action": "tap", "node_id": 1}
    # tap Temple, then the ₹ button is gated: ask, she says no, so it is never tapped
    assert names == ["read_screen", "ui_action", "read_screen", "confirm", "say"], names


def test_instruct_points(monkeypatch):
    def fn(model, tools, force, msgs):
        if "guide" in tools and len(msgs) == 1:
            yield ToolCall("g", "guide", {"goal": "make the text bigger"})
        elif not tools:  # the pointing call: tag first, streamed in pieces
            screen = msgs[-1]["content"][0]["text"].split("Screen:")[1]
            yield from (["[POI", "NT:7:यहाँ दबाइए] नीचे Font size ", "दबाइए।"] if "Font size" in screen else ["[DONE] शाबाश अम्मा!"])
    scripted(monkeypatch, fn)
    b = B.LLMBrain()
    b.fast, b.strong, b.point_model = "fast", "strong", "fast"
    screens = iter([{"app": "settings", "w": 1080, "h": 2400, "nodes": [{"id": 7, "text": "Font size"}]},
                    {"app": "settings", "nodes": [{"id": 7, "text": "Font size"}]},  # timed out, nothing changed
                    {"app": "settings", "nodes": [{"id": 8, "text": "Large"}]}])
    taps = iter([(False, {"error": "timeout"}), (True, {"tapped": True})])

    def device(c):
        if c.name == "read_screen":
            return ToolResult(c.id, True, next(screens))
        return ToolResult(c.id, *next(taps)) if c.name == "highlight" else ToolResult(c.id, True)
    out = run(b, "instruct", device)
    names = [x.name if isinstance(x, ToolCall) else x for x in out]
    # speak first, then highlight (the app answers it on her tap); a timeout repeats the hint once, simpler
    assert names == ["read_screen", "नीचे Font size दबाइए।", "highlight", "read_screen", "अम्मा, जो गोला दिख रहा है, वहाँ दबाइए।",
                     "highlight", "read_screen", "शाबाश अम्मा!"], names
    assert out[2].args == {"node_id": 7, "hint": "यहाँ दबाइए"}


def test_point_tag_and_jpeg_size():
    assert B.point_tag("[POI") is None
    assert B.point_tag("[POINT:#12:Font size] hi")[1:6] == ("12", None, None, "Font size", "node")
    assert B.point_tag("[POINT:-3,40] x")[5] == "xy"
    assert B.point_tag("नमस्ते")[0] is False
    jpg = "/9j/4AAQSkZJRgABAQAAAQABAAD/wAARCAUAAkADASIAAhEBAxEB/8QAFAABAAAAAAAAAAAAAAAAAAAACf/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AKp//2Q=="
    assert B.jpeg_size(jpg) == (576, 1280)


def test_auto_hands_over_payment_app(monkeypatch):
    def fn(model, tools, force, msgs):
        if force == "act":
            yield ToolCall("a", "act", {"action": "tap", "node_id": "3", "risk": "none", "say": ""})
        elif "ui_task" in tools and len(msgs) == 1:
            yield ToolCall("u", "ui_task", {"goal": "pay the electricity bill"})
    scripted(monkeypatch, fn)
    b = B.LLMBrain()
    b.fast, b.strong = "fast", "strong"
    gpay = {"app": "com.google.android.apps.nbu.paisa.user", "nodes": [{"id": 3, "text": "Pay ₹1,450", "clickable": True}]}
    out = run(b, "auto", lambda c: ToolResult(c.id, True, gpay if c.name == "read_screen" else {}))
    names = [x.name if isinstance(x, ToolCall) else "say" for x in out]
    assert names == ["read_screen", "say", "highlight"], names  # never a ui_action inside a payment app
