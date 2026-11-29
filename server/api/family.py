"""Son's app v2 (contracts, end of file): the day brief, rule-based nudges with their evidence, and Hindi -> English
translation. The brief and translation use brain's gateway (fast model) and fall back to rules / the original text when
it fails or is slow; nudges never touch an LLM."""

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
ISO_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")  # backstop: a nudge with an ISO date slipped past the prompt
HHMM = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b(?!\s*(?:AM|PM|am|pm|a\.m\.|p\.m\.))")


def twelve(text: str) -> str:
    """Family-facing times are 12-hour IST: '21:00' -> '9:00 PM', '08:00' -> '8:00 AM' (already-12-hour times kept)."""
    return HHMM.sub(lambda m: store.clock_hhmm(f"{int(m[1]):02d}:{m[2]}"), text)


def guardian(tenant: str, user: str) -> str:
    """The household's guardian (the son), for a question that arrives without an asker."""
    h = (store.one("select household from users where tenant=? and id=?", tenant, user) or {}).get("household")
    g = store.one("select id from users where tenant=? and household=? and role='guardian' order by id", tenant, h)
    return (g or {}).get("id") or "family"


BRIEF_CACHE: dict[tuple[str, str], tuple[float, tuple, dict]] = {}  # (tenant, user) -> (ts, data version, payload)
DEVANAGARI = re.compile(r"[\u0900-\u097F]")
ISO_HEAD = re.compile(r"^Conversation at \d{4}-\d{2}-\d{2} \d{1,2}:\d{2}:?\s*")


def when(ts: float) -> str:
    """Human day + 12-hour time in IST: 'today at 9:05 AM', 'yesterday at 11:40 AM', 'on Saturday at 8:00 AM'."""
    t, today = datetime.fromtimestamp(ts, TZ), datetime.now(TZ).date()
    clock = t.strftime("%I:%M %p").lstrip("0")
    days = (today - t.date()).days
    return f"today at {clock}" if days <= 0 else f"yesterday at {clock}" if days == 1 else f"on {t.strftime('%A')} at {clock}"


QUESTION = re.compile(
    r"\b(what|why|when|which|how|should|can i|is it|kya|kab|kaun|kyun|kaise|kis)\b|\?|"
    r"क्या|कब|कौन|क्यों|कैसे|किस",
    re.I,
)
TIMES = {2: "twice", 3: "three times", 4: "four times"}


def _times(n: int) -> str:
    return TIMES.get(n, f"{n} times")


def _why(ts: list[float]) -> str:
    return "; ".join(when(t) for t in sorted(ts))


def nudges(tenant: str, user: str) -> list[dict]:
    """Deterministic: rules decide and template the wording, from the rows (no LLM). Up to 2, most actionable first.
    (b) 2+ missed or late doses of one medicine in 7 days; (d) a failed family task in 2 days; (c) 2+ scams in 7 days;
    (a) her own questions about one medicine 2+ times in 7 days (her turns only, never Maga's lines)."""
    w, week = store.who(tenant, user), midnight(7)
    out = []
    bad: dict[str, list[float]] = {}
    for d in store.rows(
        "select medication, ts from doses where tenant=? and user=? and ts>=? and superseded=0 and (status='missed' or late=1)",
        tenant,
        user,
        week,
    ):
        bad.setdefault(d["medication"], []).append(d["ts"])
    for med, ts in sorted(bad.items(), key=lambda kv: -len(kv[1])):
        if len(ts) >= 2:
            out.append(
                {
                    "text": f"{w['name']} missed or took {med} late {_times(len(ts))} this week.",
                    "why": _why(ts),
                    "action": {"label": f"Remind about {med}", "kind": "remind", "arg": med},
                }
            )
    for t in store.rows(
        "select request, updated from tasks where tenant=? and user=? and state='failed' and updated>=? order by updated desc limit 1",
        tenant,
        user,
        midnight(2),
    ):
        out.append(
            {
                "text": f'Maga couldn\'t finish "{store.short(t["request"], 40)}" for {w["name"]}.',
                "why": when(t["updated"]),
                "action": {"label": f"Call {w['name']}", "kind": "call", "arg": user},
            }
        )
    scams = [
        a["ts"]
        for a in store.rows(
            "select ts from alerts where tenant=? and user=? and ts>=? and severity='critical' "
            "and text like 'Maga stopped a scam message%'",
            tenant,
            user,
            week,
        )
    ]
    if len(scams) >= 2:
        out.append(
            {
                "text": f"Maga stopped {len(scams)} scam messages to {w['name']} this week.",
                "why": _why(scams),
                "action": {"label": f"Call {w['name']}", "kind": "call", "arg": user},
            }
        )
    meds = store.rows("select data from profile where tenant=? and user=? and kind='medication'", tenant, user)
    names = {
        m["data"]["name"]: [
            m["data"]["name"].lower(),
            *[a.lower() for a in m["data"].get("aliases", [])],
            *([m["data"]["spoken"].split()[0]] if m["data"].get("spoken") else []),
        ]
        for m in meds
    }
    asked: dict[str, list[float]] = {}
    for a in store.rows(
        "select text, ts from activity where tenant=? and user=? and kind='turn' and ts>=? order by ts", tenant, user, week
    ):  # 'turn' rows are her own words only
        txt = a["text"].lower()
        if not QUESTION.search(txt):
            continue
        for med, keys in names.items():
            if any(k and k in txt for k in keys):
                asked.setdefault(med, []).append(a["ts"])
    for med, ts in sorted(asked.items(), key=lambda kv: -len(kv[1])):
        if len(ts) >= 2:
            out.append(
                {
                    "text": f"{w['name']} asked about {med} {_times(len(ts))} this week.",
                    "why": _why(ts),
                    "action": {"label": f"Call {w['name']}", "kind": "call", "arg": user},
                }
            )
    return out[:2]


def midnight(days_ago: int = 0) -> float:
    now = datetime.now(TZ)
    return now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() - days_ago * 86400


def _version(tenant: str, user: str) -> tuple:
    """Changes whenever a dose, alert, activity line (turns, actions, episodes) or task lands: the cache key."""
    q = lambda sql: (store.one(sql, tenant, user) or {}).get("v")
    return (
        q("select max(ts) v from doses where tenant=? and user=?"),
        q("select max(ts) v from alerts where tenant=? and user=?"),
        q("select max(ts) v from activity where tenant=? and user=?"),
        q("select max(updated) v from tasks where tenant=? and user=?"),
    )


def facts(v, tenant: str, user: str, since: float) -> dict:
    doses = store.rows(
        "select medication, status, slot, ts, late from doses where tenant=? and user=? and ts>=? and superseded=0 order by ts",
        tenant,
        user,
        since,
    )
    latest: dict[tuple[str, str], dict] = {}  # one line per medicine per slot: its latest status (never two 'took' lines)
    for d in doses:
        latest[(d["medication"], d["slot"])] = d
    doses = sorted(latest.values(), key=lambda d: d["ts"])
    alerts = store.rows(
        "select severity, text, ts from alerts where tenant=? and user=? and ts>=? and severity!='info' order by ts", tenant, user, since
    )
    tasks = store.rows(
        "select request, state, result, created from tasks where tenant=? and user=? and created>=? order by created", tenant, user, since
    )
    acts = store.rows(
        "select kind, text, ts from activity where tenant=? and user=? and ts>=? and kind in ('turn','action') order by ts",
        tenant,
        user,
        since,
    )
    episodes = []
    if callable(f := getattr(v.engine, "list_facts", None)):
        try:
            episodes = [e for e in f(tenant, user, kind="episode", limit=50) if (e.get("ts") or 0) >= since]
        except Exception:
            log.exception("list_facts(episode) failed")
    at = store.clock  # the brief only sees today's facts: bare times ('7:05 AM'); nudge evidence uses when()
    return {
        "doses": [f"{d['medication']} ({d['slot']}): {d['status']}{' late' if d['late'] else ''} {at(d['ts'])}" for d in doses],
        "alerts": [f"{at(a['ts'])}: {store.short(a['text'], 140)}" for a in alerts],
        "tasks": [f"{at(t['created'])}: {t['request']} -> {t['state']}" for t in tasks],
        "she_said_and_did": [f"{at(a['ts'])} {'she said' if a['kind'] == 'turn' else 'Maga'}: {store.short(a['text'], 100)}" for a in acts][
            -20:
        ],
        "episodes": [
            f"{when(e['ts'])}: " + store.short(ISO_HEAD.sub("", e.get("text", "")), 300)
            if e.get("ts")
            else store.short(e.get("text", ""), 300)
            for e in episodes
        ][-6:],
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


BRIEF_SYS = (
    "You write for a grown-up son abroad, about his elderly parent's day so far. Call the parent by name and use "
    "the pronouns given. Write times the way the facts give them ('8:05 AM'); never ISO dates. 'brief': "
    "1-2 plain, warm English sentences from TODAY's facts only (e.g. 'Calm morning: bhajans at 6:30, her BP and sugar "
    "tablets at 8, and a fake KYC SMS that Maga stopped.'). Never invent anything that isn't in the facts; no medical "
    "advice; no app/package/severity words."
)
BRIEF_TOOL = {
    "name": "write_brief",
    "description": "The day brief for the son.",
    "parameters": {"type": "object", "required": ["brief"], "properties": {"brief": {"type": "string"}}},
}


async def llm_brief(name: str, today: dict, pronouns: str = "they/them/their") -> dict:
    from brain import llm

    fast, _ = llm.models()
    msg = f"Parent: {name} (pronouns {pronouns})\nTODAY (since midnight):\n{json.dumps(today, ensure_ascii=False)}"
    return await llm.structured(fast, BRIEF_SYS, [{"role": "user", "content": [{"text": msg}]}], BRIEF_TOOL, max_tokens=400)


async def brief(v, tenant: str, user: str) -> dict:
    key, ver, now = (tenant, user), _version(tenant, user), time.time()
    hit = BRIEF_CACHE.get(key)
    if hit and hit[1] == ver and now - hit[0] < BRIEF_TTL_S:
        return hit[2]
    today = facts(v, tenant, user, midnight())
    out = {"brief": rules_brief(today), "nudges": nudges(tenant, user), "ts": now, "source": "rules"}
    if any(today.values()) and v.real.get("brain"):
        try:
            w = store.who(tenant, user)
            r = await asyncio.wait_for(llm_brief(w["name"], today, f"{w['she'].lower()}/{w['him']}/{w['her']}"), LLM_TIMEOUT_S)
            text = twelve(re.sub(r"\bat today at\b", "at", (r.get("brief") or "").strip()))
            if text and not ISO_DATE.search(text):
                out |= {"brief": text, "source": "llm"}
        except Exception as e:  # TimeoutError included: the rules sentence stands
            log.warning("brief LLM failed (%s); rules sentence", type(e).__name__)
    BRIEF_CACHE[key] = (now, ver, out)
    return out


# --- translate ----------------------------------------------------------------------------------

TRANSLATE_SYS = (
    "You are a Hindi-to-English translator. Translate each numbered Hindi or Hinglish line into plain, natural "
    "ENGLISH written in Latin script (never Devanagari). Keep names, medicine names and numbers. Return exactly "
    "one English translation per input line, in order."
)
TRANSLATE_TOOL = {
    "name": "english_translations",
    "description": "The English translation of each input line, in order.",
    "parameters": {"type": "object", "required": ["english"], "properties": {"english": {"type": "array", "items": {"type": "string"}}}},
}


async def llm_translate(texts: list[str]) -> list[str]:
    """One batched call for every line that isn't cached."""
    from brain import llm

    fast, _ = llm.models()
    numbered = "Translate these lines into English:\n" + "\n".join(f"{i + 1}. {t}" for i, t in enumerate(texts))
    r = await llm.structured(
        fast,
        TRANSLATE_SYS,
        [{"role": "user", "content": [{"text": numbered}]}],
        TRANSLATE_TOOL,
        max_tokens=min(4000, 60 * len(texts) + 200),
    )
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
                c.executemany(
                    "insert or replace into translations values(?,?,?,?)", [(_key(s), s, e, time.time()) for s, e in zip(src, en)]
                )
            for s, e in zip(src, en):
                for i in todo[s]:
                    out[i] = e
    return out


# --- v3: the son asks about his parent, and who used which expert ---------------------------------

ASK_SYS = (
    "You answer a grown-up son's question about his elderly parent, for the family app. Use ONLY the memory notes and "
    "today's log given; never invent. Answer in 1-3 plain English sentences, calling the parent by name with the "
    "pronouns given, and times in IST as written ('7:05 AM', 'yesterday at 11:40 AM'). If the answer isn't there, "
    "say plainly that Maga doesn't know that yet. No medical advice; no app, package or severity words."
)


async def llm_ask(name: str, pronouns: str, question: str, notes: str, today: dict) -> str:
    from brain import llm

    fast, _ = llm.models()
    msg = (
        f"Parent: {name} (pronouns {pronouns})\nQuestion from the son: {question}\n\nMemory notes:\n{notes or '(none)'}\n\n"
        f"Today's log:\n{json.dumps(today, ensure_ascii=False)}"
    )
    text = ""
    async for ev in llm.stream(fast, ASK_SYS, [{"role": "user", "content": [{"text": msg}]}], max_tokens=220):
        text += ev if isinstance(ev, str) else ""
    return text.strip()


async def ask(v, tenant: str, user: str, question: str, asker: str = "") -> dict:
    """The son's question: the engine's pack (traced, for 'What Maga looked at') + today's rows -> a short answer."""
    import inspect

    store.log_activity(tenant, user, "family_ask", f"{asker or guardian(tenant, user)}: {question}")
    e = v.engine
    kw = {"trace": True} if "trace" in inspect.signature(e.retrieve).parameters else {}
    try:
        pack = await e.retrieve(tenant, user, question, 800, **kw)
    except Exception:
        log.exception("ask: retrieve failed")
        from core.contracts import ContextPack

        pack = ContextPack()
    trace_id, sources = None, [i.source for i in pack.items]
    if callable(f := getattr(e, "traces", None)):
        try:
            t = (await asyncio.to_thread(f, tenant, user, 1) or [None])[0]
            if t:
                trace_id = t.get("id")
                sources = [i.get("id") for i in t.get("items", []) if i.get("id") is not None] or sources
        except Exception:
            log.exception("ask: traces failed")
    w = store.who(tenant, user)
    answer = "Maga can't look that up right now. Please try again in a minute."
    if v.real.get("brain"):
        try:
            text = await asyncio.wait_for(
                llm_ask(
                    w["name"],
                    f"{w['she'].lower()}/{w['him']}/{w['her']}",
                    question,
                    twelve(pack.render()),
                    facts(v, tenant, user, midnight()),
                ),
                8,
            )
            answer = twelve(re.sub(r"\bat today at\b", "at", text)) or answer
        except Exception as e_:
            log.warning("ask LLM failed (%s)", type(e_).__name__)
    return {"answer": answer, "trace_id": trace_id, "sources": sources}


def log_expert_use(tenant: str, user: str, name: str, question: str, origin: str):
    """One row per experts.ask call (her turns: 'parent'; the son's view and family tasks: 'family')."""
    store.log_activity(
        tenant or "", user or "", "expert", json.dumps({"name": name, "question": question, "origin": origin}, ensure_ascii=False)
    )


def expert_uses(name: str, tenant: str | None, user: str | None, limit: int) -> list[dict]:
    rows = store.rows("select tenant, user, text, ts from activity where kind='expert' order by ts desc")
    out = []
    for r in rows:
        try:
            d = json.loads(r["text"])
        except ValueError:
            continue
        if d.get("name") != name or (tenant and r["tenant"] != tenant) or (user and r["user"] != user):
            continue
        out.append({"ts": r["ts"], "question": d.get("question", ""), "origin": d.get("origin", "parent")})
        if len(out) >= limit:
            break
    return out
