"""Multi-tenant context engine. Design: docs/research/context-engines.md section 4.

One SQLite file per (tenant, user): server/data/context/<tenant>/<user>.db. Hot namespaces stay
in RAM (fact matrix, alias dict, entity-fact graph) in an LRU, so switching users costs a dict hit.

Read path (no LLM, no network): fold the query -> keyword (FTS5 BM25) and entity/alias match run
while the query embeds on another thread -> dense cosine + personalized PageRank over the
entity-fact graph -> weighted reciprocal rank fusion x recency/importance/validity priors ->
an always-on profile block + facts packed to the token budget, with an adaptive cut.

Write path: the row (fact, FTS, entities, aliases, mentions, edges) is inserted at once so it is
searchable immediately; a background Haiku call (extract.py) adds multi-script keywords and, for
free text, extracted facts. Facts are added, never overwritten (supersede + valid_to).
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sqlite3
import threading
import time
import unicodedata
from collections import OrderedDict, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import scipy.sparse as sp

from core.contracts import ContextItem, ContextPack
from core.latency import mark

from .embed import embedder

DATA = Path(os.environ.get("CONTEXT_DIR", Path(__file__).resolve().parents[1] / "data/context"))
DAY = 86400.0
TZ = ZoneInfo(os.environ.get("CONTEXT_TZ", "Asia/Kolkata"))  # one clock for every "today/yesterday/subah" decision


def _local(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, TZ)


READ_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="ctx-read")
WRITE_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ctx-write")  # LLM calls, off the read pool
# prefetch gets its own thread: a retrieve running on READ_POOL that waits on an embed queued on READ_POOL could deadlock
PREFETCH_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ctx-prefetch")
TRACE_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ctx-trace")  # X-ray records, off the read path
TRACE_KEEP = 200
WHY = {"bm25": "bm25", "dense": "vector", "entity": "graph", "graph": "graph", "time": "recent"}

SCHEMA = """
pragma journal_mode=wal; pragma synchronous=normal;
create table if not exists fact(id integer primary key, text text not null, keywords text not null default '',
  kind text not null, src text, importance real not null, observed real not null,
  valid_from real, valid_to real, superseded_by integer, emb blob not null, meta text);
create index if not exists fact_src on fact(src);
create virtual table if not exists fact_fts using fts5(body, content='', contentless_delete=1,
  tokenize="unicode61 remove_diacritics 2 categories 'L* N* Co Mn Mc'");
create table if not exists entity(id integer primary key, name text not null, type text);
create table if not exists alias(norm text not null, entity integer not null, primary key(norm, entity));
create table if not exists mention(entity integer not null, fact integer not null, primary key(entity, fact));
create table if not exists edge(src integer not null, rel text, dst integer not null, fact integer);
create table if not exists trace(id integer primary key, ts real not null, data text not null);
"""

IMPORTANCE = {
    "action": 2,
    "medication": 5,
    "person": 4,
    "doctor": 4,
    "condition": 4,
    "relation": 4,
    "routine": 4,
    "preference": 3,
    "fact": 3,
    "event": 3,
    "dose_event": 3,
    "episode": 2,
}
# shared in a household file (the family graph); everything else is personal
SHARED_KINDS = {"person", "relation", "doctor"}
TAU = {"episode": 30 * DAY, "event": 14 * DAY, "turn": 7 * DAY}  # recency decay; other kinds don't decay
PROFILE_ORDER = {"medication": 0, "person": 1, "doctor": 2, "condition": 3, "routine": 4, "preference": 5, "place": 6}
CHANNELS = ("dense", "bm25", "entity", "graph", "time")
DATED = {"episode", "event", "turn", "dose_event", "action"}
STATE_KINDS = {"medication", "routine", "preference", "person", "doctor", "condition", "relation"}
TITLES = {"dr", "mr", "mrs", "ms", "aunty", "aunti", "uncle", "ji", "sahab", "sir", "madam"}

# --- text normalization -------------------------------------------------------
_TOK = re.compile(r"[\wऀ-෿‌‍]+")
# ponytail: heuristic romanization folding (dawai/davaai/davai collide); swap for a transliterator if recall suffers
_FOLD = [(re.compile(p), r) for p, r in [("ph", "f"), ("w", "v"), ("aa", "a"), ("ee", "i"), ("oo", "u"), (r"([b-df-hj-np-tv-z])\1", r"\1")]]


def fold(s: str) -> list[str]:
    out = []
    for t in _TOK.findall(unicodedata.normalize("NFC", s).lower()):
        if t.isascii():
            for p, r in _FOLD:
                t = p.sub(r, t)
            if len(t) < 2 and not t.isdigit():
                continue
        out.append(t)
    return out


def _fset(words: str) -> set[str]:
    return {t for w in words.split() for t in fold(w)}


STOP = _fset("""the a an is are was were be what when where who whom which how do does did i my me mine to of in on at
 for and or it its you your should can could will would please tell maga us we our this that there have has had am
 any some about with from up get give let lets s hai ka ki ke ko kya kab kaun kahan kaise se mein mujhe mera meri mere
 aur toh ho na nahi bhi yeh ye vo voh woh tha thi the ji
 है का की के को क्या मेरी मेरा मेरे में से और तो भी""")
ACK = _fset("""thank thanks you ok okay haan ha han hmm theek thik hai accha acha achha hello hi hey maga namaste bye good
 morning night dhanyavad shukriya yes no nahi sure fine great nice ji beta beti जी हाँ हां ठीक है धन्यवाद नमस्ते शुक्रिया
 अच्छा बेटा बेटी""")
WEEKDAYS = {
    t: i
    for i, ws in enumerate(
        [
            "monday somvar",
            "tuesday mangalvar",
            "wednesday budhvar",
            "thursday guruvar",
            "friday shukravar",
            "saturday shanivar",
            "sunday ravivar itvar",
        ]
    )
    for t in _fset(ws)
}
T_YESTERDAY, T_TODAY = _fset("yesterday kal कल ನಿನ್ನೆ"), _fset("today aaj tonight आज ಇವತ್ತು")
T_JUST = _fset("abhi abi just earlier recently अभी थोड़ी")
T_HABIT = _fset("every daily roz roj rozana har usually always हर रोज़ रोज रोजाना")
# part of the day -> (start hour, end hour) on the chosen day; night runs past midnight
PARTS = {
    t: hours
    for words, hours in [
        ("morning subah subha savere सुबह सवेरे ಬೆಳಿಗ್ಗೆ", (4, 12)),
        ("afternoon dopahar dupahar दोपहर ಮಧ್ಯಾಹ್ನ", (12, 16)),
        ("evening shaam sham शाम ಸಂಜೆ", (16, 21)),
        ("night tonight raat rat रात ರಾತ್ರಿ", (19, 28)),
    ]
    for t in _fset(words)
}
# conversational/episodic cues: the query is about what happened, so the recent-episodes block rides along
EPISODIC = _fset("""did happened said saying told talked talk talking doing conversation discuss earlier before remember
 was were bataya batayi maine humne hamne kiya hua bola boli kaha kahi baat pehle abhi suna dekha tha thi मैंने हमने किया कहा
 बोला बोली बताया बताई बात पहले अभी हुआ सुना देखा था थी""")
T_LAST, T_TIME, T_WEEK = _fset("last pichli pichle पिछली पिछले"), _fset("time baar बार"), _fset("week hafte hafta हफ्ते सप्ताह")
MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
MONTH_WORDS = _fset("january february march april june july august september october november december")
# relation word -> extra aliases, so "call my son" / "beta ko phone" link to the person
RELATION_ALIASES = {
    "son": "beta bete बेटा बेटे",
    "daughter": "beti बेटी",
    "daughter-in-law": "bahu बहू",
    "son-in-law": "damad दामाद",
    "granddaughter": "poti potI naatin पोती नातिन",
    "grandson": "pota naati पोता नाती",
    "husband": "pati पति पतिदेव spouse",
    "wife": "patni biwi पत्नी बीवी spouse",
    "brother": "bhai भाई",
    "sister": "behen बहन",
    "mother": "maa mummy माँ",
    "father": "papa pitaji पिताजी",
    "doctor": "daktar डॉक्टर",
    "neighbour": "padosi neighbor पड़ोसी",
    "neighbor": "padosi neighbour पड़ोसी",
    "friend": "dost saheli दोस्त सहेली",
    "maid": "bai kaamvali कामवाली",
    "milkman": "doodhwala दूधवाला",
    "priest": "pujari पुजारी",
}


# --- intent routing (no LLM): rules first, then the nearest prototype by the query embedding -------------------
# budget: per-intent token cap; kinds: what the facts section may hold (None = anything); profile: always-on kinds;
# doses: add today's dose status per medicine; recent: add the last conversations
INTENTS = {
    "howto": dict(budget=0, profile=()),  # "how do I turn on WiFi": the screen is the context, memory adds nothing
    "call": dict(budget=250, kinds={"person", "doctor", "relation"}, profile=("person", "doctor"), top_k=2),
    "medicine": dict(
        budget=450, kinds={"medication", "dose_event", "condition", "doctor", "episode", "fact"}, profile=("medication",), doses=True
    ),
    "health": dict(
        budget=550,
        kinds={"condition", "doctor", "medication", "dose_event", "episode", "event", "fact"},
        profile=("condition", "doctor"),
        doses=True,
    ),
    "routine": dict(budget=400, kinds={"routine", "preference", "medication", "event", "fact"}, profile=("routine", "preference")),
    # open questions: the hybrid ranking's top k (graph expansion included) instead of a narrow adaptive pack
    # (tuned on LoCoMo dev conversations 0-3 only: top 35 by fused rank, entity/graph expansion x1.5 for multi-hop,
    # extracted facts x1.3 over the raw lines they came from; the budget still caps the pack)
    "conversational": dict(
        budget=800, profile=(), recent=True, now=True, top_k=35, extracted_boost=1.3, weights={"graph": 1.5, "entity": 1.5}
    ),
    "general": dict(
        budget=None,
        profile=("medication", "person", "routine"),
        recent=True,
        top_k=35,
        extracted_boost=1.3,
        weights={"graph": 1.5, "entity": 1.5},
    ),
    # "वो वाला वीडियो", "do that again", "the link Ravi sent": the exact past action and its ref first
    "reference": dict(budget=350, kinds={"action", "episode", "preference"}, profile=(), actions=True),
    # "play bhajans" / "open that video": the last things she played and what she likes, nothing else
    "media": dict(budget=300, kinds={"action", "preference"}, profile=("preference",), actions=True, top_k=4),
    # "take me to the temple" / "book an Uber": her saved places and recent rides
    "travel": dict(budget=300, kinds={"place", "action", "event"}, profile=("place",), actions=True, top_k=4),
}
R_HOWTO_Q = _fset("how kaise kaisa tarika कैसे तरीका")
R_DEVICE = _fset("""wifi vifi bluetooth settings setting volume brightness whatsapp camera torch flashlight screen font
 ringtone internet data app apps update photo photos video youtube button battery charge charging mobile phone""")
R_CALL = _fset("call phone dial ring lagao lagaao milao number contact baat कॉल फ़ोन फोन नंबर मिलाओ लगाओ")
R_MED = _fset("""medicine medicines medication medications tablet tablets pill pills dose doses dawai dawa davai dawaiyan
 goli goliyan capsule syrup drops sachet vitamin leni lena metformin amlodipine atorvastatin telmisartan insulin thyroxine
 दवा दवाई दवाइयाँ गोली गोलियाँ टैबलेट खुराक""")
# "kal raat wali li thi?": a dose question with no medicine word (took + which one / when)
R_TOOK = _fset("li liya lii le khayi khaai khai taken took ले ली लिया खाई खा")
# "I already took it", "ले ली", "खा ली": nothing but a 'took' -> a dose confirmation, answer from today's log
R_TOOK_FILLER = _fset("already it them that this have has had haan han ji yes maine hai haa पहले ही मैंने हाँ जी है")
# "एक और ले लूँ?", "क्या मैं दो गोली ले लूँ?", "Should I take one more?": a dose-quantity question (safety!)
R_TAKE = _fset("take taking have eat le lu lun loon lena kha khaa khau ले लूँ लूं लेलूँ खा खाऊँ खालूँ")
R_QTY = _fset("another extra double more one two second ek aur do dabal एक और दो डबल दूसरी ज़्यादा ज्यादा")
R_HEALTH = _fset("""doctor dr health pain dard sugar bp pressure diabetes cholesterol fever bukhar dizzy chakkar checkup
 hospital clinic appointment report test sick unwell bimar बीमार दर्द डॉक्टर शुगर बुखार चक्कर अस्पताल""")
R_ROUTINE = _fset("routine schedule daily every usually habit roz rozana hamesha रोज़ रोज हमेशा")
R_PLAY = _fset(
    "play played playing video videos youtube song songs gaana bhajan bhajans music lagao chalao chala sunao वीडियो गाना भजन लगाओ चलाओ सुनाओ"
)
R_TRAVEL = _fset("""go going goto uber ola cab taxi auto ride rapido directions route rasta map maps reach jana jaana chalna
 जाना रास्ता कैब ऑटो पहुँचना""")
R_VEHICLE = _fset("""auto autos autorickshaw rickshaw cab cabs taxi uber ola rapido car gaadi gadi gaddi
 ऑटो रिक्शा कैब टैक्सी गाड़ी गाडी कार""")
R_GOING = _fset("jaana jana jaane chalo chalna pahunchao जाना जाने चलो चलना पहुँचाओ")  # "mandir jaana hai", "le chalo"
R_AGAIN = _fset("again dobara dubara phirse wahi vahi same वही दोबारा दुबारा")
R_THAT = _fset("vo voh wo woh that us उस वो वह")
R_WALA = _fset("wala wali vala vali वाला वाली वाले")
R_SENT = _fset("sent bheja bheji forward forwarded भेजा भेजी")
R_REFTHING = _fset("video link song gaana bhajan movie photo message place cab vidio वीडियो लिंक गाना भजन")
PROTOTYPES = {
    "call": ["Call my son", "Phone Ravi", "Dial the doctor's number", "What is Lakshmi's phone number?"],
    "medicine": ["Which tablet do I take at night?", "Did I take my medicine?", "What is my sugar medicine dose?"],
    "health": ["My knee hurts", "When is my doctor appointment?", "What did the doctor say about my sugar?"],
    "routine": ["What do I do every morning?", "When does the milkman come?", "What time is my walk?"],
    "howto": ["How do I turn on WiFi?", "How do I send a photo on WhatsApp?", "How do I increase the volume?"],
    "conversational": ["What did we talk about?", "What did I do yesterday?", "What happened this morning?"],
}


def is_reference(s: set[str]) -> bool:
    """'do that again', 'वो वाला वीडियो', 'जो कल देखा था', 'पिछली बार वाला', 'the link Ravi sent'."""
    return bool(
        s & R_AGAIN
        or (s & R_WALA and (s & R_THAT or s & T_LAST))
        or ({"jo", "जो"} & s and s & EPISODIC)
        or (s & R_REFTHING and (s & R_SENT or s & R_THAT and s & EPISODIC))
    )


def classify(toks: list[str], q: np.ndarray | None = None) -> str | None:
    """Rules on the folded query; None means 'ask the prototypes' (needs the query embedding)."""
    s = set(toks)
    if s & R_HOWTO_Q and s & R_DEVICE and not s & R_MED:
        return "howto"
    if s & R_TAKE and s & R_QTY and not s & (R_PLAY | R_CALL):  # "एक और ले लूँ?": her medicines + today's log
        return "medicine"
    if is_reference(s) and not (s & (R_HEALTH | R_MED) and not s & R_REFTHING):  # "my knee hurts again" is health
        return "reference"
    if s & R_MED or (s & R_TOOK and s & (R_WALA | T_YESTERDAY | T_TODAY | set(PARTS))):
        return "medicine"
    if s & R_TOOK and not s - R_TOOK - R_TOOK_FILLER - STOP:  # "I already took it?", "ले ली"
        return "medicine"
    episodic = bool(s & (EPISODIC | T_JUST | T_YESTERDAY | T_TODAY | set(WEEKDAYS))) and not s & T_HABIT
    if s & R_VEHICLE or (s & R_GOING and not s & R_MED):  # "call an auto", "गाड़ी बुला दो", "मंदिर जाना है, ऑटो बुला दो"
        return "travel"  # a ride, even with 'call/bula': her places and recent rides, not a contact card
    if s & R_CALL and not episodic:
        return "call"
    if s & R_TRAVEL and not s & R_MED:  # "I want to go to Ramji City", "uber book karo": her saved places + past rides
        return "travel"
    if s & R_PLAY and not s & R_MED:  # "play bhajans", "open that 3Blue1Brown video": what she played, what she likes
        return "media"
    if s & R_HEALTH:
        return "health"
    if episodic:
        return "conversational"
    if s & R_ROUTINE:
        return "routine"
    if q is None:
        return None
    sims = {k: float(v @ q) for k, v in _prototypes().items()}
    best = max(sims, key=sims.get)
    return best if sims[best] >= 0.86 else "general"


@lru_cache(maxsize=1)
def _prototypes() -> dict[str, np.ndarray]:
    out = {}
    for k, qs in PROTOTYPES.items():
        v = np.mean([embedder().query(x) for x in qs], axis=0)
        out[k] = v / np.linalg.norm(v)
    return out


RELATION_WORDS = {t for k, v in RELATION_ALIASES.items() for t in fold(k.replace("-", " ") + " " + v)} - STOP


def _ts(v) -> float | None:
    """Epoch seconds from a number or an ISO date; None for missing or unparseable (LLM-written dates can be '200?')."""
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except ValueError:
        m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(v))
        return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))).timestamp() if m else None


def _safe(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}", name or ""):
        raise ValueError(f"bad tenant/user id: {name!r}")
    return name


def time_range(toks: list[str], now: float, raw: str = "", episodic: bool = True) -> tuple[float, float] | None:
    """Explicit time words -> [start, end) epoch window. Day words (aaj/kal/yesterday/Tuesday/14 Nov/October/
    last week) combine with a part of the day (subah/morning, dopahar, shaam, raat/last night); "abhi"/"just now"
    is the last 3 hours. Habitual phrasing ("every morning", "roz") has no window."""
    s = set(toks)
    if s & T_HABIT:
        return None
    d = _local(now)
    day0 = d.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    tz = TZ
    part = next((PARTS[t] for t in toks if t in PARTS), None)
    day = None  # (start of a single day) or a full window
    if s & T_YESTERDAY or (part == PARTS["night"] and s & T_LAST):  # "kal", "last night"
        day = day0 - DAY
    elif s & T_TODAY:
        day = day0
    elif s & T_LAST and s & T_TIME:  # "last time": recent, newest first
        return now - 30 * DAY, now
    elif s & T_WEEK:
        return day0 - 13 * DAY, now  # "last week" said on a Saturday can mean 13 days back
    elif s & T_JUST:
        return now - 3 * 3600, now
    else:
        for t in toks:
            if t in WEEKDAYS:
                day = day0 - ((d.weekday() - WEEKDAYS[t]) % 7 or 7) * DAY
                break
    low = raw.lower()
    if day is None:
        for m in re.finditer(
            r"(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?([a-z]{3})[a-z]*(?:,?\s+(\d{4}))?|([a-z]{3})[a-z]*\s+(\d{1,2})(?!\d)(?:,?\s+(\d{4}))?",
            low,
        ):
            dd, mon, yr = (m.group(1), m.group(2), m.group(3)) if m.group(1) else (m.group(5), m.group(4), m.group(6))
            if mon in MONTHS and 1 <= int(dd) <= 31:
                day = datetime(int(yr) if yr else d.year, MONTHS[mon], int(dd), tzinfo=tz).timestamp()
                break
    if day is None and not part:  # "in July 2022", "in 2022"
        m = re.search(r"\b(january|february|march|april|may|june|july|august|september|october|november|december)\s+(\d{4})\b", low)
        if m:
            mo, yr = MONTHS[m.group(1)[:3]], int(m.group(2))
            return (datetime(yr, mo, 1, tzinfo=tz).timestamp(), datetime(yr + (mo == 12), mo % 12 + 1, 1, tzinfo=tz).timestamp())
        m = re.search(r"\b(?:in|during|of)\s+((?:19|20)\d{2})\b", low)
        if m:
            yr = int(m.group(1))
            return datetime(yr, 1, 1, tzinfo=tz).timestamp(), datetime(yr + 1, 1, 1, tzinfo=tz).timestamp()
    if day is None and not part:
        for t in toks:  # a bare month: "in October"
            if len(t) >= 3 and t[:3] in MONTHS and (t in MONTH_WORDS):
                mo = MONTHS[t[:3]]
                yr = d.year if mo <= d.month else d.year - 1
                a = datetime(yr, mo, 1, tzinfo=tz)
                b = datetime(yr + (mo == 12), mo % 12 + 1, 1, tzinfo=tz)
                return a.timestamp(), b.timestamp()
        return None
    if part:
        if day is None and not (episodic or "this" in s):  # "raat ko kaunsi dawai": habitual, not last night
            return None
        if day is None:  # "subah kya kiya": this morning, or yesterday's if this morning hasn't started
            day = day0 if day0 + part[0] * 3600 <= now else day0 - DAY
        return day + part[0] * 3600, day + part[1] * 3600
    return day, day + DAY


@contextmanager
def _tx(db: sqlite3.Connection):
    db.execute("begin immediate")
    try:
        yield db
        db.execute("commit")
    except BaseException:
        db.execute("rollback")
        raise


def _tokens(text: str) -> int:
    return max(1, len(text) // 4)


# --- one namespace (tenant, user) ----------------------------------------------
class NS:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.executescript(SCHEMA)
        try:  # files from before structured kinds
            self.db.execute("alter table fact add column meta text")
        except sqlite3.OperationalError:
            pass
        self.household = path.stem.startswith("household-")
        self.lock = threading.RLock()
        self.dirty, self.data_version, self.memo, self.gen = True, None, OrderedDict(), 0
        self.closed = False

    def close(self) -> None:
        """Close under the lock so the X-ray writer (another thread) never touches a closed connection."""
        with self.lock:
            if not self.closed:
                self.closed = True
                self.db.close()

    def fresh(self):
        """Reload the RAM view if we or another process wrote since the last load."""
        dv = self.db.execute("pragma data_version").fetchone()[0]
        if not self.dirty and dv == self.data_version:
            return
        with self.lock:
            self.dirty, self.data_version = False, dv
            self.memo.clear()
            self.gen += 1
            rows = self.db.execute(
                "select id,text,kind,src,importance,observed,valid_from,valid_to,superseded_by,emb,meta"
                " from fact where superseded_by is not 0 order by id"
            ).fetchall()  # 0 = forgotten
            self.meta = [json.loads(r[10]) if r[10] else {} for r in rows]
            self.ids = [r[0] for r in rows]
            self.row = {fid: i for i, fid in enumerate(self.ids)}
            self.text = [r[1] for r in rows]
            # what a retrieve could draw on (for the X-ray's "reads N of M tokens"); recomputed only on reload
            self.known_facts = sum(r[8] is None for r in rows)
            self.known_tokens = sum(_tokens(r[1]) for r in rows if r[8] is None)
            self.kind = [r[2] for r in rows]
            self.src = [r[3] for r in rows]
            self.imp = np.array([r[4] for r in rows], np.float32)
            self.when = np.array([r[6] if r[6] is not None else r[5] for r in rows], np.float64)
            self.until = np.array([r[7] if r[7] is not None else np.inf for r in rows], np.float64)
            self.old = np.array([r[8] is not None for r in rows], bool)
            self.episodes = sorted(
                (f for f in range(len(rows)) if self.kind[f] == "episode" and not self.old[f]), key=lambda f: -self.when[f]
            )
            # the always-on profile is the curated profile (family CRUD, learned preferences), not every claim the
            # extraction pulled out of a chat ("Joanna is writing a script" is not her profile)
            self.profile_rows = sorted(
                (
                    f
                    for f in range(len(rows))
                    if self.kind[f] in PROFILE_ORDER and not self.old[f] and not str(self.src[f] or "").startswith("extract")
                ),
                key=lambda f: (-self.imp[f], PROFILE_ORDER[self.kind[f]], f),
            )
            self.doses = [f for f in range(len(rows)) if self.kind[f] == "dose_event"]
            self.emerg = [self.kind[f] in EMERGENCY_KINDS and bool(EMERGENCY_RE.search(self.text[f])) for f in range(len(rows))]
            self.actions = sorted((f for f in range(len(rows)) if self.kind[f] == "action"), key=lambda f: -self.when[f])
            self.routines = [f for f in range(len(rows)) if self.kind[f] in ("routine", "preference") and not self.old[f]]
            self.E = np.vstack([np.frombuffer(r[9], np.float32) for r in rows]) if rows else np.zeros((0, embedder().dim), np.float32)
            ents = self.db.execute("select id, name from entity order by id").fetchall()
            erow = {e: i for i, (e, _) in enumerate(ents)}
            self.ent_name = [n for _, n in ents]
            self.alias = defaultdict(set)
            for norm, e in self.db.execute("select norm, entity from alias"):
                self.alias[norm].add(erow[e])
            men = [(erow[e], self.row[f]) for e, f in self.db.execute("select entity, fact from mention") if f in self.row]
            self.ent_facts = defaultdict(list)
            for e, f in men:
                self.ent_facts[e].append(f)
            edges = [(erow[s], erow[d]) for s, d in self.db.execute("select src, dst from edge")]
            ne, nf = len(ents), len(rows)
            self.ne = ne
            r = [e for e, _ in men] + [ne + f for _, f in men] + [a for a, _ in edges] + [b for _, b in edges]
            c = [ne + f for _, f in men] + [e for e, _ in men] + [b for _, b in edges] + [a for a, _ in edges]
            A = sp.csr_matrix((np.ones(len(r), np.float32), (r, c)), shape=(ne + nf, ne + nf))
            deg = np.asarray(A.sum(1)).ravel()
            deg[deg == 0] = 1
            self.PT = (sp.diags((1 / deg).astype(np.float32)) @ A).T.tocsr()

    # each channel returns fact rows, best first
    @staticmethod
    def top(s: np.ndarray, k: int = 50) -> list[int]:
        top = np.argpartition(-s, k)[:k] if len(s) > k else np.arange(len(s))
        return top[np.argsort(-s[top])].tolist()

    def bm25(self, toks: list[str], k: int = 50) -> list[int]:
        toks = [t for t in dict.fromkeys(toks) if t not in STOP]
        if not toks:
            return []
        rows = self.db.execute(
            "select rowid from fact_fts where fact_fts match ? order by rank limit ?", (" OR ".join(f'"{t}"' for t in toks), k)
        ).fetchall()
        return [self.row[r[0]] for r in rows if r[0] in self.row]

    def link(self, toks: list[str], user: str = "", relations: bool = True) -> list[int]:
        """Entity rows whose alias matches a 1-3 token span of the query. In a household file, relation words are
        stored per speaker ('amma|husband' -> Appa, 'appa|wife' -> Amma), so 'my son' resolves for whoever asks.
        relations=False (another member's own file) matches names only: her 'husband' is not the asker's."""
        hits: dict[int, int] = {}
        for n in (3, 2, 1):
            for i in range(len(toks) - n + 1):
                span = " ".join(toks[i : i + n])
                if n == 1 and span in STOP:
                    continue
                if not relations and set(toks[i : i + n]) & RELATION_WORDS:
                    continue
                for e in (*self.alias.get(span, ()), *self.alias.get(f"{user}|{span}", ())):
                    # a whole-name match beats a name part: "Ravi" is Ravi, not Ravi Kumar
                    hits[e] = max(hits.get(e, 0), n + 0.5 * (span == " ".join(fold(self.ent_name[e]))))
        return sorted(hits, key=lambda e: -hits[e])

    def entity_facts(self, ents: list[int], sim: np.ndarray, k: int = 50) -> list[int]:
        """Facts mentioning the linked entities: most entities matched first, then by query similarity."""
        count: dict[int, int] = defaultdict(int)
        for e in ents:
            for f in self.ent_facts.get(e, ()):
                count[f] += 1
        return sorted(count, key=lambda f: (-count[f], -sim[f]))[:k]

    def ppr(self, ents: list[int], dense_seeds: list[int], k: int = 50, alpha: float = 0.5, iters: int = 10) -> list[int]:
        """HippoRAG-2 style personalized PageRank: reset on linked entities (1) and dense top facts (0.05).
        10 iterations at damping 0.5 leave <0.1% of the mass unconverged.
        ponytail: full-graph power iteration, ~7 ms at 100k facts; push-style local PPR if one namespace gets that big"""
        if self.PT.nnz == 0:
            return []
        s = np.zeros(self.PT.shape[0], np.float32)
        s[ents] = 1.0
        s[[self.ne + f for f in dense_seeds]] += 0.05
        if s.sum() == 0:
            return []
        s /= s.sum()
        x = s.copy()
        for _ in range(iters):
            x = (1 - alpha) * s + alpha * (self.PT @ x)
        f = x[self.ne :].copy()
        f[dense_seeds] = 0  # the dense channel already ranks its seeds; surface what they lead to
        top = np.argpartition(-f, k)[:k] if len(f) > k else np.arange(len(f))
        return [int(i) for i in top[np.argsort(-f[top])] if f[i] > 0]

    def in_window(self, rng: tuple[float, float], now: float, k: int = 50) -> list[int]:
        a, b = rng
        rows = np.nonzero((self.when >= a) & (self.when < b))[0]
        rows = [f for f in rows.tolist() if self.kind[f] not in DATED or self.when[f] <= now]
        return sorted(rows, key=lambda f: (self.kind[f] not in DATED, -self.when[f]))[:k]


# --- the engine -------------------------------------------------------------------
class Engine:
    def __init__(self, root: Path | str = DATA, cache_size: int = 50):
        self.root = Path(root)
        self.cache: OrderedDict[tuple[str, str], NS] = OrderedDict()
        self.cache_size = cache_size
        self.lock = threading.Lock()
        self.log = True
        self.extract = os.environ.get("CONTEXT_EXTRACT", "1") == "1"
        self._prefetching = False
        self._hh: dict[str, dict] = {}

    def ns(self, tenant: str, user: str) -> NS:
        key = (_safe(tenant), _safe(user))
        with self.lock:
            ns = self.cache.get(key)
            if ns is None:
                ns = self.cache[key] = NS(self.root / tenant / f"{user}.db")
                if len(self.cache) > self.cache_size:
                    # ponytail: evicted handle closes even if a reader holds it; refcount if the LRU ever churns
                    self.cache.popitem(last=False)[1].close()
            self.cache.move_to_end(key)
        return ns

    # --- contract (async) ---
    async def retrieve(self, tenant: str, user: str, query: str, budget_tokens: int = 800, trace: bool = True) -> ContextPack:
        """trace=False for lookups that aren't a conversation turn (an expert's profile read, an eval), so the
        Context X-ray only shows what Maga read for her replies."""
        return await asyncio.to_thread(self.retrieve_sync, tenant, user, query, budget_tokens, trace=trace)

    async def write(self, tenant: str, user: str, text: str, kind: str = "episode", meta: dict | None = None) -> None:
        fid = await asyncio.to_thread(self.write_sync, tenant, user, text, kind, meta)
        if self.extract and not (meta or {}).get("deleted"):
            WRITE_POOL.submit(self._enrich, tenant, user, fid, self.target(tenant, user, kind, meta))

    def prefetch(self, tenant: str, user: str, partial_text: str = "", budget_tokens: int = 800) -> None:
        """Fire-and-forget: open the namespace, load its matrices, and retrieve on a partial transcript.
        A later retrieve() with the same (folded) text returns the memoized pack."""
        if self._prefetching:  # partials arrive faster than we need them; drop while one is in flight
            return
        self._prefetching = True

        def run():
            try:
                self.retrieve_sync(tenant, user, partial_text, budget_tokens, log=False)
            finally:
                self._prefetching = False

        PREFETCH_POOL.submit(run)

    # --- households (docs/decisions.md #37) ---
    def set_household(self, tenant: str, household: str, members: list, share_personal: bool = True) -> None:
        """Backend tells the engine who lives together. members: user ids or {user, name?, role?, aliases?}.
        Shared kinds (people, relations, doctors) then go to {tenant}/household-{household}, and each member's
        retrieve() fuses that family graph with their own file. With share_personal, a question that names another
        member ('when does Appa take Atorvastatin?') may also read that member's personal file; otherwise never."""
        ms = [dict(m) if isinstance(m, dict) else {"user": m} for m in members]
        for m in ms:
            _safe(m["user"])
        _safe(household)
        with self.lock:
            hh = self._households(tenant)
            hh[household] = {"members": ms, "share_personal": share_personal}
            path = self.root / _safe(tenant) / "households.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(hh, ensure_ascii=False, indent=1))

    def _households(self, tenant: str) -> dict:
        hh = self._hh.get(tenant)
        if hh is None:
            path = self.root / _safe(tenant) / "households.json"
            hh = self._hh[tenant] = json.loads(path.read_text()) if path.exists() else {}
        return hh

    def household_of(self, tenant: str, user: str) -> tuple[str | None, dict | None]:
        for hid, h in self._households(tenant).items():
            if any(m["user"] == user for m in h["members"]):
                return hid, h
        return None, None

    def _sources(self, tenant: str, user: str, toks: list[str]) -> list[tuple[str, str, NS]]:
        """(label, owner, namespace) to read: her own file, the family file, and another member's file only when
        the question names that member and the household allows it."""
        out = [("personal", user, self.ns(tenant, user))]
        hid, h = self.household_of(tenant, user)
        if not hid:
            return out
        hns = self.ns(tenant, f"household-{hid}")
        out.append(("household", f"household-{hid}", hns))
        if h.get("share_personal", True):
            with hns.lock:
                hns.fresh()
                named = {" ".join(fold(hns.ent_name[e])) for e in hns.link(toks, user)} if hns.ids else set()
            spans = set(toks) | {" ".join(toks[i : i + 2]) for i in range(len(toks) - 1)}
            for m in h["members"]:
                names = {" ".join(fold(x)) for x in (m["user"], m.get("name") or "", *(m.get("aliases") or [])) if x}
                if m["user"] != user and names & (spans | named):
                    out.append(("member", m["user"], self.ns(tenant, m["user"])))
        return out

    # --- read path ---
    def retrieve_sync(
        self,
        tenant: str,
        user: str,
        query: str,
        budget_tokens: int = 800,
        *,
        now: float | None = None,
        channels: tuple[str, ...] = CHANNELS,
        weights: dict | None = None,
        profile: bool = True,
        cut: float = 0.4,
        k: int | None = None,
        profile_tokens: int = 150,
        rrf_k: int = 10,
        priors: bool = True,
        recent: int = 2,
        recent_tokens: int = 160,
        intent: str | None = None,
        route: bool = True,
        log: bool = True,
        session: str | None = None,
        trace: bool = True,
    ) -> ContextPack:
        """route=True picks an intent (call/medicine/health/routine/howto/conversational/general) and assembles the
        pack for it with its own token cap; route=False is the plain hybrid pack (used by the ranking benches)."""
        t0 = time.perf_counter()
        record = log and trace  # (`trace` is reused below for the pack's debug dict)
        now = time.time() if now is None else now
        toks = fold(query)
        sources = self._sources(tenant, user, toks)
        own = sources[0][2]
        # ponytail: per-namespace locks (taken in name order) serialize reads (~ms) so a reload never swaps arrays
        # mid-query; a read-write lock if one user ever needs parallel reads
        with ExitStack() as stack:
            for _, _, ns in sorted(sources, key=lambda x: x[1]):
                stack.enter_context(ns.lock)
            for _, _, ns in sources:
                ns.fresh()
            key = (
                tuple(toks),
                budget_tokens,
                channels,
                str(weights),
                profile,
                cut,
                k,
                rrf_k,
                priors,
                recent,
                intent,
                route,
                tuple((o, ns.gen) for _, o, ns in sources),
                int(now // 60),
            )
            pack = own.memo.get(key)
            trace: dict = {"memo": pack is not None}
            if pack is None:
                pack = self._retrieve(
                    sources,
                    user,
                    query,
                    toks,
                    budget_tokens,
                    now,
                    channels,
                    weights or {},
                    profile,
                    cut,
                    k,
                    profile_tokens,
                    rrf_k,
                    priors,
                    recent,
                    recent_tokens,
                    intent,
                    route,
                    trace,
                )
                own.memo[key] = pack
                if len(own.memo) > 16:
                    own.memo.popitem(last=False)
            else:
                trace |= pack.trace
                trace["memo"] = True
        out = ContextPack(items=list(pack.items), tokens=pack.tokens)
        out.ids = pack.ids  # (owner, fact id), parallel to items
        out.ms = (time.perf_counter() - t0) * 1000
        out.trace = trace
        if record:  # Context X-ray: hand the record to the trace thread (~10 us here)
            known = [(ns.known_facts, ns.known_tokens) for lb, _, ns in sources if lb != "member" and ns.ids]
            TRACE_POOL.submit(
                _record_trace,
                own,
                user,
                query,
                budget_tokens,
                out,
                getattr(pack, "whys", None),
                getattr(pack, "skipped", 0),
                trace.get("intent"),
                sum(k[0] for k in known),
                sum(k[1] for k in known),
            )
        if log and self.log:
            mark(
                session or f"{tenant}/{user}",
                "context",
                out.ms,
                provider="local",
                items=len(out.items),
                tokens=out.tokens,
                memo=trace["memo"],
                intent=trace.get("intent"),
            )
        return out

    def _retrieve(
        self,
        sources,
        user,
        query,
        toks,
        budget,
        now,
        channels,
        weights,
        profile,
        cut,
        k,
        profile_tokens,
        rrf_k,
        priors,
        recent,
        recent_tokens,
        intent,
        route,
        trace,
    ):
        t = time.perf_counter
        a = t()
        if not [x for x in toks if x not in ACK]:  # "thank you", "haan theek hai": no lookup, profile only
            trace["route"] = "none"
            channels = ()
        if route and intent is None:
            intent = classify(toks) if channels else "general"
        if route and intent == "howto":
            trace["intent"] = "howto"
            pack = ContextPack()
            pack.ids, pack.trace, pack.whys, pack.skipped = [], dict(trace), [], 0
            return pack
        need_vec = bool({"dense", "graph", "entity"} & set(channels)) or (route and intent is None)
        fut = READ_POOL.submit(embedder().query, query) if need_vec else None
        episodic = bool(set(toks) & EPISODIC)
        first_person = bool(FIRST_PERSON_RE.search(query)) or bool(set(toks) & FIRST_PERSON)
        recency_cue = bool(set(toks) & (T_JUST | RECENT_TALK))  # "what were we talking about", "abhi"
        rng = time_range(toks, now, query, episodic) if "time" in channels else None
        per = []
        for label, owner, ns in sources:  # lexical channels while the query embeds
            if not ns.ids:
                continue
            ranked: dict[str, list[int]] = {}
            if "bm25" in channels:
                ranked["bm25"] = ns.bm25(toks)
            ents = (
                ns.link(toks, user if ns.household else "", relations=label != "member")
                if ("entity" in channels or "graph" in channels)
                else []
            )
            if rng:
                ranked["time"] = ns.in_window(rng, now)
            elif episodic and first_person and "time" in channels:  # "did I take...?": no time word, lean on today
                ranked["time"] = ns.in_window((now - DAY, now), now)
            per.append((label, owner, ns, ranked, ents))
        q = fut.result() if fut is not None else None
        trace["embed_ms"] = (t() - a) * 1000
        if route and intent is None:
            intent = classify(toks, q)
        intent = intent if route else "general"
        spec = INTENTS[intent]
        if route and spec["budget"] is not None:
            budget = min(budget, spec["budget"])
        if intent == "call":  # a call needs the contact, not another member's medicines
            per = [x for x in per if x[0] != "member"]
        trace |= {"intent": intent, "time": rng is not None, "episodic": episodic, "sources": [o for _, o, *_ in per]}
        cands = []  # (score, label, owner, ns, row)
        ent_names = []
        found_by: dict[str, dict] = {}
        for label, owner, ns, ranked, ents in per:
            if q is not None:
                sim = ns.E @ q
                if "dense" in channels:
                    ranked["dense"] = ns.top(sim)
                if "entity" in channels and ents:
                    ranked["entity"] = ns.entity_facts(ents, sim)
                if "graph" in channels:
                    ranked["graph"] = ns.ppr(ents, ns.top(sim, 5))
            ent_names += [ns.ent_name[e] for e in ents]
            score: dict[int, float] = defaultdict(float)
            best: dict[int, tuple[float, str]] = {}
            sw = spec.get("weights", {}) if route else {}
            for ch, rows in ranked.items():
                # an explicit "dopahar"/"kal" is a strong cue
                w = weights.get(ch, sw.get(ch, 2.0 if ch == "time" and rng else 1.0))
                for r, f in enumerate(rows):
                    c = w / (rrf_k + r + 1)
                    score[f] += c
                    if c > best.get(f, (0, ""))[0]:
                        best[f] = (c, ch)
            found_by[owner] = best
            # recency is a signal only when she asks about recent things ("what did I do", "abhi", "talking about");
            # a plain "when did X happen?" over months of history must not favour the last session
            recency = rng is None and (recency_cue or (episodic and first_person))
            for f in score if priors else ():
                kind = ns.kind[f]
                if recency and kind in TAU:
                    score[f] *= 0.5 + 0.5 * np.exp(-max(0.0, now - ns.when[f]) / TAU[kind])
                score[f] *= 1 + 0.1 * ns.imp[f]
                # an old version (superseded) or an expired state (a stopped medicine) is down-weighted; a past event
                # with an end date is still true history
                if (ns.old[f] or (ns.until[f] <= now and kind in STATE_KINDS)) and rng is None:
                    score[f] *= 0.3
            cands += [(sc, label, owner, ns, f) for f, sc in score.items()]
        trace["entities"] = ent_names
        if route and not (intent == "health" or EMERGENCY_RE.search(query)):
            # an emergency (fainting, chest pain, a critical alert) is context for 30 minutes; after that a new
            # conversation must not open with "lie down, call Appa" unless she brings it up
            cands = [c for c in cands if not (c[3].emerg[c[4]] and now - c[3].when[c[4]] > EMERGENCY_TTL)]
        kinds = spec.get("kinds") if route else None
        if kinds:  # orient, don't filter: "call the person who has my spare key" needs the fact that names her
            cands = [(sc * (1.6 if ns.kind[f] in kinds else 1.0), lb, o, ns, f) for sc, lb, o, ns, f in cands]
        xb = float(spec.get("extracted_boost", 1.0)) if route else 1.0
        if xb != 1.0:  # a clean extracted fact beats the raw line it came from
            cands = [(sc * (xb if str(ns.src[f] or "").startswith("extract") else 1.0), lb, o, ns, f) for sc, lb, o, ns, f in cands]
        cands.sort(key=lambda c: -c[0])
        trace["search_ms"] = (t() - a) * 1000
        items, used, ids, taken = [], 0, [], set()

        whys = []

        seen_sets: list[set] = []

        def add(it: ContextItem, owner: str, f: int | None, cap: int, why: str = "profile") -> bool:
            nonlocal used
            n = _tokens(it.text)
            if used + n > cap:
                return False
            ts = set(fold(re.sub(r"^\[[^\]]*\]\s*", "", it.text)))  # same words (minus the date) = same item
            if len(ts) > 3 and any(len(ts & o) / len(ts | o) >= 0.8 for o in seen_sets):
                return True  # a duplicate costs nothing and adds nothing
            seen_sets.append(ts)
            items.append(it)
            whys.append(why)
            ids.append((owner, None if f is None else int(f)))
            used += n
            if f is not None:
                taken.add((owner, f))
            return True

        if route and spec.get("now"):  # "Now: Saturday 7:05 AM. Usual around now: Morning bhajans (6 am)."
            it = self._now_item(sources, now)
            if it:
                add(it, user, None, budget, "now")
        if route and spec.get("actions"):  # the exact past action, with its ref (video id/url, contact, link)
            for it, owner, f in self._past_actions(per, toks, rng, q, now):
                add(it, owner, f, budget, "recent")
        if route and intent == "call":  # the person she means, phrased from her side: "Amma is your wife. Phone: ..."
            for it, owner, f in self._contact_cards(per, user, now):
                add(it, owner, f, budget, "graph")
        if profile and not (route and intent == "call" and ent_names):  # always-on block, intent-specific kinds
            # (a call to a named person gets that person first, not the whole address book)
            pk = set(spec["profile"] if route else ("medication", "person", "routine"))
            cap = used + min(profile_tokens, budget // 3 if route else budget // 4)
            for label, owner, ns in sources:
                if label == "member" or not ns.ids:
                    continue
                rows = ns.profile_rows
                if route and intent in ("medicine", "health") and q is not None:  # the medicine she asked about first
                    rows = sorted(rows, key=lambda f: -float(ns.E[f] @ q))
                for f in rows:
                    if ns.kind[f] in pk and ns.until[f] > now and not add(self._item(ns, f, 1.0), owner, ns.ids[f], cap):
                        break
        if route and spec.get("doses"):  # "did I take my medicine?": today's status per medicine, no LLM
            for label, owner, ns in sources:
                if label != "household" and ns.ids:
                    for it, f in self._dose_status(ns, owner, now, toks, rng):
                        add(it, owner, f, budget)
        if recent and channels and (recency_cue or (rng and rng[1] >= now - DAY)) and (not route or spec.get("recent")):
            cap, got, ns = used + min(recent_tokens, budget // 4), 0, sources[0][2]
            for f in ns.episodes if ns.ids else ():
                if got >= recent:
                    break
                if ns.when[f] <= now and not (ns.emerg[f] and now - ns.when[f] > EMERGENCY_TTL):
                    if not add(self._item(ns, f, 1.0, compact=True), user, ns.ids[f], cap, "recent"):
                        break
                    got += 1
            trace["recent"] = got
        top = cands[0][0] if cands else 0
        nret = 0
        k_eff = k if k is not None else (spec.get("top_k") if route else None)
        if route and k is None and intent == "call" and not ent_names:  # "call the lady who..." needs the hop
            k_eff = None
        for sc, label, owner, ns, f in cands:
            if (owner, ns.ids[f]) in taken:
                continue
            if k_eff is not None and nret >= k_eff:
                break
            if k_eff is None and sc < cut * top:
                break
            if add(self._item(ns, f, sc), owner, ns.ids[f], budget, WHY.get(found_by[owner].get(f, (0, "dense"))[1], "vector")):
                nret += 1
            elif k_eff is None:
                break
        trace["pack_ms"] = (t() - a) * 1000
        pack = ContextPack(items=items, tokens=used)
        pack.ids, pack.trace, pack.whys, pack.skipped = ids, dict(trace), whys, max(0, len(cands) - nret)
        return pack

    def clear_traces(self, tenant: str, user: str) -> int:
        """Drop this user's X-ray history (e.g. after lookups that shouldn't have been recorded)."""
        TRACE_POOL.submit(lambda: None).result()
        ns = self.ns(tenant, user)
        with ns.lock:
            return ns.db.execute("delete from trace").rowcount

    def traces(self, tenant: str, user: str, limit: int = 20) -> list[dict]:
        """Context X-ray: the last retrieve() packs served for this user, newest first (contracts, Round-6)."""
        TRACE_POOL.submit(lambda: None).result()  # flush what's queued
        ns = self.ns(tenant, user)
        rows = ns.db.execute("select id, data from trace order by id desc limit ?", (int(limit),)).fetchall()
        return [json.loads(d) | {"id": i} for i, d in rows]

    def _past_actions(self, per, toks: list[str], rng, q, now: float, k: int = 3):
        """Rank her recent actions: recency, topic (query similarity + keyword hit + named entity), the time window
        she said ('kal', 'subah'), and the kind of thing she means (video/link/call/place)."""
        s = set(toks)
        want = {t for t, ws in REF_TYPES.items() if s & ws}
        for label, owner, ns, ranked, ents in per:
            if label != "personal" or not ns.actions:
                continue
            acts = [f for f in ns.actions[:300] if ns.when[f] <= now]
            if not acts:
                continue
            sim = ns.E[acts] @ q if q is not None else np.zeros(len(acts), np.float32)
            lo, hi = float(sim.min()), float(sim.max())
            hit = set(ranked.get("bm25", ())) | {f for e in ents for f in ns.ent_facts.get(e, ())}
            topical = any(t not in REF_FILLER for t in toks)  # "do that again" has no topic: newest wins
            scored = []
            for i, f in enumerate(acts):
                m = ns.meta[f]
                ref = m.get("ref") or {}
                age_h = max(0.0, now - ns.when[f]) / 3600
                fresh = 1 / (1 + age_h / 24)
                if topical:
                    sc = 0.3 * fresh + 0.4 * ((sim[i] - lo) / (hi - lo) if hi > lo else 0) + 0.25 * (f in hit)
                else:
                    sc = fresh
                if rng and rng[0] <= ns.when[f] < rng[1]:
                    sc += 0.3
                if want and _ref_type(m.get("tool"), ref) in want:
                    sc += 0.25
                scored.append((sc, f))
            for sc, f in sorted(scored, reverse=True)[:k]:
                yield self._item(ns, f, sc), owner, ns.ids[f]

    def _now_item(self, sources, now: float) -> ContextItem | None:
        """'Now: Saturday 07:05 AM. Usual around now: ...' from routines and learned preferences whose time matches."""
        d = datetime.fromtimestamp(now)
        hour = d.hour + d.minute / 60
        part = next((p for p, (a, b) in PART_HOURS.items() if a <= hour < b), "night")
        usual = []
        for label, owner, ns in sources:
            if label == "member" or not ns.ids:
                continue
            for f in ns.routines:
                m, text = ns.meta[f], ns.text[f]
                days = {WEEKDAYS[t] for t in fold(text) if t in WEEKDAYS}
                if days and d.weekday() not in days:
                    continue
                h = _hour_of(" ".join(map(str, [m.get("times") or "", m.get("schedule") or "", m.get("time") or ""])) or text)
                if (h is not None and abs(h - hour) <= 1.5) or (m.get("part") == part and ns.kind[f] == "preference"):
                    usual.append(str(m.get("title") or text)[:90])
        if not usual:
            return None
        return ContextItem(f"Now: {d:%A %I:%M %p}. Usual around now: {'; '.join(usual[:3])}.", "now", "now", 1.0)

    def _contact_cards(self, per, user: str, now: float):
        """One card per person the question resolves to: that person's defining entry, preferring the asker's own
        (her relation word, her name for them), rendered in second person for the asker."""
        seen = set()
        for label, owner, ns, ranked, ents in per:
            for e in ents:
                defs = [
                    f
                    for f in ns.ent_facts.get(e, ())
                    if ns.kind[f] in ("person", "doctor")
                    and not ns.old[f]
                    and ns.until[f] > now
                    and e in ns.alias.get(" ".join(fold(str(ns.meta[f].get("name") or ""))), ())
                ]
                if not defs:
                    continue
                mine = [f for f in defs if label == "personal" or ns.meta[f].get("by") == user or f"{user}'s" in ns.text[f].lower()]
                f = (mine or defs)[-1]
                m = ns.meta[f]
                name = str(m.get("name"))
                key = " ".join(fold(ns.ent_name[e]))
                if key in seen:
                    continue
                seen.add(key)
                rel = m.get("relation") or ("doctor" if ns.kind[f] == "doctor" else "")
                text = f"{name} is your {rel}." if mine and rel else f"{name}."
                phones = {ns.meta[g].get("phone") for g in defs if ns.meta[g].get("phone")}
                text += f" Phone: {m.get('phone') or next(iter(phones))}." if phones else " (no phone saved)"
                also = [a for a in m.get("aliases") or [] if a != name][:4]
                text += f" Also called: {', '.join(also)}." if also else ""
                yield ContextItem(text, "contact", ns.src[f] or f"fact:{ns.ids[f]}", 1.0), owner, ns.ids[f]

    def _dose_status(self, ns: NS, owner: str, now: float, toks: list[str] = (), rng=None):
        """The dose log, read for the question (no LLM). One clock: the local date in CONTEXT_TZ (IST) from the single
        `now` of this retrieve. A dose belongs to the day it was DUE: a 21:00 dose logged (or escalated as missed)
        at 03:35 is last night's dose, whichever question asks.
        - which day: the day she names ('kal', 'yesterday', 'Wednesday', a date), else today;
        - which doses: a part of the day ('subah wali', 'raat ki') keeps only the medicines due then;
        - per medicine: taken (late if >60 min after its time) / missed / not logged yet, with the time;
        - today: the next dose due; 'this week' / 'kitni chhooti': per-medicine counts over the last 7 days."""
        d_now = _local(now)
        today_date = d_now.date()
        s = set(toks)
        part = next((PARTS[t] for t in toks if t in PARTS), None)
        target = _local(rng[0] + 1).date() if rng and rng[1] - rng[0] <= 2 * DAY else today_date
        today = target == today_date
        label = (
            "Today"
            if today
            else "Yesterday"
            if (today_date - target).days == 1
            else f"{datetime(target.year, target.month, target.day):%a %d %b}"
        )
        week = bool(s & T_WEEK) or bool(s & _fset("miss missed missing chhooti chhuti chooti छूटी"))
        meds = []
        for f in ns.profile_rows:
            if ns.kind[f] != "medication" or ns.until[f] <= now:
                continue
            m = ns.meta[f]
            name = str(m.get("name") or m.get("title") or (m.get("entities") or [""])[0] or ns.text[f][:60])
            times = m.get("times") or m.get("schedule") or []
            times = times if isinstance(times, list) else [times]
            hours = [h for h in (_hour_of(str(t)) for t in times) if h is not None]
            days = {WEEKDAYS[t] for t in fold(" ".join(map(str, [m.get("days") or "", *times]))) if t in WEEKDAYS}
            if part and hours and not any(part[0] <= h < part[1] or part[0] <= h + 24 < part[1] for h in hours):
                continue
            meds.append((f, m, name, fold(name)[:1], hours, days, f"{name} {m.get('dose') or ''}".strip()))

        def due_of(e, hours):
            """(due date, due hour) the event belongs to: the nearest scheduled time on its day or the day before,
            allowing a dose to be logged up to 3 h early; without a schedule, the event's own date."""
            t = _local(ns.when[e])
            if not hours:
                return t.date(), None
            best = None
            for back in (0, 1):
                dd = t.date() - timedelta(days=back)
                for h in hours:
                    due = datetime(dd.year, dd.month, dd.day, int(h), int(h % 1 * 60), tzinfo=TZ)
                    gap = (t - due).total_seconds()
                    if gap >= -3 * 3600 and (best is None or abs(gap) < abs(best[0])):
                        best = (gap, dd, h)
            return (best[1], best[2]) if best else (t.date(), None)

        def events(key, hours, dates):
            out = []
            for e in ns.doses:
                if ns.when[e] > now + 1 or fold(str(ns.meta[e].get("medication") or ""))[:1] != key:
                    continue
                dd, dh = due_of(e, hours)
                if dd in dates and (not part or dh is None or part[0] <= dh < part[1] or part[0] <= dh + 24 < part[1]):
                    out.append(e)
            return sorted(out, key=lambda e: ns.when[e])

        nxt = []
        for f, m, name, key, hours, days, lab in meds:
            if days and target.weekday() not in days:
                continue  # a weekly medicine on another day
            evs = events(key, hours, {target})
            due = ", ".join(f"{int(h):02d}:{int(h % 1 * 60):02d}" for h in hours) or (", ".join(map(str, m.get("times") or [])) or "")
            if evs:
                e = evs[-1]
                st = ns.meta[e].get("status") or "taken"
                t = _local(ns.when[e])
                late = (
                    st == "taken"
                    and hours
                    and due_of(e, hours)[1] is not None
                    and ((t - datetime(*due_of(e, hours)[0].timetuple()[:3], tzinfo=TZ)).total_seconds() / 3600 - due_of(e, hours)[1] > 1.0)
                )
                when = f"{t:%I:%M %p}" + ("" if t.date() == target else f" on {t:%a}")
                text = f"{label} ({owner}): {lab} - {st}{' late' if late else ''} at {when}" + (f" (due {due})." if due else ".")
                yield ContextItem(text, "dose_status", ns.src[e] or f"fact:{ns.ids[e]}", 1.0), ns.ids[e]
            else:
                if today:
                    overdue = hours and any(h <= d_now.hour + d_now.minute / 60 for h in hours)
                    word = "not logged yet, was due" if overdue else "not taken yet, due"
                else:
                    word = "no dose logged, was due"
                text = f"{label} ({owner}): {lab} - {word} {due}." if due else f"{label} ({owner}): {lab} - {word.split(',')[0]}."
                yield ContextItem(text, "dose_status", ns.src[f] or f"fact:{ns.ids[f]}", 1.0), None
            if today:
                for h in hours:
                    if h > d_now.hour + d_now.minute / 60:
                        nxt.append((h, lab))
        if today and nxt:
            h, lab = min(nxt)
            yield ContextItem(f"Next dose ({owner}): {lab} at {int(h):02d}:{int(h % 1 * 60):02d}.", "dose_status", "next-dose", 1.0), None
        if week:
            last7 = {today_date - timedelta(days=i) for i in range(7)}
            for f, m, name, key, hours, days, lab in meds:
                evs = events(key, hours, last7)
                st = [ns.meta[e].get("status") or "taken" for e in evs]
                missed_days = [f"{due_of(e, hours)[0]:%a}" for e in evs if (ns.meta[e].get("status") or "") == "missed"]
                yield (
                    ContextItem(
                        f"Last 7 days ({owner}): {lab} - taken {st.count('taken')}, missed {st.count('missed')}"
                        + (f" ({', '.join(missed_days)})" if missed_days else "")
                        + ".",
                        "dose_status",
                        "week-doses",
                        1.0,
                    ),
                    None,
                )

    @staticmethod
    def _item(ns: NS, f: int, score: float, compact: bool = False) -> ContextItem:
        text = _compact(ns.text[f]) if compact else ns.text[f]
        if ns.kind[f] in DATED:
            text = f"[{datetime.fromtimestamp(ns.when[f]):%a %d %b %Y %H:%M}] {text}"  # the year matters for "when"
        elif ns.kind[f] == "fact" and ns.src[f] and str(ns.src[f]).startswith("extract"):
            text = f"[{datetime.fromtimestamp(ns.when[f]):%d %b %Y}] {text}"  # when it was said
        if ns.old[f] or ns.until[f] < np.inf:
            text += f" (valid until {datetime.fromtimestamp(ns.until[f]):%d %b %Y})" if ns.until[f] < np.inf else " (outdated)"
        return ContextItem(
            text=text,
            kind="recent " + ns.kind[f] if compact else ns.kind[f],
            source=ns.src[f] or f"fact:{ns.ids[f]}",
            score=round(float(score), 4),
        )

    # --- write path ---
    def target(self, tenant: str, user: str, kind: str, meta: dict | None = None) -> str:
        """Which file a write lands in: the household's for shared kinds (people, relations, doctors) or
        meta.scope='household'; her own for everything else (medicines, doses, routines, episodes...)."""
        scope = (meta or {}).get("scope")
        hid, _ = self.household_of(tenant, user)
        if hid and (scope == "household" or (scope != "personal" and kind in SHARED_KINDS)):
            return f"household-{hid}"
        return user

    def write_sync(self, tenant: str, user: str, text: str, kind: str = "episode", meta: dict | None = None) -> int:
        """Insert one fact (searchable at once) and return its id. Structured kinds and their meta (docs/contracts.md,
        'Household and personal profile'): person {name, relation, phone, aliases}, relation {src, rel, dst},
        medication {name, dose, times, food, purpose, prescribed_by}, dose_event {medication, status, ts},
        condition {name, ...}, doctor {name, phone, speciality, clinic}, routine, preference, event. Common meta:
        id (stable source id; a new write with the same kind+id supersedes the old fact), entities, relations,
        keywords, ts, valid_from, valid_to, importance, supersedes, scope (household|personal), deleted."""
        meta = dict(meta or {})
        pre = meta.pop("_emb", None)  # bulk imports may bring a precomputed embedding
        if meta.get("deleted"):
            return self.forget(tenant, user, kind, meta["id"])
        stable = f"{kind}:{meta['id']}" if meta.get("id") not in (None, "") else None
        if kind == "routine" and meta.get("kind") == "medicine":  # backend routines carry their own sub-kind
            kind = "medication"
            meta.setdefault("name", meta.get("title"))
            meta.setdefault("times", meta.get("schedule"))
        text = (text or "").strip() or _describe(user, kind, meta)
        if not text:
            raise ValueError("empty write")
        kw = meta.get("keywords") or ""
        kw = " ".join(kw) if isinstance(kw, list) else str(kw)
        if kind == "action":  # the words she'll use to point back at it: "video", "link", "gaana", the channel
            t = _ref_type(meta.get("tool"), meta.get("ref") or {})
            kw = " ".join(
                [
                    kw,
                    *{
                        "youtube": ["video", "वीडियो", "gaana", "bhajan"],
                        "link": ["link", "लिंक"],
                        "maps": ["place", "map", "jagah"],
                        "contact": ["call", "phone"],
                    }.get(t, []),
                ]
            ).strip()
        src = stable or meta.get("src") or meta.get("source")
        observed = _ts(meta.get("ts")) or time.time()
        vf, vt = _ts(meta.get("valid_from")), _ts(meta.get("valid_to"))
        imp = float(meta.get("importance") or IMPORTANCE.get(kind, 3))
        emb = embedder().docs([text + (" | " + kw if kw else "")])[0] if pre is None else np.asarray(pre, np.float32)
        ns = self.ns(tenant, self.target(tenant, user, kind, meta))
        speaker = user if ns.household else ""
        if kind in ("action", "event") and not stable:  # the same action logged twice (episode line + direct write)
            dup = ns.db.execute(
                "select id from fact where kind=? and text=? and superseded_by is null and abs(observed - ?) < 900 limit 1",
                (kind, text, observed),
            ).fetchone()
            if dup:
                return dup[0]
        keep = {k: v for k, v in meta.items() if k not in ("keywords", "relations")} | {"by": user}
        with ns.lock, _tx(ns.db) as db:
            fid = db.execute(
                "insert into fact(text,keywords,kind,src,importance,observed,valid_from,valid_to,emb,meta) values(?,?,?,?,?,?,?,?,?,?)",
                (text, kw, kind, src, imp, observed, vf, vt, emb.tobytes(), json.dumps(keep, ensure_ascii=False, default=str)),
            ).lastrowid
            db.execute("insert into fact_fts(rowid, body) values(?,?)", (fid, " ".join(fold(text + " " + kw))))
            if stable:  # an edited CRUD row: the old version stays, marked superseded
                db.execute(
                    "update fact set superseded_by=?, valid_to=coalesce(valid_to, ?) where src=? and id<>? and superseded_by is null",
                    (fid, vf or observed, stable, fid),
                )
            if meta.get("supersedes"):
                db.execute(
                    "update fact set superseded_by=?, valid_to=coalesce(valid_to, ?) where id=?",
                    (fid, vf or observed, int(meta["supersedes"])),
                )
            names = [str(n) for n in meta.get("entities") or []]
            if kind in ("person", "doctor") and meta.get("name"):
                self._person(db, kind, meta, speaker, fid)
            names += [
                str(meta[k])
                for k in {"medication": ("name", "prescribed_by"), "dose_event": ("medication",), "condition": ("name",)}.get(kind, ())
                if meta.get(k)
            ]
            for n in names:
                self._entity(db, n, None, (), fid)
            self._link_mentions(db, fid, text)
            rels = list(meta.get("relations") or [])
            if kind == "relation" and meta.get("src") and meta.get("dst"):
                rels.append([meta["src"], meta.get("rel") or "related to", meta["dst"]])
            for a_, rel, b_ in rels:
                ea, eb = self._entity(db, str(a_), None, (), fid), self._entity(db, str(b_), None, (), fid)
                db.execute("insert into edge(src, rel, dst, fact) values(?,?,?,?)", (ea, rel, eb, fid))
                if ns.household:  # 'Ravi son-of Amma': Amma's "son"/"beta" now means Ravi
                    word = re.sub(r"[-_ ]*(of|to|with)$", "", str(rel).lower()).replace("_", " ").strip()
                    pairs = [(b_, word, ea)]
                    if word in ("married", "spouse", "husband", "wife"):  # symmetric: each is the other's spouse
                        pairs = [(b_, "spouse", ea), (a_, "spouse", eb)]
                    for dst_name, w0, ent in pairs:
                        who = self._member_named(tenant, str(dst_name))
                        words = [w0, *RELATION_ALIASES.get(w0, "").split()]
                        if w0 == "spouse":
                            words += ["husband", "wife", *RELATION_ALIASES["husband"].split(), *RELATION_ALIASES["wife"].split()]
                        for w in words if who else ():
                            db.execute("insert or ignore into alias(norm, entity) values(?,?)", (f"{who}|{' '.join(fold(w))}", ent))
            ns.dirty = True
        if kind == "dose_event" and not str(src or "").startswith("extract:"):
            # an explicit dose (reminder confirm) wins over one extracted from the same conversation
            for f in self._doses_near(ns, meta.get("medication"), observed, extracted_only=True):
                with ns.lock, _tx(ns.db) as db:
                    db.execute("update fact set superseded_by=? where id=?", (fid, f))
                    ns.dirty = True
        if kind == "action":
            self._learn(tenant, user, ns)
        if kind == "episode":  # backend's episode lines 'Action: <line> (ok) | ref {...}' become first-class actions
            for i, m in enumerate(ACTION_LINE.finditer(text)):
                try:
                    ref = json.loads(m.group(3)) if m.group(3) else {}
                except ValueError:
                    ref = {}
                if ref:
                    tool = {"youtube": "play_youtube", "maps": "open_maps", "contact": "call_contact", "link": "open_link"}.get(
                        _ref_type(None, ref), str(ref.get("type") or "action")
                    )
                    self.write_sync(
                        tenant,
                        user,
                        "",
                        "action",
                        {
                            "tool": tool,
                            "ref": ref,
                            "line": m.group(1),
                            "result": "ok" if m.group(2) else "",
                            "ts": observed,
                            "src": f"episode:{fid}:action{i}",
                        },
                    )
        return fid

    def _learn(self, tenant: str, user: str, ns: NS, min_count: int = 3) -> None:
        """Preferences from repetition: the same video/channel/cab type/contact 3+ times becomes a preference fact
        with a confidence and the usual part of the day, superseding its previous version as the count grows."""
        rows = ns.db.execute(
            "select meta, observed from fact where kind='action' and superseded_by is null order by id desc limit 500"
        ).fetchall()
        groups: dict[tuple, list] = defaultdict(list)
        for raw, ts in rows:
            m = json.loads(raw or "{}")
            tool, ref, args = m.get("tool") or "", m.get("ref") or {}, m.get("args") or {}
            for what, val in (
                ("item", ref.get("title") or args.get("query") or args.get("name")),
                ("channel", ref.get("channel")),
                ("type", args.get("type")),
            ):
                if val:
                    groups[(tool, what, str(val))].append(ts)
        for (tool, what, val), tss in groups.items():
            n = len(tss)
            if n < min_count:
                continue
            hours = [datetime.fromtimestamp(t).hour for t in tss]
            parts = [next((p for p, (a, b) in PART_HOURS.items() if a <= h < b), "night") for h in hours]
            top = max(set(parts), key=parts.count)
            part = top if parts.count(top) / n >= 0.6 else None
            conf = round(min(0.95, 0.5 + 0.1 * n), 2)
            noun = {"play_youtube": ("watch" if what == "item" else "videos from"), "book_cab": "book", "call_contact": "call"}.get(
                tool, "use"
            )
            obj = f"'{val}'" if what == "item" else (f"{val} cabs" if what == "type" else val)
            text = (
                f"{user} likes to {noun} {obj}"
                + (" on YouTube" if tool == "play_youtube" else "")
                + (f", usually in the {part}" if part else "")
                + f" (seen {n} times; confidence {conf})."
            )
            key = re.sub(r"\W+", "-", f"{tool}-{what}-{val}".lower())[:80]
            old = ns.db.execute("select text from fact where src=? and superseded_by is null", (f"preference:learned-{key}",)).fetchone()
            if old and old[0] == text:
                continue
            self.write_sync(
                tenant,
                user,
                text,
                "preference",
                {
                    "id": f"learned-{key}",
                    "learned": True,
                    "confidence": conf,
                    "part": part,
                    "count": n,
                    "importance": 2.5 + conf,
                    "scope": "personal",
                    "title": text[:-1],
                },
            )

    def list(self, tenant: str, user: str, kind: str | None = None, q: str | None = None, limit: int = 50) -> list[dict]:
        """The son's memory editor: live facts for this person (her file + the household's), newest first, or
        best match first when q is given. id = '<scope>:<fact id>' for forget_id()."""
        out = []
        if q:
            p = self.retrieve_sync(tenant, user, q, 10**6, profile=False, recent=0, route=False, k=limit, log=False)
            for (owner, fid), it in zip(p.ids, p.items):
                if fid is not None and (not kind or it.kind == kind):
                    scope = "household" if owner.startswith("household-") else "personal"
                    out.append(
                        {
                            "id": f"{scope}:{fid}",
                            "kind": it.kind,
                            "text": it.text,
                            "score": it.score,
                            "source": it.source,
                            "scope": scope,
                            "ts": None,
                        }
                    )
            return out[:limit]
        for owner, scope in self._files(tenant, user):
            ns = self.ns(tenant, owner)
            sql = (
                "select id, kind, text, coalesce(valid_from, observed), src from fact where superseded_by is null"
                + (" and kind=?" if kind else "")
                + " order by id desc limit ?"
            )
            for fid, k, text, ts, src in ns.db.execute(sql, (kind, limit) if kind else (limit,)):
                out.append({"id": f"{scope}:{fid}", "kind": k, "text": text, "ts": ts, "source": src or f"fact:{fid}", "scope": scope})
        return sorted(out, key=lambda r: -(r["ts"] or 0))[:limit]

    def forget_id(self, tenant: str, user: str, id: str) -> bool:
        """Hide one fact (from list()); it stays in the file for audit."""
        scope, _, fid = str(id).partition(":")
        owner = dict((sc, o) for o, sc in self._files(tenant, user)).get(scope)
        if not owner or not fid.isdigit():
            raise ValueError(f"bad memory id {id!r}")
        ns = self.ns(tenant, owner)
        with ns.lock, _tx(ns.db) as db:
            n = db.execute("update fact set superseded_by=0, valid_to=coalesce(valid_to, ?) where id=?", (time.time(), int(fid))).rowcount
            ns.dirty = True
        return n > 0

    def graph(self, tenant: str, user: str, max_nodes: int = 150, facts_per_node: int = 30) -> dict:
        """The son's Memory graph (contracts: 'Son's app v3 data'). Read-only, a few ms.
        Nodes are the things her profile DEFINES (people, doctors, medicines, places, conditions, routines from the
        structured facts), labelled with their display name; every alias, script variant, name part or 'EUREPA 650'
        style variant folds into its owner; address fragments and bare alias words never become nodes. Entities the
        extraction found that match nothing are kept only if they're real (2+ live facts, not an alias or address
        word). Dose events attach to their medicine; episodes/actions sit on the nodes they mention or on her."""
        hid, h = self.household_of(tenant, user)
        me = next((m for m in (h or {}).get("members", []) if m["user"] == user), {"user": user})
        norm = lambda x: " ".join(fold(str(x or "")))  # noqa: E731
        my_names = {norm(x) for x in (user, me.get("name"), *(me.get("aliases") or [])) if x}
        center = "me"
        files = []
        for owner, scope in self._files(tenant, user):
            ns = self.ns(tenant, owner)
            with ns.lock:
                files.append(
                    (
                        scope,
                        ns.db.execute(
                            "select id, kind, text, observed, meta from fact where superseded_by is null order by id desc"
                        ).fetchall(),
                        ns.db.execute("select id, name, type from entity").fetchall(),
                        ns.db.execute("select norm, entity from alias").fetchall(),
                        ns.db.execute("select entity, fact from mention").fetchall(),
                        ns.db.execute("select src, rel, dst from edge").fetchall(),
                    )
                )
        kind_of = {
            "person": "person",
            "doctor": "doctor",
            "medication": "medicine",
            "place": "place",
            "condition": "condition",
            "routine": "routine",
        }
        nodes: dict[str, dict] = {center: {"id": center, "label": me.get("name") or user, "kind": "self", "scope": "personal", "facts": []}}
        alias_to: dict[str, str] = {k: center for k in my_names}
        addr_words: set[str] = set()
        rel_of: dict[str, str] = {}
        # 1. defining facts -> canonical nodes; a name always beats someone else's alias ('Priya' the granddaughter
        # is not 'Priya's house', even though the house lists 'priya' as an alias)
        defining = [
            (scope, kind, json.loads(meta or "{}"))
            for scope, rows, *_ in files
            for fid, kind, text, observed, meta in rows
            if kind in kind_of
        ]
        for scope, kind, m in defining:
            if (m.get("name") or m.get("title")) and norm(m.get("name") or m.get("title")) not in my_names:
                alias_to.setdefault(norm(m.get("name") or m.get("title")), f"n:{norm(m.get('name') or m.get('title'))}")
        for scope, kind, m in defining:
            name = m.get("name") or m.get("title")
            if not name or norm(name) in my_names:
                continue
            key = norm(name)
            nid = alias_to[key]
            n = nodes.setdefault(nid, {"id": nid, "label": str(name), "kind": kind_of[kind], "scope": scope, "facts": []})
            if scope == "household":
                n["scope"] = "household"
            parts = [t for t in fold(str(name)) if len(t) > 2 and t not in STOP and t not in TITLES]
            for a in (key, *(norm(x) for x in m.get("aliases") or []), *(parts if kind in ("person", "doctor") else [])):
                if a and a not in RELATION_WORDS:
                    alias_to.setdefault(a, nid)
            if kind == "place" and m.get("address"):
                addr_words |= set(fold(str(m["address"])))
            if kind in ("person", "doctor") and m.get("relation") and m.get("by") in (None, user):
                rel_of.setdefault(nid, str(m["relation"]))
        meds = [nid for nid, n in nodes.items() if n["kind"] == "medicine"]

        def owner_of(names: set[str]) -> str | None:
            for a in names:
                if a in alias_to:
                    return alias_to[a]
            for a in names:  # "eurepa 650" vs "eurepa": a medicine name variant
                for nid in meds:
                    k = nid[2:]
                    if a and (a.startswith(k + " ") or k.startswith(a + " ")):
                        return nid
            return None

        # 2. map every entity to an owner node (or a kept extra node, or nothing)
        edges, fact_nodes, live = [], {}, []
        for scope, rows, ents, aliases, mentions, rels in files:
            names_of = defaultdict(set)
            for a, e in aliases:
                names_of[e].add(a)
            facts = {fid: (kind, text, observed, json.loads(meta or "{}")) for fid, kind, text, observed, meta in rows}
            mentioned = defaultdict(set)
            for e, f in mentions:
                if f in facts:
                    mentioned[e].add(f)
            node_of = {}
            for eid, name, typ in ents:
                key = norm(name)
                nid = owner_of({key} | names_of[eid])
                if (
                    nid is None
                    and len(key) > 3
                    and key not in addr_words
                    and key not in GRAPH_GENERIC
                    and len(mentioned[eid]) >= 2
                    and not set(key.split()) <= (addr_words | GRAPH_GENERIC)
                ):
                    nid = f"n:{key}"
                    k = {"medication": "medicine", "drug": "medicine", "location": "place"}.get(str(typ or ""), "thing")
                    nodes.setdefault(nid, {"id": nid, "label": str(name), "kind": k, "scope": scope, "facts": []})
                    alias_to.setdefault(key, nid)
                    if k == "medicine":
                        meds.append(nid)
                node_of[eid] = nid
            for fid, (kind, text, observed, m) in facts.items():
                fid_s = f"{scope}:{fid}"
                live.append((scope, fid, kind, text, observed))
                fact_nodes[fid_s] = []
            for e, f in mentions:
                nid = node_of.get(e)
                if f in facts and nid and nid not in fact_nodes[f"{scope}:{f}"]:
                    fact_nodes[f"{scope}:{f}"].append(nid)
            for fid, (kind, text, observed, m) in facts.items():  # the defining fact and dose events find their node
                own = None
                if kind in kind_of and (m.get("name") or m.get("title")):
                    own = alias_to.get(norm(m.get("name") or m.get("title")))
                elif kind == "dose_event" and m.get("medication"):
                    own = owner_of({norm(m["medication"]), norm(fold(str(m["medication"]))[:1] and fold(str(m["medication"]))[0])})
                fs = fact_nodes[f"{scope}:{fid}"]
                if own and own not in fs:
                    fs.insert(0, own)
            for a, rel, b in rels:
                na, nb = node_of.get(a), node_of.get(b)
                if na and nb and na != nb:
                    edges.append({"src": na, "dst": nb, "rel": str(rel or "related")})
        # 3. facts on nodes (newest first, capped); a fact naming nothing sits on her node
        text_of = {f"{sc}:{fid}": (kind, text) for sc, fid, kind, text, _ in live}
        for fid_s, nids in fact_nodes.items():
            if not nids:
                nids.append(center)
            kind, text = text_of[fid_s]
            for nid in nids:
                n = nodes[nid]
                if len(n["facts"]) < facts_per_node:
                    n["facts"].append({"id": fid_s, "text": text, "kind": kind})
        keep = sorted((n for n in nodes.values() if n["id"] != center), key=lambda n: -len(n["facts"]))[: max_nodes - 1]
        kept = {center} | {n["id"] for n in keep}
        for n in keep:
            edges.append(
                {
                    "src": center,
                    "dst": n["id"],
                    "rel": rel_of.get(n["id"])
                    or {"medicine": "takes", "doctor": "sees", "place": "goes to", "condition": "has", "routine": "does"}.get(
                        n["kind"], "knows"
                    ),
                }
            )
        seen = set()
        edges = [
            e
            for e in edges
            if e["src"] in kept and e["dst"] in kept and (k := (e["src"], e["dst"], e["rel"])) not in seen and not seen.add(k)
        ]
        fact_nodes = {f: [x for x in nids if x in kept] or [center] for f, nids in fact_nodes.items()}
        by_kind: dict[str, int] = defaultdict(int)
        day0 = _local(time.time()).date()
        growth = {day0 - timedelta(days=i): 0 for i in range(6, -1, -1)}
        for scope, fid, kind, text, observed in live:
            by_kind[kind] += 1
            d = _local(observed).date()
            if d in growth:
                growth[d] += 1
        stats = {
            "facts": len(live),
            "tokens": sum(_tokens(t) for _, _, _, t, _ in live),
            "by_kind": dict(by_kind),
            "household": sum(1 for x in live if x[0] == "household"),
            "personal": sum(1 for x in live if x[0] == "personal"),
            "growth": [{"day": d.isoformat(), "n": n} for d, n in growth.items()],
        }
        return {"nodes": [nodes[center], *keep], "edges": edges, "center": center, "stats": stats, "fact_nodes": fact_nodes}

    # alias names the backend feature-detects
    def list_facts(self, tenant: str, user: str, kind: str | None = None, q: str | None = None, limit: int = 100):
        return self.list(tenant, user, kind, q, limit)

    def forget_fact(self, tenant: str, user: str, fact_id: str) -> bool:
        return self.forget_id(tenant, user, fact_id)

    def _files(self, tenant: str, user: str) -> list[tuple[str, str]]:
        hid = self.household_of(tenant, user)[0]
        return [(user, "personal")] + ([(f"household-{hid}", "household")] if hid else [])

    @staticmethod
    def _doses_near(ns: NS, medication, ts: float, window: float = 3600, extracted_only: bool = False) -> list[int]:
        """Live dose_events for the same medicine (first word, folded) within +-window seconds of ts."""
        key = fold(str(medication or ""))[:1]
        out = []
        for fid, raw, src in ns.db.execute(
            "select id, meta, src from fact where kind='dose_event' and superseded_by is null and observed between ? and ?",
            (ts - window, ts + window),
        ):
            if extracted_only and not str(src or "").startswith("extract:"):
                continue
            if key and fold(str(json.loads(raw or "{}").get("medication") or ""))[:1] == key:
                out.append(fid)
        return out

    def has_dose_near(self, tenant: str, user: str, medication, ts: float, window: float = 3600) -> bool:
        return bool(self._doses_near(self.ns(tenant, user), medication, ts, window))

    def _member_named(self, tenant: str, name: str) -> str | None:
        key = " ".join(fold(name))
        for h in self._households(tenant).values():
            for m in h["members"]:
                if key in {" ".join(fold(x)) for x in (m["user"], m.get("name") or "", *(m.get("aliases") or [])) if x}:
                    return m["user"]
        return None

    @staticmethod
    def _person(db, kind: str, meta: dict, speaker: str, fid: int) -> int:
        """One entity per person across names, scripts and nicknames; a same-named person with a different phone
        is someone else. Relation words ('son', 'beta', 'मेरा बेटा') are stored per speaker in a household file."""
        name = str(meta["name"])
        digits = re.sub(r"\D", "", str(meta.get("phone") or ""))[-10:]
        tel = f"tel:{digits}" if len(digits) >= 6 else None
        eid = None
        if tel:
            row = db.execute("select entity from alias where norm=?", (tel,)).fetchone()
            eid = row[0] if row else None
        if eid is None:
            for (cand,) in db.execute("select entity from alias where norm=?", (" ".join(fold(name)),)).fetchall():
                tels = {r[0] for r in db.execute("select norm from alias where entity=? and norm like 'tel:%'", (cand,))}
                if not tel or not tels or tel in tels:
                    eid = cand
                    break
        if eid is None:
            eid = db.execute("insert into entity(name, type) values(?,?)", (name, kind)).lastrowid
        rel = str(meta.get("relation") or ("doctor" if kind == "doctor" else ""))
        parts = [t for t in fold(name) if len(t) > 2 and t not in STOP and t not in TITLES]
        words = [
            name,
            rel,
            *RELATION_ALIASES.get(rel.lower(), "").split(),
            *(meta.get("aliases") or []),
            *(parts if parts != fold(name) else []),
        ]
        norms = [tel] if tel else []
        for w in words:
            an = " ".join(fold(str(w)))
            if an:
                norms.append(f"{speaker}|{an}" if speaker and set(an.split()) & RELATION_WORDS else an)
        for an in norms:
            db.execute("insert or ignore into alias(norm, entity) values(?,?)", (an, eid))
        db.execute("insert or ignore into mention(entity, fact) values(?,?)", (eid, fid))
        return eid

    def forget(self, tenant: str, user: str, kind: str, meta_id) -> int:
        """A deleted CRUD row: its facts (every version) stop being returned. Rows stay in the file for audit;
        `superseded_by = 0` hides them from every channel. Returns how many facts were hidden."""
        n = 0
        for u in dict.fromkeys((user, self.target(tenant, user, kind))):
            ns = self.ns(tenant, u)
            with ns.lock, _tx(ns.db) as db:
                n += db.execute(
                    "update fact set superseded_by=0, valid_to=coalesce(valid_to, ?) where src=?", (time.time(), f"{kind}:{meta_id}")
                ).rowcount
                ns.dirty = True
        return n

    @staticmethod
    def _link_mentions(db, fid: int, text: str) -> None:
        """Link a fact to every known entity whose name (or a word of it) appears in the text, so an episode like
        'Called Lakshmi' joins Lakshmi's graph at write time, before any LLM runs. Relation words ('beta') stay
        query-side only: in text they mislink ('haan beta')."""
        toks = fold(text)
        spans = list({" ".join(toks[i : i + n]) for n in (1, 2, 3) for i in range(len(toks) - n + 1)} - STOP)
        for i in range(0, len(spans), 900):
            chunk = spans[i : i + 900]
            for norm, eid, name in db.execute(
                f"select a.norm, e.id, e.name from alias a join entity e on e.id = a.entity where a.norm in ({','.join('?' * len(chunk))})",
                chunk,
            ):
                nm = fold(name)
                if norm == " ".join(nm) or (norm in nm and len(norm) > 2 and norm not in TITLES):
                    db.execute("insert or ignore into mention(entity, fact) values(?,?)", (eid, fid))

    @staticmethod
    def _entity(db, name: str, type_: str | None = None, aliases=(), fact: int | None = None) -> int:
        norm = " ".join(fold(name))
        row = db.execute("select entity from alias where norm=? limit 1", (norm,)).fetchone()
        eid = row[0] if row else db.execute("insert into entity(name, type) values(?,?)", (name, type_)).lastrowid
        for a in (name, *aliases):
            an = " ".join(fold(str(a)))
            if an:
                db.execute("insert or ignore into alias(norm, entity) values(?,?)", (an, eid))
        if fact is not None:
            db.execute("insert or ignore into mention(entity, fact) values(?,?)", (eid, fact))
        return eid

    def add_keywords(self, tenant: str, user: str, fid: int, keywords: str) -> None:
        """Append multi-script aliases to a fact: re-embed and re-index it (still one row, same id)."""
        ns = self.ns(tenant, user)
        text, kw = ns.db.execute("select text, keywords from fact where id=?", (fid,)).fetchone()
        kw = (kw + " " + keywords).strip()
        emb = embedder().docs([text + " | " + kw])[0]
        with ns.lock, _tx(ns.db) as db:
            db.execute("update fact set keywords=?, emb=? where id=?", (kw, emb.tobytes(), fid))
            db.execute("delete from fact_fts where rowid=?", (fid,))
            db.execute("insert into fact_fts(rowid, body) values(?,?)", (fid, " ".join(fold(text + " " + kw))))
            ns.dirty = True

    def _enrich(self, tenant: str, user: str, fid: int, where: str | None = None) -> None:
        try:
            from .extract import enrich

            enrich(self, tenant, user, fid, where)
        except Exception as e:  # background: never take the turn down, but leave a trace
            mark(f"{tenant}/{user}", "context_write_error", 0, error=repr(e)[:200])


REF_TYPES = {
    "youtube": _fset("video vidio youtube song gaana bhajan movie chalisa वीडियो गाना भजन"),
    "link": _fset("link url website message लिंक"),
    "contact": _fset("call phone baat कॉल फ़ोन"),
    "maps": _fset("map maps place cab auto ride route rasta jagah जगह रास्ता कैब"),
}
ACTION_LINE = re.compile(r"^Action: (.*?)( \(ok\))?(?: \| ref (\{.*\}))?\s*$", re.M)
# words that are never a node on their own in the Memory graph (generic places/titles, alias fragments)
GRAPH_GENERIC = _fset("""clinic hospital ghar home house ghr ghar temple mandir doctor dr daktar shop market park
 road city bengaluru bangalore india घर डॉ डॉक्टर मंदिर अस्पताल क्लिनिक""")
EMERGENCY_RE = re.compile(
    r"emergenc|faint|unconscious|collapse|chest pain|severity=critical|\bcritical\b|stroke|"
    r"can't breathe|बेहोश|सीने में दर्द|गिर ग|साँस नहीं",
    re.I,
)
EMERGENCY_KINDS = {"episode", "event", "action", "fact", "turn"}
EMERGENCY_TTL = 30 * 60  # seconds an emergency stays in the pack uninvited
FIRST_PERSON_RE = re.compile(r"\b(i|i'm|i've|me|my|we|our|us)\b", re.I)
FIRST_PERSON = _fset("maine mainne humne hamne mujhe mera meri mere hum मैंने हमने मुझे मेरा मेरी मेरे हम")
RECENT_TALK = _fset("talking saying talk talked conversation baat batein बात")
REF_FILLER = (
    STOP
    | ACK
    | R_AGAIN
    | R_THAT
    | R_WALA
    | EPISODIC
    | T_LAST
    | _fset(
        """do it play open show karo kar kare lagao laga chalao kholo dikhao phir se please wapas jo dekha suna tha
    फिर से करो लगाओ दिखाओ खोलो चलाओ जो देखा सुना"""
    )
)
PART_HOURS = {"morning": (4, 12), "afternoon": (12, 16), "evening": (16, 21), "night": (21, 28)}


def _ref_type(tool, ref: dict) -> str:
    if not ref.get("type") and not tool:  # backend's refs carry no type: infer it from the keys
        return (
            "youtube"
            if ref.get("video_id")
            else "contact"
            if ref.get("number") or ref.get("person_id")
            else "maps"
            if ref.get("query") and (ref.get("mode") or ref.get("place"))
            else "link"
            if ref.get("url")
            else ""
        )
    t = str(ref.get("type") or tool or "").lower()
    return next((k for k in REF_TYPES if k in t), "contact" if "call" in t else ("maps" if "cab" in t else t))


def _hour_of(text: str) -> float | None:
    m = re.search(r"\b(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)\b", text.lower()) or re.search(r"\b(\d{1,2}):(\d{2})\b", text)
    if not m:
        return None
    h = int(m.group(1)) % 24 + int(m.group(2) or 0) / 60
    if m.lastindex == 3 and m.group(3) == "pm" and h < 12:
        h += 12
    return h


def _action_text(user: str, meta: dict) -> str:
    """'Played "Shree Hanuman Chalisa" (T-Series) on YouTube [ref youtube id=AETFvQonfV8 url=...]'."""
    tool, args, ref = str(meta.get("tool") or "action"), meta.get("args") or {}, meta.get("ref") or {}
    title = ref.get("title") or args.get("query") or args.get("name") or ref.get("query") or ""
    verb = {
        "play_youtube": "Played",
        "call_contact": "Called",
        "open_link": "Opened the link",
        "open_maps": "Looked up",
        "book_cab": "Booked a cab to",
        "open_photos": "Showed photos of",
        "open_app": "Opened",
    }.get(tool, tool)
    where = {"play_youtube": " on YouTube"}.get(tool, "")
    text = f"{user}: {meta['line']}" if meta.get("line") else f"{user}: {verb} '{title}'{where}".rstrip()
    if ref.get("channel"):
        text += f" ({ref['channel']})"
    if ref.get("from"):
        text += f", sent by {ref['from']}"
    if args.get("type"):
        text += f", {args['type']}"
    refs = " ".join(f"{k}={ref[k]}" for k in ("type", "id", "video_id", "url", "query", "contact_id", "person_id", "number") if ref.get(k))
    res = meta.get("result")
    return text + (f" [ref {refs}]" if refs else "") + (f" -> {res}" if isinstance(res, str) and res else "") + "."


def _record_trace(
    ns: NS, user: str, query: str, budget: int, pack: ContextPack, whys, skipped: int, intent, known_facts: int = 0, known_tokens: int = 0
) -> None:
    """Runs on the trace thread. It writes through the namespace's own connection under its lock: a second
    connection's commit would bump `pragma data_version` and force a full RAM reload on the next read."""
    try:
        items = []
        for k, ((owner, fid), it) in enumerate(zip(pack.ids, pack.items)):
            scope = "personal" if owner == user else ("household" if owner.startswith("household-") else f"member:{owner}")
            items.append(
                {
                    "id": f"{scope}:{fid}" if fid is not None else it.kind,
                    "kind": it.kind,
                    "text": it.text,
                    "score": it.score,
                    "scope": scope,
                    "why": (whys or [])[k] if whys and k < len(whys) else "profile",
                }
            )
        rec = {
            "ts": time.time(),
            "query": query,
            "intent": intent or "general",
            "budget": budget,
            "used_tokens": pack.tokens,
            "latency_ms": round(pack.ms, 3),
            "items": items,
            "skipped": int(skipped or 0),
            "known_facts": known_facts,
            "known_tokens": known_tokens,
        }
        data = json.dumps(rec, ensure_ascii=False)
        with ns.lock:
            if ns.closed:  # evicted from the LRU meanwhile: drop the record rather than touch a closed handle
                return
            cur = ns.db.execute("insert into trace(ts, data) values(?, ?)", (rec["ts"], data))
            if cur.lastrowid % 50 == 0:
                ns.db.execute("delete from trace where id <= ?", (cur.lastrowid - TRACE_KEEP,))
    except Exception as e:  # never break a turn for the X-ray
        mark("trace", "context_trace_error", 0, error=repr(e)[:200])


def _compact(text: str, limit: int = 300) -> str:
    """One conversation in ~75 tokens: her lines and the actions first, Maga's replies only if room is left."""
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    if len(" | ".join(lines)) <= limit:
        return " | ".join(lines)
    keep = [x for x in lines if not x.lower().startswith("maga:")]
    out = " | ".join(x[:120] for x in keep)
    return out if len(out) <= limit else out[: limit - 3].rstrip() + "..."


def _describe(user: str, kind: str, meta: dict) -> str:
    """Sentence for a structured write that came with no text."""
    g = lambda k: meta.get(k) or ""  # noqa: E731
    lst = lambda v: ", ".join(map(str, v)) if isinstance(v, list) else str(v)  # noqa: E731
    if kind in ("person", "doctor") and meta.get("name"):
        rel = g("relation") or ("doctor" if kind == "doctor" else "contact")
        s = f"{meta['name']} is {user}'s {rel}" + (f" ({g('speciality')})" if g("speciality") else "") + "."
        s += f" Phone: {meta['phone']}." if g("phone") else ""
        s += f" Clinic: {meta['clinic']}." if g("clinic") else ""
        return s + (f" {meta['notes']}" if g("notes") else "")
    if kind == "medication" and g("name"):
        s = f"{user} takes {meta['name']} {g('dose')}".rstrip()
        s += f" at {lst(g('times'))}" if g("times") else ""
        s += f" on {lst(g('days'))}" if g("days") else ""
        s += f", {g('food')}" if g("food") else ""
        s += f", for {g('purpose')}" if g("purpose") else ""
        return s + (f"; prescribed by {meta['prescribed_by']}." if g("prescribed_by") else ".")
    if kind == "action" and (g("tool") or g("ref")):
        return _action_text(user, meta)
    if kind == "dose_event" and g("medication"):
        when = _ts(meta.get("ts"))
        at = f" at {datetime.fromtimestamp(when):%I:%M %p on %a %d %b}" if when else ""
        verb = {"taken": "took", "missed": "missed", "skipped": "skipped"}.get(str(g("status") or "taken").lower(), g("status"))
        return f"{user} {verb} {meta['medication']}{at}."
    if kind == "relation" and g("src") and g("dst"):
        rel = re.sub(r"[-_ ]*(of|to|with)$", "", str(g("rel"))).replace("_", " ").replace("-", " ").strip()
        if rel in ("married", "spouse"):
            return f"{meta['src']} and {meta['dst']} are married."
        return f"{meta['src']} is the {rel or 'relative'} of {meta['dst']}."
    if kind == "condition" and g("name"):
        return (
            f"{user} has {meta['name']}" + (f" since {g('since')}" if g("since") else "") + (f"; {g('notes')}" if g("notes") else "") + "."
        )
    skip = {
        "id",
        "src",
        "source",
        "entities",
        "relations",
        "keywords",
        "aliases",
        "ts",
        "valid_from",
        "valid_to",
        "importance",
        "scope",
        "session",
    }
    parts = [f"{k}: {lst(v)}" for k, v in meta.items() if k not in skip and v not in (None, "", [])]
    return f"{kind.capitalize()} - " + "; ".join(parts) if parts else ""
