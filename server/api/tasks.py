"""Family tasks (docs/decisions.md #55, docs/contracts.md 'Family tasks'): the son asks from the web app, Maga does it on her phone,
the son approves the critical tap (Book/Pay). Brain runs the flow (brain.run_task) inside her live session; backend
owns state, steps, approvals, Telegram lines, and the medicine tasks (reminders are backend's)."""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
import re
import secrets
import time
from collections import OrderedDict

from core import agenteye
from core.contracts import Turn

from . import proactive, session, store

log = logging.getLogger("api.tasks")

APPROVE_TIMEOUT_S = 300
APPROVALS: dict[str, asyncio.Future] = {}  # task id -> the son's answer
TASKS: set[asyncio.Task] = set()
RUNNING: dict[str, asyncio.Task] = {}  # task id -> its run(); cancelling it cancels brain's stream in her session
CANCELLED: set[str] = set()
ACTIVE = ("queued", "running", "needs_approval")
SCREENS: OrderedDict[str, bytes] = OrderedDict()  # task id -> latest JPEG of her screen (the son watches it)
SCREEN_MAX_BYTES, SCREEN_TASKS = 200_000, 30


def put_screen(tenant: str, user: str, tid: str, jpeg_b64: str):
    t = get(tid)
    if not t or (t["tenant"], t["user"]) != (tenant, user) or t["state"] not in ACTIVE:
        return  # only her own task, only while it runs
    try:
        jpeg = base64.b64decode(jpeg_b64, validate=True)
    except (binascii.Error, ValueError):
        log.warning("task_screen for %s: not base64", tid)
        return
    if len(jpeg) > SCREEN_MAX_BYTES or not jpeg.startswith(b"\xff\xd8"):
        log.warning("task_screen for %s dropped (%d bytes or not a JPEG)", tid, len(jpeg))
        return
    SCREENS[tid] = jpeg
    SCREENS.move_to_end(tid)
    while len(SCREENS) > SCREEN_TASKS:
        SCREENS.popitem(last=False)


def cancel(tid: str) -> dict | None:
    """The son stopped it: brain's stream is cancelled at its next await, she hears a kind line."""
    t = get(tid)
    if not t or t["state"] not in ACTIVE:
        return None
    CANCELLED.add(tid)
    step(tid, "You stopped it")
    t = update(tid, state="cancelled")
    if (fut := APPROVALS.get(tid)) and not fut.done():
        fut.set_result(False)
    if (job := RUNNING.get(tid)) and not job.done():
        job.cancel()  # a family task: its run() owns her turn slot, so this stops brain and closes her card
    elif sid := VOICE.get(tid):  # her voice ride: stop the turn that owns it, like a barge-in
        stop_voice_ride(t, sid)
    return t


VOICE: dict[str, str] = {}  # voice ride task id -> the session id whose turn runs it (brain.task_hooks start)


def stop_voice_ride(t: dict, sid: str):
    """The son pressed Stop on her voice ride: cancel the turn running it (brain stops; no more taps), close any open
    card (confirm_done false, sent by the cancelled confirm), and tell her in one line."""
    for s in list(session.CONNECTED.get((t["tenant"], t["user"]), ())):
        if s.id != sid:
            continue
        for cid, (name, fut) in list(s.pending.items()):
            if name == "confirm" and not fut.done():
                fut.cancel()  # resolved as declined: the app gets confirm_done {confirmed:false}
        if s.turn_task and not s.turn_task.done():
            s.turn_task.cancel()
        who = store.who(t["tenant"], t["user"])
        line = f"ठीक है {session.address(t['tenant'], t['user'], 'hi-IN')}, {guardian_hi(t['tenant'], t['user'])} ने गाड़ी रोक दी है।"
        s.spawn(s.announce(line if s.home_lang.startswith("hi") else f"Okay {who['name']}, the ride has been stopped by your family."))


def guardian_hi(tenant: str, user: str) -> str:
    """The son's name as she says it: MAGA_GUARDIAN_HI, else a Devanagari alias of the guardian, else his name."""
    import os

    if os.environ.get("MAGA_GUARDIAN_HI"):
        return os.environ["MAGA_GUARDIAN_HI"]
    h = (store.one("select household from users where tenant=? and id=?", tenant, user) or {}).get("household")
    g = store.one("select name, aliases from users where tenant=? and household=? and role='guardian' order by id", tenant, h)
    if not g:
        return "घरवालों"
    names = list(g.get("aliases") or [])
    for p in store.rows("select aliases from people where tenant=? and user=? and name=?", tenant, user, g["name"]):
        names += p["aliases"]
    return next((n for n in names if re.search(r"[\u0900-\u097F]", n)), g["name"])


def get(tid: str) -> dict | None:
    return store.one("select * from tasks where id=?", tid)


def update(tid: str, **vals) -> dict:
    vals["updated"] = time.time()
    store.update("tasks", {"id": tid}, **{k: (json.dumps(v) if k == "result" and isinstance(v, str) else v) for k, v in vals.items()})
    t = get(tid)
    if "state" in vals:
        banner(t)
        agenteye.task_state(t)
    return t


PLACES = [
    (r"temple|mandir|मंदिर", "मंदिर", "the temple"),
    (r"hospital|अस्पताल", "अस्पताल", "the hospital"),
    (r"clinic|doctor|डॉक्टर", "डॉक्टर", "the doctor"),
    (r"market|bazaar|बाज़ार", "बाज़ार", "the market"),
    (r"station", "स्टेशन", "the station"),
    (r"airport", "हवाई अड्डे", "the airport"),
    (r"\bhome\b|घर", "घर", "home"),
]
ITEMS = [
    (r"milk|doodh|दूध", "दूध", "milk"),
    (r"atta|flour|आटा", "आटा", "atta"),
    (r"vegetable|sabzi|सब्ज़ी", "सब्ज़ी", "vegetables"),
    (r"fruit|फल", "फल", "fruit"),
    (r"rice|chawal|चावल", "चावल", "rice"),
]


def title(t: dict, lang: str = "hi-IN") -> str:
    """A short phrase for her banner, from the expert plus the place or item: 'मंदिर की गाड़ी', 'भजन', 'दवाई की याद', 'राशन'."""
    req, hi = t["request"].lower(), lang.startswith("hi")
    if t["expert"] == "ride":
        place = next((p for rx, *p in PLACES if re.search(rx, req)), None)
        return (f"{place[0]} की गाड़ी" if place else "गाड़ी") if hi else (f"Ride to {place[1]}" if place else "A ride")
    if t["expert"] == "youtube":
        if re.search(r"bhajan|chalisa|aarti|kirtan|भजन|आरती", req):
            return "भजन" if hi else "Bhajans"
        return ("समाचार" if hi else "The news") if re.search(r"news|खबर|समाचार", req) else ("वीडियो" if hi else "A video")
    if t["expert"] == "groceries":
        items = [i for rx, *i in ITEMS if re.search(rx, req)][:2]
        if not items:
            return "राशन" if hi else "Groceries"
        return " और ".join(i[0] for i in items) if hi else " and ".join(i[1] for i in items).capitalize()
    if t["expert"] == "medicine":
        if re.search(r"\b(mark|taken|took|gave|given)\b", req):
            return "दवाई" if hi else "Medicine"
        return "दवाई की याद" if hi else "Medicine reminder"
    return "काम" if hi else "A task"


def banner(t: dict):
    """Her phone shows 'रवि की ओर से: <title>' and, at needs_approval, 'रवि से पूछ रहा हूँ…'."""
    for s in list(session.CONNECTED.get((t["tenant"], t["user"]), ())):
        s.spawn(s.send(type="task", id=t["id"], title=title(t, s.speak_lang), state=t["state"]))


def step(tid: str, text: str):
    t = get(tid)
    update(tid, steps=[*t["steps"], {"ts": time.time(), "text": str(text)}])


def tell_son(t: dict, text: str):
    if store.telegram_on(t["tenant"]):
        store.telegram("", f"{store.MARKER} {text}", raw=True)


def create(v, tenant: str, user: str, expert: str, request: str, asker: str) -> dict:
    tid = f"t-{secrets.token_hex(5)}"
    now = time.time()
    live = [s for s in session.CONNECTED.get((tenant, user), ())]
    store.insert(
        "tasks",
        id=tid,
        tenant=tenant,
        user=user,
        expert=expert,
        request=request,
        asker=asker,
        state="queued" if live else "offline",
        steps=[],
        created=now,
        updated=now,
    )
    if not live:
        w = store.who(tenant, user)
        step(
            tid, f"{w['name']}'s phone isn't connected to Maga right now, so nothing was done. Try again when {w['her']} Maga app is open."
        )
        return get(tid)
    t = asyncio.create_task(run(v, live[0], tid))
    TASKS.add(t)
    t.add_done_callback(TASKS.discard)
    return get(tid)


async def run(v, s, tid: str, action: str | None = None):
    t = get(tid)
    RUNNING[tid] = asyncio.current_task()
    agenteye.enter(f"task-{tid}", "family-task")  # its model/tool/expert events land in the task's session
    try:
        if t["expert"] == "medicine":
            await medicine(v, s, t)
            return
        f = getattr(v.brain, "cancel_ride" if action == "cancel_ride" else "run_task", None)
        if not callable(f):
            log.warning("brain.run_task is missing; family task %s can't run", tid)
            update(tid, state="failed", error="Maga can't do this kind of task yet.")
            return
        task = {"id": tid, "expert": t["expert"], "request": t["request"], "asker": t["asker"]}
        if action == "cancel_ride":  # the son asked to cancel a booked ride: brain drives Cancel ride -> reason -> Confirm
            task |= {"action": "cancel_ride", "result": {"trip": trip_of(t)}}
        from . import family

        family.log_expert_use(t["tenant"], t["user"], t["expert"], t["request"], "family")
        declined = []

        async def ask_family(question: str, detail: dict | None = None) -> bool:
            detail = detail or {}
            if action == "cancel_ride" and not detail.get("fee"):
                step(tid, f"Confirmed for you: {question}")  # his cancel request is the yes; a fee asks him again
                return True
            loop = asyncio.get_running_loop()
            fut = APPROVALS[tid] = loop.create_future()
            update(tid, state="needs_approval", approval={"question": question, "detail": detail, "fare": detail.get("fare")})
            step(tid, f"Waiting for your OK: {question}")
            tell_son(
                get(tid), f"Maga needs your OK for {store.who(t['tenant'], t['user'])['name']}: {question} Open Maga for Family to approve."
            )
            try:
                ok = bool(await asyncio.wait_for(fut, APPROVE_TIMEOUT_S))
            except TimeoutError:
                ok = False
                step(tid, "No answer in 5 minutes, so Maga stopped.")
            finally:
                APPROVALS.pop(tid, None)
            if tid in CANCELLED:
                return False
            if not ok:
                declined.append(question)
            update(tid, state="running" if ok else "declined")
            return ok

        turn = Turn(
            tenant=t["tenant"],
            user=t["user"],
            session=s.id,
            text=t["request"],
            lang=s.home_lang,
            ts=time.time(),
            native="",
            speaker=s.voice,
        )
        update(tid, state="running")
        await s.family_task(f(turn, task, lambda text: step(tid, text), ask_family))
        if tid in CANCELLED:
            return
        # brain leaves the outcome: task['result'] = {ok, state: done|failed|declined|cancelled, reason} (or a plain result)
        res = task.get("result")
        out = res if isinstance(res, dict) and "state" in res else {}
        end, reason = task.get("state") or out.get("state"), task.get("reason") or out.get("reason")
        if action == "cancel_ride" and end == "booked":  # he kept it (a cancellation fee he declined)
            update(tid, state="booked", error=None)
            step(tid, reason or "Kept the ride.")
            return
        if end in ("booked", "ride_cancelled"):
            finish(tid, end, reason, out.get("trip") or task.get("trip") or trip_of(t))
            return
        if action == "cancel_ride":  # Uber didn't confirm the cancel: the ride is still booked
            update(tid, state="booked", error=reason or "Maga couldn't cancel the ride.")
            step(tid, f"Maga couldn't cancel the ride: {reason or 'Uber did not confirm it.'}")
            tell_son(
                get(tid),
                f"Maga couldn't cancel {store.who(t['tenant'], t['user'])['name']}'s ride: "
                f"{reason or 'Uber did not confirm it.'} It is still booked.",
            )
            return
        if end == "cancelled":
            update(tid, state="cancelled", result=reason)
            return
        if declined or end == "declined":
            update(tid, state="declined", result=reason or (res if not out else None))
            return
        if end == "failed" or (end != "done" and not res):  # stuck, missing app, nothing found...
            update(tid, state="failed", error=reason or "Maga stopped before it was finished.")
            tell_son(
                get(tid),
                f"Maga couldn't finish this for {store.who(t['tenant'], t['user'])['name']}: "
                f"{reason or 'it stopped before it was finished.'}",
            )
            return
        final = reason or (res if not out else None) or "Done."
        update(tid, state="done", result=final)
        tell_son(get(tid), f"Done for {store.who(t['tenant'], t['user'])['name']}: {t['request']}. {_text(final)}".strip())
    except asyncio.CancelledError:
        if tid not in CANCELLED:
            raise  # her session went away, not the son
        ride_hi = t.get("expert") == "ride" and s.home_lang.startswith("hi")  # same words as Stop on her own voice ride
        s.spawn(
            s.announce(
                f"ठीक है {session.address(t['tenant'], t['user'], 'hi-IN')}, {guardian_hi(t['tenant'], t['user'])} ने गाड़ी रोक दी है।"
                if ride_hi
                else s.fixed("cancelled", "ठीक है, मैंने रोक दिया।")
            )
        )
    except Exception as e:
        log.exception("family task %s failed", tid)
        if tid not in CANCELLED:
            update(tid, state="failed", error=f"Maga couldn't finish this: {str(e)[:150] or type(e).__name__}.")
    finally:
        RUNNING.pop(tid, None)


def trip_of(t: dict) -> dict:
    r = t.get("result")
    return (r.get("trip") or {}) if isinstance(r, dict) else {}


def trip_text(trip: dict) -> str:
    """'Uber Auto to the temple, about ₹142. Driver Ramesh Kumar, car KA 01 AB 1234, OTP 4271, arriving in 4 min.'"""
    head = " ".join(x for x in (trip.get("vehicle"), f"to {trip['place']}" if trip.get("place") else "") if x)
    head += f", {trip['fare']}" if trip.get("fare") else ""
    tail = ", ".join(
        x
        for x in (
            f"Driver {trip['driver']}" if trip.get("driver") else "",
            f"car {trip['plate']}" if trip.get("plate") else "",
            f"OTP {trip['otp']}" if trip.get("otp") else "",  # the son's own family ride: he needs it
            f"arriving in {trip['eta']}" if trip.get("eta") else "",
        )
        if x
    )
    return ". ".join(x for x in (head, tail) if x) + ("." if head or tail else "")


TRIP_KEYS = ("vehicle", "place", "fare", "driver", "plate", "otp", "eta")


def finish(tid: str, state: str, reason: str | None, trip: dict | None):
    """A ride's end: 'booked' (with the trip and OTP) or 'ride_cancelled'. The son gets the same line in the app and Telegram."""
    t = get(tid)
    trip = {k: trip[k] for k in TRIP_KEYS if trip and trip.get(k) not in (None, "")}
    who = store.who(t["tenant"], t["user"])["name"]
    if state == "booked":
        text = f"Booked for {who}: {trip_text(trip)}" if trip else (reason or f"Booked for {who}.")
    else:
        text = reason or f"{who}'s ride was cancelled."
    update(tid, state=state, result={"text": reason or text, "trip": trip}, error=None)
    step(tid, text)
    store.add_alert(t["tenant"], t["user"], "info", text, notify=False)  # the dashboard's alert list
    tell_son(get(tid), text)


def cancel_ride(v, tid: str) -> dict | None:
    """The son cancels a booked ride: brain runs Uber's cancel flow on her phone (his request is the yes)."""
    t = get(tid)
    if not t or t["state"] != "booked":
        return None
    live = list(session.CONNECTED.get((t["tenant"], t["user"]), ()))
    if not live:
        step(tid, "Her phone isn't connected to Maga right now, so the ride couldn't be cancelled from here.")
        return {**get(tid), "offline": True}
    step(tid, "You asked Maga to cancel the ride")
    update(tid, state="running")
    job = asyncio.create_task(run(v, live[0], tid, action="cancel_ride"))
    TASKS.add(job)
    job.add_done_callback(TASKS.discard)
    return get(tid)


def begin_voice(tenant: str, user: str, expert: str, request: str) -> dict:
    """Her own voice started a ride: the same task row as a family task (asker = her), so the dashboard shows it live."""
    tid = f"t-{secrets.token_hex(5)}"
    now = time.time()
    store.insert(
        "tasks",
        id=tid,
        tenant=tenant,
        user=user,
        expert=expert or "ride",
        request=request[:500],
        asker=user,
        state="queued",
        steps=[],
        created=now,
        updated=now,
    )
    update(tid, state="running")
    return get(tid)


def hooks() -> dict:
    """brain.task_hooks (brain b23a3e6): her voice ride becomes a task row the son sees live, like his own requests."""

    async def start(turn, task):
        t = begin_voice(turn.tenant, turn.user, task.get("expert") or "ride", task.get("request") or turn.native or turn.text)
        task["id"] = t["id"]
        tid = t["id"]
        VOICE[tid] = turn.session  # Stop on the dashboard cancels this session's turn
        return lambda text: step(tid, text) if tid not in CANCELLED else None

    async def end(turn, task):  # may come again for the same task: a later turn continues the ride
        t = get(str(task.get("id") or ""))
        if not t or t["id"] in CANCELLED:  # the son stopped it: 'cancelled' stands, never overwritten
            return
        r = task.get("result") or {}
        state, reason = r.get("state"), r.get("reason")
        if state in ("booked", "ride_cancelled"):
            if t["state"] != state or trip_of(t) != (r.get("trip") or trip_of(t)):  # once per outcome, no repeat Telegram
                finish(t["id"], state, reason, r.get("trip") or trip_of(t))
        elif state == "failed":
            update(t["id"], state="failed", error=reason or "Maga stopped before it was finished.")
        elif state in ("declined", "cancelled"):
            update(t["id"], state=state, result=reason)
        if reason and state != "booked":
            step(t["id"], reason)

    return {"start": start, "end": end}


RESULT_WORDS = {
    "driver": "Driver {}",
    "car": "car {}",
    "plate": "car {}",
    "vehicle": "{}",
    "trip": "{}",
    "eta": "arriving in {}",
    "fare": "fare {}",
    "total": "total {}",
    "order": "{}",
    "title": "{}",
}


def _text(r) -> str:
    """A task result in one plain line: 'Driver Ramesh Kumar, car KA 01 AB 1234, arriving in 4 min.'"""
    if isinstance(r, dict):
        r = ", ".join(RESULT_WORDS.get(k, "{}").format(v) for k, v in r.items() if v not in (None, ""))
    r = re.sub(r"(Driver [^,]+?) (car |vehicle )", r"\1, \2", str(r or "")).strip()
    return r + "." if r and r[-1] not in ".!?" else r


async def medicine(v, s, t: dict):
    """'remind her about Metformin now' runs the reminder; 'mark Metformin taken' is the son's own dose entry."""
    req = t["request"].lower()
    meds = store.rows("select * from profile where tenant=? and user=? and kind='medication' order by id", t["tenant"], t["user"])
    med = next((m for m in meds if m["data"]["name"].lower() in req), meds[0] if meds else None)
    if not med:
        update(t["id"], state="failed", error="No medicines are set up for her yet.")
        return
    if re.search(r"\b(mark|taken|took|gave|given)\b", req):
        r = proactive.Reminder(v, t["tenant"], t["user"], med["data"], (med["data"].get("times") or ["09:00"])[0])
        await r.dose_event("taken", via=f"marked by {t['asker'] or 'family'}")
        w = store.who(t["tenant"], t["user"])
        step(t["id"], f"Marked {w['name']}'s {r.label} as taken.")
        update(t["id"], state="done", result=f"{w['name']}'s {r.label} is marked as taken.")
        return
    update(t["id"], state="running")
    r = proactive.remind_now(v, t["tenant"], t["user"], med)
    w = store.who(t["tenant"], t["user"])
    step(t["id"], f"Maga is reminding {w['name']} to take {r.label} now.")
    update(
        t["id"],
        state="done",
        result=f"Maga reminded {w['name']} to take {r.label}. You'll hear from Maga if "
        f"{w['she'].lower()} {w['has']}n't taken it in 30 minutes.",
    )


def approve(tid: str, approved: bool) -> dict | None:
    fut = APPROVALS.get(tid)
    if not fut or fut.done():
        return None
    step(tid, "You approved it" if approved else "You said no")
    fut.set_result(approved)
    return get(tid)
