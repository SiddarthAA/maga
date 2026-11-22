"""Son's app v2 (contracts, end of file): the day brief with evidence-backed nudges, and Hindi -> English translation.
Both use brain's gateway (fast model) and fall back to rules / the original text when it fails or is slow."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from . import store

log = logging.getLogger("api.family")

TZ = ZoneInfo(os.environ.get("CONTEXT_TZ", "Asia/Kolkata"))
BRIEF_TTL_S, LLM_TIMEOUT_S = 300, 6.0
NON_NUDGE = re.compile(r"^(no|nothing|none)\b", re.I)  # 'No standing out…' is not a nudge
BRIEF_CACHE: dict[tuple[str, str], tuple[float, tuple, dict]] = {}  # (tenant, user) -> (ts, data version, payload)
DEVANAGARI = re.compile(r"[ऀ-ॿ]")


def midnight(days_ago: int = 0) -> float:
    now = datetime.now(TZ)
    return now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() - days_ago * 86400


def _version(tenant: str, user: str) -> tuple:
    """Changes whenever a dose, alert, activity line (turns, actions, episodes) or task lands: the cache key."""
    q = lambda sql: (store.one(sql, tenant, user) or {}).get("v")
    return (q("select max(ts) v from doses where tenant=? and user=?"), q("select max(ts) v from alerts where tenant=? and user=?"),
            q("select max(ts) v from activity where tenant=? and user=?"), q("select max(updated) v from tasks where tenant=? and user=?"))


def facts(v, tenant: str, user: str, since: float) -> dict:
    doses = store.rows("select medication, status, slot, ts, late from doses where tenant=? and user=? and ts>=? and superseded=0 "
                       "order by ts", tenant, user, since)
    alerts = store.rows("select severity, text, ts from alerts where tenant=? and user=? and ts>=? and severity!='info' order by ts",
                        tenant, user, since)
    tasks = store.rows("select request, state, result, created from tasks where tenant=? and user=? and created>=? order by created",
                       tenant, user, since)
    acts = store.rows("select kind, text, ts from activity where tenant=? and user=? and ts>=? and kind in ('turn','action') "
                      "order by ts", tenant, user, since)
    episodes = []
    if callable(f := getattr(v.engine, "list_facts", None)):
        try:
            episodes = [e for e in f(tenant, user, kind="episode", limit=50) if (e.get("ts") or 0) >= since]
        except Exception:
            log.exception("list_facts(episode) failed")
    at = lambda ts: store.clock(ts)
    return {
        "doses": [f"{d['medication']} ({d['slot']}): {d['status']}{' late' if d['late'] else ''} at {at(d['ts'])}" for d in doses],
        "alerts": [f"{at(a['ts'])}: {store.short(a['text'], 140)}" for a in alerts],
        "tasks": [f"{at(t['created'])}: {t['request']} -> {t['state']}" for t in tasks],
        "she_said_and_did": [f"{at(a['ts'])} {'she said' if a['kind'] == 'turn' else 'Maga'}: {store.short(a['text'], 100)}"
                             for a in acts][-20:],
        "episodes": [store.short(e.get("text", ""), 300) for e in episodes][-6:],
    }


def rules_brief(f: dict) -> str:
    """No-LLM sentence, only counts from the logs. Never invents."""
    if not any(f.values()):
        return "A quiet day so far."
    taken = sum(1 for d in f["doses"] if ": taken" in d)
    missed = sum(1 for d in f["doses"] if ": missed" in d)
    scams = sum(1 for a in f["alerts"] if "scam" in a.lower())
    parts = []
    if taken or missed:
        parts.append(f"Took {taken} of {taken + missed} medicine{'s' if taken + missed != 1 else ''}")
    if scams:
        parts.append(f"{scams} scam{'s' if scams != 1 else ''} stopped")
    if f["tasks"]:
        parts.append(f"{len(f['tasks'])} task{'s' if len(f['tasks']) != 1 else ''} from you")
    if not parts:
        parts.append(f"Talked with Maga {sum(1 for s in f['she_said_and_did'] if 'she said' in s)} times")
    return "; ".join(parts) + "."


BRIEF_SYS = ("You write for a grown-up son abroad, about his elderly parent's day so far. 'brief': 1-2 plain, warm English "
             "sentences from TODAY's facts only (e.g. 'Calm morning: bhajans at 6:30, her BP and sugar tablets at 8, and a "
             "fake KYC SMS that Maga stopped.'). Never invent anything that isn't in the facts; no medical advice; no "
             "app/package/severity words. 'nudges': 0-2 suggestions for the son from the LAST 7 DAYS' facts. Return an "
             "EMPTY list unless a nudge names a concrete, actionable pattern for the son (a repeated missed medicine, the "
             "same question asked on several days, repeated scam attempts), with 'why' = the evidence (dates/times) and an "
             "optional action {label, kind: call|remind|ask, arg}. Never write a nudge saying nothing stands out.")
BRIEF_TOOL = {"name": "write_brief", "description": "The day brief and nudges for the son.", "parameters": {
    "type": "object", "required": ["brief", "nudges"], "properties": {
        "brief": {"type": "string"},
        "nudges": {"type": "array", "maxItems": 2, "items": {"type": "object", "required": ["text", "why"], "properties": {
            "text": {"type": "string"}, "why": {"type": "string"},
            "action": {"type": "object", "properties": {"label": {"type": "string"},
                                                        "kind": {"type": "string", "enum": ["call", "remind", "ask"]},
                                                        "arg": {"type": "string"}}}}}}}}}


async def llm_brief(name: str, today: dict, week: dict) -> dict:
    from brain import llm
    fast, _ = llm.models()
    msg = f"Parent: {name}\nTODAY (since midnight):\n{json.dumps(today, ensure_ascii=False)}\n\nLAST 7 DAYS:\n{json.dumps(week, ensure_ascii=False)}"
    return await llm.structured(fast, BRIEF_SYS, [{"role": "user", "content": [{"text": msg}]}], BRIEF_TOOL, max_tokens=400)


async def brief(v, tenant: str, user: str) -> dict:
    key, ver, now = (tenant, user), _version(tenant, user), time.time()
    hit = BRIEF_CACHE.get(key)
    if hit and hit[1] == ver and now - hit[0] < BRIEF_TTL_S:
        return hit[2]
    today = facts(v, tenant, user, midnight())
    out = {"brief": rules_brief(today), "nudges": [], "ts": now, "source": "rules"}
    if any(today.values()) and v.real.get("brain"):
        try:
            week = facts(v, tenant, user, midnight(7))
            r = await asyncio.wait_for(llm_brief(store.who(tenant, user)["name"], today, week), LLM_TIMEOUT_S)
            if (r.get("brief") or "").strip():
                nudges = [{k: n[k] for k in ("text", "why", "action") if n.get(k)} for n in (r.get("nudges") or [])[:2]
                          if n.get("text") and n.get("why") and not NON_NUDGE.match(n["text"].strip())]
                out = {"brief": r["brief"].strip(), "nudges": nudges, "ts": now, "source": "llm"}
        except Exception as e:  # TimeoutError included: the rules sentence stands
            log.warning("brief LLM failed (%s); rules sentence", type(e).__name__)
    BRIEF_CACHE[key] = (now, ver, out)
    return out


# --- translate ----------------------------------------------------------------------------------

TRANSLATE_SYS = ("You are a Hindi-to-English translator. Translate each numbered Hindi or Hinglish line into plain, natural "
                 "ENGLISH written in Latin script (never Devanagari). Keep names, medicine names and numbers. Return exactly "
                 "one English translation per input line, in order.")
TRANSLATE_TOOL = {"name": "english_translations", "description": "The English translation of each input line, in order.",
                  "parameters": {"type": "object", "required": ["english"],
                                 "properties": {"english": {"type": "array", "items": {"type": "string"}}}}}


async def llm_translate(texts: list[str]) -> list[str]:
    """One batched call for every line that isn't cached."""
    from brain import llm
    fast, _ = llm.models()
    numbered = "Translate these lines into English:\n" + "\n".join(f"{i + 1}. {t}" for i, t in enumerate(texts))
    r = await llm.structured(fast, TRANSLATE_SYS, [{"role": "user", "content": [{"text": numbered}]}], TRANSLATE_TOOL,
                             max_tokens=min(4000, 60 * len(texts) + 200))
    return [str(x) for x in r.get("english") or []]


def _key(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()


async def translate(texts: list[str]) -> list[str]:
    out = list(texts)
    todo = {}
    for i, t in enumerate(texts):
        if not DEVANAGARI.search(t):
            continue  # English or romanized: as is
        row = store.one("select en from translations where key=?", _key(t))
        if row:
            out[i] = row["en"]
        else:
            todo.setdefault(t, []).append(i)
    if todo:
        src = list(todo)
        try:
            en = await asyncio.wait_for(llm_translate(src), 10)
        except Exception as e:
            log.warning("translate LLM failed (%s); originals returned", type(e).__name__)
            en = []
        if len(en) == len(src) and not any(DEVANAGARI.search(e) for e in en):  # only a full, aligned, English answer
            with store.db() as c:
                c.executemany("insert or replace into translations values(?,?,?,?)",
                              [(_key(s), s, e, time.time()) for s, e in zip(src, en)])
            for s, e in zip(src, en):
                for i in todo[s]:
                    out[i] = e
    return out
