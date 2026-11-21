"""Screen helpers for auto and instruct modes: render the node tree for the model, and the confirmation gate.

The gate's fixed rules run first and override the model (phone-agents.md §2.3):
  handover = she must do it herself, we never tap (payment/bank apps, secure screens, UPI PIN, password fields)
  confirm  = ask her first, then tap on "yes" (pay/send/delete/book words or ₹ on the target, or the model's risk flag)
"""
from __future__ import annotations

import re

PAYMENT_PKGS = {
    "com.google.android.apps.nbu.paisa.user", "com.phonepe.app", "net.one97.paytm", "in.org.npci.upiapp",
    "com.dreamplug.androidapp", "com.sbi.upi", "com.sbi.lotusintouch", "com.csam.icici.bank.imobile",
    "com.snapwork.hdfc", "com.axis.mobile", "com.msf.kbank.mobile",
    "com.google.android.packageinstaller", "com.android.packageinstaller",  # "install this app" is a scam vector
}
CRITICAL = re.compile(
    r"\b(pay|send|transfer|confirm|place order|buy|book|checkout|subscribe|delete|remove|uninstall|clear|reset|block|"
    r"sign out|log ?out|agree|accept|allow|install|forward|request)\b|₹\s?\d|\bRs\.?\s?\d|\bINR\b|UPI|\bOTP\b|"
    r"भुगतान|भेजें|भेजो|पुष्टि|हटाएं|हटाओ|बुक|ख़रीद|खरीद|ಪಾವತಿ|ಕಳುಹಿಸಿ|ಅಳಿಸಿ", re.I)
PIN_SCREEN = re.compile(r"UPI PIN|enter (your )?PIN|ENTER \d-DIGIT|यूपीआई पिन|पिन डालें", re.I)
SECRET_FIELD = re.compile(r"password|passcode|\bPIN\b|\bOTP\b|\bCVV\b|पासवर्ड|पिन", re.I)


def label(n: dict) -> str:
    return " ".join(str(n.get(k) or "") for k in ("text", "desc", "res")).strip()


def render(screen: dict) -> str:
    """One line per node: [id] Class "text" desc="..." click (l,t,r,b). Labels capped at 80 chars."""
    lines = [f"app={screen.get('app', '?')}"]
    for n in screen.get("nodes", []):
        s = f"[{n.get('id')}] {str(n.get('cls') or '').rsplit('.', 1)[-1]}"
        if n.get("text"):
            s += f' "{str(n["text"])[:80]}"'
        if n.get("desc") and n.get("desc") != n.get("text"):
            s += f' desc="{str(n["desc"])[:80]}"'
        s += "".join(f" {f}" for f in ("clickable", "editable", "scrollable", "password") if n.get(f)).replace("clickable", "click")
        if b := n.get("bounds"):
            s += f" ({','.join(str(int(x)) for x in b)})"
        lines.append(s)
    return "\n".join(lines)


def digest(screen: dict) -> int:
    """Cheap 'did the screen change' check."""
    return hash((screen.get("app"), tuple(label(n) for n in screen.get("nodes", []))))


def node(screen: dict, node_id) -> dict | None:
    """Find a node by id, tolerating how models write it ("4", 4, "[4]", "#4")."""
    if node_id is None:
        return None
    want = str(node_id).strip("[]#n ")
    return next((n for n in screen.get("nodes", []) if str(n.get("id")).strip("[]#n ") == want), None)


def gate(act: dict, screen: dict) -> tuple[str, str] | None:
    """('handover'|'confirm', reason) or None. Fixed rules first; the model's risk flag can only add a confirm."""
    app = str(screen.get("app") or "")
    if app in PAYMENT_PKGS:
        return "handover", f"payment or banking app {app}"
    if screen.get("secure"):
        return "handover", "screen is protected from screenshots"
    if any(PIN_SCREEN.search(label(n)) for n in screen.get("nodes", [])):
        return "handover", "UPI PIN screen"
    target = node(screen, act.get("node_id")) or {}
    if act.get("action") == "type" and (target.get("password") or SECRET_FIELD.search(label(target))):
        return "handover", "password, PIN or OTP field"
    if act.get("action") in ("tap", "type") and (m := CRITICAL.search(label(target))):
        return "confirm", f"'{m.group(0)}' on the target"
    if act.get("risk") not in (None, "", "none"):
        return "confirm", f"model flagged {act['risk']}"
    return None


def flat(screen: dict | None) -> dict | None:
    """read_screen now returns every interactive window (windows:[{type, title, pip, nodes}]): one node list, with pip set
    when a picture-in-picture window is up. A plain {app, nodes} screen passes through."""
    if not screen or not screen.get("windows"):
        return screen
    nodes = list(screen.get("nodes") or [])
    seen = {str(n.get("id")) for n in nodes}
    for w in screen["windows"]:
        for n in w.get("nodes") or []:
            if str(n.get("id")) not in seen:
                nodes.append(n)
                seen.add(str(n.get("id")))
    pip = any(w.get("pip") or str(w.get("type", "")).lower() == "pip" for w in screen["windows"])
    return {**screen, "nodes": nodes, "pip": screen.get("pip") or pip}


BLOCKERS = [  # (kind, what she'd call it, words on screen); rules first, the LLM only for what these miss
    ("rating", "a 'rate your driver' sheet", re.compile(r"rate your (driver|trip|ride)|how was your (trip|ride)|rate (this|the) (ride|trip)|"
                                                       r"tip your driver|leave a tip|अपनी यात्रा को रेटिंग|रेटिंग दें", re.I)),
    ("update", "an 'update the app' prompt", re.compile(r"update (available|now|required)|new version (is )?available|अपडेट करें", re.I)),
    ("promo", "an offer popup", re.compile(r"limited[- ]time offer|special offer for you|exclusive offer|try .{1,20} free|subscribe now", re.I)),
]
DISMISS = re.compile(r"^(skip|not now|close|later|maybe later|remind me later|dismiss|no,? thanks|×|✕|x|बाद में|छोड़ें|बंद करें)$", re.I)


def blocker(screen: dict) -> tuple[str, str, dict] | None:
    """(kind, plain label, the ui_action that clears it) for a known blocker on screen, else None."""
    if screen.get("pip"):
        return "pip", "the Maps mini window", {"action": "close_pip"}
    labels = [label(n) for n in screen.get("nodes", [])]
    for kind, plain, rx in BLOCKERS:
        if any(rx.search(t) for t in labels):
            btn = next((n for n in screen.get("nodes", []) if DISMISS.match(str(n.get("text") or n.get("desc") or "").strip())), None)
            return kind, plain, ({"action": "tap", "node_id": btn["id"]} if btn else {"action": "global", "name": "back"})
    return None
