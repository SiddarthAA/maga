"""Multi-tenant context engine. Design: context/research/context-engines.md section 4.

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
import os
import re
import sqlite3
import threading
import time
import unicodedata
from collections import OrderedDict, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import numpy as np
import scipy.sparse as sp

from core.contracts import ContextItem, ContextPack
from core.latency import mark

from .embed import embedder

DATA = Path(os.environ.get("CONTEXT_DIR", Path(__file__).resolve().parents[1] / "data/context"))
DAY = 86400.0
READ_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="ctx-read")
WRITE_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ctx-write")  # LLM calls, off the read pool
# prefetch gets its own thread: a retrieve running on READ_POOL that waits on an embed queued on READ_POOL could deadlock
PREFETCH_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ctx-prefetch")

SCHEMA = """
pragma journal_mode=wal; pragma synchronous=normal;
create table if not exists fact(id integer primary key, text text not null, keywords text not null default '',
  kind text not null, src text, importance real not null, observed real not null,
  valid_from real, valid_to real, superseded_by integer, emb blob not null);
create index if not exists fact_src on fact(src);
create virtual table if not exists fact_fts using fts5(body, content='', contentless_delete=1,
  tokenize="unicode61 remove_diacritics 2 categories 'L* N* Co Mn Mc'");
create table if not exists entity(id integer primary key, name text not null, type text);
create table if not exists alias(norm text not null, entity integer not null, primary key(norm, entity));
create table if not exists mention(entity integer not null, fact integer not null, primary key(entity, fact));
create table if not exists edge(src integer not null, rel text, dst integer not null, fact integer);
"""

IMPORTANCE = {"medication": 5, "person": 4, "routine": 4, "preference": 3, "fact": 3, "event": 3, "episode": 2}
TAU = {"episode": 30 * DAY, "event": 14 * DAY, "turn": 7 * DAY}  # recency decay; other kinds don't decay
PROFILE_KINDS = {"medication": 0, "person": 1, "routine": 2}
CHANNELS = ("dense", "bm25", "entity", "graph", "time")
DATED = {"episode", "event", "turn"}
TITLES = {"dr", "mr", "mrs", "ms", "aunty", "aunti", "uncle", "ji", "sahab", "sir", "madam"}

# --- text normalization -------------------------------------------------------
_TOK = re.compile(r"[\wऀ-෿‌‍]+")
# ponytail: heuristic romanization folding (dawai/davaai/davai collide); swap for a transliterator if recall suffers
_FOLD = [(re.compile(p), r) for p, r in [("ph", "f"), ("w", "v"), ("aa", "a"), ("ee", "i"), ("oo", "u"),
                                          (r"([b-df-hj-np-tv-z])\1", r"\1")]]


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
WEEKDAYS = {t: i for i, ws in enumerate(["monday somvar", "tuesday mangalvar", "wednesday budhvar", "thursday guruvar",
                                         "friday shukravar", "saturday shanivar", "sunday ravivar itvar"])
            for t in _fset(ws)}
T_YESTERDAY, T_TODAY = _fset("yesterday kal कल ನಿನ್ನೆ"), _fset("today aaj tonight आज ಇವತ್ತು")
T_JUST = _fset("abhi abi just earlier recently अभी थोड़ी")
T_HABIT = _fset("every daily roz roj rozana har usually always हर रोज़ रोज रोजाना")
# part of the day -> (start hour, end hour) on the chosen day; night runs past midnight
PARTS = {t: hours for words, hours in [("morning subah subha savere सुबह सवेरे ಬೆಳಿಗ್ಗೆ", (4, 12)),
                                       ("afternoon dopahar dupahar दोपहर ಮಧ್ಯಾಹ್ನ", (12, 16)),
                                       ("evening shaam sham शाम ಸಂಜೆ", (16, 21)),
                                       ("night tonight raat rat रात ರಾತ್ರಿ", (19, 28))] for t in _fset(words)}
# conversational/episodic cues: the query is about what happened, so the recent-episodes block rides along
EPISODIC = _fset("""did happened said saying told talked talk talking doing conversation discuss earlier before remember
 was were maine humne hamne kiya hua bola boli kaha kahi baat pehle abhi suna dekha tha thi मैंने हमने किया कहा
 बोला बोली बात पहले अभी हुआ सुना देखा था थी""")
T_LAST, T_TIME, T_WEEK = _fset("last pichli pichle पिछली पिछले"), _fset("time baar बार"), _fset("week hafte hafta हफ्ते सप्ताह")
MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
MONTH_WORDS = _fset("january february march april june july august september october november december")
# relation word -> extra aliases, so "call my son" / "beta ko phone" link to the person
RELATION_ALIASES = {
    "son": "beta बेटा", "daughter": "beti बेटी", "daughter-in-law": "bahu बहू", "son-in-law": "damad दामाद",
    "granddaughter": "poti potI naatin पोती नातिन", "grandson": "pota naati पोता नाती", "husband": "pati पति",
    "wife": "patni पत्नी", "brother": "bhai भाई", "sister": "behen बहन", "mother": "maa mummy माँ",
    "father": "papa pitaji पिताजी", "doctor": "daktar डॉक्टर", "neighbour": "padosi neighbor पड़ोसी",
    "neighbor": "padosi neighbour पड़ोसी", "friend": "dost saheli दोस्त सहेली", "maid": "bai kaamvali कामवाली",
    "milkman": "doodhwala दूधवाला", "priest": "pujari पुजारी",
}


def _ts(v) -> float | None:
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()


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
    d = datetime.fromtimestamp(now)
    day0 = d.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    tz = d.astimezone().tzinfo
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
    if day is None:
        for m in re.finditer(r"(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?([a-z]{3})|([a-z]{3})[a-z]*\s+(\d{1,2})", raw.lower()):
            dd, mon = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
            if mon in MONTHS and 1 <= int(dd) <= 31:
                day = datetime(d.year, MONTHS[mon], int(dd), tzinfo=tz).timestamp()
                break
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
        self.lock = threading.RLock()
        self.dirty, self.data_version, self.memo = True, None, OrderedDict()

    def fresh(self):
        """Reload the RAM view if we or another process wrote since the last load."""
        dv = self.db.execute("pragma data_version").fetchone()[0]
        if not self.dirty and dv == self.data_version:
            return
        with self.lock:
            self.dirty, self.data_version = False, dv
            self.memo.clear()
            rows = self.db.execute("select id,text,kind,src,importance,observed,valid_from,valid_to,superseded_by,emb"
                                   " from fact where superseded_by is not 0 order by id").fetchall()  # 0 = forgotten
            self.ids = [r[0] for r in rows]
            self.row = {fid: i for i, fid in enumerate(self.ids)}
            self.text = [r[1] for r in rows]
            self.kind = [r[2] for r in rows]
            self.src = [r[3] for r in rows]
            self.imp = np.array([r[4] for r in rows], np.float32)
            self.when = np.array([r[6] if r[6] is not None else r[5] for r in rows], np.float64)
            self.until = np.array([r[7] if r[7] is not None else np.inf for r in rows], np.float64)
            self.old = np.array([r[8] is not None for r in rows], bool)
            self.episodes = sorted((f for f in range(len(rows)) if self.kind[f] == "episode" and not self.old[f]),
                                   key=lambda f: -self.when[f])
            self.profile_rows = sorted((f for f in range(len(rows)) if self.kind[f] in PROFILE_KINDS and not self.old[f]),
                                       key=lambda f: (-self.imp[f], PROFILE_KINDS[self.kind[f]], f))
            self.E = (np.vstack([np.frombuffer(r[9], np.float32) for r in rows]) if rows
                      else np.zeros((0, embedder().dim), np.float32))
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
        rows = self.db.execute("select rowid from fact_fts where fact_fts match ? order by rank limit ?",
                               (" OR ".join(f'"{t}"' for t in toks), k)).fetchall()
        return [self.row[r[0]] for r in rows if r[0] in self.row]

    def link(self, toks: list[str]) -> list[int]:
        """Entity rows whose alias matches a 1-3 token span of the query."""
        hits: dict[int, int] = {}
        for n in (3, 2, 1):
            for i in range(len(toks) - n + 1):
                span = toks[i:i + n]
                if n == 1 and span[0] in STOP:
                    continue
                for e in self.alias.get(" ".join(span), ()):
                    hits[e] = max(hits.get(e, 0), n)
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
        f = x[self.ne:].copy()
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

    def ns(self, tenant: str, user: str) -> NS:
        key = (_safe(tenant), _safe(user))
        with self.lock:
            ns = self.cache.get(key)
            if ns is None:
                ns = self.cache[key] = NS(self.root / tenant / f"{user}.db")
                if len(self.cache) > self.cache_size:
                    # ponytail: evicted handle closes even if a reader holds it; refcount if the LRU ever churns
                    self.cache.popitem(last=False)[1].db.close()
            self.cache.move_to_end(key)
        return ns

    # --- contract (async) ---
    async def retrieve(self, tenant: str, user: str, query: str, budget_tokens: int = 800) -> ContextPack:
        return await asyncio.to_thread(self.retrieve_sync, tenant, user, query, budget_tokens)

    async def write(self, tenant: str, user: str, text: str, kind: str = "episode", meta: dict | None = None) -> None:
        fid = await asyncio.to_thread(self.write_sync, tenant, user, text, kind, meta)
        if self.extract:
            WRITE_POOL.submit(self._enrich, tenant, user, fid)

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

    # --- read path ---
    def retrieve_sync(self, tenant: str, user: str, query: str, budget_tokens: int = 800, *, now: float | None = None,
                      channels: tuple[str, ...] = CHANNELS, weights: dict | None = None, profile: bool = True,
                      cut: float = 0.4, k: int | None = None, profile_tokens: int = 150, rrf_k: int = 10, priors: bool = True,
                      recent: int = 2, recent_tokens: int = 160, log: bool = True,
                      session: str | None = None) -> ContextPack:
        t0 = time.perf_counter()
        ns = self.ns(tenant, user)
        now = time.time() if now is None else now
        toks = fold(query)
        key = (tuple(toks), budget_tokens, channels, str(weights), profile, cut, k, rrf_k, priors, recent, int(now // 60))
        # ponytail: one lock per namespace serializes its reads (~ms each) so a reload never swaps arrays mid-query;
        # a read-write lock if one user ever needs parallel reads
        with ns.lock:
            ns.fresh()
            pack = ns.memo.get(key)
            trace: dict = {"memo": pack is not None}
            if pack is None and ns.ids:
                pack = self._retrieve(ns, query, toks, budget_tokens, now, channels, weights or {}, profile, cut, k,
                                      profile_tokens, rrf_k, priors, recent, recent_tokens, trace)
                ns.memo[key] = pack
                if len(ns.memo) > 16:
                    ns.memo.popitem(last=False)
        ids = pack.ids if pack else []
        pack = ContextPack(items=list(pack.items), tokens=pack.tokens) if pack else ContextPack()
        pack.ids = ids  # fact ids, parallel to items
        pack.ms = (time.perf_counter() - t0) * 1000
        pack.trace = trace
        if log and self.log:
            mark(session or f"{tenant}/{user}", "context", pack.ms, provider="local", items=len(pack.items),
                 tokens=pack.tokens, memo=trace["memo"])
        return pack

    def _retrieve(self, ns: NS, query, toks, budget, now, channels, weights, profile, cut, k, profile_tokens, rrf_k, priors,
                  recent, recent_tokens, trace):
        t = time.perf_counter
        a = t()
        if not [x for x in toks if x not in ACK]:  # "thank you", "haan theek hai": no lookup, profile only
            trace["route"] = "none"
            channels = ()
        need_vec = bool({"dense", "graph", "entity"} & set(channels))  # entity facts are ordered by similarity
        fut = READ_POOL.submit(embedder().query, query) if need_vec else None
        ranked: dict[str, list[int]] = {}
        if "bm25" in channels:
            ranked["bm25"] = ns.bm25(toks)
        ents = ns.link(toks) if ("entity" in channels or "graph" in channels) else []
        episodic = bool(set(toks) & EPISODIC)
        rng = time_range(toks, now, query, episodic) if "time" in channels else None
        if rng:
            ranked["time"] = ns.in_window(rng, now)
        elif episodic and "time" in channels:  # "did I take my medicine?": no time word, so lean on the last day
            ranked["time"] = ns.in_window((now - DAY, now), now)
        b = t()
        if fut is not None:
            q = fut.result()
            c = t()
            sim = ns.E @ q
            if "dense" in channels:
                ranked["dense"] = ns.top(sim)
            if "entity" in channels and ents:
                ranked["entity"] = ns.entity_facts(ents, sim)
            if "graph" in channels:
                ranked["graph"] = ns.ppr(ents, ns.top(sim, 5))
            trace["embed_ms"] = (c - a) * 1000
        trace["search_ms"] = (t() - a) * 1000
        trace["entities"] = [ns.ent_name[e] for e in ents]
        trace["time"] = rng is not None
        trace["episodic"] = episodic
        # weighted RRF x priors
        score: dict[int, float] = defaultdict(float)
        for ch, rows in ranked.items():
            w = weights.get(ch, 1.0)
            for r, f in enumerate(rows):
                score[f] += w / (rrf_k + r + 1)
        temporal = rng is not None
        for f in score if priors else ():
            kind = ns.kind[f]
            if kind in TAU:
                score[f] *= 0.5 + 0.5 * np.exp(-max(0.0, now - ns.when[f]) / TAU[kind])
            score[f] *= 1 + 0.1 * ns.imp[f]
            if (ns.old[f] or ns.until[f] <= now) and not temporal:
                score[f] *= 0.3
        trace["fuse_ms"] = (t() - b) * 1000
        # pack: profile block, then facts by score with an adaptive cut
        items, used, taken, ids = [], 0, set(), []
        if profile:
            cap = min(profile_tokens, budget // 4)
            for f in ns.profile_rows:
                if ns.until[f] <= now:
                    continue
                n = _tokens(ns.text[f])
                if used + n > cap:
                    break
                items.append(self._item(ns, f, 1.0))
                ids.append(ns.ids[f])
                used += n
                taken.add(f)
        if recent and (episodic or rng) and channels:  # the last conversations, compact, for "what did we do"
            cap, got = min(recent_tokens, budget // 4), 0
            for f in ns.episodes:
                if got >= recent:
                    break
                if ns.when[f] > now:
                    continue
                it = self._item(ns, f, 1.0, compact=True)
                n = _tokens(it.text)
                if used + n > budget or n > cap:
                    break
                items.append(it)
                ids.append(ns.ids[f])
                used += n
                got += 1
                taken.add(f)
            trace["recent"] = got
        order = sorted(score, key=lambda f: -score[f])
        top = score[order[0]] if order else 0
        nret = 0
        for f in order:
            if f in taken:
                continue
            if k is not None and nret >= k:
                break
            if k is None and score[f] < cut * top:
                break
            it = self._item(ns, f, score[f])
            n = _tokens(it.text)
            if used + n > budget:
                if k is None:
                    break
                continue
            items.append(it)
            ids.append(ns.ids[f])
            used += n
            nret += 1
            taken.add(f)
        trace["ms_pack"] = (t() - b) * 1000
        pack = ContextPack(items=items, tokens=used)
        pack.ids = ids
        return pack

    @staticmethod
    def _item(ns: NS, f: int, score: float, compact: bool = False) -> ContextItem:
        text = _compact(ns.text[f]) if compact else ns.text[f]
        if ns.kind[f] in DATED:
            text = f"[{datetime.fromtimestamp(ns.when[f]):%a %d %b %H:%M}] {text}"
        if ns.old[f] or ns.until[f] < np.inf:
            text += f" (valid until {datetime.fromtimestamp(ns.until[f]):%d %b %Y})" if ns.until[f] < np.inf else " (outdated)"
        return ContextItem(text=text, kind="recent " + ns.kind[f] if compact else ns.kind[f],
                           source=ns.src[f] or f"fact:{ns.ids[f]}", score=round(float(score), 4))

    # --- write path ---
    def write_sync(self, tenant: str, user: str, text: str, kind: str = "episode", meta: dict | None = None) -> int:
        """Insert one fact (searchable at once). meta: id (stable source id; a new write with the same
        kind+id supersedes the old fact), entities [names], relations [[src, rel, dst]], keywords (str or
        list, multi-script aliases), aliases (for a person), name/relation/phone (person), ts,
        valid_from, valid_to, importance, supersedes (fact id), src."""
        meta = dict(meta or {})
        text = (text or "").strip() or _describe(user, kind, meta)
        if not text:
            raise ValueError("empty write")
        kw = meta.get("keywords") or ""
        kw = " ".join(kw) if isinstance(kw, list) else str(kw)
        stable = f"{kind}:{meta['id']}" if meta.get("id") not in (None, "") else None
        if meta.get("deleted"):
            return self.forget(tenant, user, kind, meta["id"])
        if kind == "routine" and meta.get("kind") == "medicine":  # backend routines carry their own sub-kind
            kind = "medication"
        src = stable or meta.get("src") or meta.get("source")
        observed = _ts(meta.get("ts")) or time.time()
        vf, vt = _ts(meta.get("valid_from")), _ts(meta.get("valid_to"))
        imp = float(meta.get("importance") or IMPORTANCE.get(kind, 3))
        emb = embedder().docs([text + (" | " + kw if kw else "")])[0]
        ns = self.ns(tenant, user)
        with ns.lock, _tx(ns.db) as db:
            fid = db.execute("insert into fact(text,keywords,kind,src,importance,observed,valid_from,valid_to,emb)"
                             " values(?,?,?,?,?,?,?,?,?)",
                             (text, kw, kind, src, imp, observed, vf, vt, emb.tobytes())).lastrowid
            db.execute("insert into fact_fts(rowid, body) values(?,?)", (fid, " ".join(fold(text + " " + kw))))
            if stable:  # an edited CRUD row: the old version stays, marked superseded
                db.execute("update fact set superseded_by=?, valid_to=coalesce(valid_to, ?)"
                           " where src=? and id<>? and superseded_by is null", (fid, vf or observed, stable, fid))
            if meta.get("supersedes"):
                db.execute("update fact set superseded_by=?, valid_to=coalesce(valid_to, ?) where id=?",
                           (fid, vf or observed, int(meta["supersedes"])))
            names = [str(n) for n in meta.get("entities") or []]
            if kind == "person" and meta.get("name"):
                rel = str(meta.get("relation") or "")
                extra = [rel, *(RELATION_ALIASES.get(rel.lower(), "").split()), *(meta.get("aliases") or [])]
                name = str(meta["name"])
                parts = [t for t in fold(name) if len(t) > 2 and t not in STOP and t not in TITLES]
                self._entity(db, name, "person", extra + (parts if len(parts) > 1 or parts != fold(name) else []), fid)
            for n in names:
                self._entity(db, n, None, (), fid)
            self._link_mentions(db, fid, text)
            for s, rel, d in meta.get("relations") or []:
                db.execute("insert into edge(src, rel, dst, fact) values(?,?,?,?)",
                           (self._entity(db, s), rel, self._entity(db, d), fid))
            ns.dirty = True
        return fid

    def forget(self, tenant: str, user: str, kind: str, meta_id) -> int:
        """A deleted CRUD row: its facts (every version) stop being returned. Rows stay in the file for audit;
        `superseded_by = 0` hides them from every channel. Returns how many facts were hidden."""
        ns = self.ns(tenant, user)
        with ns.lock, _tx(ns.db) as db:
            n = db.execute("update fact set superseded_by=0, valid_to=coalesce(valid_to, ?) where src=?",
                           (time.time(), f"{kind}:{meta_id}")).rowcount
            ns.dirty = True
        return n

    @staticmethod
    def _link_mentions(db, fid: int, text: str) -> None:
        """Link a fact to every known entity whose name (or a word of it) appears in the text, so an episode like
        'Called Lakshmi' joins Lakshmi's graph at write time, before any LLM runs. Relation words ('beta') stay
        query-side only: in text they mislink ('haan beta')."""
        toks = fold(text)
        spans = list({" ".join(toks[i:i + n]) for n in (1, 2, 3) for i in range(len(toks) - n + 1)} - STOP)
        for i in range(0, len(spans), 900):
            chunk = spans[i:i + 900]
            for norm, eid, name in db.execute("select a.norm, e.id, e.name from alias a join entity e on e.id = a.entity"
                                              f" where a.norm in ({','.join('?' * len(chunk))})", chunk):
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

    def _enrich(self, tenant: str, user: str, fid: int) -> None:
        try:
            from .extract import enrich
            enrich(self, tenant, user, fid)
        except Exception as e:  # background: never take the turn down, but leave a trace
            mark(f"{tenant}/{user}", "context_write_error", 0, error=repr(e)[:200])


def _compact(text: str, limit: int = 300) -> str:
    """One conversation in ~75 tokens: her lines and the actions first, Maga's replies only if room is left."""
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    if len(" | ".join(lines)) <= limit:
        return " | ".join(lines)
    keep = [x for x in lines if not x.lower().startswith("maga:")]
    out = " | ".join(x[:120] for x in keep)
    return out if len(out) <= limit else out[:limit - 3].rstrip() + "..."


def _describe(user: str, kind: str, meta: dict) -> str:
    """Sentence for a structured CRUD write that came with no text."""
    if kind == "person" and meta.get("name"):
        s = f"{meta['name']} is {user}'s {meta.get('relation') or 'contact'}."
        if meta.get("phone"):
            s += f" Phone: {meta['phone']}."
        return s + (f" {meta['notes']}" if meta.get("notes") else "")
    skip = {"id", "src", "entities", "relations", "keywords", "aliases", "ts", "valid_from", "valid_to", "importance"}
    parts = [f"{k}: {', '.join(map(str, v)) if isinstance(v, list) else v}" for k, v in meta.items()
             if k not in skip and v not in (None, "", [])]
    return f"{kind.capitalize()} - " + "; ".join(parts) if parts else ""
