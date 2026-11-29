"""Instruct-mode pointing through the real brain prompt + gateway: hits and time to the closed [POINT:...] tag.

Reuses the ground truth (bench/phone/point_test.py: 19 targets on two emulator screens, merged a11y list).
    cd server && uv run --with pillow --env-file ../.env python -m brain.point_bench [model ...]
"""

import asyncio
import statistics as st
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bench/phone"))
ARGS, sys.argv = sys.argv[1:], sys.argv[:1]  # point_test reads sys.argv[1] as its data dir
import point_test as p  # noqa: E402

from brain import brain as B, llm, screen as scr  # noqa: E402

SCREENS = {
    k: {
        "app": k,
        "w": v["W"],
        "h": v["H"],
        "nodes": [{"id": n["id"], "text": n["label"], "cls": n["cls"], "bounds": n["rect"], "clickable": n["click"]} for n in v["merged"]],
    }
    for k, v in p.SCREENS.items()
}


async def one(model, t, lang="Hindi, in Devanagari script"):
    s = SCREENS[t[0]]
    system = B.INSTRUCT_SYS.format(w=s["w"], h=s["h"], lang=lang, shot="")
    msgs = [{"role": "user", "content": [{"text": f"GOAL: {t[2]}\nStep 1. Steps so far: none\nScreen:\n{scr.render(s)}"}]}]
    t0, buf, tag_s, tag = time.perf_counter(), "", None, None
    async for ev in llm.stream(model, system, msgs, [], max_tokens=200):
        buf += ev
        if tag is None and (tag := B.point_tag(buf)) is not None:
            tag_s = time.perf_counter() - t0
    target = p.SCREENS[t[0]]["by_label"][t[1]]
    n = scr.node(s, tag[1]) if tag and tag[5] == "node" else None
    return tag_s, time.perf_counter() - t0, bool(n and n["bounds"] == target), buf


async def main(models):
    for m in models:
        rs = [await one(m, t) for t in p.TARGETS]
        print(
            f"{m:30s} hits {sum(r[2] for r in rs)}/{len(rs)} | tag closed p50 {st.median(r[0] for r in rs):.2f}s "
            f"| full reply p50 {st.median(r[1] for r in rs):.2f}s | e.g. {rs[12][3][:70]!r}",
            flush=True,
        )
        for t, r in zip(p.TARGETS, rs):
            if not r[2]:
                print("   MISS", t[1], "|", r[3][:80].replace("\n", " "))


if __name__ == "__main__":
    asyncio.run(main(ARGS or ["gpt-5.4-mini", "gpt-5.5", "gpt-5.4-nano", "us.anthropic.claude-sonnet-5-5"]))
