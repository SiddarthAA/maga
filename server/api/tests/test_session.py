import asyncio
import json
import time

from api import stubs

PCM = b"\x00\x00" * 320  # 20 ms of silence at 16 kHz


def frames(ws, until):
    """Collect frames as ("bytes", n) or (type, msg) until `until(kind, msg)` is true."""
    out = []
    while True:
        m = ws.receive()
        item = ("bytes", len(m["bytes"])) if m.get("bytes") is not None else (json.loads(m["text"])["type"], json.loads(m["text"]))
        out.append(item)
        if until(*item):
            return out


def done(kind, msg):
    return kind == "audio_end"


def idle(kind, msg):
    return kind == "state" and msg["status"] == "idle"


def speak(ws, n=25):
    for _ in range(n):
        ws.send_bytes(PCM)
    ws.send_json({"type": "end_of_speech"})


def test_turn_frames_in_order(client):
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        speak(ws)
        out = frames(ws, done)
        out += frames(ws, idle)
    kinds = [k if k != "state" else f"state:{m['status']}" for k, m in out]
    seq = ["state:idle", "transcript", "state:thinking", "say", "state:speaking", "audio_start", "bytes", "audio_end", "state:idle"]
    idx = [kinds.index(s) if i < len(seq) - 1 else len(kinds) - 1 - kinds[::-1].index(s) for i, s in enumerate(seq)]
    assert idx == sorted(idx), kinds
    finals = [m for k, m in out if k == "transcript" and m["final"]]
    assert finals[0]["text"] == stubs.StubSTT.native
    assert [m for k, m in out if k == "say"][-1]["text"] == "namaste amma"
    # the conversation was written back as an episode on disconnect
    assert client.app.state.v.engine.written[-1][3] == "episode"


def test_device_tool_roundtrip(client, monkeypatch):
    monkeypatch.setattr(stubs.StubSTT, "english", "Call Ravi")
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "auto", "lang": "hi-IN"})
        speak(ws)
        out = frames(ws, lambda k, m: k == "tool")
        tool = out[-1][1]
        assert tool["name"] == "call_contact" and tool["args"] == {"name": "Ravi"}
        assert ("state", {"type": "state", "status": "acting"}) in out
        assert [k for k, _ in out].count("audio_end") == 1  # spoke before acting
        ws.send_json({"type": "tool_result", "id": tool["id"], "ok": True, "data": {}})
        out = frames(ws, done)
    assert [m for k, m in out if k == "say"][-1]["text"].endswith("Phone lag gaya.")


def test_scam_notification_warns_and_alerts(client):
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        ws.send_json(
            {
                "type": "notification",
                "app": "com.google.android.apps.messaging",
                "title": "VM-SBIBNK",
                "text": "Your KYC is pending, share OTP to avoid block",
                "ts": 1,
            }
        )
        out = frames(ws, done)
    alert = next(m for k, m in out if k == "alert")
    assert alert["severity"] == "critical" and "KYC" in alert["text"]
    assert "OTP" in [m for k, m in out if k == "say"][-1]["text"]
    assert client.get("/v1/tenants/maga/alerts").json()[-1]["severity"] == "critical"


def test_test_message_trigger_runs_the_guard(client):
    assert client.post("/v1/tenants/maga/users/amma/test-message", json={"text": "x"}).status_code == 409  # no phone
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        frames(ws, lambda k, m: k == "state")
        r = client.post("/v1/tenants/maga/users/amma/test-message", json={"text": "Your SBI KYC has expired, share OTP to avoid block"})
        assert r.json() == {"ok": True, "app": "SMS"}
        out = frames(ws, done)
    assert next(m for k, m in out if k == "alert")["severity"] == "critical"
    assert "OTP" in [m for k, m in out if k == "say"][-1]["text"]


def test_barge_in_cancels_speech(client, monkeypatch):
    async def slow(self, text, lang, voice):
        async for _ in text:
            for _ in range(200):
                await asyncio.sleep(0.005)  # a real TTS streams at network pace
                yield stubs._TONE

    monkeypatch.setattr(stubs.StubTTS, "stream", slow)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        speak(ws)
        frames(ws, lambda k, m: k == "audio_start")
        ws.send_json({"type": "barge_in"})
        out = frames(ws, done)
    assert sum(1 for k, _ in out if k == "bytes") < 200


def test_open_app_respects_allowed_apps(client, monkeypatch):
    seen = {}

    async def respond(self, turn, context, mode, verdict):
        seen["context"] = context.render()
        yield stubs.ToolCall(id="t1", name="open_app", args={"package": "com.evil.loans"})
        seen["result"] = self.results.pop("t1")
        yield "theek hai"

    monkeypatch.setattr(stubs.StubBrain, "respond", respond)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "auto", "lang": "hi-IN"})
        speak(ws)
        out = frames(ws, done)
    assert "tool" not in [k for k, _ in out]
    assert seen["result"].ok is False and "com.google.android.youtube" in seen["context"]


def test_idle_conversation_becomes_episode(client, monkeypatch):
    import time

    from api import session

    monkeypatch.setattr(session, "EPISODE_IDLE_S", 0.05)
    engine = client.app.state.v.engine
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        speak(ws)
        frames(ws, done)
        for _ in range(50):
            if engine.written and engine.written[-1][3] == "episode":
                break
            time.sleep(0.02)
        assert engine.written[-1][3] == "episode" and "Hello Maga" in engine.written[-1][2]
    assert [w[3] for w in engine.written].count("episode") == 1  # nothing left to flush on disconnect


def test_slow_reply_gets_an_ack_first(client, monkeypatch):
    from api import session

    async def ack(self, lang):
        return b"\x01\x00" * 10

    async def respond(self, turn, context, mode, verdict):
        await asyncio.sleep(0.2)
        yield "namaste amma"

    monkeypatch.setattr(session, "ACK_AFTER_S", 0.02)
    monkeypatch.setattr(stubs.StubTTS, "ack", ack, raising=False)
    monkeypatch.setattr(stubs.StubBrain, "respond", respond)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        speak(ws)
        out = frames(ws, lambda k, m: k == "say")
        out += frames(ws, done)
    kinds = [(k, m) if k == "bytes" else k for k, m in out]
    i = kinds.index("audio_start")
    assert kinds[i : i + 3] == ["audio_start", ("bytes", 20), "audio_end"] and kinds.index("say") > i


def test_ui_event_tap_settles_highlight(client, monkeypatch):
    seen = {}

    async def respond(self, turn, context, mode, verdict):
        yield stubs.ToolCall(id="h1", name="highlight", args={"node_id": 3, "hint": "green button"})
        seen["result"] = self.results.pop("h1", None)
        yield "shabaash"

    monkeypatch.setattr(stubs.StubBrain, "respond", respond)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        speak(ws)
        frames(ws, lambda k, m: k == "tool")
        ws.send_json({"type": "ui_event", "event": "tapped", "node_id": 3, "app": "x"})
        frames(ws, done)
    assert seen["result"].ok and seen["result"].data["tapped"] is True


def test_guardian_feedback_loop_gives_one_alert(client, monkeypatch):
    """Pixel bug: alert -> Telegram notification on the same phone -> forwarded as a notification -> flagged -> alert..."""
    import time

    from api import store

    sent = []
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    monkeypatch.setattr(store, "TG_LAST", {})
    monkeypatch.setattr(store.httpx, "post", lambda url, json, timeout: sent.append(json["text"]) or type("R", (), {"status_code": 200}))
    scam = {
        "type": "notification",
        "app": "com.google.android.apps.messaging",
        "title": "VM-SBIBNK",
        "text": "Your KYC is pending, share OTP to avoid block",
        "ts": 1,
    }
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        ws.send_json(scam)
        frames(ws, done)  # warned once
        for _ in range(50):
            if sent:
                break
            time.sleep(0.02)
        echo = sent[0]  # what Telegram shows on the phone, forwarded by GuardianListener
        ws.send_json({"type": "notification", "app": "org.telegram.messenger", "title": "Maga", "text": echo, "ts": 2})
        ws.send_json({"type": "notification", "app": "org.telegram.messenger", "title": "MagaNotifyBot", "text": "KYC OTP", "ts": 3})
        ws.send_json({"type": "notification", "app": "com.whatsapp", "title": "fwd", "text": echo, "ts": 4})
        ws.send_json({"type": "notification", "app": "ai.maga.app", "title": "Alert", "text": "OTP scam flagged", "ts": 5})
        ws.send_json(scam | {"ts": 6})  # the same SMS notified again: deduped, no second warning
        ws.send_json({"type": "listen"})  # she taps and talks: a normal turn after them, to be sure they were all processed
        speak(ws)
        out = frames(ws, done)
        out += frames(ws, idle)
    assert "alert" not in [k for k, _ in out]
    assert len(client.get("/v1/tenants/maga/alerts").json()) == 1
    assert len(sent) == 1 and sent[0].startswith("Maga alert: Maga stopped a scam message to Amma on Messages at ")
    assert "com.google" not in sent[0] and "critical" not in sent[0] and sent[0].endswith("They were told not to reply.")


def test_alert_dedupe_and_telegram_rate_limit(client, monkeypatch):
    from api import store

    sent = []
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    monkeypatch.setattr(store, "TG_LAST", {})
    monkeypatch.setattr(store, "telegram", lambda sev, text: sent.append(text))
    a = store.add_alert("maga", "amma", "attention", "x")
    assert store.add_alert("maga", "amma", "attention", "x")["deduped"]  # same alert within 120 s
    assert not store.add_alert("maga", "amma", "critical", "y").get("deduped")  # stored...
    assert sent == ["x"] and a["id"]  # ...but Telegram capped at 1 per 10 s


def test_keyterms_lead_with_the_assistant_name(client):
    from api.session import Session

    terms = Session(None, client.app.state.v, "maga", "amma").keyterms()
    assert terms[:4] == ["Maga", "Hey Maga", "Hi Maga", "मगा"] and "Ravi" in terms and len(terms) <= 50


def test_audio_while_idle_makes_no_turn(client, monkeypatch):
    heard = []

    async def stream(self, audio, lang):
        n = 0
        async for chunk in audio:
            n += len(chunk)
        heard.append(n)
        yield stubs.Transcript(text="namaste", final=True, lang=lang, english="hello")

    monkeypatch.setattr(stubs.StubSTT, "stream", stream)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        frames(ws, idle)  # connected: idle
        speak(ws)
        frames(ws, idle)  # turn over: the server says idle
        speak(ws, 50)  # the room / YouTube while idle: dropped, no turn
        ws.send_json({"type": "listen"})  # she taps
        frames(ws, lambda k, m: k == "state" and m["status"] == "listening")
        speak(ws)
        out = frames(ws, idle)
    assert heard == [16000, 16000]  # only the two tapped utterances reached STT
    assert [k for k, _ in out].count("transcript") == 1


def test_listening_window_after_a_question_closes(client, monkeypatch):
    from api import session

    monkeypatch.setattr(session, "WINDOW_MS", 100)
    monkeypatch.setattr(stubs.StubBrain, "expects_reply", lambda self, s: True, raising=False)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        speak(ws)
        frames(ws, done)
        nxt = frames(ws, lambda k, m: k == "state")[-1][1]
        assert nxt == {"type": "state", "status": "listening", "window_ms": 100, "listen": "l1"}
        assert frames(ws, lambda k, m: k == "state")[-1][1]["status"] == "idle"  # she said nothing


def test_no_listening_after_media(client, monkeypatch):
    monkeypatch.setattr(stubs.StubBrain, "expects_reply", lambda self, s: True, raising=False)

    async def respond(self, turn, context, mode, verdict):
        yield "bhajan laga rahi hoon"
        yield stubs.ToolCall(id="y1", name="play_youtube", args={"query": "bhajan"})

    monkeypatch.setattr(stubs.StubBrain, "respond", respond)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        speak(ws)
        tool = frames(ws, lambda k, m: k == "tool")[-1][1]
        ws.send_json({"type": "tool_result", "id": tool["id"], "ok": True, "data": {}})
        assert frames(ws, lambda k, m: k == "state" and m["status"] != "acting")[-1][1]["status"] == "idle"


def test_confirm_answered_by_voice(client, monkeypatch):
    seen = {}
    monkeypatch.setattr(stubs.StubSTT, "english", "Yes, book it")

    async def respond(self, turn, context, mode, verdict):
        yield stubs.ToolCall(id="c1", name="confirm", args={"question": "Book the cab for 250 rupees?"})
        seen["r"] = self.results.pop("c1")
        yield "theek hai"

    monkeypatch.setattr(stubs.StubBrain, "respond", respond)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "auto", "lang": "hi-IN"})
        speak(ws)
        frames(ws, lambda k, m: k == "state" and m.get("window_ms"))  # asked: mic open for her answer
        speak(ws)  # she says "haan, book karo"
        out = frames(ws, idle)
    assert seen["r"].data == {"confirmed": True, "via": "voice"}
    done_ = [m for k, m in out if k == "confirm_done"]
    assert done_ == [{"type": "confirm_done", "id": "c1", "confirmed": True}]  # the app closes the card


def test_tap_only_no_listen_window_but_a_tapped_yes_answers_the_card(client, monkeypatch):
    from api import session

    monkeypatch.setattr(session, "TAP_ONLY", True)
    seen = {}
    monkeypatch.setattr(stubs.StubSTT, "english", "Yes, book it")

    async def respond(self, turn, context, mode, verdict):
        yield stubs.ToolCall(id="c1", name="confirm", args={"question": "Book the cab for 250 rupees?"})
        seen["r"] = self.results.pop("c1")
        yield "theek hai"

    monkeypatch.setattr(stubs.StubBrain, "respond", respond)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "auto", "lang": "hi-IN"})
        speak(ws)
        out = frames(ws, lambda k, m: k == "confirm")
        out += frames(ws, idle)  # asked, then idle: the mic does NOT open by itself
        assert not any(k == "state" and m.get("window_ms") for k, m in out)
        ws.send_json({"type": "listen", "id": "tap2"})  # she taps the orb
        frames(ws, lambda k, m: k == "state" and m["status"] == "listening")
        speak(ws)  # "haan, book karo"
        out = frames(ws, idle)
    assert seen["r"].data == {"confirmed": True, "via": "voice"}
    assert [m for k, m in out if k == "confirm_done"] == [{"type": "confirm_done", "id": "c1", "confirmed": True}]


def test_situation_reaches_the_pack_and_media_frames_update_it(client, monkeypatch):
    from api import session

    session.SITUATIONS.clear()
    packs = []

    async def respond(self, turn, context, mode, verdict):
        packs.append([i.text for i in context.items if i.kind == "situation"])
        if len(packs) == 1:
            yield "bhajan laga rahi hoon"
            yield stubs.ToolCall(id="y1", name="play_youtube", args={"query": "Hanuman Chalisa"})
        else:
            yield "chala rahi hoon"

    monkeypatch.setattr(stubs.StubBrain, "respond", respond)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        speak(ws)
        tool = frames(ws, lambda k, m: k == "tool")[-1][1]
        ws.send_json({"type": "tool_result", "id": tool["id"], "ok": True, "data": {}})
        frames(ws, idle)
        ws.send_json({"type": "foreground", "app": "com.google.android.youtube", "label": "YouTube", "ts": 1})
        ws.send_json({"type": "media", "app": "com.google.android.youtube", "state": "paused", "title": "Hanuman Chalisa"})
        ws.send_json({"type": "listen"})
        speak(ws)
        frames(ws, idle)
    assert packs[0] == []  # nothing yet on the first turn
    sit = "\n".join(packs[1])
    assert "On her screen now: YouTube" in sit and "Media: 'Hanuman Chalisa' in com.google.android.youtube is paused" in sit
    assert "played 'Hanuman Chalisa' on YouTube" in sit and "she: Hello Maga / Maga: bhajan laga rahi hoon" in sit
    assert len(sit) <= 800
    episode = client.app.state.v.engine.written[-1]
    assert episode[3] == "episode" and "Action: played 'Hanuman Chalisa' on YouTube (ok)" in episode[2]


def test_guardian_policy_only_scam_speaks(client, monkeypatch):
    """Sid's Pixel: real chats were flagged. Only 'scam' speaks + alerts; 'suspicious' is a silent info row;
    non-messaging apps aren't checked; one spoken warning per app per 2 min; known people reach the guard."""
    from api import session

    session.SITUATIONS.clear()
    seen = []

    async def check(self, tenant, user, text, source, known=None, sender=None, app=None):
        seen.append((text, sender, app, [p["name"] for p in known or []]))
        return (
            stubs.Verdict("scam", "otp ask")
            if "OTP" in text
            else stubs.Verdict("suspicious", "pushy")
            if "hurry" in text
            else stubs.Verdict("safe")
        )

    monkeypatch.setattr(stubs.StubGuard, "check", check)
    n = lambda app, title, text: {"type": "notification", "app": app, "title": title, "text": text, "ts": 1}
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        frames(ws, idle)
        ws.send_json(n("com.whatsapp", "Ravi", "hurry, call me when you can"))  # suspicious: silent
        ws.send_json(n("com.google.android.youtube", "New video", "share OTP now"))  # not a scam channel: unchecked
        ws.send_json(n("sms", "VM-ABCBNK", "share OTP 1234 to unblock"))  # scam: alert + warning
        out = frames(ws, idle)
        ws.send_json(n("sms", "VM-XYZBNK", "send OTP for KYC today"))  # scam again, same app: alert, no speech
        ws.send_json(n("com.whatsapp", "Unknown", "your OTP please"))  # scam on another app: alert + speech
        out2 = frames(ws, idle)
    assert [k for k, _ in out].count("alert") == 1 and [k for k, _ in out].count("audio_start") == 1
    assert [k for k, _ in out2].count("alert") == 2 and [k for k, _ in out2].count("audio_start") == 1
    assert all(a != "com.google.android.youtube" for _, _, a, _ in seen)
    assert seen[0][1:] == ("Ravi", "com.whatsapp", ["Ravi", "Priya", "Dr. Sharma", "Lakshmi"])
    alerts = client.get("/v1/tenants/maga/alerts").json()
    assert [a["severity"] for a in alerts] == ["info", "critical", "critical", "critical"]


def test_confirm_done_on_timeout_and_when_a_new_turn_replaces_it(client, monkeypatch):
    from api import session

    async def respond(self, turn, context, mode, verdict):
        if "book" in turn.text.lower():
            yield stubs.ToolCall(id=f"c{len(self.results)}-{turn.ts}", name="confirm", args={"question": "Book it?"})
        yield "ok"

    monkeypatch.setattr(stubs.StubBrain, "respond", respond)
    monkeypatch.setattr(stubs.StubSTT, "english", "book a cab")
    monkeypatch.setitem(session.TIMEOUT_S, "confirm", 0.2)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "auto", "lang": "hi-IN"})
        speak(ws)
        cid = frames(ws, lambda k, m: k == "confirm")[-1][1]["id"]
        done_ = frames(ws, lambda k, m: k == "confirm_done")[-1][1]
        assert done_ == {"type": "confirm_done", "id": cid, "confirmed": False}  # timed out
        frames(ws, idle)
    monkeypatch.setitem(session.TIMEOUT_S, "confirm", 30)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "auto", "lang": "hi-IN"})
        speak(ws)
        cid = frames(ws, lambda k, m: k == "confirm")[-1][1]["id"]
        monkeypatch.setattr(stubs.StubSTT, "english", "what time is it")  # other words at a brain card: brain gets them
        speak(ws)
        done_ = frames(ws, lambda k, m: k == "confirm_done")[-1][1]
        assert done_ == {"type": "confirm_done", "id": cid, "confirmed": None}


def test_keyterms_say_maga_whatever_the_tenant_is_called(client):
    from api import store
    from api.session import Session

    store.update("tenants", {"id": "maga"}, name="E2E test (bench/e2e)")
    assert Session(None, client.app.state.v, "maga", "amma").keyterms()[:4] == ["Maga", "Hey Maga", "Hi Maga", "मगा"]


def test_telegram_only_for_listed_tenants(client, monkeypatch):
    from api import store

    sent = []
    monkeypatch.setattr(store, "TG_LAST", {})
    monkeypatch.setattr(store, "telegram", lambda sev, text, raw=False: sent.append(text))
    monkeypatch.delenv("TELEGRAM_TENANTS", raising=False)
    store.add_alert("e2e", "amma", "critical", "test chest pain")
    store.add_alert("maga", "amma", "critical", "real chest pain")
    assert sent == ["real chest pain"] and len(store.rows("select * from alerts where tenant='e2e'")) == 1
    monkeypatch.setenv("TELEGRAM_TENANTS", "maga,e2e")
    store.add_alert("e2e", "appa", "critical", "now it goes")
    assert sent[-1] == "now it goes"


def test_a_request_made_while_maga_answers_is_not_lost(client, monkeypatch):
    """Pixel r2: the first turn's idle closed the mic her second request had just opened. Idle is turn-scoped now."""
    heard = []

    async def stream(self, audio, lang):
        n = 0
        async for chunk in audio:
            n += len(chunk)
        heard.append(n)
        yield stubs.Transcript(text=f"utterance {len(heard)}", final=True, lang=lang, english=f"utterance {len(heard)}")

    async def respond(self, turn, context, mode, verdict):
        await asyncio.sleep(0.3)
        yield "ok"

    monkeypatch.setattr(stubs.StubSTT, "stream", stream)
    monkeypatch.setattr(stubs.StubBrain, "respond", respond)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        frames(ws, idle)
        speak(ws)
        frames(ws, lambda k, m: k == "state" and m["status"] == "thinking")
        ws.send_json({"type": "listen", "id": "L2"})  # she taps again while Maga is still answering
        for _ in range(10):
            ws.send_bytes(PCM)
        old = frames(ws, lambda k, m: k == "state" and m["status"] == "idle")[-1][1]
        assert old["listen"] != "L2"  # the first turn's idle: stale for the app, and it didn't close her new listen
        speak(ws)  # the rest of her second request, then end_of_speech
        out = frames(ws, lambda k, m: k == "transcript" and m["final"])
    assert out[-1][1]["text"] == "utterance 2" and heard[1] == 10 * len(PCM) + 25 * len(PCM)


def test_a_silent_listen_still_ends_with_idle(client, monkeypatch):
    from api import session

    async def stream(self, audio, lang):
        async for _ in audio:
            pass
        if False:
            yield  # silence: no transcript at all

    monkeypatch.setattr(stubs.StubSTT, "stream", stream)
    monkeypatch.setattr(session, "EOS_IDLE_S", 0.1)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        frames(ws, idle)
        ws.send_json({"type": "listen", "id": "L7"})
        assert frames(ws, lambda k, m: k == "state")[-1][1] == {"type": "state", "status": "listening", "listen": "L7"}
        speak(ws, 10)
        assert frames(ws, idle)[-1][1] == {"type": "state", "status": "idle", "listen": "L7"}


def test_home_button_is_a_text_turn(client, monkeypatch):
    seen = {}

    async def respond(self, turn, context, mode, verdict):
        seen.update(text=turn.text, native=turn.native, lang=turn.lang)
        yield "भजन लगा रहा हूँ।"

    monkeypatch.setattr(stubs.StubBrain, "respond", respond)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        frames(ws, idle)
        ws.send_json({"type": "text", "text": "भजन लगा दो", "lang": "hi-IN"})
        out = frames(ws, done)
        out += frames(ws, idle)
    kinds = [k if k != "state" else f"state:{m['status']}" for k, m in out]
    assert kinds.index("transcript") < kinds.index("state:thinking") < kinds.index("say") < kinds.index("audio_start")
    assert [m for k, m in out if k == "transcript"] == [{"type": "transcript", "text": "भजन लगा दो", "final": True}]
    assert seen == {"text": "भजन लगा दो", "native": "भजन लगा दो", "lang": "hi-IN"}


def test_other_words_at_the_book_card_reach_the_brain(client, monkeypatch):
    seen = {}
    monkeypatch.setattr(stubs.StubSTT, "native", "कितना लगेगा?")
    monkeypatch.setattr(stubs.StubSTT, "english", "How much will it cost?")

    async def respond(self, turn, context, mode, verdict):
        yield stubs.ToolCall(id="book1", name="confirm", args={"question": "Uber Auto बुक कर दूँ?"})
        seen["r"] = self.results.pop("book1")
        yield "लगभग 142 रुपये।"

    monkeypatch.setattr(stubs.StubBrain, "respond", respond)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "auto", "lang": "hi-IN"})
        frames(ws, idle)
        ws.send_json({"type": "text", "text": "गाड़ी बुला दो", "lang": "hi-IN"})
        frames(ws, lambda k, m: k == "confirm")
        speak(ws)  # at the card she asks the fare instead of yes/no
        out = frames(ws, lambda k, m: k == "say" and "142" in m["text"])
        out += frames(ws, idle)
    assert seen["r"].data == {"confirmed": None, "heard": "कितना लगेगा?", "english": "How much will it cost?", "via": "voice"}
    assert {"type": "confirm_done", "id": "book1", "confirmed": None} in [m for k, m in out]
    assert [k for k, m in out].count("state") and "thinking" not in [m.get("status") for k, m in out if k == "state"]  # no new turn


def test_vehicle_switch_at_the_book_card_is_not_a_no(client, monkeypatch):
    """Pixel: 'ऑटो नहीं, कैब' (STT 'Auto नहीं, cab.') was a plain NO. A named vehicle goes to brain as heard; 'नहीं' stays NO."""
    results = []

    async def respond(self, turn, context, mode, verdict):
        yield stubs.ToolCall(id=f"b{len(results)}", name="confirm", args={"question": "Uber Auto बुक कर दूँ?"})
        results.append(self.results.pop(f"b{len(results)}"))
        yield "ठीक है।"

    monkeypatch.setattr(stubs.StubBrain, "respond", respond)
    for native, english in (("ऑटो नहीं, कैब", "Auto नहीं, cab."), ("नहीं, रहने दो", "No, leave it")):
        with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
            ws.send_json({"type": "start", "mode": "auto", "lang": "hi-IN"})
            frames(ws, idle)
            ws.send_json({"type": "text", "text": "गाड़ी बुला दो", "lang": "hi-IN"})
            frames(ws, lambda k, m: k == "confirm")
            monkeypatch.setattr(stubs.StubSTT, "native", native)
            monkeypatch.setattr(stubs.StubSTT, "english", english)
            speak(ws)
            frames(ws, idle)
    assert results[0].data == {"confirmed": None, "heard": "ऑटो नहीं, कैब", "english": "Auto नहीं, cab.", "via": "voice"}
    assert results[1].data == {"confirmed": False, "via": "voice"}


def test_vehicle_words_dont_swallow_yes():
    from api.session import NO, VEHICLE, YES

    said = "yes, go ahead हाँ"
    assert not VEHICLE.search(said) and YES.search(said) and not NO.search(said)
    assert VEHICLE.search("auto नहीं, cab.") and VEHICLE.search("uber go कर दो")


def test_stt_gets_her_places_and_the_listen(client, monkeypatch):
    """voice 4e66a82: keyterms include saved places; stt.stream gets listen() -> (listen id, is a Maga-asked window)."""
    got = {}

    async def stream(self, audio, lang, session="", keyterms=None, listen=None):
        got.update(keyterms=keyterms, listen=listen)
        async for _ in audio:
            got["now"] = listen()
            break
        if False:
            yield

    monkeypatch.setattr(stubs.StubSTT, "stream", stream)
    client.post("/v1/tenants/maga/users/amma/profile/places", json={"name": "Temple", "aliases": ["मंदिर", "पेद्दम्मा मंदिर"]})
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        frames(ws, idle)
        ws.send_json({"type": "listen", "id": "L9"})
        frames(ws, lambda k, m: k == "state" and m["status"] == "listening")
        ws.send_bytes(PCM)
        for _ in range(100):
            if "now" in got:
                break
            time.sleep(0.02)
    terms = got["keyterms"]
    assert terms[:4] == ["Maga", "Hey Maga", "Hi Maga", "मगा"] and "मंदिर" in terms and "पेद्दम्मा मंदिर" in terms
    assert terms.index("Ravi") < terms.index("Temple") and len(terms) <= 50
    assert got["now"] == ("L9", False)


def test_a_greeting_at_a_pending_offer_is_answered_as_a_new_turn(client, monkeypatch):
    """brain 877ccaa (b): at the red-flag 'call Ravi?' offer she said hello; it was a silent NO and never answered."""
    turns, results = [], []

    async def respond(self, turn, context, mode, verdict):
        turns.append(turn.text)
        if len(turns) == 1:
            yield stubs.ToolCall(id="offer", name="confirm", args={"question": "रवि को फ़ोन लगा दूँ?"})
            results.append(self.results.pop("offer"))
            return
        yield "नमस्ते माँ!"

    monkeypatch.setattr(stubs.StubBrain, "respond", respond)
    with client.websocket_connect("/v1/session?tenant=maga&user=amma") as ws:
        ws.send_json({"type": "start", "mode": "instruct", "lang": "hi-IN"})
        frames(ws, idle)
        ws.send_json({"type": "text", "text": "मेरे सीने में दर्द है", "lang": "hi-IN"})
        frames(ws, lambda k, m: k == "confirm")
        ws.send_json({"type": "text", "text": "नमस्ते मगा", "lang": "hi-IN"})
        out = frames(ws, lambda k, m: k == "say" and m["text"] == "नमस्ते माँ!")
    assert results[0].data == {"confirmed": None, "heard": "नमस्ते मगा", "english": "नमस्ते मगा", "via": "voice"}
    assert turns == ["मेरे सीने में दर्द है", "नमस्ते मगा"]  # her greeting ran as a new turn and was answered
    assert {"type": "confirm_done", "id": "offer", "confirmed": None} in [m for k, m in out]
