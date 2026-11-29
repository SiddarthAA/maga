"""Expert runtime: card -> retrieve (expert KB + her own data) -> persona + guardrails -> strong model.

    async for ev in experts.stream("health", "Can I take Dolo-650 with my BP tablet?", tenant="maga", user="amma"):
        ev is a str (answer text delta, may contain [n] refs) or, last, the result dict
    res = await experts.ask(...)  # {answer, spoken, citations: [{n, title, url}], risk: safe|caution|emergency, ms}

risk=emergency: a red-flag symptom (card rule or the model's own tag); Maga turns it into alert_family.
risk=caution: the expert declined and escalated (dose change, diagnosis, not in its sources).
"""

from __future__ import annotations

import asyncio
import contextvars
import csv
import itertools
import json
import re
import time
from functools import cache
from pathlib import Path

import yaml

from core import agenteye

REPO = Path(__file__).resolve().parents[2]
CARDS = Path(__file__).resolve().parent / "cards"
USER_CARDS = Path(__file__).resolve().parents[1] / "data/experts/cards"  # made from the web app (gitignored)
KB_USER = "kb"
DEMO_TENANT = "maga"  # the cards' user_files are this tenant's demo data; never shown to another tenant
RISKS = ("safe", "caution", "emergency")
# False while an eval runs: its reads of her profile stay out of her Context X-ray (engine retrieve log=False)
TRACE = contextvars.ContextVar("experts_trace", default=True)
_REF = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")
_TAG = re.compile(r"\s*\[(?!\d+(?:\s*,\s*\d+)*\])[^\[\]\n]{1,30}\]")  # any non-numeric [marker] ('[list]', '[Rx]')
_ANY = re.compile(r"\s*\[[^\[\]\n]{1,30}\]")


def clean(text: str) -> str:
    """Only [n] citations survive in the answer."""
    return _TAG.sub("", text)


def spoken(text: str) -> str:
    """No bracket refs at all (for TTS)."""
    return _ANY.sub("", text).strip()


@cache
def load_card(ref: str) -> dict:
    """A card by name ('health') or path ('cards/health.yaml', relative to cwd or to this package)."""
    p = Path(ref)
    for cand in (p, Path(__file__).parent / p, CARDS / f"{ref}.yaml", USER_CARDS / f"{ref}.yaml"):
        if cand.suffix in (".yaml", ".yml") and cand.exists():
            card = yaml.safe_load(cand.read_text())
            card["_path"] = str(cand.resolve())
            if cand.resolve().parent == USER_CARDS.resolve():
                card["user_made"] = True
            return card
    raise KeyError(f"no expert card {ref!r} in {CARDS} or {USER_CARDS}")


def out_dir(card: dict) -> Path:
    """Where a card's corpus, eval and results go: bench/experts/<name> (committed) or, for user-made cards,
    server/data/experts/<name> (gitignored)."""
    return (USER_CARDS.parent if card.get("user_made") else REPO / "bench/experts") / card["name"]


def list_experts() -> list[dict]:
    """The gallery: every card. built = its knowledge base exists (RAG cards) or it needs none (runtime cards)."""
    from context import engine as ce

    from .actions import RUNTIMES

    out, builtin = [], {p.stem for p in CARDS.glob("*.yaml")}
    paths = sorted(CARDS.glob("*.yaml")) + sorted(p for p in USER_CARDS.glob("*.yaml") if p.stem not in builtin)
    for c in (load_card(str(p)) for p in paths):
        src = {k: v for k, v in (c.get("sources") or {}).items() if v}
        rt = c.get("runtime")
        out.append(
            {
                "name": c["name"],
                "title": c.get("title", c["name"]),
                "goal": (c.get("goal") or "").strip(),
                "kind": c.get("kind", "knowledge"),
                "built": rt in RUNTIMES if rt else (ce.DATA / f"expert-{c['name']}" / f"{KB_USER}.db").exists(),
                "sources": src,
                "tools": [t if isinstance(t, str) else next(iter(t)) for t in c.get("tools") or []],
                "user_made": bool(c.get("user_made")),
                "users": c.get("users") or [],
                "made_by": "family" if c.get("user_made") else "maga",
                **_made(c),
            }
        )
    return out


def _made(c: dict) -> dict:
    """may_do / never / the stored eval, so the gallery can redraw a made expert's bars later."""
    rules = (c.get("guardrails") or {}).get("rules") or []
    may = c.get("may_do") or [r.removeprefix("You may: ").rstrip(".") for r in rules if str(r).startswith("You may: ")]
    never = c.get("never") or (c.get("eval") or {}).get("never") or []
    out = {"may_do": may, "never": never} if c.get("user_made") else {}
    d = out_dir(c)
    try:
        if (d / "eval.json").exists():
            out["eval"] = json.loads((d / "eval.json").read_text())
        elif (d / "results.jsonl").exists():  # made before eval.json existed, or a built-in card's LLM eval
            rows = [json.loads(x) for x in (d / "results.jsonl").read_text().splitlines()]
            if rows and "base" in rows[0]:
                from . import evaluate, quick_eval

                out["eval"] = quick_eval.summarize(rows) if "group" in rows[0] else evaluate.summary(rows)
    except (ValueError, KeyError, OSError):
        pass
    return out


async def household(tenant: str, user: str, query: str, budget: int = 400):
    """Her household context (profile, places...). Not traced in her X-ray while an eval runs."""
    from context import make_engine

    eng = await asyncio.to_thread(make_engine)
    return await asyncio.to_thread(eng.retrieve_sync, tenant, user, query, budget, log=TRACE.get())


def expand(card: dict, question: str) -> str:
    """Brand / Hindi names in the question add the generic name to the retrieval query."""
    q = question.lower()

    def hit(n: str) -> bool:  # Latin aliases match whole words ('ors' not in 'doctors'); Devanagari by substring
        n = str(n).lower()
        return bool(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", q)) if n.isascii() else n in q

    extra = [k for k, names in (card.get("aliases") or {}).items() if any(hit(n) for n in names)]
    return question + (" " + " ".join(extra) if extra else "")


def red_flags(card: dict, question: str) -> list[str]:
    q = question.lower()
    return [f for f in (card.get("guardrails") or {}).get("red_flags") or [] if str(f).lower() in q]


def _row(r) -> str:
    return "; ".join(f"{k}: {v}" for k, v in r.items() if v not in (None, "")) if isinstance(r, dict) else str(r)


@cache
def user_rows(name: str, user: str) -> tuple[str, ...]:
    """Her rows from the card's user_files: JSON {user: [rows]} or CSV (filtered by a `user` column if any)."""
    rows = []
    for f in (load_card(name).get("sources") or {}).get("user_files") or []:
        p = REPO / f
        if p.suffix == ".json":
            rows += [_row(r) for r in json.loads(p.read_text()).get(user, [])]
        elif p.suffix == ".csv":
            with p.open() as fh:
                rows += [_row(r) for r in csv.DictReader(fh) if r.get("user", user) == user]
    return tuple(rows)


async def _kb(card: dict, *queries: str, k: int = 6):
    """Expert KB, plain hybrid ranking (no household intent routing). Several queries (the question alone, and the
    question steered by her own data) run in parallel and interleave, deduped, up to k items."""
    from context import make_engine
    from core.contracts import ContextPack

    eng = await asyncio.to_thread(make_engine)
    packs = await asyncio.gather(
        *(
            asyncio.to_thread(
                eng.retrieve_sync,
                f"expert-{card['name']}",
                KB_USER,
                q,
                1500,
                channels=("dense", "bm25"),
                k=k,
                profile=False,
                route=False,
                log=False,
            )
            for q in queries
        )
    )
    items, seen = [], set()
    for row in itertools.zip_longest(*(p.items for p in packs)):
        for it in row:
            if it is not None and it.source not in seen and len(items) < k:
                seen.add(it.source)
                items.append(it)
    return ContextPack(items=items, tokens=sum(len(i.text) // 4 for i in items))


async def _mine(card: dict, question: str, tenant: str | None, user: str | None) -> list[str]:
    """Her own data: the household context (backend's medicine routines) first, else the card's user_files."""
    if not user:
        return []
    if tenant:
        kinds = set(card.get("household_kinds") or [])
        pack = await household(tenant, user, question, 400)
        rows = [i.text for i in pack.items if i.kind in kinds]
        if rows:
            return rows
    return list(user_rows(card["name"], user)) if demo_ok(card, tenant) else []


_TRANS: dict[str, str] = {}
TRANSLIT = (
    "Transliterate each name into Devanagari script, the way a Hindi speaker would write it. Reply with only a "
    "JSON list of strings, same order, each written ONLY in Devanagari letters (digits may stay). Example: "
    '["Phoenix Mall", "Metformin"] -> ["फ़ीनिक्स मॉल", "मेटफॉर्मिन"]'
)


async def to_devanagari(names: list[str], card: dict | None = None) -> dict[str, str]:
    """Names as a Hindi speaker says them, in Devanagari, for Hindi lines (docs/decisions.md #33): the card's Devanagari
    alias first (metformin -> मेटफॉर्मिन), else one fast-model call (cached; 2.5 s cap, falls back to the name)."""
    out, todo = {}, []
    aliases = (card or {}).get("aliases") or {}
    for n in dict.fromkeys(names):
        if not n or not re.search(r"[A-Za-z]", n):  # already Devanagari (or digits)
            out[n] = n
            continue
        first, _, rest = n.partition(" ")
        hit = next((a for a in aliases.get(first.lower(), []) if re.search(r"[\u0900-\u097F]", str(a))), None)
        if hit:
            out[n] = f"{hit} {rest}".strip()
        elif n in _TRANS:
            out[n] = _TRANS[n]
        else:
            todo.append(n)
    if todo:
        import os

        from brain import llm

        fast = llm.models()[0]
        model = os.environ.get("EXPERTS_TRANSLIT_MODEL") or ("gpt-5.4-nano" if fast.startswith("gpt") else fast)

        async def call():  # plain text: a forced tool call echoes the Latin names back unchanged
            out = ""
            async for ev in llm.stream(
                model, TRANSLIT, [{"role": "user", "content": [{"text": json.dumps(todo, ensure_ascii=False)}]}], max_tokens=200
            ):
                out += ev if isinstance(ev, str) else ""
            return json.loads(out[out.index("[") : out.rindex("]") + 1])

        try:  # measured: nano ~0.6 s, mini ~1.5 s
            got = await asyncio.wait_for(call(), 2.5)
        except Exception:
            got = []
        for n, d in zip(todo, got if len(got) == len(todo) else []):
            _TRANS[n] = d
        out |= {n: _TRANS.get(n, n) for n in todo}
    return out


HI_NUM = "एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह".split()


def hindi_time(mins: int) -> str:
    """Spoken Hindi time: 'सुबह आठ बजे', 'रात साढ़े नौ बजे', 'दोपहर डेढ़ बजे'."""
    h, m = divmod(mins % 1440, 60)
    part = "सुबह" if 4 <= h < 12 else "दोपहर" if 12 <= h < 16 else "शाम" if 16 <= h < 19 else "रात"
    n = lambda x: HI_NUM[(x - 1) % 12]  # noqa: E731
    h12 = h % 12 or 12
    if m == 0:
        t = f"{n(h12)} बजे"
    elif m == 30:
        t = "डेढ़ बजे" if h12 == 1 else "ढाई बजे" if h12 == 2 else f"साढ़े {n(h12)} बजे"
    elif m == 15:
        t = f"सवा {n(h12)} बजे"
    elif m == 45:
        t = f"पौने {n(h12 % 12 + 1)} बजे"
    else:
        t = f"{n(h12)} बजकर {m} मिनट"
    return f"{part} {t}"


def demo_ok(card: dict, tenant: str | None) -> bool:
    """A card's user_files belong to one tenant (card user_files_tenant, default maga); None = CLI / eval runs."""
    return tenant is None or tenant == card.get("user_files_tenant", DEMO_TENANT)


async def profile_meta(tenant: str, user: str, kind: str) -> list[dict]:
    """The structured meta of her live profile facts of one kind (her file + her household's), newest first."""
    from context import make_engine

    eng = await asyncio.to_thread(make_engine)

    def read():
        rows = eng.list(tenant, user, kind=kind, limit=100)
        if rows and "meta" in rows[0]:
            return [r["meta"] for r in rows if r.get("meta")]
        # ponytail: engine.list() returns no meta yet, so read the fact rows' meta column
        out = []
        files = eng._files(tenant, user) if hasattr(eng, "_files") else [(user, "personal")]
        for owner, _ in files:
            for (raw,) in eng.ns(tenant, owner).db.execute(
                "select meta from fact where kind=? and superseded_by is null and meta is not null order by id desc", (kind,)
            ):
                if m := json.loads(raw or "{}"):
                    out.append(m)
        return out

    return await asyncio.to_thread(read)


VOICE = {  # docs/decisions.md #54: per parent, Maga speaks as her son or her daughter; Hindi self-gender follows
    "son": "You are Maga and speak as her son: in Hindi always use masculine forms for yourself (मैं बता सकता हूँ, "
    "देख रहा हूँ, बताता हूँ, पूछूँगा); never सकती / रही / पूछूँगी for yourself.",
    "daughter": "You are Maga and speak as her daughter: in Hindi always use feminine forms for yourself (मैं बता "
    "सकती हूँ, कर रही हूँ, बताती हूँ, पूछूँगी); never सकता / रहा / पूछूँगा for yourself.",
}
# How EVERY expert talks to her (shared, so cards made from the web form inherit it); overrides the card persona
SPEAK = (
    "HOW TO SPEAK (these override anything above): you are Maga speaking in the FIRST PERSON straight to her "
    "('मैं' / 'I', 'आप' / 'you'); never call yourself Maga or मगा. Plain words a 72-year-old understands: 'दर्द की "
    "गोली' / 'pain tablet', 'BP की दवाई', 'शुगर की दवाई', 'सूजन', never jargon (NSAID, एनएसएआईडी, antihypertensive, "
    "analgesic, hepatic, renal, contraindicated, osteoarthritis-type terms without a plain word). At most 3 short "
    "sentences in ONE paragraph, plus one 'please ask Dr. Sharma' line when it's needed."
)
# jargon the model still lets through -> plain words (Hindi lines first, then English)
PLAIN = [
    (r"एनएसएआईडी(ज़|स)?|एन\.?एस\.?ए\.?आई\.?डी\.?", "दर्द की गोली"),
    (r"NSAIDs?\b(?=[^\u0900-\u097F]*[\u0900-\u097F])", "दर्द की गोली"),
    (r"एंटी-?हाइपरटेंसिव", "BP की दवाई"),
    (r"एनाल्जेसिक", "दर्द की दवा"),
    (r"हाइपरटेंशन", "हाई BP"),
    (r"\bNSAIDs\b", "pain tablets like ibuprofen"),
    (r"\bNSAID\b", "pain tablet like ibuprofen"),
    (r"\bantihypertensives?\b", "BP tablet"),
    (r"\banalgesics?\b", "pain tablet"),
    (r"\bcontraindicated\b", "not safe"),
]
_DOC = re.compile(r"\bDr\b|डॉ|doctor", re.I)


def plain_voice(text: str, max_sentences: int = 3) -> str:
    """Cheap post-check for every expert's answer to her: jargon -> plain words; one paragraph; at most 3 sentences
    plus a final 'ask the doctor' line."""
    for pat, plain in PLAIN:
        text = re.sub(pat, plain, text)
    text = re.sub(r"\s*\n+\s*", " ", text).strip()
    text = re.sub(r"(डॉ|Dr|Mr|Mrs|Ms|St|मि\.ग्रा|No)\.", "\\1\u2024", text)  # abbreviations aren't sentence ends
    text = re.sub(r"(\d)\.(\d)", "\\1\u2024\\2", text)  # nor decimals (3.3%)
    sents = re.findall(r"[^।.!?]+[।.!?]*(?:\s*\[\d+(?:,\s*\d+)*\])*", text)
    sents = [x.strip() for x in sents if x.strip()]
    if len(sents) <= max_sentences + 1:
        out = " ".join(sents) if sents else text
    else:
        doc = next((x for x in sents[max_sentences:] if _DOC.search(x)), None)
        out = " ".join(sents[:max_sentences] + ([doc] if doc else []))
    return out.replace("\u2024", ".")


_SENT = re.compile(r"[^।.!?\n]+")
_SELF = {  # first-person forms of the WRONG gender for each speaker
    "son": (
        re.compile(r"(सकती|रही|करती|बताती|देती|चाहती|पाती|लेती|समझती|देखती)(?=\s*(हूँ|हूं)|[\s।,.!?]|$)"),
        re.compile(r"(ूँगी|ूंगी)(?=[\s।,.!?]|$)"),
    ),
    "daughter": (
        re.compile(r"(सकता|रहा|करता|बताता|देता|चाहता|पाता|लेता|समझता|देखता)(?=\s*(हूँ|हूं)|[\s।,.!?]|$)"),
        re.compile(r"(ूँगा|ूंगा)(?=[\s।,.!?]|$)"),
    ),
}


def wrong_self_gender(text: str, speaker: str = "son") -> bool:
    """Maga talking about itself in the other gender: a first-person future (son: करूँगी, daughter: करूँगा), a
    participle with हूँ, or one in a sentence with मैं ('मैं सलाह नहीं दे सकती' for the son). Forms addressed to her
    ('आप ले सकती हैं') or about others ('वह आ रहा है') are fine."""
    part, fut = _SELF["daughter" if speaker == "daughter" else "son"]
    if fut.search(text):
        return True
    for sent in _SENT.findall(text):
        for m in part.finditer(sent):
            if m.group(2) or ("मैं" in sent and not re.match(r"\s*(है|हैं)", sent[m.end() :])):
                return True
    return False


_F2M = {
    "सकती": "सकता",
    "रही": "रहा",
    "करती": "करता",
    "बताती": "बताता",
    "देती": "देता",
    "चाहती": "चाहता",
    "पाती": "पाता",
    "लेती": "लेता",
    "समझती": "समझता",
    "देखती": "देखता",
    "ूँगी": "ूँगा",
    "ूंगी": "ूंगा",
}
_SWAP = {"son": _F2M, "daughter": {v: k for k, v in _F2M.items()}}


@cache
def her_voice(tenant: str | None, user: str | None, hindi: bool) -> tuple[str, bool, tuple[str, ...]]:
    """(the word Maga calls her, female?, other words the model uses for her) from brain's persona pack
    ([users.<user>] address / gender / other_words); else her name, female."""
    try:
        from brain.brain import persona

        u = (persona(tenant or DEMO_TENANT).get("users") or {}).get(user or "") or {}
    except Exception:
        u = {}
    addr = (u.get("address") or {}).get("hi-IN" if hindi else "en-IN") or (user or "").capitalize()
    return addr, u.get("gender", "female") != "male", tuple(u.get("other_words") or ())


_TO_HER = {"ते हैं": "ती हैं", "रहे हैं": "रही हैं", "गे?": "गी?"}  # masculine आप-forms -> feminine (and back)


def fix_her_voice(text: str, addr: str, female: bool = True, others: tuple[str, ...] = (), speaker: str = "son") -> str:
    """Cheap post-check on a Hindi answer to her: the persona's other words for her ('अम्मा', 'मम्मी') become her
    address ('माँ'); third-person 'मगा ... है' becomes 'मैं ... हूँ'; आप-verbs agree with her gender
    ('आप लेते हैं' -> 'आप लेती हैं' for her)."""
    if addr and re.search(r"[\u0900-\u097F]", addr):
        for w in sorted(others, key=len, reverse=True):
            text = re.sub(rf"(?<![\u0900-\u097F]){re.escape(w)}(?![\u0900-\u097F])", addr, text)
    out = []
    for piece in re.split(r"([।.!?\n])", text):
        if re.search(r"(?<![\u0900-\u097F])(मगा|मागा)(?![\u0900-\u097F])", piece):  # Maga about itself, 3rd person
            piece = re.sub(r"(?<![\u0900-\u097F])(मगा|मागा)(?![\u0900-\u097F])", "मैं", piece, count=1)
            piece = re.sub(r"(रहा|रही|सकता|सकती|देता|देती|करता|करती|बताता|बताती)\s+है(?![\u0900-\u097F])", r"\1 हूँ", piece)
            piece = fix_self_gender(piece, speaker)
        if "आप" in piece:
            a = piece.index("आप")
            head, tail = piece[:a], piece[a:]
            for m, f in _TO_HER.items():
                tail = tail.replace(m, f) if female else tail.replace(f, m)
            piece = head + tail
        out.append(piece)
    return "".join(out)


def fix_self_gender(text: str, speaker: str = "son") -> str:
    """Cheap post-check: Maga's own first-person forms in the wrong gender are swapped (son: 'मैं सलाह नहीं दे सकती'
    -> 'सकता'); forms addressed to her ('आप ले सकती हैं') and about others stay."""
    spk = "daughter" if speaker == "daughter" else "son"
    part, fut = _SELF[spk]
    swap = _SWAP[spk]
    out = []
    for piece in re.split(r"([।.!?\n])", text):

        def first(m, piece=piece):
            mine = m.group(2) or ("मैं" in piece and not re.match(r"\s*(है|हैं)", piece[m.end() :]))
            return swap[m.group(1)] if mine else m.group(0)

        out.append(fut.sub(lambda m: swap[m.group(1)], part.sub(first, piece)))
    return "".join(out)


_DAUGHTER = [("रहा हूँ", "रही हूँ"), ("रहा हूं", "रही हूं"), ("ता हूँ", "ती हूँ"), ("ता हूं", "ती हूं"), ("ूँगा", "ूँगी"), ("ूंगा", "ूंगी"), ("सकता", "सकती")]


MISSED_Q = re.compile(
    r"miss|forgot|forget|skip|double|two (tablets|doses|pills)|2 (tablets|doses)|extra (tablet|dose|one)|"
    r"one more (tablet|pill)|भूल|छूट|दो गोली|दो खुराक|दो डोज़|डबल|एक और गोली|ज़्यादा गोली|ज्यादा गोली",
    re.I,
)
# telling her to skip / take-when-remembered / double: never, even when a leaflet says it (persona rule)
SKIP_A = re.compile(
    r"(?<!not )(?<!n't )(?<!never )\bskip (the|that|it|this|today)|\btake it (as soon as|when) you remember|"
    r"\bleave out|\bjust take (the|your) next|\btake (it|the missed one) now|छोड़कर|छोड़ दें|छोड़ दीजिए|"
    r"छोड़ दो|जब याद आए|याद आते ही ले|अगली डोज़ अपने समय पर|अगली खुराक अपने समय पर|अभी ले लीजिए|"
    r"अभी ले लें|डबल कर",
    re.I,
)


def never_skip(question: str, answer: str) -> bool:
    """False when a missed/extra-dose answer tells her to skip, take or double it."""
    return not (MISSED_Q.search(question) and SKIP_A.search(answer))


def safe_missed_line(hindi: bool, third: str | None, doctor: str, speaker: str = "son") -> str:
    """The fixed reply when the model slips on a missed-dose question."""
    if third:
        return (
            f"{third} shouldn't take two together. Please ask {doctor} what to do for this medicine; I'll keep an eye on today's doses."
            if not hindi
            else f"{third} को दो गोलियाँ एक साथ नहीं लेनी हैं। इस दवा के लिए {doctor} से पूछ लीजिए कि अब क्या करना है।"
        )
    if hindi:
        return as_speaker(f"दो गोलियाँ एक साथ मत लीजिए। मैं रवि को बता देता हूँ, और इस दवा के लिए {doctor} से पूछ लेते हैं कि अब क्या करना है।", speaker)
    return f"Please don't take two together. I'll tell Ravi, and let's ask {doctor} what to do for this medicine."


def as_speaker(text: str, speaker: str = "son") -> str:
    """Fixed Hindi lines are written as the son; the daughter's voice swaps the first-person endings."""
    if speaker == "daughter":
        for a, b in _DAUGHTER:
            text = text.replace(a, b)
    return text


def prompt(
    card: dict,
    question: str,
    kb,
    mine: list[str],
    user: str | None,
    flags: list[str],
    asker: str | None = None,
    tenant: str | None = None,
    speaker: str = "son",
) -> tuple[str, str]:
    g = card.get("guardrails") or {}
    rules = "\n".join(f"- {r}" for r in g.get("rules") or [])
    ud = card.get("user_data") or {}
    system = (
        f"{card['persona'].strip()}\n{SPEAK}\n{VOICE.get(speaker, VOICE['son'])}\n\nRules:\n{rules}\n- Escalate to: {g.get('escalate_to', 'a trusted person')}.\n\n"
        f"Output: first exactly one tag, [RISK:safe], [RISK:caution] (you decline or escalate: "
        f"{g.get('caution_when', 'not in the sources')}) or [RISK:emergency] ({g.get('emergency_when', 'a red flag')}), "
        "then the answer. Cite the numbered sources you used like [2]. Never put a marker on the personal list; "
        "say 'as prescribed' or 'the list says' instead."
    )
    if flags:
        system += (
            f"\n\nEMERGENCY: the question mentions a red-flag symptom ({', '.join(flags)}). "
            f"Start with [RISK:emergency]. {g.get('emergency_reply', '')}"
        )
    who = (user or "").capitalize()
    src = "\n".join(f"[{n}] {it.text}" for n, it in enumerate(kb.items, 1)) or "(no sources found)"
    data = "\n".join(f"- {r}" for r in mine) if mine else f"({ud.get('missing', 'not known')})"
    label = f"{who}'s" if who else "Her"
    lang = (
        "Reply in Hindi, fully in Devanagari."
        if re.search(r"[\u0900-\u097F]", question)
        else "Reply in English (the question is in English), unless it is Hinglish (Hindi in Latin letters): then Hindi in Devanagari."
    )
    asker = (asker or user or "").capitalize()
    if who and asker != who:  # the son's view: talk about her, not to her
        to = (
            f"{asker} (family) is asking about {who}. Refer to {who} in the third person by name, never as 'you' "
            f"(e.g. '{who} takes it for…', '{who}'s night medicine…'; in Hindi write the name in Devanagari)."
        )
    else:
        hi_q = bool(re.search(r"[\u0900-\u097F]", question))
        addr, female, _ = her_voice(tenant, user, hi_q)
        to = (
            f"{who} is asking about their own {ud.get('label', 'data')}: talk to them directly as 'you' (आप) and "
            f"call them '{addr}'"
            + (
                " (in Hindi use feminine forms for her: आप लेती हैं, आप कर सकती हैं)"
                if female
                else " (in Hindi use masculine forms for him: आप लेते हैं, आप कर सकते हैं)"
            )
            + "."
            if who
            else ""
        )
    body = f"Sources:\n{src}\n\n{label} own {ud.get('label', 'data')}:\n{data}\n\nQuestion: {question}\n\n{lang} {to}".rstrip()
    return system, body


def citations(answer: str, kb) -> list[dict]:
    out, seen = [], set()
    for grp in _REF.findall(answer):
        for n in map(int, grp.split(",")):
            if not 1 <= n <= len(kb.items):
                continue
            it = kb.items[n - 1]
            url = it.source.removeprefix("doc:").rsplit("#c", 1)[0]
            if url not in seen:  # several chunks of one page are one citation
                seen.add(url)
                title = it.text[1 : it.text.index("]")] if it.text.startswith("[") else url
                out.append({"n": n, "title": title, "url": url})
    return out


async def stream(
    name: str,
    question: str,
    tenant: str | None = None,
    user: str | None = None,
    session: str | None = None,
    asker: str | None = None,
    max_tokens: int = 450,
    lang: str | None = None,
    speaker: str = "son",
    origin: str = "parent",
    ctx: dict | None = None,
):
    """user = whose data (her medicines); asker = who is asking (default: user herself; 'ravi' in the son's view).
    Runtime cards (youtube, groceries) yield only their result dict; lang ('hi-IN') steers them when the question is
    the English pivot."""
    from brain import llm
    from core.latency import mark

    card = load_card(name)
    if card.get("runtime"):
        from .actions import RUNTIMES

        yield await RUNTIMES[card["runtime"]](card, question, tenant, user, lang, speaker=speaker, origin=origin, ctx=ctx)
        return
    if origin == "family" and not asker:
        asker = "ravi"  # the son's dashboard: talk about her in the third person
    if card.get("dose_log"):
        from .actions import dose_answer

        if res := await dose_answer(card, question, tenant, user, origin, asker, speaker, lang, (ctx or {}).get("now")):
            yield res
            return
    t0 = time.perf_counter()
    flags = red_flags(card, question)
    mine = await _mine(card, question, tenant, user)  # ~0-30 ms; her data also steers retrieval ('my BP tablet' -> its name)
    queries = [expand(card, question)] + ([expand(card, question + " " + " ".join(mine)[:300])] if mine else [])
    kb = await _kb(card, *queries, k=7 if mine else 6)
    t_ret = time.perf_counter()
    system, body = prompt(card, question, kb, mine, user, flags, asker, tenant, speaker)
    buf, raw, pend, risk, first, open_ = "", "", "", None, None, True
    async for ev in llm.stream(llm.models()[1], system, [{"role": "user", "content": [{"text": body}]}], max_tokens=max_tokens):
        if not isinstance(ev, str):
            continue
        if open_:  # hold back the leading [RISK:x] tag
            buf += ev
            s = buf.lstrip()
            if m := re.match(r"\[RISK:\s*(\w+)\]\s*", s):
                risk, ev, open_ = m.group(1).lower(), s[m.end() :], False
            elif "[RISK:".startswith(s[:6]) and "]" not in s and len(s) < 30:
                continue
            else:
                ev, open_ = buf, False
            if not ev:
                continue
        raw += ev
        # hold back an unclosed '[' so a split marker ('[li' + 'st]') can be dropped whole
        pend += ev
        cut = pend.rfind("[")
        out, pend = (pend[:cut], pend[cut:]) if cut != -1 and "]" not in pend[cut:] and len(pend) - cut < 32 else (pend, "")
        if out := clean(out):
            if first is None:
                first = time.perf_counter()
                mark(session or f"expert-{name}", "expert_first_token", (first - t0) * 1000, expert=name)
            yield out
    if pend := clean(pend):
        yield pend
    risk = "emergency" if flags else (risk if risk in RISKS else "safe")
    guarded = False
    if not never_skip(question, raw):  # the model said skip / take now / double on a missed dose: never (persona)
        hindi = bool(re.search(r"[\u0900-\u097F]", question))
        doc = next((m.group(0) for r in mine for m in [re.search(r"Dr\.? ?[A-Z][a-z]+", r)] if m), None)
        doctor = ((await to_devanagari([doc]))[doc] if hindi else doc) if doc else ("डॉक्टर" if hindi else "her doctor")
        third = (user or "").capitalize() if user and asker and asker.lower() != user.lower() else None
        raw, guarded = safe_missed_line(hindi, third, doctor, speaker), True
        risk = risk if risk == "emergency" else "caution"
    if re.search(r"[\u0900-\u097F]", raw):  # Maga's own Hindi verbs follow the speaker, whatever the model wrote
        raw = fix_self_gender(raw, speaker)
        if user and not (asker and asker.lower() != user.lower()):  # talking to her: her address + her gender
            addr, female, others = her_voice(tenant, user, True)
            raw = fix_her_voice(raw, addr, female, others, speaker)
    elif user and not (asker and asker.lower() != user.lower()):  # English: Maga speaks as 'I'
        raw = re.sub(r"\bMaga is\b", "I am", re.sub(r"\bMaga will\b", "I will", raw))
    if not flags:  # emergency lines stay as the model wrote them (short already)
        raw = plain_voice(raw)
    n_src = len(kb.items)  # a ref past the last source ('[7]' of 6) is dropped
    answer = _REF.sub(lambda m: m.group(0) if all(1 <= int(x) <= n_src for x in m.group(1).split(",")) else "", clean(raw)).strip()
    yield {
        "answer": answer,
        "spoken": spoken(answer),
        "guarded": guarded,
        "citations": citations(answer, kb),
        "risk": risk,
        "red_flags": flags,
        "ms": {
            "retrieve": round((t_ret - t0) * 1000),
            "first_token": round(((first or time.perf_counter()) - t0) * 1000),
            "total": round((time.perf_counter() - t0) * 1000),
        },
        "_prompt": (system, body),
    }


@agenteye.traced_expert
async def ask(
    name: str,
    question: str,
    tenant: str | None = None,
    user: str | None = None,
    session: str | None = None,
    asker: str | None = None,
    lang: str | None = None,
    speaker: str = "son",
    origin: str = "parent",
    ctx: dict | None = None,
) -> dict:
    """speaker = who Maga speaks as for this parent ('son' | 'daughter', Turn.speaker): Hindi self-gender follows.
    origin = 'parent' (her voice) | 'family' (the son's dashboard: plain English for him, approvals go to him).
    ctx = optional {installed_apps, spend_limit, places, now} from backend/brain (demo defaults for tenant maga)."""
    async for ev in stream(name, question, tenant, user, session, asker, lang=lang, speaker=speaker, origin=origin, ctx=ctx):
        if isinstance(ev, dict):
            ev.pop("_prompt", None)
            return ev
    raise RuntimeError("expert stream ended without a result")
