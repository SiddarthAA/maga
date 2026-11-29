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
import bench  # noqa: E402  (first: it puts server/ on sys.path for the context imports below)
from bench import CATS, DAY_S, JUDGE, OUT, READER, WORK, locomo_data, pct, qa_run  # noqa: E402

# isort: split
from context.embed import embedder  # noqa: E402
from context.engine import Engine, _describe  # noqa: E402

MEM0 = WORK / "mem0"
os.environ.setdefault("MEM0_TELEMETRY", "False")
os.environ.setdefault("MEM0_DIR", str(MEM0 / "home"))
WORKERS = int(os.environ.get("H2H_WORKERS", "5"))  # RAM/rate cap: one Mem0 instance (local qdrant) per worker
LOG = MEM0 / "ingest_log.json"


def mem0_for(name: str):
    from mem0 import Memory

    return Memory.from_config(
        {
            "llm": {"provider": "openai", "config": {"model": "gpt-5.4-mini"}},
            "embedder": {"provider": "openai", "config": {"model": "text-embedding-3-small"}},
            "vector_store": {
                "provider": "qdrant",
                "config": {"path": str(MEM0 / name), "collection_name": name, "embedding_model_dims": 1536, "on_disk": True},
            },
            "history_db_path": str(MEM0 / f"{name}.history.db"),
        }
    )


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
            msgs = [
                {
                    "role": "user",
                    "content": f"[{date}] {t['speaker']}: {t['text']}"
                    + (f" [shares a photo of {t['blip_caption']}]" if t.get("blip_caption") else ""),
                }
                for t in c[f"session_{si}"]
            ]
            for i in range(0, len(msgs), 12):  # Mem0 extracts per batch of messages
                for attempt in range(3):
                    try:
                        m.add(msgs[i : i + 12], user_id=f"c{ci}")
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
        for u in (
            members if w["kind"] in ("person", "relation", "doctor") or (w.get("meta") or {}).get("scope") == "household" else [w["user"]]
        ):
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
    text = "\n".join(f"- {x.get('memory')}" + (f" ({x.get('created_at', '')[:10]})" if x.get("created_at") else "") for x in res)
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
        for name, kw in (("maga", {}), ("vector@10", dict(channels=("dense",), profile=False, recent=0, route=False, priors=False, k=10))):
            eng.ns("locomo", f"c{ci}").memo.clear()
            embedder().query.cache_clear()
            p = eng.retrieve_sync("locomo", f"c{ci}", q["question"], 800 if name == "maga" else 10**6, now=now, log=False, **kw)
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
    res["locomo"]["full context"] = full | {
        "p50": 0.0,
        "p95": 0.0,
        "leaks": 0,
        "reused": "qa_e5.json (same 100 questions, reader and judge; the full history doesn't depend on the engine)",
    }
    household_qa(res)
    res["ingest"] = json.load(open(LOG)) if LOG.exists() else {}
    json.dump(res, open(OUT / "h2h.json", "w"), ensure_ascii=False, indent=1)
    write_md(res)


def household_qa(res=None):
    """The Maga household set for every system (also `h2h.py household`, which updates results/h2h.json in place)."""
    standalone = res is None
    if standalone:
        res = json.load(open(OUT / "h2h.json"))
    res["household"] = {}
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
        for name, kw, budget in (
            ("maga", {}, 800),
            ("vector@5", dict(channels=("dense",), profile=False, recent=0, route=False, priors=False, k=5), 10**6),
        ):
            p = heng.retrieve_sync(d["tenant"], u, q["q"], budget, now=now, log=False, **kw)
            hlat[name].append(p.ms)
            ctxs[name] = (p.render(), p.tokens)
        text, toks, ms, _ = _mem0_ctx(hm, q["q"], u, 10)
        hlat["mem0@10"].append(ms)
        ctxs["mem0@10"] = (text, toks)
        mine = [
            texts[w["key"]]
            for w in d["writes"]
            if w["user"] == u or w["kind"] in ("person", "relation", "doctor") or (w.get("meta") or {}).get("scope") == "household"
        ]
        ctxs["full context"] = ("\n".join(f"- {x}" for x in mine), sum(max(1, len(x) // 4) for x in mine))
        hlat["full context"].append(0.0)
        for name, (ctx, toks) in ctxs.items():
            if u in others and not asks_other:
                hleak[name] += sum(1 for w in others[u] if w.lower() in ctx.lower())
            hjobs[name].append((q["q"], gold, ctx, toks, today))
    for name, js in hjobs.items():
        r = qa_run("household " + name, js, workers=6)
        res["household"][name] = r | {"p50": pct(hlat[name], 50), "p95": pct(hlat[name], 95), "leaks": hleak[name]}
    if standalone:
        json.dump(res, open(OUT / "h2h.json", "w"), ensure_ascii=False, indent=1)
        write_md(res)


def extract_locomo():
    """Fair LoCoMo setup for our engine: the raw turns plus our own write-time extraction (gpt-5.4-mini, one call per
    12-turn batch: the same batching and about the same number of calls as Mem0's ingest)."""
    import shutil

    from context.extract import call

    data, pick = locomo_pick()
    src, dst = WORK / f"locomo_{bench.EMB}", WORK / (sys.argv[2] if len(sys.argv) > 2 else f"locomox_{bench.EMB}")
    shutil.rmtree(dst, ignore_errors=True)
    shutil.copytree(src, dst)
    eng = Engine(dst)
    eng.extract = False
    eng.log = False
    jobs = []
    for ci in sorted({ci for ci, _, _ in pick}):
        c = data[ci]["conversation"]
        who = f"{c['speaker_a']} and {c['speaker_b']}"
        for si in range(1, 100):
            if f"session_{si}" not in c:
                break
            ts = datetime.strptime(c[f"session_{si}_date_time"], "%I:%M %p on %d %B, %Y").timestamp()
            turns = [
                f"{t['speaker']}: {t['text']}" + (f" [shares a photo of {t['blip_caption']}]" if t.get("blip_caption") else "")
                for t in c[f"session_{si}"]
            ]
            jobs += [(ci, who, ts, "\n".join(turns[i : i + 12])) for i in range(0, len(turns), 12)]
    t0, n_facts, lock = time.time(), [0], threading.Lock()

    def one(job):
        ci, who, ts, text = job
        for attempt in range(3):
            try:
                out = call(who, "episode", text, ts, [])
                break
            except Exception:
                time.sleep(4 * (attempt + 1))
        else:
            return
        for f in out.get("facts") or []:
            meta = {k: f.get(k) for k in ("entities", "keywords", "valid_from", "valid_to", "importance")} | {
                "ts": ts,
                "src": "extract:locomo-session",
            }  # as the production write path tags them
            eng.write_sync("locomo", f"c{ci}", f["text"], f.get("kind") or "fact", meta)
            with lock:
                n_facts[0] += 1

    with ThreadPoolExecutor(WORKERS + 1) as ex:
        list(ex.map(one, jobs))
    info = {"calls": len(jobs), "facts": n_facts[0], "seconds": round(time.time() - t0, 1)}
    json.dump(info, open(dst.with_suffix(".info.json"), "w"))
    json.dump(info, open(WORK / "locomox_info.json", "w"))
    print("extracted", info)


def run_extract():
    """Answer accuracy for our engine on the extracted LoCoMo store; merged into results/h2h.json.
    `run-extract hybrid` scores the plain hybrid ranking (no Maga intent routing/priors, top-15) instead."""
    data, pick = locomo_pick()
    r7 = "r7" in sys.argv  # the round-7 production engine on the richer-extraction store
    eng = Engine(WORK / (f"locomox2_{bench.EMB}" if r7 else f"locomox_{bench.EMB}"))
    eng.extract = False
    eng.log = False
    hybrid = "hybrid" in sys.argv
    kw = dict(route=False, profile=False, recent=0, priors=False, k=15) if hybrid else {}
    jobs, lat = [], []
    for ci, q, last in pick:
        eng.ns("locomo", f"c{ci}").memo.clear()
        embedder().query.cache_clear()
        p = eng.retrieve_sync(
            "locomo", f"c{ci}", q["question"], 800 if not hybrid else 10**6, now=last.timestamp() + DAY_S, log=False, **kw
        )
        lat.append(p.ms)
        jobs.append((q["question"], str(q["answer"]), p.render(), p.tokens, last.strftime("%d %b %Y")))
    name = (
        "maga + extraction, hybrid top-15 (no routing)"
        if hybrid
        else "maga after round 7 (production retrieve, richer extraction)"
        if r7
        else "maga + write-time extraction"
    )
    r = qa_run("locomo " + name, jobs, workers=6)
    res = json.load(open(OUT / "h2h.json"))
    res["locomo"][name] = r | {"p50": pct(lat, 50), "p95": pct(lat, 95), "leaks": 0}
    res["locomox"] = json.load(open(WORK / "locomox_info.json"))
    json.dump(res, open(OUT / "h2h.json", "w"), ensure_ascii=False, indent=1)
    write_md(res)


# --- dev / held-out protocol: tune on conversations 0-3, report only on 4-9 -------------------------------------
DEV, HELD = range(0, 4), range(4, 10)


def split_questions(convs, per_cat: dict[int, int], seed: int = 1):
    data = locomo_data()
    pool = []
    for ci in convs:
        c = data[ci]["conversation"]
        last = max(datetime.strptime(c[k], "%I:%M %p on %d %B, %Y") for k in c if k.endswith("_date_time"))
        pool += [(ci, q, last) for q in data[ci]["qa"] if q.get("category") in CATS and "answer" in q]
    rnd = random.Random(seed)
    out = []
    for cat, n in per_cat.items():
        cand = [p for p in pool if p[1]["category"] == cat]
        out += rnd.sample(cand, min(n, len(cand)))
    return out


def eval_engine(store: str, qs, kw: dict, label: str, workers: int = 8):
    eng = Engine(WORK / store)
    eng.extract = False
    eng.log = False
    jobs, lat, cats = [], [], []
    for ci, q, last in qs:
        eng.ns("locomo", f"c{ci}").memo.clear()
        embedder().query.cache_clear()
        p = eng.retrieve_sync(
            "locomo",
            f"c{ci}",
            q["question"],
            kw.get("budget", 800),
            now=last.timestamp() + DAY_S,
            log=False,
            **{k: v for k, v in kw.items() if k != "budget"},
        )
        lat.append(p.ms)
        cats.append(CATS[q["category"]])
        jobs.append((q["question"], str(q["answer"]), p.render(), p.tokens, last.strftime("%d %b %Y")))
    return _summ(qa_run(label, jobs, workers=workers), cats, lat)


def eval_mem0(qs, label="mem0@10", workers: int = 8):
    jobs, lat, cats, leaks = [], [], [], 0
    mems = {}
    for ci, q, last in qs:
        m = mems.get(ci) or mems.setdefault(ci, mem0_for(f"c{ci}"))
        text, toks, ms, lk = _mem0_ctx(m, q["question"], f"c{ci}", 10)
        lat.append(ms)
        leaks += lk
        cats.append(CATS[q["category"]])
        jobs.append((q["question"], str(q["answer"]), text, toks, last.strftime("%d %b %Y")))
    return _summ(qa_run(label, jobs, workers=workers), cats, lat) | {"leaks": leaks}


def _summ(r, cats, lat):
    by = {c: st.mean(row["correct"] for row, k in zip(r["rows"], cats) if k == c) for c in sorted(set(cats))}
    print("   by category:", {k: round(v, 3) for k, v in by.items()}, f"p50 {pct(lat, 50):.1f} ms", flush=True)
    return r | {"by_cat": by, "p50": pct(lat, 50), "p95": pct(lat, 95), "leaks": r.get("leaks", 0)}


def dev():
    """`h2h.py dev <label> '<json retrieve kwargs>' [store]`: one config on the dev questions (conversations 0-3).
    label 'mem0' scores Mem0 on the same questions."""
    label, kw = sys.argv[2], json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}
    store = sys.argv[4] if len(sys.argv) > 4 else f"locomox_{bench.EMB}"
    qs = split_questions(DEV, {1: 40, 2: 40, 3: 32, 4: 48})
    r = eval_mem0(qs, "dev mem0@10") if label == "mem0" else eval_engine(store, qs, kw, "dev " + label)
    path = OUT / "h2h_dev.json"
    allr = json.load(open(path)) if path.exists() else {}
    allr[label] = {k: v for k, v in r.items() if k != "rows"} | {"kw": kw, "store": store}
    json.dump(allr, open(path, "w"), indent=1)


def heldout():
    """The report: >=300 stratified held-out questions (conversations 4-9), production path vs Mem0 vs vector."""
    qs = split_questions(HELD, {1: 80, 2: 80, 3: 64, 4: 96})
    res = {"n": len(qs), "convs": list(HELD), "reader": READER, "judge": JUDGE, "systems": {}}
    S = res["systems"]
    store = sys.argv[2] if len(sys.argv) > 2 else f"locomox2_{bench.EMB}"
    S["maga (production retrieve)"] = eval_engine(store, qs, {}, "held maga")
    S["mem0@10"] = eval_mem0(qs, "held mem0@10")
    S["vector@10"] = eval_engine(
        store, qs, dict(channels=("dense",), profile=False, recent=0, route=False, priors=False, k=10), "held vector@10"
    )
    res["store"] = store
    for v in S.values():
        v.pop("rows", None)
    json.dump(res, open(OUT / "h2h_heldout.json", "w"), indent=1)
    print(json.dumps({k: (round(v["accuracy"], 3), round(v["tokens"]), round(v["p50"], 1)) for k, v in S.items()}))


def round7_section() -> list[str]:
    """Round 7: try to beat Mem0 on LoCoMo honestly (dev conversations 0-3 for tuning, 4-9 held out)."""
    H = json.load(open(OUT / "h2h_heldout.json"))
    D = json.load(open(OUT / "h2h_dev.json"))
    S = H["systems"]
    cats = ["single-hop", "multi-hop", "temporal", "open-domain"]
    L = [
        "",
        "## Round 7: can we beat Mem0 on LoCoMo? (held-out protocol)",
        "",
        f"Tuning used only LoCoMo conversations 0-3 (160 stratified dev questions). The report below is "
        f"**{H['n']} stratified questions from conversations 4-9**, which were never looked at while tuning. Mem0 was "
        "re-run on exactly these questions. Reader gpt-5.4-mini, judge gpt-5.5, for every system. 'maga' is the "
        "engine's **production** `retrieve()` (what Maga calls, default arguments, budget 800) over the store our "
        "production write path builds (raw turns + the background gpt-5.4-mini extraction, one call per 12 turns: "
        "625 calls for LoCoMo-10, the same as Mem0's 625 add calls).",
        "",
        "### Held-out result",
        "",
        "| system | accuracy | " + " | ".join(cats) + " | tokens / query | retrieval p50 ms | network at read time |",
        "|---|---|" + "---|" * len(cats) + "---|---|---|",
    ]
    for name, r in S.items():
        L.append(
            f"| {name} | **{r['accuracy']:.1%}** | "
            + " | ".join(f"{r['by_cat'].get(c, 0):.2f}" for c in cats)
            + f" | {r['tokens']:.0f} | {r['p50']:.1f} | {'yes (embedding API)' if 'mem0' in name else 'no'} |"
        )
    m, o = S["mem0@10"], S["maga (production retrieve)"]
    L += [
        "",
        f"**Result: we did not beat Mem0.** On the held-out set Mem0 leads by {100 * (m['accuracy'] - o['accuracy']):.0f} "
        f"points ({m['accuracy']:.1%} vs {o['accuracy']:.1%}). It is ahead in every category, most on temporal and "
        f"multi-hop. We are {o['p50']:.0f} ms vs {m['p50']:.0f} ms at read time with no network call, and beat plain "
        f"vector search by {100 * (o['accuracy'] - S['vector@10']['accuracy']):.0f} points. On the original 100-question "
        "set the production engine went from 38% to 49% (Mem0 57%, full context 52%).",
        "",
        "Targets: LoCoMo held-out > Mem0 **missed**; household >= 92% with 0 leaks **met** (see the household "
        "table); retrieval p50 <= 50 ms with no network at read time **met**; write-time LLM calls <= Mem0's **met** "
        "(625 vs Mem0's 625 add calls, each at least one LLM call).",
        "",
        "### What changed (dev accuracy, one step at a time; n=160, noise about +-4 points)",
        "",
        "| step | dev accuracy | " + " | ".join(cats) + " | tokens |",
        "|---|---|" + "---|" * len(cats) + "---|",
    ]
    steps = [
        ("A0 production (routed)", "before: the round-6 production pack"),
        ("B5 + past events not penalized", "open questions use hybrid top-k; recency only on recency cues; past events not penalised"),
        (
            "C5 C4 + profile = curated rows only",
            "+ year-aware dates ('in July 2022'), the year on dated items, the always-on profile from curated rows only",
        ),
        (
            "E1 C5 + richer extraction (up to 10 facts per call)",
            "+ richer write-time extraction (up to 10 facts per call, same call count)",
        ),
        (
            "F1 production defaults (E6 baked in)",
            "+ top 35 by fused rank, entity/graph expansion x1.5, extracted facts x1.3 (production defaults)",
        ),
        ("mem0", "Mem0 on the same dev questions"),
    ]
    for key, label in steps:
        if key in D:
            r = D[key]
            L.append(
                f"| {label} | {r['accuracy']:.1%} | " + " | ".join(f"{r['by_cat'].get(c, 0):.2f}" for c in cats) + f" | {r['tokens']:.0f} |"
            )
    L += [
        "",
        "Tried and dropped on dev: turning all priors off (-7), a date boost for 'when' questions (no gain), "
        "channel re-weighting beyond entity/graph (within noise). A local cross-encoder reranker (ms-marco-MiniLM-L-6 "
        "int8) took 58 ms for 30 pairs on this CPU, over the 50 ms read budget, so it was not added.",
        "",
        "Why Mem0 still leads (our reading, not measured): its extraction rewrites every exchange into memories with "
        "resolved absolute dates and consolidates updates across sessions, so temporal and multi-hop questions "
        "find one clean sentence. Our store keeps raw turns plus extracted facts, and the reader has to do more "
        "of the joining. Dev (53%) and held-out (45%) also differ by more than the noise, so some of the dev gains "
        "did not transfer.",
        "",
        "Production impact on Maga (all unchanged or better): household 92% answer accuracy with 0 leaks, "
        "relations 12/12, adversarial 23/23, Maga-CM recall 0.99 at budget 800 (now ~560 tokens, up from ~430), "
        "episodic 1.00.",
        "",
        "---",
        "",
        "## Earlier rounds (100-question LoCoMo sample, all conversations)",
    ]
    return L


PRICE_IN = float(os.environ.get("H2H_PRICE_IN", "0.40"))  # $/1M input tokens for the answer model (assumption, see md)
PRICE_OUT = float(os.environ.get("H2H_PRICE_OUT", "1.60"))  # $/1M output tokens (assumption)
CALL_IN, CALL_OUT = 1000, 300  # rough tokens per write-time extraction call (12 turns + instructions in, facts out)
TURNS = 5882  # LoCoMo-10 turns ingested


def write_cost(name, res):
    """(LLM calls per 1k turns, est. $ per 1k turns) at write time."""
    if name.startswith("mem0"):
        calls = sum(v.get("add_calls", 0) for v in res.get("ingest", {}).get("locomo", {}).values())
    elif "extraction" in name:
        calls = res.get("locomox", {}).get("calls", 0)
    else:
        return 0.0, 0.0
    per_k = calls * 1000 / TURNS
    return per_k, per_k * (CALL_IN * PRICE_IN + CALL_OUT * PRICE_OUT) / 1e6


def write_md(res):
    def cost(r):  # answer-model input per 1k queries: retrieved context + ~150 tokens of prompt and question
        return (r["tokens"] + 150) * 1000 * PRICE_IN / 1e6

    L = [
        "# Head-to-head: Maga's context engine vs Mem0, vector RAG and full context",
        "",
        f"Same answer model ({res['reader']}, reasoning off) and the same judge ({res['judge']}, CORRECT/WRONG) for "
        "every system. Retrieval latency is measured on this laptop (CPU, under load from the other agents); Mem0's "
        "search includes its OpenAI embedding call, ours is local. Generated by `bench/context/h2h.py`.",
        "",
    ]
    for key, title in (
        ("locomo", "LoCoMo-10, 100 stratified questions (25 per category), raw conversation turns"),
        ("household", "Maga household (Amma, Appa, guardian Siddarth), 26 questions asked as each member"),
    ):
        L += [
            f"## {title}",
            "",
            "| system | answer accuracy | tokens / query | retrieval p50 ms | p95 ms | "
            "read $ / 1k queries* | write-time LLM calls / 1k turns | write $ / 1k turns** | cross-user leaks |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        for name, r in res[key].items():
            wc, wd = write_cost(name, res) if key == "locomo" else (None, None)
            wcs = "n/a" if wc is None else ("0" if not wc else f"{'>=' if name.startswith('mem0') else ''}{wc:.0f}")
            wds = "n/a" if wd is None else ("$0" if not wd else f"~${wd:.3f}")
            L.append(
                f"| {name} | **{r['accuracy']:.0%}** | {r['tokens']:,.0f} | {r['p50']:.1f} | {r['p95']:.1f} | "
                f"${cost(r):.3f} | {wcs} | {wds} | {r['leaks']} |"
            )
        L.append("")
    ing = res.get("ingest", {})
    calls = sum(v.get("add_calls", 0) for v in ing.get("locomo", {}).values())
    L += [
        "## Write side",
        "",
        f"- Mem0 ingest: {calls} `add` calls for the LoCoMo conversations in the sample (each one or more "
        "gpt-5.4-mini calls plus OpenAI embeddings), "
        f"{sum(v.get('seconds', 0) for v in ing.get('locomo', {}).values()) / 60:.0f} worker-minutes; household "
        f"{ing.get('household', {}).get('add_calls', 0)} calls.",
        "- Maga's engine ('maga' rows) stores the raw turns with local embeddings and no LLM at write time. "
        + (
            f"The 'maga + write-time extraction' row adds our own background extraction on the same 12-turn batches: "
            f"{res['locomox']['calls']} gpt-5.4-mini calls, {res['locomox']['facts']} facts, "
            f"{res['locomox']['seconds'] / 60:.0f} min with 6 threads."
            if res.get("locomox")
            else ""
        ),
        "",
        "## Notes (read before quoting)",
        "",
        "- *Read $ scales with tokens per query; Mem0 also pays one OpenAI embedding call per search (network, "
        "most of its ~350 ms); ours embeds locally. **Write $ is where the systems differ most: see the two "
        "write columns.",
        "- Full context on LoCoMo is reused from `results/qa_e5.json` (same 100 questions, same reader and judge).",
        "- **How this squares with 'LoCoMo 0.635 vs 0.578':** that is a different metric on a different set: "
        "*evidence recall* (the share of gold evidence turns that made it into the pack) over all 1,536 questions, "
        "where our default pack (0.635, ~570 tokens) beats vector top-10 (0.578) on the same embedder "
        "(`results/RESULTS.md`). This page is *answer accuracy* on a 100-question sample with an LLM reader and judge. "
        "Getting the evidence into the pack is necessary but not sufficient: on raw turns our pack also carries "
        "routing extras (recent conversations, a 650-token conversational cap) that crowd LoCoMo's questions, and "
        "with n=100 the judge noise is about +-5 points (vector top-10 scored 40% in the earlier run and 44% here with "
        "the same pack). The earlier answer-accuracy run of our engine on these same 100 questions, before intent "
        "routing, was 45% (`results/qa_e5.json`).",
        f"- **Cost assumptions:** read $ = answer-model input at an assumed ${PRICE_IN}/1M tokens; write $ assumes "
        f"~{CALL_IN} input + {CALL_OUT} output tokens per extraction call at ${PRICE_IN}/${PRICE_OUT} per 1M (set "
        "H2H_PRICE_IN / H2H_PRICE_OUT to the list prices). Mem0's count is add() calls, each at least one LLM call "
        "plus embedding calls, so it is a floor.",
        "- **Graph-memory baseline (Graphiti/Zep): not run.** It needs Neo4j or FalkorDB in Docker plus several LLM "
        "calls per episode to build the graph; ingesting the LoCoMo conversations didn't fit the 75-minute box on a "
        "16 GB machine shared with five other agents. Published numbers (different readers) are in "
        "`docs/research/context-engines.md`.",
        "- The 'hybrid top-15 (no routing)' row was run after seeing the routed result: one extra configuration of "
        "the same engine (no Maga intent routing, no recency priors, the top 15 by fused rank), not tuned on these "
        "questions. Maga's routing is built for an elder's assistant (calls, medicines, today), and on open-domain "
        "chat it costs accuracy; the plain hybrid engine is what a LoCoMo-style tenant would use.",
        "- LongMemEval: not run (time box).",
        "- Mem0 ran as `mem0ai` 2.2.1 without its optional extras: `[extras]` (fastembed BM25 keyword search) and "
        "`[nlp]` (spaCy lemmas) weren't installed, so its search here is semantic + its built-in signals only. "
        "Its hosted platform reports higher LoCoMo numbers at ~7k tokens per query; this is the open-source "
        "library on our machine.",
        "- Leaks: our engine and the vector baseline read only the asker's own file (plus the family file); Mem0 "
        "is filtered by user_id; we count any returned item from another user, and in the household set any "
        "mention of the other elder's medicines when the question doesn't name them.",
        "- LoCoMo memories for our engine are raw turns (no extraction); Mem0 extracts facts with an LLM at write "
        "time, which is its design.",
    ]
    L = round7_section() + L[1:] if (OUT / "h2h_heldout.json").exists() else L
    if (OUT / "h2h_heldout.json").exists():
        L = ["# Head-to-head: Maga's context engine vs Mem0, vector RAG and full context", ""] + L
    (HERE / "HEAD2HEAD.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))
    lo, hh = res["locomo"], res["household"]
    hy = lo.get("maga + extraction, hybrid top-15 (no routing)")
    para = (
        f"**Head-to-head** (`bench/context/HEAD2HEAD.md`; same gpt-5.4-mini reader and gpt-5.5 judge for all). "
        f"On LoCoMo (100 stratified questions), **Mem0 wins on answer accuracy**: {lo['mem0@10']['accuracy']:.0%} "
        f"with {lo['mem0@10']['tokens']:.0f} tokens, {lo['mem0@10']['p50']:.0f} ms retrieval and 625 LLM calls at "
        f"write time. Full context gets {lo['full context']['accuracy']:.0%} with {lo['full context']['tokens']:,.0f} "
        "tokens"
        + (
            f"; our engine with the same write-time call budget and plain hybrid ranking gets {hy['accuracy']:.0%} with "
            f"{hy['tokens']:.0f} tokens and {hy['p50']:.0f} ms"
            if hy
            else ""
        )
        + f"; Maga's intent-routed pack, tuned for an elder's assistant, gets {lo['maga']['accuracy']:.0%} on raw "
        f"turns and vector top-10 {lo['vector@10']['accuracy']:.0%}. On the Maga household "
        f"set: Maga {hh['maga']['accuracy']:.0%} ({hh['maga']['tokens']:.0f} tokens, {hh['maga']['leaks']} leaks), "
        f"Mem0 {hh['mem0@10']['accuracy']:.0%} ({hh['mem0@10']['leaks']} leaks), vector {hh['vector@5']['accuracy']:.0%}, "
        f"full context {hh['full context']['accuracy']:.0%} ({hh['full context']['tokens']:.0f} tokens). "
        "Graphiti/Zep was not run (it needs a graph database plus several LLM calls per episode; it didn't fit the "
        "time box on a shared 16 GB machine)."
    )
    if (OUT / "h2h_heldout.json").exists():
        HS = json.load(open(OUT / "h2h_heldout.json"))["systems"]
        para += (
            f" **Round 7 (held-out protocol: tuned on conversations 0-3, reported on 320 questions from 4-9):** the "
            f"production retrieve reaches {HS['maga (production retrieve)']['accuracy']:.0%} vs Mem0 "
            f"{HS['mem0@10']['accuracy']:.0%} and vector {HS['vector@10']['accuracy']:.0%}, so Mem0 still leads by "
            "about 10 points on LoCoMo; we keep the household lead (92%, 0 leaks), 12 ms local reads, and the same "
            "write-time call budget."
        )
    cp = HERE.parents[1] / "docs/research/context.md"
    txt = cp.read_text()
    start, end = "<!-- h2h -->", "<!-- /h2h -->"
    block = f"{start}\n{para}\n{end}"
    if start in txt:
        txt = txt[: txt.index(start)] + block + txt[txt.index(end) + len(end) :]
    else:
        txt = txt.replace("## Headline numbers", block + "\n\n## Headline numbers", 1)
    cp.write_text(txt)


if __name__ == "__main__":
    {
        "ingest": ingest,
        "run": run,
        "extract": extract_locomo,
        "run-extract": run_extract,
        "dev": dev,
        "heldout": heldout,
        "household": lambda: household_qa(),
        "md": lambda: write_md(json.load(open(OUT / "h2h.json"))),
    }[sys.argv[1]]()
