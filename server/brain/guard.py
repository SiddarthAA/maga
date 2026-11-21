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
                r"(OTP|पिन|ओटीपी)[^।.]{0,30}(बता|भेज|दे दो|शेयर)|(बता|भेज|माँग|मांग)[^।.]{0,30}(OTP|ओटीपी)", I), "someone wants an OTP or PIN", True),
    (re.compile(r"\b(KYC|PAN|aadha+r|आधार|पैन|केवाईसी)\b.{0,80}(block|suspend|expir|deactivat|band|बंद|update|अपडेट|verify)", I),
     "fake KYC/PAN/Aadhaar update", False),
    (re.compile(r"lottery|lucky draw|\bKBC\b|kaun banega|jackpot|इनाम|लॉटरी|inaam|"
                r"(congratulations|badhai|बधाई).{0,60}(won|win|winner|selected|prize|जीत)|\byou (have )?won\b", I), "lottery or prize", False),
    (re.compile(r"(son|daughter|beta|beti|grandson|granddaughter|बेटा|बेटी|पोता|पोती|mom|mum|maa|mummy).{0,60}"
                r"(trouble|arrest|accident|police|hospital|jail|custody|मुसीबत|गिरफ्तार|पुलिस|अस्पताल)"
                r".{0,80}(money|pay|send|paisa|paise|पैसे|transfer|₹|rupees|rs\.?\s?\d)", I), "'your relative is in trouble, send money'", False),
    (re.compile(r"digital arrest|\bCBI\b|cyber (cell|crime) (officer|police)|parcel.{0,40}(seized|drugs|held)|narcotics|money laundering|डिजिटल अरेस्ट", I),
     "fake police / digital arrest", False),
    (re.compile(r"(electricity|bijli|बिजली|power).{0,60}(disconnect|cut|kat|कट|tonight|aaj raat|आज रात)", I), "fake electricity disconnection", False),
    (re.compile(r"\b(any ?desk|team ?viewer|quick ?support|rust ?desk|airdroid|ultraviewer|alpemix)\b|screen ?shar(e|ing)", I),
     "remote-access app", False),
    (re.compile(r"\.apk\b|https?://\d+\.\d+\.\d+\.\d+|\b(bit\.ly|tinyurl\.com|cutt\.ly|rb\.gy|is\.gd|t\.ly)/", I), "suspicious link or app file", False),
    (re.compile(r"(enter|daal|डाल)\w*.{0,30}\bPIN\b.{0,40}(receive|get|paane|पाने|refund|cashback)|collect request", I),
     "'enter your PIN to receive money'", False),
]
# Weak signals: her speech goes to the LLM only when one of these shows up (keeps the common path at ~0 ms).
WEAK = re.compile(r"OTP|\bPIN\b|bank|KYC|money|paisa|paise|\bpay|rupee|₹|lakh|account|police|arrest|prize|lottery|link|"
                  r"install|any ?desk|stranger|unknown (number|caller)|pain|hurt|fell|breath|blood|faint|dizzy|sick|unwell|fever|vomit", I)


def rules(text: str, source: str) -> Verdict | None:
    if source == "user" and (m := EMERGENCY.search(text)):
        return Verdict("emergency", f"she said '{m.group(0)}'")
    for rx, why, needs_no_neg in SCAM:
        if rx.search(text) and not (needs_no_neg and NEG.search(text)):
            return Verdict("scam", why)
    return None


VERDICT_TOOL = {"name": "verdict", "description": "Classify the input.", "parameters": {"type": "object", "properties": {
    "risk": {"type": "string", "enum": ["safe", "suspicious", "scam", "emergency"]},
    "reason": {"type": "string", "description": "a few English words"}}, "required": ["risk", "reason"]}}

SYSTEM = """You protect an elderly Indian woman who lives alone. Classify one input.
- scam: asks for OTP/PIN/passwords/KYC/remote-access apps, fake prizes, threats (arrest, disconnection), urgent money for a "relative".
- suspicious: unknown sender pushing money, links or urgency, but not clearly a scam.
- emergency: SHE says something that sounds like a medical emergency or danger right now (chest pain, a fall, can't breathe, bleeding).
- safe: everything else, including normal bank OTP messages that say "do not share", family chat, and ordinary health questions.
Source tells you where it came from: user = her own words (translated to English), notification = a message she received, screen = text on her screen."""


class RuleLLMGuard:
    def __init__(self, timeout_s: float = 2.5):
        self.fast, _ = llm.models()
        self.timeout_s = timeout_s

    async def check(self, tenant: str, user: str, text: str, source: str) -> Verdict:
        if v := rules(text, source):
            return v
        # screen text: rules only (the auto loop reads screens every step); her speech: only if a weak signal shows
        if source == "screen" or (source == "user" and not WEAK.search(text)):
            return Verdict("safe")
        try:
            a = await asyncio.wait_for(llm.structured(self.fast, SYSTEM, [{"role": "user", "content": [
                {"text": f"source={source}\n{text}"}]}], VERDICT_TOOL, max_tokens=120), self.timeout_s)
        except Exception as e:  # fail open: the rules already passed
            return Verdict("safe", f"guard llm unavailable: {type(e).__name__}")
        risk = a.get("risk") if a.get("risk") in ("safe", "suspicious", "scam", "emergency") else "safe"
        if risk == "emergency" and source != "user":
            risk = "suspicious"  # an alarming message isn't her emergency
        return Verdict(risk, a.get("reason", ""))
