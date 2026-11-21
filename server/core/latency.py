"""Per-stage latency log. Every stage writes here; bench/ turns it into tables and charts.

    from core.latency import mark, timed
    with timed(session, "context", provider="local"):
        pack = await engine.retrieve(...)
"""
from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from pathlib import Path

LOG = Path(os.environ.get("LATENCY_LOG", Path(__file__).resolve().parents[2] / "bench/logs/latency.jsonl"))


def mark(session: str, stage: str, ms: float, **extra) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a") as f:  # ponytail: one append per stage; batch it if the log ever shows up in profiles
        f.write(json.dumps({"ts": time.time(), "session": session, "stage": stage, "ms": round(ms, 2), **extra}) + "\n")


@contextmanager
def timed(session: str, stage: str, **extra):
    t = time.perf_counter()
    try:
        yield
    finally:
        mark(session, stage, (time.perf_counter() - t) * 1000, **extra)
