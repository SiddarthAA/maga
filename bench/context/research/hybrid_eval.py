import json
import re
import statistics as st
import sys
import time

import bm25s
import numpy as np
from emb_eval import FACTS, QS, Onnx

AL = json.load(open("aliases.json"))
AUG = [f"{x} | {a}" for x, a in zip(FACTS, AL)]
gold = [g for _, g in QS]
qs = [q for q, _ in QS]


def score(ranked):  # ranked: list of index lists
    r = [(rk.index(g) + 1 if g in rk else 99) for rk, g in zip(ranked, gold)]
    return f"hit@1={np.mean([x == 1 for x in r]):.2f} hit@3={np.mean([x <= 3 for x in r]):.2f} MRR={np.mean([1 / x for x in r]):.2f}"


tok = lambda t: re.findall(r"\w+", t.lower())


def bm25_rank(docs):
    ret = bm25s.BM25()
    ret.index([tok(d) for d in docs], show_progress=False)
    out = []
    for q in qs:
        s = ret.get_scores(tok(q))
        out.append(list(np.argsort(-s)))
    return out


def rrf(*rankings, k=60):
    out = []
    for per_q in zip(*rankings):
        sc = {}
        for rk in per_q:
            for i, d in enumerate(rk):
                sc[d] = sc.get(d, 0) + 1 / (k + i + 1)
        out.append(sorted(sc, key=lambda d: -sc[d]))
    return out


print("BM25 facts only       ", score(bm25_rank(FACTS)))
print("BM25 facts+aliases    ", score(bm25_rank(AUG)))
for name, m in [
    ("e5-small", lambda: Onnx("Xenova--multilingual-e5-small", "model_quantized.onnx", "mean", "query: ", "passage: ")),
    ("bge-m3", lambda: Onnx("Xenova--bge-m3", "model_quantized.onnx", "cls")),
]:
    m = m()
    Q = m.q(qs)
    dense = [list(np.argsort(-r)) for r in Q @ m.d(FACTS).T]
    dense_aug = [list(np.argsort(-r)) for r in Q @ m.d(AUG).T]
    print(f"{name} dense facts      ", score(dense))
    print(f"{name} dense facts+alias", score(dense_aug))
    fused = rrf(dense_aug, bm25_rank(AUG))
    print(f"{name} RRF(dense+bm25, aliased)", score(fused))
    if "--rerank" in sys.argv:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        rr = TextCrossEncoder("BAAI/bge-reranker-v2-m3-int8", cache_dir="hf")
        out = []
        xs = []
        for q, cand in zip(qs, fused):
            c = cand[:10]
            a = time.perf_counter()
            s = list(rr.rerank(q, [AUG[i] for i in c]))
            xs.append((time.perf_counter() - a) * 1000)
            out.append([c[i] for i in np.argsort(-np.array(s))])
        print(f"{name} RRF -> bge-reranker-v2-m3-int8 top10", score(out), f"rerank 10 docs p50={st.median(xs):.0f}ms max={max(xs):.0f}ms")
