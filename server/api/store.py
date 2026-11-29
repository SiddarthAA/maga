"""SQLite store (stdlib sqlite3). One short-lived connection per call; every row is scoped by tenant."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import httpx

log = logging.getLogger("api.store")

PATH = Path(__file__).resolve().parents[1] / "data/maga.db"  # tests point this elsewhere

SCHEMA = """
create table if not exists tenants(id text primary key, name text not null default '', created_at real);
create table if not exists users(
  tenant text not null references tenants(id), id text not null, name text not null default '',
  role text not null check(role in ('elder','guardian')), lang text not null default 'hi-IN',
  mode text not null default 'instruct' check(mode in ('instruct','auto')), household text not null default 'home',
  aliases text not null default '[]', primary key(tenant, id));
create table if not exists pair_codes(
  code text primary key, tenant text not null, user text not null, expires_at real not null, claimed_at real);
create table if not exists summaries(
  id integer primary key, tenant text not null, guardian text not null, text text not null, ts real not null);
create table if not exists tasks(
  id text primary key, tenant text not null, user text not null, expert text not null, request text not null,
  asker text not null default '', state text not null, steps text not null default '[]', approval text, result text,
  error text, created real not null, updated real not null);
create table if not exists translations(key text primary key, src text not null, en text not null, ts real not null);
create table if not exists doses(
  id integer primary key, tenant text not null, user text not null, medication text not null,
  status text not null check(status in ('taken','missed')), slot text not null default '', ts real not null,
  via text not null default '', late integer not null default 0, superseded integer not null default 0);
create table if not exists households(tenant text not null, id text not null, name text not null default '',
  primary key(tenant, id));
create table if not exists profile(
  id integer primary key, tenant text not null, user text not null, kind text not null, data text not null);
create table if not exists activity(
  id integer primary key, tenant text not null, user text not null, kind text not null, text text not null,
  ts real not null);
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

JSON_COLS = ("aliases", "value", "data", "steps", "approval", "result")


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
        if k in d and d[k] is not None:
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
        cur = c.execute(f"insert into {table}({','.join(vals)}) values({','.join('?' * len(vals))})", [_in(v) for v in vals.values()])
        return cur.lastrowid


def update(table: str, where: dict, **vals) -> None:
    if not vals:
        return
    with db() as c:
        c.execute(
            f"update {table} set {','.join(f'{k}=?' for k in vals)} where {' and '.join(f'{k}=?' for k in where)}",
            [_in(v) for v in vals.values()] + list(where.values()),
        )


def delete(table: str, **where) -> int:
    with db() as c:
        return c.execute(f"delete from {table} where {' and '.join(f'{k}=?' for k in where)}", list(where.values())).rowcount


MARKER = "Maga alert:"  # every alert we send out starts with this; notifications containing it are our own echo
SUMMARY_MARKER = "Maga's daily letter"
DEDUPE_S = 120  # same user + severity + text inside this window = the same alert
TG_MIN_GAP_S = 10  # at most one Telegram message per user per this many seconds
TG_LAST: dict[tuple[str, str], float] = {}


def telegram_on(tenant: str) -> bool:
    """Only real families push to Telegram (TELEGRAM_TENANTS, default 'maga'); test tenants just store their alerts."""
    return tenant in {t.strip() for t in os.environ.get("TELEGRAM_TENANTS", "maga").split(",") if t.strip()}


def add_alert(tenant: str, user: str, severity: str, text: str, notify: bool = True) -> dict:
    """Every alert (REST or session) lands here: stored for the app's poll, and pushed to Telegram if configured.
    A repeat of the same alert within DEDUPE_S is not stored or sent again; the earlier row comes back with deduped=True."""
    now = time.time()
    dup = one(
        "select * from alerts where tenant=? and user=? and severity=? and text=? and ts>? order by ts desc limit 1",
        tenant,
        user,
        severity,
        text,
        now - DEDUPE_S,
    )
    if dup:
        log.warning("alert deduped (same as #%s within %ss): %.80s", dup["id"], DEDUPE_S, text)
        return dup | {"deduped": True}
    i = insert("alerts", tenant=tenant, user=user, severity=severity, text=text, ts=now)
    if notify and telegram_on(tenant):  # notify=False: a low-priority row for the family list only
        if now - TG_LAST.get((tenant, user), 0) < TG_MIN_GAP_S:
            log.warning("telegram dropped (rate limit %ss per user): %.80s", TG_MIN_GAP_S, text)
        else:
            TG_LAST[(tenant, user)] = now
            telegram(severity, text)
    return one("select * from alerts where id=?", i)


def settings(tenant: str, user: str) -> dict:
    out = {r["key"]: r["value"] for r in rows("select key, value from settings where tenant=? and user=?", tenant, user)}
    u = one("select mode from users where tenant=? and id=?", tenant, user)
    out.setdefault("experts_enabled", ["health"])
    out.setdefault(
        "maga_voice", "son"
    )  # docs/decisions.md #54: Maga speaks as her son or daughter  # docs/decisions.md #47: the son toggles experts per parent; health on by default
    return {**out, "mode": u["mode"]} if u else out


def set_settings(tenant: str, user: str, vals: dict) -> None:
    with db() as c:
        c.executemany(
            "insert into settings values(?,?,?,?) on conflict(tenant,user,key) do update set value=excluded.value",
            [(tenant, user, k, json.dumps(v)) for k, v in vals.items()],
        )
        if "mode" in vals:  # users.mode is the source of truth; settings.mode mirrors it
            c.execute("update users set mode=? where tenant=? and id=?", (vals["mode"], tenant, user))


# --- seed --------------------------------------------------------------------
# server/data/seed.local.json (gitignored, Sid's real family) replaces any of these keys; same shape.
# people/routines rows may carry "user" (default "amma"); settings is {user: {key: value}}.
# Changing that file's content wipes and reseeds the tenant's users/people/routines/settings on the next start.

SEED = {
    "users": [
        dict(id="amma", name="Amma", role="elder", lang="hi-IN", mode="instruct"),
        dict(id="appa", name="Appa", role="elder", lang="hi-IN", mode="instruct"),
        dict(id="ravi", name="Ravi", role="guardian", lang="en-IN", mode="instruct"),
    ],
    "people": [
        dict(
            name="Ravi",
            relation="son",
            phone="+1 415 555 0142",
            aliases=["Ravi beta", "beta", "रवि"],
            notes="Lives in the US (California). Usually calls on Sunday mornings.",
        ),
        dict(
            name="Priya",
            relation="granddaughter",
            phone="+91 98450 11223",
            aliases=["Pinky", "प्रिया"],
            notes="Ravi's daughter; studies in Bengaluru.",
        ),
        dict(
            name="Dr. Sharma",
            relation="doctor",
            phone="+91 80 4110 2233",
            aliases=["doctor sahab", "डॉक्टर साहब"],
            notes="Family doctor; clinic near the temple.",
        ),
        dict(
            name="Lakshmi",
            relation="neighbour",
            phone="+91 98860 44556",
            aliases=["Lakshmi aunty", "लक्ष्मी"],
            notes="Lives next door and keeps a spare key.",
        ),
    ],
    "households": [dict(id="home", name="Home")],
    "profile": [  # {user, kind: medication|relation|condition|doctor|preference, data: {...}}
        dict(
            user="amma",
            kind="medication",
            data=dict(
                name="Metformin",
                dose="500 mg",
                times=["21:00"],
                food="after dinner",
                purpose="diabetes",
                prescribed_by="Dr. Sharma",
                spoken="मेटफॉर्मिन पाँच सौ",
            ),
        ),
        dict(
            user="amma",
            kind="medication",
            data=dict(
                name="Amlodipine",
                dose="5 mg",
                times=["08:00"],
                food="after breakfast",
                purpose="blood pressure",
                prescribed_by="Dr. Sharma",
                spoken="एम्लोडिपिन पाँच",
            ),
        ),
        dict(
            user="appa",
            kind="medication",
            data=dict(
                name="Aspirin",
                dose="75 mg",
                times=["14:00"],
                food="after lunch",
                purpose="heart",
                prescribed_by="Dr. Sharma",
                spoken="एस्पिरिन",
            ),
        ),
        dict(user="amma", kind="condition", data=dict(name="Type 2 diabetes", since="", notes="")),
        dict(user="amma", kind="condition", data=dict(name="High blood pressure", since="", notes="")),
        dict(
            user="amma",
            kind="place",
            data=dict(
                name="Temple",
                address="Shiva Temple, MG Road, Bengaluru",
                aliases=["mandir", "मंदिर"],
                lat=None,
                lng=None,
                notes="Goes every Tuesday.",
            ),
        ),
        dict(
            user="amma",
            kind="place",
            data=dict(
                name="Dr. Sharma's clinic",
                address="Jayanagar, Bengaluru",
                aliases=["clinic", "doctor", "डॉक्टर"],
                lat=None,
                lng=None,
                notes="",
            ),
        ),
    ],
    "routines": [
        dict(title="Metformin 500 mg", kind="medicine", schedule="every night after dinner", details="Diabetes tablet."),
        dict(title="Amlodipine 5 mg", kind="medicine", schedule="every morning after breakfast", details="Blood pressure tablet."),
        dict(title="Morning bhajans", kind="habit", schedule="daily at 7:00 AM", details="Likes to listen to bhajans on YouTube."),
        dict(title="Temple visit", kind="event", schedule="every Tuesday", details="Goes to the temple."),
    ],
    "settings": {
        "amma": {
            "allowed_apps": [
                "com.google.android.youtube",
                "com.google.android.dialer",
                "com.google.android.apps.photos",
                "com.android.camera2",
                "com.ubercab",
            ],
            "spend_limit": 500,
        }
    },
}


def init() -> list[tuple[str, int]]:
    """Create tables and seed. Returns the (table, id) rows it inserted so the caller can tell the context engine."""
    with db() as c:
        c.executescript(SCHEMA)
        cols = [r[1] for r in c.execute("pragma table_info(users)")]
        if "household" not in cols:  # DBs from before households
            c.execute("alter table users add column household text not null default 'home'")
        if "aliases" not in cols:
            c.execute("alter table users add column aliases text not null default '[]'")
        dcols = [r[1] for r in c.execute("pragma table_info(doses)")]
        for col, ddl in (
            ("via", "text not null default ''"),
            ("late", "integer not null default 0"),
            ("superseded", "integer not null default 0"),
        ):
            if col not in dcols:  # DBs from before Pixel r2
                c.execute(f"alter table doses add column {col} {ddl}")
    local = PATH.parent / "seed.local.json"
    raw = local.read_bytes() if local.exists() else b""
    src = f"local:{hashlib.sha1(raw).hexdigest()[:12]}" if raw else "fake-v2"
    if (one("select value from settings where tenant='maga' and user='' and key='seed'") or {}).get("value") == src:
        return []
    seed = SEED | (json.loads(raw) if raw else {})
    with db() as c:
        for t in ("users", "people", "routines", "settings", "households", "profile"):
            c.execute(f"delete from {t} where tenant='maga'")
        c.execute("insert or ignore into tenants values('maga','Maga',?)", (time.time(),))
    ctx = Path(os.environ.get("CONTEXT_DIR", PATH.parent / "context")) / "maga"
    if ctx.is_dir():  # a new seed means a new family: the engine must forget the old one (reseed only, before it opens files)
        shutil.rmtree(ctx)
        log.warning("reseed %s: wiped %s", src, ctx)
    for h in seed["households"]:
        insert("households", tenant="maga", **h)
    for u in seed["users"]:
        insert("users", tenant="maga", **u)
    for user, vals in seed["settings"].items():
        set_settings("maga", user, vals)
    set_settings("maga", "", {"seed": src})
    new = [
        (t, insert(t, tenant="maga", user=r.get("user", "amma"), **{k: v for k, v in r.items() if k != "user"}))
        for t in ("people", "routines", "profile")
        for r in seed[t]
    ]
    return new


# --- family-facing words: plain sentences, her name, the app's name, 12-hour time (no packages/severities) ----

APP_NAMES = {
    "sms": "Messages",
    "com.google.android.apps.messaging": "Messages",
    "com.android.mms": "Messages",
    "com.android.messaging": "Messages",
    "com.samsung.android.messaging": "Messages",
    "com.whatsapp": "WhatsApp",
    "com.whatsapp.w4b": "WhatsApp Business",
    "org.telegram.messenger": "Telegram",
    "org.telegram.messenger.web": "Telegram",
    "org.thoughtcrime.securesms": "Signal",
    "com.facebook.orca": "Messenger",
    "com.google.android.dialer": "Phone",
    "com.android.dialer": "Phone",
    "com.samsung.android.dialer": "Phone",
    "com.android.server.telecom": "Phone",
    "com.truecaller": "Truecaller",
    "com.google.android.gm": "Gmail",
    "com.microsoft.office.outlook": "Outlook",
    "com.google.android.youtube": "YouTube",
    "com.ubercab": "Uber",
    "com.olacabs.customer": "Ola",
}


def app_name(pkg: str, label: str = "") -> str:
    if pkg in APP_NAMES:
        return APP_NAMES[pkg]
    return label or (pkg.rsplit(".", 1)[-1].capitalize() if pkg else "her phone")


def clock(ts: float | None = None) -> str:
    """'1:12 AM'."""
    return time.strftime("%I:%M %p", time.localtime(ts)).lstrip("0")


def clock_hhmm(hhmm: str) -> str:
    """'21:00' -> '9:00 PM'."""
    try:
        return clock(time.mktime(time.strptime(f"2000-01-01 {hhmm}", "%Y-%m-%d %H:%M")))
    except ValueError:
        return hhmm


def who(tenant: str, user: str) -> dict:
    """{name: 'Amma', she: 'She', her: 'her', him: 'her'} from her profile (settings.pronoun: her | his | their)."""
    u = one("select name from users where tenant=? and id=?", tenant, user) or {}
    name = (u.get("name") or user).strip()
    name = name[:1].upper() + name[1:]
    p = settings(tenant, user).get("pronoun", "their")
    she, him, was, has = {"her": ("She", "her", "was", "has"), "his": ("He", "him", "was", "has")}.get(p, ("They", "them", "were", "have"))
    return {"name": name, "she": she, "her": p, "him": him, "was": was, "has": has}


def short(text: str, n: int = 60) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def log_activity(tenant: str, user: str, kind: str, text: str) -> None:
    """What happened today, for the 8 PM summary: action | dose_taken | dose_missed | reminder | scam."""
    insert("activity", tenant=tenant, user=user, kind=kind, text=text, ts=time.time())


# --- alert delivery beyond the app ----------------------------------------------


def telegram(severity: str, text: str, raw: bool = False) -> None:
    """Fire-and-forget Bot API sendMessage when TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are set.
    raw=True sends text as is (it must carry its own marker, e.g. the daily summary)."""
    tok, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not (tok and chat):
        return

    def go():
        try:
            r = httpx.post(
                f"https://api.telegram.org/bot{tok}/sendMessage",
                json={"chat_id": chat, "text": text if raw else f"{MARKER} {text}"},
                timeout=10,
            )
            if r.status_code != 200:
                log.warning("telegram sendMessage -> HTTP %s", r.status_code)
        except Exception as e:  # never log the URL: it carries the token
            log.warning("telegram sendMessage failed: %s", type(e).__name__)

    threading.Thread(target=go, daemon=True).start()
