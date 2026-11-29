"""Screen helpers for auto and instruct modes: render the node tree for the model, and the confirmation gate.

The gate's fixed rules run first and override the model (phone-agents.md §2.3):
  handover = she must do it herself, we never tap (payment/bank apps, secure screens, UPI PIN, password fields)
  confirm  = ask her first, then tap on "yes" (pay/send/delete/book words or ₹ on the target, or the model's risk flag)
"""

from __future__ import annotations

import re

PAYMENT_PKGS = {
    "com.google.android.apps.nbu.paisa.user",
    "com.phonepe.app",
    "net.one97.paytm",
    "in.org.npci.upiapp",
    "com.dreamplug.androidapp",
    "com.sbi.upi",
    "com.sbi.lotusintouch",
    "com.csam.icici.bank.imobile",
    "com.snapwork.hdfc",
    "com.axis.mobile",
    "com.msf.kbank.mobile",
    "com.google.android.packageinstaller",
    "com.android.packageinstaller",  # "install this app" is a scam vector
}
CRITICAL = re.compile(
    r"\b(pay|send|transfer|confirm|place order|buy|book|checkout|subscribe|delete|remove|uninstall|clear|reset|block|"
    r"sign out|log ?out|agree|accept|allow|install|forward|request)\b|₹\s?\d|\bRs\.?\s?\d|\bINR\b|UPI|\bOTP\b|"
    r"भुगतान|भेजें|भेजो|पुष्टि|हटाएं|हटाओ|बुक|ख़रीद|खरीद|ಪಾವತಿ|ಕಳುಹಿಸಿ|ಅಳಿಸಿ",
    re.I,
)
PIN_SCREEN = re.compile(r"UPI PIN|enter (your )?PIN|ENTER \d-DIGIT|यूपीआई पिन|पिन डालें", re.I)
SECRET_FIELD = re.compile(r"password|passcode|\bPIN\b|\bOTP\b|\bCVV\b|पासवर्ड|पिन", re.I)


def label(n: dict) -> str:
    return " ".join(str(n.get(k) or "") for k in ("text", "desc", "res")).strip()


def render(screen: dict) -> str:
    """One line per node: [id] Class "text" desc="..." click (l,t,r,b). Labels capped at 80 chars."""
    lines = [
        f"app={screen.get('app', '?')}"
        + (" (keyboard open: type with action type; never tap keyboard keys)" if screen.get("keyboard") else "")
    ]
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


RIDE_PKGS = {"com.ubercab", "com.olacabs.customer", "com.rapido.passenger"}
CLEAR_OK = re.compile(r"\bclear (location |search )?(text|search|query|input)\b|^\s*clear\s*$|^\s*[×✕x]\s*$", re.I)  # a search box's ×
BOOKISH = re.compile(r"\b(book|confirm|request|choose|place order|pay|checkout|buy)\b|₹\s?\d|बुक|पुष्टि", re.I)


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
    lab = label(target)
    if (
        act.get("action") in ("tap", "type")
        and (m := CRITICAL.search(lab))
        and not (m.group(0).lower() == "clear" and CLEAR_OK.search(lab))
    ):
        return "confirm", f"'{m.group(0)}' on the target"
    if act.get("action") == "tap" and app in RIDE_PKGS and re.search(r"\bchoose\b", lab, re.I):
        return "confirm", "'Choose' in a ride app requests the ride"  # Uber's 'Choose Auto' books it
    if act.get("risk") not in (None, "", "none"):
        return "confirm", f"model flagged {act['risk']}"
    return None


IME = re.compile(r"input_?method|inputmethod|keyboard|gboard|swiftkey|com\.google\.android\.inputmethod", re.I)
CHROME = re.compile(r"(microphone|camera|location)( and \w+)? in use|^battery|wi-?fi|signal|^\d{1,2}:\d{2}$|notification", re.I)


def chrome_node(n: dict, screen: dict) -> bool:
    """A status-bar node that leaked into the app's list (the Pixel's 'microphone and location in use.' chip at [1010,0,1080,152])."""
    b = n.get("bounds") or []
    h = screen.get("h") or 2400
    return len(b) == 4 and b[3] <= 0.07 * h and bool(CHROME.search(label(n)))


def target_of(n: dict) -> dict:
    """What the app re-finds a node by if the id went stale (docs/contracts.md 'Stale ids'): its label and bounds."""
    return {"label": str(n.get("text") or n.get("desc") or ""), **({"bounds": n["bounds"]} if n.get("bounds") else {})}


def flat(screen: dict | None) -> dict | None:
    """read_screen now returns every interactive window (windows:[{type, title, pip, nodes}]): one node list, with pip set
    when a picture-in-picture window is up. A plain {app, nodes} screen passes through."""
    if not screen:
        return screen
    if not screen.get("windows"):
        return {**screen, "nodes": [n for n in screen.get("nodes") or [] if not chrome_node(n, screen)]} if screen.get("nodes") else screen
    nodes = [n for n in screen.get("nodes") or [] if not chrome_node(n, screen)]
    seen = {str(n.get("id")) for n in nodes}
    keyboard = False
    for w in screen["windows"]:
        if "systemui" in str(w.get("app") or "") and str(w.get("type", "")).lower() not in ("app", "application"):
            continue  # status bar, privacy chip, nav bar, heads-ups: never a node to render or tap (headsup() reads windows)
        if IME.search(f"{w.get('type', '')} {w.get('app', '')} {w.get('title', '')}"):
            keyboard = True  # ~40 key nodes ('q q', 'Swamy', 'Done') the model must never tap; brain types with ui_action type
            continue
        for n in w.get("nodes") or []:
            if str(n.get("id")) not in seen:
                nodes.append(n)
                seen.add(str(n.get("id")))
    pip = any(w.get("pip") or str(w.get("type", "")).lower() == "pip" for w in screen["windows"])
    return {**screen, "nodes": nodes, "pip": screen.get("pip") or pip, "keyboard": screen.get("keyboard") or keyboard}


BLOCKERS = [  # (kind, what she'd call it, words on screen); rules first, the LLM only for what these miss
    (
        "error",
        "a 'something went wrong' message",
        re.compile(
            r"something went wrong|an error occurred|oops|couldn'?t (load|connect)|"
            r"unable to (load|connect)|no internet|connection (error|lost)|please try again|"
            r"कुछ गड़बड़|दोबारा कोशिश",
            re.I,
        ),
    ),
    (
        "rating",
        "a 'rate your driver' sheet",
        re.compile(
            r"rate your (driver|trip|ride)|how was your (trip|ride)|rate (this|the) (ride|trip)|"
            r"tip your driver|leave a tip|add a tip|add a comment|leave a comment|compliment|"
            r"what (went well|could be better)|अपनी यात्रा को रेटिंग|रेटिंग दें",
            re.I,
        ),
    ),
    ("update", "an 'update the app' prompt", re.compile(r"update (available|now|required)|new version (is )?available|अपडेट करें", re.I)),
    (
        "promo",
        "an offer popup",
        re.compile(r"limited[- ]time offer|special offer for you|exclusive offer|try .{1,20} free|subscribe now", re.I),
    ),
]
DISMISS = re.compile(r"^(skip|not now|close|later|maybe later|remind me later|dismiss|no,? thanks|done|×|✕|x|बाद में|छोड़ें|बंद करें)$", re.I)
RETRY = re.compile(r"^(retry|try again|ok|okay|reload|दोबारा कोशिश करें|ठीक है)$", re.I)
HEADSUP = re.compile(r"heads.?up|notification", re.I)


def headsup(screen: dict) -> bool:
    """A heads-up notification is over the app. The status bar and navigation bar are always untitled
    com.android.systemui windows (counting the package looped forever on the Pixel, 2026-11-22 03:09), so a system
    window counts only if its title says heads-up/notification, or it carries a text card below the status bar in the
    top half of the screen (a heads-up is ~100+ px tall; status-bar icons are short, the nav bar sits at the bottom)."""
    h, w_ = screen.get("h") or 2400, screen.get("w") or 1080
    top_min = max(0.06 * h, 0)  # the status bar (152 px of 2424 on the Pixel) and its privacy chip live above this
    for w in screen.get("windows") or []:
        if str(w.get("type", "")).lower() in ("app", "application") or w.get("pip"):
            continue
        if HEADSUP.search(str(w.get("title") or "")):
            return True
        for n in (w.get("nodes") or []) if "systemui" in str(w.get("app") or "") else []:  # only the system's own cards
            b = n.get("bounds") or []
            # a heads-up card starts BELOW the status bar, is at least half the screen wide, holds text and sits in the top
            # half; never the 'microphone and location in use' chip [1010,0,1080,152], the clock or icons
            if n.get("text") and len(b) == 4 and b[1] >= top_min and b[2] - b[0] >= 0.5 * w_ and b[3] - b[1] >= 80 and b[1] < h * 0.5:
                return True
    return False


def blocker(screen: dict, attempt: int = 0) -> tuple[str, str, dict | None] | None:
    """(kind, plain label, the ui_action that clears it; None = just wait and look again) for a known blocker, else None.
    attempt (0, 1, 2) escalates: an error dialog gets Retry/OK, then back, then the app relaunched fresh."""
    if screen.get("pip"):
        return "pip", "the Maps mini window", {"action": "close_pip"}
    if headsup(screen):
        return "headsup", "a notification on top of the screen", {"action": "dismiss_notifications"} if attempt == 0 else None
    labels = [label(n) for n in screen.get("nodes", [])]
    for kind, plain, rx in BLOCKERS:
        if any(rx.search(t) for t in labels):
            text = lambda n: str(n.get("text") or n.get("desc") or "").strip()
            if kind == "error":
                btn = next((n for n in screen.get("nodes", []) if RETRY.match(text(n))), None)
                if attempt == 0 and btn:
                    return kind, plain, {"action": "tap", "node_id": btn["id"]}
                if attempt < 2:
                    return kind, plain, {"action": "global", "name": "back"}
                return kind, plain, {"action": "relaunch", "package": screen.get("app")}
            btn = next((n for n in screen.get("nodes", []) if DISMISS.match(text(n))), None)
            return kind, plain, ({"action": "tap", "node_id": btn["id"]} if btn else {"action": "global", "name": "back"})
    return None
