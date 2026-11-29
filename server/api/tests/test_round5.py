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
    assert p["qr_payload"].startswith("maga://pair?") and q == {
        "host": "10.0.2.2:8700",
        "tenant": "maga",
        "user": "amma",
        "code": p["code"],
    }
    assert client.post("/v1/pair/claim", json={"code": p["code"]}).json() == {
        "tenant": "maga",
        "user": "amma",
        "name": "Amma",
        "lang": "hi-IN",
        "mode": "instruct",
    }
    assert client.post("/v1/pair/claim", json={"code": p["code"]}).status_code == 404  # used
    assert client.post(f"{B}/users/nobody/pair").status_code == 404
    from api import store

    old = client.post(f"{B}/users/amma/pair").json()["code"]
    store.update("pair_codes", {"code": old}, expires_at=time.time() - 1)
    assert client.post("/v1/pair/claim", json={"code": old}).status_code == 404  # expired


def test_experts_list_and_per_parent_toggle(client, monkeypatch):
    monkeypatch.setitem(
        sys.modules,
        "experts",
        SimpleNamespace(
            list=lambda: [{"name": "health", "title": "Health", "goal": "g", "built": True}],
            load_card=lambda n: {"sources": [{"type": "wikipedia"}], "tools": ["alert_family"]},
        ),
    )
    assert client.get("/v1/experts").json() == [
        {"name": "health", "title": "Health", "goal": "g", "built": True, "sources": ["wikipedia"], "tools": ["alert_family"]}
    ]
    assert client.get(f"{B}/users/amma/settings").json()["experts_enabled"] == ["health"]
    client.patch(f"{B}/users/amma/settings", json={"experts_enabled": ["health", "finance"]})
    seen = {}
    monkeypatch.setattr(stubs.StubBrain, "set_experts", lambda self, s, names: seen.update(names=names), raising=False)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        frames(ws, idle)  # connected
        speak(ws)
        frames(ws, idle)  # the turn is over
    assert seen["names"] == ["health", "finance"]


def test_memory_view(client, monkeypatch):
    assert client.get(f"{B}/users/amma/memory").status_code == 503  # engine without the list API
    facts = [{"id": 7, "kind": "medication", "text": "amma takes Metformin 500 mg", "ts": 1.0, "source": "medication:1"}]
    got = {}
    monkeypatch.setattr(
        stubs.StubEngine,
        "list_facts",
        lambda self, t, u, kind=None, q=None, limit=100: got.update(kind=kind, q=q, limit=limit) or facts,
        raising=False,
    )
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
    assert len(letters) == 1 and letters[0]["guardian"] == "ravi" and letters[0]["text"].startswith("Maga's daily letter, ")


def test_action_refs_links_and_a_routine_nudge(client, monkeypatch):
    async def respond(self, turn, context, mode, verdict):
        yield "भजन लगा रहा हूँ।"
        yield stubs.ToolCall(id="y1", name="play_youtube", args={"video_id": "AETFvQonfV8", "query": "hanuman chalisa"})

    monkeypatch.setattr(stubs.StubBrain, "respond", respond)
    engine = client.app.state.v.engine
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        speak(ws)
        tool = frames(ws, lambda k, m: k == "tool")[-1][1]
        ws.send_json({"type": "tool_result", "id": tool["id"], "ok": True, "data": {"title": "Shree Hanuman Chalisa"}})
        frames(ws, idle)
        ws.send_json(
            {
                "type": "notification",
                "app": "com.whatsapp",
                "app_label": "WhatsApp",
                "title": "Ravi",
                "text": "Amma see this https://example.org/temple-timings",
                "ts": 1,
            }
        )
        r = client.post(f"{B}/users/amma/nudge-now", params={"routine": "bhajan"}).json()
        assert r == {"ok": True, "routine": "Morning bhajans", "connected": True}
        confirm = frames(ws, lambda k, m: k == "confirm")[-1][1]
        assert confirm["question"] == "माँ, सुबह के भजन लगा दूँ?"
        ws.send_json({"type": "tool_result", "id": confirm["id"], "ok": True, "data": {"confirmed": True}})
        out = frames(ws, lambda k, m: k == "tool")
        play = out[-1][1]
        assert play["name"] == "play_youtube" and play["args"] == {"video_id": "AETFvQonfV8", "query": "Shree Hanuman Chalisa"}
        assert [m for k, m in out if k == "say"][-1]["text"] == "लगा रहा हूँ।"
        ws.send_json({"type": "tool_result", "id": play["id"], "ok": True, "data": {}})
        frames(ws, idle)
    from api import session

    sit = "\n".join(i.text for i in session.SITUATIONS[("maga", "amma")].items())
    assert '"video_id": "AETFvQonfV8"' in sit and '"url": "https://www.youtube.com/watch?v=AETFvQonfV8"' in sit
    assert "https://example.org/temple-timings from Ravi (WhatsApp)" in sit
    episode = engine.written[-1][2]
    assert 'Action: played \'hanuman chalisa\' on YouTube (ok) | ref {"video_id": "AETFvQonfV8"' in episode
    assert "Link from Ravi via WhatsApp: https://example.org/temple-timings" in episode
    assert client.post(f"{B}/users/amma/nudge-now", params={"routine": "bhajan"}).json()["connected"] is False
    assert client.post(f"{B}/users/amma/nudge-now", params={"routine": "golf"}).status_code == 404


def test_schedule_parsing():
    from api.proactive import parse_schedule

    assert parse_schedule("daily at 7:00 AM") == (None, "07:00")
    assert parse_schedule("every Tuesday") == ({1}, "09:00")
    assert parse_schedule("daily in the evening") == (None, "18:00")
    assert parse_schedule("daily at 9:00 PM") == (None, "21:00")
    assert parse_schedule("whenever") == (None, None)
