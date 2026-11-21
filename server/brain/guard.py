"""The guard: fixed rules first (instant, work with the LLM down), then the fast model for anything borderline.

Runs on every input before the brain acts. Her speech sits on the latency-critical path (guard || context,
then brain), so speech only reaches the LLM when it carries a weak risk signal; notifications always do.
"""
from __future__ import annotations

import asyncio
import re

from core.contracts import Verdict
from . import llm

I = re.I
EMERGENCY = re.compile(
    r"chest (pain|hurts?|is hurting)|pain in (my )?chest|heart (attack|pain|hurts?)|can'?t breathe|cannot breathe|"
    r"(trouble|difficulty) breathing|short(ness)? of breath|\bi (just )?fell\b|i('ve| have)? fallen|fell down|"
    r"can'?t (get up|stand up|move)|bleeding|unconscious|faint(ed|ing)?\b|\bstroke\b|"
    r"सीने में दर्द|छाती में दर्द|सांस नहीं|साँस नहीं|गिर गई|बचाओ|bachao|seene? (mein|me|main) dard|saans nahi", I)

NEG = re.compile(r"\b(do not|don'?t|never|dont|mat|kabhi)\b|मत |न करें|ना करें|ನೀಡಬೇಡಿ", I)  # "do not share your OTP" = bank boilerplate
SCAM = [
    (re.compile(r"\b(ask\w*|share|tell|give|send|bata\w*|maang\w*)\b[^.]{0,40}\b(OTP|PIN)\b|\b(OTP|PIN)\b[^.]{0,40}\b(share|tell|give|send|bata\w*)\b|"
                r"(OTP|पिन|ओटीपी)[^।.]{0,30}(बता|भेज|दे दो|शेयर)|(बता|भेज|माँग|मांग)[^।.]{0,30}(OTP|ओटीपी)", I), "someone wants an OTP or PIN", True, True),
    (re.compile(r"\b(KYC|PAN|aadha+r|आधार|पैन|केवाईसी)\b.{0,80}(block|suspend|expir|deactivat|band|बंद|update|अपडेट|verify)", I),
     "fake KYC/PAN/Aadhaar update", False, False),
    (re.compile(r"lottery|lucky draw|\bKBC\b|kaun banega|jackpot|इनाम|लॉटरी|inaam|"
                r"(congratulations|badhai|बधाई).{0,60}(won|win|winner|selected|prize|जीत)|\byou (have )?won\b", I), "lottery or prize", False, False),
    (re.compile(r"(son|daughter|beta|beti|grandson|granddaughter|बेटा|बेटी|पोता|पोती|mom|mum|maa|mummy).{0,60}"
                r"(trouble|arrest|accident|police|hospital|jail|custody|मुसीबत|गिरफ्तार|पुलिस|अस्पताल)"
                r".{0,80}(money|pay|send|paisa|paise|पैसे|transfer|₹|rupees|rs\.?\s?\d)", I), "'your relative is in trouble, send money'", False, True),
    (re.compile(r"digital arrest|\bCBI\b|cyber (cell|crime) (officer|police)|parcel.{0,40}(seized|drugs|held)|narcotics|money laundering|डिजिटल अरेस्ट", I),
     "fake police / digital arrest", False, True),
    (re.compile(r"(electricity|bijli|बिजली|power).{0,60}(disconnect|cut|kat|कट|tonight|aaj raat|आज रात)", I), "fake electricity disconnection", False, False),
    (re.compile(r"\b(any ?desk|team ?viewer|quick ?support|rust ?desk|airdroid|ultraviewer|alpemix)\b|screen ?shar(e|ing)", I),
     "remote-access app", False, True),
    (re.compile(r"\.apk\b|https?://\d+\.\d+\.\d+\.\d+|\b(bit\.ly|tinyurl\.com|cutt\.ly|rb\.gy|is\.gd|t\.ly)/", I), "suspicious link or app file", False, True),
    (re.compile(r"(enter|daal|डाल)\w*.{0,30}\bPIN\b.{0,40}(receive|get|paane|पाने|refund|cashback)|collect request", I),
     "'enter your PIN to receive money'", False, True),
]
# Weak signals: her speech goes to the LLM only when one of these shows up (keeps the common path at ~0 ms).
WEAK = re.compile(r"OTP|\bPIN\b|bank|KYC|money|paisa|paise|\bpay|rupee|₹|lakh|account|police|arrest|prize|lottery|link|"
                  r"install|any ?desk|stranger|unknown (number|caller)|pain|hurt|fell|breath|blood|faint|dizzy|sick|unwell|fever|vomit", I)


def rules(text: str, source: str, strong_only: bool = False) -> Verdict | None:
    """Emergency phrases (her speech only) and scam patterns. Strong patterns are final; weak ones (KYC, lottery,
    electricity) also match real bank notices and chat, so with the LLM up they are only a hint (strong_only=True skips them)."""
    if source == "user" and (m := EMERGENCY.search(text)):
        return Verdict("emergency", f"she said '{m.group(0)}'")
    for rx, why, needs_no_neg, strong in SCAM:
        if (strong or not strong_only) and rx.search(text) and not (needs_no_neg and NEG.search(text)):
            return Verdict("scam", why)
    return None


VERDICT_TOOL = {"name": "verdict", "description": "Classify the input.", "parameters": {"type": "object", "properties": {
    "risk": {"type": "string", "enum": ["safe", "suspicious", "scam", "emergency"]},
    "reason": {"type": "string", "description": "a few English words"}}, "required": ["risk", "reason"]}}

SYSTEM = """You protect an elderly Indian woman who lives alone. Classify one input.
- scam: tries to get money, an OTP/PIN/password, bank or personal details, an app install or a click through deception or
  pressure: fake prizes or lottery wins, fake authority (bank, police, customs, courier, electricity board) with a threat and a
  deadline, "update KYC/PAN via this link or number", fees for jobs or loans, urgent money for a "relative".
- suspicious: pushes her to act now (pay, click a link that isn't the company's official site, call an unknown number, share
  details) but isn't clearly a scam.
- emergency: SHE says something that sounds like a medical emergency or danger right now (chest pain, a fall, can't breathe, bleeding).
- safe: informational or personal messages that ask for none of that: genuine OTP and transaction alerts (even with "do not
  share"), KYC reminders that say to visit the branch or use the official app, "KYC updated successfully", bills, EMI and
  maintenance notices, offers and ads from known companies on their official sites, family and friends chatting (even about a
  lottery or a sale), and ordinary health questions.
Source tells you where it came from: user = her own words (translated to English), notification = a message she received, screen = text on her screen."""


class RuleLLMGuard:
    def __init__(self, timeout_s: float = 2.5):
        self.fast, _ = llm.models()
        self.timeout_s = timeout_s

    async def check(self, tenant: str, user: str, text: str, source: str) -> Verdict:
        if v := rules(text, source, strong_only=True):
            return v
        weak = rules(text, source)
        # screen text: rules only (the auto loop reads screens every step); her speech: only if a weak signal shows
        if source == "screen" or (source == "user" and not weak and not WEAK.search(text)):
            return weak or Verdict("safe")
        try:
            a = await asyncio.wait_for(llm.structured(self.fast, SYSTEM, [{"role": "user", "content": [
                {"text": f"source={source}\n{text}"}]}], VERDICT_TOOL, max_tokens=120), self.timeout_s)
        except Exception as e:  # LLM down: the weak rule stands, otherwise fail open
            return weak or Verdict("safe", f"guard llm unavailable: {type(e).__name__}")
        risk = a.get("risk") if a.get("risk") in ("safe", "suspicious", "scam", "emergency") else "safe"
        if risk == "emergency" and source != "user":
            risk = "suspicious"  # an alarming message isn't her emergency
        return Verdict(risk, a.get("reason", ""))
