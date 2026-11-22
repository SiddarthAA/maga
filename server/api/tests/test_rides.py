import time

from api import store, stubs
from api.tests.test_session import frames, idle, speak

B = "/v1/tenants/maga"
TRIP = {"vehicle": "Uber Auto", "place": "Temple", "fare": "₹142", "driver": "Ramesh Kumar", "plate": "KA 01 AB 1234",
        "otp": "4271", "eta": "4 min"}


def until(cond, s=3.0):
    t = time.time()
    while time.time() - t < s and not cond():
        time.sleep(0.02)
    return cond()


def test_family_ride_books_with_trip_and_otp_then_cancel_ride(client, monkeypatch):
    sent = []
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    monkeypatch.setattr(store, "telegram", lambda sev, text, raw=False: sent.append(text))
    seen = []

    async def run_task(self, turn, task, on_step, ask_family):
        seen.append(dict(task))
        if task.get("action") == "cancel_ride":
            assert await ask_family("Cancel the Uber Auto?", {})  # his request is the yes
            on_step("Tapped Cancel ride")
            task["result"] = {"ok": True, "state": "ride_cancelled", "reason": "Cancelled Amma's Uber Auto to Temple."}
            yield "माँ, गाड़ी कैंसल कर दी है।"
            return
        yield "माँ, सिद्धार्थ ने आपके लिए मंदिर की गाड़ी बुक करने को कहा है।"
        task["result"] = {"ok": True, "state": "booked", "reason": "Booked Uber Auto to Temple", "trip": TRIP}
    monkeypatch.setattr(stubs.StubBrain, "run_task", run_task, raising=False)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "auto", "lang": "hi-IN"})
        frames(ws, idle)
        tid = client.post(f"{B}/users/amma/tasks", json={"expert": "ride", "request": "auto to the temple", "asker": "ravi"}).json()["task"]
        assert until(lambda: client.get(f"/v1/tasks/{tid}").json()["state"] == "booked")
        t = client.get(f"/v1/tasks/{tid}").json()
        assert t["result"]["trip"] == TRIP and t["result"]["text"] == "Booked Uber Auto to Temple"
        assert client.get(f"{B}/users/amma/tasks").json()[0]["result"]["trip"]["otp"] == "4271"
        assert any("OTP 4271" in m and "Driver Ramesh Kumar, car KA 01 AB 1234" in m for m in sent)
        assert any("OTP 4271" in a["text"] for a in client.get(f"{B}/alerts").json())
        assert client.post(f"/v1/tasks/{tid}/cancel").status_code == 409  # not running any more
        r = client.post(f"/v1/tasks/{tid}/cancel_ride")
        assert r.status_code == 200 and r.json()["state"] == "running"
        assert until(lambda: client.get(f"/v1/tasks/{tid}").json()["state"] == "ride_cancelled")
        frames(ws, idle)
    assert seen[1]["action"] == "cancel_ride" and seen[1]["trip"]["plate"] == "KA 01 AB 1234"
    t = client.get(f"/v1/tasks/{tid}").json()
    assert "Confirmed for you: Cancel the Uber Auto?" in [s["text"] for s in t["steps"]]
    assert client.post(f"/v1/tasks/{tid}/cancel_ride").status_code == 409  # not booked any more


def test_a_failed_cancel_leaves_the_ride_booked(client, monkeypatch):
    async def run_task(self, turn, task, on_step, ask_family):
        if task.get("action") == "cancel_ride":
            task["result"] = {"ok": False, "state": "failed", "reason": "Uber showed no Cancel button."}
        else:
            task["result"] = {"ok": True, "state": "booked", "reason": "Booked", "trip": TRIP}
        yield "..."
    monkeypatch.setattr(stubs.StubBrain, "run_task", run_task, raising=False)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "auto", "lang": "hi-IN"})
        frames(ws, idle)
        tid = client.post(f"{B}/users/amma/tasks", json={"expert": "ride", "request": "auto to the temple"}).json()["task"]
        assert until(lambda: client.get(f"/v1/tasks/{tid}").json()["state"] == "booked")
        client.post(f"/v1/tasks/{tid}/cancel_ride")
        assert until(lambda: client.get(f"/v1/tasks/{tid}").json().get("error") == "Uber showed no Cancel button.")
        t = client.get(f"/v1/tasks/{tid}").json()
        assert t["state"] == "booked" and t["result"]["trip"]["otp"] == "4271"


def test_her_voice_ride_is_a_task(client, monkeypatch):
    async def respond(self, turn, context, mode, verdict):
        b = stubs.ToolCall(id="tb", name="task_begin", args={"expert": "ride", "request": turn.native})
        yield b
        tid = self.results.pop("tb").data["task_id"]
        c = stubs.ToolCall(id="ts", name="task_step", args={"task_id": tid, "text": "Opened Uber"})
        yield c
        self.results.pop("ts", None)
        d = stubs.ToolCall(id="tst", name="task_state", args={"task_id": tid, "state": "booked", "reason": "Booked", "trip": TRIP})
        yield d
        self.results.pop("tst", None)
        yield "गाड़ी बुक हो गई।"
    monkeypatch.setattr(stubs.StubBrain, "respond", respond)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "auto", "lang": "hi-IN"})
        frames(ws, idle)
        ws.send_json({"type": "text", "text": "मंदिर के लिए गाड़ी बुला दो", "lang": "hi-IN"})
        out = frames(ws, lambda k, m: k == "say")
        out += frames(ws, idle)
    t = client.get(f"{B}/users/amma/tasks").json()[0]
    assert (t["asker"], t["expert"], t["request"], t["state"]) == ("amma", "ride", "मंदिर के लिए गाड़ी बुला दो", "booked")
    assert t["result"]["trip"]["otp"] == "4271" and "Opened Uber" in [s["text"] for s in t["steps"]]
    banners = [m for k, m in out if k == "task"]
    assert banners and banners[-1]["state"] == "booked"  # the app knows the task id, so task_screen frames reach the son
    assert "tool" not in [k for k, m in out]  # server tools never go to the phone


def test_settings_mode_reaches_brain_even_when_the_app_starts_in_auto(client, monkeypatch):
    """Brain's repro (e2e/amma_e2e): instruct behaved like auto. settings.mode wins over the app's start{mode} every turn."""
    client.post("/v1/tenants", json={"id": "e2e", "name": "E2E"})
    client.post("/v1/tenants/e2e/users", json={"id": "amma_e2e", "name": "Amma", "role": "elder", "mode": "instruct"})
    modes = []

    async def respond(self, turn, context, mode, verdict):
        modes.append((mode, next(i.text for i in context.items if i.kind == "settings").endswith(f"mode: {mode}.")))
        yield "ok"
    monkeypatch.setattr(stubs.StubBrain, "respond", respond)
    with client.websocket_connect("/v1/session?tenant=e2e&user=amma_e2e") as ws:
        ws.send_json({"type": "start", "mode": "auto", "lang": "hi-IN"})
        frames(ws, idle)
        speak(ws)
        frames(ws, idle)
    assert modes == [("instruct", True)]
