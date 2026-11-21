"""Maga backend: REST CRUD under /v1/tenants/{tenant}/... and the /v1/session WebSocket.

Run: cd server && uv run uvicorn api.app:app --port 8700 --env-file ../.env
"""
from __future__ import annotations

import asyncio
import inspect
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import BackgroundTasks, Body, FastAPI, HTTPException, WebSocket
from fastapi.responses import FileResponse
from pydantic import BaseModel, ValidationError

from . import store, stubs
from .session import Session, keep_warm, warm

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
    kind, _, fmt = KINDS[table]
    meta = {k: v for k, v in row.items() if k not in ("tenant", "user")}  # engine: same kind+id supersedes the old fact
    try:
        await app.state.v.engine.write(row["tenant"], row["user"], fmt(row["user"], row), kind, meta)
    except Exception:
        log.exception("context write failed for %s:%s", table, row["id"])



async def forget(table: str, row: dict):
    """Deleted row -> the engine stops returning it: engine.forget if it has one, else a superseding tombstone write."""
    kind, e = KINDS[table][0], app.state.v.engine
    try:
        if hasattr(e, "forget"):
            r = e.forget(row["tenant"], row["user"], kind, row["id"])
            if inspect.isawaitable(r):
                await r
        else:
            what = row.get("name") or row.get("title")
            await e.write(row["tenant"], row["user"], f"{what} was removed from {row['user']}'s {table}.", kind,
                          {"id": row["id"], "deleted": True})
    except Exception:
        log.exception("context forget failed for %s:%s", table, row["id"])


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.v = stubs.load()
    app.state.warm = [asyncio.create_task(warm(app.state.v)), asyncio.create_task(keep_warm(app.state.v))]
    for table, i in store.init():
        await remember(table, store.one(f"select * from {table} where id=?", i))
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
def list_users(tenant: str):
    return store.rows("select * from users where tenant=?", tenant)


@app.post("/v1/tenants/{tenant}/users", status_code=201)
def create_user(tenant: str, u: UserIn):
    must(store.one("select id from tenants where id=?", tenant), "tenant")
    if store.one("select id from users where tenant=? and id=?", tenant, u.id):
        raise HTTPException(409, "user exists")
    store.insert("users", tenant=tenant, **u.model_dump())
    return get_user(tenant, u.id)


@app.get("/v1/tenants/{tenant}/users/{user}")
def get_user(tenant: str, user: str):
    return must(store.one("select * from users where tenant=? and id=?", tenant, user), "user")


@app.patch("/v1/tenants/{tenant}/users/{user}")
def patch_user(tenant: str, user: str, patch: dict = Body(...)):
    patch.pop("id", None)
    store.update("users", {"tenant": tenant, "id": user}, **merged(UserIn, get_user(tenant, user), patch))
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
    store.set_settings(tenant, user, vals)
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
    return {d.name: [f"/v1/tenants/{tenant}/photos/{d.name}/{f.name}" for f in sorted(d.iterdir()) if f.suffix.lower() in IMAGES]
            for d in (sorted(root.iterdir()) if root.is_dir() else [])
            if d.is_dir() and (not person or d.name.lower() == person.lower())}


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
