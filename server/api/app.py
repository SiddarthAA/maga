"""Maga backend: REST CRUD under /v1/tenants/{tenant}/... and the /v1/session WebSocket.

Run: cd server && uv run uvicorn api.app:app --port 8700 --env-file ../.env
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import os
import re
import secrets
import time
import urllib.parse
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import BackgroundTasks, Body, FastAPI, HTTPException, WebSocket
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from . import family, proactive, store, stubs, tasks
from .session import CONNECTED, Session, keep_warm, warm

log = logging.getLogger("api")


class TenantIn(BaseModel):
    id: str
    name: str = ""


class UserIn(BaseModel):
    id: str
    name: str = ""
    role: Literal["elder", "guardian"]
    lang: str = "hi-IN"
    mode: Literal["instruct", "auto"] = "instruct"
    household: str = "home"
    aliases: list[str] = []


class PersonIn(BaseModel):
    name: str
    relation: str = ""
    phone: str = ""
    aliases: list[str] = []
    notes: str = ""


class RoutineIn(BaseModel):
    title: str
    kind: str = "habit"  # medicine | habit | event | ...
    schedule: str = ""
    details: str = ""


class ConsentIn(BaseModel):
    who: str
    what: str
    sample_ref: str = ""


class AlertIn(BaseModel):
    user: str
    severity: Literal["info", "attention", "critical"]
    text: str


class HouseholdIn(BaseModel):
    id: str
    name: str = ""


# --- personal profile (contracts: 'Household and personal profile') -------------------


class MedicationIn(BaseModel):
    name: str
    dose: str = ""
    times: list[str] = []  # "HH:MM" 24h, local time: the reminder schedule
    food: str = ""  # "after dinner", "before breakfast"
    purpose: str = ""
    prescribed_by: str = ""
    spoken: str = ""  # how Maga says it in her language, e.g. "मेटफॉर्मिन पाँच सौ"

    @field_validator("times")
    @classmethod
    def hhmm(cls, v):
        for t in v:
            h, _, m = t.partition(":")
            if not (h.isdigit() and m.isdigit() and int(h) < 24 and int(m) < 60 and len(m) == 2):
                raise ValueError(f"time {t!r} is not HH:MM")
        return [f"{int(t[: t.index(':')]):02d}:{t[-2:]}" for t in v]


class RelationIn(BaseModel):
    src: str
    rel: str
    dst: str


class ConditionIn(BaseModel):
    name: str
    since: str = ""
    notes: str = ""


class DoctorIn(BaseModel):
    name: str
    speciality: str = ""
    phone: str = ""
    clinic: str = ""


class PlaceIn(BaseModel):
    name: str  # "the temple", "Dr. Sharma's clinic"
    address: str = ""
    aliases: list[str] = []  # "mandir", "मंदिर"
    lat: float | None = None
    lng: float | None = None
    notes: str = ""


class PreferenceIn(BaseModel):
    text: str
    topic: str = ""


def _join(*parts) -> str:
    return " ".join(p for p in parts if p).strip()


PROFILE = {  # route section -> (engine kind, model, sentence for older engines, extra meta for their graph)
    "medications": (
        "medication",
        MedicationIn,
        lambda u, d: (
            _join(
                f"{u} takes {d['name']} {d['dose']}".strip(),
                f"at {', '.join(d['times'])}" if d["times"] else "",
                f"({d['food']})" if d["food"] else "",
                f"for {d['purpose']}" if d["purpose"] else "",
                f"prescribed by {d['prescribed_by']}" if d["prescribed_by"] else "",
            )
            + "."
        ),
        lambda d: {"entities": [d["name"]] + ([d["prescribed_by"]] if d["prescribed_by"] else [])},
    ),
    "relations": (
        "relation",
        RelationIn,
        lambda u, d: f"{d['src']} {d['rel']} {d['dst']}.",
        lambda d: {"entities": [d["src"], d["dst"]], "relations": [[d["src"], d["rel"], d["dst"]]]},
    ),
    "conditions": (
        "condition",
        ConditionIn,
        lambda u, d: (
            _join(f"{u} has {d['name']}", f"since {d['since']}" if d["since"] else "", f"({d['notes']})" if d["notes"] else "") + "."
        ),
        lambda d: {},
    ),
    "doctors": (
        "doctor",
        DoctorIn,
        lambda u, d: (
            _join(
                f"{u}'s doctor is {d['name']}",
                d["speciality"] and f"({d['speciality']})",
                d["clinic"] and f"at {d['clinic']}",
                d["phone"] and f"phone {d['phone']}",
            )
            + "."
        ),
        lambda d: {"entities": [d["name"]]},
    ),
    "preferences": ("preference", PreferenceIn, lambda u, d: f"{u}: {d['text']}.", lambda d: {}),
    "places": (
        "place",
        PlaceIn,
        lambda u, d: (
            _join(
                f"{u}'s saved place: {d['name']}" + (f", {d['address']}" if d["address"] else ""),
                f"(also called {', '.join(d['aliases'])})" if d["aliases"] else "",
                f"- {d['notes']}" if d["notes"] else "",
            )
            + "."
        ),
        lambda d: {"entities": [d["name"], *d["aliases"]]},
    ),
}
SECTION = {kind: section for section, (kind, *_) in PROFILE.items()}
ENGINE_PHRASES = {"relation", "doctor", "medication", "condition"}  # a household-aware engine writes these sentences itself


# --- memory hook: people and routines become facts in the context engine -----


def person_text(user: str, p: dict) -> str:
    s = f"{p['name']} is {user}'s {p['relation'] or 'contact'}."
    if p["phone"]:
        s += f" Phone: {p['phone']}."
    if p["aliases"]:
        s += f" Also called: {', '.join(p['aliases'])}."
    return f"{s} {p['notes']}".strip()


def routine_text(user: str, r: dict) -> str:
    return f"{user}'s {r['kind']}: {r['title']}, {r['schedule']}. {r['details']}".strip()


KINDS = {"people": ("person", PersonIn, person_text), "routines": ("routine", RoutineIn, routine_text)}


async def remember(table: str, row: dict):
    if table == "profile":  # structured kind + meta per contracts; a household-aware engine writes its own sentence
        kind, _, fmt, graph = PROFILE[SECTION[row["kind"]]]
        d = row["data"]
        who = (store.one("select name from users where tenant=? and id=?", row["tenant"], row["user"]) or {}).get("name") or row["user"]
        if kind in ENGINE_PHRASES and hasattr(app.state.v.engine, "set_household"):
            text, meta = "", {**d, "id": row["id"]}
        else:
            text, meta = fmt(who, d), {**d, **graph(d), "id": row["id"]}
    else:
        kind, _, fmt = KINDS[table]
        meta = {k: v for k, v in row.items() if k not in ("tenant", "user")}  # engine: same kind+id supersedes the old fact
        # a household-aware engine phrases people per speaker ("my son" for Amma, "my wife" for Appa): give it no sentence
        text = "" if kind == "person" and hasattr(app.state.v.engine, "set_household") else fmt(row["user"], row)
    try:
        await app.state.v.engine.write(row["tenant"], row["user"], text, kind, meta)
    except Exception:
        log.exception("context write failed for %s:%s", table, row["id"])


async def forget(table: str, row: dict):
    """Deleted row -> the engine stops returning it: engine.forget if it has one, else a superseding tombstone write."""
    kind, e = (row["kind"] if table == "profile" else KINDS[table][0]), app.state.v.engine
    try:
        if hasattr(e, "forget"):
            r = e.forget(row["tenant"], row["user"], kind, row["id"])
            if inspect.isawaitable(r):
                await r
        else:
            what = row.get("name") or row.get("title") or row.get("data", {}).get("name") or row["id"]
            await e.write(
                row["tenant"], row["user"], f"{what} was removed from {row['user']}'s {table}.", kind, {"id": row["id"], "deleted": True}
            )
    except Exception:
        log.exception("context forget failed for %s:%s", table, row["id"])


def sync_households(tenant: str):
    """Tell the engine who lives together (shared family memory + per-person memory), if it supports households."""
    f = getattr(app.state.v.engine, "set_household", None)
    if not callable(f):
        return
    for h in store.rows("select id from households where tenant=?", tenant):
        members = [
            {"user": u["id"], "name": u["name"], "role": u["role"], "aliases": u["aliases"]}
            for u in store.rows("select * from users where tenant=? and household=?", tenant, h["id"])
        ]
        try:
            f(tenant, h["id"], members, share_personal=True)
        except Exception:
            log.exception("set_household failed for %s/%s", tenant, h["id"])


@asynccontextmanager
async def lifespan(app: FastAPI):
    new = store.init()  # first: a reseed wipes the engine's files before anything opens them
    app.state.v = stubs.load()
    if hasattr(app.state.v.brain, "task_hooks"):  # her voice rides become task rows (brain b23a3e6)
        app.state.v.brain.task_hooks = tasks.hooks()
    for t in store.rows("select id from tenants"):
        sync_households(t["id"])
    for table, i in new:
        await remember(table, store.one(f"select * from {table} where id=?", i))
    app.state.warm = [
        asyncio.create_task(warm(app.state.v)),
        asyncio.create_task(keep_warm(app.state.v)),
        asyncio.create_task(proactive.loop(app.state.v)),
    ]
    yield


app = FastAPI(title="Maga backend", lifespan=lifespan)


def must(row: dict | None, what: str) -> dict:
    if row is None:
        raise HTTPException(404, f"{what} not found")
    return row


def merged(model: type[BaseModel], row: dict, patch: dict) -> dict:
    """Validate row+patch against the model; return only the changed, known fields."""
    try:
        full = model(**{**{k: row[k] for k in model.model_fields if k in row}, **patch}).model_dump()
    except ValidationError as e:
        raise HTTPException(422, e.errors(include_url=False, include_context=False))
    return {k: v for k, v in full.items() if k in patch}


@app.get("/healthz")
def healthz():
    return {"ok": True, "real": app.state.v.real}


# --- tenants and users ---------------------------------------------------------


@app.get("/v1/tenants")
def list_tenants():
    return store.rows("select * from tenants")


@app.post("/v1/tenants", status_code=201)
def create_tenant(t: TenantIn):
    if store.one("select id from tenants where id=?", t.id):
        raise HTTPException(409, "tenant exists")
    store.insert("tenants", **t.model_dump(), created_at=time.time())
    return store.one("select * from tenants where id=?", t.id)


@app.get("/v1/tenants/{tenant}")
def get_tenant(tenant: str):
    return must(store.one("select * from tenants where id=?", tenant), "tenant")


@app.get("/v1/tenants/{tenant}/users")
def list_users(tenant: str, role: Literal["elder", "guardian"] | None = None):
    if role:
        return store.rows("select * from users where tenant=? and role=? order by id", tenant, role)
    return store.rows("select * from users where tenant=? order by id", tenant)


@app.post("/v1/tenants/{tenant}/users", status_code=201)
def create_user(tenant: str, u: UserIn):
    must(store.one("select id from tenants where id=?", tenant), "tenant")
    if store.one("select id from users where tenant=? and id=?", tenant, u.id):
        raise HTTPException(409, "user exists")
    store.insert("users", tenant=tenant, **u.model_dump())
    sync_households(tenant)
    return get_user(tenant, u.id)


@app.get("/v1/tenants/{tenant}/users/{user}")
def get_user(tenant: str, user: str):
    return must(store.one("select * from users where tenant=? and id=?", tenant, user), "user")


@app.patch("/v1/tenants/{tenant}/users/{user}")
def patch_user(tenant: str, user: str, patch: dict = Body(...)):
    patch.pop("id", None)
    store.update("users", {"tenant": tenant, "id": user}, **merged(UserIn, get_user(tenant, user), patch))
    if "household" in patch:
        sync_households(tenant)
    return get_user(tenant, user)


# --- people and routines (same shape; every write also feeds the context engine) ----


def _list(table, tenant, user):
    return store.rows(f"select * from {table} where tenant=? and user=? order by id", tenant, user)


def _get(table, tenant, user, i):
    return must(store.one(f"select * from {table} where tenant=? and user=? and id=?", tenant, user, i), KINDS[table][0])


def _create(table, tenant, user, body: BaseModel, bg: BackgroundTasks):
    get_user(tenant, user)
    row = _get(table, tenant, user, store.insert(table, tenant=tenant, user=user, **body.model_dump()))
    bg.add_task(remember, table, row)
    return row


def _patch(table, tenant, user, i, patch: dict, bg: BackgroundTasks):
    store.update(table, {"tenant": tenant, "user": user, "id": i}, **merged(KINDS[table][1], _get(table, tenant, user, i), patch))
    row = _get(table, tenant, user, i)
    bg.add_task(remember, table, row)
    return row


def _delete(table, tenant, user, i, bg: BackgroundTasks):
    row = _get(table, tenant, user, i)
    store.delete(table, tenant=tenant, user=user, id=i)
    bg.add_task(forget, table, row)
    return {"ok": True}


P = "/v1/tenants/{tenant}/users/{user}/people"
R = "/v1/tenants/{tenant}/users/{user}/routines"


@app.get(P)
def list_people(tenant: str, user: str):
    return _list("people", tenant, user)


@app.post(P, status_code=201)
def create_person(tenant: str, user: str, p: PersonIn, bg: BackgroundTasks):
    return _create("people", tenant, user, p, bg)


@app.get(P + "/{pid}")
def get_person(tenant: str, user: str, pid: int):
    return _get("people", tenant, user, pid)


@app.patch(P + "/{pid}")
def patch_person(tenant: str, user: str, pid: int, bg: BackgroundTasks, patch: dict = Body(...)):
    return _patch("people", tenant, user, pid, patch, bg)


@app.delete(P + "/{pid}")
def delete_person(tenant: str, user: str, pid: int, bg: BackgroundTasks):
    return _delete("people", tenant, user, pid, bg)


@app.get(R)
def list_routines(tenant: str, user: str):
    return _list("routines", tenant, user)


@app.post(R, status_code=201)
def create_routine(tenant: str, user: str, r: RoutineIn, bg: BackgroundTasks):
    return _create("routines", tenant, user, r, bg)


@app.get(R + "/{rid}")
def get_routine(tenant: str, user: str, rid: int):
    return _get("routines", tenant, user, rid)


@app.patch(R + "/{rid}")
def patch_routine(tenant: str, user: str, rid: int, bg: BackgroundTasks, patch: dict = Body(...)):
    return _patch("routines", tenant, user, rid, patch, bg)


@app.delete(R + "/{rid}")
def delete_routine(tenant: str, user: str, rid: int, bg: BackgroundTasks):
    return _delete("routines", tenant, user, rid, bg)


# --- settings, consent, alerts -------------------------------------------------


@app.get("/v1/tenants/{tenant}/users/{user}/settings")
def get_settings(tenant: str, user: str):
    get_user(tenant, user)
    return store.settings(tenant, user)


@app.patch("/v1/tenants/{tenant}/users/{user}/settings")
def patch_settings(tenant: str, user: str, vals: dict = Body(...)):
    get_user(tenant, user)
    if "mode" in vals and vals["mode"] not in ("instruct", "auto"):
        raise HTTPException(422, "mode must be instruct or auto")
    if "maga_voice" in vals and vals["maga_voice"] not in ("son", "daughter"):
        raise HTTPException(422, "maga_voice must be son or daughter")
    store.set_settings(tenant, user, vals)
    for s in CONNECTED.get((tenant, user), ()):  # her open session picks it up from the next sentence
        s.refresh()
    return store.settings(tenant, user)


@app.get("/v1/tenants/{tenant}/consent")
def list_consent(tenant: str, who: str | None = None):
    if who:
        return store.rows("select * from consent where tenant=? and who=? order by id", tenant, who)
    return store.rows("select * from consent where tenant=? order by id", tenant)


@app.post("/v1/tenants/{tenant}/consent", status_code=201)
def create_consent(tenant: str, c: ConsentIn):
    i = store.insert("consent", tenant=tenant, **c.model_dump(), ts=time.time())
    return store.one("select * from consent where id=?", i)


@app.patch("/v1/tenants/{tenant}/consent/{cid}")
def revoke_consent(tenant: str, cid: int, patch: dict = Body(...)):
    """Body {"revoked": true} revokes (sets revoked_at); {"revoked": false} restores."""
    must(store.one("select id from consent where tenant=? and id=?", tenant, cid), "consent")
    store.update("consent", {"tenant": tenant, "id": cid}, revoked_at=time.time() if patch.get("revoked") else None)
    return store.one("select * from consent where id=?", cid)


@app.get("/v1/tenants/{tenant}/alerts")
def list_alerts(tenant: str, since: float = 0, user: str | None = None):
    """Poll with ?since=<ts of the newest alert you have> (epoch seconds)."""
    if user:
        return store.rows("select * from alerts where tenant=? and ts>? and user=? order by ts", tenant, since, user)
    return store.rows("select * from alerts where tenant=? and ts>? order by ts", tenant, since)


@app.post("/v1/tenants/{tenant}/alerts", status_code=201)
def create_alert(tenant: str, a: AlertIn):
    return store.add_alert(tenant, a.user, a.severity, a.text)


@app.patch("/v1/tenants/{tenant}/alerts/{aid}")
def ack_alert(tenant: str, aid: int, patch: dict = Body(...)):
    must(store.one("select id from alerts where tenant=? and id=?", tenant, aid), "alert")
    store.update("alerts", {"tenant": tenant, "id": aid}, acked=int(bool(patch.get("acked", True))))
    return store.one("select * from alerts where id=?", aid)


# --- households (who lives together) and the personal profile ---------------------------


@app.get("/v1/tenants/{tenant}/households")
def list_households(tenant: str):
    return [
        h | {"members": store.rows("select id, name, role from users where tenant=? and household=?", tenant, h["id"])}
        for h in store.rows("select * from households where tenant=? order by id", tenant)
    ]


@app.post("/v1/tenants/{tenant}/households", status_code=201)
def create_household(tenant: str, h: HouseholdIn):
    must(store.one("select id from tenants where id=?", tenant), "tenant")
    if store.one("select id from households where tenant=? and id=?", tenant, h.id):
        raise HTTPException(409, "household exists")
    store.insert("households", tenant=tenant, **h.model_dump())
    sync_households(tenant)
    return get_household(tenant, h.id)


@app.get("/v1/tenants/{tenant}/households/{hid}")
def get_household(tenant: str, hid: str):
    h = must(store.one("select * from households where tenant=? and id=?", tenant, hid), "household")
    return h | {"members": store.rows("select id, name, role from users where tenant=? and household=?", tenant, hid)}


@app.patch("/v1/tenants/{tenant}/households/{hid}")
def patch_household(tenant: str, hid: str, patch: dict = Body(...)):
    get_household(tenant, hid)
    if "name" in patch:
        store.update("households", {"tenant": tenant, "id": hid}, name=str(patch["name"]))
    return get_household(tenant, hid)


@app.delete("/v1/tenants/{tenant}/households/{hid}")
def delete_household(tenant: str, hid: str):
    if get_household(tenant, hid)["members"]:
        raise HTTPException(409, "household still has members")
    store.delete("households", tenant=tenant, id=hid)
    return {"ok": True}


def _section(section: str):
    if section not in PROFILE:
        raise HTTPException(404, f"unknown profile section {section!r}; one of {sorted(PROFILE)}")
    return PROFILE[section]


def _profile_row(tenant, user, section, i):
    kind = _section(section)[0]
    return must(store.one("select * from profile where tenant=? and user=? and kind=? and id=?", tenant, user, kind, i), kind)


PR = "/v1/tenants/{tenant}/users/{user}/profile/{section}"


@app.get(PR)
def list_profile(tenant: str, user: str, section: str):
    return store.rows("select * from profile where tenant=? and user=? and kind=? order by id", tenant, user, _section(section)[0])


@app.post(PR, status_code=201)
def create_profile(tenant: str, user: str, section: str, bg: BackgroundTasks, body: dict = Body(...)):
    kind, model, *_ = _section(section)
    get_user(tenant, user)
    try:
        data = model(**body).model_dump()
    except ValidationError as e:
        raise HTTPException(422, e.errors(include_url=False, include_context=False))
    row = _profile_row(tenant, user, section, store.insert("profile", tenant=tenant, user=user, kind=kind, data=data))
    bg.add_task(remember, "profile", row)
    return row


@app.get(PR + "/{pid}")
def get_profile(tenant: str, user: str, section: str, pid: int):
    return _profile_row(tenant, user, section, pid)


@app.patch(PR + "/{pid}")
def patch_profile(tenant: str, user: str, section: str, pid: int, bg: BackgroundTasks, patch: dict = Body(...)):
    row = _profile_row(tenant, user, section, pid)
    data = row["data"] | merged(_section(section)[1], row["data"], patch)
    store.update("profile", {"tenant": tenant, "user": user, "id": pid}, data=data)
    row = _profile_row(tenant, user, section, pid)
    bg.add_task(remember, "profile", row)
    return row


@app.delete(PR + "/{pid}")
def delete_profile(tenant: str, user: str, section: str, pid: int, bg: BackgroundTasks):
    row = _profile_row(tenant, user, section, pid)
    store.delete("profile", tenant=tenant, user=user, id=pid)
    bg.add_task(forget, "profile", row)
    return {"ok": True}


# --- proactive: reminders and the daily summary (docs/decisions.md #38) ------------------------------


@app.post("/v1/tenants/{tenant}/users/{user}/remind-now")
async def remind_now(tenant: str, user: str, med: str = "", retry_s: float = proactive.RETRY_S, escalate_s: float = proactive.ESCALATE_S):
    """Demo trigger: run a medicine reminder now (?med=metformin; retry_s/escalate_s shorten the +10/+30 min)."""
    get_user(tenant, user)
    m = must(proactive.find_med(tenant, user, med), "medication")
    r = proactive.remind_now(app.state.v, tenant, user, m, retry_s, escalate_s)
    return {"ok": True, "medication": r.label, "slot": r.slot, "connected": bool(CONNECTED.get((tenant, user)))}


@app.post("/v1/tenants/{tenant}/users/{user}/test-message")
async def test_message(tenant: str, user: str, body: dict):
    """Demo trigger: a message arrives on her phone ({text, sender?, app?: sms|whatsapp}), through the same guard path
    as a real SMS/WhatsApp notification (scam -> spoken warning + family alert). Needs her app connected."""
    get_user(tenant, user)
    live = list(CONNECTED.get((tenant, user), ()))
    if not live:
        raise HTTPException(409, "her app is not connected")
    app_id, label = ("com.whatsapp", "WhatsApp") if body.get("app") == "whatsapp" else ("sms", "SMS")
    live[0].spawn(
        live[0].on_notification(
            {
                "app": app_id,
                "app_label": label,
                "title": str(body.get("sender") or "VM-SBIBNK"),
                "text": str(must(body.get("text"), "text")),
            }
        )
    )
    return {"ok": True, "app": label}


@app.post("/v1/tenants/{tenant}/users/{user}/nudge-now")
async def nudge_now(tenant: str, user: str, routine: str = ""):
    """Demo trigger: offer a routine now (?routine=bhajan). Needs her app connected and not busy."""
    get_user(tenant, user)
    rows = store.rows("select * from routines where tenant=? and user=? order by id", tenant, user)
    r = must(next((r for r in rows if routine.lower() in f"{r['title']} {r['details']}".lower()), None), "routine")
    connected = bool(CONNECTED.get((tenant, user)))
    if connected:
        proactive.spawn(proactive.nudge_routine(app.state.v, r))
    return {"ok": connected, "routine": r["title"], "connected": connected}


@app.get("/v1/tenants/{tenant}/users/{user}/doses")
def list_doses(tenant: str, user: str, since: float = 0):
    """Family view: [{medication, status: taken|missed, ts, slot}], oldest first; poll with ?since=<epoch s>."""
    get_user(tenant, user)
    rows = store.rows(
        "select medication, status, ts, slot, via, late from doses where tenant=? and user=? and ts>? and superseded=0 order by ts",
        tenant,
        user,
        since,
    )  # a late 'taken' replaces its 'missed'
    return [r | {"late": bool(r["late"])} for r in rows]


@app.post("/v1/tenants/{tenant}/summary-now")
async def summary_now(tenant: str, send: bool = True):
    """Demo trigger: the 8 PM summary now. Returns {guardians: {id: text}}; send=false skips Telegram."""
    must(store.one("select id from tenants where id=?", tenant), "tenant")
    return {"guardians": await proactive.summary(app.state.v, tenant, send)}


# --- pairing: the son's web app shows a QR, the parent's phone scans it once (docs/decisions.md #44) -----------

PAIR_TTL_S = 600


class ClaimIn(BaseModel):
    code: str


@app.post("/v1/tenants/{tenant}/users/{user}/pair")
def pair(tenant: str, user: str):
    get_user(tenant, user)
    now = time.time()
    with store.db() as c:
        c.execute("delete from pair_codes where expires_at<?", (now,))
    while store.one("select code from pair_codes where code=?", code := f"{secrets.randbelow(10**6):06d}"):
        pass
    store.insert("pair_codes", code=code, tenant=tenant, user=user, expires_at=now + PAIR_TTL_S)
    host = os.environ.get("PUBLIC_HOST", "127.0.0.1:8700")
    q = urllib.parse.urlencode({"host": host, "tenant": tenant, "user": user, "code": code})
    return {"code": code, "expires_at": now + PAIR_TTL_S, "qr_payload": f"maga://pair?{q}"}


@app.post("/v1/pair/claim")
def pair_claim(c: ClaimIn):
    """One-time: a code works once, for 10 minutes."""
    # ponytail: no attempt limit on the 6-digit code; add one if the backend is ever exposed beyond adb reverse / LAN
    row = store.one("select * from pair_codes where code=? and claimed_at is null and expires_at>?", c.code.strip(), time.time())
    if not row:
        raise HTTPException(404, "code not found or expired")
    store.update("pair_codes", {"code": row["code"]}, claimed_at=time.time())
    u = get_user(row["tenant"], row["user"])
    return {"tenant": row["tenant"], "user": u["id"], "name": u["name"], "lang": u["lang"], "mode": u["mode"]}


# --- memory view: the son sees and edits what Maga remembers (context's list/forget API) ------------


@app.get("/v1/tenants/{tenant}/users/{user}/memory")
async def memory(tenant: str, user: str, kind: str | None = None, q: str | None = None, limit: int = 100):
    get_user(tenant, user)
    f = getattr(app.state.v.engine, "list_facts", None)
    if not callable(f):
        raise HTTPException(503, "the context engine can't list memory yet")
    r = f(tenant, user, kind=kind, q=q, limit=limit)
    return await r if inspect.isawaitable(r) else r


@app.delete("/v1/tenants/{tenant}/users/{user}/memory/{fid}")
async def forget_memory(tenant: str, user: str, fid: str):
    get_user(tenant, user)
    f = getattr(app.state.v.engine, "forget_fact", None)
    if not callable(f):
        raise HTTPException(503, "the context engine can't forget single facts yet")
    r = f(tenant, user, int(fid) if fid.isdigit() else fid)
    if not (await r if inspect.isawaitable(r) else r):
        raise HTTPException(404, "fact not found")
    return {"ok": True}


# --- family tasks: the son asks, Maga does it on her phone (docs/decisions.md #55) ---------------------


class TaskIn(BaseModel):
    expert: Literal["ride", "youtube", "groceries", "medicine"]
    request: str = Field(min_length=1, max_length=500)
    asker: str = ""


class ApproveIn(BaseModel):
    approved: bool


def _task(t: dict) -> dict:
    return {
        k: t[k]
        for k in ("id", "user", "expert", "request", "asker", "state", "steps", "approval", "result", "error", "created", "updated")
        if k in t
    }


@app.post("/v1/tenants/{tenant}/users/{user}/tasks", status_code=202)
async def create_task(tenant: str, user: str, body: TaskIn):
    get_user(tenant, user)
    t = tasks.create(app.state.v, tenant, user, body.expert, body.request, body.asker)
    return {"task": t["id"], **_task(t)}


@app.get("/v1/tasks/{tid}")
def get_task(tid: str):
    return _task(must(tasks.get(tid), "task"))


@app.get("/v1/tenants/{tenant}/users/{user}/tasks")
def list_tasks(tenant: str, user: str, limit: int = 20):
    rows = store.rows("select * from tasks where tenant=? and user=? order by created desc limit ?", tenant, user, max(1, min(limit, 100)))
    return [_task(t) for t in rows]


@app.post("/v1/tasks/{tid}/approve")
async def approve_task(tid: str, body: ApproveIn):  # async: resolves a future on the loop
    must(tasks.get(tid), "task")
    t = tasks.approve(tid, body.approved)
    if t is None:
        raise HTTPException(409, "this task isn't waiting for approval")
    return _task(t)


@app.post("/v1/tasks/{tid}/cancel")
async def cancel_task(tid: str):  # async: it touches the loop (futures, tasks, her session)
    must(tasks.get(tid), "task")
    t = tasks.cancel(tid)
    if t is None:
        raise HTTPException(409, "this task isn't running")
    return _task(t)


@app.post("/v1/tasks/{tid}/cancel_ride")
async def cancel_ride(tid: str):
    """A booked ride: brain cancels it on her phone (Cancel ride -> reason -> Confirm); ends ride_cancelled, or stays booked."""
    must(tasks.get(tid), "task")
    t = tasks.cancel_ride(app.state.v, tid)
    if t is None:
        raise HTTPException(409, "this ride isn't booked")
    if t.get("offline"):
        raise HTTPException(409, "her phone isn't connected to Maga right now")
    return _task(t)


@app.get("/v1/tasks/{tid}/screen")
def task_screen(tid: str):
    must(tasks.get(tid), "task")  # 404 only for an unknown task
    if tid not in tasks.SCREENS:
        return Response(status_code=204)  # known task, no frame yet: the live view keeps polling quietly
    return Response(tasks.SCREENS[tid], media_type="image/jpeg", headers={"Cache-Control": "no-store"})


# --- onboarding: which permission steps her phone has done (frontend reports them) --------------

ONBOARD_STEPS = ("mic", "accessibility", "notifications", "overlay", "voice_test")  # the app's names (contracts)
ONBOARD_ALIASES = {"screen": "accessibility", "test_voice": "voice_test"}  # the older names still work


class OnboardIn(BaseModel):
    step: Literal["welcome", "mic", "accessibility", "notifications", "overlay", "voice_test", "done", "screen", "test_voice"]
    done: bool = True


@app.post("/v1/tenants/{tenant}/users/{user}/onboarding")
def set_onboarding(tenant: str, user: str, body: OnboardIn):
    step = ONBOARD_ALIASES.get(body.step, body.step)
    saved = (store.settings(tenant, user).get("onboarding") or {}) | {step: body.done}  # welcome/done kept too
    store.set_settings(tenant, user, {"onboarding": saved})
    return {"steps": _onboarding(tenant, user)}


@app.get("/v1/tenants/{tenant}/users/{user}/onboarding")
def get_onboarding(tenant: str, user: str):
    return {"steps": _onboarding(tenant, user)}


def _onboarding(tenant: str, user: str) -> dict:
    get_user(tenant, user)
    saved = store.settings(tenant, user).get("onboarding") or {}
    old = {new: old for old, new in ONBOARD_ALIASES.items()}
    return {k: bool(saved.get(k, saved.get(old.get(k), False))) for k in ONBOARD_STEPS}


# --- son's app v2: the day brief and translation (contracts, end of file) ------------------------


@app.get("/v1/tenants/{tenant}/users/{user}/brief")
async def day_brief(tenant: str, user: str):
    get_user(tenant, user)
    return await family.brief(app.state.v, tenant, user)


class TranslateIn(BaseModel):
    texts: list[str] = Field(max_length=40)
    to: Literal["en"] = "en"


@app.post("/v1/translate")
async def translate(body: TranslateIn):
    return {"texts": await family.translate([t[:2000] for t in body.texts])}


# --- son's app v3: memory graph, ask about her, expert uses (contracts, end of file) ---------------


@app.get("/v1/tenants/{tenant}/users/{user}/memory/graph")
async def memory_graph(tenant: str, user: str):
    get_user(tenant, user)
    f = getattr(app.state.v.engine, "graph", None)
    if not callable(f):
        raise HTTPException(503, "the context engine can't draw the memory graph yet")
    r = await asyncio.to_thread(f, tenant, user) if not inspect.iscoroutinefunction(f) else await f(tenant, user)
    return r


class FamilyAskIn(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    asker: str = ""


@app.post("/v1/tenants/{tenant}/users/{user}/ask")
async def ask_about(tenant: str, user: str, body: FamilyAskIn):
    get_user(tenant, user)
    return await family.ask(app.state.v, tenant, user, body.question, body.asker)


DRAFT_TIMEOUT_S = 12  # experts.draft takes ~6 s cold


class DraftIn(BaseModel):
    line: str = Field(min_length=1, max_length=500)  # the son's one line: 'an expert for Amma's knee exercises'
    tenant: str | None = None
    user: str | None = None


@app.post("/v1/experts/draft")
async def draft_expert(body: DraftIn):
    """experts.draft(line, tenant, user) -> a spec in the shape POST /v1/experts takes (the son edits, then builds)."""
    try:
        import experts
    except ImportError:
        experts = None
    f = getattr(experts, "draft", None)
    if not callable(f):
        raise HTTPException(503, "experts.draft isn't available")
    kw = {k: v for k, v in (("tenant", body.tenant), ("user", body.user)) if k in inspect.signature(f).parameters}
    try:
        call = f(body.line, **kw) if inspect.iscoroutinefunction(f) else asyncio.to_thread(f, body.line, **kw)
        spec = await asyncio.wait_for(call, DRAFT_TIMEOUT_S)  # async: awaited on the loop (brain's shared LLM client)
    except ValueError as e:  # the line can't become an expert
        raise HTTPException(422, str(e)[:200] or "That line can't become an expert.")
    except TimeoutError:
        raise HTTPException(504, "Maga took too long to draft that expert. Please try again.")
    except Exception as e:
        log.exception("experts.draft failed")
        raise HTTPException(502, f"Maga couldn't draft that expert: {str(e)[:200] or type(e).__name__}")
    if not isinstance(spec, dict):
        raise HTTPException(502, "Maga couldn't draft that expert.")
    return spec


@app.get("/v1/experts/{name}/uses")
def expert_uses(name: str, tenant: str | None = None, user: str | None = None, limit: int = 20):
    return family.expert_uses(name, tenant, user, max(1, min(limit, 200)))


# --- context X-ray: what the engine fetched for each turn (round 6) -------------------------


@app.get("/v1/tenants/{tenant}/users/{user}/context-traces")
async def context_traces(tenant: str, user: str, limit: int = 20):
    get_user(tenant, user)
    f = getattr(app.state.v.engine, "traces", None)
    if not callable(f):
        raise HTTPException(503, "the context engine doesn't record traces yet")
    r = f(tenant, user, limit=max(1, min(limit, 200)))
    return await r if inspect.isawaitable(r) else r


# --- letters: every daily summary that was sent ---------------------------------------------


@app.get("/v1/tenants/{tenant}/summaries")
def summaries(tenant: str, since: float = 0, guardian: str | None = None):
    if guardian:
        return store.rows("select * from summaries where tenant=? and ts>? and guardian=? order by ts", tenant, since, guardian)
    return store.rows("select * from summaries where tenant=? and ts>? order by ts", tenant, since)


# --- experts (docs/decisions.md #40-42) --------------------

# Make an expert (round 6): the son gives a goal and sources; experts.create builds it live in a thread.


class SourceIn(BaseModel):
    kind: Literal["wikipedia", "web", "youtube"]
    ref: str

    @model_validator(mode="after")
    def safe_ref(self):
        ref = self.ref.strip()
        u = urllib.parse.urlparse(ref)
        is_url = u.scheme in ("http", "https") and bool(u.netloc)
        if self.kind in ("web", "youtube") and not is_url:
            raise ValueError(f"{self.kind} source must be an http(s) URL")
        if (
            self.kind == "wikipedia"
            and not is_url
            and (
                not ref
                or len(ref) > 200
                or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", ref)  # file:, c:, javascript:...
                or any(c in ref for c in "/\\")
                or ref.startswith((".", "~"))
            )
        ):
            raise ValueError("wikipedia source must be an article title or an http(s) URL")  # never a file path
        self.ref = ref
        return self


class ExpertSpec(BaseModel):
    name: str = Field(pattern=r"^[a-z0-9-]{1,24}$")
    title: str = Field("", max_length=80)
    goal: str = Field(min_length=1, max_length=1000)
    sources: list[SourceIn] = Field(min_length=1, max_length=6)
    may_do: list[str] = Field([], max_length=20)
    never: list[str] = Field([], max_length=20)
    users: list[str] = Field([], max_length=20)


JOBS: dict[str, dict] = {}  # ponytail: in memory, lost on restart; persist if builds outlive a backend restart


async def build_expert(job: dict, tenant: str, spec: dict):
    import experts

    def progress(step, detail=""):  # called from the worker thread
        job["steps"].append({"step": step, "detail": detail, "ts": time.time()})

    try:
        row = await asyncio.to_thread(experts.create, spec, progress)
        job.update(state="done", expert=row)
        for u in spec["users"]:  # the son built it for them: switch it on
            on = store.settings(tenant, u).get("experts_enabled") or []
            store.set_settings(tenant, u, {"experts_enabled": [*on, spec["name"]] if spec["name"] not in on else on})
    except Exception as e:
        log.exception("expert build %s failed", spec["name"])
        job.update(state="error", error=f"{type(e).__name__}: {str(e)[:300]}")


@app.post("/v1/experts", status_code=202)
async def make_expert(spec: ExpertSpec, tenant: str = "maga"):
    for u in spec.users:
        get_user(tenant, u)
    try:
        import experts
    except ImportError:
        experts = None
    if not callable(getattr(experts, "create", None)):
        raise HTTPException(503, "experts.create isn't available")
    if any(j["state"] == "running" for j in JOBS.values()):
        raise HTTPException(409, "an expert is already being built; wait for it to finish")
    if spec.name in {c["name"] for c in await asyncio.to_thread(experts.list)}:
        raise HTTPException(409, f"an expert named {spec.name!r} already exists")
    jid = secrets.token_hex(6)
    job = JOBS[jid] = {"job": jid, "name": spec.name, "state": "running", "steps": [], "started": time.time()}
    job["task"] = asyncio.create_task(build_expert(job, tenant, spec.model_dump()))
    return {"job": jid}


@app.get("/v1/experts/jobs/{jid}")
def expert_job(jid: str):
    job = must(JOBS.get(jid), "job")
    return {k: v for k, v in job.items() if k != "task"}


@app.get("/v1/experts")
async def list_experts():
    """[{name, title, goal, built, sources, tools}] from the expert cards."""
    try:
        import experts

        cards = await asyncio.to_thread(experts.list)
    except (ImportError, AttributeError):
        return []
    out = []
    for c in cards:
        extra = {}
        if not ("sources" in c and "tools" in c) and callable(getattr(experts, "load_card", None)):
            try:
                card = experts.load_card(c["name"])
                extra = {
                    "sources": [s.get("type", s) if isinstance(s, dict) else s for s in card.get("sources") or []],
                    "tools": card.get("tools") or [],
                }
            except Exception:
                extra = {}
        out.append({"sources": [], "tools": [], **c, **extra})
    return out


class AskIn(BaseModel):
    question: str
    tenant: str | None = None
    user: str | None = None
    asker: str | None = None  # who is asking (the son's view asks about a parent)


@app.post("/v1/experts/{name}/ask")
async def expert_ask(name: str, q: AskIn):
    try:
        import experts

        ask = experts.ask
    except (ImportError, AttributeError):
        raise HTTPException(503, "experts are not available yet")
    kw = dict(tenant=q.tenant, user=q.user)
    if q.asker is not None and "asker" in inspect.signature(ask).parameters:
        kw["asker"] = q.asker
    try:
        if inspect.iscoroutinefunction(ask):
            r = await ask(name, q.question, **kw)
        else:  # it calls models: keep it off the event loop
            r = await asyncio.to_thread(ask, name, q.question, **kw)
    except (KeyError, FileNotFoundError):
        raise HTTPException(404, f"no expert {name!r}")
    family.log_expert_use(q.tenant or "", q.user or "", name, q.question, "family")  # the son's view
    if isinstance(r, dict):
        return r
    return {"answer": getattr(r, "answer", str(r)), "citations": getattr(r, "citations", [])}


# --- family photos: server/data/family/photos/<person>/*.jpg (gitignored) -----------

IMAGES = {".jpg", ".jpeg", ".png", ".webp"}


def photos_dir() -> Path:
    """Real photos if present (gitignored); else committed placeholders (Unsplash-licensed scenery via picsum.photos)."""
    real = store.PATH.parent / "family/photos"
    return real if real.is_dir() else Path(__file__).parent / "placeholder_photos"


@app.get("/v1/tenants/{tenant}/photos")
def list_photos(tenant: str, person: str | None = None):
    """{person: [url, ...]}; ?person= matches the folder name, case-insensitively."""
    root = photos_dir()
    return {
        d.name: [f"/v1/tenants/{tenant}/photos/{d.name}/{f.name}" for f in sorted(d.iterdir()) if f.suffix.lower() in IMAGES]
        for d in (sorted(root.iterdir()) if root.is_dir() else [])
        if d.is_dir() and (not person or d.name.lower() == person.lower())
    }


@app.get("/v1/tenants/{tenant}/photos/{person}/{name}")
def get_photo(tenant: str, person: str, name: str):
    root = photos_dir().resolve()
    f = (root / person / name).resolve()
    if not (f.is_file() and f.is_relative_to(root) and f.suffix.lower() in IMAGES):
        raise HTTPException(404, "photo not found")
    return FileResponse(f)


# --- the voice session -------------------------------------------------------


@app.websocket("/v1/session")
async def session(ws: WebSocket, tenant: str = "maga", user: str = "amma"):
    await ws.accept()
    await Session(ws, app.state.v, tenant, user).run()
