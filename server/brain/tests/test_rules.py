"""Fixed rules: the confirmation gate and the guard's rule layer (no network)."""
from brain.guard import rules
from brain.screen import gate

SCREEN = {"app": "com.ubercab", "nodes": [
    {"id": 1, "text": "Where to?", "cls": "android.widget.EditText", "bounds": [0, 0, 100, 100], "clickable": True},
    {"id": 2, "text": "Confirm UberGo ₹182", "cls": "android.widget.Button", "bounds": [0, 900, 1080, 1000], "clickable": True},
    {"id": 3, "text": "Password", "cls": "android.widget.EditText", "password": True},
]}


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
    scam = ["Dear customer your KYC is pending, account will be blocked today. Update: bit.ly/x1",
            "Congratulations! You have won Rs 25,00,000 in KBC lottery",
            "A man called from the bank and asked me to tell him the OTP",
            "Mom I am in trouble, police arrested me, send money urgently to this number",
            "Install AnyDesk so I can fix your account",
            "आपका बिजली कनेक्शन आज रात काट दिया जाएगा"]
    for t in scam:
        assert (v := rules(t, "notification")) and v.risk == "scam", t
    safe = ["123456 is your OTP for HDFC Bank. Do not share it with anyone.", "Call Ravi", "Put on bhajans",
            "Priya: Dadi, I got a gold star today!"]
    for t in safe:
        assert rules(t, "notification") is None, t
    assert rules("My chest hurts", "user").risk == "emergency"
    assert rules("I fell in the bathroom and can't get up", "user").risk == "emergency"
    assert rules("My chest hurts", "notification") is None  # someone else's message isn't her emergency
