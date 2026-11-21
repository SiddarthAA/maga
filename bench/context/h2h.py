"""Head-to-head: Maga's engine vs Mem0 (open-source mem0ai 2.x, OpenAI models) vs plain vector RAG (same embedder,
top-k) vs full context. Same answer model (gpt-5.4-mini) and the same judge (gpt-5.5) for every system. Run from server/:

    uv run --with mem0ai --env-file ../.env python ../bench/context/h2h.py ingest   # LoCoMo + household into Mem0 (LLM calls)
    uv run --with mem0ai --env-file ../.env python ../bench/context/h2h.py run      # retrieve, answer, judge -> HEAD2HEAD.md

Needs bench.py locomo (our LoCoMo store) and household data first. Mem0 stores live in server/data/bench/mem0/.
"""
from __future__ import annotations

import json
import os
import random
import statistics as st
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bench  # noqa: E402
from bench import CATS, DAY_S, JUDGE, OUT, READER, WORK, locomo_data, pct, qa_run  # noqa: E402

from context.embed import embedder  # noqa: E402
from context.engine import Engine, _describe  # noqa: E402

MEM0 = WORK / "mem0"
os.environ.setdefault("MEM0_TELEMETRY", "False")
os.environ.setdefault("MEM0_DIR", str(MEM0 / "home"))
WORKERS = int(os.environ.get("H2H_WORKERS", "5"))  # RAM/rate cap: one Mem0 instance (local qdrant) per worker
LOG = MEM0 / "ingest_log.json"


def mem0_for(name: str):
    from mem0 import Memory
    return Memory.from_config({
        "llm": {"provider": "openai", "config": {"model": "gpt-5.4-mini"}},
        "embedder": {"provider": "openai", "config": {"model": "text-embedding-3-small"}},
        "vector_store": {"provider": "qdrant", "config": {"path": str(MEM0 / name), "collection_name": name,
                                                          "embedding_model_dims": 1536, "on_disk": True}},
        "history_db_path": str(MEM0 / f"{name}.history.db")})


def locomo_pick():
    """The same stratified 100 questions (25 per category, seed 0) as bench.py qa."""
    data = locomo_data()
    pool = []
    for ci, sample in enumerate(data):
        c = sample["conversation"]
        last = max(datetime.strptime(c[k], "%I:%M %p on %d %B, %Y") for k in c if k.endswith("_date_time"))
        pool += [(ci, q, last) for q in sample["qa"] if q.get("category") in CATS and "answer" in q]
    rnd = random.Random(0)
    return data, [x for cat in CATS for x in rnd.sample([p for p in pool if p[1]["category"] == cat], 25)]


def ingest():
    MEM0.mkdir(parents=True, exist_ok=True)
    data, pick = locomo_pick()
    need = sorted({ci for ci, _, _ in pick})
    log = {"locomo": {}, "household": {}}
    lock = threading.Lock()

    def one_conv(ci):
        c = data[ci]["conversation"]
        m = mem0_for(f"c{ci}")
        calls, t0 = 0, time.time()
        for si in range(1, 100):
            if f"session_{si}" not in c:
                break
            date = c[f"session_{si}_date_time"]
            msgs = [{"role": "user", "content": f"[{date}] {t['speaker']}: {t['text']}"
                     + (f" [shares a photo of {t['blip_caption']}]" if t.get("blip_caption") else "")}
                    for t in c[f"session_{si}"]]
            for i in range(0, len(msgs), 12):  # Mem0 extracts per batch of messages
                for attempt in range(3):
                    try:
                        m.add(msgs[i:i + 12], user_id=f"c{ci}")
                        break
                    except Exception as e:  # rate limits / transient
                        time.sleep(5 * (attempt + 1))
                        if attempt == 2:
                            print("add failed", ci, si, repr(e)[:120], flush=True)
                calls += 1
        with lock:
            log["locomo"][ci] = {"add_calls": calls, "seconds": round(time.time() - t0, 1)}
        print(f"mem0 ingested conversation c{ci}: {calls} add calls in {time.time() - t0:.0f}s", flush=True)

    if len(sys.argv) > 2:  # child process: one conversation (Mem0's local stores don't share well across threads)
        one_conv(int(sys.argv[2]))
        json.dump(log["locomo"], open(MEM0 / f"log_c{sys.argv[2]}.json", "w"))
        return
    import subprocess
    procs, todo = [], list(need)
    while todo or procs:
        while todo and len(procs) < WORKERS:
            ci = todo.pop(0)  # each child gets its own Mem0 home: its local migrations store can't be shared
            env = os.environ | {"MEM0_DIR": str(MEM0 / f"home_c{ci}"), "MEM0_TELEMETRY": "False"}
            procs.append(subprocess.Popen([sys.executable, __file__, "ingest", str(ci)], env=env))
        time.sleep(2)
        procs = [p for p in procs if p.poll() is None]
    for f in MEM0.glob("log_c*.json"):
        log["locomo"] |= json.load(open(f))
    # household: Mem0 has no shared family scope, so shared kinds go to every member's memory
    d = json.load(open(HERE / "data/household.json"))
    m, t0, calls = mem0_for("household"), time.time(), 0
    members = [x["user"] for x in d["members"]]
    for w in d["writes"]:
        text = w.get("text") or _describe(w["user"], w["kind"], dict(w.get("meta") or {}))
        for u in (members if w["kind"] in ("person", "relation", "doctor") or (w.get("meta") or {}).get("scope") == "household"
                  else [w["user"]]):
            m.add([{"role": "user", "content": text}], user_id=u)
            calls += 1
    log["household"] = {"add_calls": calls, "seconds": round(time.time() - t0, 1)}
    json.dump(log, open(LOG, "w"), indent=1)
    print("ingest done", json.dumps(log)[:300])


def _mem0_ctx(m, q, user, limit):
    t = time.perf_counter()
    r = m.search(q, filters={"user_id": user}, limit=limit)
    ms = (time.perf_counter() - t) * 1000
    res = r.get("results", r) if isinstance(r, dict) else r
    text = "\n".join(f"- {x.get('memory')}" + (f" ({x.get('created_at', '')[:10]})" if x.get("created_at") else "")
                     for x in res)
    leaks = sum(1 for x in res if x.get("user_id") not in (None, user))
    return text, max(1, len(text) // 4), ms, leaks


def run():
    data, pick = locomo_pick()
    eng = Engine(WORK / f"locomo_{bench.EMB}")
    eng.extract = False
    eng.log = False
    prev = json.load(open(OUT / f"qa_{bench.EMB}.json"))
    res = {"reader": READER, "judge": JUDGE, "locomo": {}, "household": {}}
    # --- LoCoMo
    jobs = {"maga": [], "vector@10": [], "mem0@10": []}
    lat = {k: [] for k in jobs}
    leaks = {k: 0 for k in jobs}
    mems = {ci: mem0_for(f"c{ci}") for ci in sorted({ci for ci, _, _ in pick})}
    for ci, q, last in pick:
        now = last.timestamp() + DAY_S
        day = last.strftime("%d %b %Y")
        for name, kw in (("maga", {}), ("vector@10", dict(channels=("dense",), profile=False, recent=0, route=False,
                                                           priors=False, k=10))):
            eng.ns("locomo", f"c{ci}").memo.clear()
            embedder().query.cache_clear()
            p = eng.retrieve_sync("locomo", f"c{ci}", q["question"], 800 if name == "maga" else 10**6, now=now,
                                  log=False, **kw)
            lat[name].append(p.ms)
            jobs[name].append((q["question"], str(q["answer"]), p.render(), p.tokens, day))
        text, toks, ms, lk = _mem0_ctx(mems[ci], q["question"], f"c{ci}", 10)
        lat["mem0@10"].append(ms)
        leaks["mem0@10"] += lk
        jobs["mem0@10"].append((q["question"], str(q["answer"]), text, toks, day))
    for name, js in jobs.items():
        r = qa_run("locomo " + name, js, workers=6)
        r |= {"p50": pct(lat[name], 50), "p95": pct(lat[name], 95), "leaks": leaks[name]}
        res["locomo"][name] = r
    full = prev["locomo"]["full"]
    res["locomo"]["full context"] = full | {"p50": 0.0, "p95": 0.0, "leaks": 0, "reused": "qa_e5.json (same 100 "
                                            "questions, reader and judge; the full history doesn't depend on the engine)"}
    # --- household (Maga's own set): asked as each member
    d = json.load(open(HERE / "data/household.json"))
    texts = {w["key"]: w.get("text") or _describe(w["user"], w["kind"], dict(w.get("meta") or {})) for w in d["writes"]}
    heng = Engine(WORK / f"household_{bench.EMB}")
    heng.extract = False
    heng.log = False
    if not heng.household_of(d["tenant"], "amma")[0]:
        bench.household()  # rebuild the household store
        heng = Engine(WORK / f"household_{bench.EMB}")
        heng.log = False
    hm = mem0_for("household")
    now = datetime.fromisoformat(d["now"]).timestamp()
    today = datetime.fromtimestamp(now).strftime("%a %d %b %Y")
    others = {"amma": ["Atorvastatin", "Telmisartan", "cholesterol"], "appa": ["Metformin", "Amlodipine", "diabetes"]}
    names = {"amma": ["appa", "husband"], "appa": ["amma", "wife"]}
    hjobs = {"maga": [], "vector@5": [], "mem0@10": [], "full context": []}
    hlat = {k: [] for k in hjobs}
    hleak = {k: 0 for k in hjobs}
    for q in d["questions"]:
        if not q["gold"]:
            continue
        gold = " ".join(texts[g] for g in q["gold"])
        u = q["user"]
        asks_other = any(n in q["q"].lower() for n in names.get(u, []))
        ctxs = {}
        for name, kw, budget in (("maga", {}, 800), ("vector@5", dict(channels=("dense",), profile=False, recent=0,
                                                                     route=False, priors=False, k=5), 10**6)):
            p = heng.retrieve_sync(d["tenant"], u, q["q"], budget, now=now, log=False, **kw)
            hlat[name].append(p.ms)
            ctxs[name] = (p.render(), p.tokens)
        text, toks, ms, _ = _mem0_ctx(hm, q["q"], u, 10)
        hlat["mem0@10"].append(ms)
        ctxs["mem0@10"] = (text, toks)
        mine = [texts[w["key"]] for w in d["writes"] if w["user"] == u or w["kind"] in ("person", "relation", "doctor")
                or (w.get("meta") or {}).get("scope") == "household"]
        ctxs["full context"] = ("\n".join(f"- {x}" for x in mine), sum(max(1, len(x) // 4) for x in mine))
        hlat["full context"].append(0.0)
        for name, (ctx, toks) in ctxs.items():
            if u in others and not asks_other:
                hleak[name] += sum(1 for w in others[u] if w.lower() in ctx.lower())
            hjobs[name].append((q["q"], gold, ctx, toks, today))
    for name, js in hjobs.items():
        r = qa_run("household " + name, js, workers=6)
        res["household"][name] = r | {"p50": pct(hlat[name], 50), "p95": pct(hlat[name], 95), "leaks": hleak[name]}
    res["ingest"] = json.load(open(LOG)) if LOG.exists() else {}
    json.dump(res, open(OUT / "h2h.json", "w"), ensure_ascii=False, indent=1)
    write_md(res)


PRICE_IN = float(os.environ.get("H2H_PRICE_IN", "0.40"))  # $/1M input tokens for the answer model (assumption, see md)


def write_md(res):
    def cost(r):  # answer-model input per 1k queries: retrieved context + ~150 tokens of prompt and question
        return (r["tokens"] + 150) * 1000 * PRICE_IN / 1e6

    L = ["# Head-to-head: Maga's context engine vs Mem0, vector RAG and full context", "",
         f"Same answer model ({res['reader']}, reasoning off) and the same judge ({res['judge']}, CORRECT/WRONG) for "
         "every system. Retrieval latency is measured on this laptop (CPU, under load from the other agents); Mem0's "
         "search includes its OpenAI embedding call, ours is local. Generated by `bench/context/h2h.py`.", ""]
    for key, title in (("locomo", "LoCoMo-10, 100 stratified questions (25 per category), raw conversation turns"),
                       ("household", "Maga household (Amma, Appa, guardian Siddarth), 26 questions asked as each member")):
        L += [f"## {title}", "", "| system | answer accuracy | tokens / query | retrieval p50 ms | p95 ms | "
              f"answer-model input $ / 1k queries* | cross-user leaks |", "|---|---|---|---|---|---|---|"]
        for name, r in res[key].items():
            L.append(f"| {name} | **{r['accuracy']:.0%}** | {r['tokens']:,.0f} | {r['p50']:.1f} | {r['p95']:.1f} | "
                     f"${cost(r):.3f} | {r['leaks']} |")
        L.append("")
    ing = res.get("ingest", {})
    calls = sum(v.get("add_calls", 0) for v in ing.get("locomo", {}).values())
    L += ["## Write side", "",
          f"- Mem0 ingest: {calls} `add` calls for the LoCoMo conversations in the sample (each one or more "
          "gpt-5.4-mini calls plus OpenAI embeddings), "
          f"{sum(v.get('seconds', 0) for v in ing.get('locomo', {}).values()) / 60:.0f} worker-minutes; household "
          f"{ing.get('household', {}).get('add_calls', 0)} calls.",
          "- Maga's engine here stores the raw turns with local embeddings (no LLM at write time for this run; live, "
          "one background gpt-5.4-mini call per conversation adds keywords, facts and events).", "",
          "## Notes (read before quoting)", "",
          f"- *Cost column = answer-model input only, at an assumed ${PRICE_IN}/1M input tokens for gpt-5.4-mini "
          "(set H2H_PRICE_IN to the list price); it scales with tokens per query. Mem0 also pays an embedding call "
          "per search and LLM calls per write; ours pays nothing per search.",
          "- Full context on LoCoMo is reused from `results/qa_e5.json` (same 100 questions, same reader and judge).",
          "- The earlier 'LoCoMo 0.635' is a different metric: evidence recall at budget 800 over all 1,536 questions "
          "(the share of gold evidence turns that made it into the pack), against vector top-10 0.578 and BM25 "
          "top-10 0.558 on the same embedder (`results/RESULTS.md`). This page reports answer accuracy.",
          "- **Graph-memory baseline (Graphiti/Zep): not run.** It needs Neo4j or FalkorDB in Docker plus several LLM "
          "calls per episode to build the graph; ingesting the LoCoMo conversations didn't fit the 75-minute box on a "
          "16 GB machine shared with five other agents. Published numbers (different readers) are in "
          "`context/research/context-engines.md`.",
          "- LongMemEval: not run (time box).",
          "- Mem0 ran as `mem0ai` 2.2.1 without its optional extras: `[extras]` (fastembed BM25 keyword search) and "
          "`[nlp]` (spaCy lemmas) weren't installed, so its search here is semantic + its built-in signals only. "
          "Its hosted platform reports higher LoCoMo numbers at ~7k tokens per query; this is the open-source "
          "library on our machine.",
          "- Leaks: our engine and the vector baseline read only the asker's own file (plus the family file); Mem0 "
          "is filtered by user_id; we count any returned item from another user, and in the household set any "
          "mention of the other elder's medicines when the question doesn't name them.",
          "- LoCoMo memories for our engine are raw turns (no extraction); Mem0 extracts facts with an LLM at write "
          "time, which is its design."]
    (HERE / "HEAD2HEAD.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))
    lo, hh = res["locomo"], res["household"]
    para = (f"**Head-to-head** (`bench/context/HEAD2HEAD.md`; same gpt-5.4-mini reader and gpt-5.5 judge for all). "
            f"On LoCoMo (100 stratified questions) answer accuracy is Maga {lo['maga']['accuracy']:.0%} with "
            f"{lo['maga']['tokens']:.0f} tokens and {lo['maga']['p50']:.0f} ms retrieval, Mem0 "
            f"{lo['mem0@10']['accuracy']:.0%} with {lo['mem0@10']['tokens']:.0f} tokens and {lo['mem0@10']['p50']:.0f} ms "
            f"(plus LLM calls on every write), vector top-10 {lo['vector@10']['accuracy']:.0%}, and full context "
            f"{lo['full context']['accuracy']:.0%} with {lo['full context']['tokens']:,.0f} tokens. On the Maga household "
            f"set: Maga {hh['maga']['accuracy']:.0%} ({hh['maga']['tokens']:.0f} tokens, {hh['maga']['leaks']} leaks), "
            f"Mem0 {hh['mem0@10']['accuracy']:.0%} ({hh['mem0@10']['leaks']} leaks), vector {hh['vector@5']['accuracy']:.0%}, "
            f"full context {hh['full context']['accuracy']:.0%} ({hh['full context']['tokens']:.0f} tokens). "
            "Graphiti/Zep was not run (it needs a graph database plus several LLM calls per episode; it didn't fit the "
            "time box on a shared 16 GB machine).")
    cp = HERE.parents[1] / "context/research/context.md"
    txt = cp.read_text()
    start, end = "<!-- h2h -->", "<!-- /h2h -->"
    block = f"{start}\n{para}\n{end}"
    if start in txt:
        txt = txt[:txt.index(start)] + block + txt[txt.index(end) + len(end):]
    else:
        txt = txt.replace("## Headline numbers", block + "\n\n## Headline numbers", 1)
    cp.write_text(txt)


if __name__ == "__main__":
    {"ingest": ingest, "run": run, "md": lambda: write_md(json.load(open(OUT / "h2h.json")))}[sys.argv[1]]()
