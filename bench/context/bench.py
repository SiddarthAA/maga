"""Context-engine benchmark. Run from server/:

    uv run python ../bench/context/bench.py keywords   # once: Haiku multi-script keywords for the seed (cached, committed)
    uv run python ../bench/context/bench.py maga       # Maga-CM set: ours vs vector/keyword top-k vs full context + ablations
    uv run python ../bench/context/bench.py locomo     # LoCoMo retrieval recall (downloads locomo10.json to server/data/bench)
    uv run --env-file ../.env python ../bench/context/bench.py qa   # answer accuracy, OpenAI reader + judge
    uv run python ../bench/context/bench.py scale      # latency vs namespace size; tenant switching
    uv run python ../bench/context/bench.py episodic   # 'what did we do this morning': 2-day conversation log
    uv run python ../bench/context/bench.py tenants    # two tenants in one engine: isolation + switch latency
    CONTEXT_EMBEDDER=gemma uv run python ../bench/context/bench.py maga   # same with embeddinggemma-300m

Writes bench/context/results/<set>_<embedder>.json; charts.py turns them into PNGs and RESULTS.md.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import statistics as st
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
SERVER = HERE.parents[1] / "server"
sys.path.insert(0, str(SERVER))

from context.embed import embedder  # noqa: E402
from context.engine import Engine  # noqa: E402

SEED = HERE / "data/amma_seed.json"
KW = HERE / "data/amma_keywords.json"
OUT = HERE / "results"
WORK = SERVER / "data/bench"
EMB = os.environ.get("CONTEXT_EMBEDDER", "e5")
DAY_S = 86400.0


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))]


def gen_keywords():
    from context.extract import call

    d = json.load(open(SEED))
    recent = json.load(open(HERE / "data/amma_recent.json"))
    have = json.load(open(KW)) if KW.exists() else {}
    todo = [it | {"kind": it.get("kind", "episode")} for it in d["items"] + recent["items"] if it["key"] not in have]

    def one(it):
        out = call("amma", it["kind"], it["text"], datetime.fromisoformat(it["ts"]).timestamp(), [])
        return it["key"], {
            "keywords": out.get("keywords", ""),
            "aliases": {e["name"]: e.get("aliases") or [] for e in out.get("entities") or []},
        }

    t = time.time()
    with ThreadPoolExecutor(8) as ex:
        for k, v in ex.map(one, todo):
            have[k] = v
    json.dump(have, open(KW, "w"), ensure_ascii=False, indent=1)
    print(f"keywords for {len(todo)} items in {time.time() - t:.1f}s -> {KW}")


def seed(root: Path, aliases: bool = True) -> tuple[Engine, dict]:
    shutil.rmtree(root, ignore_errors=True)
    eng = Engine(root)
    eng.extract = False
    eng.log = False
    d = json.load(open(SEED))
    kw = json.load(open(KW)) if (aliases and KW.exists()) else {}
    for it in d["items"]:
        meta = dict(it.get("meta") or {})
        meta |= {"id": it["key"], "ts": it["ts"], "importance": it.get("importance")}
        k = kw.get(it["key"], {})
        if k:
            meta["keywords"] = k["keywords"]
            meta["aliases"] = [a for al in k["aliases"].values() for a in al] if it["kind"] == "person" else []
        eng.write_sync("bench", "amma", it["text"], it["kind"], meta)
        # entity aliases from the write-time extraction (what the background enrichment does live)
        if k and it["kind"] != "person":
            ns = eng.ns("bench", "amma")
            from context.engine import _tx

            with _tx(ns.db) as db:
                for name, al in k["aliases"].items():
                    if name in (meta.get("entities") or []):
                        eng._entity(db, name, None, al)
            ns.dirty = True
    return eng, d


def keys(pack):
    return [i.source.split(":", 1)[-1] for i in pack.items]


def evaluate(eng, qs, now, budget=800, reps=1, tenant="bench", user="amma", **kw):
    rows, lat = [], []
    ns = eng.ns(tenant, user)
    for rep in range(reps):
        for q in qs:
            ns.memo.clear()
            embedder().query.cache_clear()
            p = eng.retrieve_sync(tenant, user, q["q"], budget, now=now, **kw)
            lat.append(p.ms)
            if rep:
                continue
            got, gold = keys(p), set(q["gold"])
            hit = gold & set(got)
            rows.append(
                {
                    "id": q["id"],
                    "script": q.get("script", "en"),
                    "type": q.get("type", "single"),
                    "tokens": p.tokens,
                    "n": len(got),
                    "recall": len(hit) / len(gold) if gold else None,
                    "precision": len(hit) / len(got) if (got and gold) else None,
                    "route_none": p.trace.get("route") == "none",
                    "got": got,
                }
            )
    scored = [r for r in rows if r["recall"] is not None]
    return {
        "recall": st.mean(r["recall"] for r in scored),
        "hit": st.mean(r["recall"] > 0 for r in scored),
        "precision": st.mean(r["precision"] or 0 for r in scored),
        "tokens": st.mean(r["tokens"] for r in scored),
        "items": st.mean(r["n"] for r in scored),
        "p50": pct(lat, 50),
        "p95": pct(lat, 95),
        "lat": lat,
        "trace": [r["got"] for r in rows],
        "none_routed": sum(r["route_none"] for r in rows if r["type"] == "none"),
        "none_total": sum(r["type"] == "none" for r in rows),
        "false_none": sum(r["route_none"] for r in scored),
        "by_script": {s: st.mean(r["recall"] for r in scored if r["script"] == s) for s in sorted({r["script"] for r in scored})},
        "by_type": {t: st.mean(r["recall"] for r in scored if r["type"] == t) for t in sorted({r["type"] for r in scored})},
        "rows": rows,
    }


def maga():
    eng, d = seed(WORK / f"maga_{EMB}")
    now = datetime.fromisoformat(d["now"]).timestamp()
    qs = d["questions"]
    res = {"embedder": EMB, "n_items": len(d["items"]), "n_questions": len(qs), "systems": {}}
    S = res["systems"]
    t = time.perf_counter()
    for B in (300, 600, 1200):
        S[f"ours@{B}"] = evaluate(eng, qs, now, B, reps=5)
    for k in (1, 3, 5, 10):
        S[f"ours-k@{k}"] = evaluate(eng, qs, now, 10**6, profile=False, recent=0, route=False, k=k)
        S[f"vector@{k}"] = evaluate(
            eng, qs, now, 10**6, channels=("dense",), profile=False, recent=0, route=False, priors=False, k=k, reps=5 if k == 5 else 1
        )
        S[f"keyword@{k}"] = evaluate(
            eng, qs, now, 10**6, channels=("bm25",), profile=False, recent=0, route=False, priors=False, k=k, reps=5 if k == 5 else 1
        )
    # full context: every item, every time
    ns = eng.ns("bench", "amma")
    ns.fresh()
    full_tokens = sum(max(1, len(eng._item(ns, f, 0).text) // 4) for f in range(len(ns.ids)))
    S["full"] = {
        "recall": 1.0,
        "hit": 1.0,
        "precision": st.mean(len(q["gold"]) / len(ns.ids) for q in qs if q["gold"]),
        "tokens": full_tokens,
        "items": len(ns.ids),
        "p50": 0.0,
        "p95": 0.0,
    }
    # packing at the default budget (800, what backend sends)
    S["ours@800"] = evaluate(eng, qs, now, 800, reps=5)
    S["-profile"] = evaluate(eng, qs, now, 800, profile=False)
    S["-adaptive cut"] = evaluate(eng, qs, now, 800, cut=0.0)
    # ranking ablations at a fixed 3 and 5 items (profile off), where a weaker ranking shows up as lost recall
    chans = ("dense", "bm25", "entity", "graph", "time")
    eng2, _ = seed(WORK / f"maga_{EMB}_noalias", aliases=False)
    for k in (3, 5):
        for ch in chans:
            S[f"-{ch}@{k}"] = evaluate(
                eng, qs, now, 10**6, profile=False, recent=0, route=False, k=k, channels=tuple(c for c in chans if c != ch)
            )
        S[f"-priors@{k}"] = evaluate(eng, qs, now, 10**6, profile=False, recent=0, route=False, k=k, priors=False)
        S[f"-aliases@{k}"] = evaluate(eng2, qs, now, 10**6, profile=False, recent=0, route=False, k=k)
    for c in (0.2, 0.3, 0.5, 0.6):  # the cut is the recall-vs-tokens knob (default 0.4)
        S[f"cut {c}"] = evaluate(eng, qs, now, 800, cut=c)
    # speed tricks: a memoized pack (prefetch on a partial transcript hit) and a cold namespace (new process view)
    lat = []
    for q in qs:
        eng.retrieve_sync("bench", "amma", q["q"], 800, now=now)
        lat.append(eng.retrieve_sync("bench", "amma", q["q"], 800, now=now).ms)
    res["memo_p50"], res["memo_p95"] = pct(lat, 50), pct(lat, 95)
    cold = []
    for q in qs[:20]:
        e = Engine(eng.root)
        e.log = False
        embedder().query.cache_clear()
        cold.append(e.retrieve_sync("bench", "amma", q["q"], 800, now=now).ms)
        e.ns("bench", "amma").close()
    res["cold_p50"], res["cold_p95"] = pct(cold, 50), pct(cold, 95)
    res["wall_s"] = time.perf_counter() - t
    OUT.mkdir(exist_ok=True)
    json.dump(res, open(OUT / f"maga_{EMB}.json", "w"), ensure_ascii=False, indent=1)
    print(f"{'system':16s} recall  hit  prec  tokens items  p50ms  p95ms")
    for name, r in S.items():
        print(
            f"{name:16s} {r['recall']:.3f} {r['hit']:.3f} {r['precision']:.3f} {r['tokens']:6.0f} {r['items']:5.1f} "
            f"{r['p50']:6.2f} {r['p95']:6.2f}"
        )
    print("by script (ours@800):", {k: round(v, 3) for k, v in S["ours@800"]["by_script"].items()})
    print(
        "by script (ours-k@5 / -aliases@5):",
        {k: round(v, 3) for k, v in S["ours-k@5"]["by_script"].items()},
        {k: round(v, 3) for k, v in S["-aliases@5"]["by_script"].items()},
    )
    print("by type   (ours@800):", {k: round(v, 3) for k, v in S["ours@800"]["by_type"].items()})
    print(
        f"memo hit p50/p95 {res['memo_p50']:.3f}/{res['memo_p95']:.3f} ms; cold namespace p50/p95 "
        f"{res['cold_p50']:.2f}/{res['cold_p95']:.2f} ms"
    )
    print("ack routing:", S["ours@800"]["none_routed"], "/", S["ours@800"]["none_total"], "false skips:", S["ours@800"]["false_none"])


LOCOMO_URL = "https://raw.githubusercontent.com/snap-research/locomo/main/data/locomo10.json"  # CC BY-NC 4.0
CATS = {1: "multi-hop", 2: "temporal", 3: "open-domain", 4: "single-hop"}
_CAP = re.compile(r"(?<![.!?]\s)(?<!^)\b[A-Z][a-z]{2,}\b")
CAP_STOP = set(
    "The This That They There Then What When Where Who How Yes Yeah Wow Thanks Thank Hey Have Has Just "
    "And But Also Sure Well Really Glad Good Great Love Hope Haha Nice Sounds Sorry That's It's".split()
)


def locomo_data():
    path = WORK / "locomo/locomo10.json"
    if not path.exists():
        import urllib.request

        path.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(LOCOMO_URL, path)
    return json.load(open(path))


def locomo():
    """Evidence recall on LoCoMo-10 (categories 1-4, 1,540 questions). Each conversation is its own namespace,
    each turn one memory (no LLM extraction: entities are speakers plus capitalized words)."""
    data = locomo_data()
    root = WORK / f"locomo_{EMB}"
    reuse = (root / "locomo" / f"c{len(data) - 1}.db").exists() and "--reingest" not in sys.argv
    if not reuse:
        shutil.rmtree(root, ignore_errors=True)
    eng = Engine(root)
    eng.extract = False
    eng.log = False
    t = time.perf_counter()
    convs = []
    for ci, sample in enumerate(data):
        c, user = sample["conversation"], f"c{ci}"
        last = 0.0
        for si in range(1, 100):
            if f"session_{si}" not in c:
                break
            ts = datetime.strptime(c[f"session_{si}_date_time"], "%I:%M %p on %d %B, %Y").timestamp()
            last = max(last, ts)
            for turn in c[f"session_{si}"]:
                text = f"{turn['speaker']}: {turn['text']}"
                if turn.get("blip_caption"):
                    text += f" [shares a photo of {turn['blip_caption']}]"
                ents = [turn["speaker"], *{w for w in _CAP.findall(turn["text"]) if w not in CAP_STOP}]
                if not reuse:
                    eng.write_sync("locomo", user, text, "episode", {"id": turn["dia_id"], "ts": ts, "entities": ents})
        qs = [
            {"q": q["question"], "gold": [e for ev in q["evidence"] for e in re.split(r"[;,\s]+", ev) if e], "cat": CATS[q["category"]]}
            for q in sample["qa"]
            if q.get("category") in CATS
        ]
        qs = [q for q in qs if q["gold"]]
        convs.append((user, last + DAY_S, qs))
    ingest_s = time.perf_counter() - t
    systems = {
        "ours-k@5": dict(profile=False, recent=0, route=False, k=5),
        "ours-k@10": dict(profile=False, recent=0, route=False, k=10),
        "ours@800": dict(),
        "ours@2400": dict(budget=2400),
        "cut 0.2": dict(cut=0.2),
        "cut 0.3": dict(cut=0.3),
        "cut 0.6": dict(cut=0.6),
        "vector@5": dict(channels=("dense",), profile=False, recent=0, route=False, priors=False, k=5),
        "vector@10": dict(channels=("dense",), profile=False, recent=0, route=False, priors=False, k=10),
        "keyword@5": dict(channels=("bm25",), profile=False, recent=0, route=False, priors=False, k=5),
        "keyword@10": dict(channels=("bm25",), profile=False, recent=0, route=False, priors=False, k=10),
        "ours-k@10 -graph": dict(profile=False, recent=0, route=False, k=10, channels=("dense", "bm25", "entity", "time")),
        "ours-k@10 -priors": dict(profile=False, recent=0, route=False, k=10, priors=False),
    }
    res = {
        "embedder": EMB,
        "ingest_s": ingest_s,
        "n_turns": sum(eng.ns("locomo", u).db.execute("select count(*) from fact").fetchone()[0] for u, _, _ in convs),
        "n_questions": sum(len(q) for _, _, q in convs),
        "systems": {},
    }
    for name, kw in systems.items():
        kw = dict(kw)
        budget = kw.pop("budget", 800 if "k" not in kw else 10**6)
        rows, lat = [], []
        for user, now, qs in convs:
            ns = eng.ns("locomo", user)
            for q in qs:
                ns.memo.clear()
                embedder().query.cache_clear()
                p = eng.retrieve_sync("locomo", user, q["q"], budget, now=now, **kw)
                lat.append(p.ms)
                got = set(keys(p))
                gold = set(q["gold"])
                rows.append((q["cat"], len(gold & got) / len(gold), p.tokens, len(got)))
        r = {
            "recall": st.mean(x[1] for x in rows),
            "hit": st.mean(x[1] > 0 for x in rows),
            "tokens": st.mean(x[2] for x in rows),
            "items": st.mean(x[3] for x in rows),
            "p50": pct(lat, 50),
            "p95": pct(lat, 95),
            "lat": lat,
            "by_cat": {c: st.mean(x[1] for x in rows if x[0] == c) for c in CATS.values()},
        }
        res["systems"][name] = r
        print(
            f"{name:18s} recall {r['recall']:.3f} hit {r['hit']:.3f} tokens {r['tokens']:6.0f} items {r['items']:5.1f} "
            f"p50 {r['p50']:5.2f} p95 {r['p95']:5.2f} ms  " + " ".join(f"{c} {v:.2f}" for c, v in r["by_cat"].items()),
            flush=True,
        )
    # full context = every turn of the conversation
    toks = [sum(max(1, len(x) // 4) for x in eng.ns("locomo", u).text) for u, _, _ in convs]
    res["systems"]["full"] = {"recall": 1.0, "hit": 1.0, "tokens": st.mean(toks), "items": None, "p50": 0, "p95": 0}
    OUT.mkdir(exist_ok=True)
    json.dump(res, open(OUT / f"locomo_{EMB}.json", "w"), indent=1)
    print(f"ingest {res['n_turns']} turns in {ingest_s:.1f}s; full context {st.mean(toks):.0f} tokens per conversation")


# --- answer accuracy: a reader LLM answers from each system's context, a judge LLM grades it ---------------
READER, JUDGE = os.environ.get("QA_READER", "gpt-5.4-mini"), os.environ.get("QA_JUDGE", "gpt-5.5")


def chat(model, system, user, max_tokens=200):
    import openai

    global _OA
    _OA = globals().get("_OA") or openai.OpenAI(timeout=60)
    kw = dict(
        model=model, max_completion_tokens=max_tokens, messages=[{"role": "system", "content": system}, {"role": "user", "content": user}]
    )
    for _ in range(3):
        try:
            try:
                r = _OA.chat.completions.create(reasoning_effort="none", **kw)
            except openai.BadRequestError:
                r = _OA.chat.completions.create(**kw)
            return (r.choices[0].message.content or "").strip()
        except openai.RateLimitError:
            time.sleep(5)
    return ""


def answer_and_judge(q, gold_text, context, today):
    ans = chat(
        READER,
        "You are a voice assistant for an elderly person. Answer the question in one or two short "
        "sentences using only the memory below. If the memory does not contain the answer, say you don't know.",
        f"Today is {today}.\n<memory>\n{context}\n</memory>\nQuestion: {q}",
    )
    verdict = chat(
        JUDGE,
        "You grade answers. Reply with exactly one word: CORRECT or WRONG. An answer is CORRECT if it "
        "states the key information of the reference answer (wording, extra detail and date format may "
        "differ). Saying it doesn't know is WRONG.",
        f"Question: {q}\nReference answer: {gold_text}\nAnswer to grade: {ans}",
        10,
    )
    return ans, verdict.upper().startswith("CORRECT")


def qa_run(name, jobs, workers=8):
    """jobs: list of (q, gold_text, context, tokens, today). Returns accuracy summary."""
    with ThreadPoolExecutor(workers) as ex:
        out = list(ex.map(lambda j: answer_and_judge(j[0], j[1], j[2], j[4]), jobs))
    acc = st.mean(ok for _, ok in out)
    toks = st.mean(j[3] for j in jobs)
    print(f"{name:14s} accuracy {acc:.3f} tokens {toks:7.0f} (n={len(jobs)})", flush=True)
    return {
        "accuracy": acc,
        "tokens": toks,
        "n": len(jobs),
        "rows": [{"q": j[0], "answer": a, "correct": ok} for j, (a, ok) in zip(jobs, out)],
    }


def qa():
    """Answer accuracy (LLM judge) on Maga-CM and a stratified LoCoMo subset.
    `bench.py qa ours@800 ...` re-runs only the named systems and keeps the rest of results/qa_<emb>.json."""
    only = set(sys.argv[2:])
    prev = json.load(open(OUT / f"qa_{EMB}.json")) if (only and (OUT / f"qa_{EMB}.json").exists()) else {}
    res = {"reader": READER, "judge": JUDGE, "maga": prev.get("maga", {}), "locomo": prev.get("locomo", {})}
    want = lambda n: not only or n in only  # noqa: E731
    eng, d = seed(WORK / f"maga_{EMB}")
    now = datetime.fromisoformat(d["now"]).timestamp()
    today = datetime.fromtimestamp(now).strftime("%a %d %b %Y")
    text = {it["key"]: it["text"] for it in d["items"]}
    qs = [q for q in d["questions"] if q["gold"]]
    ns = eng.ns("bench", "amma")
    ns.fresh()
    full = "\n".join(f"- [{ns.kind[f]}] {eng._item(ns, f, 0).text}" for f in range(len(ns.ids)))
    full_t = max(1, len(full) // 4)
    systems = {
        "ours@800": dict(),
        "vector@5": dict(channels=("dense",), profile=False, recent=0, route=False, priors=False, k=5),
        "keyword@5": dict(channels=("bm25",), profile=False, recent=0, route=False, priors=False, k=5),
    }
    for name, kw in systems.items():
        if not want(name):
            continue
        jobs = []
        for q in qs:
            p = eng.retrieve_sync("bench", "amma", q["q"], 800 if not kw else 10**6, now=now, **kw)
            jobs.append((q["q"], " ".join(text[g] for g in q["gold"]), p.render(), p.tokens, today))
        res["maga"][name] = qa_run("maga " + name, jobs)
    if want("full"):
        res["maga"]["full"] = qa_run("maga full", [(q["q"], " ".join(text[g] for g in q["gold"]), full, full_t, today) for q in qs])
    # LoCoMo: 25 questions per category (seeded sample) from all conversations
    import random

    data = locomo_data()
    eng = Engine(WORK / f"locomo_{EMB}")
    eng.extract = False
    eng.log = False
    pool = []
    for ci, sample in enumerate(data):
        c = sample["conversation"]
        dates = [c[k] for k in c if k.endswith("_date_time")]
        last = max(datetime.strptime(x, "%I:%M %p on %d %B, %Y") for x in dates)
        for q in sample["qa"]:
            if q.get("category") in CATS and "answer" in q:
                pool.append((ci, q, last))
    rnd = random.Random(0)
    pick = [x for cat in CATS for x in rnd.sample([p for p in pool if p[1]["category"] == cat], 25)]
    systems = {
        "ours@800": dict(),
        "ours-k@10": dict(profile=False, recent=0, route=False, k=10),
        "vector@10": dict(channels=("dense",), profile=False, recent=0, route=False, priors=False, k=10),
    }
    for name, kw in systems.items():
        if not want(name):
            continue
        jobs = []
        for ci, q, last in pick:
            p = eng.retrieve_sync("locomo", f"c{ci}", q["question"], 800 if "k" not in kw else 10**6, now=last.timestamp() + DAY_S, **kw)
            jobs.append((q["question"], str(q["answer"]), p.render(), p.tokens, last.strftime("%d %b %Y")))
        res["locomo"][name] = qa_run("locomo " + name, jobs)
    jobs = []
    for ci, q, last in pick if want("full") else ():
        ns = eng.ns("locomo", f"c{ci}")
        ns.fresh()
        ctx = "\n".join(eng._item(ns, f, 0).text for f in range(len(ns.ids)))  # chronological, all sessions
        jobs.append((q["question"], str(q["answer"]), ctx, max(1, len(ctx) // 4), last.strftime("%d %b %Y")))
    if jobs:
        res["locomo"]["full"] = qa_run("locomo full", jobs, workers=4)
    json.dump(res, open(OUT / f"qa_{EMB}.json", "w"), ensure_ascii=False, indent=1)


def synth_ns(eng, user, n, rng, vocab, dim):
    """Bulk-load n synthetic facts (random text, random unit embeddings, 1-2 entity mentions each)."""
    import numpy as np
    from context.engine import _tx, fold

    ns = eng.ns("scale", user)
    E = rng.standard_normal((n, dim)).astype("float32")
    E /= np.linalg.norm(E, axis=1, keepdims=True)
    ne = max(10, n // 10)
    with _tx(ns.db) as db:
        db.executemany("insert into entity(id, name, type) values(?,?,?)", [(i + 1, f"person{i}", "person") for i in range(ne)])
        db.executemany("insert into alias(norm, entity) values(?,?)", [(f"person{i}", i + 1) for i in range(ne)])
        rows, fts, men = [], [], []
        for i in range(n):
            ents = rng.choice(ne, 2, replace=False)
            text = " ".join(rng.choice(vocab, 18)) + f" person{ents[0]} person{ents[1]}"
            rows.append((i + 1, text, "", "fact", f"fact:{i}", 3.0, time.time() - rng.random() * 3e7, E[i].tobytes()))
            fts.append((i + 1, " ".join(fold(text))))
            men += [(int(e) + 1, i + 1) for e in ents]
        db.executemany("insert into fact(id,text,keywords,kind,src,importance,observed,emb) values(?,?,?,?,?,?,?,?)", rows)
        db.executemany("insert into fact_fts(rowid, body) values(?,?)", fts)
        db.executemany("insert or ignore into mention(entity, fact) values(?,?)", men)
    ns.dirty = True


def scale():
    """Latency vs namespace size, and switching between many tenants/users (warm LRU vs always cold)."""
    import numpy as np

    rng = np.random.default_rng(0)
    vocab = np.array([f"word{i}" for i in range(20000)])
    root = WORK / "scale"
    shutil.rmtree(root, ignore_errors=True)
    eng = Engine(root)
    eng.extract = False
    eng.log = False
    dim = embedder().dim
    queries = [" ".join(rng.choice(vocab, 5)) + f" person{int(rng.integers(0, 100))} what happened" for _ in range(100)]
    res = {"embedder": EMB, "sizes": {}, "switch": {}}
    for n in (1_000, 10_000, 100_000):
        synth_ns(eng, f"n{n}", n, rng, vocab, dim)
        t = time.perf_counter()
        eng.ns("scale", f"n{n}").fresh()
        load_ms = (time.perf_counter() - t) * 1000
        lat = []
        for q in queries:
            eng.ns("scale", f"n{n}").memo.clear()
            embedder().query.cache_clear()
            lat.append(eng.retrieve_sync("scale", f"n{n}", q, 800).ms)
        res["sizes"][n] = {"p50": pct(lat, 50), "p95": pct(lat, 95), "load_ms": load_ms, "lat": lat}
        print(f"{n:>7,} facts: retrieve p50 {pct(lat, 50):.2f} ms p95 {pct(lat, 95):.2f} ms; cold load {load_ms:.1f} ms", flush=True)
    # 50 users x 1,000 facts, queries round-robin across them
    for u in range(50):
        synth_ns(eng, f"u{u}", 1000, rng, vocab, dim)
    for label, size in (("warm LRU (50 namespaces cached)", 50), ("no cache (every switch reopens)", 1)):
        e = Engine(root, cache_size=size)
        e.extract = False
        e.log = False
        for u in range(50):
            e.retrieve_sync("scale", f"u{u}", "warm up", 800)
        lat = []
        for i, q in enumerate(queries * 2):
            if size > 1:
                e.ns("scale", f"u{i % 50}").memo.clear()
            embedder().query.cache_clear()
            lat.append(e.retrieve_sync("scale", f"u{i % 50}", q, 800).ms)
        res["switch"][label] = {"p50": pct(lat, 50), "p95": pct(lat, 95)}
        print(f"switching, {label}: p50 {pct(lat, 50):.2f} ms p95 {pct(lat, 95):.2f} ms", flush=True)
    json.dump(res, open(OUT / f"scale_{EMB}.json", "w"), indent=1)
    shutil.rmtree(root, ignore_errors=True)


def put(eng, tenant, user, items, kw=None):
    """Write items as the live path would after background enrichment (keywords from the cached LLM run)."""
    for it in items:
        meta = dict(it.get("meta") or {}) | {"id": it["key"], "ts": it["ts"], "importance": it.get("importance")}
        if kw and it["key"] in kw:
            meta["keywords"] = kw[it["key"]]["keywords"]
        eng.write_sync(tenant, user, it["text"], it.get("kind", "episode"), meta)


EVENTS = HERE / "data/amma_recent_events.json"


def gen_events():
    """Once: the background extraction's events for the 2-day log (dose taken, calls), cached and committed."""
    from context.extract import call

    seedd, d = json.load(open(SEED)), json.load(open(HERE / "data/amma_recent.json"))
    meds = [it["text"] for it in seedd["items"] if it["kind"] == "medication" and "valid_to" not in (it.get("meta") or {})]
    t = time.time()
    with ThreadPoolExecutor(8) as ex:
        outs = list(
            ex.map(lambda it: call("amma", "episode", it["text"], datetime.fromisoformat(it["ts"]).timestamp(), [], meds), d["items"])
        )
    ev = {it["key"]: o.get("events") or [] for it, o in zip(d["items"], outs)}
    json.dump(ev, open(EVENTS, "w"), ensure_ascii=False, indent=1)
    print(
        f"events for {len(ev)} conversations in {time.time() - t:.1f}s:",
        {k: [e.get("type") + ":" + str(e.get("medication") or e.get("person") or "") for e in v] for k, v in ev.items() if v},
    )


def episodic():
    """Episodic/temporal recall: 2 days of Maga conversations (with actions) on top of the 2-week seed."""
    eng, _ = seed(WORK / f"episodic_{EMB}")
    d = json.load(open(HERE / "data/amma_recent.json"))
    put(eng, "bench", "amma", d["items"], json.load(open(KW)) if "--no-keywords" not in sys.argv else None)
    if EVENTS.exists() and "--no-events" not in sys.argv:  # what the background extraction adds (cached LLM run)
        from context.extract import apply_events

        for it in d["items"]:
            apply_events(
                eng,
                "bench",
                "amma",
                json.load(open(EVENTS)).get(it["key"], []),
                datetime.fromisoformat(it["ts"]).timestamp(),
                f"extract:{it['key']}",
            )
    now = datetime.fromisoformat(d["now"]).timestamp()
    qs = d["questions"]
    chans = ("dense", "bm25", "entity", "graph", "time")
    systems = {
        "ours@800": dict(reps=5),
        "-recent block": dict(recent=0),
        "-time": dict(channels=chans[:4]),
        "-recent -time": dict(recent=0, channels=chans[:4]),
        "vector@5": dict(budget=10**6, channels=("dense",), profile=False, recent=0, route=False, priors=False, k=5, reps=5),
        "keyword@5": dict(budget=10**6, channels=("bm25",), profile=False, recent=0, route=False, priors=False, k=5),
    }
    res = {"embedder": EMB, "n_questions": len(qs), "systems": {}}
    print(f"{'system':16s} recall  hit  prec  tokens items  p50ms  p95ms")
    for name, kw in systems.items():
        kw = dict(kw)
        r = evaluate(eng, qs, now, kw.pop("budget", 800), **kw)
        res["systems"][name] = r
        print(
            f"{name:16s} {r['recall']:.3f} {r['hit']:.3f} {r['precision']:.3f} {r['tokens']:6.0f} {r['items']:5.1f} "
            f"{r['p50']:6.2f} {r['p95']:6.2f}"
        )
    for row in res["systems"]["ours@800"]["rows"]:
        if row["recall"] < 1:
            print("  miss", row["id"], row["recall"], row["got"][:8])
    OUT.mkdir(exist_ok=True)
    json.dump(res, open(OUT / f"episodic_{EMB}.json", "w"), ensure_ascii=False, indent=1)


def tenants():
    """Two tenants in one engine (Maga's elder and a kirana-shop assistant), both with user id 'amma':
    isolation checked on every query, plus the cost of switching between them."""
    eng, d = seed(WORK / f"tenants_{EMB}")
    shop = json.load(open(HERE / "data/shop_seed.json"))
    put(eng, "shop", "amma", shop["items"])
    now = datetime.fromisoformat(shop["now"]).timestamp()
    maga_keys = {it["key"] for it in d["items"]}
    shop_keys = {it["key"] for it in shop["items"]}
    mq = [q for q in d["questions"] if q["gold"]]
    leaks, checked = 0, 0
    # every question asked in BOTH tenants: answers may only come from the asking tenant
    for q in mq + shop["questions"]:
        for tenant, own in (("bench", maga_keys), ("shop", shop_keys)):
            got = set(keys(eng.retrieve_sync(tenant, "amma", q["q"], 800, now=now)))
            leaks += len(got - own)
            checked += 1
    shop_r = evaluate(eng, shop["questions"], now, 800, tenant="shop", user="amma")

    # switch latency: alternate tenants on every query vs stay in one; warm LRU, caches cleared per query
    def run(order):
        lat = []
        for i, (tenant, q) in enumerate(order):
            eng.ns(tenant, "amma").memo.clear()
            embedder().query.cache_clear()
            lat.append(eng.retrieve_sync(tenant, "amma", q, 800, now=now).ms)
        return lat

    sq = [q["q"] for q in shop["questions"]]
    mqs = [q["q"] for q in mq[: len(sq)]]
    same = run([("bench", q) for q in mqs * 5] + [("shop", q) for q in sq * 5])
    alt = run([x for pair in zip([("bench", q) for q in mqs * 5], [("shop", q) for q in sq * 5]) for x in pair])
    cold = []
    for i, q in enumerate(sq * 3):
        e = Engine(eng.root, cache_size=1)
        e.log = False
        embedder().query.cache_clear()
        cold.append(e.retrieve_sync("shop" if i % 2 else "bench", "amma", q, 800, now=now).ms)
        e.ns("shop" if i % 2 else "bench", "amma").close()
    res = {
        "queries_checked": checked,
        "leaked_items": leaks,
        "shop_recall": shop_r["recall"],
        "shop_tokens": shop_r["tokens"],
        "files": sorted(str(p.relative_to(eng.root)) for p in eng.root.rglob("*.db")),
        "same_tenant": {"p50": pct(same, 50), "p95": pct(same, 95)},
        "alternating": {"p50": pct(alt, 50), "p95": pct(alt, 95)},
        "cold_switch": {"p50": pct(cold, 50), "p95": pct(cold, 95)},
        "example": {t: eng.retrieve_sync(t, "amma", "Call Ravi", 800, now=now).render() for t in ("bench", "shop")},
    }
    OUT.mkdir(exist_ok=True)
    json.dump(res, open(OUT / f"tenants_{EMB}.json", "w"), ensure_ascii=False, indent=1)
    print(f"isolation: {checked} queries asked in both tenants, {leaks} items leaked across; files {res['files']}")
    print(f"shop tenant recall {shop_r['recall']:.3f} at {shop_r['tokens']:.0f} tokens")
    for k in ("same_tenant", "alternating", "cold_switch"):
        print(f"{k:12s} p50 {res[k]['p50']:.2f} ms p95 {res[k]['p95']:.2f} ms")
    print("'Call Ravi' in each tenant:\n" + "\n".join(f"[{t}]\n{v}" for t, v in res["example"].items()))


def household():
    """Household (amma, appa, guardian siddarth): shared family file + personal files, intent routing accuracy,
    per-intent recall/latency, and leaks of one elder's personal facts into the other's packs."""
    d = json.load(open(HERE / "data/household.json"))
    root = WORK / f"household_{EMB}"
    shutil.rmtree(root, ignore_errors=True)
    eng = Engine(root)
    eng.extract = False
    eng.log = False
    T = d["tenant"]
    eng.set_household(T, d["household"], d["members"])
    for w in d["writes"]:
        meta = dict(w.get("meta") or {}) | {"id": w["key"]}
        eng.write_sync(T, w["user"], w.get("text", ""), w["kind"], meta)
    now = datetime.fromisoformat(d["now"]).timestamp()
    hns = eng.ns(T, f"household-{d['household']}")
    ents = dict(hns.db.execute("select name, count(*) from entity where name in ('Siddarth', 'Ravi') group by name"))
    elders = {"amma", "appa"}
    systems = {
        "ours (routed)": dict(),
        "ours (no routing)": dict(route=False),
        "vector@5": dict(channels=("dense",), profile=False, recent=0, route=False, priors=False, k=5),
    }
    res = {"embedder": EMB, "n_questions": len(d["questions"]), "entities": ents, "systems": {}}
    for name, kw in systems.items():
        rows, lat = [], []
        for rep in range(5 if name == "ours (routed)" else 1):
            for q in d["questions"]:
                for u in {q["user"]} | ({"amma", "appa"} - {q["user"]}):
                    eng.ns(T, u).memo.clear()
                embedder().query.cache_clear()
                p = eng.retrieve_sync(T, q["user"], q["q"], 800, now=now, **kw)
                lat.append(p.ms)
                if rep:
                    continue
                got = keys(p)
                other = (elders - {q["user"]}) if q["user"] in elders else set()
                names_other = any(o in p.trace.get("sources", []) for o in other)
                leak = sum(1 for (owner, _), k in zip(p.ids, got) if owner in other and not names_other)
                leak += len(set(q.get("forbid", [])) & set(got))
                gold = set(q["gold"])
                rows.append(
                    {
                        "id": q["id"],
                        "intent": q["intent"],
                        "routed": p.trace.get("intent"),
                        "tokens": p.tokens,
                        "recall": len(gold & set(got)) / len(gold) if gold else None,
                        "empty_ok": (not got) if not gold else None,
                        "leaks": leak,
                        "got": got,
                    }
                )
        scored = [r for r in rows if r["recall"] is not None]
        intents = sorted({r["intent"] for r in rows})
        lat_by = {}
        if name == "ours (routed)":  # per-intent latency from the 5 passes (same order every pass)
            n = len(d["questions"])
            for i, q in enumerate(d["questions"]):
                lat_by.setdefault(q["intent"], []).extend(lat[i::n])
        res["systems"][name] = {
            "recall": st.mean(r["recall"] for r in scored),
            "tokens": st.mean(r["tokens"] for r in rows),
            "leaks": sum(r["leaks"] for r in rows),
            "p50": pct(lat, 50),
            "p95": pct(lat, 95),
            "lat": lat,
            "intent_acc": st.mean(r["routed"] == r["intent"] for r in rows),
            "howto_empty": [r["empty_ok"] for r in rows if r["intent"] == "howto"],
            "by_intent": {
                i: {
                    "n": sum(r["intent"] == i for r in rows),
                    "recall": (st.mean(r["recall"] for r in scored if r["intent"] == i) if any(r["intent"] == i for r in scored) else None),
                    "tokens": st.mean(r["tokens"] for r in rows if r["intent"] == i),
                    "routed_ok": st.mean(r["routed"] == i for r in rows if r["intent"] == i),
                    "p50": pct(lat_by[i], 50) if lat_by else None,
                    "p95": pct(lat_by[i], 95) if lat_by else None,
                }
                for i in intents
            },
            "rows": rows,
        }
        r = res["systems"][name]
        print(
            f"{name:18s} recall {r['recall']:.3f} tokens {r['tokens']:5.0f} leaks {r['leaks']} intent-acc "
            f"{r['intent_acc']:.2f} p50 {r['p50']:.2f} p95 {r['p95']:.2f} ms"
        )
    for i, v in res["systems"]["ours (routed)"]["by_intent"].items():
        print(
            f"  {i:15s} n={v['n']:2d} recall {v['recall'] if v['recall'] is None else round(v['recall'], 3)} "
            f"tokens {v['tokens']:4.0f} routed-ok {v['routed_ok']:.2f} p50 {v['p50']:.2f} p95 {v['p95']:.2f} ms"
        )
    for row in res["systems"]["ours (routed)"]["rows"]:
        if (row["recall"] is not None and row["recall"] < 1) or row["leaks"] or row["routed"] != row["intent"]:
            print("  check", row["id"], row["intent"], "->", row["routed"], row["recall"], "leaks", row["leaks"], row["got"][:6])
    print("entities:", ents)
    res["relations"] = relation_cases()
    json.dump(res, open(OUT / f"household_{EMB}.json", "w"), ensure_ascii=False, indent=1)


REL_CASES = [  # (asker, query, expected person) - the backend's repro, English and Hindi
    ("appa", "Call my wife.", "Amma"),
    ("appa", "मेरी पत्नी को फ़ोन लगाओ", "Amma"),
    ("appa", "biwi ko phone karo", "Amma"),
    ("amma", "Call my husband.", "Appa"),
    ("amma", "मेरे पति को फ़ोन लगाओ", "Appa"),
    ("amma", "pati ko phone lagao", "Appa"),
    ("amma", "Call my son.", "Ravi"),
    ("amma", "मेरे बेटे को फ़ोन लगाओ", "Ravi"),
    ("appa", "Call my son.", "Ravi"),
    ("appa", "beta ko phone karo", "Ravi"),
    ("amma", "Call Priya.", "Priya"),
    ("appa", "Call the doctor.", "Dr. Sharma"),
]


def relation_cases():
    """The demo seed as backend writes it (each elder lists the family from their side, relations son-of and
    married-to), in both write orders: household set first, and people written before set_household."""
    members = [
        {"user": "ravi", "name": "Ravi", "role": "guardian", "aliases": ["Raju"]},
        {"user": "amma", "name": "Amma", "role": "elder", "aliases": ["Kamala"]},
        {"user": "appa", "name": "Appa", "role": "elder", "aliases": ["Raghavan"]},
    ]
    people = {
        "amma": [
            ("Ravi", "son", "+91 90000 00001"),
            ("Appa", "husband", "+91 90000 00002"),
            ("Priya", "daughter-in-law", "+91 90000 00004"),
            ("Dr. Sharma", "doctor", "+91 80 4000 1111"),
            ("Lakshmi", "neighbour", "+91 90000 00005"),
        ],
        "appa": [
            ("Ravi", "son", "+91 90000 00001"),
            ("Amma", "wife", "+91 90000 00003"),
            ("Priya", "daughter-in-law", "+91 90000 00004"),
            ("Dr. Sharma", "doctor", "+91 80 4000 1111"),
            ("Lakshmi", "neighbour", "+91 90000 00005"),
        ],
    }
    out = {}
    for order in ("household first", "people first"):
        root = WORK / f"relations_{EMB}"
        shutil.rmtree(root, ignore_errors=True)
        eng = Engine(root)
        eng.extract = False
        eng.log = False
        if order == "household first":
            eng.set_household("maga", "home", members)
        i = 0
        for u, ps in people.items():
            for name, rel, phone in ps:
                i += 1
                eng.write_sync("maga", u, "", "person", {"id": i, "name": name, "relation": rel, "phone": phone})
        if order == "people first":
            eng.set_household("maga", "home", members)
        for src, rel, dst in (("Ravi", "son-of", "Amma"), ("Ravi", "son-of", "Appa"), ("Appa", "married-to", "Amma")):
            i += 1
            eng.write_sync("maga", "amma", "", "relation", {"id": i, "src": src, "rel": rel, "dst": dst})
        top1 = yours = 0
        lat, misses = [], []
        for u, q, want in REL_CASES:
            embedder().query.cache_clear()
            p = eng.retrieve_sync("maga", u, q, 800)
            lat.append(p.ms)
            first = p.items[0].text if p.items else ""
            ok = first.startswith(want + " ") or first.startswith(want + ".")
            top1 += ok
            yours += ok and " your " in first
            if not ok:
                misses.append((u, q, first[:80]))
        out[order] = {
            "cases": len(REL_CASES),
            "top1": top1 / len(REL_CASES),
            "asker_phrasing": yours / len(REL_CASES),
            "p50": pct(lat, 50),
            "misses": misses,
        }
        print(
            f"relation resolution ({order}): top-1 {top1}/{len(REL_CASES)}, phrased for the asker {yours}, p50 {pct(lat, 50):.2f} ms",
            misses or "",
        )
    return out


def adversarial():
    """Look-alike names, code-mix/aliases, changed facts (newest wins), past references to exact actions."""
    d = json.load(open(HERE / "data/adversarial.json"))
    root = WORK / f"adversarial_{EMB}"
    shutil.rmtree(root, ignore_errors=True)
    eng = Engine(root)
    eng.extract = False
    eng.log = False
    for w in d["writes"]:
        eng.write_sync("adv", "amma", w.get("text", ""), w["kind"], dict(w["meta"]))
    now = datetime.fromisoformat(d["now"]).timestamp()
    rows, lat = [], []
    for rep in range(5):
        for q in d["questions"]:
            eng.ns("adv", "amma").memo.clear()
            embedder().query.cache_clear()
            p = eng.retrieve_sync("adv", "amma", q["q"], 800, now=now)
            lat.append(p.ms)
            if rep:
                continue
            first = p.items[0].text if p.items else ""
            stale = [
                a for a in q.get("absent", []) for i in p.items if a in i.text and "valid until" not in i.text and "outdated" not in i.text
            ]
            ok = q["expect"] in first and not stale
            rows.append({"id": q["id"], "cat": q["cat"], "ok": ok, "intent": p.trace.get("intent"), "first": first[:120], "stale": stale})
    cats = sorted({r["cat"] for r in rows})
    res = {
        "n": len(rows),
        "top1": st.mean(r["ok"] for r in rows),
        "p50": pct(lat, 50),
        "p95": pct(lat, 95),
        "by_cat": {c: {"n": sum(r["cat"] == c for r in rows), "top1": st.mean(r["ok"] for r in rows if r["cat"] == c)} for c in cats},
        "rows": rows,
    }
    print(f"adversarial: top-1 {res['top1']:.3f} over {res['n']}; p50 {res['p50']:.2f} p95 {res['p95']:.2f} ms")
    for c, v in res["by_cat"].items():
        print(f"  {c:20s} {v['top1']:.2f} (n={v['n']})")
    for r in rows:
        if not r["ok"]:
            print("  miss", r["id"], r["intent"], r["first"], r["stale"])
    json.dump(res, open(OUT / f"adversarial_{EMB}.json", "w"), ensure_ascii=False, indent=1)


def _rss_mb() -> float:
    for line in open("/proc/self/status"):
        if line.startswith("VmRSS"):
            return int(line.split()[1]) / 1024
    return 0.0


def scale_recall():
    """Recall and latency on the Maga set when her file also holds 10k / 50k / 100k other memories (real LoCoMo
    turns and their real embeddings, resampled with a little noise), all through the default routed pack."""
    import numpy as np

    rng = np.random.default_rng(0)
    texts, E = [], []
    for f in sorted((WORK / f"locomo_{EMB}" / "locomo").glob("c*.db")):
        import sqlite3

        db = sqlite3.connect(f)
        for t, e in db.execute("select text, emb from fact"):
            texts.append(t)
            E.append(np.frombuffer(e, np.float32))
        db.close()
    E = np.vstack(E)
    d = json.load(open(SEED))
    qs = d["questions"]
    now = datetime.fromisoformat(d["now"]).timestamp()
    res = {"embedder": EMB, "base_items": len(d["items"]), "sizes": {}}
    from context.engine import _tx, fold

    for n in (0, 10_000, 50_000, 100_000):
        eng, _ = seed(WORK / f"scale_recall_{EMB}")
        ns = eng.ns("bench", "amma")
        if n:
            idx = rng.integers(0, len(texts), n)
            V = E[idx] + rng.normal(0, 0.02, (n, E.shape[1])).astype(np.float32)
            V /= np.linalg.norm(V, axis=1, keepdims=True)
            ts = now - rng.random(n) * 730 * DAY_S
            with _tx(ns.db) as db:
                cur = db.execute("select max(id) from fact").fetchone()[0]
                db.executemany(
                    "insert into fact(id,text,keywords,kind,src,importance,observed,emb,meta) values(?,?,?,?,?,?,?,?,?)",
                    [
                        (cur + i + 1, texts[j], "", "episode", f"noise:{i}", 2.0, float(ts[i]), V[i].tobytes(), None)
                        for i, j in enumerate(idx)
                    ],
                )
                db.executemany(
                    "insert into fact_fts(rowid, body) values(?,?)", [(cur + i + 1, " ".join(fold(texts[j]))) for i, j in enumerate(idx)]
                )
            ns.dirty = True
        t = time.perf_counter()
        ns.fresh()
        load = (time.perf_counter() - t) * 1000
        r = evaluate(eng, qs, now, 800, reps=3)
        res["sizes"][n] = {
            "recall": r["recall"],
            "tokens": r["tokens"],
            "p50": r["p50"],
            "p95": r["p95"],
            "load_ms": load,
            "rss_mb": _rss_mb(),
        }
        print(
            f"{n:>7,} extra memories: recall {r['recall']:.3f} tokens {r['tokens']:.0f} p50 {r['p50']:.2f} "
            f"p95 {r['p95']:.2f} ms, cold load {load:.0f} ms, process RSS {_rss_mb():.0f} MB",
            flush=True,
        )
        ns.close()
    shutil.rmtree(WORK / f"scale_recall_{EMB}", ignore_errors=True)
    json.dump(res, open(OUT / f"scale_recall_{EMB}.json", "w"), indent=1)


def households():
    """1,000 households x 3 people (2 elders + a guardian) in one engine: isolation, switch latency, RAM, disk."""
    import random

    import numpy as np

    root = WORK / f"households_{EMB}"
    shutil.rmtree(root, ignore_errors=True)
    eng = Engine(root, cache_size=50)
    eng.extract = False
    eng.log = False
    em = embedder()
    tmpl = {  # one real embedding per sentence shape; names/meds differ per household (keyword channel)
        "med": em.docs(["Amma takes Metformin 500 mg at night after dinner for diabetes."])[0],
        "person": em.docs(["Ravi is Amma's son. Phone: +91 90000 00001."])[0],
        "routine": em.docs(["Morning bhajans every day at 7 am."])[0],
        "episode": em.docs(["Conversation: Amma said she took her BP tablet after breakfast."])[0],
    }
    noise = np.random.default_rng(1)
    jitter = lambda v: (lambda x: x / np.linalg.norm(x))(v + noise.normal(0, 0.03, v.shape).astype(np.float32))  # noqa: E731
    H, t0 = 1000, time.perf_counter()
    rss0 = _rss_mb()
    for h in range(H):
        hid, elders = f"h{h}", [f"u{h}a", f"u{h}b"]
        eng.set_household("many", hid, [{"user": f"g{h}", "name": f"Guardian{h}"}] + [{"user": u, "name": f"Elder{u}"} for u in elders])
        for u in elders:
            eng.write_sync(
                "many",
                u,
                "",
                "person",
                {
                    "id": f"{u}-son",
                    "name": f"Son{h}",
                    "relation": "son",
                    "phone": f"+91 9{h:04d}{u[-1]}0000",
                    "_emb": jitter(tmpl["person"]),
                },
            )
            eng.write_sync(
                "many",
                u,
                "",
                "medication",
                {"id": f"{u}-m", "name": f"Med{u}", "dose": "500 mg", "times": ["21:00"], "_emb": jitter(tmpl["med"])},
            )
            eng.write_sync(
                "many", u, "", "routine", {"id": f"{u}-r", "title": f"Bhajan{u}", "schedule": "7 am", "_emb": jitter(tmpl["routine"])}
            )
            eng.write_sync("many", u, f"Conversation: {u} took Med{u} after breakfast.", "episode", {"_emb": jitter(tmpl["episode"])})
    build_s = time.perf_counter() - t0
    users = [f"u{h}{x}" for h in range(H) for x in "ab"]
    random.seed(0)
    leaks, checked, lat_cold = 0, 0, []
    for u in random.sample(users, 300):
        h = u[1:-1]
        for q in ("Which medicines do I take?", "Call my son.", "What did I do today?"):
            embedder().query.cache_clear()
            p = eng.retrieve_sync("many", u, q, 800)
            lat_cold.append(p.ms)
            checked += 1
            for it in p.items:  # every item must be this household's, and never the other elder's medicine/routine
                hs = set(re.findall(r"(?:Son|Guardian|u)(\d+)", it.text))
                other = re.search(rf"(?:Med|Bhajan)u{h}([ab])\b", it.text)
                if hs - {h} or (other and f"u{h}{other.group(1)}" != u):
                    leaks += 1
    hot = random.sample(users, 40)
    lat_warm = []
    for i in range(400):
        u = hot[i % 40]
        eng.ns("many", u).memo.clear()
        embedder().query.cache_clear()
        lat_warm.append(eng.retrieve_sync("many", u, "Which medicines do I take?", 800).ms)
    rss_lru = _rss_mb()
    big = Engine(root, cache_size=5000)
    big.log = False
    for u in users:
        big.ns("many", u).fresh()
    rss_all = _rss_mb()
    disk = sum(f.stat().st_size for f in root.rglob("*.db")) / 1e6
    res = {
        "households": H,
        "people": H * 3,
        "files": len(list(root.rglob("*.db"))),
        "build_s": build_s,
        "queries_checked": checked,
        "leaked_items": leaks,
        "random_user_p50": pct(lat_cold, 50),
        "random_user_p95": pct(lat_cold, 95),
        "warm_p50": pct(lat_warm, 50),
        "warm_p95": pct(lat_warm, 95),
        "rss_start_mb": rss0,
        "rss_lru50_mb": rss_lru,
        "rss_all_hot_mb": rss_all,
        "per_namespace_kb": (rss_all - rss_lru) * 1024 / max(1, len(users) - 50),
        "disk_mb": disk,
    }
    print(json.dumps(res, indent=1))
    json.dump(res, open(OUT / f"households_{EMB}.json", "w"), indent=1)
    shutil.rmtree(root, ignore_errors=True)


def medicine():
    """Medicine retrieval stress set (docs/decisions.md #57): does the production pack hold the exact facts the answer needs
    (right medicine, today's / yesterday's / a named day's status, the next dose, the current dose after a change)?"""
    d = json.load(open(HERE / "data/medicine.json"))
    root = WORK / f"medicine_{EMB}"
    shutil.rmtree(root, ignore_errors=True)
    eng = Engine(root)
    eng.extract = False
    eng.log = False
    T = d["tenant"]
    eng.set_household(T, d["household"], d["members"])
    for w in d["writes"]:
        eng.write_sync(T, w["user"], w.get("text", ""), w["kind"], dict(w.get("meta") or {}))
    now = datetime.fromisoformat(d["now"]).timestamp()
    mon = datetime.fromisoformat(d["now"]).replace(hour=0, minute=0, second=0, microsecond=0).timestamp() - 6 * DAY_S
    times = {w["meta"]["name"]: w["meta"]["times"][0] for w in d["writes"] if w["kind"] == "medication"}
    n_logs = 0
    for user, meds in d["log"].items():
        for med, days in meds.items():
            hh, mm = map(int, times[med].split(":"))
            for i, c in enumerate(days):
                due = mon + i * DAY_S + hh * 3600 + mm * 60
                ts = due + {"T": 300, "L": 5400, "M": 1800}.get(c, 0)
                if c in "TLM" and ts <= now:
                    eng.write_sync(T, user, "", "dose_event", {"medication": med, "ts": ts, "status": "missed" if c == "M" else "taken"})
                    n_logs += 1
    meds_of = {u: [m for m in d["log"][u]] for u in d["log"]}
    rows, lat = [], []
    for rep in range(3):
        for q in d["questions"]:
            for u in ("amma", "appa", "siddarth"):
                eng.ns(T, u).memo.clear()
            embedder().query.cache_clear()
            p = eng.retrieve_sync(T, q["user"], q["q"], 800, now=now)
            lat.append(p.ms)
            if rep:
                continue
            text = p.render()
            lines = text.splitlines()
            missing = [x for x in q["expect"] if x not in text]
            # an old dose may appear only marked as old, and only as a medicine/status line (a doctor's note that says
            # "increased from 250 mg to 500 mg" is history, not a stale fact)
            stale = [
                a
                for a in q.get("absent", [])
                for ln in lines
                if a in ln and "valid until" not in ln and "outdated" not in ln and ln.startswith(("- [medication]", "- [dose_status]"))
            ]
            if q["user"] == "siddarth":
                other = "appa" if "amma" in q["q"].lower() else "amma"
            else:
                other = "appa" if q["user"] == "amma" else "amma"
            leaks = [m for m in meds_of[other] if m.split()[0] in text]
            rows.append(
                {
                    "user": q["user"],
                    "q": q["q"],
                    "cat": q["cat"],
                    "ok": not missing and not stale and not leaks,
                    "missing": missing,
                    "stale": stale,
                    "leaks": leaks,
                    "intent": p.trace.get("intent"),
                    "tokens": p.tokens,
                }
            )
    cats = list(dict.fromkeys(r["cat"] for r in rows))
    res = {
        "n": len(rows),
        "dose_logs": n_logs,
        "pass": st.mean(r["ok"] for r in rows),
        "tokens": st.mean(r["tokens"] for r in rows),
        "p50": pct(lat, 50),
        "p95": pct(lat, 95),
        "leaks": sum(len(r["leaks"]) for r in rows),
        "stale": sum(len(r["stale"]) for r in rows),
        "by_cat": {
            c: {
                "n": sum(r["cat"] == c for r in rows),
                "pass": st.mean(r["ok"] for r in rows if r["cat"] == c),
                "tokens": st.mean(r["tokens"] for r in rows if r["cat"] == c),
            }
            for c in cats
        },
        "rows": rows,
    }
    print(
        f"medicine: {res['pass']:.1%} of {res['n']} questions have every needed fact; tokens {res['tokens']:.0f}; "
        f"p50 {res['p50']:.1f} / p95 {res['p95']:.1f} ms; leaks {res['leaks']}; stale {res['stale']}"
    )
    for c, v in res["by_cat"].items():
        print(f"  {c:14s} {v['pass']:.2f} (n={v['n']}) tokens {v['tokens']:.0f}")
    for r in rows:
        if not r["ok"]:
            print("  miss", r["user"], repr(r["q"]), r["intent"], "missing", r["missing"], "stale", r["stale"], "leaks", r["leaks"])
    json.dump(res, open(OUT / f"medicine_{EMB}.json", "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    {
        "keywords": gen_keywords,
        "maga": maga,
        "locomo": locomo,
        "qa": qa,
        "scale": scale,
        "episodic": episodic,
        "tenants": tenants,
        "household": household,
        "events": gen_events,
        "adversarial": adversarial,
        "scale_recall": scale_recall,
        "households": households,
        "medicine": medicine,
    }[sys.argv[1]]()
