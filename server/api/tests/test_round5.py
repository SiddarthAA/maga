import sys
import time
import urllib.parse
from types import SimpleNamespace

from api import stubs
from api.tests.test_session import frames, idle, speak

B = "/v1/tenants/maga"


def test_pairing_code_is_one_time(client, monkeypatch):
    monkeypatch.setenv("PUBLIC_HOST", "10.0.2.2:8700")
    p = client.post(f"{B}/users/amma/pair").json()
    assert len(p["code"]) == 6 and p["code"].isdigit() and p["expires_at"] > time.time() + 590
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(p["qr_payload"]).query))
    assert p["qr_payload"].startswith("maga://pair?") and q == {"host": "10.0.2.2:8700", "tenant": "maga", "user": "amma", "code": p["code"]}
    assert client.post("/v1/pair/claim", json={"code": p["code"]}).json() == \
        {"tenant": "maga", "user": "amma", "name": "Amma", "lang": "hi-IN", "mode": "instruct"}
    assert client.post("/v1/pair/claim", json={"code": p["code"]}).status_code == 404  # used
    assert client.post(f"{B}/users/nobody/pair").status_code == 404
    from api import store
    old = client.post(f"{B}/users/amma/pair").json()["code"]
    store.update("pair_codes", {"code": old}, expires_at=time.time() - 1)
    assert client.post("/v1/pair/claim", json={"code": old}).status_code == 404  # expired


def test_experts_list_and_per_parent_toggle(client, monkeypatch):
    monkeypatch.setitem(sys.modules, "experts", SimpleNamespace(
        list=lambda: [{"name": "health", "title": "Health", "goal": "g", "built": True}],
        load_card=lambda n: {"sources": [{"type": "wikipedia"}], "tools": ["alert_family"]}))
    assert client.get("/v1/experts").json() == [{"name": "health", "title": "Health", "goal": "g", "built": True,
                                                 "sources": ["wikipedia"], "tools": ["alert_family"]}]
    assert client.get(f"{B}/users/amma/settings").json()["experts_enabled"] == ["health"]
    client.patch(f"{B}/users/amma/settings", json={"experts_enabled": ["health", "finance"]})
    seen = {}
    monkeypatch.setattr(stubs.StubBrain, "set_experts", lambda self, s, names: seen.update(names=names), raising=False)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        speak(ws)
        frames(ws, idle)
    assert seen["names"] == ["health", "finance"]


def test_memory_view(client, monkeypatch):
    assert client.get(f"{B}/users/amma/memory").status_code == 503  # engine without the list API
    facts = [{"id": 7, "kind": "medication", "text": "amma takes Metformin 500 mg", "ts": 1.0, "source": "medication:1"}]
    got = {}
    monkeypatch.setattr(stubs.StubEngine, "list_facts", lambda self, t, u, kind=None, q=None, limit=100:
                        got.update(kind=kind, q=q, limit=limit) or facts, raising=False)
    monkeypatch.setattr(stubs.StubEngine, "forget_fact", lambda self, t, u, fid: fid == 7, raising=False)
    assert client.get(f"{B}/users/amma/memory", params={"kind": "medication", "q": "metformin", "limit": 5}).json() == facts
    assert got == {"kind": "medication", "q": "metformin", "limit": 5}
    assert client.delete(f"{B}/users/amma/memory/7").json() == {"ok": True}
    assert client.delete(f"{B}/users/amma/memory/8").status_code == 404


def test_letters_store_sent_summaries(client):
    client.post(f"{B}/summary-now", params={"send": False})
    assert client.get(f"{B}/summaries").json() == []  # only sent ones are letters
    client.post(f"{B}/summary-now")
    letters = client.get(f"{B}/summaries", params={"since": time.time() - 60}).json()
    assert len(letters) == 1 and letters[0]["guardian"] == "ravi" and letters[0]["text"].startswith("[Maga summary]")
