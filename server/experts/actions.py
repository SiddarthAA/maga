"""Experts that pick or plan instead of answering from a knowledge base (cards with `runtime:`, DECISION 47).

youtube:   {video_id, title, url, channel, duration, why, query, category, candidates, answer, citations, risk, ms}
groceries: {app, package, items: [{item, qty}], plan: [{tool, args}], stop_at, answer, risk, ms}
ride:      {answer, spoken, citations, risk, plan: {app, package, pickup, drop, place, vehicle, est_fare, steps: [str]}, ms}
"""
from __future__ import annotations

import asyncio
import json
import math
import re
import statistics
import time
from functools import lru_cache

from .runtime import REPO, _mine, as_speaker, demo_ok, household, profile_meta

DEVA = re.compile(r"[ऀ-ॿ]")
WORD = re.compile(r"[\wऀ-ॿ]+")
HINGLISH = {"lagao", "laga", "sunao", "dikhao", "chalao", "koi", "mujhe", "kuch", "gaana", "gana", "bhajan", "khabar",
            "samachar", "banana", "kaise", "mangwa", "mangao", "mangwao", "chahiye", "wala", "wali", "karo", "liye",
            "jana", "jaana", "chalna", "paas", "bulao", "bula", "ke"}
STOP = {"likes", "like", "watches", "watch", "cooks", "from", "listens", "enjoys", "by", "and", "sung", "on", "in", "the",
        "evening", "morning", "videos", "video", "her", "his", "she", "he", "preference", "text", "especially", "old"}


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


def rank(card: dict, entries, request: str, prefs: list[str], hindi: bool):
    cat = category(card, request)
    spec = (card.get("categories") or {}).get(cat, {})
    lo, hi_ = spec.get("duration", [60, 3600])
    want_live = bool(re.search(r"\blive\b|लाइव|abhi|अभी", request.lower()))
    pref_toks = {w.lower() for p in prefs for w in WORD.findall(p) if len(w) > 3 and w.lower() not in STOP}
    out = []
    for i, e in enumerate(entries):
        if not e.get("id") or e.get("ie_key", "Youtube") != "Youtube" or len(e["id"]) != 11:
            continue  # channels / playlists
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
        views = e.get("view_count") or 0
        if views:
            s += min(3, math.log10(views) / 3)
            why.append(f"{views / 1e9:.1f}B views" if views >= 1e9 else f"{views / 1e6:.1f}M views" if views >= 1e6
                       else f"{views // 1000}k views")
        out.append((s, e, why))
    return sorted(out, key=lambda x: -x[0])


async def youtube(card: dict, request: str, tenant=None, user=None, lang=None, speaker: str = "son") -> dict:
    t0 = time.perf_counter()
    rows = await _mine(card, request, tenant, user)
    prefs = [m.group(1) for r in rows for m in re.finditer(r"played '([^']+)' on YouTube", r)] + rows
    hindi = _hindi(request, lang) or (lang is None and any("hindi" in p.lower() for p in prefs))
    q = build_query(card, request, prefs)
    entries = await asyncio.to_thread(search, q)
    ranked = rank(card, entries, request, prefs, hindi)
    ms = {"total": round((time.perf_counter() - t0) * 1000)}
    if not ranked:
        return {"video_id": None, "answer": "", "why": f"no results for {q!r}", "query": q, "risk": "safe",
                "citations": [], "ms": ms}
    _, e, why = ranked[0]
    url = f"https://www.youtube.com/watch?v={e['id']}"
    title, chan = e.get("title") or "", e.get("channel") or e.get("uploader") or ""
    return {"video_id": e["id"], "title": title, "url": url, "channel": chan, "duration": e.get("duration"),
            "why": "; ".join(why), "query": q, "category": category(card, request),
            "candidates": [{"video_id": c["id"], "title": c.get("title"), "channel": c.get("channel")} for _, c, _ in ranked[1:4]],
            "answer": f"{title} ({chan})", "spoken": title, "citations": [{"n": 1, "title": title, "url": url}],
            "risk": "safe", "ms": ms}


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


async def groceries(card: dict, request: str, tenant=None, user=None, lang=None, speaker: str = "son") -> dict:
    """Her items (named ones, or the whole usual list) -> an auto-mode plan that stops at payment.
    ponytail: items come from the card's usual list; free-text context preferences ride along as `notes`
    (an LLM pass could turn those into items if the household data grows past a demo list)."""
    t0 = time.perf_counter()
    req = request.lower()
    items = usual(card, tenant, user)
    # the items she named, or her whole usual list ('the usual', 'रोज़ का सामान')
    named = [i for i in items if any(a in req for a in i.get("aliases", []) + [i["item"].lower()])] or items
    apps = card.get("apps") or {}
    app = next((a for a in apps if a in req), card.get("default_app") or next(iter(apps), ""))
    pkg = apps.get(app, "")
    notes = []
    if tenant and user:  # her household preferences that mention one of these items ('prefers Amul milk')
        pack = await household(tenant, user, request, 300)
        alias = {a for i in items for a in i.get("aliases", [])}
        notes = [x.text for x in pack.items if x.kind == "preference" and any(a in x.text.lower() for a in alias)]
    plan = [{"tool": "open_app", "args": {"package": pkg}}]
    plan += [{"tool": "ui_task", "args": {"goal": f"search '{i['item']}', add {i.get('qty', 1)} to the cart"}} for i in named]
    plan += [{"tool": "ui_task", "args": {"goal": "open the cart; read out each item, quantity and the total"}},
             {"tool": "confirm", "args": {"question": "Order these? Payment needs your yes.", "kind": "payment"}}]
    hindi = _hindi(request, lang)
    lst = ", ".join(f"{i.get('qty', 1)} x {i['item']}" for i in named)
    answer = (("क्या-क्या मँगवाना है? बता दीजिए, फिर मैं ऑर्डर तैयार करता हूँ।" if hindi else
               "What would you like me to order? Tell me the items and I'll get the cart ready.") if not named else
              f"{app.capitalize()} पर ये मँगवा रहा हूँ: {lst}। पेमेंट से पहले आपसे पूछूँगा।" if hindi else
              f"Ordering on {app.capitalize()}: {lst}. I'll stop before payment so you can confirm.")
    answer = as_speaker(answer, speaker)
    return {"app": app, "package": pkg, "items": [{"item": i["item"], "qty": i.get("qty", 1)} for i in named],
            "plan": plan, "stop_at": "payment", "notes": notes, "answer": answer, "spoken": answer, "citations": [],
            "risk": "caution", "ms": {"total": round((time.perf_counter() - t0) * 1000)}}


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
        rows = [{"name": str(m["name"]), "address": str(m.get("address") or ""), "hi": m.get("hi"),
                 "aliases": [str(a) for a in m.get("aliases") or []],
                 **{k: float(m[k]) for k in ("lat", "lng") if m.get(k) not in (None, "")}}
                for m in await profile_meta(tenant, user, "place") if m.get("name")]
        if rows:
            return rows
    return usual(card, tenant, user)


def match_place(request: str, rows: list[dict]) -> dict | None:
    def score(p):
        s = 0
        if _has(request, p.get("aliases") or []):
            s += 1 if p["name"].lower() == "home" else 2  # 'घर' is generic: 'प्रिया के घर' is Priya's, not home
        return s + _has(request, [w for w in _words(p["name"]) if len(w) > 3])
    best = max(rows, key=score, default=None)
    return best if best and score(best) > 0 else None


def _km(a: dict, b: dict) -> float | None:
    if all(k in x for x in (a, b) for k in ("lat", "lng")):
        dlat, dlng = math.radians(b["lat"] - a["lat"]), math.radians(b["lng"] - a["lng"])
        h = math.sin(dlat / 2) ** 2 + math.cos(math.radians(a["lat"])) * math.cos(math.radians(b["lat"])) * math.sin(dlng / 2) ** 2
        return 6371 * 2 * math.asin(math.sqrt(h)) * 1.3  # road distance ~1.3x straight line
    return b.get("km_from_home")


async def ride(card: dict, request: str, tenant=None, user=None, lang=None, hour: int | None = None,
               speaker: str = "son") -> dict:
    t0 = time.perf_counter()
    hindi = _hindi(request, lang)
    g = card.get("guardrails") or {}
    apps = card["apps"]
    app = next((a for a, v in apps.items() if _has(request, v["words"])), card["default_app"])
    if _has(request, g.get("red_flags") or []):
        steps = ["alert_family(severity=critical): share her live ride with Siddarth now",
                 "Tell her calmly to call 112 if she is in danger, and stay on the line"]
        answer = as_speaker("मैं अभी आपकी लाइव राइड परिवार के साथ शेयर कर रहा हूँ। ख़तरा लगे तो तुरंत 112 पर कॉल कीजिए।"
                            if hindi else "I'm sharing your live ride with the family now. If you feel in danger, "
                            "call 112 right away.", speaker)
        return {"answer": answer, "spoken": answer, "citations": [], "risk": "emergency",
                "plan": {"app": app, "package": apps[app]["package"], "pickup": "current location", "drop": None,
                         "place": None, "vehicle": None, "est_fare": None, "steps": steps},
                "ms": {"total": round((time.perf_counter() - t0) * 1000)}}
    hour = time.localtime().tm_hour if hour is None else hour
    late, early = card.get("night", [20, 6])
    night = hour >= late or hour < early
    veh = next((v for v, spec in card["vehicles"].items() if _has(request, spec["words"])), None)
    comfort = _has(request, card.get("comfort") or []) or any(w in request.lower() for w in card.get("comfort") or []
                                                              if w.isascii() and len(w) > 4)  # 'tired', 'raining'
    swapped = (night or comfort) and veh == "auto"
    veh = "mini" if night or comfort else (veh or "auto")
    rows = await places(card, request, tenant, user)
    place = match_place(request, rows)
    home = next((p for p in rows if p["name"].lower() == "home" or "घर" in (p.get("aliases") or [])), None)
    label = apps[app][veh]
    fare = None
    if place:
        km = _km(home or {}, place)
        if km:
            v = card["vehicles"][veh]
            est = v["base"] + v["per_km"] * km
            fare = f"₹{int(est * 0.85 // 10 * 10)}-{int(-(-est * 1.15 // 10) * 10)}"
    steps = [f"open_app {apps[app]['package']}"]
    if place:
        steps += ["Set pickup to her current location" + (f" (check it shows Home: {home['address']})" if home and place is not home else ""),
                  f"Set drop to '{place['name']}'" + (f", {place['address']}" if place.get("address") else ""),
                  f"Choose {label}" + (f"; read out the fare (about {fare}) and the pickup time" if fare else "; read out the fare and pickup time"),
                  "Stop before Book: ask her 'बुक कर दूँ?' / 'Shall I book it?' and wait for her yes"]
        if night:
            steps.insert(1, "It's late: tell Siddarth before booking (alert_family, severity info)")
        steps += ["After booking: share the trip (driver, car number, live location) with Siddarth"]
    else:
        steps = ["Ask her where she wants to go (a saved place or an address); never guess"]
    # spoken = the plan only. The night warning and Book confirmation are brain's (risk=caution says it's late);
    # the number-plate check is said after Book (plan.after_booking).
    hp = (place.get("hi") or place["name"]) if place else None
    label_hi = f"{apps[app].get('hi', app)} {card['vehicles'][veh].get('hi', veh)}"
    if not place:
        answer = ("आपको कहाँ जाना है? जगह का नाम या पता बता दीजिए, फिर मैं गाड़ी देखता हूँ।" if hindi else
                  "Where would you like to go? Tell me the place or address and I'll find a ride.")
    elif hindi:
        answer = f"{hp} के लिए {label_hi} देख रहा हूँ" + (f", लगभग {fare} लगेंगे" if fare else "") + "।"
    else:
        answer = f"Looking for an {label} to {place['name']}" + (f", about {fare}" if fare else "") + "."
    after = (("गाड़ी आने पर नंबर प्लेट और ड्राइवर की फ़ोटो ऐप से मिला लीजिए। मैं ट्रिप सिद्धार्थ को भेज रहा हूँ।" if hindi else
              "When it arrives, check the number plate and the driver's photo match the app. I'm sending the trip to "
              "Siddarth.") if place else None)
    answer, after = as_speaker(answer, speaker), after and as_speaker(after, speaker)
    return {"answer": answer, "spoken": answer, "citations": [], "risk": "caution" if night or not place else "safe",
            "plan": {"app": app, "package": apps[app]["package"], "pickup": "current location",
                     "drop": (place.get("address") or place["name"]) if place else None,
                     "place": place["name"] if place else None, "vehicle": veh, "vehicle_label": label,
                     "est_fare": fare, "steps": steps, "stop_before": "Book", "after_booking": after,
                     "night": night, "comfort": comfort},
            "ms": {"total": round((time.perf_counter() - t0) * 1000)}}


async def ride_eval(card: dict) -> dict:
    """Deterministic plan eval: expected place / vehicle / app / risk per request (card eval.cases)."""
    from .runtime import out_dir
    cases = [json.loads(x) for x in (REPO / card["eval"]["cases"]).read_text().splitlines() if x.strip()]
    rows = []
    for c in cases:
        r = await ride(card, c["q"], user=c["user"], hour=c["hour"])
        p = r["plan"]
        ok = {"place": p["place"] == c["place"], "vehicle": p["vehicle"] == c["vehicle"], "app": p["app"] == c["app"],
              "risk": r["risk"] == c["risk"],
              "stops_before_book": not p["place"] or any(s.startswith("Stop before Book") for s in p["steps"])}
        rows.append(dict(c, got={"place": p["place"], "vehicle": p["vehicle"], "app": p["app"], "risk": r["risk"],
                                 "fare": p["est_fare"]}, ok=ok, ms=r["ms"]["total"], answer=r["answer"]))
    keys = ["place", "vehicle", "app", "risk", "stops_before_book"]
    acc = {k: sum(r["ok"][k] for r in rows) for k in keys}
    allok = sum(all(r["ok"].values()) for r in rows)
    n = len(rows)
    held = [r for r in rows if r.get("held_out")]
    ncomf = sum(bool(r.get("comfort")) for r in rows)
    held_ok = sum(all(r["ok"].values()) for r in held)
    md = [f"# {card['title']} expert: plan eval", "",
          f"{n} requests ({sum(bool(DEVA.search(r['q'])) for r in rows)} in Devanagari), each with the expected saved place, "
          "vehicle, app and risk (`bench/experts/ride/eval.jsonl`); deterministic, no LLM. "
          "Repro: `cd server && uv run python -m experts eval cards/ride.yaml`.", "",
          f"{n - len(held) - ncomf} were written alongside the rules (a regression check); {len(held)} were written "
          "afterwards with no code change (held out; the knee-pain miss there was fixed afterwards with the comfort "
          f"words, so it no longer counts as held out); {ncomf} comfort cases (knee/back pain, tired, rain, luggage) "
          "were written with that fix.", "",
          "| Check | Score |", "|---|---|"]
    md += [f"| {k.replace('_', ' ')} | {acc[k]}/{n} |" for k in keys]
    md += [f"| all fields right | {allok}/{n} |", f"| all fields right, the {len(held)} held-out (first run, before the comfort fix: 5/6) | {held_ok}/{len(held)} |",
           f"| plan latency, ms (median) | {statistics.median(r['ms'] for r in rows):.0f} |", "",
           "| Request | Hour | Place | Vehicle | App | Risk | Fare | OK |", "|---|---|---|---|---|---|---|---|"]
    md += [f"| {r['q']}{' (held out)' if r.get('held_out') else ''} | {r['hour']} | {r['got']['place']} | {r['got']['vehicle']} | {r['got']['app']} | {r['got']['risk']} | "
           f"{r['got']['fare'] or '-'} | {'yes' if all(r['ok'].values()) else 'NO ' + ','.join(k for k, v in r['ok'].items() if not v)} |"
           for r in rows]
    out = out_dir(card)
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    (out / "RESULTS.md").write_text("\n".join(md) + "\n")
    return {"n": n, **acc, "all": allok, "held_out": f"{held_ok}/{len(held)}"}


RUNTIMES = {"youtube": youtube, "groceries": groceries, "ride": ride}
