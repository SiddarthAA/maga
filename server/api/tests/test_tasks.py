import time

from api import stubs
from api.tests.test_session import frames, idle

B = "/v1/tenants/maga"


def until(cond, s=3.0):
    t = time.time()
    while time.time() - t < s and not cond():
        time.sleep(0.02)
    return cond()


def test_task_offline_when_her_app_is_closed(client):
    r = client.post(f"{B}/users/amma/tasks", json={"expert": "youtube", "request": "play Hanuman Chalisa", "asker": "ravi"})
    assert r.status_code == 202 and r.json()["state"] == "offline"
    t = client.get(f"/v1/tasks/{r.json()['task']}").json()
    assert t["state"] == "offline" and "isn't connected" in t["steps"][0]["text"]
    assert client.post(f"{B}/users/amma/tasks", json={"expert": "flights", "request": "x"}).status_code == 422


def test_ride_task_with_the_sons_approval(client, monkeypatch):
    seen = {}

    async def run_task(self, turn, task, on_step, ask_family):
        seen["turn"] = (turn.text, turn.session.startswith("s-"), turn.speaker)
        yield "माँ, सिद्धार्थ ने आपके लिए मंदिर की गाड़ी बुक करवाई है।"
        on_step("Opened Uber")
        yield stubs.ToolCall(id="u1", name="open_app", args={"package": "com.ubercab"})
        on_step("Picked Uber Auto, ₹140-190")
        ok = await ask_family("Book Uber Auto to the temple for ₹140-190?", {"fare": "₹140-190", "app": "Uber"})
        if ok:
            on_step("Booked")
            task["result"] = {"trip": "Uber Auto", "plate": "KA01AB1234", "eta": "4 min"}
            yield "गाड़ी बुक हो गई।"
    monkeypatch.setattr(stubs.StubBrain, "run_task", run_task, raising=False)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "auto", "lang": "hi-IN"})
        frames(ws, idle)
        tid = client.post(f"{B}/users/amma/tasks", json={"expert": "ride", "request": "book Amma an auto to the temple",
                                                          "asker": "ravi"}).json()["task"]
        out = frames(ws, lambda k, m: k == "tool")
        assert [m for k, m in out if k == "say"][0]["text"].startswith("माँ, सिद्धार्थ")
        ws.send_json({"type": "tool_result", "id": "u1", "ok": True, "data": {}})
        assert until(lambda: client.get(f"/v1/tasks/{tid}").json()["state"] == "needs_approval")
        banners = [m for k, m in frames(ws, lambda k, m: k == "task" and m["state"] == "needs_approval") if k == "task"]
        assert banners[-1] == {"type": "task", "id": tid, "title": "मंदिर की गाड़ी", "state": "needs_approval"}
        t = client.get(f"/v1/tasks/{tid}").json()
        assert t["approval"] == {"question": "Book Uber Auto to the temple for ₹140-190?",
                                 "detail": {"fare": "₹140-190", "app": "Uber"}, "fare": "₹140-190"}
        assert client.post(f"/v1/tasks/{tid}/approve", json={"approved": True}).status_code == 200
        frames(ws, idle)
    assert until(lambda: client.get(f"/v1/tasks/{tid}").json()["state"] == "done")
    t = client.get(f"/v1/tasks/{tid}").json()
    assert t["result"] == {"trip": "Uber Auto", "plate": "KA01AB1234", "eta": "4 min"}
    assert [s["text"] for s in t["steps"]] == ["Opened Uber", "Picked Uber Auto, ₹140-190",
                                               "Waiting for your OK: Book Uber Auto to the temple for ₹140-190?",
                                               "You approved it", "Booked"]
    assert seen["turn"] == ("book Amma an auto to the temple", True, "son")
    assert client.post(f"/v1/tasks/{tid}/approve", json={"approved": True}).status_code == 409  # not waiting any more
    assert [x["id"] for x in client.get(f"{B}/users/amma/tasks").json()] == [tid]


def test_declined_task(client, monkeypatch):
    async def run_task(self, turn, task, on_step, ask_family):
        if not await ask_family("Pay ₹420 for milk and atta?", {"fare": "₹420"}):
            yield "ठीक है माँ, रहने देते हैं।"
    monkeypatch.setattr(stubs.StubBrain, "run_task", run_task, raising=False)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "auto", "lang": "hi-IN"})
        frames(ws, idle)
        tid = client.post(f"{B}/users/amma/tasks", json={"expert": "groceries", "request": "order her usual milk"}).json()["task"]
        assert until(lambda: client.get(f"/v1/tasks/{tid}").json()["state"] == "needs_approval")
        client.post(f"/v1/tasks/{tid}/approve", json={"approved": False})
        frames(ws, idle)
    assert until(lambda: client.get(f"/v1/tasks/{tid}").json()["state"] == "declined")


def test_medicine_tasks_are_backends(client):
    client.post(f"{B}/users/amma/profile/medications", json={"name": "Metformin", "dose": "500 mg", "times": ["21:00"]})
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        frames(ws, idle)
        tid = client.post(f"{B}/users/amma/tasks", json={"expert": "medicine", "request": "mark Metformin taken", "asker": "ravi"}).json()["task"]
        assert until(lambda: client.get(f"/v1/tasks/{tid}").json()["state"] == "done")
    assert client.get(f"{B}/users/amma/doses").json()[0]["status"] == "taken"


def test_onboarding_steps_and_spoken_lines(client, monkeypatch):
    import sys
    from types import SimpleNamespace
    assert client.get(f"{B}/users/amma/onboarding").json() == {"steps": dict.fromkeys(
        ["mic", "accessibility", "notifications", "overlay", "voice_test"], False)}
    assert client.post(f"{B}/users/amma/onboarding", json={"step": "mic", "done": True}).json()["steps"]["mic"] is True
    assert client.post(f"{B}/users/amma/onboarding", json={"step": "screen"}).json()["steps"]["accessibility"] is True  # alias
    assert client.post(f"{B}/users/amma/onboarding", json={"step": "voice_test"}).json()["steps"]["voice_test"] is True
    assert client.post(f"{B}/users/amma/onboarding", json={"step": "welcome"}).status_code == 200
    assert client.get(f"{B}/users/amma/onboarding").json()["steps"] == {"mic": True, "accessibility": True,
                                                                        "notifications": False, "overlay": False, "voice_test": True}
    assert client.post(f"{B}/users/amma/onboarding", json={"step": "camera"}).status_code == 422
    got = {}
    fake = SimpleNamespace(fixed_lines=lambda t, u, lang, speaker: got.update(speaker=speaker) or
                           {"onboard_mic": "माँ, माइक की अनुमति दीजिए।", "onboard_screen": "अब स्क्रीन वाली इजाज़त।"})
    monkeypatch.setitem(sys.modules, "brain", fake)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        frames(ws, idle)
        ws.send_json({"type": "onboard", "step": "mic"})
        out = frames(ws, idle)
        ws.send_json({"type": "onboard", "step": "accessibility"})  # the app's name for brain's onboard_screen
        out += frames(ws, idle)
    assert [m["text"] for k, m in out if k == "say"] == ["माँ, माइक की अनुमति दीजिए।", "अब स्क्रीन वाली इजाज़त।"]
    assert got["speaker"] == "son"


def test_family_facing_words():
    from api import store
    from api.tasks import _text
    assert _text("Driver Ramesh Kumar car KA 01 AB 1234") == "Driver Ramesh Kumar, car KA 01 AB 1234."
    assert _text({"driver": "Ramesh Kumar", "plate": "KA 01 AB 1234", "eta": "4 min"}) == \
        "Driver Ramesh Kumar, car KA 01 AB 1234, arriving in 4 min."
    assert store.app_name("com.whatsapp") == "WhatsApp" and store.app_name("sms") == "Messages"
    assert store.app_name("com.example.chat", "Chatty") == "Chatty" and store.clock_hhmm("21:00") == "9:00 PM"
    assert store.clock_hhmm("08:05") == "8:05 AM"


def test_banner_titles():
    from api.tasks import title
    t = lambda expert, req: {"expert": expert, "request": req}
    assert title(t("ride", "book Amma an auto to the temple")) == "मंदिर की गाड़ी"
    assert title(t("youtube", "play Hanuman Chalisa on her phone")) == "भजन"
    assert title(t("medicine", "remind her about Metformin now")) == "दवाई की याद"
    assert title(t("groceries", "order her usual milk and atta")) == "दूध और आटा"
    assert title(t("groceries", "order her groceries")) == "राशन"
    assert title(t("ride", "book a cab to the temple"), "en-IN") == "Ride to the temple"


def test_son_watches_and_cancels_a_task(client, monkeypatch):
    import asyncio
    import base64
    started = {}

    async def run_task(self, turn, task, on_step, ask_family):
        started["id"] = task["id"]
        yield "माँ, सिद्धार्थ ने आपके लिए मंदिर की गाड़ी बुक करवाई है।"
        on_step("Opened Uber")
        yield stubs.ToolCall(id="u1", name="open_app", args={"package": "com.ubercab"})
        await asyncio.sleep(30)  # still choosing the ride when the son stops it
        yield "never said"
    monkeypatch.setattr(stubs.StubBrain, "run_task", run_task, raising=False)
    jpeg = b"\xff\xd8\xff\xe0" + b"0" * 100
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "auto", "lang": "hi-IN"})
        frames(ws, idle)
        tid = client.post(f"{B}/users/amma/tasks", json={"expert": "ride", "request": "book an auto to the temple"}).json()["task"]
        frames(ws, lambda k, m: k == "tool")
        assert client.get(f"/v1/tasks/{tid}/screen").status_code == 204  # no frame yet
        assert client.get("/v1/tasks/t-nope/screen").status_code == 404
        ws.send_json({"type": "task_screen", "task": tid, "jpeg": base64.b64encode(jpeg).decode()})
        ws.send_json({"type": "task_screen", "task": tid, "jpeg": base64.b64encode(b"\xff\xd8" + b"0" * 300_000).decode()})  # too big
        ws.send_json({"type": "task_screen", "task": "t-other", "jpeg": base64.b64encode(jpeg).decode()})
        ws.send_json({"type": "tool_result", "id": "u1", "ok": True, "data": {}})
        assert until(lambda: client.get(f"/v1/tasks/{tid}/screen").status_code == 200)
        r = client.get(f"/v1/tasks/{tid}/screen")
        assert r.content == jpeg and r.headers["content-type"] == "image/jpeg"
        assert client.post(f"/v1/tasks/{tid}/cancel").json()["state"] == "cancelled"
        out = frames(ws, lambda k, m: k == "say" and "रोक" in m["text"])  # she hears a kind line
        out += frames(ws, idle)
    banner = [m for k, m in out if k == "task"]
    assert banner and banner[-1]["state"] == "cancelled" and "never said" not in str(out)
    t = client.get(f"/v1/tasks/{tid}").json()
    assert t["state"] == "cancelled" and t["steps"][-1]["text"] == "You stopped it"
    assert client.post(f"/v1/tasks/{tid}/cancel").status_code == 409


def test_pushed_screens_reach_the_brain(client, monkeypatch):
    got = []
    monkeypatch.setattr(stubs.StubBrain, "on_screen", lambda self, session, screen: got.append((session[:2], screen)), raising=False)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "auto", "lang": "hi-IN"})
        frames(ws, idle)
        ws.send_json({"type": "screen", "app": "com.ubercab", "w": 1080, "h": 2400, "windows": [{"type": "app", "nodes": []}]})
        ws.send_json({"type": "listen"})
        frames(ws, lambda k, m: k == "state" and m["status"] == "listening")
    assert got == [("s-", {"app": "com.ubercab", "w": 1080, "h": 2400, "windows": [{"type": "app", "nodes": []}]})]


def test_stuck_task_is_failed_not_done(client, monkeypatch):
    """Pixel F4: brain leaves the outcome on the task; a stuck ride shows the son 'failed' with the reason."""
    async def run_task(self, turn, task, on_step, ask_family):
        on_step("Opened Uber")
        yield "माँ, गाड़ी वाला ऐप अटक गया।"
        task["result"] = {"ok": False, "state": "failed", "reason": "Stuck on a notification in Uber, so I stopped. Nothing was booked or paid."}
    monkeypatch.setattr(stubs.StubBrain, "run_task", run_task, raising=False)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "auto", "lang": "hi-IN"})
        frames(ws, idle)
        tid = client.post(f"{B}/users/amma/tasks", json={"expert": "ride", "request": "book an auto to the temple"}).json()["task"]
        frames(ws, idle)
    assert until(lambda: client.get(f"/v1/tasks/{tid}").json()["state"] == "failed")
    assert client.get(f"/v1/tasks/{tid}").json()["error"] == "Stuck on a notification in Uber, so I stopped. Nothing was booked or paid."


def test_task_that_ends_without_an_outcome_is_failed(client, monkeypatch):
    async def run_task(self, turn, task, on_step, ask_family):
        yield "..."
    monkeypatch.setattr(stubs.StubBrain, "run_task", run_task, raising=False)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "auto", "lang": "hi-IN"})
        frames(ws, idle)
        tid = client.post(f"{B}/users/amma/tasks", json={"expert": "groceries", "request": "order milk"}).json()["task"]
        frames(ws, idle)
    assert until(lambda: client.get(f"/v1/tasks/{tid}").json()["state"] == "failed")
