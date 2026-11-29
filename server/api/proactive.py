"""Proactive Maga (docs/decisions.md #38): medicine reminders at their times and the 8 PM summary to the guardians.

Reminder: at the medication's time, say it and ask 'दवाई ले ली?' (card + voice). Not taken after RETRY_S: a gentle
second reminder. Still not taken at ESCALATE_S: a guardian alert (app + Telegram) and a missed dose_event.
'ले ली' counts any time while the reminder is open (session.py routes it here).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
import uuid

from core.contracts import ToolCall

from . import session, store

log = logging.getLogger("api.proactive")

RETRY_S = float(os.environ.get("REMIND_RETRY_S", "600"))  # +10 min: gentle second reminder
ESCALATE_S = float(os.environ.get("REMIND_ESCALATE_S", "1800"))  # +30 min: tell the guardian
SUMMARY_AT = os.environ.get("SUMMARY_AT", "20:00")  # daily summary to each guardian (local time)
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
        await record_dose(self.v, self.tenant, self.user, self.med, self.slot, status, via)


async def record_dose(v, tenant: str, user: str, med: dict, slot_: str, status: str, via: str = "") -> bool:
    """The one place a dose lands: the doses row (the son's Today), activity, and the engine's dose_event.
    A 'taken' after a 'missed' for the same medicine and slot (within 18 h) supersedes it and is marked late.
    A second 'taken' for the same medicine and slot within 10 min is the same dose, logged once. Returns False then."""
    now, name = time.time(), med.get("name") or "medicine"
    label = f"{name} {med.get('dose', '')}".strip()
    if status == "taken" and store.one(
        "select id from doses where tenant=? and user=? and medication=? and slot=? and status='taken' and ts>?",
        tenant,
        user,
        name,
        slot_,
        now - 600,
    ):
        return False
    late = 0
    if status == "taken":
        missed = store.one(
            "select id from doses where tenant=? and user=? and medication=? and slot=? and status='missed' "
            "and superseded=0 and ts>? order by ts desc limit 1",
            tenant,
            user,
            name,
            slot_,
            now - 18 * 3600,
        )
        if missed:
            store.update("doses", {"id": missed["id"]}, superseded=1)
            late = 1
    store.insert("doses", tenant=tenant, user=user, medication=name, status=status, slot=slot_, ts=now, via=via, late=late)
    store.log_activity(tenant, user, f"dose_{status}", f"{label} ({slot_}){' late' if late else ''}{' via ' + via if via else ''}")
    try:
        await v.engine.write(
            tenant,
            user,
            f"{user} {'took' if status == 'taken' else 'missed'} {label} ({slot_} dose)"
            f"{' late' if late else ''} at {time.strftime('%H:%M')}.",
            "dose_event",
            {"medication": name, "status": status, "ts": now, "slot": slot_, "via": via, "late": bool(late)},
        )
    except Exception:
        log.exception("dose_event write failed")
    return True


def due_med(tenant: str, user: str, name: str = "") -> tuple[dict | None, str]:
    """(medication data, slot) for a dose she reports: the named medicine, else the one due nearest now."""
    meds = [m["data"] for m in store.rows("select data from profile where tenant=? and user=? and kind='medication'", tenant, user)]
    if name:
        meds = [m for m in meds if name.lower() in m["name"].lower() or m["name"].lower() in name.lower()] or meds
    now = time.localtime()
    mins = now.tm_hour * 60 + now.tm_min
    best = min(
        ((abs(int(t[:2]) * 60 + int(t[3:]) - mins), m, t) for m in meds for t in (m.get("times") or ["12:00"])),
        default=None,
        key=lambda x: x[0],
    )
    return (best[1], slot(best[2])[0]) if best else (None, slot(time.strftime("%H:%M"))[0])


def lines(user: dict, settings: dict, r: Reminder) -> tuple[str, str, str]:
    """(first reminder, gentle second, question) in her language."""
    spoken = r.med.get("spoken") or r.label
    a = session.address(r.tenant, r.user, user.get("lang", "hi-IN"))
    if user.get("lang", "hi-IN").startswith("hi"):
        return (
            f"{a}, {r.slot_hi} की दवाई का समय हो गया। {spoken} लीजिए।",
            f"{a}, याद दिला रहा हूँ, {spoken} अभी बाकी है। ले लीजिए।",
            "दवाई ले ली?",
        )
    return (
        f"{a}, it's time for your {r.slot} medicine. Please take {r.label}.",
        f"{a}, just a reminder: {r.label} is still pending.",
        "Have you taken it?",
    )


async def nudge(r: Reminder, second: bool):
    user = store.one("select * from users where tenant=? and id=?", r.tenant, r.user) or {}
    first, again, question = lines(user, store.settings(r.tenant, r.user), r)
    for s in list(session.CONNECTED.get((r.tenant, r.user), ())):
        s.sit.note(f"reminded her to take {r.label} ({r.slot})")
        try:
            if await s.remind(again if second else first, question, kind="reminder", medication=r.label, user=r.user):
                r.take(s.confirm_via or "card")
                await s.announce(s.fixed("dose_noted", "बहुत अच्छा, मैंने लिख लिया है।"))  # F10: say it's noted
        except Exception:
            log.exception("reminder speech failed")
        if r.done.is_set():
            return


async def run(r: Reminder, retry_s: float = RETRY_S, escalate_s: float = ESCALATE_S):
    key = (r.tenant, r.user)
    session.REMINDERS.setdefault(key, []).append(r)
    store.log_activity(r.tenant, r.user, "reminder", f"{r.label} ({r.slot})")
    loop = asyncio.get_running_loop()
    t0 = loop.time()  # both clocks start when the reminder goes out; the card's own 60 s timeout never delays them

    async def taken_by(deadline: float) -> bool:
        try:
            await asyncio.wait_for(r.done.wait(), max(0.0, deadline - loop.time()))
            return True
        except TimeoutError:
            return False

    nudges = [spawn(nudge(r, second=False))]
    try:
        if await taken_by(t0 + retry_s):
            return
        nudges.append(spawn(nudge(r, second=True)))  # replaces the first card if it's still up
        if await taken_by(t0 + escalate_s):
            return
        r.status = "missed"
        await r.dose_event("missed")
        w = store.who(r.tenant, r.user)
        store.add_alert(
            r.tenant,
            r.user,
            "attention",
            f"{w['name']} hasn't taken {w['her']} {r.slot} medicine, {r.label}, due at {store.clock_hhmm(r.at)}. "
            f"Maga reminded {w['him']} twice.",
        )
    finally:
        session.REMINDERS.get(key, []).remove(r)
        if not r.done.is_set():
            for s in list(session.CONNECTED.get(key, ())):
                s.drop_proactive()  # close a card nobody answered; its nudge then ends on its own


def find_med(tenant: str, user: str, name: str = "") -> dict | None:
    meds = store.rows("select * from profile where tenant=? and user=? and kind='medication' order by id", tenant, user)
    hit = [m for m in meds if name.lower() in m["data"]["name"].lower()] if name else meds
    return hit[0] if hit else None


def remind_now(v, tenant: str, user: str, med: dict, retry_s: float = RETRY_S, escalate_s: float = ESCALATE_S) -> Reminder:
    times = med["data"].get("times") or [time.strftime("%H:%M")]
    r = Reminder(v, tenant, user, med["data"], times[0])
    spawn(run(r, retry_s, escalate_s))
    return r


# --- routine nudges (docs/decisions.md #46c): one gentle offer at a routine's time -------------------------

DAYS = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
    "somvar": 0,
    "mangalvar": 1,
    "budhvar": 2,
    "guruvar": 3,
    "shukravar": 4,
    "shanivar": 5,
    "ravivar": 6,
    "सोमवार": 0,
    "मंगलवार": 1,
    "बुधवार": 2,
    "गुरुवार": 3,
    "शुक्रवार": 4,
    "शनिवार": 5,
    "रविवार": 6,
}
PARTS = {
    "morning": "07:00",
    "afternoon": "14:00",
    "evening": "18:00",
    "night": "21:00",
    "सुबह": "07:00",
    "दोपहर": "14:00",
    "शाम": "18:00",
    "रात": "21:00",
}


def parse_schedule(text: str) -> tuple[set[int] | None, str | None]:
    """'daily at 7:00 AM' -> (None, '07:00'); 'every Tuesday' -> ({1}, '09:00'); 'daily in the evening' -> (None, '18:00')."""
    t = text.lower()
    days = {d for name, d in DAYS.items() if name in t} or None
    at = None
    if m := re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", t):
        h = int(m[1]) % 12 + (12 if m[3] == "pm" else 0)
        at = f"{h:02d}:{m[2] or '00'}"
    elif m := re.search(r"\b(\d{1,2}):(\d{2})\b", t):
        at = f"{int(m[1]):02d}:{m[2]}"
    else:
        at = next((v for k, v in PARTS.items() if k in t), None)
    return days, at or ("09:00" if days else None)


def favourite_video(s, tenant: str, user: str) -> dict:
    """What to play: the last video she watched (learned from actions), else a preference ('especially X'), else bhajans."""
    for a in reversed(s.sit.actions if s else []):
        if a.get("tool") == "play_youtube" and a.get("ok") and a.get("ref"):
            ref = a["ref"]
            return {k: v for k, v in {"video_id": ref.get("video_id"), "query": ref.get("title")}.items() if v}
    for p in store.rows("select data from profile where tenant=? and user=? and kind='preference'", tenant, user):
        if m := re.search(r"especially ([^,.;]+)", p["data"].get("text", ""), re.I):
            return {"query": m[1].strip()}
    return {"query": "bhajan"}


def offer(routine: dict, user: dict, settings: dict, s) -> tuple[str, str, ToolCall | None]:
    """(question, ack, action) for a routine, in her language. Only bhajans, temple and news have an action."""
    title = f"{routine['title']} {routine.get('details', '')}".lower()
    _, at = parse_schedule(routine.get("schedule", ""))
    part_hi = slot(at or "09:00")[1]
    hi = user.get("lang", "hi-IN").startswith("hi")
    a = session.address(routine["tenant"], routine["user"], "hi-IN" if hi else "en-IN")
    new = lambda name, args: ToolCall(f"nudge-{uuid.uuid4().hex[:8]}", name, args)
    if "bhajan" in title or "भजन" in title:
        return (
            (f"{a}, {part_hi} के भजन लगा दूँ?" if hi else f"{a}, shall I put on your {slot(at or '07:00')[0]} bhajans?"),
            ("लगा रहा हूँ।" if hi else "Putting them on."),
            new("play_youtube", favourite_video(s, routine["tenant"], routine["user"])),
        )
    if "temple" in title or "mandir" in title or "मंदिर" in title:
        return (
            (f"{a}, आज मंदिर जाने का दिन है। रास्ता दिखा दूँ?" if hi else f"{a}, it's your temple day. Shall I show the way?"),
            ("रास्ता खोल रहा हूँ।" if hi else "Opening the way."),
            new("open_maps", {"query": "temple near me", "mode": "search"}),
        )
    if "news" in title or "समाचार" in title:
        return (
            (f"{a}, समाचार का समय हो गया। लगा दूँ?" if hi else f"{a}, it's news time. Shall I put it on?"),
            ("समाचार लगा रहा हूँ।" if hi else "Putting the news on."),
            new("play_youtube", {"query": "आज की हिंदी खबरें"}),
        )
    if "walk" in title or "सैर" in title:
        return (
            (f"{a}, {part_hi} की सैर का समय हो गया। आज चलेंगे?" if hi else f"{a}, it's time for your walk. Going today?"),
            ("बहुत अच्छा, आराम से जाइए।" if hi else "Lovely, take it easy."),
            None,
        )
    return (
        (f"{a}, {routine['title']} का समय हो गया।" if hi else f"{a}, it's time for {routine['title']}. Shall we?"),
        ("ठीक है।" if hi else "Okay."),
        None,
    )


async def nudge_routine(v, routine: dict) -> bool:
    """Offer once, only if her app is connected and Maga isn't in the middle of something. True if she said yes."""
    sessions = [s for s in session.CONNECTED.get((routine["tenant"], routine["user"]), ()) if not s.busy()]
    if not sessions:
        return False
    s = sessions[0]
    user = store.one("select * from users where tenant=? and id=?", routine["tenant"], routine["user"]) or {}
    question, ack, call = offer(routine, user, store.settings(routine["tenant"], routine["user"]), s)
    s.sit.note(f"offered: {routine['title']}")
    store.log_activity(routine["tenant"], routine["user"], "nudge", routine["title"])
    if await s.remind("", question):
        await s.act(ack, call)
        return True
    return False


# --- daily summary ---------------------------------------------------------------------

SUMMARY_SYS = (
    "You write a short evening update for a grown-up son about one elderly parent, from the facts given. "
    "At most 5 short lines, plain text, no markdown, no greetings, no headings. First line: anything he should act "
    "on (a missed medicine, a scam), if any. Then medicines taken, scams blocked, what they did with Maga. "
    "Say only what the facts show; never give medical advice; say 'Quiet day.' only if nothing happened."
)


def day_facts(tenant: str, user: str, since: float) -> dict:
    acts = store.rows("select kind, text from activity where tenant=? and user=? and ts>=? order by ts", tenant, user, since)
    alerts = store.rows(
        "select severity, text from alerts where tenant=? and user=? and ts>=? and severity!='info' order by ts", tenant, user, since
    )
    meds = [
        f"{m['data']['name']} {m['data'].get('dose', '')} at {', '.join(m['data'].get('times') or [])}".strip()
        for m in store.rows("select * from profile where tenant=? and user=? and kind='medication'", tenant, user)
    ]
    pick = lambda k: [a["text"] for a in acts if a["kind"] == k]
    return {
        "medicines_scheduled": meds,
        "doses_taken": pick("dose_taken"),
        "doses_missed": pick("dose_missed"),
        "scams_warned": pick("scam"),
        "actions": pick("action")[-8:],
        "she_said": pick("turn")[-6:],
        "family_alerts": [f"{a['severity']}: {a['text'][:120]}" for a in alerts][-5:],
    }


def plain(name: str, f: dict) -> str:
    """No-LLM fallback (also what tests see): short plain sentences, the thing to act on first."""
    out = [f"{name}:"]
    missed = [re.sub(r" via .*$", "", m) for m in f["doses_missed"]]
    if missed:
        out.append(f"{name} missed {'; '.join(missed)}.")
    n = len(f["doses_taken"])
    out.append(f"{name} took {n} medicine dose{'s' if n != 1 else ''} with Maga today." if n else "")
    if f["scams_warned"]:
        k = len(f["scams_warned"])
        out.append(f"Maga stopped {k} scam message{'s' if k != 1 else ''}.")
    if f["actions"]:
        out.append(f"With Maga: {'; '.join(f['actions'][-3:])}.")
    if not (missed or n or f["scams_warned"] or f["actions"]):
        out.append("Quiet day." if not f["she_said"] else f"{name} chatted with Maga {len(f['she_said'])} times.")
    return "\n".join(line for line in out if line)


async def write_summary(v, name: str, f: dict) -> str:
    if not v.real.get("brain"):
        return plain(name, f)
    try:
        from brain import llm

        fast, _ = llm.models()
        text = ""
        async for ev in llm.stream(
            fast,
            SUMMARY_SYS,
            [{"role": "user", "content": [{"text": f"Parent: {name}\nFacts (JSON): {json.dumps(f, ensure_ascii=False)}"}]}],
            max_tokens=300,
        ):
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
        text = f"{store.SUMMARY_MARKER}, {time.strftime('%d %B').lstrip('0')}\n\n" + "\n\n".join(parts)
        for g in (u for u in users if u["role"] == "guardian"):
            out[g["id"]] = text
            if send:
                if store.telegram_on(tenant):
                    store.telegram("", text, raw=True)
                store.insert(
                    "summaries", tenant=tenant, guardian=g["id"], text=text, ts=time.time()
                )  # the web's letters  # ponytail: one TELEGRAM_CHAT_ID for all guardians; per-guardian chat ids when there are two sons
    return out


async def loop(v):
    """Every TICK_S: start the reminders whose time is now, and the summary at SUMMARY_AT. Each fires once a day."""
    fired: set = set()
    while True:
        day, hhmm = time.strftime("%Y-%m-%d"), time.strftime("%H:%M")
        try:
            for m in store.rows(
                "select p.* from profile p join users u on u.tenant=p.tenant and u.id=p.user where p.kind='medication' and u.role='elder'"
            ):
                for at in m["data"].get("times") or []:
                    if at == hhmm and (day, m["id"], at) not in fired:
                        fired.add((day, m["id"], at))
                        spawn(run(Reminder(v, m["tenant"], m["user"], m["data"], at)))
            for r in store.rows("select r.* from routines r join users u on u.tenant=r.tenant and u.id=r.user where u.role='elder'"):
                days, at = parse_schedule(r["schedule"])
                if at == hhmm and (days is None or time.localtime().tm_wday in days) and (day, "r", r["id"]) not in fired:
                    fired.add((day, "r", r["id"]))
                    spawn(nudge_routine(v, r))
            if hhmm == SUMMARY_AT and (day, "summary") not in fired:
                fired.add((day, "summary"))
                for t in store.rows("select id from tenants"):
                    spawn(summary(v, t["id"]))
        except Exception:
            log.exception("proactive tick failed")
        await asyncio.sleep(TICK_S)
