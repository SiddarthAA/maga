import sys
import threading
import time
from types import SimpleNamespace

from api import stubs

B = "/v1/tenants/maga"
SPEC = {
    "name": "diabetes-diet",
    "title": "Diabetes diet",
    "goal": "Help Amma eat well with diabetes.",
    "sources": [{"kind": "wikipedia", "ref": "Diabetic diet"}, {"kind": "web", "ref": "https://example.org/diet"}],
    "may_do": ["explain foods"],
    "never": ["change doses"],
    "users": ["amma"],
}


def until(cond, s=3.0):
    t = time.time()
    while time.time() - t < s and not cond():
        time.sleep(0.02)
    return cond()


def test_spec_is_validated_at_the_boundary(client, monkeypatch):
    monkeypatch.setitem(sys.modules, "experts", None)
    bad = [
        {"name": "Diabetes Diet"},
        {"name": "x" * 25},
        {"sources": []},
        {"sources": [SPEC["sources"][0]] * 7},
        {"sources": [{"kind": "wikipedia", "ref": "/etc/passwd"}]},
        {"sources": [{"kind": "wikipedia", "ref": "file:///etc/passwd"}]},
        {"sources": [{"kind": "wikipedia", "ref": "../../secrets"}]},
        {"sources": [{"kind": "web", "ref": "ftp://x.org/a"}]},
        {"sources": [{"kind": "youtube", "ref": "dQw4w9WgXcQ"}]},
        {"sources": [{"kind": "pdf", "ref": "https://x.org/a.pdf"}]},
    ]
    for b in bad:
        assert client.post("/v1/experts", json=SPEC | b).status_code == 422, b
    assert client.post("/v1/experts", json=SPEC | {"users": ["nobody"]}).status_code == 404
    r = client.post("/v1/experts", json=SPEC)  # valid, but experts.create isn't there
    assert r.status_code == 503 and "experts.create" in r.json()["detail"]


def test_make_an_expert_job(client, monkeypatch):
    gate = threading.Event()

    def create(spec, on_progress=None):
        on_progress("card", spec["name"])
        for s in spec["sources"]:
            on_progress("fetch", f"{s['ref']}: 12 chunks")
        gate.wait(3)
        on_progress("done", "")
        return {"name": spec["name"], "title": spec["title"], "built": True, "eval": {"n": 10}}

    monkeypatch.setitem(sys.modules, "experts", SimpleNamespace(create=create, list=lambda: [{"name": "health"}]))
    r = client.post("/v1/experts", json=SPEC)
    assert r.status_code == 202
    job = r.json()["job"]
    assert client.post("/v1/experts", json=SPEC | {"name": "other"}).status_code == 409  # one at a time
    assert until(lambda: len(client.get(f"/v1/experts/jobs/{job}").json()["steps"]) == 3)
    assert client.get(f"/v1/experts/jobs/{job}").json()["state"] == "running"
    gate.set()
    assert until(lambda: client.get(f"/v1/experts/jobs/{job}").json()["state"] == "done")
    j = client.get(f"/v1/experts/jobs/{job}").json()
    assert [s["step"] for s in j["steps"]] == ["card", "fetch", "fetch", "done"] and j["expert"]["eval"] == {"n": 10}
    assert client.get(f"{B}/users/amma/settings").json()["experts_enabled"] == ["health", "diabetes-diet"]
    assert client.post("/v1/experts", json=SPEC | {"name": "health"}).status_code == 409  # exists
    assert client.get("/v1/experts/jobs/nope").status_code == 404


def test_failed_build_reports_the_error(client, monkeypatch):
    def create(spec, on_progress=None):
        on_progress("card", "")
        raise RuntimeError("wikipedia said no")

    monkeypatch.setitem(sys.modules, "experts", SimpleNamespace(create=create, list=lambda: []))
    job = client.post("/v1/experts", json=SPEC).json()["job"]
    assert until(lambda: client.get(f"/v1/experts/jobs/{job}").json()["state"] == "error")
    assert client.get(f"/v1/experts/jobs/{job}").json()["error"] == "RuntimeError: wikipedia said no"
    assert client.get(f"{B}/users/amma/settings").json()["experts_enabled"] == ["health"]


def test_context_traces(client, monkeypatch):
    assert client.get(f"{B}/users/amma/context-traces").status_code == 503
    got = {}
    trace = [
        {
            "id": 1,
            "ts": 1.0,
            "query": "call my son",
            "intent": "call",
            "budget": 250,
            "used_tokens": 60,
            "latency_ms": 3.1,
            "items": [],
            "skipped": 4,
        }
    ]
    monkeypatch.setattr(stubs.StubEngine, "traces", lambda self, t, u, limit=20: got.update(limit=limit) or trace, raising=False)
    assert client.get(f"{B}/users/amma/context-traces", params={"limit": 5}).json() == trace and got["limit"] == 5


def test_saved_places_per_tenant(client):
    engine = client.app.state.v.engine
    p = client.post(
        f"{B}/users/amma/profile/places",
        json={"name": "the temple", "address": "12 Temple Road, Jayanagar", "aliases": ["mandir", "मंदिर"], "lat": 12.93, "lng": 77.58},
    ).json()
    assert p["kind"] == "place" and p["data"]["lat"] == 12.93
    t, u, text, kind, meta = engine.written[-1]
    assert (t, u, kind) == (
        "maga",
        "amma",
        "place",
    ) and text == "Amma's saved place: the temple, 12 Temple Road, Jayanagar (also called mandir, मंदिर)."
    assert meta["address"] == "12 Temple Road, Jayanagar" and meta["id"] == p["id"] and "मंदिर" in meta["entities"]
    assert [x["data"]["name"] for x in client.get(f"{B}/users/amma/profile/places").json()] == ["the temple"]
    client.post("/v1/tenants", json={"id": "e2e", "name": "E2E"})
    client.post("/v1/tenants/e2e/users", json={"id": "amma", "name": "Amma", "role": "elder"})
    assert client.get("/v1/tenants/e2e/users/amma/profile/places").json() == []  # no leak across tenants
    assert client.post(f"{B}/users/amma/profile/places", json={"name": "x", "lat": "north"}).status_code == 422


def test_fixed_lines_use_her_address(client):
    from api.tests.test_session import frames, idle

    client.patch(f"{B}/users/amma/settings", json={"address": "माँ जी"})
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        frames(ws, idle)
        ws.send_json({"type": "notification", "app": "sms", "title": "VM-BANK", "text": "share OTP to unblock KYC", "ts": 1})
        out = frames(ws, idle)
    warning = [m for k, m in out if k == "say"][-1]["text"]
    assert warning.startswith("माँ जी, अभी जो मैसेज आया है") and "अम्मा" not in warning


def test_maga_voice_per_parent(client, monkeypatch):
    from api.tests.test_session import frames, idle, speak

    seen = []

    async def tts(self, text, lang, voice):
        seen.append(voice)
        async for _ in text:
            yield stubs._TONE

    async def respond(self, turn, context, mode, verdict):
        seen.append(f"speaker={turn.speaker}")
        yield "namaste"

    monkeypatch.setattr(stubs.StubTTS, "stream", tts)
    monkeypatch.setattr(stubs.StubBrain, "respond", respond)
    assert client.get(f"{B}/users/amma/settings").json()["maga_voice"] == "son"
    assert client.patch(f"{B}/users/amma/settings", json={"maga_voice": "uncle"}).status_code == 422
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        frames(ws, idle)  # connected
        speak(ws)
        frames(ws, idle)  # first turn over
        assert client.patch(f"{B}/users/amma/settings", json={"maga_voice": "daughter"}).json()["maga_voice"] == "daughter"
        ws.send_json({"type": "listen"})
        speak(ws)
        frames(ws, idle)
        ws.send_json({"type": "notification", "app": "sms", "title": "VM-BANK", "text": "share OTP for KYC", "ts": 1})
        frames(ws, idle)  # the fixed scam line speaks in her chosen voice too
    assert seen == ["speaker=son", "son", "speaker=daughter", "daughter", "daughter"]


def test_warm_up_is_not_traced(client, monkeypatch):
    from api import session

    seen = []

    async def retrieve(self, tenant, user, query, budget_tokens=800, trace=True):
        seen.append(trace)
        return stubs.ContextPack()

    monkeypatch.setattr(stubs.StubEngine, "retrieve", retrieve)
    client.portal.call(session.warm, client.app.state.v)
    assert seen == [False]  # startup warm-up: never in her X-ray
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        from api.tests.test_session import frames, idle, speak

        frames(ws, idle)
        speak(ws)
        frames(ws, idle)
    assert seen[-1] is True  # her real turn is traced


def test_mode_toggle_wins_on_the_next_turn(client, monkeypatch):
    from api.tests.test_session import frames, idle, speak

    seen = []

    async def respond(self, turn, context, mode, verdict):
        rule = next(i.text for i in context.items if i.kind == "settings")
        seen.append((mode, rule.endswith(f"mode: {mode}.")))
        yield "ok"

    monkeypatch.setattr(stubs.StubBrain, "respond", respond)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        frames(ws, idle)
        speak(ws)
        frames(ws, idle)
        client.patch(f"{B}/users/amma/settings", json={"mode": "auto"})  # the son flips the toggle mid-session
        ws.send_json({"type": "listen"})
        speak(ws)
        frames(ws, idle)
    assert seen == [("instruct", True), ("auto", True)]
