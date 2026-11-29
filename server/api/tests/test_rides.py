import time

from api import store, stubs
from api.tests.test_session import frames, idle, speak

B = "/v1/tenants/maga"
TRIP = {
    "vehicle": "Uber Auto",
    "place": "Temple",
    "fare": "₹142",
    "driver": "Ramesh Kumar",
    "plate": "KA 01 AB 1234",
    "otp": "4271",
    "eta": "4 min",
}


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
        yield "माँ, रवि ने आपके लिए मंदिर की गाड़ी बुक करने को कहा है।"
        task["result"] = {"ok": True, "state": "booked", "reason": "Booked Uber Auto to Temple", "trip": TRIP}

    async def cancel_ride(self, turn, task, on_step, ask_family):
        seen.append(dict(task))
        assert await ask_family("Cancel the Uber Auto?", {})  # his request is the yes
        on_step("Tapped Cancel ride")
        task["result"] = {"ok": True, "state": "ride_cancelled", "reason": "Cancelled Amma's Uber Auto to Temple."}
        yield "माँ, गाड़ी कैंसल कर दी है।"

    monkeypatch.setattr(stubs.StubBrain, "cancel_ride", cancel_ride, raising=False)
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
    assert seen[1]["action"] == "cancel_ride" and seen[1]["result"]["trip"]["plate"] == "KA 01 AB 1234"
    t = client.get(f"/v1/tasks/{tid}").json()
    assert "Confirmed for you: Cancel the Uber Auto?" in [s["text"] for s in t["steps"]]
    assert client.post(f"/v1/tasks/{tid}/cancel_ride").status_code == 409  # not booked any more


def test_a_failed_cancel_leaves_the_ride_booked(client, monkeypatch):
    async def run_task(self, turn, task, on_step, ask_family):
        task["result"] = {"ok": True, "state": "booked", "reason": "Booked", "trip": TRIP}
        yield "..."

    async def cancel_ride(self, turn, task, on_step, ask_family):
        if await ask_family("Uber charges ₹25 to cancel. Cancel anyway?", {"fee": "₹25"}):
            task["result"] = {"ok": False, "state": "failed", "reason": "Uber showed no Cancel button."}
        else:
            task["result"] = {"ok": True, "state": "booked", "reason": "Kept the ride: you said no to the ₹25 fee."}
        yield "..."

    monkeypatch.setattr(stubs.StubBrain, "run_task", run_task, raising=False)
    monkeypatch.setattr(stubs.StubBrain, "cancel_ride", cancel_ride, raising=False)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "auto", "lang": "hi-IN"})
        frames(ws, idle)
        tid = client.post(f"{B}/users/amma/tasks", json={"expert": "ride", "request": "auto to the temple"}).json()["task"]
        assert until(lambda: client.get(f"/v1/tasks/{tid}").json()["state"] == "booked")
        client.post(f"/v1/tasks/{tid}/cancel_ride")  # a fee: he's asked, and says no -> kept, still booked
        assert until(lambda: client.get(f"/v1/tasks/{tid}").json()["state"] == "needs_approval")
        client.post(f"/v1/tasks/{tid}/approve", json={"approved": False})
        assert until(lambda: client.get(f"/v1/tasks/{tid}").json()["steps"][-1]["text"].startswith("Kept the ride"))
        assert client.get(f"/v1/tasks/{tid}").json()["state"] == "booked"
        client.post(f"/v1/tasks/{tid}/cancel_ride")  # again, he accepts the fee, but Uber fails -> still booked + error
        assert until(lambda: client.get(f"/v1/tasks/{tid}").json()["state"] == "needs_approval")
        client.post(f"/v1/tasks/{tid}/approve", json={"approved": True})
        assert until(lambda: client.get(f"/v1/tasks/{tid}").json().get("error") == "Uber showed no Cancel button.")
        t = client.get(f"/v1/tasks/{tid}").json()
        assert t["state"] == "booked" and t["result"]["trip"]["otp"] == "4271"


def test_her_voice_ride_is_a_task(client, monkeypatch):
    """brain.task_hooks: start makes the row (asker = her) and returns on_step; end applies the result, maybe twice."""
    from api import tasks

    sent = []
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    monkeypatch.setattr(store, "telegram", lambda sev, text, raw=False: sent.append(text))
    client.app.state.v.brain.task_hooks = tasks.hooks()
    rides = {}

    async def respond(self, turn, context, mode, verdict):
        h = self.task_hooks
        if "task" not in rides:
            task = {"expert": "ride", "request": turn.native, "asker": turn.user, "origin": "her"}
            on_step = await h["start"](turn, task)
            on_step("Opened Uber")
            rides["task"] = task
            task["result"] = {"ok": False, "state": "declined", "reason": "She asked for a cab instead of the auto."}
            await h["end"](turn, task)
            yield "ठीक है, कैब देखता हूँ।"
            return
        task = rides["task"]  # 'ऑटो नहीं, कैब' -> the same task continues
        task["result"] = {"ok": True, "state": "booked", "reason": "Booked Uber Go to Temple", "trip": TRIP}
        await h["end"](turn, task)
        await h["end"](turn, task)  # a repeat end: no second Telegram
        yield "गाड़ी बुक हो गई।"

    monkeypatch.setattr(stubs.StubBrain, "respond", respond)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "auto", "lang": "hi-IN"})
        frames(ws, idle)
        ws.send_json({"type": "text", "text": "मंदिर के लिए गाड़ी बुला दो", "lang": "hi-IN"})
        out = frames(ws, lambda k, m: k == "say")
        out += frames(ws, idle)
        assert client.get(f"{B}/users/amma/tasks").json()[0]["state"] == "declined"
        ws.send_json({"type": "text", "text": "ऑटो नहीं, कैब", "lang": "hi-IN"})
        frames(ws, lambda k, m: k == "say")
        frames(ws, idle)
    t = client.get(f"{B}/users/amma/tasks").json()
    assert len(t) == 1 and (t[0]["asker"], t[0]["expert"], t[0]["request"], t[0]["state"]) == (
        "amma",
        "ride",
        "मंदिर के लिए गाड़ी बुला दो",
        "booked",
    )
    assert t[0]["result"]["trip"]["otp"] == "4271" and "Opened Uber" in [s["text"] for s in t[0]["steps"]]
    assert [k for k, m in out].count("task") >= 1  # the banner: the app knows the id, so task_screen reaches the son
    assert sum("OTP 4271" in m for m in sent) == 1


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


def test_stop_on_her_voice_ride_stops_the_phone_too(client, monkeypatch):
    """Pixel t-de4944d9db: the son pressed Stop at the Book question; the task said stopped but the phone kept tapping
    and the 'बुक कर दूँ?' card stayed up. Now: her turn is cancelled, the card closes, she hears it, and it stays cancelled."""
    from api import tasks

    client.app.state.v.brain.task_hooks = tasks.hooks()
    ride = {}

    async def respond(self, turn, context, mode, verdict):
        h = self.task_hooks
        task = {"expert": "ride", "request": turn.native, "asker": turn.user, "origin": "her"}
        ride["task"] = task
        on_step = await h["start"](turn, task)
        on_step("Opened Uber")
        try:
            yield stubs.ToolCall(id="book", name="confirm", args={"question": "पेद्दम्मा मंदिर के लिए उबर ऑटो, बुक कर दूँ?"})
            self.results.pop("book", None)
            yield stubs.ToolCall(id="tap", name="ui_action", args={"action": "tap", "node_id": 7})  # must never go out
        except BaseException:
            task["result"] = {"ok": False, "state": "cancelled", "reason": "Stopped: she spoke over it. Nothing was booked."}
            await h["end"](turn, task)
            raise

    monkeypatch.setattr(stubs.StubBrain, "respond", respond)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "auto", "lang": "hi-IN"})
        frames(ws, idle)
        ws.send_json({"type": "text", "text": "मंदिर के लिए ऑटो बुला दो", "lang": "hi-IN"})
        card = frames(ws, lambda k, m: k == "confirm")[-1][1]
        tid = ride["task"]["id"]
        assert client.post(f"/v1/tasks/{tid}/cancel").json()["state"] == "cancelled"
        out = frames(ws, lambda k, m: k == "say" and "गाड़ी रोक दी है" in m["text"])
        out += frames(ws, idle)
    assert {"type": "confirm_done", "id": card["id"], "confirmed": False} in [m for k, m in out]
    assert not [m for k, m in out if k == "tool"]  # no more taps after Stop
    assert [m for k, m in out if k == "say"][-1]["text"] == "ठीक है माँ, रवि ने गाड़ी रोक दी है।"
    t = client.get(f"/v1/tasks/{tid}").json()
    assert t["state"] == "cancelled" and "You stopped it" in [s["text"] for s in t["steps"]]  # the late end didn't overwrite it


def test_stop_on_a_family_task_closes_her_card(client, monkeypatch):
    async def run_task(self, turn, task, on_step, ask_family):
        yield stubs.ToolCall(id="fc", name="confirm", args={"question": "बुक कर दूँ?"})
        yield stubs.ToolCall(id="tap", name="ui_action", args={"action": "tap", "node_id": 3})

    monkeypatch.setattr(stubs.StubBrain, "run_task", run_task, raising=False)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "auto", "lang": "hi-IN"})
        frames(ws, idle)
        tid = client.post(f"{B}/users/amma/tasks", json={"expert": "ride", "request": "auto to the temple"}).json()["task"]
        card = frames(ws, lambda k, m: k == "confirm")[-1][1]
        client.post(f"/v1/tasks/{tid}/cancel")
        out = frames(ws, lambda k, m: k == "say" and "रोक" in m["text"])
        out += frames(ws, idle)
    assert {"type": "confirm_done", "id": card["id"], "confirmed": False} in [m for k, m in out]
    assert not [m for k, m in out if k == "tool"]
    assert client.get(f"/v1/tasks/{tid}").json()["state"] == "cancelled"
