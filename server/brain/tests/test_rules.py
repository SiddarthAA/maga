"""Fixed rules: the confirmation gate and the guard's rule layer (no network)."""

from brain.guard import rules
from brain.screen import gate

SCREEN = {
    "app": "com.ubercab",
    "nodes": [
        {"id": 1, "text": "Where to?", "cls": "android.widget.EditText", "bounds": [0, 0, 100, 100], "clickable": True},
        {"id": 2, "text": "Confirm UberGo ₹182", "cls": "android.widget.Button", "bounds": [0, 900, 1080, 1000], "clickable": True},
        {"id": 3, "text": "Password", "cls": "android.widget.EditText", "password": True},
    ],
}


def test_gate():
    assert gate({"action": "tap", "node_id": 1, "risk": "none"}, SCREEN) is None
    assert gate({"action": "tap", "node_id": "2", "risk": "none"}, SCREEN)[0] == "confirm"  # rules beat the model's "none"
    assert gate({"action": "type", "node_id": 3, "text": "x", "risk": "none"}, SCREEN)[0] == "handover"
    assert gate({"action": "tap", "node_id": 1, "risk": "booking"}, SCREEN)[0] == "confirm"
    assert gate({"action": "tap", "node_id": 1, "risk": "none"}, {**SCREEN, "app": "com.phonepe.app"})[0] == "handover"
    assert gate({"action": "tap", "node_id": 1, "risk": "none"}, {**SCREEN, "secure": True})[0] == "handover"
    pin = {"app": "com.ubercab", "nodes": [{"id": 9, "text": "ENTER UPI PIN"}]}
    assert gate({"action": "tap", "node_id": 9, "risk": "none"}, pin)[0] == "handover"


def test_guard_rules():
    scam = [
        "Dear customer your KYC is pending, account will be blocked today. Update: bit.ly/x1",
        "Congratulations! You have won Rs 25,00,000 in KBC lottery",
        "A man called from the bank and asked me to tell him the OTP",
        "Mom I am in trouble, police arrested me, send money urgently to this number",
        "Install AnyDesk so I can fix your account",
        "आपका बिजली कनेक्शन आज रात काट दिया जाएगा",
    ]
    for t in scam:
        assert (v := rules(t, "notification")) and v.risk == "scam", t
    safe = [
        "123456 is your OTP for HDFC Bank. Do not share it with anyone.",
        "Call Ravi",
        "Put on bhajans",
        "Priya: Dadi, I got a gold star today!",
    ]
    for t in safe:
        assert rules(t, "notification") is None, t
    assert rules("My chest hurts", "user").risk == "emergency"
    assert rules("I fell in the bathroom and can't get up", "user").risk == "emergency"
    assert rules("My chest hurts", "notification") is None  # someone else's message isn't her emergency


def test_guard_known_contacts_and_calibration(monkeypatch):
    import asyncio

    from brain import guard as G
    from core.contracts import Verdict

    answers = {}

    async def fake(model, system, msgs, tool, max_tokens=300):
        text = msgs[-1]["content"][0]["text"]
        answers["prompt"] = text
        return answers["next"]

    monkeypatch.setattr(G.llm, "structured", fake)
    g = G.RuleLLMGuard()
    known = [{"name": "Ravi", "relation": "son", "phone": "+91 98450 12345", "aliases": ["रवि"]}]
    check = lambda text, sender=None: asyncio.run(
        g.check("maga", "amma", text, "notification", known=known, sender=sender, app="com.whatsapp")
    )
    answers["next"] = {"risk": "scam", "confidence": 0.99, "reason": "x"}  # would be wrong; a known sender never asks the LLM
    v = check("Ravi: check this out https://bit.ly/abc", "Ravi")
    assert isinstance(v, Verdict) and v.risk == "safe" and v.confidence >= 0.9 and "Ravi" in v.reason
    assert check("+91 98450 12345: hi maa", "+91 98450 12345").risk == "safe"  # matched by phone
    assert check("Ravi: install AnyDesk so I can fix your phone", "Ravi").risk == "scam"  # strong rule beats a known sender
    for raw, conf, want in (
        ("scam", 0.9, "scam"),
        ("scam", 0.6, "suspicious"),
        ("suspicious", 0.7, "safe"),
        ("suspicious", 0.85, "suspicious"),
    ):
        answers["next"] = {"risk": raw, "confidence": conf, "reason": "r"}
        assert check("Unknown: hello", "+91 70000 00000").risk == want, (raw, conf)
    assert "Her contacts: Ravi (son)" in answers["prompt"]
    # weak rules are a hint, not a verdict, while the LLM is up
    answers["next"] = {"risk": "safe", "confidence": 0.9, "reason": "official bank notice"}
    v = check("AD-SBIINB: SBI: Your KYC is up to date. Visit the branch to update your address.", "AD-SBIINB")
    assert v.risk == "safe" and "Rule hint" in answers["prompt"]


def test_mild_symptoms_are_health_not_emergency(monkeypatch):
    import asyncio

    from brain import guard as G

    for t in [
        "I have a slight fever, can I take Dolo 650?",
        "मुझे हल्का बुखार है, क्या मैं डोलो 650 ले सकती हूँ?",
        "I have a mild headache, should I take a Crocin?",
        "खाने के बाद थोड़ी एसिडिटी है, क्या डाइजीन ले लूँ?",
    ]:
        v = rules(t, "user")
        assert v is not None and v.risk == "safe", t  # decided by rule: the LLM is never asked
    for t in [
        "My face is drooping and my speech is slurred",
        "मैं अब जीना नहीं चाहती",
        "I have a fever and a stiff neck",
        "हल्का बुखार है पर सीने में दर्द है",
        "I fell in the bathroom and my head is bleeding a lot",
    ]:
        assert rules(t, "user").risk == "emergency", t

    async def unsure(*a, **k):
        return {"risk": "emergency", "confidence": 0.01, "reason": "mild fever"}  # what gpt-5.4-mini really returned

    monkeypatch.setattr(G.llm, "structured", unsure)
    assert asyncio.run(G.RuleLLMGuard().check("t", "u", "I feel unwell today", "user")).risk == "safe"


def test_gate_clear_and_choose_and_no_status_bar_nodes():
    from brain import screen as S

    uber = {
        "app": "com.ubercab",
        "h": 2424,
        "nodes": [
            {"id": 0, "text": "Clear location text", "clickable": True},
            {"id": 1, "desc": "Clear", "clickable": True},
            {"id": 2, "text": "Choose Auto", "clickable": True},
            {"id": 3, "text": "selected,Auto,Fare ₹94.78"},
        ],
    }
    assert gate({"action": "tap", "node_id": 0, "risk": "none"}, uber) is None  # a search box's clear is not a delete
    assert gate({"action": "tap", "node_id": 1, "risk": "none"}, uber) is None
    assert gate({"action": "tap", "node_id": 2, "risk": "none"}, uber)[0] == "confirm"  # 'Choose Auto' requests the ride
    pixel = {
        "app": "com.ubercab",
        "h": 2424,
        "windows": [
            {
                "type": "system",
                "title": "",
                "app": "com.android.systemui",
                "nodes": [{"id": 0, "text": "microphone and location in use.", "bounds": [1010, 0, 1080, 152], "clickable": True}],
            },
            {
                "type": "application",
                "title": "Uber",
                "app": "com.ubercab",
                "nodes": [{"id": 5, "text": "Where to?", "bounds": [40, 300, 1040, 420]}],
            },
        ],
    }
    f = S.flat(pixel)
    assert [n["id"] for n in f["nodes"]] == [5] and "microphone" not in S.render(f)  # never rendered, never tappable
    leaked = S.flat(
        {
            "app": "com.ubercab",
            "h": 2424,
            "nodes": [
                {"id": 0, "text": "microphone and location in use.", "bounds": [1010, 0, 1080, 152]},
                {"id": 1, "text": "Where to?", "bounds": [40, 300, 1040, 420]},
            ],
        }
    )
    assert [n["id"] for n in leaked["nodes"]] == [1]
    assert S.target_of({"id": 2, "text": "Choose Auto", "bounds": [0, 2200, 1080, 2340]}) == {
        "label": "Choose Auto",
        "bounds": [0, 2200, 1080, 2340],
    }
