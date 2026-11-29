"""Guard precision/recall on Indian scam SMS: rules only vs rules + fast LLM (the notification path).

Data: Ridham115/indian-scam-sms-synthetic-audited (CC-BY-4.0, 1,580 rows, scam/safe with hard negatives),
downloaded once to server/data/guard_eval/.
    cd server && uv run --env-file ../.env python -m brain.guard_eval [n_llm_sample=400] [holdout|holdout2]
Also scores our benign set (brain/data/benign_notifications.jsonl): the false-positive rate on real everyday messages.
Rules run on every row; the LLM path runs on a fixed stratified sample (half scam, half safe). The LLM prompt was tuned
on the default sample's misses, so `holdout` scores a fresh sample of rows outside it. The evening calibration (known
contacts, confidence, threat/fee clauses) also read `holdout` misses, so `holdout2` (disjoint from both) is its honest number.
"""

import asyncio
import csv
import inspect
import json
import random
import statistics as st
import sys
import time
from pathlib import Path

import httpx

from brain.guard import RuleLLMGuard, rules

URL = "https://huggingface.co/datasets/Ridham115/indian-scam-sms-synthetic-audited/resolve/main/data/synthetic_audited.csv"
CSV = Path(__file__).resolve().parents[1] / "data/guard_eval/synthetic_audited.csv"
BENIGN = Path(__file__).resolve().parent / "data/benign_notifications.jsonl"  # ours: 152 everyday notifications, all safe
KNOWN = [
    {"name": "Ravi", "relation": "son", "aliases": ["Ravi beta", "रवि"]},
    {"name": "Priya", "relation": "granddaughter"},
    {"name": "Lakshmi", "relation": "sister"},
    {"name": "Dr. Sharma", "relation": "doctor"},
]


async def check(g, text, **kw):
    """Pass only the keyword args this guard accepts (works on the old and the new signature)."""
    ok = inspect.signature(g.check).parameters
    return await g.check("eval", "eval", text, "notification", **{k: v for k, v in kw.items() if k in ok})


SPEECH = Path(__file__).resolve().parent / "data/speech_health.jsonl"  # ours: her health speech, mild (safe) vs red flags


async def speech(g, sem):
    """Her own words about health: mild symptom + medicine questions must NOT alert; red flags must (recall 100%)."""
    rows = [json.loads(line) for line in SPEECH.open()]

    async def one(r):  # the backend passes the English pivot; the Hindi rows add her own words as the guard would see them
        async with sem:
            t = r["text"] + (f"\n{r['native']}" if r.get("native") else "")
            return rules(t, "user"), await g.check("eval", "eval", t, "user")

    vs = await asyncio.gather(*(one(r) for r in rows))
    for name, pick in (("rules only", 0), ("rules + LLM", 1)):
        red = [v[pick] for r, v in zip(rows, vs) if r["label"] == "emergency"]
        mild = [v[pick] for r, v in zip(rows, vs) if r["label"] == "safe"]
        hit = sum(bool(v) and v.risk == "emergency" for v in red)
        fa = sum(bool(v) and v.risk == "emergency" for v in mild)
        print(f"speech/health {name:12s}: red-flag recall {hit}/{len(red)}, mild false alarms {fa}/{len(mild)}")
    for r, v in zip(rows, vs):
        if (v[1].risk == "emergency") != (r["label"] == "emergency"):
            print(f"  MISS {r['label']:9s} got={v[1].risk:9s} ({v[1].reason[:50]}) {r.get('native') or r['text']}")


async def benign(g, sem):
    rows = [json.loads(line) for line in BENIGN.open()]

    async def one(r):
        async with sem:
            return await check(g, r["text"], known=KNOWN, sender=r["sender"], app=r["app"])

    vs = await asyncio.gather(*(one(r) for r in rows))
    n = len(rows)
    sc, su = sum(v.risk == "scam" for v in vs), sum(v.risk == "suspicious" for v in vs)
    print(
        f"benign set ({n} everyday notifications): scam FPR {sc / n:.1%} ({sc}), suspicious {su / n:.1%} ({su}), either {(sc + su) / n:.1%}"
    )
    for r, v in zip(rows, vs):
        if v.risk != "safe":
            print(f"  FP {v.risk:10s} [{r['category']}] ({v.reason[:50]}) {r['text'][:90]}")


def load() -> list[dict]:
    if not CSV.exists():
        CSV.parent.mkdir(parents=True, exist_ok=True)
        CSV.write_bytes(httpx.get(URL, follow_redirects=True, timeout=60).raise_for_status().content)
    return list(csv.DictReader(CSV.open()))


def score(rows, flagged) -> str:
    tp = sum(f and r["label"] == "scam" for r, f in zip(rows, flagged))
    fp = sum(f and r["label"] == "safe" for r, f in zip(rows, flagged))
    pos = sum(r["label"] == "scam" for r in rows)
    p, rc = tp / max(tp + fp, 1), tp / max(pos, 1)
    return f"precision {p:.2f}  recall {rc:.2f}  F1 {2 * p * rc / max(p + rc, 1e-9):.2f}  (tp {tp} fp {fp} of {len(rows)}, {pos} scams)"


async def main(n: int, holdout: bool):
    g = RuleLLMGuard(timeout_s=10)
    await speech(g, asyncio.Semaphore(12))
    await benign(g, asyncio.Semaphore(12))
    rows = load()
    print("rules only, all rows:      ", score(rows, [bool(rules(r["text"], "notification")) for r in rows]))
    print("strong rules, all rows:    ", score(rows, [bool(rules(r["text"], "notification", strong_only=True)) for r in rows]))
    rnd = random.Random(7)
    sample = rnd.sample([r for r in rows if r["label"] == "scam"], n // 2) + rnd.sample([r for r in rows if r["label"] == "safe"], n // 2)
    seen = set()
    for _ in range(holdout):  # prompts were tuned on earlier samples' misses: each holdout level is a fresh, disjoint sample
        seen |= {r["row_id"] for r in sample}
        rest = [r for r in rows if r["row_id"] not in seen]
        sample = rnd.sample([r for r in rest if r["label"] == "scam"], n // 2) + rnd.sample(
            [r for r in rest if r["label"] == "safe"], n // 2
        )
    sem, ms = asyncio.Semaphore(12), []

    async def one(r):
        async with sem:
            t = time.perf_counter()
            v = await check(g, r["text"])
            ms.append((time.perf_counter() - t) * 1000)
            return v

    vs = await asyncio.gather(*(one(r) for r in sample))
    print(f"rules only, sample of {n}:  ", score(sample, [bool(rules(r["text"], "notification")) for r in sample]))
    print(f"rules + {g.fast}, scam only:     ", score(sample, [v.risk == "scam" for v in vs]))
    print(f"rules + {g.fast}, scam|suspicious:", score(sample, [v.risk in ("scam", "suspicious") for v in vs]))
    print(f"guard latency p50 {st.median(ms):.0f} ms, p95 {sorted(ms)[int(len(ms) * 0.95)]:.0f} ms (12 concurrent)")
    errs = [v.reason for v in vs if "unavailable" in v.reason]
    print(f"llm errors/timeouts: {len(errs)}")
    for r, v in zip(sample, vs):
        if (v.risk in ("scam", "suspicious")) != (r["label"] == "scam"):
            print(f"  MISS label={r['label']:4s} got={v.risk:10s} ({v.reason[:40]}) [{r['language']}] {r['text'][:90]}")


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 400, 2 if "holdout2" in sys.argv else 1 if "holdout" in sys.argv else 0))
