"""Tag-first streaming: how soon can the arrow fly? Times first token and the closing ']' of a leading [POINT:#n] tag.
Uses the merged a11y list from point_test (no image). Run: uv run --no-project --with boto3 --with pillow python point_stream.py"""

import re
import statistics
import time

import point_test as p

SYS = (
    "You are a patient helper looking at an elderly person's Android phone. You get the screen as a numbered list of UI elements. "
    "Start your reply with exactly one tag [POINT:#n] for the element she should tap (or [POINT:none]), then one short spoken sentence."
)


def run(model, t):
    sc = p.SCREENS[t[0]]
    t0 = time.time()
    first = tag = None
    out = ""
    r = p.br.converse_stream(
        modelId=model,
        system=[{"text": SYS}],
        inferenceConfig={"maxTokens": 120},
        messages=[{"role": "user", "content": [{"text": "UI elements:\n" + sc["mtree"]}, {"text": t[2]}]}],
    )
    for ev in r["stream"]:
        d = ev.get("contentBlockDelta", {}).get("delta", {}).get("text")
        if not d:
            continue
        first = first or time.time() - t0
        out += d
        if tag is None and "]" in out:
            tag = time.time() - t0
    m = re.match(r"\s*\[POINT:#(\d+)\]", out)
    hit = bool(m) and int(m.group(1)) < len(sc["merged"]) and sc["merged"][int(m.group(1))]["rect"] == sc["by_label"][t[1]]
    return first, tag, time.time() - t0, hit


if __name__ == "__main__":
    for model in ("us.anthropic.claude-haiku-5-5", "us.anthropic.claude-sonnet-5-5"):
        rs = [run(model, t) for t in p.TARGETS]
        med = lambda i: statistics.median(x[i] for x in rs if x[i] is not None)
        print(
            f"{model.split('.')[-1]}: first token p50 {med(0):.2f}s | tag closed p50 {med(1):.2f}s | full reply p50 {med(2):.2f}s | tag-first hits {sum(x[3] for x in rs)}/{len(rs)}"
        )
