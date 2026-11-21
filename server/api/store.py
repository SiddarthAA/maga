"""SQLite store (stdlib sqlite3). One short-lived connection per call; every row is scoped by tenant."""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "data/maga.db"  # tests point this elsewhere

SCHEMA = """
create table if not exists tenants(id text primary key, name text not null default '', created_at real);
create table if not exists users(
  tenant text not null references tenants(id), id text not null, name text not null default '',
  role text not null check(role in ('elder','guardian')), lang text not null default 'hi-IN',
  mode text not null default 'instruct' check(mode in ('instruct','auto')), primary key(tenant, id));
create table if not exists people(
  id integer primary key, tenant text not null, user text not null, name text not null,
  relation text not null default '', phone text not null default '', aliases text not null default '[]',
  notes text not null default '');
create table if not exists routines(
  id integer primary key, tenant text not null, user text not null, title text not null,
  kind text not null default 'habit', schedule text not null default '', details text not null default '');
create table if not exists consent(
  id integer primary key, tenant text not null, who text not null, what text not null,
  sample_ref text not null default '', ts real not null, revoked_at real);
create table if not exists alerts(
  id integer primary key, tenant text not null, user text not null,
  severity text not null check(severity in ('info','attention','critical')), text text not null,
  ts real not null, acked integer not null default 0);
create table if not exists settings(
  tenant text not null, user text not null, key text not null, value text not null,
  primary key(tenant, user, key));
"""

JSON_COLS = ("aliases", "value")


@contextmanager
def db():
    PATH.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(PATH)
    c.row_factory = sqlite3.Row
    try:
        with c:
            yield c
    finally:
        c.close()


def _out(r: sqlite3.Row) -> dict:
    d = dict(r)
    for k in JSON_COLS:
        if k in d:
            d[k] = json.loads(d[k])
    if "acked" in d:
        d["acked"] = bool(d["acked"])
    return d


def _in(v):
    return json.dumps(v) if isinstance(v, (list, dict)) else v


def rows(sql: str, *args) -> list[dict]:
    with db() as c:
        return [_out(r) for r in c.execute(sql, args)]


def one(sql: str, *args) -> dict | None:
    r = rows(sql, *args)
    return r[0] if r else None


def insert(table: str, **vals) -> int:
    with db() as c:
        cur = c.execute(f"insert into {table}({','.join(vals)}) values({','.join('?' * len(vals))})",
                        [_in(v) for v in vals.values()])
        return cur.lastrowid


def update(table: str, where: dict, **vals) -> None:
    if not vals:
        return
    with db() as c:
        c.execute(f"update {table} set {','.join(f'{k}=?' for k in vals)} where {' and '.join(f'{k}=?' for k in where)}",
                  [_in(v) for v in vals.values()] + list(where.values()))


def delete(table: str, **where) -> int:
    with db() as c:
        return c.execute(f"delete from {table} where {' and '.join(f'{k}=?' for k in where)}", list(where.values())).rowcount


def add_alert(tenant: str, user: str, severity: str, text: str) -> dict:
    i = insert("alerts", tenant=tenant, user=user, severity=severity, text=text, ts=time.time())
    return one("select * from alerts where id=?", i)


def settings(tenant: str, user: str) -> dict:
    out = {r["key"]: r["value"] for r in rows("select key, value from settings where tenant=? and user=?", tenant, user)}
    u = one("select mode from users where tenant=? and id=?", tenant, user)
    return {**out, "mode": u["mode"]} if u else out


def set_settings(tenant: str, user: str, vals: dict) -> None:
    with db() as c:
        c.executemany("insert into settings values(?,?,?,?) on conflict(tenant,user,key) do update set value=excluded.value",
                      [(tenant, user, k, json.dumps(v)) for k, v in vals.items()])
        if "mode" in vals:  # users.mode is the source of truth; settings.mode mirrors it
            c.execute("update users set mode=? where tenant=? and id=?", (vals["mode"], tenant, user))


# --- seed --------------------------------------------------------------------

SEED_PEOPLE = [
    dict(name="Ravi", relation="son", phone="+1 415 555 0142", aliases=["Ravi beta", "beta", "रवि"],
         notes="Lives in the US (California). Usually calls on Sunday mornings."),
    dict(name="Priya", relation="granddaughter", phone="+91 98450 11223", aliases=["Pinky", "प्रिया"],
         notes="Ravi's daughter; studies in Bengaluru."),
    dict(name="Dr. Sharma", relation="doctor", phone="+91 80 4110 2233", aliases=["doctor sahab", "डॉक्टर साहब"],
         notes="Family doctor; clinic near the temple."),
    dict(name="Lakshmi", relation="neighbour", phone="+91 98860 44556", aliases=["Lakshmi aunty", "लक्ष्मी"],
         notes="Lives next door and keeps a spare key."),
]
SEED_ROUTINES = [
    dict(title="Metformin 500 mg", kind="medicine", schedule="every night after dinner", details="Diabetes tablet."),
    dict(title="BP tablet", kind="medicine", schedule="every morning", details="Blood pressure tablet."),
    dict(title="Morning bhajans", kind="habit", schedule="daily at 7:00 AM", details="Likes to listen to bhajans on YouTube."),
    dict(title="Temple visit", kind="event", schedule="every Tuesday", details="Goes to the temple."),
]
SEED_SETTINGS = {
    "allowed_apps": ["com.google.android.youtube", "com.google.android.dialer", "com.google.android.apps.photos",
                     "com.android.camera2", "com.ubercab"],
    "spend_limit": 500,
}


def init() -> list[tuple[str, int]]:
    """Create tables and seed once. Returns the (table, id) rows it inserted so the caller can tell the context engine."""
    with db() as c:
        c.executescript(SCHEMA)
    if one("select id from tenants where id='maga'"):
        return []
    insert("tenants", id="maga", name="Maga", created_at=time.time())
    insert("users", tenant="maga", id="amma", name="Amma", role="elder", lang="hi-IN", mode="instruct")
    insert("users", tenant="maga", id="ravi", name="Ravi", role="guardian", lang="en-IN", mode="instruct")
    set_settings("maga", "amma", SEED_SETTINGS)
    new = [("people", insert("people", tenant="maga", user="amma", **p)) for p in SEED_PEOPLE]
    new += [("routines", insert("routines", tenant="maga", user="amma", **r)) for r in SEED_ROUTINES]
    return new
