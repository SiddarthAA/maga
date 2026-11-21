"""Brain.respond with a scripted LLM (no network): chunking, tool round trips, the call gate, the emergency flow,
the auto gate, and instruct pointing (opening the app first, settling, tags never spoken)."""
import asyncio
import time

from core.contracts import ContextPack, ToolCall, ToolResult, Turn, Verdict
from brain import brain as B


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
            out.append(item)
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
    out = run(b, "auto", says_yes(True), text="Call Ravi")  # she asked: no confirm
    assert out == ["अम्मा, अभी Ravi को call कर रहा हूँ।", " ठीक है", ToolCall("c1", "call_contact", {"name": "Ravi"})]
    assert len(b.history["s1"]) == 2


def test_unasked_call_needs_her_yes(monkeypatch):
    def fn(model, tools, force, msgs):
        if model == "fast" and len(msgs) == 1:
            yield "मैं रवि को फ़ोन लगाता हूँ।"
            yield ToolCall("c1", "call_contact", {"name": "Ravi"})
    scripted(monkeypatch, fn)
    out = run(brain(), "auto", says_yes(False), text="I feel lonely today")
    assert names(out) == ["say", "confirm", "say"], out  # asked, she said no, so no call_contact at all
    assert "Ravi" in out[1].args["question"]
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


CAB = {"app": "com.ubercab", "nodes": [{"id": 0, "text": "Where to?"}, {"id": 1, "text": "Temple", "clickable": True},
                                        {"id": 2, "text": "Confirm UberGo ₹182", "clickable": True}]}
PICKED = {"app": "com.ubercab", "nodes": [{"id": 0, "text": "UberGo"}, {"id": 1, "text": "Auto"},
                                           {"id": 2, "text": "Confirm UberGo ₹182", "clickable": True}]}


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
    assert out[1].args == {"action": "tap", "node_id": 1}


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
HOME = {"app": SETTINGS, "w": 1080, "h": 2400, "nodes": [{"id": 0, "text": "Search settings"},
        {"id": 1, "text": "Network & internet"}, {"id": 2, "text": "Display / Dark theme, font size, brightness"}]}
DISPLAY = {"app": SETTINGS, "w": 1080, "h": 2400, "nodes": [{"id": 0, "text": "Brightness level"},
           {"id": 1, "text": "Dark theme"}, {"id": 2, "text": "Display size and text"}]}
FONT = {"app": SETTINGS, "w": 1080, "h": 2400, "nodes": [{"id": 0, "text": "Font size"},
        {"id": 1, "cls": "android.widget.SeekBar", "desc": "Font size"}, {"id": 2, "text": "Bold text"}]}
TAGS = {"Large": "[DONE] शाबाश अम्मा!", "Search settings": "[POINT:2:Display] नीचे Display दबाइए।", "Brightness level": "[POINT:2:यहाँ] Display size and text दबाइए।",
        "Bold text": "[POINT:1:खींचिए] इस पट्टी को दाईं ओर खींचिए।"}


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
    screens = iter([MAGA_HOME, LOADING, LOADING, HOME, LOADING, DISPLAY, FONT, {**FONT, "nodes": FONT["nodes"] + [{"id": 9, "text": "Large"}]}])
    out = run(brain(), "instruct", lambda c: ToolResult(c.id, True, next(screens) if c.name == "read_screen" else {"tapped": True}),
              text="How do I make the letters bigger in settings?")
    seq = [x.name if isinstance(x, ToolCall) else x for x in out]
    assert seq[:7] == ["read_screen", "चलिए Settings खोलते हैं, अम्मा।", "open_app", "read_screen", "read_screen", "read_screen",
                       "नीचे Display दबाइए।"], seq
    assert out[2].args == {"package": SETTINGS}
    hl = [x.args for x in out if isinstance(x, ToolCall) and x.name == "highlight"]
    assert hl == [{"node_id": 2, "hint": "Display"}, {"node_id": 2, "hint": "यहाँ"}, {"node_id": 1, "hint": "खींचिए"}], hl
    assert seq[-1] == "शाबाश अम्मा!" and not any("[" in x for x in seq if isinstance(x, str))


def test_instruct_timeout_repeats_hint_once(monkeypatch):
    def fn(model, tools, force, msgs):
        if "guide" in tools and len(msgs) == 1:
            yield ToolCall("g", "guide", {"goal": "make the text bigger", "app": SETTINGS})
        elif not tools:
            yield "[POINT:2:Display] नीचे Display दबाइए।"
    scripted(monkeypatch, fn)
    taps = iter([(False, {"error": "timeout"}), (False, {"error": "timeout"})])
    out = run(brain(), "instruct", lambda c: ToolResult(c.id, True, HOME) if c.name == "read_screen" else
              ToolResult(c.id, *next(taps)) if c.name == "highlight" else ToolResult(c.id, True))
    seq = [x.name if isinstance(x, ToolCall) else x for x in out]
    assert seq == ["read_screen", "नीचे Display दबाइए।", "highlight", "read_screen", "अम्मा, जो गोला दिख रहा है, वहाँ दबाइए।",
                   "highlight", "read_screen", "कोई बात नहीं अम्मा, बाद में फिर से करेंगे।"], seq


def test_tags_coords_and_jpeg_size():
    assert B.point_tag("[POI") is None
    assert B.point_tag("[POINT:#12:Font size] hi")[1:6] == ("12", None, None, "Font size", "node")
    assert B.point_tag("[POINT:-3,40] x")[5] == "xy"
    assert B.point_tag("[POINT:0.5,0.408:नेटवर्क] x")[2:4] == ("0.5", "0.408")
    bad = B.point_tag("[POINT:here:x] अम्मा, ऊपर दबाइए")  # unparseable tag: still never spoken
    assert bad[0] is False and "[POINT:here:x] अम्मा, ऊपर दबाइए"[bad[6]:].strip() == "अम्मा, ऊपर दबाइए"
    assert B.point_tag("नमस्ते")[0] is False and B.point_tag("नमस्ते")[6] == 0
    s = {"w": 1080, "h": 2400}
    assert B.to_screen("0.5", "0.408", (576, 1280), s) == (540, 979)   # 0-1 fractions
    assert B.to_screen("288", "640", (576, 1280), s) == (540, 1200)    # screenshot px
    assert B.to_screen("500", "900", (300, 600), s) == (540, 2160)     # 0-1000
    assert B.target_app(None, "make the text bigger") == (SETTINGS, "Settings")
    assert B.target_app("com.whatsapp", "x") == ("com.whatsapp", "WhatsApp")
    jpg = "/9j/4AAQSkZJRgABAQAAAQABAAD/wAARCAUAAkADASIAAhEBAxEB/8QAFAABAAAAAAAAAAAAAAAAAAAACf/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AKp//2Q=="
    assert B.jpeg_size(jpg) == (576, 1280)


def test_asked_to_call():
    t = lambda text, native="": Turn("maga", "amma", "s", text, "hi-IN", 0, native)
    assert B.asked_to_call(t("Call Ravi")) and B.asked_to_call(t("x", "रवि को फ़ोन लगाओ"))
    assert not B.asked_to_call(t("My chest hurts")) and not B.asked_to_call(t("Ravi called me yesterday"))


def test_expects_reply(monkeypatch):
    replies = {"hi": ["नमस्ते अम्मा, आज कैसी हैं आप?"], "fact": ["आज शनिवार है।"],
               "music": ["भजन लगा रहा हूँ।", ToolCall("y", "play_youtube", {"query": "bhajan"})]}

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
    run(b, "auto", says_yes(True), text="fact", verdict=Verdict("emergency", "x"))   # on the call now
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
        return [x async for x in b.respond(t, ContextPack(), mode, Verdict("safe")) if not isinstance(x, ToolCall) or
                b.tool_result("s1", dev(x)) or True]
    out = asyncio.run(go("instruct"))
    assert [x.name for x in out if isinstance(x, ToolCall)][:3] == ["read_screen", "open_app", "read_screen"], out
    assert any(isinstance(x, ToolCall) and x.name == "highlight" for x in out)
    out = asyncio.run(go("auto"))  # auto: the same rule goes to ui_task, which acts instead of pointing
    assert "Wi-Fi बंद हो गया।" in out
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
    assert out == ["भजन लगा रहा हूँ, अम्मा।", ToolCall("y", "play_youtube", {"query": "morning bhajan"})], out


def test_blocked_app_stops_the_guide(monkeypatch):
    def fn(model, tools, force, msgs):
        raise AssertionError("no model call after a blocked open_app")
        yield
    scripted(monkeypatch, fn)
    t = Turn("maga", "amma", "s1", "How do I turn off WiFi in Settings?", "hi-IN", 0, "सेटिंग्स में वाईफाई कैसे बंद करूँ?")
    for mode, err, line in (("instruct", "blocked by family settings", "इजाज़त"), ("auto", "launch failed", "नहीं खुल पाया")):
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
        seq = [x.name if isinstance(x, ToolCall) else x for x in out]
        assert seq[:3] == ["read_screen", "चलिए Settings खोलते हैं, अम्मा।", "open_app"] and len(seq) == 4, seq
        assert line in seq[3]  # one line, no read_screen polling after the failed launch


def test_guide_never_ends_silently(monkeypatch):
    replies = iter(["[POINT:none]", "[POINT:2:Display] नीचे Display and touch दबाइए।", "[DONE]"])

    def fn(model, tools, force, msgs):
        if not tools:
            yield next(replies)
    scripted(monkeypatch, fn)
    pixel = {"app": SETTINGS, "w": 1080, "h": 2400, "nodes": [{"id": 0, "text": "Search settings"}, {"id": 1, "text": "Network & internet"},
             {"id": 2, "text": "Display and touch / Dark theme, font size, touch"}]}
    # after open_app: an unreadable read (ok=False) and a launch-transition read, then Settings
    reads = iter([ToolResult("", True, MAGA_HOME), ToolResult("", False, {"error": "no root"}), ToolResult("", True, LOADING),
                  ToolResult("", True, pixel), ToolResult("", True, pixel), ToolResult("", True, DISPLAY)] +
                 [ToolResult("", True, DISPLAY)] * 5)

    def dev(c):
        if c.name == "read_screen":
            r = next(reads)
            return ToolResult(c.id, r.ok, r.data)
        return ToolResult(c.id, True, {"tapped": True})
    out = run(brain(), "instruct", dev, text="How do I make the letters bigger in Settings?")
    seq = [x.name if isinstance(x, ToolCall) else x for x in out]
    assert seq[:6] == ["read_screen", "चलिए Settings खोलते हैं, अम्मा।", "open_app", "read_screen", "read_screen", "read_screen"], seq
    # [POINT:none] with no words -> one 'can't see' line and one more look, then it points; [DONE] alone -> a closing line
    assert "अम्मा, मुझे ये ठीक से दिख नहीं रहा, एक बार फिर कोशिश करते हैं।" in seq and "highlight" in seq, seq
    assert seq[-1] == "हो गया अम्मा, शाबाश!", seq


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
            out.append(x)
            if isinstance(x, ToolCall):
                b.tool_result("s1", device(x))
        return out
    out = asyncio.run(go(t, dev))
    assert [x.name if isinstance(x, ToolCall) else x for x in out] == [
        "ठीक है अम्मा, camera खोलता हूँ, दवाई सामने रखिए।", "open_camera_and_capture", "अम्मा, यह Bisleri पानी की बोतल है, दवाई नहीं।"], out
    out = asyncio.run(go(t, lambda c: ToolResult(c.id, False, {"error": "timeout"})))  # no picture: say so, no model call
    assert out[-1] == "माफ़ कीजिए अम्मा, photo नहीं आ पाई। एक बार फिर से पूछिए।"
    look = lambda text, native="": B.wants_look(Turn("maga", "amma", "s", text, "hi-IN", 0, native))
    assert look("What is this?") and look("x", "ये पढ़ो") and look("x", "ye kya hai") and look("Read this for me")
    assert not look("How do I read this message?") and not look("Call Ravi") and not look("What is the time?")
