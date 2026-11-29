"""Background write-path enrichment: one LLM call per write. OpenAI gpt-5.4-mini by default (LLM_PROVIDER /
CONTEXT_EXTRACT_PROVIDER), Bedrock Haiku 5.5 with thinking disabled as the fallback (STS keys expire).

Adds multi-script search keywords to the fact (Devanagari, Hinglish, Kannada, romanized Kannada),
entity aliases, and for free text (episodes, remembered facts) atomic English facts with dates,
relations and supersession of older facts. Never on the read path.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime
from functools import lru_cache

PROVIDER = os.environ.get("CONTEXT_EXTRACT_PROVIDER") or os.environ.get("LLM_PROVIDER", "openai")
OPENAI_MODEL = os.environ.get("CONTEXT_EXTRACT_OPENAI_MODEL", "gpt-5.4-mini")
BEDROCK_MODEL = os.environ.get("CONTEXT_EXTRACT_BEDROCK_MODEL", "us.anthropic.claude-haiku-5-5")
FREE_TEXT = {"episode", "fact", "turn", "event"}

TOOL = {
    "name": "save_memory",
    "description": "Save search keywords, entities, atomic facts and relations for one memory write.",
    "inputSchema": {
        "json": {
            "type": "object",
            "properties": {
                "keywords": {"type": "string", "description": "6-12 space-separated search aliases for the INPUT"},
                "entities": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "type": {"type": "string"},
                            "aliases": {"type": "array", "items": {"type": "string"}},
                        },
                        "required": ["name"],
                    },
                },
                "facts": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "text": {"type": "string"},
                            "kind": {"type": "string"},
                            "entities": {"type": "array", "items": {"type": "string"}},
                            "valid_from": {"type": "string"},
                            "valid_to": {"type": "string"},
                            "importance": {"type": "integer"},
                            "keywords": {"type": "string"},
                            "supersedes": {"type": "integer"},
                        },
                        "required": ["text", "kind"],
                    },
                },
                "events": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "type": {"type": "string", "enum": ["dose_taken", "dose_missed", "call", "visit", "other"]},
                            "medication": {"type": "string"},
                            "person": {"type": "string"},
                            "time": {"type": "string", "description": "HH:MM (24h) when it happened, if known"},
                            "text": {"type": "string"},
                        },
                        "required": ["type", "text"],
                    },
                },
                "relations": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"src": {"type": "string"}, "rel": {"type": "string"}, "dst": {"type": "string"}},
                        "required": ["src", "rel", "dst"],
                    },
                },
            },
            "required": ["keywords"],
        }
    },
}

SYSTEM = """You maintain the long-term memory of one person ("{user}") for a voice assistant. Call save_memory once.
keywords: 6-12 short search aliases someone might SAY when asking about the input, in Hindi (Devanagari), Hinglish
(romanized Hindi), Kannada script and romanized Kannada, plus everyday English synonyms (e.g. Metformin -> "sugar ki
dawai शुगर की दवा"). Space-separated, no punctuation.
entities: people, places, medicines and things named in the input, with aliases (other spellings, scripts, nicknames,
relation words like "beta", "bahu").
Only when the input is free text (kind episode/fact/turn/event): facts = every concrete thing worth remembering
beyond today (up to 10): who did what, where, when, with whom, names, places, numbers, items bought or made, plans,
likes and feelings. Each fact is atomic and self-contained in English (names explicit, absolute dates computed from
the recorded time: 'last Tuesday' -> the actual date, no "today"/"yesterday"), each with kind
(person|relation|routine|medication|preference|event|fact), importance 1-5, entities, its own keywords, and
valid_from/valid_to (ISO date) when stated. If a fact replaces an existing fact below (changed dose, new address),
set supersedes to that fact's id. Never repeat an existing fact. relations: (src, rel, dst) between entity names.
events (free text only): things that HAPPENED in this conversation. A dose she says she took or skipped
('मैंने दवाई ले ली', 'took my BP tablet') -> dose_taken/dose_missed with medication = the exact name from her
medicines below (if she doesn't name it, the one due nearest to the recorded time). A call or visit ('Ravi ka
phone aaya tha', 'Lakshmi came over') -> call/visit with person = the name. text = one English sentence.
Never record what the assistant (Maga) said, suggested or offered as a fact about her life.
For structured records (person/routine/medication/preference): facts = [], relations = [] and events = []."""


@lru_cache(maxsize=1)
def _client():
    import boto3

    return boto3.client("bedrock-runtime", region_name=os.environ.get("CONTEXT_AWS_REGION", "us-west-2"))


@lru_cache(maxsize=1)
def _openai():
    import openai

    return openai.OpenAI(timeout=30)


def _call_openai(system: str, prompt: str) -> dict:
    kw = dict(
        model=OPENAI_MODEL,
        max_completion_tokens=2000,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        tools=[
            {
                "type": "function",
                "function": {"name": TOOL["name"], "description": TOOL["description"], "parameters": TOOL["inputSchema"]["json"]},
            }
        ],
        tool_choice={"type": "function", "function": {"name": TOOL["name"]}},
    )
    try:
        r = _openai().chat.completions.create(reasoning_effort="none", **kw)
    except Exception as e:  # models without reasoning_effort="none"
        if "reasoning" not in str(e):
            raise
        r = _openai().chat.completions.create(**kw)
    calls = r.choices[0].message.tool_calls or []
    return json.loads(calls[0].function.arguments) if calls else {}


def call(user: str, kind: str, text: str, when: float, existing: list[tuple[int, str]], meds: list[str] = ()) -> dict:
    prompt = (
        f"Input (kind={kind}, recorded {datetime.fromtimestamp(when):%Y-%m-%d %a %H:%M}):\n{text}\n\n"
        "Existing related facts (id: text):\n"
        + ("\n".join(f"{i}: {t}" for i, t in existing) or "(none)")
        + "\n\nHer medicines:\n"
        + ("\n".join(meds) or "(none)")
    )
    system = SYSTEM.format(user=user)
    if PROVIDER == "openai":
        try:
            return _call_openai(system, prompt)
        except Exception:
            pass  # fall through to Bedrock
    return _call_bedrock(system, prompt)


def _call_bedrock(system: str, prompt: str) -> dict:
    r = _client().converse(
        modelId=BEDROCK_MODEL,
        system=[{"text": system}],
        messages=[{"role": "user", "content": [{"text": prompt}]}],
        inferenceConfig={"maxTokens": 2000},
        toolConfig={"tools": [{"toolSpec": TOOL}], "toolChoice": {"tool": {"name": "save_memory"}}},
        additionalModelRequestFields={"thinking": {"type": "disabled"}},
    )
    for c in r["output"]["message"]["content"]:
        if "toolUse" in c:
            return c["toolUse"]["input"]
    return {}


def enrich(engine, tenant: str, user: str, fid: int, where: str | None = None) -> dict:
    """`where` is the file the fact landed in (her own, or the household's for shared kinds)."""
    ns = engine.ns(tenant, where or user)
    row = ns.db.execute("select text, kind, observed from fact where id=?", (fid,)).fetchone()
    if not row:
        return {}
    text, kind, observed = row
    pack = engine.retrieve_sync(tenant, user, text[:500], 600, profile=False, log=False, route=False)
    existing = [(i, it.text) for (o, i), it in zip(pack.ids, pack.items) if i is not None and i != fid][:10]
    own = engine.ns(tenant, user)
    with own.lock:
        own.fresh()
        meds = [own.text[f] for f in own.profile_rows if own.kind[f] == "medication"]
    # never learn from Maga's own lines: a wrong name she said ("offered to call Ravi") would feed itself back.
    # Facts come from her lines and from tool/action lines only.
    said = (
        text if kind not in FREE_TEXT else "\n".join(ln for ln in text.splitlines() if not re.match(r"\s*(maga|assistant)\s*:", ln, re.I))
    )
    out = call(user, kind, said, observed, existing, meds)
    user_for_writes = user
    user = where or user  # keywords/entities go to the file that holds the fact
    if out.get("keywords"):
        engine.add_keywords(tenant, user, fid, out["keywords"])
    with ns.lock:
        from .engine import _tx

        with _tx(ns.db) as db:
            from .engine import RELATION_WORDS, fold

            for e in out.get("entities") or []:
                al = [a for a in e.get("aliases") or [] if not (ns.household and set(fold(a)) & RELATION_WORDS)]
                engine._entity(db, e["name"], e.get("type"), al, fid)
            ns.dirty = True
    if kind in FREE_TEXT:
        for f in out.get("facts") or []:
            meta = {k: f.get(k) for k in ("entities", "keywords", "valid_from", "valid_to", "importance", "supersedes")}
            meta |= {"src": f"extract:{fid}", "ts": observed}
            engine.write_sync(tenant, user_for_writes, f["text"], f.get("kind") or "fact", meta)
        apply_events(engine, tenant, user_for_writes, out.get("events") or [], observed, f"extract:{fid}")
        if out.get("relations"):
            with ns.lock, _tx(ns.db) as db:
                for r in out["relations"]:
                    db.execute(
                        "insert into edge(src, rel, dst, fact) values(?,?,?,?)",
                        (engine._entity(db, r["src"]), r["rel"], engine._entity(db, r["dst"]), fid),
                    )
                ns.dirty = True
    return out


def apply_events(engine, tenant: str, user: str, events: list[dict], observed: float, src: str) -> None:
    """Things that happened in a conversation become structured facts: dose_event for a dose, event for a call/visit."""
    day = datetime.fromtimestamp(observed)
    for ev in events:
        ts = observed
        if re.fullmatch(r"\d{1,2}:\d{2}", str(ev.get("time") or "")):
            hh, mm = map(int, ev["time"].split(":"))
            ts = min(observed, day.replace(hour=hh, minute=mm, second=0).timestamp())
        if ev.get("type") in ("dose_taken", "dose_missed") and ev.get("medication"):
            if engine.has_dose_near(tenant, user, ev["medication"], ts):  # backend's reminder confirm already logged it
                continue
            engine.write_sync(
                tenant,
                user,
                "",
                "dose_event",
                {"medication": ev["medication"], "ts": ts, "src": src, "status": "taken" if ev["type"] == "dose_taken" else "missed"},
            )
        elif ev.get("text"):
            engine.write_sync(
                tenant, user, ev["text"], "event", {"entities": [ev["person"]] if ev.get("person") else [], "ts": ts, "src": src}
            )


if __name__ == "__main__":  # live smoke test: uv run --env-file ../.env python -m context.extract
    import tempfile

    from .engine import Engine

    eng = Engine(tempfile.mkdtemp())
    eng.log = False
    eng.write_sync(
        "t",
        "amma",
        "",
        "medication",
        {"name": "Metformin", "dose": "500 mg", "times": ["21:00"], "food": "after dinner", "purpose": "diabetes"},
    )
    eng.write_sync("t", "amma", "", "medication", {"name": "Amlodipine", "dose": "5 mg", "times": ["08:30"], "purpose": "blood pressure"})
    import time as _t

    tonight = datetime.now().replace(hour=21, minute=20).timestamp()
    for text in (
        "Conversation at 21:20:\namma: मैंने दवाई ले ली।\nMaga: बहुत अच्छा अम्मा।",
        "Conversation at 21:25:\namma: Ravi ka phone aaya tha, woh Sunday ko aayega.",
    ):
        fid = eng.write_sync("t", "amma", text, "episode", {"ts": tonight})
        t0 = _t.perf_counter()
        out = enrich(eng, "t", "amma", fid)
        print(f"{_t.perf_counter() - t0:.1f}s events:", json.dumps(out.get("events"), ensure_ascii=False))
    print(eng.retrieve_sync("t", "amma", "Did I take my medicine?", 800, now=tonight + 600).render())
