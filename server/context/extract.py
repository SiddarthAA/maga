"""Background write-path enrichment: one LLM call per write. OpenAI gpt-5.4-mini by default (LLM_PROVIDER /
CONTEXT_EXTRACT_PROVIDER), Bedrock Haiku 5.5 with thinking disabled as the fallback (STS keys expire).

Adds multi-script search keywords to the fact (Devanagari, Hinglish, Kannada, romanized Kannada),
entity aliases, and for free text (episodes, remembered facts) atomic English facts with dates,
relations and supersession of older facts. Never on the read path.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from functools import lru_cache

PROVIDER = os.environ.get("CONTEXT_EXTRACT_PROVIDER") or os.environ.get("LLM_PROVIDER", "openai")
OPENAI_MODEL = os.environ.get("CONTEXT_EXTRACT_OPENAI_MODEL", "gpt-5.4-mini")
BEDROCK_MODEL = os.environ.get("CONTEXT_EXTRACT_BEDROCK_MODEL", "us.anthropic.claude-haiku-5-5")
FREE_TEXT = {"episode", "fact", "turn", "event"}

TOOL = {
    "name": "save_memory",
    "description": "Save search keywords, entities, atomic facts and relations for one memory write.",
    "inputSchema": {"json": {
        "type": "object",
        "properties": {
            "keywords": {"type": "string", "description": "6-12 space-separated search aliases for the INPUT"},
            "entities": {"type": "array", "items": {"type": "object", "properties": {
                "name": {"type": "string"}, "type": {"type": "string"},
                "aliases": {"type": "array", "items": {"type": "string"}}}, "required": ["name"]}},
            "facts": {"type": "array", "items": {"type": "object", "properties": {
                "text": {"type": "string"}, "kind": {"type": "string"},
                "entities": {"type": "array", "items": {"type": "string"}},
                "valid_from": {"type": "string"}, "valid_to": {"type": "string"},
                "importance": {"type": "integer"}, "keywords": {"type": "string"},
                "supersedes": {"type": "integer"}}, "required": ["text", "kind"]}},
            "relations": {"type": "array", "items": {"type": "object", "properties": {
                "src": {"type": "string"}, "rel": {"type": "string"}, "dst": {"type": "string"}},
                "required": ["src", "rel", "dst"]}},
        },
        "required": ["keywords"],
    }},
}

SYSTEM = """You maintain the long-term memory of one person ("{user}") for a voice assistant. Call save_memory once.
keywords: 6-12 short search aliases someone might SAY when asking about the input, in Hindi (Devanagari), Hinglish
(romanized Hindi), Kannada script and romanized Kannada, plus everyday English synonyms (e.g. Metformin -> "sugar ki
dawai शुगर की दवा"). Space-separated, no punctuation.
entities: people, places, medicines and things named in the input, with aliases (other spellings, scripts, nicknames,
relation words like "beta", "bahu").
Only when the input is free text (kind episode/fact/turn/event): facts = 0-6 atomic, self-contained English facts
worth remembering beyond today (names explicit, absolute dates, no "today"/"yesterday"), each with kind
(person|relation|routine|medication|preference|event|fact), importance 1-5, entities, its own keywords, and
valid_from/valid_to (ISO date) when stated. If a fact replaces an existing fact below (changed dose, new address),
set supersedes to that fact's id. Never repeat an existing fact. relations: (src, rel, dst) between entity names.
For structured records (person/routine/medication/preference): facts = [] and relations = []."""


@lru_cache(maxsize=1)
def _client():
    import boto3
    return boto3.client("bedrock-runtime", region_name=os.environ.get("CONTEXT_AWS_REGION", "us-west-2"))


@lru_cache(maxsize=1)
def _openai():
    import openai
    return openai.OpenAI(timeout=30)


def _call_openai(system: str, prompt: str) -> dict:
    kw = dict(model=OPENAI_MODEL, max_completion_tokens=2000,
              messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}],
              tools=[{"type": "function", "function": {"name": TOOL["name"], "description": TOOL["description"],
                                                       "parameters": TOOL["inputSchema"]["json"]}}],
              tool_choice={"type": "function", "function": {"name": TOOL["name"]}})
    try:
        r = _openai().chat.completions.create(reasoning_effort="none", **kw)
    except Exception as e:  # models without reasoning_effort="none"
        if "reasoning" not in str(e):
            raise
        r = _openai().chat.completions.create(**kw)
    calls = r.choices[0].message.tool_calls or []
    return json.loads(calls[0].function.arguments) if calls else {}


def call(user: str, kind: str, text: str, when: float, existing: list[tuple[int, str]]) -> dict:
    prompt = (f"Input (kind={kind}, recorded {datetime.fromtimestamp(when):%Y-%m-%d %a %H:%M}):\n{text}\n\n"
              "Existing related facts (id: text):\n" + ("\n".join(f"{i}: {t}" for i, t in existing) or "(none)"))
    system = SYSTEM.format(user=user)
    if PROVIDER == "openai":
        try:
            return _call_openai(system, prompt)
        except Exception:
            pass  # fall through to Bedrock
    return _call_bedrock(system, prompt)


def _call_bedrock(system: str, prompt: str) -> dict:
    r = _client().converse(
        modelId=BEDROCK_MODEL, system=[{"text": system}],
        messages=[{"role": "user", "content": [{"text": prompt}]}],
        inferenceConfig={"maxTokens": 2000},
        toolConfig={"tools": [{"toolSpec": TOOL}], "toolChoice": {"tool": {"name": "save_memory"}}},
        additionalModelRequestFields={"thinking": {"type": "disabled"}},
    )
    for c in r["output"]["message"]["content"]:
        if "toolUse" in c:
            return c["toolUse"]["input"]
    return {}


def enrich(engine, tenant: str, user: str, fid: int) -> dict:
    ns = engine.ns(tenant, user)
    row = ns.db.execute("select text, kind, observed from fact where id=?", (fid,)).fetchone()
    if not row:
        return {}
    text, kind, observed = row
    pack = engine.retrieve_sync(tenant, user, text[:500], 600, profile=False, log=False)
    existing = [(i, it.text) for i, it in zip(pack.ids, pack.items) if i != fid]
    out = call(user, kind, text, observed, existing)
    if out.get("keywords"):
        engine.add_keywords(tenant, user, fid, out["keywords"])
    with ns.lock:
        from .engine import _tx
        with _tx(ns.db) as db:
            for e in out.get("entities") or []:
                engine._entity(db, e["name"], e.get("type"), e.get("aliases") or [], fid)
            ns.dirty = True
    if kind in FREE_TEXT:
        for f in out.get("facts") or []:
            meta = {k: f.get(k) for k in ("entities", "keywords", "valid_from", "valid_to", "importance", "supersedes")}
            meta |= {"src": f"extract:{fid}", "ts": observed}
            engine.write_sync(tenant, user, f["text"], f.get("kind") or "fact", meta)
        if out.get("relations"):
            with ns.lock, _tx(ns.db) as db:
                for r in out["relations"]:
                    db.execute("insert into edge(src, rel, dst, fact) values(?,?,?,?)",
                               (engine._entity(db, r["src"]), r["rel"], engine._entity(db, r["dst"]), fid))
                ns.dirty = True
    return out


if __name__ == "__main__":  # live smoke test: uv run --env-file ../.env python -m context.extract
    import tempfile
    from .engine import Engine
    eng = Engine(tempfile.mkdtemp())
    eng.log = False
    fid = eng.write_sync("t", "amma", "Dr. Sharma said my sugar was 160 today and increased Metformin to 500 mg at "
                         "night. Ravi will take me to the clinic again on 28 November.", "episode")
    print(json.dumps(enrich(eng, "t", "amma", fid), ensure_ascii=False, indent=1))
    print(eng.retrieve_sync("t", "amma", "sugar ki dawai kitni leni hai", 400, profile=False).render())
