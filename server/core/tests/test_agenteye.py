"""The AgentEye emitter against a local stub server (no network)."""

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from core import agenteye
from core.contracts import ToolCall

KEY = "test-key-0123456789"


@pytest.fixture
def stub(monkeypatch):
    agenteye.flush(10)  # events other tests queued go out before the stub takes over
    posts: list[list[dict]] = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            assert self.path == "/events" and self.headers["Authorization"] == f"Bearer {KEY}"
            lines = [json.loads(x) for x in self.rfile.read(int(self.headers["Content-Length"])).decode().splitlines()]
            posts.append(lines)
            ok = sum(all(k in e for k in ("session_id", "agent_id", "type", "timestamp")) for e in lines)
            body = json.dumps({"accepted": ok, "skipped": len(lines) - ok}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("AGENTEYE_URL", f"http://127.0.0.1:{srv.server_port}")
    monkeypatch.setenv("AGENTEYE_KEY", KEY)
    monkeypatch.setenv("AGENTEYE_ENV", "test")
    agenteye._secret_values.cache_clear()
    yield posts
    srv.shutdown()
    agenteye._secret_values.cache_clear()


def test_batches_required_fields_and_trimming(stub):
    for i in range(120):
        agenteye.emit(
            "s1",
            "maga",
            "tool_use",
            tool_name="read_screen",
            tool_call_id=str(i),
            input={"big": "word " * 3000, "api_key": "x", "note": f"key {KEY}"},
            output={"app": "com.ubercab", "nodes": [{"text": f"n{j}"} for j in range(30)]},
        )
    assert agenteye.flush(10)
    events = [e for batch in stub for e in batch]
    assert len(events) == 120 and len(stub) >= 3 and max(map(len, stub)) <= agenteye.BATCH
    assert agenteye.LAST == {"accepted": len(stub[-1]), "skipped": 0}
    e = events[0]
    assert (e["session_id"], e["agent_id"], e["type"], e["environment"]) == ("s1", "maga", "tool_use", "test")
    assert e["timestamp"].endswith("Z")
    assert len(e["input"]["big"]) < 4100 and "api_key" not in e["input"] and KEY not in json.dumps(e)
    assert e["output"] == {"screen": "com.ubercab", "nodes": 30, "labels": [f"n{j}" for j in range(12)]}


def test_model_stream_pairs_and_swallows_usage(stub):
    async def provider():
        yield "नमस्ते"
        yield ToolCall("c1", "open_ride", {"place": "temple"})
        yield {"input_tokens": 12, "output_tokens": 5, "stop_reason": "tool_use"}

    async def run():
        agenteye.enter("turn-x", "maga")
        msgs = [{"role": "user", "content": [{"text": "hi"}, {"image": "b64"}]}]
        return [ev async for ev in agenteye.model_stream("m", "sys", msgs, [{"name": "open_ride"}], provider())]

    got = asyncio.run(run())
    assert got[0] == "नमस्ते" and isinstance(got[1], ToolCall) and len(got) == 2
    assert agenteye.flush(5)
    req, res = [e for b in stub for e in b]
    assert req["type"] == "model_request" and req["messages"] == [{"role": "user", "content": "hi\n[image]"}]
    assert res["type"] == "model_response" and (res["input_tokens"], res["output_tokens"]) == (12, 5)
    assert res["session_id"] == "turn-x" and res["content"] == "नमस्ते" and res["tool_calls"][0]["name"] == "open_ride"


def test_noop_when_unset(monkeypatch):
    monkeypatch.delenv("AGENTEYE_URL", raising=False)
    monkeypatch.delenv("AGENTEYE_KEY", raising=False)
    before = agenteye._q.unfinished_tasks
    agenteye.emit("s", "a", "agent_start")
    agenteye.error(RuntimeError("x"))
    assert agenteye._q.unfinished_tasks == before == 0
