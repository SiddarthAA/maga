"""Experts that pick or plan instead of answering from a knowledge base (cards with `runtime:`, DECISION 47).

youtube:   {video_id, title, url, channel, duration, why, query, category, candidates, answer, citations, risk, ms}
groceries: {app, package, items: [{item, qty}], plan: [{tool, args}], stop_at, answer, risk, ms}
"""
from __future__ import annotations

import asyncio
import json
import math
import re
import time
from functools import lru_cache

from .runtime import REPO, _mine

DEVA = re.compile(r"[ऀ-ॿ]")
WORD = re.compile(r"[\wऀ-ॿ]+")
HINGLISH = {"lagao", "laga", "sunao", "dikhao", "chalao", "koi", "mujhe", "kuch", "gaana", "gana", "bhajan", "khabar",
            "samachar", "banana", "kaise", "mangwa", "mangao", "mangwao", "chahiye", "wala", "wali"}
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


async def youtube(card: dict, request: str, tenant=None, user=None, lang=None) -> dict:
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

def usual(card: dict, user: str | None) -> list[dict]:
    out = []
    for f in (card.get("sources") or {}).get("user_files") or []:
        if f.endswith(".json"):
            out += json.loads((REPO / f).read_text()).get(user or "", [])
    return out


async def groceries(card: dict, request: str, tenant=None, user=None, lang=None) -> dict:
    """Her items (named ones, or the whole usual list) -> an auto-mode plan that stops at payment.
    ponytail: items come from the card's usual list; free-text context preferences ride along as `notes`
    (an LLM pass could turn those into items if the household data grows past a demo list)."""
    t0 = time.perf_counter()
    req = request.lower()
    items = usual(card, user)
    # the items she named, or her whole usual list ('the usual', 'रोज़ का सामान')
    named = [i for i in items if any(a in req for a in i.get("aliases", []) + [i["item"].lower()])] or items
    apps = card.get("apps") or {}
    app = next((a for a in apps if a in req), card.get("default_app") or next(iter(apps), ""))
    pkg = apps.get(app, "")
    notes = []
    if tenant and user:  # her household preferences that mention one of these items ('prefers Amul milk')
        from context import make_engine
        pack = await (await asyncio.to_thread(make_engine)).retrieve(tenant, user, request, 300)
        alias = {a for i in items for a in i.get("aliases", [])}
        notes = [x.text for x in pack.items if x.kind == "preference" and any(a in x.text.lower() for a in alias)]
    plan = [{"tool": "open_app", "args": {"package": pkg}}]
    plan += [{"tool": "ui_task", "args": {"goal": f"search '{i['item']}', add {i.get('qty', 1)} to the cart"}} for i in named]
    plan += [{"tool": "ui_task", "args": {"goal": "open the cart; read out each item, quantity and the total"}},
             {"tool": "confirm", "args": {"question": "Order these? Payment needs your yes.", "kind": "payment"}}]
    hindi = _hindi(request, lang)
    lst = ", ".join(f"{i.get('qty', 1)} x {i['item']}" for i in named)
    answer = (f"{app.capitalize()} पर ये मँगवा रहा हूँ: {lst}। पेमेंट से पहले आपसे पूछूँगा।" if hindi else
              f"Ordering on {app.capitalize()}: {lst}. I'll stop before payment so you can confirm.")
    return {"app": app, "package": pkg, "items": [{"item": i["item"], "qty": i.get("qty", 1)} for i in named],
            "plan": plan, "stop_at": "payment", "notes": notes, "answer": answer, "spoken": answer, "citations": [],
            "risk": "caution", "ms": {"total": round((time.perf_counter() - t0) * 1000)}}


RUNTIMES = {"youtube": youtube, "groceries": groceries}
