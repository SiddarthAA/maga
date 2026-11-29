"""ttfa table from a latency log: one fresh server, 17 probe turns = cold (ravi), 5 x (ravi, bhajan, medicine), cold after 100 s idle.

cd server && uv run python -m api.ttfa_table <latency.jsonl>    (protocol and results: bench/results/ttfa.md)
"""

import json
import sys
from collections import OrderedDict, defaultdict

by = OrderedDict()
for l in open(sys.argv[1]):
    r = json.loads(l)
    if r["session"].startswith("s-"):
        st = r["stage"] if r["stage"] != "llm_first_token" else f"llm_{r.get('purpose')}"
        by.setdefault(r["session"], defaultdict(list))[st].append(r["ms"])
sess = list(by.values())
assert len(sess) == 17, len(sess)
clips = ["ravi", "bhajan", "medicine"]
labels = (
    ["cold: first turn after startup (ravi)"]
    + [f"warm {c}" for _ in range(5) for c in clips]
    + ["cold: after 100 s idle, no session open (medicine)"]
)
COLS = [
    ("endpoint", "endpoint"),
    ("stt_final", "stt_final"),
    ("context_call", "context"),
    ("llm_fast", "llm first token"),
    ("brain_first_item", "brain first text/tool"),
    ("tts_first_byte", "tts first byte"),
    ("ack", "ack"),
    ("ttfa", "ttfa (reply)"),
]
f = lambda d, k: d[k][0] if d.get(k) else None
heard = lambda d: min([x for x in (f(d, "ack"), f(d, "ttfa")) if x is not None], default=None)


def pct(xs, p):
    xs = sorted(xs)
    k = (len(xs) - 1) * p / 100
    i = int(k)
    return xs[i] + (xs[min(i + 1, len(xs) - 1)] - xs[i]) * (k - i)


fmt = lambda x: "-" if x is None else f"{x:.0f}"
out = ["| turn | " + " | ".join(n for _, n in COLS) + " | first audio |", "|---|" + "---:|" * (len(COLS) + 1)]
for lab, d in zip(labels, sess):
    out.append(f"| {lab} | " + " | ".join(fmt(f(d, k)) for k, _ in COLS) + f" | {fmt(heard(d))} |")
warm = sess[1:16]
out += ["", "| warm, n=15 (ms) | p50 | p95 | n |", "|---|---:|---:|---:|"]
for k, n in COLS + [("heard", "first audio (ack or reply)")]:
    xs = [x for x in ((heard(d) if k == "heard" else f(d, k)) for d in warm) if x is not None]
    if xs:
        out.append(f"| {n} | {pct(xs, 50):.0f} | {pct(xs, 95):.0f} | {len(xs)} |")
for c in clips:
    ds = [d for lab, d in zip(labels[1:16], warm) if lab.endswith(c)]
    for k, n in (("ttfa", "ttfa"), ("heard", "first audio")):
        xs = [x for x in ((heard(d) if k == "heard" else f(d, k)) for d in ds) if x is not None]
        if xs:
            out.append(f"| {c}: {n} | {pct(xs, 50):.0f} | {pct(xs, 95):.0f} | {len(xs)} |")
print("\n".join(out))
