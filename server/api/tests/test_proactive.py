import sys
import time
from types import SimpleNamespace

from api import stubs
from api.tests.test_session import done, frames, idle, speak

B = "/v1/tenants/maga"
MED = {"name": "Metformin", "dose": "500 mg", "times": ["21:00"], "food": "after dinner", "spoken": "मेटफॉर्मिन पाँच सौ"}


def until(cond, s=3.0):
    t = time.time()
    while time.time() - t < s:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_reminder_spoken_and_confirmed_on_the_card(client):
    client.post(f"{B}/users/amma/profile/medications", json=MED)
    engine = client.app.state.v.engine
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        frames(ws, idle)
        r = client.post(f"{B}/users/amma/remind-now", params={"med": "metformin", "retry_s": 5, "escalate_s": 10}).json()
        assert r["connected"] and r["medication"] == "Metformin 500 mg" and r["slot"] == "night"
        out = frames(ws, lambda k, m: k == "confirm")
        assert [m for k, m in out if k == "say"][0]["text"] == "माँ, रात की दवाई का समय हो गया। मेटफॉर्मिन पाँच सौ लीजिए।"
        assert out[-1][1]["question"] == "दवाई ले ली?"
        ws.send_json({"type": "tool_result", "id": out[-1][1]["id"], "ok": True, "data": {"confirmed": True}})
        frames(ws, idle)
    assert until(lambda: any(w[3] == "dose_event" for w in engine.written))
    ev = next(w for w in engine.written if w[3] == "dose_event")
    assert ev[4]["medication"] == "Metformin" and ev[4]["status"] == "taken"
    assert client.get(f"{B}/alerts").json() == []
    doses = client.get(f"{B}/users/amma/doses", params={"since": time.time() - 60}).json()
    assert [(d["medication"], d["status"], d["slot"]) for d in doses] == [("Metformin", "taken", "night")]


def test_reminder_taken_by_voice(client, monkeypatch):
    client.post(f"{B}/users/amma/profile/medications", json=MED)
    monkeypatch.setattr(stubs.StubSTT, "native", "हाँ मैंने दवाई ले ली")
    monkeypatch.setattr(stubs.StubSTT, "english", "Yes, I took the medicine")
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        frames(ws, idle)
        client.post(f"{B}/users/amma/remind-now", params={"med": "met", "retry_s": 5, "escalate_s": 10})
        frames(ws, lambda k, m: k == "confirm")
        speak(ws)  # the confirm opened a voice window
        frames(ws, idle)
    assert until(lambda: any(w[3] == "dose_event" and w[4]["status"] == "taken" for w in client.app.state.v.engine.written))


def test_reminder_escalates_to_the_guardian(client):
    client.post(f"{B}/users/amma/profile/medications", json=MED)
    r = client.post(f"{B}/users/amma/remind-now", params={"med": "Metformin", "retry_s": 0.05, "escalate_s": 0.1}).json()
    assert not r["connected"]
    assert until(lambda: client.get(f"{B}/alerts").json())
    a = client.get(f"{B}/alerts").json()[0]
    assert a["severity"] == "attention" and a["text"] == \
        "Amma hasn't taken their night medicine, Metformin 500 mg, due at 9:00 PM. Maga reminded them twice."
    assert any(w[3] == "dose_event" and w[4]["status"] == "missed" for w in client.app.state.v.engine.written)
    assert client.get(f"{B}/users/amma/doses").json()[0]["status"] == "missed"
    assert client.post(f"{B}/users/amma/remind-now", params={"med": "insulin"}).status_code == 404


def test_summary_now(client):
    from api import store
    store.log_activity("maga", "amma", "dose_taken", "Metformin 500 mg (night) via confirm")
    store.log_activity("maga", "amma", "dose_missed", "Amlodipine 5 mg (morning)")
    store.log_activity("maga", "amma", "scam", "warned her about a scam message via SMS")
    store.log_activity("maga", "amma", "action", "played 'Hanuman Chalisa' on YouTube")
    out = client.post(f"{B}/summary-now", params={"send": False}).json()["guardians"]
    text = out["ravi"]
    assert text.startswith("Maga's daily letter, ") and "Amma:" in text and "Amma missed Amlodipine 5 mg (morning)." in text
    assert "Amma took 1 medicine dose with Maga today." in text and "Maga stopped 1 scam message." in text
    assert "Hanuman Chalisa" in text and len(text.splitlines()) <= 10 and "via" not in text


def test_language_follows_her_each_turn(client, monkeypatch):
    seen = {}

    async def stream(self, audio, lang):
        seen["stt_lang"] = lang
        async for _ in audio:
            pass
        yield stubs.Transcript(text="please call Ravi", final=True, lang="en-IN", english="please call Ravi")

    async def respond(self, turn, context, mode, verdict):
        seen["turn_lang"] = turn.lang
        yield "Calling Ravi."

    async def tts(self, text, lang, voice):
        seen["tts_lang"] = lang
        async for _ in text:
            yield stubs._TONE
    monkeypatch.setattr(stubs.StubSTT, "stream", stream)
    monkeypatch.setattr(stubs.StubBrain, "respond", respond)
    monkeypatch.setattr(stubs.StubTTS, "stream", tts)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "auto"})
        speak(ws)
        frames(ws, done)
    assert seen == {"stt_lang": "auto", "turn_lang": "en-IN", "tts_lang": "en-IN"}


def test_experts_ask(client, monkeypatch):
    monkeypatch.setitem(sys.modules, "experts", None)  # not built yet
    assert client.post("/v1/experts/health/ask", json={"question": "x"}).status_code == 503
    fake = SimpleNamespace(ask=lambda name, q, tenant=None, user=None: {"answer": f"{name}: {q}", "citations": ["wiki"]})
    monkeypatch.setitem(sys.modules, "experts", fake)
    r = client.post("/v1/experts/health/ask", json={"question": "Is Metformin taken after food?", "user": "amma"}).json()
    assert r == {"answer": "health: Is Metformin taken after food?", "citations": ["wiki"]}


def test_experts_ask_passes_asker(client, monkeypatch):
    got = {}

    def ask(name, q, tenant=None, user=None, asker=None):
        got.update(tenant=tenant, user=user, asker=asker)
        return {"answer": "ok", "citations": []}
    monkeypatch.setitem(sys.modules, "experts", SimpleNamespace(ask=ask))
    client.post("/v1/experts/health/ask", json={"question": "How is Amma's sugar?", "tenant": "maga", "user": "amma",
                                                 "asker": "siddarth"})
    assert got == {"tenant": "maga", "user": "amma", "asker": "siddarth"}


def test_reminder_clocks_dont_wait_for_the_card_and_the_card_says_what(client):
    """Pixel F8 + F9: retry at retry_s and the missed alert at escalate_s, counted from the first reminder; the confirm
    carries kind/medication/user; the card nobody answered is closed."""
    client.post(f"{B}/users/amma/profile/medications", json=MED)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        frames(ws, idle)
        t0 = time.time()
        client.post(f"{B}/users/amma/remind-now", params={"med": "metformin", "retry_s": 0.5, "escalate_s": 1.2})
        first = frames(ws, lambda k, m: k == "confirm")[-1][1]
        assert first == {"type": "confirm", "id": first["id"], "question": "दवाई ले ली?", "kind": "reminder",
                         "medication": "Metformin 500 mg", "user": "amma"}
        out = frames(ws, lambda k, m: k == "say" and "याद दिला रहा हूँ" in m["text"])  # she ignored it
        assert time.time() - t0 < 5  # not after the card's own 60 s
        assert {"type": "confirm_done", "id": first["id"], "confirmed": False} in [m for k, m in out]  # replaced
        second = frames(ws, lambda k, m: k == "confirm")[-1][1]
        assert until(lambda: client.get(f"{B}/alerts").json(), 5)
        assert time.time() - t0 < 8
        done_ = frames(ws, lambda k, m: k == "confirm_done" and m["id"] == second["id"])[-1][1]
        assert done_["confirmed"] is False
    assert client.get(f"{B}/users/amma/doses").json()[-1]["status"] == "missed"


def test_yes_to_a_reminder_is_acknowledged(client, monkeypatch):
    """Pixel F10: after her yes, Maga says the dose is noted (brain's dose_noted line); proactive speech isn't ttfa."""
    import json
    import os
    client.post(f"{B}/users/amma/profile/medications", json=MED)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        frames(ws, idle)
        client.post(f"{B}/users/amma/remind-now", params={"med": "metformin", "retry_s": 5, "escalate_s": 10})
        c = frames(ws, lambda k, m: k == "confirm")[-1][1]
        ws.send_json({"type": "tool_result", "id": c["id"], "ok": True, "data": {"confirmed": True}})
        said = frames(ws, lambda k, m: k == "say" and "लिख लिया" in m["text"])
        frames(ws, idle)
    assert said
    stages = [json.loads(line)["stage"] for line in open(os.environ["LATENCY_LOG"])]
    assert "proactive" in stages


def test_a_dose_maga_logs_reaches_the_sons_today(client, monkeypatch):
    """e2e medicine r4: missed by escalation, then 'मैंने अभी दवाई ले ली' -> brain's remember{kind:'dose_event'}:
    /doses shows one 'taken' (late, via voice) in place of the missed row; a repeat within 10 min is logged once."""
    client.post(f"{B}/users/amma/profile/medications", json=MED | {"times": ["08:00"]})
    client.post(f"{B}/users/amma/remind-now", params={"med": "metformin", "retry_s": 0.05, "escalate_s": 0.1})
    assert until(lambda: [d["status"] for d in client.get(f"{B}/users/amma/doses").json()] == ["missed"])

    async def respond(self, turn, context, mode, verdict):
        yield "बहुत अच्छा माँ, मैंने लिख लिया है।"
        c = stubs.ToolCall(id=f"d{turn.ts}", name="remember", args={"fact": "amma took her medicine", "kind": "dose_event",
                                                                    "taken": True, "medication": "Metformin"})
        yield c
        self.results.pop(c.id, None)
    monkeypatch.setattr(stubs.StubBrain, "respond", respond)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        frames(ws, idle)
        speak(ws)
        frames(ws, idle)
        ws.send_json({"type": "listen"})
        speak(ws)
        frames(ws, idle)
    doses = client.get(f"{B}/users/amma/doses").json()
    assert [(d["medication"], d["status"], d["late"], d["via"]) for d in doses] == [("Metformin", "taken", True, "voice")]
    assert any(w[3] == "dose_event" and w[4]["status"] == "taken" and w[4]["late"] for w in client.app.state.v.engine.written)
