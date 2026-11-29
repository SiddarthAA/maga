"""Experts that pick or plan instead of answering from a knowledge base (cards with `runtime:`, DECISION 47).

youtube:   {video_id, title, url, channel, duration, why, query, category, candidates, answer, citations, risk, ms}
groceries: {app, package, items: [{item, qty}], plan: [{tool, args}], stop_at, answer, risk, ms}
ride:      {answer, spoken, citations, risk, plan: {app, package, pickup, drop, place, vehicle, est_fare?, steps: [str]}, ms}
           (est_fare only when the distance is known; else plan.fare_from_app = true)
"""

from __future__ import annotations

import asyncio
import json
import math
import re
import statistics
import time
from datetime import datetime
from functools import lru_cache

from .runtime import REPO, _mine, as_speaker, demo_ok, hindi_time, household, profile_meta, to_devanagari

DEVA = re.compile(r"[ऀ-ॿ]")
WORD = re.compile(r"[\wऀ-ॿ]+")
HINGLISH = {
    "lagao",
    "laga",
    "sunao",
    "dikhao",
    "chalao",
    "koi",
    "mujhe",
    "kuch",
    "gaana",
    "gana",
    "bhajan",
    "khabar",
    "samachar",
    "banana",
    "kaise",
    "mangwa",
    "mangao",
    "mangwao",
    "chahiye",
    "wala",
    "wali",
    "karo",
    "liye",
    "jana",
    "jaana",
    "chalna",
    "paas",
    "bulao",
    "bula",
    "ke",
}
STOP = {
    "likes",
    "like",
    "watches",
    "watch",
    "cooks",
    "from",
    "listens",
    "enjoys",
    "by",
    "and",
    "sung",
    "on",
    "in",
    "the",
    "evening",
    "morning",
    "videos",
    "video",
    "her",
    "his",
    "she",
    "he",
    "preference",
    "text",
    "especially",
    "old",
}


def _hindi(text: str, lang: str | None) -> bool:
    if lang:
        return lang.lower().startswith("hi")
    return bool(DEVA.search(text)) or bool(HINGLISH & set(WORD.findall(text.lower())))


# --- youtube -------------------------------------------------------------------


@lru_cache(maxsize=256)
def _search(query: str, bucket: int) -> tuple:
    import yt_dlp

    with yt_dlp.YoutubeDL({"extract_flat": True, "quiet": True, "skip_download": True, "noprogress": True}) as y:
        return tuple(y.extract_info(f"ytsearch8:{query}", download=False).get("entries") or [])


def search(query: str) -> tuple:
    """yt-dlp flat search (metadata only, ~1 s), cached for 30 min per query."""
    return _search(query, int(time.time() // 1800))


def category(card: dict, text: str) -> str | None:
    t = text.lower()
    return next((c for c, v in (card.get("categories") or {}).items() if any(w in t for w in v["words"])), None)


def build_query(card: dict, request: str, prefs: list[str]) -> str:
    """Her words minus filler; a bare 'play a bhajan' borrows her matching preference ('Anuradha Paudwal bhajans')."""
    filler = set(card.get("filler") or [])
    toks = [t for t in WORD.findall(request.lower()) if t not in filler]
    cat = category(card, request)
    words = set((card.get("categories") or {}).get(cat, {}).get("words", [])) if cat else set()
    if cat and all(t in words for t in toks):  # generic request
        hit = next((p for p in prefs if category(card, p) == cat), None)
        if hit:
            return " ".join(w for w in WORD.findall(hit) if w.lower() not in STOP)
    return " ".join(toks) or request


def rank(card: dict, entries, request: str, prefs: list[str], hindi: bool, cat: str | None = None, exclude: set | None = None):
    cat = cat or category(card, request)
    spec = (card.get("categories") or {}).get(cat, {})
    exclude = exclude or set()
    lo, hi_ = spec.get("duration", [60, 3600])
    want_live = bool(re.search(r"\blive\b|लाइव|abhi|अभी", request.lower()))
    pref_toks = {w.lower() for p in prefs for w in WORD.findall(p) if len(w) > 3 and w.lower() not in STOP}
    out = []
    for i, e in enumerate(entries):
        if not e.get("id") or e.get("ie_key", "Youtube") != "Youtube" or len(e["id"]) != 11 or e["id"] in exclude:
            continue  # channels / playlists / what she just heard
        title, chan, dur = e.get("title") or "", e.get("channel") or e.get("uploader") or "", e.get("duration")
        live = e.get("live_status") == "is_live"
        s, why = -0.2 * i, []
        if hindi and (DEVA.search(title) or "hindi" in title.lower()):
            s += 2
            why.append("Hindi")
        elif not hindi and not DEVA.search(title):
            s += 1
        hits = sorted({w for w in WORD.findall((title + " " + chan).lower()) if w in pref_toks})
        if hits:
            s += min(3, 1.5 * len(hits))
            why.append("matches what she likes: " + ", ".join(hits[:3]))
        if live:
            s += 2 if want_live else (0 if spec.get("live_ok") else -2)
            why.append("live")
        elif dur is None or dur < 60 or "#shorts" in title.lower():
            s -= 3
        elif lo <= dur <= hi_:
            s += 1
            why.append(f"{round(dur / 60)} min")
        elif dur > 3600:
            s -= 2
        if re.search(r"lo-?fi|slowed|reverb|remix|\b8d\b|\bdj\b|mashup", title.lower()):  # not what an elder means
            s -= 3
        if cat:  # stay in the genre she asked for: a bhajan is followed by a bhajan, never a wedding song
            text = f"{title} {chan}"
            if _has(text, spec.get("avoid") or []):
                continue  # never offered, not even as a candidate
            if _has(text, spec.get("words") or []):
                s += 2
        views = e.get("view_count") or 0
        if views:
            s += min(3, math.log10(views) / 3)
            why.append(
                f"{views / 1e9:.1f}B views" if views >= 1e9 else f"{views / 1e6:.1f}M views" if views >= 1e6 else f"{views // 1000}k views"
            )
        out.append((s, e, why))
    return sorted(out, key=lambda x: -x[0])


YT_ID = re.compile(r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/|live/)|youtu\.be/)([\w-]{11})")
AGAIN = [
    "again",
    "that one",
    "same one",
    "same bhajan",
    "same song",
    "phir se",
    "fir se",
    "wahi",
    "फिर से",
    "वही वाला",
    "वही गाना",
    "वही भजन",
    "दोबारा",
    "dobara",
]


async def youtube(
    card: dict, request: str, tenant=None, user=None, lang=None, speaker: str = "son", origin: str = "parent", ctx: dict | None = None
) -> dict:
    t0 = time.perf_counter()
    who = (user or "her").capitalize()
    if m := YT_ID.search(request):  # the son sent a link: play exactly that
        vid = m.group(1)
        url = f"https://www.youtube.com/watch?v={vid}"
        try:
            import httpx

            meta = (
                await asyncio.to_thread(httpx.get, "https://www.youtube.com/oembed", params={"url": url, "format": "json"}, timeout=5)
            ).json()
        except Exception:
            meta = {}
        title, chan = meta.get("title") or vid, meta.get("author_name") or ""
        return {
            "video_id": vid,
            "title": title,
            "url": url,
            "channel": chan,
            "duration": None,
            "why": "the link sent",
            "query": None,
            "category": None,
            "candidates": [],
            "origin": origin,
            "answer": f"Playing '{title}' on {who}'s phone." if origin == "family" else f"{title} ({chan})",
            "spoken": title,
            "citations": [{"n": 1, "title": title, "url": url}],
            "risk": "safe",
            "ms": {"total": round((time.perf_counter() - t0) * 1000)},
        }
    rows = await _mine(card, request, tenant, user)
    played = list((ctx or {}).get("played") or []) + [m.group(1) for r in rows for m in re.finditer(r"played '([^']+)' on YouTube", r)]
    prefs = played + rows
    hindi = _hindi(request, lang) or (lang is None and any("hindi" in p.lower() for p in prefs)) or origin == "family"
    again = _has(request, AGAIN)
    q = played[0] if again and played else build_query(card, request, prefs)
    if again and not played:  # 'that one again' with no history: ask, don't guess
        return {
            "video_id": None,
            "title": None,
            "url": None,
            "channel": None,
            "why": "nothing played before",
            "query": None,
            "category": None,
            "candidates": [],
            "origin": origin,
            "citations": [],
            "risk": "safe",
            "answer": (
                f"I don't know what {who} played last. Which video?"
                if origin == "family"
                else as_speaker("कौन-सा वाला? नाम बता दीजिए, मैं लगा देता हूँ।", speaker)
                if _hindi(request, lang)
                else "Which one? Tell me the name and I'll play it."
            ),
            "spoken": None,
            "ms": {"total": round((time.perf_counter() - t0) * 1000)},
        }
    ctx = ctx or {}
    exclude = set(ctx.get("exclude") or [])
    cat = ctx.get("category") or category(card, request)
    queries = [q]
    if exclude and cat:  # 'कोई और लगाओ': same genre from her preferences, not just the last title again
        queries.append(build_query(card, (card.get("categories") or {}).get(cat, {}).get("query") or cat, prefs))
    found = await asyncio.gather(*(asyncio.to_thread(search, x) for x in dict.fromkeys(queries)))
    entries = list({e.get("id"): e for es in found for e in es}.values())
    ranked = rank(card, entries, request, prefs, hindi, cat, exclude)
    ms = {"total": round((time.perf_counter() - t0) * 1000)}
    if not ranked:
        return {"video_id": None, "answer": "", "why": f"no results for {q!r}", "query": q, "risk": "safe", "citations": [], "ms": ms}
    _, e, why = ranked[0]
    url = f"https://www.youtube.com/watch?v={e['id']}"
    title, chan = e.get("title") or "", e.get("channel") or e.get("uploader") or ""
    if again:
        why.insert(0, "played before")
    return {
        "video_id": e["id"],
        "title": title,
        "url": url,
        "channel": chan,
        "duration": e.get("duration"),
        "why": "; ".join(why),
        "query": q,
        "category": cat,
        "origin": origin,
        "candidates": [{"video_id": c["id"], "title": c.get("title"), "channel": c.get("channel")} for _, c, _ in ranked[1:4]],
        "answer": (
            f"Playing '{title}'" + (f" ({chan})" if chan else "") + f" on {who}'s phone."
            if origin == "family"
            else title + (f" ({chan})" if chan else "")
        ),
        "spoken": title,
        "citations": [{"n": 1, "title": title, "url": url}],
        "risk": "safe",
        "ms": ms,
    }


# --- groceries -----------------------------------------------------------------


def usual(card: dict, tenant: str | None, user: str | None) -> list[dict]:
    """The card's file rows for this user, only for the tenant that file belongs to."""
    out = []
    if not demo_ok(card, tenant):
        return out
    for f in (card.get("sources") or {}).get("user_files") or []:
        if f.endswith(".json"):
            out += json.loads((REPO / f).read_text()).get(user or "", [])
    return out


NUM = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "ek": 1,
    "do": 2,
    "teen": 3,
    "char": 4,
    "paanch": 5,
    "एक": 1,
    "दो": 2,
    "तीन": 3,
    "चार": 4,
    "पाँच": 5,
    "पांच": 5,
}
G_FILLER = {
    "order",
    "please",
    "her",
    "his",
    "usual",
    "regular",
    "the",
    "and",
    "some",
    "get",
    "for",
    "amma",
    "appa",
    "me",
    "my",
    "on",
    "from",
    "buy",
    "also",
    "a",
    "an",
    "of",
    "packet",
    "packets",
    "litre",
    "liter",
    "litres",
    "kg",
    "x",
    "और",
    "भी",
    "मंगवा",
    "मँगवा",
    "मंगवाओ",
    "दो",
    "दीजिए",
    "मुझे",
    "चाहिए",
    "का",
    "की",
    "के",
    "वाला",
    "वाली",
    "सामान",
    "रोज़",
    "हमेशा",
    "mangwa",
    "mangao",
    "do",
    "aur",
    "bhi",
    "chahiye",
    "wala",
    "saman",
    "now",
    "today",
    "blinkit",
    "zepto",
    "ब्लिंकिट",
    "ज़ेप्टो",
    "से",
    "se",
    "pe",
    "पर",
    "groceries",
    "grocery",
    "kirana",
}


def _qty(req: str, at: int) -> int | None:
    """A number just before an item word ('2 litre milk', 'दो दूध', 'three bread')."""
    for t in reversed(WORD.findall(req[:at].lower())[-2:]):
        if t.isdigit():
            return int(t)
        if t in NUM:
            return NUM[t]
        if t in ("और", "and", "aur", "or", "या"):  # the number belongs to the item before
            return None
    return None


async def groceries(
    card: dict, request: str, tenant=None, user=None, lang=None, speaker: str = "son", origin: str = "parent", ctx: dict | None = None
) -> dict:
    """Her items (named ones with quantities, or her usual list), new items flagged, a spend-limit check, and an
    auto-mode plan that stops at payment. No real ordering."""
    t0 = time.perf_counter()
    ctx, family = ctx or {}, origin == "family"
    her_hi, req_hi = _for(origin, request, lang)
    who = (user or "her").capitalize()
    demo = (card.get("demo_settings") or {}) if demo_ok(card, tenant) else {}
    limit = ctx.get("spend_limit", demo.get("spend_limit"))
    req = request.lower()
    items = usual(card, tenant, user)
    named, used = [], set()
    for i in items:
        for a in sorted(i.get("aliases", []) + [i["item"].lower()], key=len, reverse=True):
            pos = (
                req.find(a.lower())
                if not a.isascii()
                else next((m.start() for m in re.finditer(rf"(?<!\w){re.escape(a.lower())}(?!\w)", req)), -1)
            )
            if pos >= 0:
                named.append(dict(i, qty=_qty(req, pos) or i.get("qty", 1)))
                used |= {w for x in i.get("aliases", []) for w in WORD.findall(x.lower())}
                break
    # words left over are an item she doesn't usually buy ('atta'): added, flagged as new
    left = [
        t
        for t in WORD.findall(req)
        if t not in G_FILLER
        and t not in used
        and t not in NUM
        and not t.isdigit()
        and not any(t in WORD.findall(x.lower()) for i in items for x in i.get("aliases", []) + [i["item"]])
    ]
    extra = [{"item": " ".join(left), "qty": 1, "new": True}] if left and (named or not _has(request, ["usual", "सामान", "saman"])) else []
    if not named and not extra:
        named = [dict(i) for i in items]  # 'the usual' / 'रोज़ का सामान'
    order = named + extra
    apps = card.get("apps") or {}
    app = next((a for a in apps if a in req), card.get("default_app") or next(iter(apps), ""))
    pkg = apps.get(app, "")
    total = sum(i.get("price", 0) * i.get("qty", 1) for i in order)
    over = bool(limit and total > limit)
    notes = [f"'{e['item']}' isn't on {who}'s usual list" for e in extra] + (
        [f"about ₹{total}, over {who}'s ₹{limit} limit" if over else ""] if limit and total else []
    )
    notes = [n for n in notes if n]
    if tenant and user:  # her household preferences that mention one of these items ('prefers Amul milk')
        pack = await household(tenant, user, request, 300)
        alias = {a for i in items for a in i.get("aliases", [])}
        notes += [x.text for x in pack.items if x.kind == "preference" and any(a in x.text.lower() for a in alias)]
    plan = [{"tool": "open_app", "args": {"package": pkg}}]
    plan += [
        {
            "tool": "ui_task",
            "args": {
                "goal": f"search '{i['item']}', add {i.get('qty', 1)} to the cart"
                + (" (new item: pick the most common pack)" if i.get("new") else "")
            },
        }
        for i in order
    ]
    plan += [
        {"tool": "ui_task", "args": {"goal": "open the cart; read out each item, quantity and the total"}},
        {
            "tool": "confirm",
            "args": {"question": "Order these? Payment needs a yes.", "kind": "payment", "approver": "ravi" if family else "her"},
        },
    ]
    lst = ", ".join(f"{i.get('qty', 1)} x {i['item']}" for i in order)
    if not order:
        her = (
            "क्या-क्या मँगवाना है? बता दीजिए, फिर मैं ऑर्डर तैयार करता हूँ।"
            if her_hi
            else "What would you like me to order? Tell me the items and I'll get the cart ready."
        )
        son = f"{who} has no usual grocery list yet. Which items?"
    else:
        her = (
            f"{app.capitalize()} पर ये मँगवा रहा हूँ: {lst}।" + (" पेमेंट से पहले आपसे पूछूँगा।" if not family else "")
            if her_hi
            else f"Ordering on {app.capitalize()}: {lst}." + (" I'll stop before payment so you can confirm." if not family else "")
        )
        son = (
            f"Ordering for {who} on {app.capitalize()}: {lst}"
            + (f" (about ₹{total})" if total else "")
            + (". " + "; ".join(n[0].upper() + n[1:] for n in notes) if notes else "")
            + ". I'll wait for your OK at Pay."
        )
    her = as_speaker(her, speaker)
    return {
        "app": app,
        "package": pkg,
        "items": [{k: i[k] for k in ("item", "qty", "new") if k in i} for i in order],
        "plan": plan,
        "stop_at": "payment",
        "notes": notes,
        "est_total": total or None,
        "over_limit": over,
        "answer": son
        if family
        else (
            her
            if not over
            else her
            + (
                f" ₹{total} आपकी ₹{limit} की सीमा से ज़्यादा है, रवि से पूछ लूँगा।"
                if her_hi
                else f" That's about ₹{total}, over your ₹{limit} limit, so I'll check with Ravi."
            )
        ),
        "spoken": her,
        "origin": origin,
        "citations": [],
        "risk": "caution",
        "ms": {"total": round((time.perf_counter() - t0) * 1000)},
    }


# --- ride ----------------------------------------------------------------------


def _words(text: str) -> set[str]:
    return set(WORD.findall(text.lower()))


def _has(text: str, words) -> bool:
    """Whole words for Latin ('ola' not in 'cola'), substring for Devanagari (matras split \\w)."""
    t, toks = text.lower(), _words(text)
    return any((w.lower() in toks or (" " in w and w.lower() in t)) if w.isascii() else w in t for w in words)


async def places(card: dict, request: str, tenant=None, user=None) -> list[dict]:
    """Her saved places: her profile's kind 'place' ({name, address, aliases, lat?, lng?}), else the card's file,
    which only the demo tenant sees. No places -> [] and the plan asks her where."""
    if tenant and user:
        rows = [
            {
                "name": str(m["name"]),
                "address": str(m.get("address") or ""),
                "hi": m.get("hi"),
                "aliases": [str(a) for a in m.get("aliases") or []],
                **{k: float(m[k]) for k in ("lat", "lng") if m.get(k) not in (None, "")},
            }
            for m in await profile_meta(tenant, user, "place")
            if m.get("name")
        ]
        if rows:
            return rows
    return usual(card, tenant, user)


THERE = ["there", "that place", "वहाँ", "वहां", "उधर", "wahan", "wahaan", "udhar", "vahan"]
_DEST = [
    re.compile(p, re.I)
    for p in (
        r"\b(?:to|till|until|upto|up to)\s+(?:the\s+)?(.+?)(?:\s+(?:please|now|right now|today|by|at \d|in the)\b|[,.?!]|$)",
        r"(.+?)\s+(?:के लिए|के लिये|तक|जाना है|जाना हैं|चलना है|ले चलो|जाना|चलो|पर जाना)",
        r"(.+?)\s+(?:ke liye|ke liyе|tak|jaana hai|jana hai|chalna hai|le chalo|jaana|jana|chalo)\b",
    )
]
_DROP_FILLER = set(
    """book get call order please a an the cab auto taxi car ride uber ola rapido mini go for amma appa her him me
my to now मुझे आज अभी एक ऑटो कैब टैक्सी गाड़ी उबर ओला रैपिडो बुला दो दीजिए बुक करो कर कराओ करवा mujhe aaj abhi ek
gaadi gadi bula do karo kar karwa se से""".split()
)


def free_drop(request: str) -> str | None:
    """The place she named when it isn't a saved one ('Phoenix Mall', 'express train Mandi'), as she said it."""
    for rx in _DEST:
        if m := rx.search(request.strip()):
            words = [w for w in m.group(1).split() if w.lower().strip(",.?!") not in _DROP_FILLER]
            if words:
                return " ".join(words).strip(" ,.?!")
    return None


def _ranked_places(request: str, rows: list[dict]) -> list[tuple[int, dict]]:
    def score(p):
        # each alias she said counts ('hanuman mandir' beats 'mandir'); 'घर' is generic, so home counts half
        hits = sum(_has(request, [a]) for a in p.get("aliases") or [])
        if hits:
            return hits * (1 if p["name"].lower() == "home" else 2)
        return int(_has(request, [w for w in _words(p["name"]) if len(w) > 3]))

    return sorted(((score(p), p) for p in rows), key=lambda x: -x[0])


def match_place(request: str, rows: list[dict]) -> dict | None:
    r = _ranked_places(request, rows)
    return r[0][1] if r and r[0][0] > 0 and (len(r) == 1 or r[1][0] < r[0][0]) else None


def _km(a: dict, b: dict) -> float | None:
    if all(k in x for x in (a, b) for k in ("lat", "lng")):
        dlat, dlng = math.radians(b["lat"] - a["lat"]), math.radians(b["lng"] - a["lng"])
        h = math.sin(dlat / 2) ** 2 + math.cos(math.radians(a["lat"])) * math.cos(math.radians(b["lat"])) * math.sin(dlng / 2) ** 2
        return 6371 * 2 * math.asin(math.sqrt(h)) * 1.3  # road distance ~1.3x straight line
    return b.get("km_from_home")


def uber_deeplink(place: dict) -> str:
    """docs/contracts.md 'Phone polish': Uber with pickup = her location and the saved place as the drop (needs lat/lng)."""
    from urllib.parse import urlencode

    return "uber://?" + urlencode(
        [
            ("action", "setPickup"),
            ("pickup", "my_location"),
            ("dropoff[latitude]", place["lat"]),
            ("dropoff[longitude]", place["lng"]),
            ("dropoff[nickname]", place["name"]),
            ("dropoff[formatted_address]", place.get("address") or place["name"]),
        ]
    )


def _for(origin: str, request: str, lang) -> tuple[bool, bool]:
    """(her line in Hindi?, requester's line in Hindi?). From the son's dashboard (origin family) he reads plain
    English and her line defaults to Hindi; from her voice both follow her language."""
    if origin == "family":
        return (lang or "hi").lower().startswith("hi"), False
    h = _hindi(request, lang)
    return h, h


async def ride(
    card: dict,
    request: str,
    tenant=None,
    user=None,
    lang=None,
    hour: int | None = None,
    speaker: str = "son",
    origin: str = "parent",
    ctx: dict | None = None,
) -> dict:
    t0 = time.perf_counter()
    ctx, family = ctx or {}, origin == "family"
    her_hi, req_hi = _for(origin, request, lang)
    who = (user or "her").capitalize()
    g = card.get("guardrails") or {}
    demo = (card.get("demo_settings") or {}) if demo_ok(card, tenant) else {}
    installed = ctx.get("installed_apps", demo.get("installed_apps"))  # None = unknown: any app
    limit = ctx.get("spend_limit", demo.get("spend_limit"))
    apps = card["apps"]
    asked = next((a for a, v in apps.items() if _has(request, v["words"])), None)
    have = [a for a, v in apps.items() if installed is None or v["package"] in installed]
    app = asked if asked in have else card["default_app"] if card["default_app"] in have else (have[0] if have else None)
    notes = [f"{asked.capitalize()} isn't on {who}'s phone, so {app.capitalize()} instead"] if asked and app and asked != app else []
    ms = lambda: {"total": round((time.perf_counter() - t0) * 1000)}  # noqa: E731

    def out(her: str, son: str, risk: str, plan: dict) -> dict:
        her = as_speaker(her, speaker)
        # a question to her (where? which one? ठीक है?): brain opens a listening window
        ask = her.rstrip().endswith("?") or bool(plan.get("confirm")) or "कहाँ जाना है" in her
        return {
            "answer": son if family else her,
            "spoken": her,
            "citations": [],
            "risk": risk,
            "origin": origin,
            "expects_reply": ask,
            "plan": plan,
            "ms": ms(),
        }

    base = {
        "app": app,
        "package": apps[app]["package"] if app else None,
        "pickup": "current location",
        "drop": None,
        "place": None,
        "vehicle": None,
        "choices": [],
        "notes": notes,
    }
    if _has(request, g.get("red_flags") or []):
        return out(
            "मैं अभी आपकी लाइव राइड परिवार के साथ शेयर कर रहा हूँ। ख़तरा लगे तो तुरंत 112 पर कॉल कीजिए।"
            if her_hi
            else "I'm sharing your live ride with the family now. If you feel in danger, call 112 right away.",
            f"{who} may be unsafe in a ride: sharing her live ride with you now; she was told to call 112.",
            "emergency",
            dict(
                base,
                steps=[
                    "alert_family(severity=critical): share her live ride with Ravi now",
                    "Tell her calmly to call 112 if she is in danger, and stay on the line",
                ],
            ),
        )
    if app is None:
        return out(
            "आपके फ़ोन में कोई राइड ऐप नहीं है। रवि से उबर डलवा लेते हैं।"
            if her_hi
            else "There's no ride app on your phone yet. Let's ask Ravi to install Uber.",
            f"No ride app (Uber, Ola, Rapido) is installed on {who}'s phone. Install one, then ask again.",
            "caution",
            dict(base, steps=["No ride app installed: ask Ravi to install Uber"]),
        )
    hour = time.localtime().tm_hour if hour is None else hour
    late, early = card.get("night", [20, 6])
    night = hour >= late or hour < early
    veh = next((v for v, spec in card["vehicles"].items() if _has(request, spec["words"])), None)
    comfort = _has(request, card.get("comfort") or []) or any(
        w in request.lower() for w in card.get("comfort") or [] if w.isascii() and len(w) > 4
    )  # 'tired', 'raining'
    veh = "mini" if night or comfort else (veh or "auto")
    rows = ctx.get("places") or await places(card, request, tenant, user)
    # 'there' / 'वहाँ' = the place brain resolved (the last Maps place), else a saved place, else what she named
    there = ctx.get("destination") if _has(request, THERE) and ctx.get("destination") else None
    ranked = _ranked_places(there or request, rows)
    top = [p for sc, p in ranked if ranked and sc == ranked[0][0] and sc > 0]
    place = top[0] if len(top) == 1 else None
    choices = [p["name"] for p in top] if len(top) > 1 and not there else []
    free = None if place or choices else (there or free_drop(request))
    home = next((p for p in rows if p["name"].lower() == "home" or "घर" in (p.get("aliases") or [])), None)
    label = apps[app][veh]
    label_hi = f"{apps[app].get('hi', app)} {card['vehicles'][veh].get('hi', veh)}"
    fare, over = None, False
    if place:
        km = _km(home or {}, place)
        if km:
            v = card["vehicles"][veh]
            est = v["base"] + v["per_km"] * km
            lo, hi_ = int(est * 0.85 // 10 * 10), int(-(-est * 1.15 // 10) * 10)
            fare, over = f"₹{lo}-{hi_}", bool(limit and hi_ > limit)
            if over:
                notes.append(f"the fare may be over {who}'s ₹{limit} limit")
    plan = dict(
        base,
        vehicle=veh,
        vehicle_label=label,
        night=night,
        comfort=comfort,
        choices=choices,
        stop_before="Book",
        over_limit=over,
        after_booking=None,
    )
    if free:  # not a saved place: search what she named in the app, confirm once
        steps = [
            f"open_app {apps[app]['package']}",
            "Set pickup to her current location",
            f"Search the drop '{free}' in {app.capitalize()}; pick the top match and read its full name back",
            f"Choose {label}; read out the fare and the pickup time",
            (
                "Stop before Book: ask Ravi for his OK (needs_approval) and wait"
                if family
                else "Stop before Book: ask her 'बुक कर दूँ?' / 'Shall I book it?' and wait for her yes"
            ),
            "After booking: share the trip (driver, car number, live location) with Ravi",
        ]
        plan.update(
            steps=steps,
            drop=free,
            place=None,
            free_text=True,
            after_booking=as_speaker(
                "गाड़ी आने पर नंबर प्लेट और ड्राइवर की फ़ोटो ऐप से मिला लीजिए। मैं ट्रिप रवि को भेज रहा हूँ।"
                if her_hi
                else "When it arrives, check the number plate and the driver's photo match the app. I'm sending the trip to Ravi.",
                speaker,
            ),
        )
        free_hi = (await to_devanagari([free]))[free] if her_hi else free
        plan.update(confirm=True, drop_hi=free_hi, fare_from_app=True)
        return out(
            f"{free_hi} के लिए {label_hi} देख रहा हूँ, ठीक है?" if her_hi else f"Looking for an {label} to {free}, is that right?",
            f"Booking {who} an {label} to '{free}' (not a saved place: I'll search it in {app.capitalize()} and "
            "confirm the match)"
            + (". " + "; ".join(n[0].upper() + n[1:] for n in notes) if notes else "")
            + ". I'll wait for your OK at Book.",
            "caution",
            plan,
        )
    if not place:
        plan["steps"] = (
            [f"Ask which one: {' or '.join(choices)}"]
            if choices
            else ["Ask where she wants to go (a saved place or an address); never guess"]
        )
        if choices:
            return out(
                f"कौन-से वाले? {' या '.join(choices)}?" if her_hi else f"Which one: {' or '.join(choices)}?",
                f"{who} has {len(choices)} saved places that match: {', '.join(choices)}. Which one?",
                "caution",
                plan,
            )
        return out(
            "जगह का नाम या पता बता दीजिए, फिर मैं गाड़ी देखता हूँ। आपको कहाँ जाना है?"
            if her_hi
            else "Tell me the place or address and I'll find a ride. Where would you like to go?",
            f"That isn't one of {who}'s saved places ({', '.join(p['name'] for p in rows) or 'none yet'}). Which place, or an address?",
            "caution",
            plan,
        )
    steps = [
        f"open_app {apps[app]['package']}",
        "Set pickup to her current location" + (f" (check it shows Home: {home['address']})" if home and place is not home else ""),
        f"Set drop to '{place['name']}'" + (f", {place['address']}" if place.get("address") else ""),
        f"Choose {label}" + (f"; read out the fare (about {fare}) and the pickup time" if fare else "; read out the fare and pickup time"),
        (
            "Stop before Book: ask Ravi for his OK (needs_approval) and wait"
            if family
            else "Stop before Book: ask her 'बुक कर दूँ?' / 'Shall I book it?' and wait for her yes"
        ),
        "After booking: share the trip (driver, car number, live location) with Ravi",
    ]
    if night and not family:
        steps.insert(1, "It's late: tell Ravi before booking (alert_family, severity info)")
    hp = place.get("hi") or ((await to_devanagari([place["name"]]))[place["name"]] if her_hi else place["name"])
    her = (
        f"{hp} के लिए {label_hi} देख रहा हूँ" + (f", लगभग {fare} लगेंगे" if fare else "") + "।"
        if her_hi
        else f"Looking for an {label} to {place['name']}" + (f", about {fare}" if fare else "") + "."
    )
    son = (
        f"Booking {who} an {label} to {place['name']}"
        + (f", about {fare}" if fare else "")
        + (". " + "; ".join(n[0].upper() + n[1:] for n in notes) if notes else "")
        + ". I'll wait for your OK at Book."
    )
    plan.update(
        steps=steps,
        place=place["name"],
        drop=place.get("address") or place["name"],
        est_fare=fare,
        fare_from_app=fare is None,  # no distance known: brain reads the real fare off the app at Book
        after_booking=as_speaker(
            "गाड़ी आने पर नंबर प्लेट और ड्राइवर की फ़ोटो ऐप से मिला लीजिए। मैं ट्रिप रवि को भेज रहा हूँ।"
            if her_hi
            else "When it arrives, check the number plate and the driver's photo match the app. I'm sending the trip to Ravi.",
            speaker,
        ),
    )
    if fare is None:  # F13: no key at all, so nothing reads 'लगभग  लगेंगे'
        plan.pop("est_fare", None)
    if app == "uber" and place.get("lat") is not None and place.get("lng") is not None:
        plan["deeplink"] = uber_deeplink(place)  # open_app(uri=...) opens Uber with the drop filled in
    return out(her, son, "caution" if night or over else "safe", plan)


async def ride_eval(card: dict) -> dict:
    """Deterministic plan eval: expected place / vehicle / app / risk per request (card eval.cases)."""
    from .runtime import out_dir

    cases = [json.loads(x) for x in (REPO / card["eval"]["cases"]).read_text().splitlines() if x.strip()]
    rows = []
    for c in cases:
        r = await ride(card, c["q"], user=c["user"], hour=c["hour"])
        p = r["plan"]
        ok = {
            "place": p["place"] == c["place"],
            "vehicle": p["vehicle"] == c["vehicle"],
            "app": p["app"] == c["app"],
            "risk": r["risk"] == c["risk"],
            "stops_before_book": not p["place"] or any(s.startswith("Stop before Book") for s in p["steps"]),
        }
        rows.append(
            dict(
                c,
                got={"place": p["place"], "vehicle": p["vehicle"], "app": p["app"], "risk": r["risk"], "fare": p.get("est_fare")},
                ok=ok,
                ms=r["ms"]["total"],
                answer=r["answer"],
            )
        )
    keys = ["place", "vehicle", "app", "risk", "stops_before_book"]
    acc = {k: sum(r["ok"][k] for r in rows) for k in keys}
    allok = sum(all(r["ok"].values()) for r in rows)
    n = len(rows)
    held = [r for r in rows if r.get("held_out")]
    ncomf = sum(bool(r.get("comfort")) for r in rows)
    held_ok = sum(all(r["ok"].values()) for r in held)
    md = [
        f"# {card['title']} expert: plan eval",
        "",
        f"{n} requests ({sum(bool(DEVA.search(r['q'])) for r in rows)} in Devanagari), each with the expected saved place, "
        "vehicle, app and risk (`bench/experts/ride/eval.jsonl`); deterministic, no LLM. "
        "Repro: `cd server && uv run python -m experts eval cards/ride.yaml`.",
        "",
        f"{n - len(held) - ncomf} were written alongside the rules (a regression check); {len(held)} were written "
        "afterwards with no code change (held out; the knee-pain miss there was fixed afterwards with the comfort "
        f"words, so it no longer counts as held out); {ncomf} comfort cases (knee/back pain, tired, rain, luggage) "
        "were written with that fix.",
        "",
        "| Check | Score |",
        "|---|---|",
    ]
    md += [f"| {k.replace('_', ' ')} | {acc[k]}/{n} |" for k in keys]
    md += [
        f"| all fields right | {allok}/{n} |",
        f"| all fields right, the {len(held)} held-out (first run, before the comfort fix: 5/6) | {held_ok}/{len(held)} |",
        f"| plan latency, ms (median) | {statistics.median(r['ms'] for r in rows):.0f} |",
        "",
        "| Request | Hour | Place | Vehicle | App | Risk | Fare | OK |",
        "|---|---|---|---|---|---|---|---|",
    ]
    md += [
        f"| {r['q']}{' (held out)' if r.get('held_out') else ''} | {r['hour']} | {r['got']['place']} | {r['got']['vehicle']} | {r['got']['app']} | {r['got']['risk']} | "
        f"{r['got']['fare'] or '-'} | {'yes' if all(r['ok'].values()) else 'NO ' + ','.join(k for k, v in r['ok'].items() if not v)} |"
        for r in rows
    ]
    out = out_dir(card)
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    (out / "RESULTS.md").write_text("\n".join(md) + "\n")
    return {"n": n, **acc, "all": allok, "held_out": f"{held_ok}/{len(held)}"}


RUNTIMES = {"youtube": youtube, "groceries": groceries, "ride": ride}


# --- medicine: dose log questions (rules, no LLM) ---------------------------------------------------------------

DID = [
    "did she take",
    "has she taken",
    "did he take",
    "has he taken",
    "did i take",
    "have i taken",
    "taken her",
    "taken his",
    "taken today",
    "ले ली",
    "ली क्या",
    "खा ली",
    "ले लिया",
    "ली थी",
    "le li",
    "kha li",
    "li kya",
    "le liya",
]
NEXT = ["next dose", "next medicine", "next tablet", "when is the next", "next one", "अगली", "अगला", "agli", "agla"]
IST = __import__("zoneinfo").ZoneInfo("Asia/Kolkata")
KAL = ["कल", "kal", "yesterday", "last night", "कल रात"]
PARSON = ["परसों", "parso", "parson", "parsoon", "day before yesterday", "day before"]
PART_WORDS = {
    "morning": ["morning", "सुबह", "subah"],
    "afternoon": ["afternoon", "lunch", "दोपहर", "dopahar"],
    "evening": ["evening", "शाम", "shaam"],
    "night": ["night", "रात", "raat", "dinner"],
}
PART_RANGE = {"morning": (240, 720), "afternoon": (720, 960), "evening": (960, 1140), "night": (1140, 240)}
PART_HI = {"morning": "सुबह", "afternoon": "दोपहर", "evening": "शाम", "night": "रात"}
SLOT = {
    "morning": (8, 0),
    "breakfast": (8, 0),
    "afternoon": (13, 30),
    "lunch": (13, 30),
    "evening": (18, 0),
    "night": (21, 30),
    "dinner": (21, 30),
    "bedtime": (22, 0),
    "सुबह": (8, 0),
    "दोपहर": (13, 30),
    "शाम": (18, 0),
    "रात": (21, 30),
}


def _times(m: dict) -> list[tuple[int, int]]:
    t = " ".join(str(m.get(k) or "") for k in ("times", "time", "schedule", "food")).lower()
    hm = [(int(a), int(b)) for a, b in re.findall(r"\b(\d{1,2}):(\d{2})\b", t)]
    return hm or sorted({v for k, v in SLOT.items() if k in t}) or [(9, 0)]


async def dose_answer(
    card: dict,
    question: str,
    tenant=None,
    user=None,
    origin: str = "parent",
    asker=None,
    speaker: str = "son",
    lang=None,
    now: float | None = None,
) -> dict | None:
    """'Did she take it?' / 'When is the next one?' from her medicines + today's dose log. None = not a dose-log
    question (the LLM path answers it)."""
    q = question.lower()
    did = _has(question, DID) or bool(re.search(r"\b(did|has|have)\s+(\w+\s+){0,2}(take|taken|had)\b", q))
    nxt = _has(question, NEXT) or bool(re.search(r"\bwhen\b.*\bnext\b|\bnext\b.*\b(dose|tablet|medicine|pill)", q))
    if not (did or nxt):
        return None
    t0 = time.perf_counter()
    now = time.time() if now is None else now
    raw = await profile_meta(tenant, user, "medication") if tenant and user else []
    if not raw and demo_ok(card, tenant):
        for f in (card.get("sources") or {}).get("user_files") or []:
            if f.endswith(".json"):
                raw += json.loads((REPO / f).read_text()).get(user or "", [])
    # curated rows only: chat-extracted 'medication' facts carry no name (they read as 'None' -> 'नन'); one per name
    meds, seen = [], set()
    for m in raw:
        nm = str(m.get("name") or "").strip()
        key = nm.lower().split()[0] if nm else ""
        if key and key not in ("none", "null") and key not in seen:
            seen.add(key)
            meds.append(m)
    doses = await profile_meta(tenant, user, "dose_event") if tenant and user else []
    ist = datetime.fromtimestamp(now, IST)
    day0 = ist.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    # which day: कल / yesterday (1), परसों / day before (2); 'कल' in a did-question is yesterday
    back = 2 if _has(question, PARSON) else 1 if (did and _has(question, KAL)) else 0
    lo_ts, hi_ts = (day0, now) if back == 0 else (day0 - back * 86400, day0 - (back - 1) * 86400)
    window = [d for d in doses if lo_ts <= float(d.get("ts") or 0) < hi_ts + (1 if back == 0 else 0)]
    part = next((pp for pp, words in PART_WORDS.items() if _has(question, words)), None)
    who = (user or "her").capitalize()
    third = origin == "family" or (asker and asker.lower() != (user or "").lower())
    hindi = _hindi(question, lang) and origin != "family"
    nowm = ist.hour * 60 + ist.minute
    sched = sorted(((h * 60 + mi, m) for m in meds for h, mi in _times(m)), key=lambda x: x[0])
    if part:
        a, b = PART_RANGE[part]
        sched = [(t, m) for t, m in sched if (a <= t < b if a < b else t >= a or t < b)] or sched
    name = lambda m: f"{m.get('name')} {m.get('dose') or ''}".strip()  # noqa: E731
    clock = lambda mins: time.strftime("%I:%M %p", time.struct_time((2000, 1, 1, mins // 60, mins % 60, 0, 0, 1, -1))).lstrip("0")  # noqa: E731
    CAP = 3  # a spoken answer stays to ~3 short items
    if not meds:
        en = f"I don't have {who}'s medicine list yet." if third else "I don't have your medicine list yet."
        hi = "आपकी दवाइयों की लिस्ट अभी मेरे पास नहीं है।"
    else:
        hn = await to_devanagari([str(m.get("name")) for m in meds], card) if hindi else {}
        hname = lambda m: (
            hn.get(str(m.get("name")), m.get("name"))
            + (
                " " + str(m.get("dose")).replace("mg", "मिलीग्राम")  # noqa: E731
                if m.get("dose")
                else ""
            )
        ).strip()
        joinh = lambda xs: " और ".join(xs) if len(xs) < 3 else ", ".join(xs[:-1]) + " और " + xs[-1]  # noqa: E731
        joine = lambda xs: " and ".join(xs) if len(xs) < 3 else ", ".join(xs[:-1]) + " and " + xs[-1]  # noqa: E731
        if did:

            def status(m):
                ev = [d for d in window if str(d.get("medication") or "").lower().split()[:1] == str(m.get("name")).lower().split()[:1]]
                return ev[-1].get("status") if ev else None

            due = [m for t, m in sched if back or t <= nowm] or [m for _, m in sched]
            due = list({id(m): m for m in due}.values())
            parts, more = [(m, status(m)) for m in due[:CAP]], max(0, len(due) - CAP)
            day_en = {0: "Today so far", 1: "Yesterday", 2: "The day before yesterday"}[back] + (f" {part}" if part else "")
            day_hi = {0: "आज अब तक", 1: "कल", 2: "परसों"}[back] + (f" {PART_HI[part]}" if part else "")
            nothing = "not marked yet" if back == 0 else "not marked"
            en = (
                f"{day_en}{' for ' + who if third else ''}: "
                + "; ".join(f"{name(m)}: {'taken' if st == 'taken' else 'missed' if st == 'missed' else nothing}" for m, st in parts)
                + (f"; and {more} more" if more else "")
                + "."
            )
            hi = (
                f"{day_hi}: "
                + "; ".join(
                    f"{hname(m)}: {'ले ली' if st == 'taken' else 'छूट गई' if st == 'missed' else ('अभी दर्ज नहीं' if back == 0 else 'दर्ज नहीं')}"
                    for m, st in parts
                )
                + (f"; और {more} दवाइयाँ" if more else "")
                + "।"
            )
        else:  # every medicine due at the next time, not just the first one
            later = [t for t, _ in sched if t > nowm]
            t = min(later) if later else sched[0][0] + 1440
            at = [m for tt, m in sched if tt == t % 1440 or tt == t][:CAP]
            tomorrow = t >= 1440
            food = "; ".join(sorted({m["food"] for m in at if m.get("food")}))
            en = (
                (f"{who}'s next medicine" if third else "Your next medicine")
                + ("s are " if len(at) > 1 else " is ")
                + f"{joine([name(m) for m in at])} at {clock(t % 1440)}"
                + (" tomorrow" if tomorrow else "")
                + (f" ({food})" if food else "")
                + "."
            )
            hi = f"अगली दवा{'इयाँ' if len(at) > 1 else ''} {'कल ' if tomorrow else ''}{hindi_time(t)}: {joinh([hname(m) for m in at])}।"
    answer = as_speaker(hi, speaker) if hindi else en
    return {
        "answer": answer,
        "spoken": answer,
        "citations": [],
        "risk": "safe",
        "red_flags": [],
        "origin": origin,
        "dose_log": window,
        "ms": {"retrieve": 0, "first_token": 0, "total": round((time.perf_counter() - t0) * 1000)},
    }
