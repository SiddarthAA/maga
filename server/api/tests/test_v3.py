import sys
import time
from types import SimpleNamespace

from api import family, store, stubs
from api.tests.test_session import frames, idle, speak

B = "/v1/tenants/maga"


def test_memory_graph(client, monkeypatch):
    assert client.get(f"{B}/users/amma/memory/graph").status_code == 503
    g = {
        "nodes": [{"id": "amma", "label": "Amma", "kind": "person", "scope": "personal", "facts": []}],
        "edges": [],
        "center": "amma",
        "stats": {"facts": 0},
        "fact_nodes": {},
    }
    monkeypatch.setattr(stubs.StubEngine, "graph", lambda self, t, u: g, raising=False)
    assert client.get(f"{B}/users/amma/memory/graph").json() == g


def test_son_asks_about_her(client, monkeypatch):
    got = {}

    async def llm(name, pronouns, question, notes, today):
        got.update(name=name, question=question, today=today, notes=notes)
        return "Amma took her Amlodipine at today at 8:05 AM; Metformin is due at 21:00."

    monkeypatch.setattr(family, "llm_ask", llm)
    monkeypatch.setitem(client.app.state.v.real, "brain", True)
    monkeypatch.setattr(
        stubs.StubEngine,
        "traces",
        lambda self, t, u, limit=20: [{"id": 42, "items": [{"id": "personal:3"}, {"id": "household:7"}]}],
        raising=False,
    )
    store.insert("doses", tenant="maga", user="amma", medication="Amlodipine", status="taken", slot="morning", ts=time.time())
    r = client.post(f"{B}/users/amma/ask", json={"question": "Did Amma take her BP tablet?", "asker": "ravi"}).json()
    assert r == {
        "answer": "Amma took her Amlodipine at 8:05 AM; Metformin is due at 9:00 PM.",
        "trace_id": 42,
        "sources": ["personal:3", "household:7"],
    }
    assert got["name"] == "Amma" and got["today"]["doses"][0].startswith("Amlodipine (morning): taken")
    assert store.rows("select text from activity where kind='family_ask'")[0]["text"] == "ravi: Did Amma take her BP tablet?"
    assert client.post(f"{B}/users/amma/ask", json={"question": ""}).status_code == 422
    client.post(f"{B}/users/amma/ask", json={"question": "How is she?"})  # no asker: the household's guardian
    assert store.rows("select text from activity where kind='family_ask' order by id")[-1]["text"] == "ravi: How is she?"
    assert family.twelve("due at 21:00, then 08:00 and 8:05 AM") == "due at 9:00 PM, then 8:00 AM and 8:05 AM"


def test_expert_uses(client, monkeypatch):
    assert client.get("/v1/experts/health/uses").json() == []
    monkeypatch.setitem(sys.modules, "experts", SimpleNamespace(ask=lambda n, q, tenant=None, user=None: {"answer": "ok"}))
    client.post("/v1/experts/health/ask", json={"question": "Is Metformin taken after food?", "tenant": "maga", "user": "amma"})
    monkeypatch.setattr(
        stubs.StubBrain,
        "expert_answers",
        lambda self, s: [{"ts": 1, "user": "amma", "expert": "health", "question": "मेटफॉर्मिन किस लिए है?", "answer": "x", "citations": []}],
        raising=False,
    )
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        frames(ws, idle)
        speak(ws)
        frames(ws, idle)
        ws.send_json({"type": "listen"})
        speak(ws)
        frames(ws, idle)  # the same answer isn't logged twice
    uses = client.get("/v1/experts/health/uses", params={"tenant": "maga", "user": "amma"}).json()
    assert [(u["question"], u["origin"]) for u in uses] == [("मेटफॉर्मिन किस लिए है?", "parent"), ("Is Metformin taken after food?", "family")]
    assert uses[0]["ts"] >= uses[1]["ts"]
    assert client.get("/v1/experts/finance/uses").json() == []
    assert len(client.get("/v1/experts/health/uses", params={"limit": 1}).json()) == 1


def test_expert_draft(client, monkeypatch):
    monkeypatch.setitem(sys.modules, "experts", None)
    assert client.post("/v1/experts/draft", json={"line": "knee exercises for Amma"}).status_code == 503
    spec = {
        "name": "knee-care",
        "title": "Knee care",
        "goal": "Gentle knee exercises for Amma.",
        "sources": [{"kind": "wikipedia", "ref": "Knee"}],
        "may_do": [],
        "never": [],
        "users": ["amma"],
    }
    got = {}

    def draft(line, tenant=None, user=None):
        got.update(line=line, tenant=tenant, user=user)
        return spec

    monkeypatch.setitem(sys.modules, "experts", SimpleNamespace(draft=draft))
    r = client.post("/v1/experts/draft", json={"line": "knee exercises for Amma", "tenant": "maga", "user": "amma"})
    assert r.json() == spec and got == {"line": "knee exercises for Amma", "tenant": "maga", "user": "amma"}

    def broken(line, tenant=None, user=None):
        raise RuntimeError("model said no")

    monkeypatch.setitem(sys.modules, "experts", SimpleNamespace(draft=broken))
    r = client.post("/v1/experts/draft", json={"line": "x"})
    assert r.status_code == 502 and "model said no" in r.json()["detail"]
    assert client.post("/v1/experts/draft", json={"line": ""}).status_code == 422


def test_expert_draft_async_errors(client, monkeypatch):
    import asyncio

    from api import app as appmod

    async def draft(line, tenant=None, user=None):
        if line == "bad":
            raise ValueError("Tell me what the expert should help with.")
        if line == "slow":
            await asyncio.sleep(5)
        return {"name": "walks", "title": "Walks", "goal": "g", "sources": [], "may_do": [], "never": [], "users": []}

    monkeypatch.setitem(sys.modules, "experts", SimpleNamespace(draft=draft))
    monkeypatch.setattr(appmod, "DRAFT_TIMEOUT_S", 0.2)
    assert client.post("/v1/experts/draft", json={"line": "evening walks"}).json()["name"] == "walks"
    r = client.post("/v1/experts/draft", json={"line": "bad"})
    assert r.status_code == 422 and "what the expert" in r.json()["detail"]
    assert client.post("/v1/experts/draft", json={"line": "slow"}).status_code == 504
