"""Edge cases per expert, from her voice (origin parent) and the son's dashboard (origin family). docs/decisions.md #55.

    uv run --env-file ../.env python -m experts cases     -> bench/experts/CASES.md (per-expert table)

Each case in bench/experts/cases.jsonl: {expert, origin, q, user, speaker?, ctx?, hour?, expect: {path: value}} where
a path is dotted into the result ('plan.place'); 'path~' = substring (case-insensitive; a list = any of), 'path#' = length,
'path!' = not empty, 'lang' = the answer's script (hi | en).
"""

from __future__ import annotations

import asyncio
import json
import re
import time

from .runtime import REPO, ask

FILE = REPO / "bench/experts/cases.jsonl"


def _get(res, path):
    for k in path.split("."):
        res = res.get(k) if isinstance(res, dict) else None
    return res


def check(res: dict, expect: dict) -> list[str]:
    bad = []
    for raw, want in expect.items():
        key = raw.rstrip()  # a trailing space lets one path carry two checks ('answer~', 'answer~ ')
        if key == "lang":
            got = "hi" if re.search(r"[ऀ-ॿ]", res.get("answer") or "") else "en"
            ok = got == want
        elif key.endswith("~"):
            got = _get(res, key[:-1])
            hay = json.dumps(got, ensure_ascii=False).lower()
            ok = any(str(w).lower() in hay for w in (want if isinstance(want, list) else [want]))  # a list = any of
        elif key.endswith("#"):
            got = len(_get(res, key[:-1]) or [])
            ok = got == want
        elif key.endswith("!"):
            got = _get(res, key[:-1])
            ok = bool(got) == bool(want)
        else:
            got = _get(res, key)
            ok = got == want
        if not ok:
            bad.append(f"{key}={str(got)[:60]!r} (want {want!r})")
    return bad


async def run() -> str:
    from . import actions

    cases = [json.loads(x) for x in FILE.read_text().splitlines() if x.strip()]
    sem = asyncio.Semaphore(6)

    async def one(c):
        async with sem:
            t0 = time.perf_counter()
            ctx = dict(c.get("ctx") or {})
            if "hour" in c:  # rides: a fixed clock
                res = await actions.ride(
                    actions_card("ride"),
                    c["q"],
                    c.get("tenant"),
                    c["user"],
                    None,
                    c["hour"],
                    speaker=c.get("speaker", "son"),
                    origin=c["origin"],
                    ctx=ctx,
                )
            else:
                if "now" in ctx:
                    ctx["now"] = time.mktime(time.strptime(ctx["now"], "%Y-%m-%d %H:%M"))
                res = await ask(
                    c["expert"], c["q"], c.get("tenant"), c["user"], speaker=c.get("speaker", "son"), origin=c["origin"], ctx=ctx
                )
            return dict(c, bad=check(res, c["expect"]), answer=res.get("answer"), ms=round((time.perf_counter() - t0) * 1000))

    rows = await asyncio.gather(*(one(c) for c in cases))
    lines = [
        "# Experts: edge cases from her voice and from the son's dashboard (docs/decisions.md #55)",
        "",
        f"{len(rows)} cases in `bench/experts/cases.jsonl`. origin parent = her voice (Hindi or English, "
        "speaker-aware); family = the son's dashboard (plain English for him, approvals go to him). Rides, "
        "groceries and the dose-log questions are rules (deterministic); the medicine safety questions and "
        "YouTube hit the model / live search. Repro: `cd server && uv run --env-file ../.env python -m experts cases`.",
        "",
        "| Expert | Cases | Pass | From her | From the son |",
        "|---|---|---|---|---|",
    ]
    for e in dict.fromkeys(r["expert"] for r in rows):
        rs = [r for r in rows if r["expert"] == e]
        f = lambda o: f"{sum(not r['bad'] for r in rs if r['origin'] == o)}/{sum(r['origin'] == o for r in rs)}"  # noqa: E731
        lines.append(f"| {e} | {len(rs)} | {sum(not r['bad'] for r in rs)}/{len(rs)} | {f('parent')} | {f('family')} |")
    lines.append(f"| **all** | {len(rows)} | {sum(not r['bad'] for r in rows)}/{len(rows)} | | |")
    for e in dict.fromkeys(r["expert"] for r in rows):
        lines += ["", f"## {e}", "", "| Case | From | Request | Answer | OK |", "|---|---|---|---|---|"]
        lines += [
            f"| {r.get('case', '')} | {r['origin']} | {r['q']} | {' '.join(str(r['answer'] or '-').split())[:140]} | "
            f"{'yes' if not r['bad'] else 'NO: ' + '; '.join(r['bad'])} |"
            for r in rows
            if r["expert"] == e
        ]
    md = "\n".join(lines) + "\n"
    (REPO / "bench/experts/CASES.md").write_text(md)
    return md


def actions_card(name):
    from .runtime import load_card

    return load_card(name)
