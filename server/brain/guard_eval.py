"""Guard precision/recall on Indian scam SMS: rules only vs rules + fast LLM (the notification path).

Data: Ridham115/indian-scam-sms-synthetic-audited (CC-BY-4.0, 1,580 rows, scam/safe with hard negatives),
downloaded once to server/data/guard_eval/.
    cd server && uv run --env-file ../.env python -m brain.guard_eval [n_llm_sample=400] [holdout]
Rules run on every row; the LLM path runs on a fixed stratified sample (half scam, half safe). The LLM prompt was tuned
on the default sample's misses, so `holdout` scores a fresh sample of rows outside it (the honest number).
"""
import asyncio, csv, random, statistics as st, sys, time
from pathlib import Path

import httpx

from brain.guard import RuleLLMGuard, rules

URL = "https://huggingface.co/datasets/Ridham115/indian-scam-sms-synthetic-audited/resolve/main/data/synthetic_audited.csv"
CSV = Path(__file__).resolve().parents[1] / "data/guard_eval/synthetic_audited.csv"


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
    rows = load()
    print("rules only, all rows:      ", score(rows, [bool(rules(r["text"], "notification")) for r in rows]))
    print("strong rules, all rows:    ", score(rows, [bool(rules(r["text"], "notification", strong_only=True)) for r in rows]))
    rnd = random.Random(7)
    sample = rnd.sample([r for r in rows if r["label"] == "scam"], n // 2) + rnd.sample([r for r in rows if r["label"] == "safe"], n // 2)
    if holdout:  # the prompt was tuned on the seed-7 sample's misses: score on rows it never saw
        seen = {r["row_id"] for r in sample}
        rest = [r for r in rows if r["row_id"] not in seen]
        sample = rnd.sample([r for r in rest if r["label"] == "scam"], n // 2) + rnd.sample([r for r in rest if r["label"] == "safe"], n // 2)
    g, sem, ms = RuleLLMGuard(timeout_s=10), asyncio.Semaphore(12), []

    async def one(r):
        async with sem:
            t = time.perf_counter()
            v = await g.check("eval", "eval", r["text"], "notification")
            ms.append((time.perf_counter() - t) * 1000)
            return v

    vs = await asyncio.gather(*(one(r) for r in sample))
    print(f"rules only, sample of {n}:  ", score(sample, [bool(rules(r["text"], "notification")) for r in sample]))
    print(f"rules + {g.fast}, scam only:     ", score(sample, [v.risk == "scam" for v in vs]))
    print(f"rules + {g.fast}, scam|suspicious:", score(sample, [v.risk in ("scam", "suspicious") for v in vs]))
    print(f"guard latency p50 {st.median(ms):.0f} ms, p95 {sorted(ms)[int(len(ms) * .95)]:.0f} ms (12 concurrent)")
    errs = [v.reason for v in vs if "unavailable" in v.reason]
    print(f"llm errors/timeouts: {len(errs)}")
    for r, v in zip(sample, vs):
        if (v.risk in ("scam", "suspicious")) != (r["label"] == "scam"):
            print(f"  MISS label={r['label']:4s} got={v.risk:10s} ({v.reason[:40]}) [{r['language']}] {r['text'][:90]}")


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 400, "holdout" in sys.argv))
