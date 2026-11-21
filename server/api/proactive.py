"""Proactive Maga (DECISIONS #38): medicine reminders at their times and the 8 PM summary to the guardians.

Reminder: at the medication's time, say it and ask 'दवाई ले ली?' (card + voice). Not taken after RETRY_S: a gentle
second reminder. Still not taken at ESCALATE_S: a guardian alert (app + Telegram) and a missed dose_event.
'ले ली' counts any time while the reminder is open (session.py routes it here).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time

from . import session, store

log = logging.getLogger("api.proactive")

RETRY_S = float(os.environ.get("REMIND_RETRY_S", "600"))        # +10 min: gentle second reminder
ESCALATE_S = float(os.environ.get("REMIND_ESCALATE_S", "1800"))  # +30 min: tell the guardian
SUMMARY_AT = os.environ.get("SUMMARY_AT", "20:00")               # daily summary to each guardian (local time)
TICK_S = 20
TASKS: set[asyncio.Task] = set()


def spawn(coro) -> asyncio.Task:
    t = asyncio.create_task(coro)
    TASKS.add(t)
    t.add_done_callback(TASKS.discard)
    return t


def slot(hhmm: str) -> tuple[str, str]:
    h = int(hhmm[:2]) if hhmm[:2].isdigit() else 12
    return ("morning", "सुबह") if h < 11 else ("afternoon", "दोपहर") if h < 16 else ("evening", "शाम") if h < 19 else ("night", "रात")


class Reminder:
    def __init__(self, v, tenant: str, user: str, med: dict, at: str):
        self.v, self.tenant, self.user, self.med, self.at = v, tenant, user, med, at
        self.slot, self.slot_hi = slot(at)
        self.label = f"{med['name']} {med.get('dose', '')}".strip()
        self.done = asyncio.Event()
        self.status = "pending"

    def take(self, via: str):
        if self.done.is_set():
            return
        self.status = "taken"
        self.done.set()
        spawn(self.dose_event("taken", via))

    async def dose_event(self, status: str, via: str = ""):
        store.insert("doses", tenant=self.tenant, user=self.user, medication=self.med["name"], status=status,
                     slot=self.slot, ts=time.time())
        store.log_activity(self.tenant, self.user, f"dose_{status}", f"{self.label} ({self.slot}){' via ' + via if via else ''}")
        try:
            await self.v.engine.write(self.tenant, self.user, f"{self.user} {'took' if status == 'taken' else 'missed'} "
                                      f"{self.label} ({self.slot} dose) at {time.strftime('%H:%M')}.", "dose_event",
                                      {"medication": self.med["name"], "status": status, "ts": time.time(), "slot": self.slot})
        except Exception:
            log.exception("dose_event write failed")


def lines(user: dict, settings: dict, r: Reminder) -> tuple[str, str, str]:
    """(first reminder, gentle second, question) in her language."""
    spoken = r.med.get("spoken") or r.label
    if user.get("lang", "hi-IN").startswith("hi"):
        a = settings.get("address") or "माँ"
        return (f"{a}, {r.slot_hi} की दवाई का समय हो गया। {spoken} लीजिए।",
                f"{a}, याद दिला रहा हूँ, {spoken} अभी बाकी है। ले लीजिए।", "दवाई ले ली?")
    a = user.get("name") or ""
    return (f"{a}, it's time for your {r.slot} medicine. Please take {r.label}.",
            f"{a}, just a reminder: {r.label} is still pending.", "Have you taken it?")


async def nudge(r: Reminder, second: bool):
    user = store.one("select * from users where tenant=? and id=?", r.tenant, r.user) or {}
    first, again, question = lines(user, store.settings(r.tenant, r.user), r)
    for s in list(session.CONNECTED.get((r.tenant, r.user), ())):
        s.sit.actions.append(f"reminded her to take {r.label} ({r.slot})")
        try:
            if await s.remind(again if second else first, question):
                r.take("confirm")
        except Exception:
            log.exception("reminder speech failed")
        if r.done.is_set():
            return


async def run(r: Reminder, retry_s: float = RETRY_S, escalate_s: float = ESCALATE_S):
    key = (r.tenant, r.user)
    session.REMINDERS.setdefault(key, []).append(r)
    store.log_activity(r.tenant, r.user, "reminder", f"{r.label} ({r.slot})")
    try:
        await nudge(r, second=False)
        for wait, then in ((retry_s, "retry"), (max(0.0, escalate_s - retry_s), "escalate")):
            try:
                await asyncio.wait_for(r.done.wait(), wait)
                return
            except TimeoutError:
                pass
            if then == "retry":
                await nudge(r, second=True)
        r.status = "missed"
        await r.dose_event("missed")
        user = store.one("select * from users where tenant=? and id=?", r.tenant, r.user) or {}
        pron = store.settings(r.tenant, r.user).get("pronoun", "their")
        store.add_alert(r.tenant, r.user, "attention",
                        f"{user.get('name') or r.user} hasn't taken {pron} {r.slot} medicine ({r.label}).")
    finally:
        session.REMINDERS.get(key, []).remove(r)


def find_med(tenant: str, user: str, name: str = "") -> dict | None:
    meds = store.rows("select * from profile where tenant=? and user=? and kind='medication' order by id", tenant, user)
    hit = [m for m in meds if name.lower() in m["data"]["name"].lower()] if name else meds
    return hit[0] if hit else None


def remind_now(v, tenant: str, user: str, med: dict, retry_s: float = RETRY_S, escalate_s: float = ESCALATE_S) -> Reminder:
    times = med["data"].get("times") or [time.strftime("%H:%M")]
    r = Reminder(v, tenant, user, med["data"], times[0])
    spawn(run(r, retry_s, escalate_s))
    return r


# --- daily summary ---------------------------------------------------------------------

SUMMARY_SYS = ("You write a short evening update for a grown-up son about one elderly parent, from the facts given. "
               "At most 5 short lines, plain text, no markdown, no greetings, no headings. First line: anything he should act "
               "on (a missed medicine, a scam), if any. Then medicines taken, scams blocked, what they did with Maga. "
               "Say only what the facts show; never give medical advice; say 'Quiet day.' only if nothing happened.")


def day_facts(tenant: str, user: str, since: float) -> dict:
    acts = store.rows("select kind, text from activity where tenant=? and user=? and ts>=? order by ts", tenant, user, since)
    alerts = store.rows("select severity, text from alerts where tenant=? and user=? and ts>=? and severity!='info' order by ts",
                        tenant, user, since)
    meds = [f"{m['data']['name']} {m['data'].get('dose', '')} at {', '.join(m['data'].get('times') or [])}".strip()
            for m in store.rows("select * from profile where tenant=? and user=? and kind='medication'", tenant, user)]
    pick = lambda k: [a["text"] for a in acts if a["kind"] == k]
    return {"medicines_scheduled": meds, "doses_taken": pick("dose_taken"), "doses_missed": pick("dose_missed"),
            "scams_warned": pick("scam"), "actions": pick("action")[-8:], "she_said": pick("turn")[-6:],
            "family_alerts": [f"{a['severity']}: {a['text'][:120]}" for a in alerts][-5:]}


def plain(name: str, f: dict) -> str:
    """No-LLM fallback (also what tests see)."""
    out = [f"{name}:"]
    out.append(f"- Medicines: {len(f['doses_taken'])} taken, {len(f['doses_missed'])} missed"
               + (f" ({'; '.join(f['doses_missed'])})" if f["doses_missed"] else ""))
    if f["scams_warned"]:
        out.append(f"- Scams blocked: {len(f['scams_warned'])}")
    if f["actions"]:
        out.append(f"- Did: {'; '.join(f['actions'][-3:])}")
    out.append(f"- Talked with Maga {len(f['she_said'])} times" if f["she_said"] else "- Quiet day with Maga")
    return "\n".join(out)


async def write_summary(v, name: str, f: dict) -> str:
    if not v.real.get("brain"):
        return plain(name, f)
    try:
        from brain import llm
        fast, _ = llm.models()
        text = ""
        async for ev in llm.stream(fast, SUMMARY_SYS, [{"role": "user", "content": [
                {"text": f"Parent: {name}\nFacts (JSON): {json.dumps(f, ensure_ascii=False)}"}]}], max_tokens=300):
            text += ev if isinstance(ev, str) else ""
        return f"{name}:\n{text.strip()}" if text.strip() else plain(name, f)
    except Exception:
        log.exception("summary LLM failed; sending the plain version")
        return plain(name, f)


async def summary(v, tenant: str, send: bool = True) -> dict[str, str]:
    """One message per guardian covering the elders of their household, since midnight. Returns {guardian: text}."""
    since = time.mktime(time.strptime(time.strftime("%Y-%m-%d"), "%Y-%m-%d"))
    out = {}
    for h in store.rows("select id from households where tenant=?", tenant):
        users = store.rows("select * from users where tenant=? and household=?", tenant, h["id"])
        elders = [u for u in users if u["role"] == "elder"]
        if not elders:
            continue
        parts = [await write_summary(v, u["name"] or u["id"], day_facts(tenant, u["id"], since)) for u in elders]
        text = f"{store.SUMMARY_MARKER} {time.strftime('%d %b')}\n\n" + "\n\n".join(parts)
        for g in (u for u in users if u["role"] == "guardian"):
            out[g["id"]] = text
            if send:
                store.telegram("", text, raw=True)
                store.insert("summaries", tenant=tenant, guardian=g["id"], text=text, ts=time.time())  # the web's letters  # ponytail: one TELEGRAM_CHAT_ID for all guardians; per-guardian chat ids when there are two sons
    return out


async def loop(v):
    """Every TICK_S: start the reminders whose time is now, and the summary at SUMMARY_AT. Each fires once a day."""
    fired: set = set()
    while True:
        day, hhmm = time.strftime("%Y-%m-%d"), time.strftime("%H:%M")
        try:
            for m in store.rows("select p.* from profile p join users u on u.tenant=p.tenant and u.id=p.user "
                                "where p.kind='medication' and u.role='elder'"):
                for at in m["data"].get("times") or []:
                    if at == hhmm and (day, m["id"], at) not in fired:
                        fired.add((day, m["id"], at))
                        spawn(run(Reminder(v, m["tenant"], m["user"], m["data"], at)))
            if hhmm == SUMMARY_AT and (day, "summary") not in fired:
                fired.add((day, "summary"))
                for t in store.rows("select id from tenants"):
                    spawn(summary(v, t["id"]))
        except Exception:
            log.exception("proactive tick failed")
        await asyncio.sleep(TICK_S)
