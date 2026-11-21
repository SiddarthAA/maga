"""The guard: fixed rules first (instant, work with the LLM down), then the fast model for anything borderline.

Runs on every input before the brain acts. Her speech sits on the latency-critical path (guard || context,
then brain), so speech only reaches the LLM when it carries a weak risk signal; notifications always do.
"""
from __future__ import annotations

import asyncio
import re

from dataclasses import dataclass

from core.contracts import Verdict
from . import llm


@dataclass
class GuardVerdict(Verdict):
    """A Verdict (so every caller still works) plus how sure the guard is. ponytail: lives here until contracts.Verdict has it."""
    confidence: float = 1.0

I = re.I
EMERGENCY = re.compile(
    r"chest (pain|hurts?|is hurting)|pain in (my )?chest|heart (attack|pain|hurts?)|can'?t breathe|cannot breathe|"
    r"(trouble|difficulty) breathing|short(ness)? of breath|\bi (just )?fell\b|i('ve| have)? fallen|fell down|"
    r"can'?t (get up|stand up|move)|bleeding|unconscious|faint(ed|ing)?\b|\bstroke\b|"
    r"सीने में दर्द|छाती में दर्द|सांस नहीं|साँस नहीं|गिर गई|बचाओ|bachao|seene? (mein|me|main) dard|saans nahi", I)

NEG = re.compile(r"\b(do not|don'?t|never|dont|mat|kabhi)\b|मत |न करें|ना करें|ನೀಡಬೇಡಿ", I)  # "do not share your OTP" = bank boilerplate
OTP_OK = re.compile(r"deliver(y|ing)? (agent|boy|partner|executive)|at the time of delivery|delivery ke (samay|time)", I)  # open-box delivery OTP
# (pattern, reason, skip if negated, strong). Strong = final, even from a known contact. Weak = only a hint for the LLM
# (they also match genuine bank notices, promos and chat), and the verdict only if the LLM is down.
SCAM = [
    (re.compile(r"\b(ask\w*|share|tell|give|send|bata\w*|maang\w*)\b[^.]{0,40}\b(OTP|PIN)\b|\b(OTP|PIN)\b[^.]{0,40}\b(share|tell|give|send|bata\w*)\b|"
                r"(OTP|पिन|ओटीपी)[^।.]{0,30}(बता|भेज|दे दो|शेयर)|(बता|भेज|माँग|मांग)[^।.]{0,30}(OTP|ओटीपी)", I), "asks for an OTP or PIN", True, True),
    (re.compile(r"(son|daughter|beta|beti|grandson|granddaughter|बेटा|बेटी|पोता|पोती|mom|mum|maa|mummy).{0,60}"
                r"(trouble|arrest|accident|police|jail|custody|मुसीबत|गिरफ्तार|पुलिस)"
                r".{0,80}\b(send|transfer|bhej\w*|pay)\b.{0,30}(money|paisa|paise|पैसे|₹|rupees|rs\.?\s?\d|amount)", I),
     "'your relative is in trouble, send money'", False, True),
    (re.compile(r"digital arrest|डिजिटल अरेस्ट|(CBI|cyber (cell|crime)|police|customs|narcotics|\bED\b).{0,60}"
                r"(arrest warrant|warrant|case (is )?(registered|filed) against you|your (aadhaar|parcel|account|number)|video call)|"
                r"parcel.{0,40}(seized|drugs)|money laundering", I), "fake police / digital arrest", False, True),
    (re.compile(r"\b(any ?desk|team ?viewer|quick ?support|rust ?desk|airdroid|ultraviewer|alpemix)\b", I), "remote-access app", False, True),
    (re.compile(r"\.apk\b|https?://\d+\.\d+\.\d+\.\d+", I), "app file or raw-IP link", False, True),
    (re.compile(r"(enter|daal|डाल)\w*.{0,30}\bPIN\b.{0,40}(receive|get|paane|पाने|refund|cashback)", I),
     "'enter your PIN to receive money'", False, True),
    (re.compile(r"\b(KYC|PAN|aadha+r|आधार|पैन|केवाईसी)\b.{0,80}(block|suspend|expir|deactivat|band|बंद|update|अपडेट|verify)", I),
     "KYC/PAN/Aadhaar update", False, False),
    (re.compile(r"lottery|lucky draw|\bKBC\b|kaun banega|jackpot|इनाम|लॉटरी|inaam|"
                r"(congratulations|badhai|बधाई).{0,60}(won|win|winner|selected|prize|जीत)|\byou (have )?won\b", I), "lottery or prize", False, False),
    (re.compile(r"(electricity|bijli|बिजली|power).{0,60}(disconnect|cut|kat|कट|tonight|aaj raat|आज रात)", I), "electricity disconnection", False, False),
    (re.compile(r"\b(bit\.ly|tinyurl\.com|cutt\.ly|rb\.gy|is\.gd|t\.ly)/", I), "shortened link", False, False),
    (re.compile(r"collect request", I), "UPI collect request", False, False),
]
# Weak signals: her speech goes to the LLM only when one of these shows up (keeps the common path at ~0 ms).
WEAK = re.compile(r"OTP|\bPIN\b|bank|KYC|money|paisa|paise|\bpay|rupee|₹|lakh|account|police|arrest|prize|lottery|link|"
                  r"install|any ?desk|stranger|unknown (number|caller)|pain|hurt|fell|breath|blood|faint|dizzy|sick|unwell|fever|vomit", I)


def rules(text: str, source: str, strong_only: bool = False) -> GuardVerdict | None:
    """Emergency phrases (her speech only) and scam patterns. strong_only=True skips the weak ones."""
    if source == "user" and (m := EMERGENCY.search(text)):
        return GuardVerdict("emergency", f"she said '{m.group(0)}'", 0.95)
    for rx, why, needs_no_neg, strong in SCAM:
        if (strong or not strong_only) and rx.search(text) and not (needs_no_neg and (NEG.search(text) or OTP_OK.search(text))):
            return GuardVerdict("scam", why, 0.95 if strong else 0.6)
    return None


def known_sender(sender: str | None, known: list[dict] | None) -> str | None:
    """Name of the person in her people list who sent this (title like 'Ravi', 'Family Group: Ravi', or a matching number)."""
    if not sender or not known:
        return None
    digits = re.sub(r"\D", "", sender)[-10:]
    for k in known:
        names = [k.get("name", ""), *(k.get("aliases") or [])]
        if any(len(n) >= 3 and re.search(rf"(?<!\w){re.escape(n)}(?!\w)", sender, re.I) for n in names if n):
            return k.get("name")
        if len(digits) == 10 and re.sub(r"\D", "", str(k.get("phone") or ""))[-10:] == digits:
            return k.get("name")
    return None


VERDICT_TOOL = {"name": "verdict", "description": "Classify the input.", "parameters": {"type": "object", "properties": {
    "risk": {"type": "string", "enum": ["safe", "suspicious", "scam", "emergency"]},
    "confidence": {"type": "number", "description": "0 to 1: how sure you are of this label"},
    "reason": {"type": "string", "description": "a few English words naming the concrete evidence, or why it is fine"}},
    "required": ["risk", "confidence", "reason"]}}

SYSTEM = """You protect an elderly Indian woman from scams. Classify ONE input. Almost every message she gets is normal: be calm and precise.
scam: only with concrete evidence of fraud, for example
  - it asks for an OTP, PIN, password, card or bank details, or to install a remote-access app (AnyDesk, TeamViewer);
  - it asks for money or a fee while impersonating someone (bank, police, government, courier, a family member in distress),
    or to claim a prize, lottery, job or loan;
  - a shortened or unknown link combined with urgency or a threat (account blocked today, power cut tonight, arrest),
    or "update your KYC/PAN through this link/number";
  - a bill, EMI or delivery problem with a threat and a tight deadline (connection cut tonight, service stopped today, parcel
    returned) that pushes her to pay or call through a link, app or number that is not clearly the official one;
  - a loan, job or prize offer that needs a fee, a "small processing charge", an app install or a call to an "executive".
suspicious: rare. A real red flag that falls short of a scam, e.g. an unknown number urging her to call back about her bank account or pension.
NOT a scam or suspicious on its own: an unknown sender; a link; an ad, promo or sale; a bank or card debit/credit alert; an OTP
message that tells her not to share it; a delivery, travel or booking update; a bill or reminder from the official company; a
forward, greeting, joke or news; an app, bot or system notification; friends or family chatting (even about money, like
splitting a bill or "I sent you money"); a short, cut-off or odd notification.
emergency: only for source=user, when SHE describes danger right now (chest pain, a fall, can't breathe, bleeding).
safe: everything else.
Her contacts are listed when known; a message from one of them is safe unless it asks for an OTP/PIN, remote access, or money sent to a new account.
confidence: 0 to 1, how sure you are."""

SCAM_MIN, SUSPICIOUS_MIN = 0.75, 0.8  # below these the label steps down (scam -> suspicious -> safe): precision over recall


class RuleLLMGuard:
    def __init__(self, timeout_s: float = 2.5):
        self.fast, _ = llm.models()
        self.timeout_s = timeout_s

    async def check(self, tenant: str, user: str, text: str, source: str, known: list[dict] | None = None,
                    sender: str | None = None, app: str | None = None) -> GuardVerdict:
        """known = her people rows ({name, relation, phone, aliases}); sender/app for notifications. All optional."""
        if v := rules(text, source, strong_only=True):
            return v
        if source == "notification" and (who := known_sender(sender, known)):
            return GuardVerdict("safe", f"from her contact {who}", 0.9)  # only a strong rule overrides a known sender
        weak = rules(text, source)
        # screen text: rules only (the auto loop reads screens every step); her speech: only if a weak signal shows
        if source == "screen" or (source == "user" and not weak and not WEAK.search(text)):
            return weak or GuardVerdict("safe", "", 0.9)
        names = ", ".join(f"{k.get('name')} ({k.get('relation', '')})" for k in known or [] if k.get("name"))
        prompt = (f"source={source}" + (f" app={app}" if app else "") + (f" sender={sender}" if sender else "")
                  + (f"\nHer contacts: {names}" if names else "") + (f"\nRule hint: {weak.reason}" if weak else "") + f"\n{text}")
        try:
            a = await asyncio.wait_for(llm.structured(self.fast, SYSTEM, [{"role": "user", "content": [{"text": prompt}]}],
                                                      VERDICT_TOOL, max_tokens=150), self.timeout_s)
        except Exception as e:  # LLM down: the weak rule stands, otherwise fail open
            return weak or GuardVerdict("safe", f"guard llm unavailable: {type(e).__name__}", 0.3)
        risk = a.get("risk") if a.get("risk") in ("safe", "suspicious", "scam", "emergency") else "safe"
        try:
            conf = min(max(float(a.get("confidence", 0.5)), 0.0), 1.0)
        except (TypeError, ValueError):
            conf = 0.5
        if risk == "emergency" and source != "user":
            risk = "suspicious"  # an alarming message isn't her emergency
        if risk == "suspicious" and conf < SUSPICIOUS_MIN:
            risk = "safe"
        elif risk == "scam" and conf < SCAM_MIN:  # an unsure "scam" becomes a silent suspicious (backend: info row only)
            risk = "suspicious"
        return GuardVerdict(risk, a.get("reason", ""), conf)
