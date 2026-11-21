"""Context-engine benchmark. Run from server/:

    uv run python ../bench/context/bench.py keywords   # once: Haiku multi-script keywords for the seed (cached, committed)
    uv run python ../bench/context/bench.py maga       # Maga-CM set: ours vs vector/keyword top-k vs full context + ablations
    uv run python ../bench/context/bench.py locomo     # LoCoMo retrieval recall (downloads locomo10.json to server/data/bench)
    CONTEXT_EMBEDDER=gemma uv run python ../bench/context/bench.py maga   # same with embeddinggemma-300m

Writes bench/context/results/<set>_<embedder>.json; charts.py turns them into PNGs and RESULTS.md.
"""
from __future__ import annotations

import json
import os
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


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))]


def gen_keywords():
    from context.extract import call
    d = json.load(open(SEED))
    have = json.load(open(KW)) if KW.exists() else {}
    todo = [it for it in d["items"] if it["key"] not in have]

    def one(it):
        out = call("amma", it["kind"], it["text"], datetime.fromisoformat(it["ts"]).timestamp(), [])
        return it["key"], {"keywords": out.get("keywords", ""),
                           "aliases": {e["name"]: e.get("aliases") or [] for e in out.get("entities") or []}}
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
    return [i.source.split(":", 1)[1] for i in pack.items]


def evaluate(eng, qs, now, budget=800, reps=1, **kw):
    rows, lat = [], []
    ns = eng.ns("bench", "amma")
    for rep in range(reps):
        for q in qs:
            ns.memo.clear()
            embedder().query.cache_clear()
            p = eng.retrieve_sync("bench", "amma", q["q"], budget, now=now, **kw)
            lat.append(p.ms)
            if rep:
                continue
            got, gold = keys(p), set(q["gold"])
            hit = gold & set(got)
            rows.append({"id": q["id"], "script": q["script"], "type": q["type"], "tokens": p.tokens,
                         "n": len(got), "recall": len(hit) / len(gold) if gold else None,
                         "precision": len(hit) / len(got) if (got and gold) else None,
                         "route_none": p.trace.get("route") == "none", "got": got})
    scored = [r for r in rows if r["recall"] is not None]
    return {
        "recall": st.mean(r["recall"] for r in scored),
        "hit": st.mean(r["recall"] > 0 for r in scored),
        "precision": st.mean(r["precision"] or 0 for r in scored),
        "tokens": st.mean(r["tokens"] for r in scored),
        "items": st.mean(r["n"] for r in scored),
        "p50": pct(lat, 50), "p95": pct(lat, 95), "lat": lat,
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
        S[f"ours-k@{k}"] = evaluate(eng, qs, now, 10**6, profile=False, k=k)
        S[f"vector@{k}"] = evaluate(eng, qs, now, 10**6, channels=("dense",), profile=False, priors=False, k=k, reps=5 if k == 5 else 1)
        S[f"keyword@{k}"] = evaluate(eng, qs, now, 10**6, channels=("bm25",), profile=False, priors=False, k=k, reps=5 if k == 5 else 1)
    # full context: every item, every time
    ns = eng.ns("bench", "amma")
    ns.fresh()
    full_tokens = sum(max(1, len(eng._item(ns, f, 0).text) // 4) for f in range(len(ns.ids)))
    S["full"] = {"recall": 1.0, "hit": 1.0, "precision": st.mean(len(q["gold"]) / len(ns.ids) for q in qs if q["gold"]),
                 "tokens": full_tokens, "items": len(ns.ids), "p50": 0.0, "p95": 0.0}
    # ablations at the default budget (800, what backend sends)
    S["ours@800"] = evaluate(eng, qs, now, 800, reps=5)
    for ch in ("dense", "bm25", "entity", "graph", "time"):
        S[f"-{ch}"] = evaluate(eng, qs, now, 800, channels=tuple(c for c in ("dense", "bm25", "entity", "graph", "time") if c != ch))
    S["-profile"] = evaluate(eng, qs, now, 800, profile=False)
    S["-adaptive cut"] = evaluate(eng, qs, now, 800, cut=0.0)
    S["-priors"] = evaluate(eng, qs, now, 800, priors=False)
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
        e.ns("bench", "amma").db.close()
    res["cold_p50"], res["cold_p95"] = pct(cold, 50), pct(cold, 95)
    eng2, _ = seed(WORK / f"maga_{EMB}_noalias", aliases=False)
    S["-aliases"] = evaluate(eng2, qs, now, 800)
    res["wall_s"] = time.perf_counter() - t
    OUT.mkdir(exist_ok=True)
    json.dump(res, open(OUT / f"maga_{EMB}.json", "w"), ensure_ascii=False, indent=1)
    print(f"{'system':16s} recall  hit  prec  tokens items  p50ms  p95ms")
    for name, r in S.items():
        print(f"{name:16s} {r['recall']:.3f} {r['hit']:.3f} {r['precision']:.3f} {r['tokens']:6.0f} {r['items']:5.1f} "
              f"{r['p50']:6.2f} {r['p95']:6.2f}")
    print("by script (ours@800):", {k: round(v, 3) for k, v in S["ours@800"]["by_script"].items()})
    print("by type   (ours@800):", {k: round(v, 3) for k, v in S["ours@800"]["by_type"].items()})
    print(f"memo hit p50/p95 {res['memo_p50']:.3f}/{res['memo_p95']:.3f} ms; cold namespace p50/p95 "
          f"{res['cold_p50']:.2f}/{res['cold_p95']:.2f} ms")
    print("ack routing:", S["ours@800"]["none_routed"], "/", S["ours@800"]["none_total"], "false skips:", S["ours@800"]["false_none"])


if __name__ == "__main__":
    {"keywords": gen_keywords, "maga": maga}[sys.argv[1]]()
