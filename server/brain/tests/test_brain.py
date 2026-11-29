"""Brain.respond with a scripted LLM (no network): chunking, tool round trips, the call gate, the emergency flow,
the auto gate, and instruct pointing (opening the app first, settling, tags never spoken)."""

import asyncio
import re
import time

import pytest

from brain import brain as B
from core.contracts import ContextItem, ContextPack, ToolCall, ToolResult, Turn, Verdict


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    """Tests use the persona's fake family (Ravi) and never write run traces into server/data, whatever .env holds."""
    monkeypatch.setenv("MAGA_GUARDIAN", "Ravi")  # the fake family's son (the persona itself has no name any more)
    monkeypatch.setenv("MAGA_GUARDIAN_HI", "रवि")
    monkeypatch.setenv("MAGA_AUTO_RUNS", str(tmp_path / "auto_runs"))


def scripted(monkeypatch, fn):
    async def stream(model, system, messages, tools, force=None, max_tokens=500):
        for ev in fn(model, [t["name"] for t in tools], force, messages):
            yield ev

    monkeypatch.setattr(B.llm, "stream", stream)
    monkeypatch.setattr(B, "mark", lambda *a, **k: None)

    async def no_sleep(_):
        pass

    monkeypatch.setattr(B.asyncio, "sleep", no_sleep)


def brain():
    b = B.LLMBrain()
    b.fast, b.strong, b.point_model = "fast", "strong", "fast"
    return b


def run(b, mode, device, text="x", verdict=Verdict("safe")):
    """Drive respond() the way the backend does; returns the items it produced."""

    async def go():
        out = []
        turn = Turn("maga", "amma", "s1", text, "hi-IN", time.time())
        async for item in b.respond(turn, ContextPack(), mode, verdict):
            out.append(item.strip() if isinstance(item, str) else item)
            if isinstance(item, ToolCall):
                b.tool_result("s1", device(item))
        return out

    return asyncio.run(go())


def names(out):
    return [x.name if isinstance(x, ToolCall) else "say" for x in out]


def says_yes(yes):
    return lambda c: ToolResult(c.id, True, {"confirmed": yes} if c.name == "confirm" else {})


def test_chunks_and_asked_call(monkeypatch):
    def fn(model, tools, force, msgs):
        if "strong" in model:  # the speculative strong call: must be ignored
            yield "WRONG"
            return
        yield from ["अम्मा, अभी Ravi को ", "call कर रहा हूँ। ", "ठीक है"]
        yield ToolCall("c1", "call_contact", {"name": "Ravi"})

    scripted(monkeypatch, fn)
    b = brain()
    out = run(b, "auto", says_yes(True), text="Ravi wanted to talk, please call him")  # she asked: no confirm
    assert out == ["माँ, अभी रवि को कॉल कर रहा हूँ।", "ठीक है", ToolCall("c1", "call_contact", {"name": "Ravi"})]
    assert len(b.history["s1"]) == 2


def test_unasked_call_needs_her_yes(monkeypatch):
    def fn(model, tools, force, msgs):
        if model == "fast" and len(msgs) == 1:
            yield "मैं रवि को फ़ोन लगाता हूँ।"
            yield ToolCall("c1", "call_contact", {"name": "Ravi"})

    scripted(monkeypatch, fn)
    out = run(brain(), "auto", says_yes(False), text="I feel lonely today")
    assert names(out) == ["say", "confirm", "say"], out  # asked, she said no, so no call_contact at all
    assert "रवि" in out[1].args["question"]  # Devanagari safety net on the confirm card too
    out = run(brain(), "auto", says_yes(True), text="I feel lonely today")
    assert names(out) == ["say", "confirm", "call_contact"], out


def test_emergency_alerts_then_offers_call(monkeypatch):
    def fn(model, tools, force, msgs):
        assert model == "strong" and "alert_family" not in tools
        if len(msgs) == 1:
            yield "अम्मा, आराम से बैठ जाइए। क्या आप ठीक से साँस ले पा रही हैं?"
            yield ToolCall("c1", "call_contact", {"name": "Ravi"})  # the model tries to dial on its own

    scripted(monkeypatch, fn)
    em = Verdict("emergency", "she said 'chest pain'")
    out = run(brain(), "auto", says_yes(False), text="My chest hurts", verdict=em)
    assert names(out)[0] == "alert_family" and out[0].args["severity"] == "critical"
    assert "call_contact" not in names(out) and names(out).count("confirm") == 1, out  # offered once, she said no
    out = run(brain(), "auto", says_yes(True), text="My chest hurts", verdict=em)
    assert names(out)[-2:] == ["confirm", "call_contact"], out


def test_emergency_offer_when_model_only_talks(monkeypatch):
    def fn(model, tools, force, msgs):
        if len(msgs) == 1:
            yield "अम्मा, घबराइए नहीं, मैंने घरवालों को बता दिया है।"

    scripted(monkeypatch, fn)
    out = run(brain(), "auto", says_yes(True), text="I fell down", verdict=Verdict("emergency", "fell"))
    assert names(out) == ["alert_family", "say", "confirm", "call_contact"], out
    assert out[-1].args == {"name": "Ravi"}


CAB = {
    "app": "com.ubercab",
    "nodes": [
        {"id": 0, "text": "Where to?"},
        {"id": 1, "text": "Temple", "clickable": True},
        {"id": 2, "text": "Confirm UberGo ₹182", "clickable": True},
    ],
}
PICKED = {
    "app": "com.ubercab",
    "nodes": [{"id": 0, "text": "UberGo"}, {"id": 1, "text": "Auto"}, {"id": 2, "text": "Confirm UberGo ₹182", "clickable": True}],
}


def test_auto_gate_stops_at_payment(monkeypatch):
    def fn(model, tools, force, msgs):
        if force == "act":
            screen = msgs[-1]["content"][0]["text"].split("Screen:")[1]
            yield ToolCall("a", "act", {"action": "tap", "node_id": "1" if "Temple" in screen else "[2]", "risk": "none", "say": "बुक करूँ?"})
        elif "ui_task" in tools and len(msgs) == 1:
            yield ToolCall("u", "ui_task", {"goal": "book a cab to the temple"})

    scripted(monkeypatch, fn)
    screens = iter([CAB, PICKED])

    def device(c):
        if c.name == "read_screen":
            return ToolResult(c.id, True, next(screens))
        return ToolResult(c.id, True, {"confirmed": False} if c.name == "confirm" else {})  # she says no

    out = run(brain(), "auto", device)
    # tap Temple, then the ₹ button (written "[2]") is gated: ask, she says no, so it is never tapped
    assert names(out) == ["read_screen", "ui_action", "read_screen", "confirm", "say"], names(out)
    assert out[1].args == {"action": "tap", "node_id": 1, "target": {"label": "Temple"}}  # the gate's label rides along


def test_auto_hands_over_payment_app(monkeypatch):
    def fn(model, tools, force, msgs):
        if force == "act":
            yield ToolCall("a", "act", {"action": "tap", "node_id": "3", "risk": "none", "say": ""})
        elif "ui_task" in tools and len(msgs) == 1:
            yield ToolCall("u", "ui_task", {"goal": "pay the electricity bill"})

    scripted(monkeypatch, fn)
    gpay = {"app": "com.google.android.apps.nbu.paisa.user", "nodes": [{"id": 3, "text": "Pay ₹1,450", "clickable": True}]}
    out = run(brain(), "auto", lambda c: ToolResult(c.id, True, gpay if c.name == "read_screen" else {}))
    assert names(out) == ["read_screen", "say", "highlight"], names(out)  # never a ui_action inside a payment app


SETTINGS = "com.android.settings"
MAGA_HOME = {"app": "", "w": 1080, "h": 2400, "nodes": [{"id": 0, "text": "9:41"}, {"id": 1, "desc": "Battery 80%"}]}
LOADING = {"app": "", "w": 1080, "h": 2400, "nodes": []}
HOME = {
    "app": SETTINGS,
    "w": 1080,
    "h": 2400,
    "nodes": [
        {"id": 0, "text": "Search settings"},
        {"id": 1, "text": "Network & internet"},
        {"id": 2, "text": "Display / Dark theme, font size, brightness"},
    ],
}
DISPLAY = {
    "app": SETTINGS,
    "w": 1080,
    "h": 2400,
    "nodes": [{"id": 0, "text": "Brightness level"}, {"id": 1, "text": "Dark theme"}, {"id": 2, "text": "Display size and text"}],
}
FONT = {
    "app": SETTINGS,
    "w": 1080,
    "h": 2400,
    "nodes": [
        {"id": 0, "text": "Font size"},
        {"id": 1, "cls": "android.widget.SeekBar", "desc": "Font size"},
        {"id": 2, "text": "Bold text"},
    ],
}
TAGS = {
    "Large": "[DONE] शाबाश अम्मा!",
    "Search settings": "[POINT:2:Display] नीचे Display दबाइए।",
    "Brightness level": "[POINT:2:यहाँ] Display size and text दबाइए।",
    "Bold text": "[POINT:1:खींचिए] इस पट्टी को दाईं ओर खींचिए।",
}


def test_instruct_opens_settings_and_points(monkeypatch):
    def fn(model, tools, force, msgs):
        if "guide" in tools and len(msgs) == 1:
            yield ToolCall("g", "guide", {"goal": "make the text bigger"})  # no open_app from the model
        elif not tools:  # the pointing call, streamed in pieces
            screen = msgs[-1]["content"][0]["text"].split("Screen:")[1]
            reply = next((v for k, v in TAGS.items() if k in screen), "[DONE] शाबाश अम्मा!")
            yield from [reply[:4], reply[4:]]

    scripted(monkeypatch, fn)
    # Maga's home, then the launch is still loading twice, then Settings; after each tap one transitional read
    screens = iter(
        [MAGA_HOME, LOADING, LOADING, HOME, LOADING, DISPLAY, FONT, {**FONT, "nodes": FONT["nodes"] + [{"id": 9, "text": "Large"}]}]
    )
    out = run(
        brain(),
        "instruct",
        lambda c: ToolResult(c.id, True, next(screens) if c.name == "read_screen" else {"tapped": True}),
        text="How do I make the letters bigger in settings?",
    )
    seq = [x.name if isinstance(x, ToolCall) else x.strip() for x in out]
    # instruct never opens it for her: she goes home, the loop points from there (Settings comes up in the fake)
    assert (
        seq[:2] == ["read_screen", "माँ, पहले नीचे बीच वाला होम बटन दबाइए। फिर मैं सेटिंग्स दिखाता हूँ।"]
        and "open_app" not in seq
        and "ui_action" not in seq
    ), seq
    hl = [x.args for x in out if isinstance(x, ToolCall) and x.name == "highlight"]
    assert hl == [{"node_id": 2, "hint": "डिस्प्ले"}, {"node_id": 2, "hint": "यहाँ"}, {"node_id": 1, "hint": "खींचिए"}], hl
    assert seq[-1] == "शाबाश माँ!" and not any("[" in x for x in seq if isinstance(x, str))


def test_instruct_timeout_repeats_hint_once(monkeypatch):
    def fn(model, tools, force, msgs):
        if "guide" in tools and len(msgs) == 1:
            yield ToolCall("g", "guide", {"goal": "make the text bigger", "app": SETTINGS})
        elif not tools:
            yield "[POINT:2:Display] नीचे Display दबाइए।"

    scripted(monkeypatch, fn)
    taps = iter([(False, {"error": "timeout"}), (False, {"error": "timeout"})])
    out = run(
        brain(),
        "instruct",
        lambda c: (
            ToolResult(c.id, True, HOME)
            if c.name == "read_screen"
            else ToolResult(c.id, *next(taps))
            if c.name == "highlight"
            else ToolResult(c.id, True)
        ),
    )
    seq = [x.name if isinstance(x, ToolCall) else x.strip() for x in out]
    assert seq == [
        "read_screen",
        "नीचे डिस्प्ले दबाइए।",
        "highlight",
        "read_screen",
        "माँ, जो गोला दिख रहा है, वहाँ दबाइए।",
        "highlight",
        "read_screen",
        "कोई बात नहीं माँ, बाद में फिर से करेंगे।",
    ], seq


def test_tags_coords_and_jpeg_size():
    assert B.point_tag("[POI") is None
    assert B.point_tag("[POINT:#12:Font size] hi")[1:6] == ("12", None, None, "Font size", "node")
    assert B.point_tag("[POINT:-3,40] x")[5] == "xy"
    assert B.point_tag("[POINT:0.5,0.408:नेटवर्क] x")[2:4] == ("0.5", "0.408")
    bad = B.point_tag("[POINT:here:x] अम्मा, ऊपर दबाइए")  # unparseable tag: still never spoken
    assert bad[0] is False and "[POINT:here:x] अम्मा, ऊपर दबाइए"[bad[6] :].strip() == "अम्मा, ऊपर दबाइए"
    assert B.point_tag("नमस्ते")[0] is False and B.point_tag("नमस्ते")[6] == 0
    s = {"w": 1080, "h": 2400}
    assert B.to_screen("0.5", "0.408", (576, 1280), s) == (540, 979)  # 0-1 fractions
    assert B.to_screen("288", "640", (576, 1280), s) == (540, 1200)  # screenshot px
    assert B.to_screen("500", "900", (300, 600), s) == (540, 2160)  # 0-1000
    assert B.target_app(None, "make the text bigger") == (SETTINGS, "Settings")
    assert B.target_app("com.whatsapp", "x") == ("com.whatsapp", "WhatsApp")
    jpg = "/9j/4AAQSkZJRgABAQAAAQABAAD/wAARCAUAAkADASIAAhEBAxEB/8QAFAABAAAAAAAAAAAAAAAAAAAACf/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AKp//2Q=="
    assert B.jpeg_size(jpg) == (576, 1280)


def test_asked_to_call():
    t = lambda text, native="": Turn("maga", "amma", "s", text, "hi-IN", 0, native)
    assert B.asked_to_call(t("Call Ravi")) and B.asked_to_call(t("x", "रवि को फ़ोन लगाओ"))
    assert not B.asked_to_call(t("My chest hurts")) and not B.asked_to_call(t("Ravi called me yesterday"))


def test_expects_reply(monkeypatch):
    replies = {
        "hi": ["नमस्ते अम्मा, आज कैसी हैं आप?"],
        "fact": ["आज शनिवार है।"],
        "music": ["भजन लगा रहा हूँ।", ToolCall("y", "play_youtube", {"query": "bhajan"})],
    }

    def fn(model, tools, force, msgs):
        if model == "fast" and len(msgs) == 1:
            yield from replies[msgs[-1]["content"][0]["text"].rsplit('"', 2)[-2]]

    scripted(monkeypatch, fn)
    b = brain()
    for text, want in (("hi", True), ("fact", False), ("music", False)):
        run(b, "auto", says_yes(True), text=text)
        assert b.expects_reply("s1") is want, text
    run(b, "auto", says_yes(False), text="fact", verdict=Verdict("emergency", "x"))  # declined the call offer
    assert b.expects_reply("s1") is True
    run(b, "auto", says_yes(True), text="fact", verdict=Verdict("emergency", "x"))  # on the call now
    assert b.expects_reply("s1") is False


def test_howto_goes_straight_to_guide(monkeypatch):
    def fn(model, tools, force, msgs):
        assert "guide" not in tools and "ui_task" not in tools, "the conversational LLM must not decide this"
        if force == "act":
            yield ToolCall("a", "act", {"action": "done", "risk": "none", "say": "Wi-Fi बंद हो गया।"})
        elif not tools:
            yield "[POINT:1:यहाँ] Network & internet दबाइए।"

    scripted(monkeypatch, fn)
    seen = iter([MAGA_HOME, HOME, {**HOME, "nodes": HOME["nodes"] + [{"id": 5, "text": "Internet"}]}] + [HOME] * 20)
    dev = lambda c: ToolResult(c.id, True, next(seen) if c.name == "read_screen" else {"tapped": True})
    t = Turn("maga", "amma", "s1", "How do I turn off WiFi in Settings?", "hi-IN", 0, "सेटिंग्स में वाईफाई कैसे बंद करूँ?")
    b = brain()

    async def go(mode):
        return [
            x
            async for x in b.respond(t, ContextPack(), mode, Verdict("safe"))
            if not isinstance(x, ToolCall) or b.tool_result("s1", dev(x)) or True
        ]

    out = asyncio.run(go("instruct"))
    assert "open_app" not in names(out) and "ui_action" not in names(out), out  # instruct: guide only
    assert any(isinstance(x, ToolCall) and x.name == "highlight" for x in out)
    out = asyncio.run(go("auto"))  # auto: the same rule goes to ui_task, which acts instead of pointing
    assert "वाई-फ़ाई बंद हो गया।" in out
    assert B.phone_task(Turn("maga", "amma", "s", "Hi Maga, how are you?", "hi-IN", 0)) is None
    assert B.phone_task(Turn("maga", "amma", "s", "Play bhajans", "hi-IN", 0, "भजन लगा दो")) is None
    assert B.phone_task(Turn("maga", "amma", "s", "Open WhatsApp", "hi-IN", 0)) == ("com.whatsapp",)


def test_silent_action_gets_one_line_first(monkeypatch):
    def fn(model, tools, force, msgs):
        if model == "fast" and len(msgs) == 1:
            yield ToolCall("y", "play_youtube", {"query": "morning bhajan"})  # no words from the model
        elif model == "fast":
            yield "WRONG: nothing after the action"

    scripted(monkeypatch, fn)
    out = run(brain(), "auto", says_yes(True), text="Play bhajans")
    assert out == ["भजन लगा रहा हूँ, माँ।", ToolCall("y", "play_youtube", {"query": "morning bhajan"})], out


def test_blocked_app_stops_the_guide(monkeypatch):
    def fn(model, tools, force, msgs):
        raise AssertionError("no model call after a blocked open_app")
        yield

    scripted(monkeypatch, fn)
    t = Turn("maga", "amma", "s1", "How do I turn off WiFi in Settings?", "hi-IN", 0, "सेटिंग्स में वाईफाई कैसे बंद करूँ?")
    for mode, err, line in (("auto", "blocked by family settings", "इजाज़त"), ("auto", "launch failed", "नहीं खुल पाया")):
        b = brain()

        def dev(c):
            if c.name == "open_app":
                return ToolResult(c.id, False, {"error": err})
            return ToolResult(c.id, True, MAGA_HOME if c.name == "read_screen" else {})

        async def go():
            out = []
            async for x in b.respond(t, ContextPack(), mode, Verdict("safe")):
                out.append(x)
                if isinstance(x, ToolCall):
                    b.tool_result("s1", dev(x))
            return out

        out = asyncio.run(go())
        seq = [x.name if isinstance(x, ToolCall) else x.strip() for x in out]
        assert seq[:3] == ["read_screen", "चलिए सेटिंग्स खोलते हैं, माँ।", "open_app"] and len(seq) == 4, seq
        assert line in seq[3]  # one line, no read_screen polling after the failed launch


def test_guide_never_ends_silently(monkeypatch):
    replies = iter(["[POINT:none]", "[POINT:2:Display] नीचे Display and touch दबाइए।", "[DONE]"])

    def fn(model, tools, force, msgs):
        if not tools:
            yield next(replies)

    scripted(monkeypatch, fn)
    pixel = {
        "app": SETTINGS,
        "w": 1080,
        "h": 2400,
        "nodes": [
            {"id": 0, "text": "Search settings"},
            {"id": 1, "text": "Network & internet"},
            {"id": 2, "text": "Display and touch / Dark theme, font size, touch"},
        ],
    }
    # after open_app: an unreadable read (ok=False) and a launch-transition read, then Settings
    reads = iter(
        [
            ToolResult("", True, MAGA_HOME),
            ToolResult("", False, {"error": "no root"}),
            ToolResult("", True, LOADING),
            ToolResult("", True, pixel),
            ToolResult("", True, pixel),
            ToolResult("", True, DISPLAY),
        ]
        + [ToolResult("", True, DISPLAY)] * 5
    )

    def dev(c):
        if c.name == "read_screen":
            r = next(reads)
            return ToolResult(c.id, r.ok, r.data)
        return ToolResult(c.id, True, {"tapped": True})

    out = run(brain(), "instruct", dev, text="How do I make the letters bigger in Settings?")
    seq = [x.name if isinstance(x, ToolCall) else x.strip() for x in out]
    assert seq[:2] == ["read_screen", "माँ, पहले नीचे बीच वाला होम बटन दबाइए। फिर मैं सेटिंग्स दिखाता हूँ।"] and "open_app" not in seq, seq
    # [POINT:none] with no words -> one 'can't see' line and one more look, then it points; [DONE] alone -> a closing line
    assert "माँ, मुझे ये ठीक से दिख नहीं रहा, एक बार फिर कोशिश करते हैं।" in seq and "highlight" in seq, seq
    assert seq[-1] == "हो गया माँ, शाबाश!", seq


def test_what_is_this_opens_camera_first(monkeypatch):
    def fn(model, tools, force, msgs):
        assert model == "strong", "no words-only fast reply before the camera"
        assert any("image" in part for part in msgs[-1]["content"])
        yield "अम्मा, यह Bisleri पानी की बोतल है, दवाई नहीं।"

    scripted(monkeypatch, fn)
    dev = lambda c: ToolResult(c.id, True, {"jpeg_b64": "/9j/AA=="} if c.name == "open_camera_and_capture" else {})
    t = Turn("maga", "amma", "s1", "Which medicine is this?", "hi-IN", 0, "यह कौन सी दवाई है?")
    b = brain()

    async def go(turn, device):
        out = []
        async for x in b.respond(turn, ContextPack(), "instruct", Verdict("safe")):
            out.append(x.strip() if isinstance(x, str) else x)
            if isinstance(x, ToolCall):
                b.tool_result("s1", device(x))
        return out

    out = asyncio.run(go(t, dev))
    assert [x.name if isinstance(x, ToolCall) else x for x in out] == [
        "ठीक है माँ, कैमरा खोलता हूँ, दवाई सामने रखिए।",
        "open_camera_and_capture",
        "माँ, यह बिसलेरी पानी की बोतल है, दवाई नहीं।",
    ], out
    out = asyncio.run(go(t, lambda c: ToolResult(c.id, False, {"error": "timeout"})))  # no picture: say so, no model call
    assert out[-1] == "माफ़ कीजिए माँ, फ़ोटो नहीं आ पाई। एक बार फिर से पूछिए।"
    look = lambda text, native="": B.wants_look(Turn("maga", "amma", "s", text, "hi-IN", 0, native))
    assert look("What is this?") and look("x", "ये पढ़ो") and look("x", "ye kya hai") and look("Read this for me")
    assert not look("How do I read this message?") and not look("Call Ravi") and not look("What is the time?")


def test_hindi_is_devanagari_and_tone(monkeypatch):
    p = B.persona("maga")
    assert B.deva("Ravi को call कर रहा हूँ, YouTube पर video चलेगा। OK?", p) == "रवि को कॉल कर रहा हूँ, यूट्यूब पर वीडियो चलेगा। ठीक है?"
    assert B.deva("good morning माँ, Wi-Fi चालू है", p) == "गुड मॉर्निंग माँ, वाई-फ़ाई चालू है"
    assert B.deva("Navigate up दबाइए", p) == "Navigate up दबाइए"  # unknown words stay for the TTS normalizer
    # persona: माँ + आप, a son's calm tone, no endearments; every fixed Hindi line already Devanagari
    assert "आप" in p["system"] and "darling" in p["system"] and "flirty" in p["system"]
    assert "माँ" in B.talking_to(p, Turn("maga", "amma", "s", "x", "hi-IN", 0))
    import re

    for k, v in p["lines"]["hi-IN"].items():
        assert "अम्मा" not in v and not re.search("[A-Za-z]", re.sub(r"\{\w+\}", "", v)), (k, v)  # {addr}/{guardian} filled per user

    def fn(model, tools, force, msgs):
        if model == "fast" and len(msgs) == 1:
            yield "Ravi का video WhatsApp पर आया है।"

    scripted(monkeypatch, fn)
    assert run(brain(), "auto", says_yes(True), text="any news?") == ["रवि का वीडियो व्हाट्सऐप पर आया है।"]
    b = brain()

    async def en(reply):  # by script: a Hindi reply to an English turn still gets the net; an English reply is left alone
        monkeypatch.setattr(B.llm, "stream", lambda *a, **k: _one(reply))
        t = Turn("maga", "amma", "s1", "any news?", "en-IN", 0)
        return [x async for x in b.respond(t, ContextPack(), "auto", Verdict("safe"))]

    async def _one(x):
        yield x

    assert asyncio.run(en("Ravi का video WhatsApp पर आया है, Amma।")) == ["रवि का वीडियो व्हाट्सऐप पर आया है, माँ।"]
    assert asyncio.run(en("Ravi sent a video on WhatsApp, Amma.")) == ["Ravi sent a video on WhatsApp, Amma."]


SITUATION = ContextPack(
    [
        ContextItem("media: YouTube 'Hanuman Chalisa' paused", "situation", "situation", 1.0),
        ContextItem("Maga played 'Hanuman Chalisa' on YouTube (ok)", "situation", "situation", 1.0),
        ContextItem("Ravi is her son", "person", "p1", 1.0),
    ]
)


def test_situation_media_control_and_recap(monkeypatch):
    seen = {}

    def fn(model, tools, force, msgs):
        assert "media_control" in tools
        seen["text"] = msgs[-1]["content"][0]["text"]
        yield "हम हनुमान चालीसा सुन रहे थे, माँ।"

    scripted(monkeypatch, fn)
    b = brain()

    async def go(text, native, pack=SITUATION):
        t = Turn("maga", "amma", "s1", text, "hi-IN", 0, native)
        out = []
        async for x in b.respond(t, pack, "auto", Verdict("safe")):
            out.append(x)
            if isinstance(x, ToolCall):
                b.tool_result("s1", ToolResult(x.id, True))
        return out

    # paused video + a bare "play it": media_control play straight away (speak first), no LLM, no new search
    out = asyncio.run(go("Play it again", "फिर से चलाओ"))
    assert [x.name if isinstance(x, ToolCall) else x for x in out] == ["media_control", "फिर से चला रहा हूँ, माँ।"] and out[0].args == {
        "action": "play"
    }
    out = asyncio.run(go("Stop it", "रोक दो"))  # pause first, then the short line
    assert [x.name if isinstance(x, ToolCall) else x for x in out] == ["media_control", "रोक दिया है, माँ।"] and out[0].args == {
        "action": "pause"
    }
    assert b.expects_reply("s1") is False
    # "what were we doing?" goes to the model with the situation in its own section, apart from memory
    out = asyncio.run(go("What were we doing?", "हम क्या कर रहे थे?"))
    assert out == ["हम हनुमान चालीसा सुन रहे थे, माँ।"]
    assert "Right now" in seen["text"] and "Hanuman Chalisa' paused" in seen["text"] and "[person] Ravi is her son" in seen["text"]
    # no media in the situation and nothing resumed: say so honestly, never 'playing again'
    out = asyncio.run(go("Play it", "चलाओ", ContextPack()))
    assert out[-1] == "अभी कुछ नहीं चल रहा, माँ। भजन लगा दूँ?", out


def test_devanagari_contact_name_goes_out_latin(monkeypatch):
    def fn(model, tools, force, msgs):
        if model == "fast" and len(msgs) == 1:
            yield ToolCall("c1", "call_contact", {"name": "रवि"})

    scripted(monkeypatch, fn)
    out = run(brain(), "auto", says_yes(True), text="Call Ravi")
    assert out[-1].args == {"name": "Ravi"}


def test_reply_language_and_household(monkeypatch):
    p = B.persona("maga")
    t = lambda user, lang: Turn("maga", user, "s", "x", lang, 0)
    # per utterance: English in -> English lines and an English REPLY LANGUAGE; Hindi in -> Devanagari Hindi
    assert B.lines_for(p, t("amma", "en-IN"))["paused"] == "I've paused it, Amma."
    assert B.lines_for(p, t("amma", "hi"))["paused"] == "रोक दिया है, माँ।"
    assert B.lines_for(p, t("appa", "hi-IN"))["paused"] == "रोक दिया है, पापा।"
    assert B.lines_for(p, t("appa", "en"))["call_declined"] == "Okay Appa, I won't call now."
    assert "रवि" in B.lines_for(p, t("amma", "hi-IN"))["abort"] and "Ravi" in B.lines_for(p, t("amma", "en-IN"))["abort"]
    assert "masculine forms for him" in B.talking_to(p, t("appa", "hi-IN")) and "पापा" in B.talking_to(p, t("appa", "hi-IN"))
    monkeypatch.setenv("MAGA_GUARDIAN", "Karthik")
    monkeypatch.setenv("MAGA_GUARDIAN_HI", "कार्तिक")
    assert "कार्तिक" in B.lines_for(p, t("amma", "hi-IN"))["app_blocked"] and B.guardian(p) == "Karthik"
    systems = []

    async def stream(model, system, messages, tools, force=None, max_tokens=500):
        systems.append(system)
        yield "Hello Appa, I'm here."

    monkeypatch.setattr(B.llm, "stream", stream)
    monkeypatch.setattr(B, "mark", lambda *a, **k: None)
    b = brain()

    async def go():
        return [x async for x in b.respond(Turn("maga", "appa", "s9", "Hello", "en-IN", 0), ContextPack(), "auto", Verdict("safe"))]

    assert asyncio.run(go()) == ["Hello Appa, I'm here."]  # English reply untouched by the Devanagari net
    assert "simple, warm Indian English" in systems[0] and "Appa" in systems[0]


class FakeExperts:
    def __init__(self, risk="safe"):
        self.risk, self.calls = risk, []

    async def ask(self, name, question, tenant=None, user=None):
        self.calls.append((name, question, tenant, user))
        return {
            "answer": "Metformin lowers blood sugar in type 2 diabetes. Take it as the doctor prescribed, usually with food.",
            "citations": ["https://en.wikipedia.org/wiki/Metformin"],
            "risk": self.risk,
        }


def test_health_question_goes_to_expert(monkeypatch):
    import sys

    fake = FakeExperts()
    monkeypatch.setitem(sys.modules, "experts", fake)

    def fn(model, tools, force, msgs):
        assert not tools, "only the 'say it in 2-3 sentences' call, no routing LLM"
        assert "Expert answer: Metformin lowers" in msgs[-1]["content"][0]["text"]
        yield "माँ, Metformin शुगर कम करने की दवाई है। इसे डॉक्टर के बताए अनुसार खाने के साथ लेते हैं।"

    scripted(monkeypatch, fn)
    b = brain()
    out = run(b, "auto", says_yes(True), text="What is Metformin for?")
    assert out[0] == "एक मिनट माँ, देखकर बताता हूँ।" and "मेटफॉर्मिन" in out[1], out  # Devanagari net on the expert line too
    assert fake.calls[0][0] == "health" and fake.calls[0][2:] == ("maga", "amma")
    assert b.expert_answers("s1")[0]["citations"] == ["https://en.wikipedia.org/wiki/Metformin"]
    assert B.wants_health(Turn("maga", "amma", "s", "x", "hi-IN", 0, "BP की गोली कब लेनी है?"))
    assert B.wants_health(Turn("maga", "amma", "s", "Can I take paracetamol with my BP tablet?", "en-IN", 0))
    assert not B.wants_health(Turn("maga", "amma", "s", "Play bhajans", "hi-IN", 0))
    # "what is this medicine FOR" / a named medicine -> expert; "which medicine is this?" -> camera
    look = lambda text, native="": B.wants_look(Turn("maga", "amma", "s", text, "hi-IN", 0, native))
    assert not look("What is this medicine for?", "ये दवाई किस लिए है?") and not look("What is this, Metformin?")
    assert look("Which medicine is this?", "यह कौन सी दवाई है?")


def test_expert_red_flag_runs_emergency_flow(monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "experts", FakeExperts(risk="emergency"))

    def fn(model, tools, force, msgs):
        assert model == "strong" and "SAFETY: this sounds like an emergency" in msgs[-1]["content"][0]["text"]
        yield "माँ, घबराइए नहीं, घरवालों को बता दिया है। क्या साँस ठीक आ रही है?"

    scripted(monkeypatch, fn)
    b = brain()
    out = run(b, "auto", says_yes(False), text="I took two BP tablets by mistake, what should I do?")
    names_ = names(out)
    assert names_[:2] == ["say", "alert_family"] and out[1].args["severity"] == "critical" and "confirm" in names_, out
    assert b.expects_reply("s1") is True


def test_no_expert_falls_back_to_the_model(monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "experts", None)  # import fails

    def fn(model, tools, force, msgs):
        if model == "fast" and len(msgs) == 1:
            yield "माँ, यह डॉक्टर से पूछना ठीक रहेगा।"

    scripted(monkeypatch, fn)
    assert run(brain(), "auto", says_yes(True), text="Can I take paracetamol with my BP tablet?") == ["माँ, यह डॉक्टर से पूछना ठीक रहेगा।"]


def test_dose_taken_and_confirm_answers(monkeypatch):
    def fn(model, tools, force, msgs):
        raise AssertionError("no LLM for 'ले ली'")
        yield

    scripted(monkeypatch, fn)
    out = run(brain(), "auto", says_yes(True), text="Yes, I took it")
    assert out[0] == "बहुत अच्छा माँ, मैंने लिख लिया है।" and out[1].name == "remember" and out[1].args["kind"] == "dose_event"
    for text, want in (
        ("हाँ ले ली", True),
        ("खा ली", True),
        ("I took it", True),
        ("haan", True),
        ("yes", True),
        ("अभी नहीं", False),
        ("nahi, bhool gayi", False),
        ("haan, abhi nahi", False),
        ("hmm", None),
    ):
        assert B.confirm_answer(text) is want, text


def test_summarize_day(monkeypatch):
    async def stream(model, system, messages, tools=None, force=None, max_tokens=500):
        assert "5 or 6 short lines" in system
        for line in [
            "- Morning medicine taken at 8:05.\n",
            "- Talked about Priya's school play.\n",
            "- Watched bhajans on YouTube.\n",
            "- One scam SMS blocked (fake KYC); she was warned.\n",
            "- Night medicine not confirmed yet; maybe give her a call.\n",
        ]:
            yield line

    monkeypatch.setattr(B.llm, "stream", stream)
    out = asyncio.run(B.summarize_day("Amma", ["08:05 dose_event Metformin taken", {"alert": "scam sms", "severity": "critical"}]))
    assert out.splitlines()[0] == "Morning medicine taken at 8:05." and len(out.splitlines()) == 5
    assert "quiet day" in asyncio.run(B.summarize_day("Appa", []))

    async def broken(*a, **k):
        raise RuntimeError("down")
        yield

    monkeypatch.setattr(B.llm, "stream", broken)
    assert asyncio.run(B.summarize_day("Amma", ["08:05 dose taken"])) == "08:05 dose taken"


def test_spoken_segments_are_spaced(monkeypatch):
    def fn(model, tools, force, msgs):
        yield "माँ, यह बिसलेरी की बोतल है।"  # no leading space from the model

    scripted(monkeypatch, fn)
    b = brain()

    async def go():
        t = Turn("maga", "amma", "s1", "What is this?", "hi-IN", 0, "ये क्या है?")
        out = []
        async for x in b.respond(t, ContextPack(), "auto", Verdict("safe")):
            out.append(x)
            if isinstance(x, ToolCall):
                b.tool_result("s1", ToolResult(x.id, True, {"jpeg_b64": "/9j/AA=="}))
        return "".join(x for x in out if isinstance(x, str))  # what backend's caption becomes

    assert asyncio.run(go()) == "ठीक है माँ, कैमरा खोलता हूँ, जो दिखाना है वो सामने रखिए। माँ, यह बिसलेरी की बोतल है।"


def test_maps_route(monkeypatch):
    def fn(model, tools, force, msgs):
        raise AssertionError("maps is a rule route: no LLM, no screen reading")
        yield

    scripted(monkeypatch, fn)
    cases = [
        ("Where is the nearest temple?", "सबसे पास मंदिर कहाँ है?", ("nearest temple", "search")),
        ("How do I get to the hospital?", "अस्पताल कैसे जाऊँ?", ("hospital", "navigate")),
        ("I have to go to the temple", "मंदिर जाना है", ("temple", "navigate")),
        ("Take me to Apollo Hospital", "", ("Apollo Hospital", "navigate")),
    ]
    for text, native, want in cases:
        t = Turn("maga", "amma", "s1", text, "hi-IN", 0, native)
        assert B.maps_request(t) == want, (text, B.maps_request(t))
    assert B.maps_request(Turn("maga", "amma", "s", "Book a cab to the temple", "hi-IN", 0)) is None  # cab beat stays auto mode
    assert B.maps_request(Turn("maga", "amma", "s", "How do I go to Settings?", "hi-IN", 0)) is None
    b = brain()

    async def go():
        t = Turn("maga", "amma", "s1", "Where is the nearest temple?", "hi-IN", 0, "सबसे पास मंदिर कहाँ है?")
        out = []
        async for x in b.respond(t, ContextPack(), "instruct", Verdict("safe")):
            out.append(x)
            if isinstance(x, ToolCall):
                b.tool_result("s1", ToolResult(x.id, True, {"opened": True}))
        return out

    out = asyncio.run(go())
    assert [x.name if isinstance(x, ToolCall) else x for x in out] == ["चलिए मैप्स में देखते हैं, माँ।", "open_maps"], out
    assert out[1].args == {"query": "nearest temple", "mode": "search"} and b.expects_reply("s1") is False


def test_generic_play_resumes(monkeypatch):
    calls = []

    def fn(model, tools, force, msgs):
        calls.append(model)
        yield "भजन ढूँढ रहा हूँ।"
        yield ToolCall("y", "play_youtube", {"query": "bhajan"})

    scripted(monkeypatch, fn)
    opened = ContextPack([ContextItem("Maga played 'Hanuman Chalisa' on YouTube (play_youtube ok)", "situation", "situation", 1.0)])
    b = brain()

    async def go(pack, state):
        t = Turn("maga", "amma", "s1", "Play some video", "hi-IN", 0, "कोई वीडियो प्ले करो")
        out = []
        async for x in b.respond(t, pack, "auto", Verdict("safe")):
            out.append(x.strip() if isinstance(x, str) else x)
            if isinstance(x, ToolCall):
                b.tool_result("s1", ToolResult(x.id, True, {"state": state} if x.name == "media_control" else {}))
        return [x.name if isinstance(x, ToolCall) else x for x in out]

    # last action was play_youtube: resume it, no search, no LLM
    assert asyncio.run(go(opened, "playing")) == ["media_control", "फिर से चला रहा हूँ, माँ।"] and not calls
    # state unknown: try media_control play first; it resumed -> done
    assert asyncio.run(go(ContextPack(), "playing")) == ["media_control", "फिर से चला रहा हूँ, माँ।"] and not calls
    # state unknown and nothing resumed -> only then the normal turn searches
    assert asyncio.run(go(ContextPack(), "none")) == ["media_control", "भजन ढूँढ रहा हूँ।", "play_youtube"]
    assert B.generic_play("कोई वीडियो प्ले करो") and B.generic_play("play it again") and not B.generic_play("Play Hanuman Chalisa")


class FakeExpertGallery:
    """experts.ask for youtube / groceries / finance, recording what was asked."""

    def __init__(self):
        self.calls = []

    async def ask(self, name, question, tenant=None, user=None, session=None):
        self.calls.append(name)
        return {
            "youtube": {"answer": "Gulab jamun recipe", "videos": [{"video_id": "AbCdEfGhIjK", "title": "Gulab Jamun Recipe | Nisha"}]},
            "groceries": {"answer": "Open Blinkit, search 'Amul Taaza milk 1L', add 1 to cart, go to checkout."},
            "finance": {
                "answer": "You spent Rs 12,450 this month.",
                "spoken": "माँ, इस महीने बारह हज़ार चार सौ पचास रुपये खर्च हुए।",
                "risk": "safe",
                "citations": ["sms:HDFC"],
            },
        }[name]


def _go(b, text, native, mode, pack, device):
    async def go():
        t = Turn("maga", "amma", "s1", text, "hi-IN", 0, native)
        out = []
        async for x in b.respond(t, pack, mode, Verdict("safe")):
            out.append(x.strip() if isinstance(x, str) else x)
            if isinstance(x, ToolCall):
                b.tool_result("s1", device(x))
        return out

    return asyncio.run(go())


def test_gallery_experts_route_only_when_enabled(monkeypatch):
    import sys

    gallery = FakeExpertGallery()
    monkeypatch.setitem(sys.modules, "experts", gallery)
    llm_calls = []

    def fn(model, tools, force, msgs):
        llm_calls.append(force or model)
        if force == "act":  # groceries: the auto loop stops at the ₹ checkout button
            screen = msgs[-1]["content"][0]["text"]
            assert "Plan: Open Blinkit" in screen
            yield ToolCall("a", "act", {"action": "tap", "node_id": "2", "risk": "none", "say": ""})
        elif model == "fast" and len(msgs) == 1:
            yield "ठीक है।"

    scripted(monkeypatch, fn)
    on = ContextPack([ContextItem("experts_enabled: health, youtube, groceries, finance", "settings", "settings", 1.0)])
    ok = lambda c: ToolResult(c.id, True, {"confirmed": False} if c.name == "confirm" else {})
    # youtube: the expert's exact video, no search
    out = _go(brain(), "Show me the gulab jamun recipe", "गुलाब जामुन की रेसिपी दिखाओ", "auto", on, ok)
    yt = [x for x in out if isinstance(x, ToolCall)][0]
    assert yt.name == "play_youtube" and yt.args["video_id"] == "AbCdEfGhIjK" and out[0] == "अभी लगा रहा हूँ, माँ।"
    # finance: the expert's spoken line as-is
    assert (
        _go(brain(), "How much did I spend this month?", "इस महीने कितना खर्च हुआ?", "auto", on, ok)[-1]
        == "माँ, इस महीने बारह हज़ार चार सौ पचास रुपये खर्च हुए।"
    )
    # groceries: plan -> auto loop on Blinkit -> the ₹ button needs her yes (she says no)
    blinkit = {
        "app": "com.grofers.customerapp",
        "nodes": [{"id": 0, "text": "Amul Taaza 1L"}, {"id": 1, "text": "Cart"}, {"id": 2, "text": "Pay ₹56", "clickable": True}],
    }
    dev = lambda c: ToolResult(c.id, True, blinkit if c.name == "read_screen" else {"confirmed": False} if c.name == "confirm" else {})
    out = _go(brain(), "Order some milk", "दूध मंगवा दो", "instruct", on, dev)
    assert out[0].startswith("ठीक है माँ, मैं ऑर्डर तैयार करता हूँ") and "confirm" in names(out) and "ui_action" not in names(out), out
    assert gallery.calls == ["youtube", "finance", "groceries"]
    # not enabled (default health only): the normal turn handles it, no expert asked
    gallery.calls.clear()
    _go(brain(), "Show me the gulab jamun recipe", "गुलाब जामुन की रेसिपी दिखाओ", "auto", ContextPack(), ok)
    assert gallery.calls == [] and B.enabled_experts(ContextPack()) == {"health"}


def test_youtube_falls_back_to_query(monkeypatch):
    import sys

    class NoVideo:
        async def ask(self, name, question, tenant=None, user=None):
            return {"answer": "no match"}

    monkeypatch.setitem(sys.modules, "experts", NoVideo())
    scripted(monkeypatch, lambda *a: iter(()))
    on = ContextPack([ContextItem("experts_enabled: youtube", "settings", "settings", 1.0)])
    out = _go(brain(), "Play bhajans", "भजन लगाओ", "auto", on, lambda c: ToolResult(c.id, True))
    assert out == ["भजन लगा रहा हूँ, माँ।", ToolCall(out[1].id, "play_youtube", {"query": "Play bhajans"})]


def test_past_references_and_repeat(monkeypatch):
    def fn(model, tools, force, msgs):
        if len(msgs) == 1:
            yield "हनुमान चालीसा लगा रहा हूँ।"
            yield ToolCall("y", "play_youtube", {"query": "Hanuman Chalisa"})

    scripted(monkeypatch, fn)
    b = brain()
    played = lambda c: ToolResult(
        c.id, True, {"video_id": "AETFvQonfV8", "title": "Hanuman Chalisa | Gulshan Kumar"} if c.name == "play_youtube" else {}
    )
    _go(b, "Play Hanuman Chalisa", "हनुमान चालीसा लगाओ", "auto", ContextPack(), played)
    # 'वो वाला वीडियो फिर से लगाओ' -> the exact video from the action log
    out = _go(b, "Play that video again", "वो वाला वीडियो फिर से लगाओ", "auto", ContextPack(), played)
    assert out[-1].name == "play_youtube" and out[-1].args["video_id"] == "AETFvQonfV8", out
    # 'do that again' repeats the last action with its args
    out = _go(b, "Do that again", "फिर से करो", "auto", ContextPack(), played)
    assert out[0] == "ठीक है माँ, फिर से करता हूँ।" and out[1].name == "play_youtube" and out[1].args["video_id"] == "AETFvQonfV8"
    # a reference item from the context (yesterday's video, another session)
    ref = ContextPack([ContextItem("yesterday: played 'Morning Aarti' on YouTube (video_id=ZyXwVuTsRqP)", "reference", "r1", 1.0)])
    out = _go(brain(), "Play the video from yesterday again", "जो कल देखा था वो वाला वीडियो लगाओ", "auto", ref, played)
    assert out[-1].args == {"video_id": "ZyXwVuTsRqP", "title": "Morning Aarti", "query": "Morning Aarti"}


def test_you_do_it_runs_one_task_in_auto(monkeypatch):
    def fn(model, tools, force, msgs):
        if force == "act":
            yield ToolCall("a", "act", {"action": "done", "risk": "none", "say": "हो गया।"})
        elif not tools:
            yield "[POINT:1:यहाँ] नेटवर्क दबाइए।"

    scripted(monkeypatch, fn)
    b = brain()
    home = HOME
    dev = lambda c: ToolResult(c.id, True, home if c.name == "read_screen" else {})
    _go(
        b,
        "How do I turn off WiFi in Settings?",
        "सेटिंग्स में वाईफाई कैसे बंद करूँ?",
        "instruct",
        ContextPack(),
        lambda c: ToolResult(
            c.id, *((False, {"error": "timeout"}) if c.name == "highlight" else (True, home if c.name == "read_screen" else {}))
        ),
    )
    out = _go(b, "You do it", "तुम ही कर दो", "instruct", ContextPack(), dev)
    assert out[0] == "ठीक है माँ, मैं कर देता हूँ।" and "हो गया।" in out and "highlight" not in names(out), out


def test_suggest_line(monkeypatch):
    async def stream(model, system, messages, tools=None, force=None, max_tokens=500):
        assert "yes/no" in system and "माँ" in system
        yield "Amma, सुबह के भजन लगा दूँ?"

    monkeypatch.setattr(B.llm, "stream", stream)
    assert asyncio.run(B.suggest_line("amma", "7 AM, she usually listens to bhajans")) == "माँ, सुबह के भजन लगा दूँ?"

    async def down(*a, **k):
        raise RuntimeError("x")
        yield

    monkeypatch.setattr(B.llm, "stream", down)
    assert asyncio.run(B.suggest_line("appa", "temple visit today", "en-IN")) == "Appa, temple visit today?"


class FakeRide:
    def __init__(self, plan, risk="safe", spoken="माँ, मंदिर के लिए Uber Auto देख रहा हूँ, लगभग ₹80 लगेंगे।"):
        self.r = {"answer": "x", "spoken": spoken, "citations": [], "risk": risk, "plan": plan}

    async def ask(self, name, question, tenant=None, user=None, lang=None):
        assert name == "ride"
        return self.r


TEMPLE = {
    "app": "uber",
    "package": "com.ubercab",
    "pickup": "current location",
    "drop": "ISKCON Temple, Rajajinagar",
    "place": "Temple",
    "vehicle": "auto",
    "vehicle_label": "Uber Auto",
    "est_fare": "₹80",
    "steps": ["open Uber", "set the drop to ISKCON Temple", "pick Uber Auto", "Stop before Book: ask her and wait for her yes"],
    "stop_before": "Book",
}
RIDE_ON = ContextPack([ContextItem("Family settings: enabled experts: health, ride.", "settings", "settings", 1.0)])
CHOOSE = {
    "app": "com.ubercab",
    "nodes": [
        {"id": 0, "text": "Uber Auto / 4 min / ₹80"},
        {"id": 1, "text": "Uber Go / ₹140"},
        {"id": 2, "text": "Book Uber Auto", "clickable": True},
    ],
}
CHOOSE_GO = {**CHOOSE, "nodes": CHOOSE["nodes"][:2] + [{"id": 2, "text": "Book Uber Go", "clickable": True}]}
TRIP = {
    "app": "com.ubercab",
    "nodes": [
        {"id": 0, "text": "Driver: Ramesh Kumar ★4.9"},
        {"id": 1, "text": "KA 01 AB 1234"},
        {"id": 2, "text": "Arriving in 4 min"},
        {"id": 3, "text": "Share PIN"},
        {"id": 4, "text": "4"},
        {"id": 5, "text": "2"},
        {"id": 6, "text": "7"},
        {"id": 7, "text": "1"},
    ],
}


def _ride_run(monkeypatch, expert, device, text="Call an auto to the temple", native="मंदिर के लिए ऑटो बुला दो", pack=RIDE_ON):
    import sys

    monkeypatch.setitem(sys.modules, "experts", expert)

    def fn(model, tools, force, msgs):
        if force == "act":
            screen = msgs[-1]["content"][0]["text"].split("Screen:")[1]
            assert re.search("Stop before the final Book|then tap Choose/Book", msgs[-1]["content"][0]["text"])
            yield ToolCall(
                "a",
                "act",
                {"action": "tap", "node_id": "2", "risk": "booking", "say": ""}
                if "Book Uber Auto" in screen
                else {"action": "done", "risk": "none", "say": ""},
            )
        else:
            raise AssertionError("no conversational LLM for a ride")

    scripted(monkeypatch, fn)
    return _go(brain(), text, native, "instruct", pack, device)


def test_ride_books_only_on_her_yes(monkeypatch):
    seen = iter([CHOOSE, TRIP, TRIP, TRIP])

    def dev(c, yes=True):
        if c.name == "read_screen":
            return ToolResult(c.id, True, next(seen))
        return ToolResult(c.id, True, {"confirmed": yes} if c.name == "confirm" else {})

    out = _ride_run(monkeypatch, FakeRide(TEMPLE), dev)
    seq = [x.name if isinstance(x, ToolCall) else x for x in out]
    assert seq[0] == "माँ, मंदिर के लिए उबर ऑटो देख रहा हूँ, लगभग ₹80 लगेंगे।" and seq[1] == "open_ride", seq  # one calm line first
    confirm = next(x for x in out if isinstance(x, ToolCall) and x.name == "confirm")
    assert confirm.args["question"] == "माँ, मंदिर के लिए उबर ऑटो लगभग ₹80, बुक कर दूँ?"
    book = [x for x in out if isinstance(x, ToolCall) and x.name == "ui_action"]
    assert book and book[0].args["node_id"] == 2 and seq.index("confirm") < seq.index("ui_action")  # Book only after her yes
    alert = next(x for x in out if isinstance(x, ToolCall) and x.name == "alert_family")
    assert "KA 01 AB 1234" in alert.args["summary"] and "Ramesh Kumar" in alert.args["summary"] and alert.args["severity"] == "info"
    assert seq[-1].startswith("माँ, गाड़ी बुक हो गई, आ रही है, नंबर KA 01 AB 1234।") and "4 मिनट में" in seq[-1], seq[-1]
    # she says no: no Book tap, no trip alert
    seen = iter([CHOOSE, TRIP])
    out = _ride_run(monkeypatch, FakeRide(TEMPLE), lambda c: dev(c, yes=False))
    assert "ui_action" not in names(out) and "alert_family" not in names(out) and out[-1] == "ठीक है माँ, बुक नहीं किया।"


def test_ride_without_the_app_never_fakes_it(monkeypatch):
    dev = lambda c: (
        ToolResult(c.id, False, {"error": "not installed"})
        if c.name in ("open_app", "open_ride")
        else ToolResult(c.id, True, {"confirmed": True} if c.name == "confirm" else {})
    )
    out = _ride_run(monkeypatch, FakeRide(TEMPLE), dev)
    assert names(out) == ["say", "open_ride", "open_app", "confirm", "call_contact"], out
    assert "नहीं है" in out[3].args["question"] and out[4].args == {"name": "Ravi"}  # offers the guardian, books nothing


def test_ride_unknown_place_asks_and_night_tells_the_son(monkeypatch):
    where = FakeRide({**TEMPLE, "drop": None, "place": None, "steps": ["ask her where"]}, risk="caution", spoken="माँ, कहाँ जाना है?")
    out = _ride_run(monkeypatch, where, lambda c: ToolResult(c.id, True), text="Call a cab", native="गाड़ी बुला दो")
    assert out == ["माँ, कहाँ जाना है?"]
    night = FakeRide(
        {
            **TEMPLE,
            "night": True,
            "vehicle": "mini",
            "vehicle_label": "Uber Go",
            "est_fare": "₹160",
            "steps": ["after 8 PM: cab, tell Karthik first", "Stop before Book"],
        },
        risk="caution",
        spoken="",
    )
    seen = iter([CHOOSE] + [CHOOSE_GO] * 4)
    out = _ride_run(monkeypatch, night, lambda c: ToolResult(c.id, True, next(seen) if c.name == "read_screen" else {"confirmed": False}))
    seq = [x.name if isinstance(x, ToolCall) else x for x in out]
    assert seq[:4] == [
        "माँ, मंदिर के लिए उबर गो देख रहा हूँ, लगभग ₹160 लगेंगे।",
        "माँ, रात हो गई है, इसलिए मैं कैब देख रहा हूँ और रवि को भी बता रहा हूँ।",
        "alert_family",
        "open_ride",
    ], seq
    assert out[2].args["severity"] == "attention"


def test_ride_only_when_enabled(monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "experts", FakeRide(TEMPLE))

    def fn(model, tools, force, msgs):
        yield "ठीक है माँ।"

    scripted(monkeypatch, fn)
    out = _go(brain(), "Call an auto to the temple", "मंदिर के लिए ऑटो बुला दो", "auto", ContextPack(), lambda c: ToolResult(c.id, True))
    assert "open_app" not in names(out)  # ride not enabled: no ride flow
    assert B.wants_ride(Turn("maga", "amma", "s", "Take me home", "hi-IN", 0)) and B.wants_ride(
        Turn("maga", "amma", "s", "x", "hi-IN", 0, "डॉक्टर साहब के पास जाना है, गाड़ी बुला दो")
    )
    assert not B.wants_ride(Turn("maga", "amma", "s", "Where is the nearest temple?", "hi-IN", 0))


def test_explicit_call_dials_by_rule_and_never_just_says_so(monkeypatch):
    people = ContextPack(
        [
            ContextItem("Karthik is her son, phone +91 99999 00001, aliases कार्तिक", "person", "p1", 1.0),
            ContextItem("Dr. Sharma is her doctor, phone +91 80 2345 6789", "person", "p2", 1.0),
        ]
    )

    def fn(model, tools, force, msgs):
        raise AssertionError("an explicit call needs no model")
        yield

    scripted(monkeypatch, fn)
    for text, native, want in (
        ("Please call Karthik.", "", {"name": "Karthik", "number": "+91 99999 00001"}),
        ("Please call Kartik now", "", {"name": "Kartik"}),
        ("Call the doctor", "", {"name": "Dr. Sharma", "number": "+91 80 2345 6789"}),
        ("Call Karthik", "कार्तिक को फ़ोन लगाओ", {"name": "Karthik", "number": "+91 99999 00001"}),
    ):
        out = _go(brain(), text, native, "auto", people, lambda c: ToolResult(c.id, True))
        assert names(out) == ["say", "call_contact"] and out[1].args == want, (text, out)
    assert B.call_target(Turn("maga", "amma", "s", "Call a cab to the temple", "hi-IN", 0), people, B.persona("maga")) is None
    # the model SAYS it is calling but emits no call_contact: the brain dials (she asked) instead of leaving it hanging
    monkeypatch.setattr(B, "call_target", lambda turn, context, p: None)  # pretend the rule route missed it
    monkeypatch.setenv("MAGA_GUARDIAN", "Karthik")
    monkeypatch.setenv("MAGA_GUARDIAN_HI", "कार्तिक")

    def says_only(model, tools, force, msgs):
        if model == "fast" and len(msgs) == 1:
            yield "मैं कार्तिक को कॉल कर रहा हूँ, Amma."

    scripted(monkeypatch, says_only)
    out = _go(brain(), "Could you ring my boy Karthik for me", "", "auto", people, lambda c: ToolResult(c.id, True))
    assert names(out)[-1] == "call_contact" and out[-1].args == {"name": "Karthik"} and out[0] == "मैं कार्तिक को कॉल कर रहा हूँ, माँ.", out


def test_hindi_reply_uses_her_devanagari_names(monkeypatch):
    pack = ContextPack(
        [
            ContextItem("Karthik is her son, phone +91 99999 00001, aliases: कार्तिक, beta", "person", "p1", 1.0),
            ContextItem("Dr. Sharma (डॉक्टर शर्मा) is her doctor", "person", "p2", 1.0),
            ContextItem("Temple: ISKCON Temple, Rajajinagar; aliases मंदिर, mandir", "place", "pl1", 1.0),
        ]
    )

    def fn(model, tools, force, msgs):
        yield "Kartik और Dr. Sharma को बता दिया है, Temple वाली बात भी।"  # STT spelling 'Kartik' vs the seed's 'Karthik'

    scripted(monkeypatch, fn)
    out = _go(brain(), "Tell them", "उनको बता दो", "auto", pack, lambda c: ToolResult(c.id, True))
    assert out == ["कार्तिक और डॉक्टर शर्मा को बता दिया है, मंदिर वाली बात भी।"], out
    assert B.hindi_names("Calling Kartik, Amma.", {}) == "Calling Kartik, Amma."  # no names known: untouched


def test_english_sentence_on_hindi_turn_stays_english(monkeypatch):
    def fn(model, tools, force, msgs):
        yield "Calling Kartik now, Amma, he should pick up soon."

    scripted(monkeypatch, fn)
    pack = ContextPack([ContextItem("Karthik is her son, aliases कार्तिक", "person", "p1", 1.0)])
    assert _go(brain(), "hello", "hello", "auto", pack, lambda c: ToolResult(c.id, True)) == [
        "Calling Kartik now, Amma, he should pick up soon."
    ]


def test_speaker_son_and_daughter(monkeypatch):
    import re
    import sys

    masc = re.compile(r"ता हूँ|रहा हूँ|ूँगा(?![ऀ-ॣ])|सकता(?![ऀ-ॣ])|लगाता।|वाला हूँ")
    son, dau = B.fixed_lines(speaker="son"), B.fixed_lines(speaker="daughter")
    assert son["calling"] == "{name} को फ़ोन लगा रहा हूँ, माँ।" and dau["calling"] == "{name} को फ़ोन लगा रही हूँ, माँ।"
    assert not [k for k, v in dau.items() if masc.search(v)], [(k, v) for k, v in dau.items() if masc.search(v)]
    assert B.fixed_lines(lang="en-IN", speaker="daughter") == B.fixed_lines(lang="en-IN", speaker="son")  # English has no gender here
    # her own forms stay feminine, a third person stays as is
    assert B.as_daughter("आप ले सकती हैं। रवि आ सकता है।") == "आप ले सकती हैं। रवि आ सकता है।"

    seen = {}

    async def stream(model, system, messages, tools, force=None, max_tokens=500):
        seen["system"] = system
        yield "मैं अभी देख रहा हूँ, और आपको याद दिला दूँगा। मैं दवा की खुराक नहीं बता सकता।"

    monkeypatch.setattr(B.llm, "stream", stream)
    monkeypatch.setattr(B, "mark", lambda *a, **k: None)
    b = brain()

    async def go(spk, text="How are you?", native="आप कैसे हो?"):
        t = Turn("maga", "amma", "s1", text, "hi-IN", 0, native, speaker=spk)
        out = []
        async for x in b.respond(t, ContextPack(), "auto", Verdict("safe")):
            out.append(x.strip() if isinstance(x, str) else x)
            if isinstance(x, ToolCall):
                b.tool_result("s1", ToolResult(x.id, True))
        return out

    assert " ".join(asyncio.run(go("daughter"))) == "मैं अभी देख रही हूँ, और आपको याद दिला दूँगी। मैं दवा की खुराक नहीं बता सकती।"
    assert "YOU SPEAK AS their daughter" in seen["system"]
    assert " ".join(asyncio.run(go("son"))) == "मैं अभी देख रहा हूँ, और आपको याद दिला दूँगा। मैं दवा की खुराक नहीं बता सकता।"
    assert "YOU SPEAK AS their son" in seen["system"]
    out = asyncio.run(go("daughter", "Call Ravi", "रवि को फ़ोन लगाओ"))  # rule-route line follows the speaker too
    assert out[0] == "रवि को फ़ोन लगा रही हूँ, माँ।"

    class Ex:  # experts.ask gets speaker=
        def __init__(self):
            self.kw = {}

        async def ask(self, name, question, tenant=None, user=None, speaker=None):
            self.kw = {"speaker": speaker}
            return {"answer": "x", "spoken": "मैं बताती हूँ, यह शुगर की दवाई है।", "risk": "safe"}

    ex = Ex()
    monkeypatch.setitem(sys.modules, "experts", ex)
    asyncio.run(go("daughter", "What is Metformin for?", "मेटफॉर्मिन किस लिए है?"))
    assert ex.kw == {"speaker": "daughter"}


def _task_run(monkeypatch, task, device, approve_answer=True, expert=None, speaker="son"):
    import sys

    if expert:
        monkeypatch.setitem(sys.modules, "experts", expert)

    def fn(model, tools, force, msgs):
        if force == "act":
            screen = msgs[-1]["content"][0]["text"].split("Screen:")[1]
            yield ToolCall(
                "a",
                "act",
                {"action": "tap", "node_id": "2", "risk": "booking", "say": ""}
                if "Book Uber Auto" in screen or "Choose Auto" in screen
                else {"action": "done", "risk": "none", "say": ""},
            )

    scripted(monkeypatch, fn)
    b, steps, asked = brain(), [], []

    async def ask_family(q, detail):
        asked.append((q, detail))
        return approve_answer

    async def go():
        t = Turn("maga", "amma", "s1", "", "hi-IN", 0, speaker=speaker)
        out = []
        async for x in b.run_task(t, task, steps.append, ask_family):
            out.append(x.strip() if isinstance(x, str) else x)
            if isinstance(x, ToolCall):
                b.tool_result("s1", device(x))
        return out

    return asyncio.run(go()), steps, asked


def test_family_task_ride_son_approves(monkeypatch):
    seen = iter([CHOOSE, TRIP, TRIP])
    dev = lambda c: ToolResult(c.id, True, next(seen) if c.name == "read_screen" else {})
    out, steps, asked = _task_run(
        monkeypatch, {"expert": "ride", "request": "book Amma an auto to the temple"}, dev, True, FakeRide(TEMPLE, spoken="")
    )  # no expert 'spoken': Maga's own family line
    seq = [x.name if isinstance(x, ToolCall) else x for x in out]
    assert seq[0] == "माँ, रवि ने आपके लिए मंदिर की गाड़ी बुक करने को कहा है। मैं देख रहा हूँ।", seq
    assert "confirm" not in seq and asked and asked[0][1]["fare"] == "₹80"  # the son approves, not her
    assert "रवि से पूछ रहा हूँ, माँ, एक मिनट।" in seq and seq.index("ui_action") > seq.index("रवि से पूछ रहा हूँ, माँ, एक मिनट।")
    assert any("KA 01 AB 1234" in st for st in steps) and any(st.startswith("Opened Uber") for st in steps) and steps[-1] == "Done"
    # the son says no: nothing booked, she hears it kindly
    seen = iter([CHOOSE])
    out, steps, _ = _task_run(monkeypatch, {"expert": "ride", "request": "x"}, dev, False, FakeRide(TEMPLE), speaker="daughter")
    seq = [x.name if isinstance(x, ToolCall) else x for x in out]
    assert "ui_action" not in seq and seq[-1] == "माँ, रवि ने अभी मना कर दिया है। कोई बात नहीं, बाद में देखेंगे।"
    assert seq[0] == "माँ, रवि ने आपके लिए मंदिर की गाड़ी बुक करने को कहा है। मैं देख रही हूँ।"  # the son's intro first (daughter voice)
    assert seq[1] == "माँ, मंदिर के लिए उबर ऑटो देख रही हूँ, लगभग ₹80 लगेंगे।"  # then the expert's spoken
    assert "रवि से पूछ रही हूँ, माँ, एक मिनट।" in seq
    # a free-text place on a family task: the candidate goes to the SON in English, never a confirm to her
    cand = {"candidate": "204, Road Number 7, near Sri Peddamma Thalli Temple, Jubilee Hills, Hyderabad 500033"}
    dev = lambda c: ToolResult(c.id, c.name != "open_ride", cand if c.name == "open_ride" else CHOOSE if c.name == "read_screen" else {})
    out, steps, asked = _task_run(
        monkeypatch,
        {"expert": "ride", "request": "x"},
        dev,
        False,
        FakeRide({**TEMPLE, "free_text": True, "place": None, "drop": "Peddamma gudi"}, spoken=""),
    )
    assert (
        "confirm" not in names(out)
        and asked[0][0]
        == "Uber found 'near Sri Peddamma Thalli Temple, Jubilee Hills' for Amma's ride to 'Peddamma gudi'. Is that the right place?"
    ), asked


def test_family_task_youtube_and_medicine(monkeypatch):
    class YT:
        async def ask(self, name, q, tenant=None, user=None):
            return {"video_id": "AETFvQonfV8", "title": "Hanuman Chalisa"}

    out, steps, asked = _task_run(
        monkeypatch, {"expert": "youtube", "request": "play Hanuman Chalisa on her phone"}, lambda c: ToolResult(c.id, True), expert=YT()
    )
    assert out[-1].name == "play_youtube" and out[-1].args["video_id"] == "AETFvQonfV8" and not asked
    assert "Playing 'Hanuman Chalisa' on her phone" in steps
    out, steps, _ = _task_run(
        monkeypatch,
        {"expert": "medicine", "request": "remind her about Metformin now"},
        lambda c: ToolResult(c.id, True, {"confirmed": True} if c.name == "confirm" else {}),
    )
    seq = [x.name if isinstance(x, ToolCall) else x for x in out]
    assert seq[:2] == ["माँ, रवि ने याद दिलाने को कहा है: मेटफॉर्मिन लेने का समय हो गया है।", "confirm"] and "remember" in seq
    assert out[1].args["kind"] == "reminder" and "She took Metformin" in steps


def test_onboarding_lines_both_speakers():
    keys = ["onboard_welcome", "onboard_mic", "onboard_screen", "onboard_notifications", "onboard_overlay", "onboard_test", "onboard_done"]
    son, dau = B.fixed_lines(speaker="son"), B.fixed_lines(speaker="daughter")
    assert all(k in son and k in dau and "{" not in son[k] for k in keys)
    assert son["onboard_welcome"].endswith("साथ रहूँगा।") and dau["onboard_welcome"].endswith("साथ रहूँगी।")
    assert B.fixed_lines(lang="en-IN")["onboard_test"] == "Now press the button and say: Hello Maga."


def test_dose_status_is_not_an_expert_question():
    assert not B.wants_health(Turn("maga", "amma", "s", "Did I take my night medicine?", "hi-IN", 0, "मैंने रात की दवाई ली क्या?"))


def test_family_task_passes_origin_and_asker(monkeypatch):
    class Ex:
        def __init__(self):
            self.kw = None

        async def ask(
            self, name, question, tenant=None, user=None, session=None, asker=None, lang=None, speaker="son", origin="parent", ctx=None
        ):
            self.kw = dict(name=name, question=question, origin=origin, asker=asker, speaker=speaker)
            return {
                "video_id": "AETFvQonfV8",
                "title": "Hanuman Chalisa",
                "answer": "Playing Hanuman Chalisa (T-Series, 10 min) on Amma's phone.",
                "spoken": "माँ, कार्तिक ने आपके लिए हनुमान चालीसा भेजा है, अभी लगा रहा हूँ।",
            }

    ex = Ex()
    out, steps, _ = _task_run(
        monkeypatch,
        {"expert": "youtube", "request": "play Hanuman Chalisa on her phone", "asker": "karthik"},
        lambda c: ToolResult(c.id, True),
        expert=ex,
    )
    assert ex.kw == dict(name="youtube", question="play Hanuman Chalisa on her phone", origin="family", asker="karthik", speaker="son")
    assert out[0] == "माँ, कार्तिक ने आपके लिए हनुमान चालीसा भेजा है, अभी लगा रहा हूँ।"  # the expert's spoken, for her
    assert steps[0] == "Playing Hanuman Chalisa (T-Series, 10 min) on Amma's phone."  # its answer, for the son
    # her own voice turns keep origin='parent'
    import sys

    monkeypatch.setitem(sys.modules, "experts", ex)
    on = ContextPack([ContextItem("enabled experts: youtube", "settings", "settings", 1.0)])
    _go(brain(), "Play Hanuman Chalisa", "हनुमान चालीसा लगाओ", "auto", on, lambda c: ToolResult(c.id, True))
    assert ex.kw["origin"] == "parent" and ex.kw["asker"] is None


def test_family_alerts_are_plain_english(monkeypatch):
    import re

    tech = re.compile(r"com\.|alert_family|open_app|ui_task|severity|\bamma\b|Steps:|Plan:")  # lowercase 'amma' = a raw user id

    def alerts(out):
        return [x.args["summary"] for x in out if isinstance(x, ToolCall) and x.name == "alert_family"]

    seen = iter([CHOOSE, TRIP, TRIP, TRIP])
    dev = lambda c: ToolResult(c.id, True, next(seen) if c.name == "read_screen" else {"confirmed": True} if c.name == "confirm" else {})
    booked = alerts(_ride_run(monkeypatch, FakeRide(TEMPLE), dev))
    assert booked == ["Amma's Uber Auto to Temple is booked (about ₹80). Driver Ramesh Kumar car KA 01 AB 1234."] or (
        len(booked) == 1 and booked[0].startswith("Amma's Uber Auto to Temple is booked") and "KA 01 AB 1234" in booked[0]
    ), booked
    night = FakeRide(
        {**TEMPLE, "night": True, "vehicle_label": "Uber Go", "steps": ["late: tell Karthik first", "Stop before Book"]},
        risk="caution",
        spoken="",
    )
    seen = iter([CHOOSE] + [CHOOSE_GO] * 4)
    n = alerts(
        _ride_run(monkeypatch, night, lambda c: ToolResult(c.id, True, next(seen) if c.name == "read_screen" else {"confirmed": False}))
    )
    assert re.fullmatch(
        r"Amma asked for an Uber Go to Temple at \d{1,2}:\d\d [AP]M\. It's late, so Maga will check with her before booking\.", n[0]
    ), n

    # a stuck auto task: one plain sentence, no goal dump
    def fn(model, tools, force, msgs):
        if force == "act":
            yield ToolCall("a", "act", {"action": "tap", "node_id": "1", "risk": "none", "say": ""})
        elif "ui_task" in tools and len(msgs) == 1:
            yield ToolCall("u", "ui_task", {"goal": "Book Uber Go on Uber. Steps: open_app com.ubercab; set pickup"})

    scripted(monkeypatch, fn)
    stuck = {"app": "com.ubercab", "nodes": [{"id": 0, "text": "a"}, {"id": 1, "text": "b"}, {"id": 2, "text": "c"}]}
    a = alerts(
        _go(
            brain(),
            "Book a ride",
            "गाड़ी बुक करो",
            "auto",
            ContextPack(),
            lambda c: ToolResult(c.id, True, stuck if c.name == "read_screen" else {}),
        )
    )
    assert a == ["Maga couldn't finish \"Book a ride\" on Amma's phone: the screen stopped responding. Nothing was paid or booked."], a
    for text in booked + n + a:
        assert not tech.search(text), text


class RideAsks:
    """A ride expert that only knows saved places: anything else comes back with drop None."""

    def __init__(self):
        self.calls = []

    async def ask(self, name, question, tenant=None, user=None, ctx=None):
        self.calls.append((question, ctx))
        known = "temple" in question.lower()
        return {
            "answer": "x",
            "spoken": "माँ, कहाँ जाना है?" if not known else "",
            "risk": "safe",
            "plan": {**TEMPLE} if known else {"drop": None, "steps": ["ask her where"]},
        }


def test_never_asks_where_twice(monkeypatch):
    import sys

    ex = RideAsks()
    monkeypatch.setitem(sys.modules, "experts", ex)
    scripted(monkeypatch, lambda *a: iter(()))
    b = brain()
    dev = lambda c: ToolResult(c.id, True, {"confirmed": True} if c.name == "confirm" else CHOOSE if c.name == "read_screen" else {})
    out = _go(b, "Book me a cab", "गाड़ी बुला दो", "auto", RIDE_ON, dev)
    assert out == ["माँ, कहाँ जाना है?"] and "s1" in b.pending
    # her answer is the destination; the expert still can't place it -> say back the guess and confirm, never 'where' again
    monkeypatch.setattr(B.LLMBrain, "_auto", lambda self, *a, **k: _empty())
    out = _go(b, "The express train Mandi", "एक्सप्रेस ट्रेन मंडी", "auto", RIDE_ON, dev)
    seq = [x.name if isinstance(x, ToolCall) else x for x in out]
    assert "माँ, कहाँ जाना है?" not in seq and seq[0] == "confirm" and "The express train Mandi" in out[0].args["question"], seq
    assert "open_ride" in seq and ex.calls[-1][1] == {"destination": "The express train Mandi"}
    assert "Destination: The express train Mandi" in ex.calls[-1][0]


async def _empty():
    return
    yield


def test_there_is_the_last_maps_place_and_home_screen_is_a_command(monkeypatch):
    import sys

    ex = RideAsks()
    monkeypatch.setitem(sys.modules, "experts", ex)
    scripted(monkeypatch, lambda *a: iter(()))
    monkeypatch.setattr(B.LLMBrain, "_auto", lambda self, *a, **k: _empty())
    b = brain()
    ok = lambda c: ToolResult(c.id, True, {"place": "ISKCON Temple"} if c.name == "open_maps" else {})
    _go(b, "Where is the nearest temple?", "सबसे पास मंदिर कहाँ है?", "auto", ContextPack(), ok)  # Maps opened a destination
    _go(b, "Book me a cab till there", "वहाँ तक गाड़ी बुला दो", "auto", RIDE_ON, ok)
    assert "ISKCON Temple" in ex.calls[-1][0] and ex.calls[-1][1] == {"destination": "ISKCON Temple"}
    out = _go(b, "Take me to the home screen", "होम स्क्रीन पर ले चलो", "auto", RIDE_ON, ok)
    assert [x.name for x in out if isinstance(x, ToolCall)] == ["ui_action"] and out[-1].args == {"action": "global", "name": "home"}
    out = _go(b, "Go back", "पीछे जाओ", "auto", RIDE_ON, ok)
    assert out[-1].args == {"action": "global", "name": "back"}


RATING_SHEET = {
    "app": "com.ubercab",
    "windows": [  # recorded shape: Uber's rating sheet over the home screen
        {
            "type": "app",
            "title": "Uber",
            "nodes": [{"id": 0, "text": "Where to?"}, {"id": 1, "text": "Ride"}, {"id": 2, "text": "Package"}],
        },
        {
            "type": "dialog",
            "title": "Rate your trip",
            "nodes": [
                {"id": 10, "text": "How was your trip with Ramesh?"},
                {"id": 11, "text": "★★★★★"},
                {"id": 12, "text": "Skip", "clickable": True},
            ],
        },
    ],
}
MAPS_PIP = {
    "app": "com.ubercab",
    "windows": [
        {
            "type": "app",
            "title": "Uber",
            "nodes": [{"id": 0, "text": "Where to?", "editable": True}, {"id": 1, "text": "Ride"}, {"id": 2, "text": "Account"}],
        },
        {"type": "pip", "title": "Maps", "pip": True, "nodes": [{"id": 20, "desc": "Google Maps navigation"}]},
    ],
}
CLEAR = {
    "app": "com.ubercab",
    "nodes": [{"id": 0, "text": "Where to?", "editable": True}, {"id": 1, "text": "Ride"}, {"id": 2, "text": "Account"}],
}


def _auto_with(monkeypatch, screens, act=None):
    def fn(model, tools, force, msgs):
        if force == "act":
            yield ToolCall("a", "act", act or {"action": "done", "risk": "none", "say": "हो गया।"})
        elif "ui_task" in tools and len(msgs) == 1:
            yield ToolCall("u", "ui_task", {"goal": "book a cab to the temple"})

    scripted(monkeypatch, fn)
    seen = iter(screens)
    b = brain()
    out = _go(
        b,
        "Book a cab using the screen",
        "स्क्रीन से गाड़ी बुक करो",
        "auto",
        ContextPack(),
        lambda c: ToolResult(c.id, True, next(seen) if c.name == "read_screen" else {}),
    )
    return out


def test_recovers_from_rating_sheet_and_pip(monkeypatch):
    out = _auto_with(monkeypatch, [RATING_SHEET, MAPS_PIP, CLEAR, CLEAR])
    acts = [x.args for x in out if isinstance(x, ToolCall) and x.name == "ui_action"]
    assert acts[:2] == [{"action": "tap", "node_id": 12}, {"action": "close_pip"}], acts  # Skip the sheet, then close the PiP
    assert out[-1] == "हो गया।"


def test_stuck_after_three_recoveries_says_where(monkeypatch):
    out = _auto_with(monkeypatch, [RATING_SHEET] * 6)
    acts = [x for x in out if isinstance(x, ToolCall) and x.name == "ui_action"]
    assert len(acts) == 3, acts
    assert "माँ, मैं यहाँ अटक गया हूँ: रेटिंग वाली स्क्रीन। मैंने कुछ बुक या पेमेंट नहीं किया है।" in out, out


def test_family_task_cancel_stops_at_next_step(monkeypatch):
    seen = iter([CHOOSE, TRIP, TRIP])
    b_ref = {}

    def dev(c):
        if c.name in ("open_app", "open_ride"):
            b_ref["b"].cancel("task-7")  # the son presses Stop while Uber opens
        return ToolResult(c.id, True, next(seen) if c.name == "read_screen" else {})

    import sys

    monkeypatch.setitem(sys.modules, "experts", FakeRide(TEMPLE, spoken=""))
    scripted(monkeypatch, lambda *a: iter(()))
    b = b_ref["b"] = brain()
    steps = []

    async def go():
        t = Turn("maga", "amma", "s1", "", "hi-IN", 0)
        out = []
        async for x in b.run_task(t, {"id": "task-7", "expert": "ride", "request": "book an auto to the temple"}, steps.append, None):
            out.append(x.strip() if isinstance(x, str) else x)
            if isinstance(x, ToolCall):
                b.tool_result("s1", dev(x))
        return out

    out = asyncio.run(go())
    assert "ui_action" not in names(out) and "माँ, रवि ने यह काम रोक दिया है। कोई बात नहीं।" in out
    assert "Stopped, as you asked" in steps


ERROR_DIALOG = {
    "app": "com.ubercab",
    "windows": [
        {
            "type": "app",
            "title": "Uber",
            "nodes": [{"id": 0, "text": "Where to?"}, {"id": 1, "text": "Ride"}, {"id": 2, "text": "Account"}],
        },
        {
            "type": "dialog",
            "title": "Uber",
            "nodes": [
                {"id": 30, "text": "Something went wrong"},
                {"id": 31, "text": "Please try again later"},
                {"id": 32, "text": "Try again", "clickable": True},
            ],
        },
    ],
}
HEADS_UP = {
    "app": "com.ubercab",
    "windows": [
        {
            "type": "app",
            "title": "Uber",
            "nodes": [
                {"id": 0, "text": "Where to?", "editable": True, "bounds": [40, 120, 1040, 240]},
                {"id": 1, "text": "Ride"},
                {"id": 2, "text": "Account"},
            ],
        },
        {
            "type": "system",
            "title": "Heads-up notification",
            "app": "com.android.systemui",
            "nodes": [{"id": 40, "text": "Priya: Dadi call me", "bounds": [0, 60, 1080, 260]}],
        },
    ],
}


def test_recovers_from_error_dialog_and_heads_up(monkeypatch, tmp_path):
    monkeypatch.setenv("MAGA_AUTO_RUNS", str(tmp_path))
    out = _auto_with(monkeypatch, [ERROR_DIALOG, HEADS_UP, CLEAR, CLEAR])
    acts = [x.args for x in out if isinstance(x, ToolCall) and x.name == "ui_action"]
    assert acts[:2] == [{"action": "tap", "node_id": 32}, {"action": "dismiss_notifications"}], acts
    runs = list(tmp_path.glob("*.jsonl"))
    trace = [__import__("json").loads(l) for r in runs for l in r.read_text().splitlines()]
    assert any(r.get("blocker") == "error" for r in trace), trace
    assert any(r.get("windows") for r in trace) and any(r.get("texts") and "action" in r for r in trace), trace


def test_error_escalates_to_relaunch(monkeypatch, tmp_path):
    monkeypatch.setenv("MAGA_AUTO_RUNS", str(tmp_path))
    no_retry = {
        **ERROR_DIALOG,
        "windows": [ERROR_DIALOG["windows"][0], {**ERROR_DIALOG["windows"][1], "nodes": ERROR_DIALOG["windows"][1]["nodes"][:2]}],
    }
    out = _auto_with(monkeypatch, [no_retry, no_retry, no_retry, CLEAR, CLEAR])
    calls = [(x.name, x.args) for x in out if isinstance(x, ToolCall) and x.name in ("ui_action", "open_app")]
    assert calls[:3] == [
        ("ui_action", {"action": "global", "name": "back"}),
        ("ui_action", {"action": "global", "name": "back"}),
        ("open_app", {"package": "com.ubercab", "fresh": True}),
    ], calls


def test_auto_never_ends_silently(monkeypatch, tmp_path):
    monkeypatch.setenv("MAGA_AUTO_RUNS", str(tmp_path))
    out = _auto_with(monkeypatch, [CLEAR, CLEAR], act={"risk": "none"})  # the step model returns no action
    assert out[-1] == "माँ, उबर में दिक्कत आ रही है, मैंने कुछ बुक नहीं किया।", out


STATUS_BAR = {
    "type": "system",
    "title": "",
    "app": "com.android.systemui",
    "nodes": [
        {"id": 90, "text": "3:09", "bounds": [40, 0, 160, 80]},
        {"id": 91, "desc": "Battery 80 percent", "bounds": [900, 0, 1040, 80]},
    ],
}
NAV_BAR = {
    "type": "system",
    "title": "",
    "app": "com.android.systemui",
    "nodes": [{"id": 92, "desc": "Back", "bounds": [100, 2280, 300, 2400]}, {"id": 93, "desc": "Home", "bounds": [440, 2280, 640, 2400]}],
}
PIXEL_UBER = {
    "app": "com.ubercab",
    "h": 2400,
    "windows": [
        STATUS_BAR,
        NAV_BAR,
        {
            "type": "application",
            "title": "Uber",
            "app": "com.ubercab",
            "nodes": [
                {"id": 0, "text": "Where to?", "editable": True, "bounds": [40, 300, 1040, 420]},
                {"id": 1, "text": "Ride"},
                {"id": 2, "text": "Account"},
            ],
        },
    ],
}
PIXEL_HEADSUP = {
    **PIXEL_UBER,
    "windows": [
        STATUS_BAR,
        NAV_BAR,
        PIXEL_UBER["windows"][2],
        {
            "type": "system",
            "title": "",
            "app": "com.android.systemui",  # untitled, like the Pixel's heads-up
            "nodes": [{"id": 94, "text": "Priya: Dadi call me", "bounds": [20, 170, 1060, 380]}],
        },
    ],
}


def test_status_and_nav_bars_are_not_heads_up(monkeypatch):
    from brain import screen as scr_

    assert not scr_.headsup(PIXEL_UBER) and scr_.blocker(scr_.flat(PIXEL_UBER)) is None  # the 03:09 Pixel loop, never again
    assert scr_.headsup(PIXEL_HEADSUP)
    out = _auto_with(monkeypatch, [PIXEL_UBER, PIXEL_UBER])
    assert not [x for x in out if isinstance(x, ToolCall) and x.name == "ui_action"] and out[-1] == "हो गया।"


def test_trace_has_texts_and_labels(monkeypatch, tmp_path):
    monkeypatch.setenv("MAGA_AUTO_RUNS", str(tmp_path))
    _auto_with(monkeypatch, [ERROR_DIALOG, CLEAR, CLEAR])
    trace = [__import__("json").loads(l) for r in tmp_path.glob("*.jsonl") for l in r.read_text().splitlines()]
    rec = next(r for r in trace if r.get("blocker") == "error")
    assert "Something went wrong" in rec["texts"] and [32, "Try again"] in rec["clickable"] and rec["windows"]
    step = next(r for r in trace if "action" in r and r.get("texts"))
    assert "Where to?" in step["texts"]


def test_pixel_privacy_chip_is_not_heads_up():
    from brain import screen as scr_

    chip = {
        "type": "system",
        "title": "",
        "app": "com.android.systemui",
        "nodes": [{"id": 95, "text": "microphone and location in use.", "bounds": [1010, 0, 1080, 152]}],
    }
    pixel = {**PIXEL_UBER, "h": 2424, "w": 1080, "windows": [STATUS_BAR, chip, NAV_BAR, PIXEL_UBER["windows"][2]]}
    assert not scr_.headsup(pixel) and scr_.blocker(scr_.flat(pixel)) is None  # every Pixel ride got stuck on this chip
    card = {
        "type": "system",
        "title": "",
        "app": "com.android.systemui",
        "nodes": [{"id": 96, "text": "Priya: Dadi call me", "bounds": [24, 170, 1056, 380]}],
    }
    assert scr_.headsup({**pixel, "windows": pixel["windows"] + [card]})


def test_listening_after_a_where_question_and_family_ride_order(monkeypatch):
    import sys

    class Where:
        async def ask(self, name, question, tenant=None, user=None):
            return {
                "answer": "x",
                "risk": "caution",
                "spoken": "आपको कहाँ जाना है? जगह का नाम बता दीजिए, फिर मैं गाड़ी देखता हूँ।",
                "plan": {"drop": None},
            }

    monkeypatch.setitem(sys.modules, "experts", Where())
    scripted(monkeypatch, lambda *a: iter(()))
    b = brain()
    _go(b, "Call an auto", "ऑटो बुला दो", "auto", RIDE_ON, lambda c: ToolResult(c.id, True))
    assert b.expects_reply("s1") is True  # the question isn't the last sentence, but a slot is pending
    # family ride at night: the son's intro first, then the expert's line; no night line, no 'Amma asked for' alert
    seen = iter([CHOOSE, TRIP, TRIP])
    night_plan = FakeRide({**TEMPLE, "night": True}, risk="caution", spoken="माँ, मंदिर के लिए उबर कैब देख रहा हूँ।")
    out, steps, asked = _task_run(
        monkeypatch,
        {"expert": "ride", "request": "book Amma a cab"},
        lambda c: ToolResult(c.id, True, next(seen) if c.name == "read_screen" else {}),
        True,
        night_plan,
    )
    seq = [x.name if isinstance(x, ToolCall) else x for x in out]
    assert seq[0].startswith("माँ, रवि ने आपके लिए") and seq[1] == "माँ, मंदिर के लिए उबर कैब देख रहा हूँ।", seq
    assert not any("रात हो गई" in x for x in seq if isinstance(x, str))
    assert not any(isinstance(x, ToolCall) and x.name == "alert_family" and "asked for" in x.args["summary"] for x in out)


def test_dose_question_answers_from_the_log(monkeypatch):
    import sys

    class Health:
        def __init__(self):
            self.kw = None

        async def ask(self, name, question, tenant=None, user=None, lang=None):
            self.kw = (name, question, lang)
            return {"answer": "Today so far: Metformin 500 mg: missed.", "spoken": "आज अब तक: Metformin 500 mg: छूट गई।", "risk": "safe"}

    h = Health()
    monkeypatch.setitem(sys.modules, "experts", h)

    def fn(model, tools, force, msgs):
        raise AssertionError("a dose-log question never reaches the free-form model")
        yield

    scripted(monkeypatch, fn)
    out = _go(brain(), "Did I take today's medicine?", "मैंने आज की दवाई ली?", "auto", ContextPack(), lambda c: ToolResult(c.id, True))
    assert out == ["आज अब तक: मेटफॉर्मिन 500 मिलीग्राम: छूट गई।"] and h.kw[0] == "health" and h.kw[2] == "hi-IN"
    assert B.wants_dose_log(Turn("maga", "amma", "s", "When is my next medicine?", "hi-IN", 0, "अगली दवाई कब है?"))
    assert not B.wants_dose_log(Turn("maga", "amma", "s", "I took two BP tablets by mistake, what should I do?", "hi-IN", 0))


def test_health_question_goes_in_english_and_is_rewritten(monkeypatch):
    import sys

    class Health:
        async def ask(self, name, question, tenant=None, user=None, lang=None):
            self.kw = (question, lang)
            return {
                "answer": "Yes, Dolo 650 (paracetamol) is generally fine with BP tablets; follow Dr. Sharma's advice.",
                "spoken": "Yes, Dolo 650 is generally fine with your BP tablet.",
                "risk": "safe",
            }

    h = Health()
    monkeypatch.setitem(sys.modules, "experts", h)

    def fn(model, tools, force, msgs):
        assert not tools and "Expert answer: Yes, Dolo 650" in msgs[-1]["content"][0]["text"]
        yield "माँ, डोलो 650 आमतौर पर BP की गोली के साथ ले सकती हैं।"

    scripted(monkeypatch, fn)
    out = _go(
        brain(),
        "Can I take Dolo 650 with my BP tablet?",
        "डोलो 650 बीपी की गोली के साथ ले सकती हूँ?",
        "auto",
        ContextPack(),
        lambda c: ToolResult(c.id, True),
    )
    assert h.kw == ("Can I take Dolo 650 with my BP tablet?", "en") and out[-1].startswith("माँ, डोलो 650")


def test_maps_uses_her_saved_place(monkeypatch):
    scripted(monkeypatch, lambda *a: iter(()))
    places = ContextPack([ContextItem("Temple: Sri Venkateswara Temple, Malleswaram; aliases मंदिर, mandir", "place", "pl1", 1.0)])
    out = _go(brain(), "Show me the way to the temple", "मंदिर का रास्ता दिखाओ", "auto", places, lambda c: ToolResult(c.id, True))
    maps = [x for x in out if isinstance(x, ToolCall) and x.name == "open_maps"][0]
    assert maps.args == {"query": "Sri Venkateswara Temple, Malleswaram", "mode": "navigate"}, maps.args


def test_fare_from_the_screen_and_task_result(monkeypatch):
    no_fare = FakeRide({**TEMPLE, "est_fare": ""}, spoken="")
    book = {
        "app": "com.ubercab",
        "nodes": [
            {"id": 0, "text": "Uber Auto, 3 min away, Fare ₹142"},
            {"id": 1, "text": "Uber Go, Fare ₹180"},
            {"id": 2, "text": "Book Uber Auto", "clickable": True},
        ],
    }
    seen = iter([book, TRIP, TRIP])
    dev = lambda c: ToolResult(c.id, True, next(seen) if c.name == "read_screen" else {"confirmed": True} if c.name == "confirm" else {})
    out = _ride_run(monkeypatch, no_fare, dev)
    q = next(x for x in out if isinstance(x, ToolCall) and x.name == "confirm").args["question"]
    assert "₹142" in q, q  # the fare Uber shows, not the expert's (empty) estimate
    # a family task that gets stuck reports failed, not done
    stuck = [RATING_SHEET] * 6
    seen2 = iter(stuck)
    task = {"expert": "ride", "request": "book Amma an auto"}
    out, steps, asked = _task_run(
        monkeypatch,
        task,
        lambda c: ToolResult(c.id, True, next(seen2) if c.name == "read_screen" else {}),
        True,
        FakeRide(TEMPLE, spoken=""),
    )
    assert task["result"]["state"] == "failed" and "Nothing was booked" in task["result"]["reason"], task["result"]
    assert steps[-1] == task["result"]["reason"]
    seen3 = iter([CHOOSE, TRIP, TRIP])
    task = {"expert": "ride", "request": "book Amma an auto"}
    _task_run(monkeypatch, task, lambda c: ToolResult(c.id, True, next(seen3) if c.name == "read_screen" else {}), True, FakeRide(TEMPLE))
    # a booked ride: state 'booked' and the trip for the dashboard card (the OTP big), read off Uber's screen
    assert task["result"] == {
        "ok": True,
        "state": "booked",
        "reason": "Booked Uber Auto to Temple, car KA 01 AB 1234, OTP 4271.",
        "trip": {
            "vehicle": "Uber Auto",
            "place": "Temple",
            "fare": "₹80",
            "driver": "Ramesh Kumar",
            "plate": "KA 01 AB 1234",
            "otp": "4271",
            "eta": "4 min",
        },
    }, task["result"]
    assert B.trip_otp("Your PIN | 4 | 2 | 7 | 1") == "4271" and B.trip_otp("KA 01 AB 1234 | Arriving") == ""
    assert B.spoken_digits("4271", True) == "चार… दो… सात… एक"


DOSES = ContextPack(
    [
        ContextItem("Today (amma): Amlodipine 5 mg - taken at 08:12 AM (due 08:00).", "dose_status", "d1", 1.0),
        ContextItem("Today (amma): Metformin 500 mg - not taken yet, due 21:00.", "dose_status", "d2", 1.0),
    ]
)


def test_dose_statement_without_question_mark_reads_the_log(monkeypatch):
    def fn(model, tools, force, msgs):
        raise AssertionError("dose statements never reach the free-form model")
        yield

    scripted(monkeypatch, fn)
    # morning dose logged: say so (no new log entry)
    out = _go(brain(), "I took this morning's medicine.", "मैंने सुबह वाली दवाई ली।", "auto", DOSES, lambda c: ToolResult(c.id, True))
    assert out == ["हाँ माँ, आपने आज सुबह आठ बजकर दस मिनट पर एम्लोडिपिन 5 मिलीग्राम ले ली थी।"], out
    assert [B.hindi_time(t) for t in ("09:00 PM", "01:58 PM", "07:30 PM", "11:58 PM")] == [
        "रात नौ बजे",
        "दोपहर दो बजे",
        "शाम सात बजकर तीस मिनट पर",
        "रात बारह बजे",
    ]
    # night dose not logged: ask, and log only on her yes
    out = _go(
        brain(),
        "I already took the night one.",
        "रात की दवाई ली।",
        "auto",
        DOSES,
        lambda c: ToolResult(c.id, True, {"confirmed": True} if c.name == "confirm" else {}),
    )
    assert (
        names(out) == ["confirm", "say", "remember"]
        and "मेटफॉर्मिन" in out[0].args["question"]
        and out[2].args.get("medication") == "Metformin 500 mg"
    ), out
    out = _go(brain(), "I already took it.", "मैंने दवाई ली।", "auto", DOSES, lambda c: ToolResult(c.id, True, {"confirmed": False}))
    assert "remember" not in names(out)


def test_guardian_comes_from_the_household(monkeypatch):
    monkeypatch.delenv("MAGA_GUARDIAN")
    monkeypatch.delenv("MAGA_GUARDIAN_HI")
    p = B.persona("maga")
    assert B.guardian(p) == "son" and B.guardian(p, True) == "बेटे"  # no family name known: generic, never 'Ravi'
    fam = ContextPack([ContextItem("Karthik is her son, phone +91 99999 00001, aliases: कार्तिक", "person", "p1", 1.0)])
    assert B.household_guardian(fam) == ("Karthik", "कार्तिक")

    def fn(model, tools, force, msgs):
        if len(msgs) == 1:
            yield "माँ, आराम से बैठिए।"

    scripted(monkeypatch, fn)
    b = brain()

    async def go():
        t = Turn("maga", "amma", "s1", "I fainted", "hi-IN", 0, "मैं बेहोश हो गई थी")
        out = []
        async for x in b.respond(t, fam, "auto", Verdict("emergency", "fainted")):
            out.append(x)
            if isinstance(x, ToolCall):
                b.tool_result("s1", ToolResult(x.id, True, {"confirmed": True}))
        return out

    out = asyncio.run(go())
    assert out[-1].name == "call_contact" and out[-1].args == {"name": "Karthik"}, out
    assert any(isinstance(x, ToolCall) and x.name == "confirm" and "कार्तिक" in x.args["question"] for x in out)


def test_old_emergency_is_over(monkeypatch):
    seen = {}

    def fn(model, tools, force, msgs):
        seen["text"] = msgs[-1]["content"][0]["text"]
        yield "माँ, मेटफॉर्मिन रात को खाने के बाद लेनी है।"

    scripted(monkeypatch, fn)
    old = ContextPack([ContextItem("Amma fainted at 3:10 AM; Maga alerted the family", "episode", "e1", 1.0)])
    _go(brain(), "Tell me about my medicines", "मेरी दवाइयों के बारे में बताओ", "auto", old, lambda c: ToolResult(c.id, True))
    assert "Any emergency in the notes above is over" in seen["text"]


def test_prompt_names_and_address_words(monkeypatch):
    import re

    p = B.persona("maga")
    assert not re.search(r"Ravi|रवि", p["system"] + p["lang"]["hi-IN"])  # no example family names in what the model reads
    seen = {}

    async def stream(model, system, messages, tools, force=None, max_tokens=500):
        seen["system"] = system
        yield "मम्मा, दवाई अभी लीजिए। अम्मा, पानी भी पी लीजिए।"

    monkeypatch.setattr(B.llm, "stream", stream)
    monkeypatch.setattr(B, "mark", lambda *a, **k: None)
    monkeypatch.delenv("MAGA_GUARDIAN")
    monkeypatch.delenv("MAGA_GUARDIAN_HI")
    fam = ContextPack([ContextItem("Karthik is her son, aliases कार्तिक", "person", "p1", 1.0)])
    b = brain()

    async def go():
        t = Turn("maga", "amma", "s1", "hi", "hi-IN", 0, "नमस्ते")
        return [x async for x in b.respond(t, fam, "auto", Verdict("safe"))]

    out = asyncio.run(go())
    assert "".join(out).strip() == "माँ, दवाई अभी लीजिए। माँ, पानी भी पी लीजिए।"  # her address, whatever the model called her
    assert "shall I call Karthik?" in seen["system"] and "Ravi" not in seen["system"]
    assert (
        B.fixed_lines(lang="en-IN")["dose_not_logged"].format(med="it")
        == "Amma, it isn't noted yet. Did you just take it? Shall I note it?"
    )


CHOOSE_AUTO = {
    "app": "com.ubercab",
    "nodes": [
        {"id": 0, "text": "Clear location text", "clickable": True},
        {"id": 1, "text": "selected,Auto,Fare ₹94.78"},
        {"id": 2, "text": "Choose Auto", "clickable": True, "bounds": [40, 2200, 1040, 2340]},
    ],
}


def test_choose_auto_asks_with_the_screen_fare_and_son_gets_english(monkeypatch):
    def fn(model, tools, force, msgs):
        if force == "act":
            screen = msgs[-1]["content"][0]["text"].split("Screen:")[1]
            yield ToolCall(
                "a",
                "act",
                {"action": "tap", "node_id": "2", "risk": "none", "say": ""}
                if "Choose Auto" in screen
                else {"action": "done", "risk": "none", "say": ""},
            )

    no_fare = FakeRide(
        {**TEMPLE, "est_fare": "", "drop": "Sri Venkateswara Temple, Malleswaram (Temple)", "vehicle_label": "Uber Auto"}, spoken=""
    )
    import sys

    monkeypatch.setitem(sys.modules, "experts", no_fare)
    scripted(monkeypatch, fn)
    seen = iter([CHOOSE_AUTO, TRIP, TRIP])
    out = _go(
        brain(),
        "Call an auto to the temple",
        "मंदिर के लिए ऑटो बुला दो",
        "auto",
        RIDE_ON,
        lambda c: ToolResult(c.id, True, next(seen) if c.name == "read_screen" else {"confirmed": True} if c.name == "confirm" else {}),
    )
    seq = [x if isinstance(x, str) else x.name for x in out]
    assert seq[0] == "माँ, मंदिर के लिए उबर ऑटो देख रहा हूँ।"  # no 'लगभग  लगेंगे' when the plan has no fare
    q = next(x for x in out if isinstance(x, ToolCall) and x.name == "confirm").args["question"]
    assert q == "माँ, मंदिर के लिए उबर ऑटो लगभग ₹95, बुक कर दूँ?", q  # at 'Choose Auto', with Uber's own fare, rounded
    tap = next(x for x in out if isinstance(x, ToolCall) and x.name == "ui_action")
    assert tap.args["target"] == {"label": "Choose Auto", "bounds": [40, 2200, 1040, 2340]}
    # the family version: the son is asked in English
    scripted(monkeypatch, fn)
    seen = iter([CHOOSE_AUTO, TRIP, TRIP])
    out, steps, asked = _task_run(
        monkeypatch,
        {"expert": "ride", "request": "book Amma an auto"},
        lambda c: ToolResult(c.id, True, next(seen) if c.name == "read_screen" else {}),
        True,
        no_fare,
    )
    assert asked[0][0] == "Book Uber Auto to Sri Venkateswara Temple, Malleswaram, about ₹95?", asked[0][0]


def test_failed_taps_retry_instead_of_stalling(monkeypatch):
    def fn(model, tools, force, msgs):
        if force == "act":
            text = msgs[-1]["content"][0]["text"]
            yield ToolCall(
                "a",
                "act",
                {"action": "done", "risk": "none", "say": "हो गया।"}
                if text.count("failed") >= 2
                else {"action": "tap", "node_id": "1", "risk": "none", "say": ""},
            )
        elif "ui_task" in tools and len(msgs) == 1:
            yield ToolCall("u", "ui_task", {"goal": "open the ride tab"})

    scripted(monkeypatch, fn)
    calls = []

    def dev(c):
        calls.append(c.name)
        if c.name == "read_screen":
            return ToolResult(c.id, True, CLEAR)
        return ToolResult(c.id, False, {"error": "node gone"}) if c.name == "ui_action" else ToolResult(c.id, True)

    out = _go(brain(), "Open the ride tab", "राइड वाला खोलो", "auto", ContextPack(), dev)
    assert calls.count("ui_action") == 2 and out[-1] == "हो गया।", (calls, out)  # same screen after failed taps is not a stall


def test_dose_check_two_doses_yesterday_and_missed(monkeypatch):
    def fn(model, tools, force, msgs):
        raise AssertionError("no free-form model for dose statements")
        yield

    scripted(monkeypatch, fn)
    log_ = ContextPack(
        [
            ContextItem("Today (amma): Amlodipine 5 mg - taken at 08:12 AM (due 08:00).", "dose_status", "d1", 1.0),
            ContextItem("Today (amma): Metformin 500 mg - missed at 09:40 PM (due 21:00).", "dose_status", "d2", 1.0),
            ContextItem("Yesterday (amma): Metformin 500 mg - taken at 09:05 PM (due 21:00).", "dose_status", "d3", 1.0),
        ]
    )
    ok = lambda c: ToolResult(c.id, True, {"confirmed": False} if c.name == "confirm" else {})
    # 'सुबह और रात की दवाई ली': morning is logged, night is open -> say one, ask about the other
    out = _go(brain(), "I took the morning and night medicine.", "सुबह और रात की दवाई ली।", "auto", log_, ok)
    q = next(x for x in out if isinstance(x, ToolCall) and x.name == "confirm").args["question"]
    assert "एम्लोडिपिन" in q and "सुबह आठ बजकर दस मिनट पर" in q and "मेटफॉर्मिन" in q, q
    # 'कल रात वाली ली थी' reads yesterday's log
    out = _go(brain(), "I took last night's one.", "कल रात वाली ली थी।", "auto", log_, ok)
    assert out == ["हाँ माँ, आपने कल रात नौ बजकर पाँच मिनट पर मेटफॉर्मिन 500 मिलीग्राम ले ली थी।"], out
    # a missed dose is said as missed, not as 'not noted'
    out = _go(brain(), "I took the night medicine.", "रात की दवाई ली।", "auto", log_, ok)
    q = next(x for x in out if isinstance(x, ToolCall) and x.name == "confirm").args["question"]
    assert q == "माँ, मेटफॉर्मिन 500 मिलीग्राम छूटी हुई लिखी है; अभी ली? लिख दूँ?", q


def test_expert_rewrite_speaks_as_maga_and_mode_from_settings(monkeypatch):
    import sys

    class Health:
        async def ask(self, name, question, tenant=None, user=None, lang=None):
            return {"answer": "Do not take two tablets; take your usual one dose as prescribed.", "risk": "safe"}

    monkeypatch.setitem(sys.modules, "experts", Health())
    seen = {}

    def fn(model, tools, force, msgs):
        seen["system"] = msgs and seen.setdefault("system", "")
        yield "माँ, दो गोली नहीं लेनी है। मैं आपको बता सकता हूँ कि एक ही गोली लेनी है।"

    async def stream(model, system, messages, tools, force=None, max_tokens=500):
        seen["sys"] = system
        for ev in fn(model, [], None, messages):
            yield ev

    monkeypatch.setattr(B.llm, "stream", stream)
    monkeypatch.setattr(B, "mark", lambda *a, **k: None)
    b = brain()

    async def go():
        t = Turn("maga", "amma", "s1", "Can I take two tablets?", "hi-IN", 0, "क्या मैं दो गोली ले लूँ?", speaker="daughter")
        return [x async for x in b.respond(t, ContextPack(), "auto", Verdict("safe"))]

    out = "".join(x for x in asyncio.run(go()) if isinstance(x, str))
    assert "YOU SPEAK AS their daughter" in seen["sys"] and "first person" in seen["sys"] and "आप लेती हैं" in seen["sys"]
    assert "बता सकती हूँ" in out and "सकता" not in out  # the daughter's own forms, even from the rewrite
    assert (
        B.mode_from_settings(ContextPack([ContextItem("Family settings: mode: auto; spend limit 500", "settings", "settings", 1.0)]))
        == "auto"
    )


def test_media_control_words_never_search(monkeypatch):
    def fn(model, tools, force, msgs):
        raise AssertionError("control words never reach the model or a YouTube search")
        yield

    scripted(monkeypatch, fn)
    playing = ContextPack([ContextItem("media: YouTube 'Hanuman Chalisa' playing", "situation", "situation", 1.0)])
    cases = [
        ("Close the video", "वीडियो बंद करो", "close"),
        ("Close it", "band karo", "close"),
        ("Remove this", "इसे हटाओ", "close"),
        ("Exit YouTube", "", "close"),
        ("Pause", "रोको", "pause"),
        ("Next one", "अगला लगाओ", "next"),
        ("Previous", "पिछला वाला", "previous"),
        ("Turn up the volume", "आवाज़ बढ़ाओ", "volume_up"),
        ("Make it louder", "tez karo", "volume_up"),
        ("Turn the volume down", "आवाज़ कम करो", "volume_down"),
        ("Softer", "धीरे करो", "volume_down"),
    ]
    for en, hi, want in cases:
        out = _go(brain(), en, hi, "auto", playing, lambda c: ToolResult(c.id, True))
        mc = [x for x in out if isinstance(x, ToolCall)]
        assert [c.name for c in mc] == ["media_control"] and mc[0].args == {"action": want}, (en, hi, out)
    assert not B.wants_youtube(Turn("maga", "amma", "s", "Close the video", "hi-IN", 0, "वीडियो बंद करो"))
    assert B.media_command(Turn("maga", "amma", "s", "Turn off the WiFi", "hi-IN", 0, "वाईफाई बंद करो"), playing) is None


def test_not_this_one_plays_a_new_pick(monkeypatch):
    import sys

    class YT:
        async def ask(self, name, q, tenant=None, user=None, ctx=None):
            self.q, self.ctx = q, ctx
            return {
                "video_id": "AETFvQonfV8",
                "title": "Hanuman Chalisa",
                "candidates": [{"video_id": "NEWPICK0001", "title": "Hanuman Chalisa (Hariharan)"}],
            }

    yt = YT()
    monkeypatch.setitem(sys.modules, "experts", yt)
    scripted(monkeypatch, lambda *a: iter(()))
    b = brain()
    played = lambda c: ToolResult(
        c.id, True, {"video_id": c.args.get("video_id"), "title": c.args.get("title")} if c.name == "play_youtube" else {}
    )
    on = ContextPack([ContextItem("enabled experts: youtube", "settings", "settings", 1.0)])
    _go(b, "Play Hanuman Chalisa", "हनुमान चालीसा लगाओ", "auto", on, played)
    out = _go(b, "Not this one", "ये नहीं, कोई और लगाओ", "auto", on, played)
    assert out[0] == "कोई और लगाता हूँ, माँ।" and out[-1].args["video_id"] == "NEWPICK0001", out
    assert yt.ctx == {"exclude": ["AETFvQonfV8"]} and "Hanuman" in yt.q
    out = _go(b, "Something else", "koi aur lagao", "auto", on, played)  # both seen: never replay either
    assert yt.ctx == {"exclude": ["AETFvQonfV8", "NEWPICK0001"]} and out[-1].args.get("video_id") not in ("AETFvQonfV8", "NEWPICK0001")


PROMO = {
    "app": "com.ubercab",
    "nodes": [
        {"id": 0, "text": "Where to?"},
        {"id": 1, "text": "Ride"},
        {"id": 2, "text": "Account"},
        {"id": 50, "text": "Limited-time offer: 50% off your next 3 rides"},
        {"id": 51, "text": "Not now", "clickable": True},
    ],
}
UPDATE = {
    "app": "com.ubercab",
    "nodes": [
        {"id": 0, "text": "Where to?"},
        {"id": 1, "text": "Ride"},
        {"id": 2, "text": "Account"},
        {"id": 60, "text": "Update available"},
        {"id": 61, "text": "Later", "clickable": True},
    ],
}


def test_every_popup_is_cleared_and_the_ride_carries_on(monkeypatch):
    for popup, button in ((PROMO, 51), (UPDATE, 61), (RATING_SHEET, 12)):
        out = _auto_with(monkeypatch, [popup, CLEAR, CLEAR])
        acts = [x.args for x in out if isinstance(x, ToolCall) and x.name == "ui_action"]
        assert acts and acts[0]["action"] == "tap" and acts[0]["node_id"] == button and out[-1] == "हो गया।", (popup, out)
    out = _auto_with(monkeypatch, [MAPS_PIP, CLEAR, CLEAR])
    assert {"action": "close_pip"} in [x.args for x in out if isinstance(x, ToolCall)]
    out = _auto_with(monkeypatch, [HEADS_UP, CLEAR, CLEAR])
    assert {"action": "dismiss_notifications"} in [x.args for x in out if isinstance(x, ToolCall)]


def test_typing_path_goal(monkeypatch):
    goals = []

    def fn(model, tools, force, msgs):
        if force == "act":
            goals.append(msgs[-1]["content"][0]["text"])
            yield ToolCall("a", "act", {"action": "done", "risk": "none", "say": ""})

    import sys

    monkeypatch.setitem(sys.modules, "experts", FakeRide({**TEMPLE, "drop": "Sri Venkateswara Temple, Malleswaram (Temple)"}, spoken=""))
    scripted(monkeypatch, fn)
    _go(
        brain(),
        "Call an auto to the temple",
        "मंदिर के लिए ऑटो बुला दो",
        "auto",
        RIDE_ON,
        lambda c: ToolResult(c.id, c.name != "open_ride", CLEAR if c.name == "read_screen" else {}),
    )  # nothing resolved: typing
    g = goals[0]
    assert (
        "Tap 'Where to?'" in g
        and "Type exactly 'Sri Venkateswara Temple, Malleswaram'" in g
        and "best matches" in g
        and "(Temple)'" not in g
    )


def test_she_changes_her_mind(monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "experts", FakeRide(TEMPLE, spoken=""))
    goals = []

    def fn(model, tools, force, msgs):
        if force == "act":
            text = msgs[-1]["content"][0]["text"]
            goals.append(text)
            screen = text.split("Screen:")[1]
            yield ToolCall(
                "a",
                "act",
                {"action": "tap", "node_id": "2", "risk": "none", "say": ""}
                if "Choose" in screen or "Book" in screen
                else {"action": "done", "risk": "none", "say": ""},
            )

    scripted(monkeypatch, fn)
    b = brain()
    answers = iter([False])
    dev = lambda c: ToolResult(
        c.id, True, CHOOSE_AUTO if c.name == "read_screen" else {"confirmed": next(answers, True)} if c.name == "confirm" else {}
    )
    out = _go(b, "Call an auto to the temple", "मंदिर के लिए ऑटो बुला दो", "auto", RIDE_ON, dev)
    assert out[-1] == "ठीक है माँ, बुक नहीं किया।" and "ui_action" not in names(out)  # 'नहीं' at Book: stops on that screen
    # 'ऑटो नहीं, कैब': switch the vehicle and ask again (Uber is already open: no reopen)
    out = _go(b, "Not an auto, a cab", "ऑटो नहीं, कैब", "auto", RIDE_ON, dev)
    assert out[0] == "ठीक है माँ, उबर गो देखता हूँ।" and "open_app" not in names(out) and "confirm" in names(out), out
    q_ = next(x for x in out if isinstance(x, ToolCall) and x.name == "confirm").args["question"]
    assert q_.startswith("माँ, कैब नहीं मिल रहा") and "लगभग ₹95" in q_, q_  # Uber only has Auto here: the close one, confirmed
    # 'कितना लगेगा?': the fare from the screen, and her yes books without a second question
    state = {"booked": False}

    def dev2(c):
        if c.name == "ui_action":
            state["booked"] = True
        if c.name == "read_screen":
            return ToolResult(c.id, True, TRIP if state["booked"] else CHOOSE_AUTO)
        return ToolResult(c.id, True, {"confirmed": True} if c.name == "confirm" else {})

    out = _go(b, "How much will it cost?", "कितना लगेगा?", "auto", RIDE_ON, dev2)
    seq = names(out)
    # she switched to a cab but this screen only has an Auto: no Go fare to quote (never the Auto's), and the Auto is asked about by name
    qs = [x.args["question"] for x in out if isinstance(x, ToolCall) and x.name == "confirm"]
    assert qs == ["माँ, किराया अभी स्क्रीन पर नहीं दिख रहा। फिर भी बुक कर दूँ?", "माँ, कैब नहीं मिल रहा, उबर ऑटो लगभग ₹95, बुक कर दूँ?"], qs
    assert "ui_action" in seq  # booked after her yes to the Auto by name


def test_stop_mid_way(monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "experts", FakeRide(TEMPLE, spoken=""))

    def fn(model, tools, force, msgs):
        if force == "act":
            yield ToolCall("a", "act", {"action": "tap", "node_id": "1", "risk": "none", "say": ""})

    scripted(monkeypatch, fn)
    b = brain()

    async def ride_then_cut():
        t = Turn("maga", "amma", "s1", "Call an auto to the temple", "hi-IN", 0, "मंदिर के लिए ऑटो बुला दो")
        gen = b.respond(t, RIDE_ON, "auto", Verdict("safe"))
        async for x in gen:
            if isinstance(x, ToolCall):
                b.tool_result("s1", ToolResult(x.id, True, CLEAR if x.name == "read_screen" else {}))
                if x.name == "ui_action":
                    await gen.aclose()  # she said 'रुको': the backend cancels the turn mid-task
                    break

    asyncio.run(ride_then_cut())
    out = _go(b, "Stop", "रुको", "auto", RIDE_ON, lambda c: ToolResult(c.id, True))
    assert out == ["ठीक है माँ, रोक दिया। कुछ बुक नहीं हुआ।"], out


SUGGEST = {
    "app": "com.ubercab",
    "nodes": [
        {"id": 48, "text": "Sri Venkateswara Temple, Malleswaram", "editable": True, "clickable": True},
        {"id": 51, "text": "Sri Venkateswara Swamy Temple TTD, 16th Cross Road, Vyalikaval", "clickable": True},
        {"id": 52, "text": "Sri Venkateswara Temple, 8th Cross, Malleswaram, Bengaluru", "clickable": True},
        {"id": 16, "text": "Search in a different city", "clickable": True},
    ],
}


def test_uber_search_screen_rules(monkeypatch):
    picks = iter(
        [
            {"action": "tap", "node_id": "16", "risk": "none", "say": ""},  # 'Search in a different city': refused
            {"action": "back", "risk": "none", "say": ""},  # back with text + suggestions: refused
            {"action": "tap", "node_id": "51", "risk": "none", "say": ""},  # the wrong temple: overridden to 52
            {"action": "done", "risk": "none", "say": "हो गया।"},
        ]
    )

    def fn(model, tools, force, msgs):
        if force == "act":
            yield ToolCall("a", "act", next(picks))

    import sys

    monkeypatch.setitem(sys.modules, "experts", FakeRide({**TEMPLE, "drop": "Sri Venkateswara Temple, Malleswaram"}, spoken=""))
    scripted(monkeypatch, fn)
    screens = iter([SUGGEST, SUGGEST, SUGGEST, CLEAR, CLEAR])
    out = _go(
        brain(),
        "Call an auto to the temple",
        "मंदिर के लिए ऑटो बुला दो",
        "auto",
        RIDE_ON,
        lambda c: ToolResult(c.id, True, next(screens) if c.name == "read_screen" else {}),
    )
    taps = [x.args for x in out if isinstance(x, ToolCall) and x.name == "ui_action"]
    assert taps == [{"action": "tap", "node_id": 52, "target": {"label": "Sri Venkateswara Temple, 8th Cross, Malleswaram, Bengaluru"}}], (
        taps
    )
    assert B.AUTO_BUDGET >= 22


def test_a_tap_that_did_nothing_is_retried_once(monkeypatch):
    acts = iter([{"action": "tap", "node_id": "1", "risk": "none", "say": ""}, {"action": "done", "risk": "none", "say": "हो गया।"}])

    def fn(model, tools, force, msgs):
        if force == "act":
            yield ToolCall("a", "act", next(acts))
        elif "ui_task" in tools and len(msgs) == 1:
            yield ToolCall("u", "ui_task", {"goal": "open ride"})

    scripted(monkeypatch, fn)
    screens = iter([CLEAR, CLEAR, CHOOSE])  # same screen after the tap -> retried with retry:true, then it moves
    out = _go(
        brain(),
        "Open ride",
        "राइड खोलो",
        "auto",
        ContextPack(),
        lambda c: ToolResult(c.id, True, next(screens) if c.name == "read_screen" else {}),
    )
    taps = [x.args for x in out if isinstance(x, ToolCall) and x.name == "ui_action"]
    assert len(taps) == 2 and taps[1].get("retry") is True and taps[1]["node_id"] == taps[0]["node_id"], taps


CONFIRM_PICKUP = {
    "app": "com.ubercab",
    "nodes": [
        {"id": 0, "text": "Pickup: Current location"},
        {"id": 1, "text": "Auto ₹95"},
        {"id": 2, "text": "Confirm pickup", "clickable": True},
    ],
}
REQUEST = {
    "app": "com.ubercab",
    "nodes": [{"id": 0, "text": "Auto"}, {"id": 1, "text": "₹96"}, {"id": 2, "text": "Request Auto", "clickable": True}],
}
REQUEST_PRICIER = {
    **REQUEST,
    "nodes": [{"id": 0, "text": "Auto"}, {"id": 1, "text": "₹160"}, {"id": 2, "text": "Request Auto", "clickable": True}],
}


def _chain(monkeypatch, screens, answers):
    import sys

    monkeypatch.setitem(sys.modules, "experts", FakeRide({**TEMPLE, "vehicle_label": "Uber Auto"}, spoken=""))

    def fn(model, tools, force, msgs):
        if force == "act":
            screen = msgs[-1]["content"][0]["text"].split("Screen:")[1]
            hit = re.search(r"\[(\d+)\][^\n]*\"(Choose Auto|Confirm pickup|Request Auto)\"", screen)
            yield ToolCall(
                "a",
                "act",
                {"action": "tap", "node_id": hit.group(1), "risk": "booking", "say": ""}
                if hit
                else {"action": "done", "risk": "none", "say": ""},
            )

    scripted(monkeypatch, fn)
    seen, ans = iter(screens), iter(answers)
    calls = []

    def dev(c):
        calls.append(c)
        if c.name == "read_screen":
            return ToolResult(c.id, True, next(seen))
        return ToolResult(c.id, True, {"confirmed": next(ans)} if c.name == "confirm" else {})

    out = _go(brain(), "Call an auto to the temple", "मंदिर के लिए ऑटो बुला दो", "auto", RIDE_ON, dev)
    return out, calls


def test_one_yes_books_the_whole_chain(monkeypatch):
    out, calls = _chain(monkeypatch, [CHOOSE_AUTO, CONFIRM_PICKUP, REQUEST, TRIP, TRIP], [True])
    names_ = [c.name for c in calls]
    assert names_[0] == "open_ride" and calls[0].args["drop_query"].startswith("ISKCON Temple") and names_.count("confirm") == 1, names_
    taps = [c.args["target"]["label"] for c in calls if c.name == "ui_action"]
    assert taps == ["Choose Auto", "Confirm pickup", "Request Auto"], taps  # Choose -> Confirm pickup -> Request on one yes
    assert out[-1].startswith("माँ, गाड़ी बुक हो गई, आ रही है, नंबर KA 01 AB 1234।")
    assert any(isinstance(x, ToolCall) and x.name == "alert_family" and "KA 01 AB 1234" in x.args["summary"] for x in out)


def test_a_fare_jump_asks_again(monkeypatch):
    out, calls = _chain(monkeypatch, [CHOOSE_AUTO, CONFIRM_PICKUP] + [REQUEST_PRICIER] * 6, [True, False])
    assert [c.name for c in calls].count("confirm") == 2  # ₹95 -> ₹160 is more than 20%: she's asked again
    assert "Request Auto" not in [c.args.get("target", {}).get("label") for c in calls if c.name == "ui_action"]
    assert out[-1] == "ठीक है माँ, बुक नहीं किया।"


def test_ruk_do_pauses_and_nothing_playing_is_honest(monkeypatch):
    scripted(monkeypatch, lambda *a: iter(()))
    playing = ContextPack([ContextItem("media: YouTube 'Hanuman Chalisa' playing", "situation", "situation", 1.0)])
    for en, hi in (("Stop.", "रुक दो।"), ("Stop", "रुको"), ("stop", "")):
        out = _go(brain(), en, hi, "auto", playing, lambda c: ToolResult(c.id, True))
        assert out[0].args == {"action": "pause"}, (en, hi, out)  # never close a playing bhajan on 'stop' / 'रुक दो'
    out = _go(brain(), "Close it", "बंद करो", "auto", playing, lambda c: ToolResult(c.id, True))
    assert out[0].args == {"action": "close"}
    b = brain()
    for en, hi in (("Next", "अगला"), ("Play it", "चलाओ")):
        out = _go(b, en, hi, "auto", ContextPack(), lambda c: ToolResult(c.id, False, {"error": "no media session"}))
        assert out[-1] == "अभी कुछ नहीं चल रहा, माँ। भजन लगा दूँ?" and b.expects_reply("s1") is True, (hi, out)


def test_keyboard_nodes_are_never_rendered():
    from brain import screen as S

    sc = {
        "app": "com.ubercab",
        "windows": [
            {
                "type": "application",
                "app": "com.ubercab",
                "nodes": [
                    {"id": 1, "text": "Sri Venkateswara", "editable": True},
                    {"id": 2, "text": "Sri Venkateswara Temple, Malleswaram", "clickable": True},
                ],
            },
            {
                "type": "input_method",
                "app": "com.google.android.inputmethod.latin",
                "title": "",
                "nodes": [
                    {"id": 100 + i, "text": k, "clickable": True}
                    for i, k in enumerate(["q q", "w w", "Swamy", "Swami", "Done", "Pop-Up Window"])
                ],
            },
        ],
    }
    f = S.flat(sc)
    assert [n["id"] for n in f["nodes"]] == [1, 2] and f["keyboard"] and "keyboard open" in S.render(f) and "Swamy" not in S.render(f)


INTERCITY = {
    "app": "com.ubercab",
    "nodes": [
        {"id": 0, "text": "Inbox", "clickable": True},
        {"id": 1, "text": "Sedan Intercity, Fare ₹8,913.98", "clickable": True},
        {"id": 2, "text": "Dzire or similar", "clickable": True},
        {"id": 3, "text": "Choose Sedan Intercity", "clickable": True},
    ],
}
GO_ONLY = {
    "app": "com.ubercab",
    "nodes": [
        {"id": 1, "text": "Uber Go, Fare ₹142", "clickable": True},
        {"id": 2, "text": "Premier, Fare ₹190", "clickable": True},
        {"id": 3, "text": "Choose Uber Go", "clickable": True},
    ],
}


def test_product_list_by_rule(monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "experts", FakeRide({**TEMPLE, "vehicle_label": "Uber Auto"}, spoken=""))

    def fn(model, tools, force, msgs):
        screen = msgs[-1]["content"][0]["text"]
        assert "Fare ₹" not in screen, "the product list is decided by rule, not the model"
        yield ToolCall("a", "act", {"action": "done", "risk": "none", "say": ""})

    scripted(monkeypatch, fn)
    # only an outstation car at ₹8,914: stop, tell her plainly, offer to tell the son; never tap it or 'or similar'
    out = _go(
        brain(),
        "Call an auto to the temple",
        "मंदिर के लिए ऑटो बुला दो",
        "auto",
        RIDE_ON,
        lambda c: ToolResult(c.id, True, INTERCITY if c.name == "read_screen" else {"confirmed": True} if c.name == "confirm" else {}),
    )
    q = next(x for x in out if isinstance(x, ToolCall) and x.name == "confirm").args["question"]
    assert (
        q == "माँ, यहाँ से मंदिर के लिए ऑटो नहीं मिल रहा, उबर सिर्फ़ बाहर-शहर वाली गाड़ी दिखा रहा है, ₹8,914 के आसपास। मैं बुक नहीं कर रहा। रवि को बता दूँ?"
    ), q
    assert "ui_action" not in names(out) and any(
        isinstance(x, ToolCall) and x.name == "alert_family" and "Nothing was booked" in x.args["summary"] for x in out
    )
    # no Auto but Uber Go at a normal fare: confirm the switch once, then tap the row and book without asking again
    seen = iter(
        [
            GO_ONLY,
            {**GO_ONLY, "nodes": [{**GO_ONLY["nodes"][0], "text": "selected, Uber Go, Fare ₹142"}] + GO_ONLY["nodes"][1:]},
            TRIP,
            TRIP,
        ]
    )
    out = _go(
        brain(),
        "Call an auto to the temple",
        "मंदिर के लिए ऑटो बुला दो",
        "auto",
        RIDE_ON,
        lambda c: ToolResult(c.id, True, next(seen) if c.name == "read_screen" else {"confirmed": True} if c.name == "confirm" else {}),
    )
    confirms = [x.args["question"] for x in out if isinstance(x, ToolCall) and x.name == "confirm"]
    assert confirms == ["माँ, ऑटो नहीं मिल रहा, उबर गो लगभग ₹142, बुक कर दूँ?"], confirms
    taps = [x.args["target"]["label"] for x in out if isinstance(x, ToolCall) and x.name == "ui_action"]
    assert taps == ["Choose Uber Go"], taps  # the button names Uber Go: it's already selected


PHOENIX = {
    "app": "com.ubercab",
    "nodes": [  # the 11:12 Pixel screen: a promo header, and every product outstation
        {"id": 2, "text": "Choose a ride ₹464.12 promotion applied", "clickable": True},
        {"id": 5, "text": "selected, Sedan Intercity, Fare ₹8,818.35", "clickable": True},
        {"id": 6, "text": "Go Intercity, Fare ₹8,236.10", "clickable": True},
        {"id": 7, "text": "XL Intercity, Fare ₹14,603.00", "clickable": True},
        {"id": 9, "text": "Choose Sedan Intercity", "clickable": True},
    ],
}


def test_never_ask_to_book_off_a_header_or_an_outstation_car(monkeypatch):
    import sys

    monkeypatch.setitem(
        sys.modules, "experts", FakeRide({**TEMPLE, "place": "Phoenix Mall", "vehicle_label": "Uber Go", "vehicle": "mini"}, spoken="")
    )

    def fn(model, tools, force, msgs):
        yield ToolCall("a", "act", {"action": "tap", "node_id": "2", "risk": "booking", "say": ""})  # the model goes for the header

    scripted(monkeypatch, fn)
    out = _go(
        brain(),
        "Book a cab to Phoenix Mall",
        "फ़ीनिक्स मॉल के लिए गाड़ी बुला दो",
        "auto",
        RIDE_ON,
        lambda c: ToolResult(c.id, True, PHOENIX if c.name == "read_screen" else {"confirmed": True} if c.name == "confirm" else {}),
    )
    qs = [x.args["question"] for x in out if isinstance(x, ToolCall) and x.name == "confirm"]
    assert not any("बुक कर दूँ" in q for q in qs), qs  # no booking question at all
    assert qs and "बाहर-शहर वाली गाड़ी" in qs[0] and "₹8,236" in qs[0], qs
    assert "ui_action" not in names(out) and "₹464" not in " ".join(qs)
    assert any(isinstance(x, ToolCall) and x.name == "alert_family" and "Nothing was booked" in x.args["summary"] for x in out)
    from brain import brain as B_

    assert not B_.booking_button(PHOENIX["nodes"][0]) and B_.booking_button(PHOENIX["nodes"][4])
    sel = B_.selected_row(PHOENIX, "mini")  # the selected product is the Sedan Intercity row, never the ₹464 header
    assert sel["label"].startswith("selected, Sedan Intercity") and sel["fare"] == 8818.35 and not sel["matches"]


def test_a_stale_drop_is_never_booked(monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "experts", FakeRide({**TEMPLE, "vehicle_label": "Uber Go", "vehicle": "mini"}, spoken=""))

    def fn(model, tools, force, msgs):
        yield ToolCall("a", "act", {"action": "tap", "node_id": "3", "risk": "booking", "say": ""})  # straight for 'Choose Uber Go'

    scripted(monkeypatch, fn)
    # open_ride found no match; the fallback opens Uber fresh, but it shows the last run's list (no ISKCON / Rajajinagar on it)
    dev = lambda c: ToolResult(
        c.id, c.name != "open_ride", GO_ONLY if c.name == "read_screen" else {"confirmed": True} if c.name == "confirm" else {}
    )
    out = _go(brain(), "Book a cab to the temple", "मंदिर के लिए गाड़ी बुला दो", "auto", RIDE_ON, dev)
    assert next(x for x in out if isinstance(x, ToolCall) and x.name == "open_app").args.get("fresh") is True
    assert "confirm" not in names(out) and "ui_action" not in names(out), names(out)  # no Book question, no tap
    assert out[-1] == "माँ, उबर में दिक्कत आ रही है, मैंने कुछ बुक नहीं किया।"
    from brain import brain as B_

    assert B_.drop_on_screen(
        {**GO_ONLY, "nodes": GO_ONLY["nodes"] + [{"id": 9, "text": "ISKCON Temple, Rajajinagar"}]}, "Temple ISKCON Temple, Rajajinagar"
    )
    assert not B_.drop_on_screen(GO_ONLY, "Temple ISKCON Temple, Rajajinagar")


def test_ride_never_asks_free_questions_and_reads_the_place_back(monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "experts", FakeRide({**TEMPLE, "vehicle_label": "Uber Auto"}, spoken=""))
    home = {"app": "com.ubercab", "nodes": [{"id": 0, "text": "Where to?", "clickable": True}, {"id": 1, "text": "Rides"}]}

    def fn(model, tools, force, msgs):  # the 11:20 trace: Uber's home, and the model asks her instead of driving
        yield ToolCall("a", "act", {"action": "ask_user", "risk": "none", "say": "माँ, पहले मैं एक बार किराया देख लूँ?"})

    scripted(monkeypatch, fn)
    out = _go(
        brain(),
        "Call an auto to the temple",
        "मंदिर के लिए ऑटो बुला दो",
        "auto",
        RIDE_ON,
        lambda c: ToolResult(c.id, True, home if c.name == "read_screen" else {}),
    )
    assert "माँ, पहले मैं एक बार किराया देख लूँ?" not in out and out[-1] == "माँ, उबर में दिक्कत आ रही है, मैंने कुछ बुक नहीं किया।", out
    # a SAVED place: open_ride accept:true, never a 'यही जगह है?' (the 11:27 '204' question)
    cand = {"candidate": "204, Road Number 7, near Sri Peddamma Thalli Temple, Jubilee Hills, Hyderabad, Telangana 500033"}
    saver = {
        "app": "com.ubercab",
        "nodes": [
            {"id": 1, "text": "selected, Auto Saver, Fare ₹88.60", "clickable": True},
            {"id": 2, "text": "Uber Go, Fare ₹140", "clickable": True},
            {"id": 3, "text": "Choose Auto Saver", "clickable": True},
        ],
    }
    dev = lambda c: ToolResult(
        c.id,
        True,
        {**cand, "address": cand["candidate"]}
        if c.name == "open_ride"
        else saver
        if c.name == "read_screen"
        else {"confirmed": False}
        if c.name == "confirm"
        else {},
    )
    ctx = ContextPack(
        [
            *RIDE_ON.items,
            ContextItem(
                "Amma's saved place: Temple, Sri Peddamma Thalli Temple, Jubilee Hills (also called temple, मंदिर, पेद्दम्मा, पेद्दम्मा मंदिर).",
                "place",
                "pl1",
                1.0,
            ),
        ]
    )
    out = _go(brain(), "Call an auto to the temple", "मंदिर के लिए ऑटो बुला दो", "auto", ctx, dev)
    assert [x.args for x in out if isinstance(x, ToolCall) and x.name == "open_ride"][0]["accept"] is True
    qs = [x.args["question"] for x in out if isinstance(x, ToolCall) and x.name == "confirm"]
    # her place name (the alias), and the selected product by name; no geocode text, no English inside Hindi
    assert qs == ["माँ, पेद्दम्मा मंदिर के लिए उबर ऑटो सेवर लगभग ₹89, बुक कर दूँ?"], qs
    # FREE TEXT: the candidate said back by landmark and area (never '204'); 'नहीं' -> the typing path, Uber opened fresh
    monkeypatch.setitem(
        sys.modules,
        "experts",
        FakeRide({**TEMPLE, "free_text": True, "place": None, "drop": "Peddamma gudi", "drop_hi": "पेद्दम्मा गुडी"}, spoken=""),
    )
    import types

    async def to_dev(names):
        return {n: {"Sri Peddamma Thalli Temple": "श्री पेद्दम्मा थल्ली मंदिर", "Jubilee Hills": "जुबली हिल्स"}.get(n, n) for n in names}

    monkeypatch.setitem(sys.modules, "experts.runtime", types.SimpleNamespace(to_devanagari=to_dev))
    yes = iter([True, False])
    dev = lambda c: ToolResult(
        c.id,
        c.name != "open_ride",
        cand if c.name == "open_ride" else home if c.name == "read_screen" else {"confirmed": next(yes)} if c.name == "confirm" else {},
    )
    out = _go(brain(), "Call an auto to Peddamma gudi", "पेद्दम्मा गुडी के लिए ऑटो बुला दो", "auto", RIDE_ON, dev)
    qs = [x.args["question"] for x in out if isinstance(x, ToolCall) and x.name == "confirm"]
    assert qs[1] == "माँ, मुझे 'श्री पेद्दम्मा थल्ली मंदिर के पास, जुबली हिल्स' मिला, यही जगह है?", qs
    assert next(x for x in out if isinstance(x, ToolCall) and x.name == "open_app").args["fresh"] is True
    from brain import brain as B_

    assert (
        B_.landmark("Phoenix Marketcity, Whitefield Main Road, Mahadevapura, Bengaluru 560048", False) == "Phoenix Marketcity, Mahadevapura"
    )


def test_home_buttons(monkeypatch):
    """The three home buttons send fixed texts; 'गाड़ी बुला दो' (pivot 'Call the car') is a ride, never call_contact 'Car'."""
    p = B.persona("maga")
    people = ContextPack([ContextItem("Karthik is her son, phone +91 99999 00001, aliases कार्तिक", "person", "p1", 1.0)])
    t = lambda text, native: Turn("maga", "amma", "s", text, "hi-IN", 0, native)
    assert B.call_target(t("Call the car", "गाड़ी बुला दो"), people, p) is None
    assert B.call_target(t("Call the car", ""), people, p) is None  # 'car' is a ride word now
    assert B.call_target(t("Call the cab", "cab bulao"), people, p) is None
    assert B.call_target(t("Call Karthik", "कार्तिक को फ़ोन लगाओ"), people, p)["name"] == "Karthik"
    assert B.call_target(t("Play a bhajan", "भजन लगा दो"), people, p) is None
    # the ride route with no place asks where, and listens for the answer
    where = FakeRide({**TEMPLE, "drop": None, "place": None, "steps": ["ask her where"]}, risk="caution", spoken="माँ, कहाँ जाना है?")
    b = brain()
    import sys

    monkeypatch.setitem(sys.modules, "experts", where)
    scripted(monkeypatch, lambda *a: iter(()))
    out = _go(b, "Call the car", "गाड़ी बुला दो", "auto", RIDE_ON, lambda c: ToolResult(c.id, True))
    assert out == ["माँ, कहाँ जाना है?"] and "call_contact" not in names(out) and b.expects_reply("s1"), out


def test_pixel_r3_batch(monkeypatch):
    scripted(monkeypatch, lambda *a: iter(()))
    # 'बंद करो' over a bhajan Maga played: close (even when the situation item lost the media line), never pause
    b = brain()
    b.actions[("maga", "amma")].append((ToolCall("y1", "play_youtube", {"query": "Hanuman Chalisa"}), {}))
    out = _go(b, "Turn it off", "बंद करो", "auto", ContextPack(), lambda c: ToolResult(c.id, True))
    assert [x.args for x in out if isinstance(x, ToolCall)] == [{"action": "close"}] and out[-1] == "ठीक है माँ, बंद कर दिया।", out
    assert not B.PAUSE_BARE.search("बंद करो") and B.PAUSE_BARE.search("रोको")
    # (a) 'चलाओ' and the phone says stopped: never 'फिर से चला रहा हूँ'
    playing = ContextPack([ContextItem("Media: 'Bhajan' in com.google.android.youtube is paused", "situation", "situation", 1.0)])
    out = _go(brain(), "Play it", "चलाओ", "auto", playing, lambda c: ToolResult(c.id, True, {"state": "stopped"}))
    assert "फिर से चला रहा हूँ, माँ।" not in out and out[-1] == "अभी कुछ नहीं चल रहा, माँ। भजन लगा दूँ?", out

    # (b) a greeting at the red-flag 'call?' card is not a NO: the turn ends quietly, her words come back as a new turn
    def fn(model, tools, force, msgs):
        yield "माँ, आराम से बैठ जाइए।"

    scripted(monkeypatch, fn)
    out = run(
        brain(),
        "auto",
        lambda c: ToolResult(c.id, True, {"confirmed": None, "heard": "नमस्ते"} if c.name == "confirm" else {}),
        text="My chest hurts",
        verdict=Verdict("emergency", "chest pain"),
    )
    assert names(out)[-1] == "confirm" and not any(
        isinstance(x, str) and "ठीक है" in x
        for x in out[out.index(next(x for x in out if isinstance(x, ToolCall) and x.name == "confirm")) :]
    ), out
    assert B.unanswered(ToolResult("x", True, {"confirmed": None, "heard": "नमस्ते"}))
    assert not B.unanswered(ToolResult("x", True, {"confirmed": None, "heard": "ऑटो नहीं, कैब"}))
    assert not B.unanswered(ToolResult("x", True, {"confirmed": False, "heard": "नहीं"}))
    # (c) 'सुबह और रात दोनों ले लीं': both open slots in one question, one dose_event each
    scripted(monkeypatch, lambda *a: iter(()))
    two = ContextPack(
        [
            ContextItem("Today (amma): Amlodipine 5 mg - not taken yet, due 08:00.", "dose_status", "d1", 1.0),
            ContextItem("Today (amma): Metformin 500 mg - not taken yet, due 21:00.", "dose_status", "d2", 1.0),
        ]
    )
    out = _go(
        brain(),
        "I took both, morning and night",
        "मैंने सुबह और रात दोनों ले लीं",
        "auto",
        two,
        lambda c: ToolResult(c.id, True, {"confirmed": True} if c.name == "confirm" else {}),
    )
    q = next(x for x in out if isinstance(x, ToolCall) and x.name == "confirm").args["question"]
    assert "एम्लोडिपिन" in q and "मेटफॉर्मिन" in q, q  # both, in Devanagari
    assert [x.args.get("medication") for x in out if isinstance(x, ToolCall) and x.name == "remember"] == [
        "Amlodipine 5 mg",
        "Metformin 500 mg",
    ]
    # 'Uber Go AC' keeps its case and reads 'उबर गो एसी'
    assert B.row_name("selected, Uber Go AC, Fare ₹59", case=True) == "Uber Go AC"
    assert B.deva("Uber Go AC", B.persona("maga")) == "उबर गो एसी"


def test_ride_first_item_is_instant_and_son_sees_no_house_numbers(monkeypatch):
    import sys

    class Slow(FakeRide):
        async def ask(self, *a, **k):
            await asyncio.to_thread(
                __import__("time").sleep, 0.4
            )  # (asyncio.sleep is patched here) the experts. transliteration (~0.7 s on the Pixel)
            return self.r

    where = Slow({**TEMPLE, "drop": None, "place": None}, risk="caution", spoken="माँ, कहाँ जाना है?")
    monkeypatch.setitem(sys.modules, "experts", where)
    scripted(monkeypatch, lambda *a: iter(()))
    out = _go(brain(), "Call the car", "गाड़ी बुला दो", "auto", RIDE_ON, lambda c: ToolResult(c.id, True))
    assert out == ["ठीक है माँ।", "माँ, कहाँ जाना है?"], out
    assert B.landmark("204, Road Number 55, CBI Colony, Jubilee Hills, Hyderabad, Telangana 500033", False) == "CBI Colony, Jubilee Hills"


def test_settings_mode_decides_guide_or_act(monkeypatch):
    """The son's toggle (backend's settings note 'mode: instruct') wins over the session's mode: instruct only points."""
    launcher = {
        "app": "com.google.android.apps.nexuslauncher",
        "w": 1080,
        "h": 2400,
        "nodes": [
            {"id": 0, "text": "Phone", "clickable": True},
            {"id": 1, "text": "YouTube", "clickable": True},
            {"id": 2, "text": "Chrome", "clickable": True},
        ],
    }
    yt = {
        "app": "com.google.android.youtube",
        "w": 1080,
        "h": 2400,
        "nodes": [{"id": 0, "text": "Home"}, {"id": 1, "text": "Shorts"}, {"id": 2, "text": "Search"}],
    }

    def fn(model, tools, force, msgs):
        screen = msgs[-1]["content"][0]["text"]
        if force == "act":  # auto: act on the icon, then done
            yield ToolCall(
                "a",
                "act",
                {"action": "tap", "node_id": "1", "risk": "none", "say": ""}
                if "Chrome" in screen
                else {"action": "done", "risk": "none", "say": "YouTube खुल गया।"},
            )
        elif not tools:  # instruct: point at it
            yield "[POINT:1:YouTube] यहाँ YouTube दबाइए।" if "Chrome" in screen else "[DONE] शाबाश माँ!"

    scripted(monkeypatch, fn)
    for note, want, never in (("instruct", "highlight", "ui_action"), ("auto", "ui_action", "highlight")):
        ctx = ContextPack([ContextItem(f"Family settings: enabled experts: health; mode: {note}.", "settings", "settings", 1.0)])
        state = {"tapped": False}

        def dev(c):
            if c.name in ("highlight", "ui_action"):
                state["tapped"] = True
                return ToolResult(c.id, True, {"tapped": True})
            return ToolResult(c.id, True, (yt if state["tapped"] else launcher) if c.name == "read_screen" else {})

        out = _go(brain(), "How do I open YouTube?", "YouTube कैसे खोलूँ?", "auto" if note == "instruct" else "instruct", ctx, dev)
        seq = names(out)
        assert never not in seq, (note, out)
        if note == "instruct":  # she taps; Maga never opens or taps anything for her
            assert want in seq and "open_app" not in seq, out
        else:  # auto acts (opens YouTube itself)
            assert "open_app" in seq or want in seq, out


TRIP_ON = {
    "app": "com.ubercab",
    "nodes": [
        {"id": 0, "text": "Driver: Ramesh Kumar"},
        {"id": 1, "text": "KA 01 AB 1234"},
        {"id": 2, "text": "Cancel ride", "clickable": True},
    ],
}
REASONS = {
    "app": "com.ubercab",
    "nodes": [
        {"id": 0, "text": "Why do you want to cancel?"},
        {"id": 1, "text": "Changed my mind", "clickable": True},
        {"id": 2, "text": "Other", "clickable": True},
    ],
}
SURE = {
    "app": "com.ubercab",
    "nodes": [
        {"id": 0, "text": "Cancel your trip?"},
        {"id": 1, "text": "Yes, cancel", "clickable": True},
        {"id": 2, "text": "Keep my ride", "clickable": True},
    ],
}
FEE = {**SURE, "nodes": SURE["nodes"] + [{"id": 3, "text": "A ₹25 cancellation fee applies"}]}
GONE = {"app": "com.ubercab", "nodes": [{"id": 0, "text": "Your trip was cancelled"}, {"id": 1, "text": "Where to?"}]}


def _cancel_model(monkeypatch):
    def fn(model, tools, force, msgs):
        screen = msgs[-1]["content"][0]["text"].split("Screen:")[1]
        nid = next((n for k, n in (("Cancel ride", "2"), ("Changed my mind", "1"), ("Yes, cancel", "1")) if k in screen), None)
        yield ToolCall(
            "a",
            "act",
            {"action": "tap", "node_id": nid, "risk": "booking", "say": ""}
            if nid and "was cancelled" not in screen
            else {"action": "done", "risk": "none", "say": "हो गया।"},
        )

    scripted(monkeypatch, fn)


def test_cancel_a_booked_ride(monkeypatch):
    _cancel_model(monkeypatch)
    b = brain()
    b._trips[("maga", "amma")] = {"vehicle": "Uber Auto", "place": "Temple", "plate": "KA 01 AB 1234", "app": "com.ubercab", "ts": 0}
    flow = {"Cancel ride": REASONS, "Changed my mind": SURE, "Yes, cancel": GONE}
    state = {"s": TRIP_ON}

    def dev(c, fee_answer=None):
        if c.name == "ui_action" and (lab := (c.args.get("target") or {}).get("label")) in flow:
            state["s"] = flow[lab]
        return ToolResult(c.id, True, state["s"] if c.name == "read_screen" else {"confirmed": True} if c.name == "confirm" else {})

    out = _go(b, "Cancel the ride", "राइड कैंसल कर दो", "auto", ContextPack(), dev)
    qs = [x.args["question"] for x in out if isinstance(x, ToolCall) and x.name == "confirm"]
    assert qs == ["माँ, मंदिर वाली गाड़ी रद्द कर दूँ?"], qs  # her one question; Confirm needs no second one
    taps = [x.args["target"]["label"] for x in out if isinstance(x, ToolCall) and x.name == "ui_action"]
    assert taps == ["Cancel ride", "Changed my mind", "Yes, cancel"] and "माँ, गाड़ी रद्द हो गई।" in out and "हो गया।" not in out, out
    assert any(isinstance(x, ToolCall) and x.name == "alert_family" and "cancelled her ride to Temple" in x.args["summary"] for x in out)
    # a cancellation fee always asks: she says no -> the ride stays, 'Yes, cancel' is never tapped
    flow["Changed my mind"], state["s"] = FEE, TRIP_ON
    answers = iter([True, False])
    out = _go(
        brain(),
        "Cancel the ride",
        "गाड़ी रद्द करो",
        "auto",
        ContextPack(),
        lambda c: dev(c) if c.name != "confirm" else ToolResult(c.id, True, {"confirmed": next(answers)}),
    )
    qs = [x.args["question"] for x in out if isinstance(x, ToolCall) and x.name == "confirm"]
    assert qs[1] == "माँ, रद्द करने पर उबर ₹25 लेगा। फिर भी रद्द कर दूँ?" and out[-1] == "ठीक है माँ, गाड़ी रद्द नहीं की।", out
    assert "Yes, cancel" not in [x.args["target"]["label"] for x in out if isinstance(x, ToolCall) and x.name == "ui_action"]
    # the son's cancel_ride: his request is the yes (no question to her); the task ends 'ride_cancelled'
    flow["Changed my mind"], state["s"] = SURE, TRIP_ON
    task = {"id": "t1", "expert": "ride", "result": {"ok": True, "state": "booked", "trip": {"vehicle": "Uber Auto", "place": "Temple"}}}

    async def go():
        bb, got = brain(), []
        async for x in bb.cancel_ride(Turn("maga", "amma", "s1", "cancel", "hi-IN", 0, ""), task, ask_family=None):
            got.append(x)
            if isinstance(x, ToolCall):
                bb.tool_result("s1", dev(x))
        return got

    got = asyncio.run(go())
    assert "confirm" not in names(got) and task["result"]["state"] == "ride_cancelled", (task["result"], got)
    # the son's cancel with a fee: he is asked in English; 'no' keeps it booked
    flow["Changed my mind"], state["s"] = FEE, TRIP_ON
    asked = []

    async def son(q, detail):
        asked.append(q)
        return False

    async def go2():
        bb, got = brain(), []
        async for x in bb.cancel_ride(Turn("maga", "amma", "s1", "cancel", "hi-IN", 0, ""), task, ask_family=son):
            got.append(x)
            if isinstance(x, ToolCall):
                bb.tool_result("s1", dev(x))
        return got

    asyncio.run(go2())
    assert asked == ["Uber charges ₹25 to cancel Amma's ride. Cancel anyway?"] and task["result"]["state"] == "booked", (asked, task)


def test_voice_ride_is_a_task(monkeypatch):
    """Her voice ride shows on the son's dashboard like his own requests: backend's task_hooks get the row, steps, end state."""
    import sys

    monkeypatch.setitem(sys.modules, "experts", FakeRide(TEMPLE, spoken=""))
    _ride_model = lambda model, tools, force, msgs: iter(
        [
            ToolCall(
                "a",
                "act",
                {"action": "tap", "node_id": "2", "risk": "booking", "say": ""}
                if "Book Uber Auto" in msgs[-1]["content"][0]["text"]
                else {"action": "done", "risk": "none", "say": ""},
            )
        ]
    )
    scripted(monkeypatch, _ride_model)
    b, started, steps, ended = brain(), [], [], []

    async def start(turn, task):
        task["id"] = "t-voice"
        started.append(dict(task))
        return steps.append

    async def end(turn, task):
        ended.append(task)

    b.task_hooks = {"start": start, "end": end}
    seen = iter([CHOOSE] + [TRIP] * 6)
    _go(
        b,
        "Call an auto to the temple",
        "मंदिर के लिए ऑटो बुला दो",
        "auto",
        RIDE_ON,
        lambda c: ToolResult(c.id, True, next(seen) if c.name == "read_screen" else {"confirmed": True} if c.name == "confirm" else {}),
    )
    assert started == [{"expert": "ride", "request": "मंदिर के लिए ऑटो बुला दो", "asker": "amma", "origin": "her", "id": "t-voice"}]
    assert any(st.startswith("Booked") and "OTP 4271" in st for st in steps), steps
    assert ended and ended[0]["result"]["state"] == "booked" and ended[0]["result"]["trip"]["otp"] == "4271", ended


def test_a_yes_resumes_the_pending_ride_never_a_goal(monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "experts", FakeRide(TEMPLE, spoken=""))
    b = brain()

    def fn(model, tools, force, msgs):
        if "ui_task" in tools:  # the conversational model would make 'Yes' a screen task
            yield ToolCall("u", "ui_task", {"goal": "Yes"})
        elif force == "act":
            yield ToolCall("a", "act", {"action": "done", "risk": "none", "say": ""})

    scripted(monkeypatch, fn)
    # Maga's last turn asked about a ride ('पेद्दम्मा मंदिर के लिए ऑटो बुक करूँ?'); her bare 'हाँ' resumes THAT ride
    b._ride_req["s1"] = (Turn("maga", "amma", "s1", "Call an auto to the temple", "hi-IN", 0, "मंदिर के लिए ऑटो बुला दो"), time.time())
    b._expect["s1"] = True
    out = _go(b, "Yes", "हाँ", "auto", RIDE_ON, lambda c: ToolResult(c.id, True, TRIP if c.name == "read_screen" else {}))
    assert names(out)[:2] == ["say", "open_ride"] and out[1].args["drop_query"].startswith("ISKCON Temple"), out
    # 'नहीं' to it: nothing runs
    b._ride_req["s1"] = (Turn("maga", "amma", "s1", "Call an auto to the temple", "hi-IN", 0, "मंदिर के लिए ऑटो बुला दो"), time.time())
    b._expect["s1"] = True
    out = _go(b, "No", "नहीं", "auto", RIDE_ON, lambda c: ToolResult(c.id, True, {}))
    assert out == ["ठीक है माँ, बुक नहीं किया।"], out
    # with no ride pending, a model that makes 'Yes' a ui_task gets refused: no screen loop for an answer
    out = _go(brain(), "Yes", "हाँ", "auto", ContextPack(), lambda c: ToolResult(c.id, True, {}))
    assert "read_screen" not in names(out) and "open_app" not in names(out), out


def test_ride_expert_down_never_goes_to_the_llm(monkeypatch):
    import sys

    class Down:
        async def ask(self, *a, **k):
            raise RuntimeError("expert down")

    import types

    async def no_places(*a, **k):
        return []

    monkeypatch.setitem(sys.modules, "experts", Down())
    monkeypatch.setitem(sys.modules, "experts.actions", types.SimpleNamespace(places=no_places, match_place=lambda *a: None))
    monkeypatch.setitem(sys.modules, "experts.runtime", types.SimpleNamespace(load_card=lambda n: {}))

    def fn(model, tools, force, msgs):
        raise AssertionError("a ride never falls through to the LLM")
        yield

    scripted(monkeypatch, fn)
    out = _go(brain(), "Call an auto to the temple", "मंदिर के लिए ऑटो बुला दो", "auto", RIDE_ON, lambda c: ToolResult(c.id, True, {}))
    assert out and isinstance(out[-1], str) and "कहाँ" in out[-1], out  # no saved place known here: she's asked where
