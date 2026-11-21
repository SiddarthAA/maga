"""Charts + RESULTS.md from bench/context/results/*.json.  Run from server/:

    uv run --with matplotlib python ../bench/context/charts.py
"""
from __future__ import annotations

import json
import statistics as st
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

R = Path(__file__).resolve().parent / "results"
# validated reference palette (dataviz skill, light mode): slots 1-3 + neutral ink for references
OURS, VEC, KEY, INK, MUTED, GRID, SURF = "#2a78d6", "#eb6834", "#1baf7a", "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb"
plt.rcParams.update({"figure.facecolor": SURF, "axes.facecolor": SURF, "axes.edgecolor": MUTED, "axes.labelcolor": INK,
                     "xtick.color": MUTED, "ytick.color": MUTED, "axes.grid": True, "grid.color": GRID,
                     "grid.linewidth": 0.8, "axes.spines.top": False, "axes.spines.right": False, "font.size": 10,
                     "axes.titlesize": 11, "axes.titleweight": "bold", "legend.frameon": False,
                     "axes.axisbelow": True})


def load(name):
    p = R / name
    return json.load(open(p)) if p.exists() else None


def recall_vs_tokens(ax, S, title, ours_points):
    for fam, color, label in (("vector", VEC, "vector top-k"), ("keyword", KEY, "keyword (BM25) top-k"),
                              ("ours-k", OURS, "ours, fixed k")):
        pts = sorted((S[n]["tokens"], S[n]["recall"], n.split("@")[1]) for n in S if n.startswith(fam + "@"))
        if not pts:
            continue
        ax.plot([p[0] for p in pts], [p[1] for p in pts], "-o", color=color, lw=2, ms=6, label=label,
                markeredgecolor=SURF, markeredgewidth=1.5)
        x, y, k = pts[-1]
        dy = {"ours-k": 6, "keyword": -4, "vector": -14}[fam]
        ax.annotate(f"k={k}", (x, y), xytext=(6, dy), textcoords="offset points", fontsize=8, color=MUTED)
    first = True
    for n in ours_points:
        if n in S:
            ax.plot(S[n]["tokens"], S[n]["recall"], "D", color=OURS, ms=9, markeredgecolor=SURF, markeredgewidth=2,
                    label="ours, adaptive (budget)" if first else None)
            ax.annotate(n.split("@")[1] + " budget", (S[n]["tokens"], S[n]["recall"]), xytext=(8, -16),
                        textcoords="offset points", fontsize=8, color=INK)
            first = False
    f = S["full"]
    ax.plot(f["tokens"], f["recall"], "s", color=MUTED, ms=8, label="full context")
    ax.annotate(f"full context\n{f['tokens']:,.0f} tokens", (f["tokens"], f["recall"]), xytext=(-70, -28),
                textcoords="offset points", fontsize=8, color=MUTED)
    ax.set_xscale("log")
    ax.set_xlabel("context tokens per query (log)")
    ax.set_ylabel("evidence recall")
    ax.set_ylim(0, 1.05)
    ax.set_title(title, loc="left")


def main():
    maga, loco = load("maga_e5.json"), load("locomo_e5.json")
    maga_g, loco_g = load("maga_gemma.json"), load("locomo_gemma.json")

    # 1. recall vs tokens
    fig, axes = plt.subplots(1, 2 if loco else 1, figsize=(11 if loco else 6, 4.4), squeeze=False)
    recall_vs_tokens(axes[0][0], maga["systems"], f"Maga-CM ({maga['n_questions']} questions, code-mixed)",
                     ["ours@300", "ours@800"])
    if loco:
        recall_vs_tokens(axes[0][1], loco["systems"], f"LoCoMo-10 ({loco['n_questions']} questions)", ["ours@800"])
    axes[0][0].legend(loc="lower right", fontsize=8)
    fig.suptitle("Recall per token: the same tokens buy more of the right context", x=0.01, ha="left",
                 fontweight="bold")
    fig.tight_layout()
    fig.savefig(R / "recall_vs_tokens.png", dpi=150)
    plt.close(fig)

    # 2. latency distribution (ECDF) + local vs network reference
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(11, 4.2), gridspec_kw={"width_ratios": [1.6, 1]})
    series = [("ours@800", maga, OURS, "ours (e5-small)"), ("vector@5", maga, VEC, "vector top-5"),
              ("keyword@5", maga, KEY, "keyword top-5")]
    for name, res, color, label in series:
        xs = sorted(res["systems"][name]["lat"])
        a1.plot(xs, [(i + 1) / len(xs) for i in range(len(xs))], color=color, lw=2, label=label)
    if maga_g:
        xs = sorted(maga_g["systems"]["ours@800"]["lat"])
        a1.plot(xs, [(i + 1) / len(xs) for i in range(len(xs))], color=OURS, lw=2, ls="--",
                label="ours (embeddinggemma-300m)")
    a1.axvline(50, color=MUTED, lw=1, ls=":")
    a1.annotate("50 ms target", (50, 0.05), xytext=(4, 0), textcoords="offset points", fontsize=8, color=MUTED)
    a1.set_xscale("log")
    a1.set_xlabel("retrieve() latency, ms (log)")
    a1.set_ylabel("share of queries")
    a1.set_title("Read-path latency (Maga-CM, 5 passes, caches cleared)", loc="left")
    a1.annotate("acks skip retrieval", (0.05, 0.08), xytext=(0, 6), textcoords="offset points", fontsize=8,
                color=MUTED)
    a1.legend(loc="upper left", fontsize=8)
    o = maga["systems"]["ours@800"]
    bars = [("ours retrieve p50", o["p50"]), ("ours retrieve p95", o["p95"]), ("prefetched (memo hit)", maga["memo_p50"]),
            ("Bedrock rerank, 20 docs", 471), ("Bedrock embed, 1 query", 626), ("Haiku 5.5 first token", 1900)]
    a2.barh([b[0] for b in bars], [b[1] for b in bars], color=[OURS, OURS, OURS, MUTED, MUTED, MUTED], height=0.6)
    for i, (_, v) in enumerate(bars):
        a2.annotate(f"{v:.2f} ms" if v < 1 else f"{v:,.0f} ms" if v >= 100 else f"{v:.1f} ms", (v, i),
                    xytext=(4, -3), textcoords="offset points", fontsize=8, color=INK)
    a2.set_xscale("log")
    a2.set_xlim(0.01, 2e4)
    a2.invert_yaxis()
    a2.set_xlabel("ms (log)")
    a2.set_title("Local read path vs one remote call", loc="left")
    fig.tight_layout()
    fig.savefig(R / "latency.png", dpi=150)
    plt.close(fig)

    # 3. ablation: recall and tokens when each piece is removed (Maga-CM, budget 800)
    S = maga["systems"]
    names = ["ours@800", "-dense", "-bm25", "-entity", "-graph", "-time", "-aliases", "-priors", "-profile",
             "-adaptive cut"]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(11, 4.2), sharey=True)
    y = range(len(names))
    a1.barh(y, [S[n]["recall"] for n in names], color=[OURS] + [MUTED] * (len(names) - 1), height=0.6)
    a1.axvline(S["ours@800"]["recall"], color=OURS, lw=1, ls=":")
    for i, n in enumerate(names):
        a1.annotate(f"{S[n]['recall']:.3f}", (S[n]["recall"], i), xytext=(4, -3), textcoords="offset points",
                    fontsize=8, color=INK)
    a1.set_yticks(list(y), ["full engine" if n == "ours@800" else "without " + n[1:] for n in names])
    a1.invert_yaxis()
    a1.set_xlim(0.7, 1.04)
    a1.set_xlabel("evidence recall")
    a1.set_title("Ablation (Maga-CM, budget 800): recall", loc="left")
    a2.barh(y, [S[n]["tokens"] for n in names], color=[OURS] + [MUTED] * (len(names) - 1), height=0.6)
    for i, n in enumerate(names):
        a2.annotate(f"{S[n]['tokens']:.0f}", (S[n]["tokens"], i), xytext=(4, -3), textcoords="offset points",
                    fontsize=8, color=INK)
    a2.set_xlabel("context tokens per query")
    a2.set_title("... and what it costs in tokens", loc="left")
    fig.tight_layout()
    fig.savefig(R / "ablation.png", dpi=150)
    plt.close(fig)

    # 4. by script, with and without write-time multi-script aliases
    scripts = list(S["ours@800"]["by_script"])
    fig, ax = plt.subplots(figsize=(6.5, 3.8))
    w = 0.38
    for j, (n, color, label) in enumerate((("ours@800", OURS, "with write-time aliases"),
                                           ("-aliases", VEC, "without aliases"))):
        xs = [i + (j - 0.5) * w for i in range(len(scripts))]
        vals = [S[n]["by_script"][s] for s in scripts]
        ax.bar(xs, vals, width=w - 0.04, color=color, label=label)
        for x, v in zip(xs, vals):
            ax.annotate(f"{v:.2f}", (x, v), xytext=(0, 2), textcoords="offset points", ha="center", fontsize=8)
    counts = {s: sum(1 for r in S["ours@800"]["rows"] if r["script"] == s and r["recall"] is not None) for s in scripts}
    labels = {"en": "English", "hi-Latn": "Hinglish", "hi-Deva": "Devanagari", "mixed": "code-mixed"}
    ax.set_xticks(range(len(scripts)), [f"{labels.get(s, s)}\n(n={counts[s]})" for s in scripts])
    ax.set_ylim(0, 1.25)
    ax.set_ylabel("evidence recall")
    ax.set_title("Recall by script of the question (Maga-CM)", loc="left")
    ax.legend(loc="upper center", ncol=2, fontsize=8)
    fig.tight_layout()
    fig.savefig(R / "by_script.png", dpi=150)
    plt.close(fig)

    write_md(maga, loco, maga_g, loco_g)


def row(n, r, extra=""):
    return (f"| {n} | {r['recall']:.3f} | {r['hit']:.3f} | {r.get('precision', float('nan')):.3f} | {r['tokens']:,.0f} | "
            f"{(r['items'] or 0):.1f} | {r['p50']:.2f} | {r['p95']:.2f} |{extra}")


def write_md(maga, loco, maga_g, loco_g):
    S = maga["systems"]
    o = S["ours@800"]
    L = ["# Context engine benchmark results", "",
         "Generated by `bench/context/charts.py` from `results/*.json` (run `bench/context/bench.py maga|locomo` first). "
         "Measured on the dev laptop (i9-10980HK, CPU only) while the emulator and five other agents were running, "
         "so latency numbers carry that load.", "",
         "## Headline", ""]
    vk = S["vector@5"]
    L += [f"- **Maga-CM:** at the 800-token budget the backend sends, the engine finds **{o['recall']:.0%}** of the "
          f"needed facts using **{o['tokens']:.0f} tokens** ({o['items']:.1f} items, the always-on profile block "
          f"included). Plain vector top-5 finds {vk['recall']:.0%} with {vk['tokens']:.0f} tokens; full context finds "
          f"everything with {S['full']['tokens']:,.0f} tokens (**{S['full']['tokens'] / o['tokens']:.0f}x more**).",
          f"- **Speed:** retrieve p50 **{o['p50']:.1f} ms**, p95 **{o['p95']:.1f} ms** (target: 50 / 80 ms), "
          f"local only. A pack prefetched on a partial transcript comes back in {maga['memo_p50']:.2f} ms; a cold "
          f"namespace (first touch after a restart) in {maga['cold_p50']:.1f} ms p50.",
          f"- **Ack routing:** {o['none_routed']}/{o['none_total']} pure acknowledgements ('thank you Maga', 'haan "
          f"theek hai') skip retrieval (profile block only), with {o['false_none']} wrong skips."]
    if loco:
        Ls = loco["systems"]
        L += [f"- **LoCoMo-10** ({loco['n_questions']} questions, raw turns, no LLM extraction): at k=10 ours recalls "
              f"**{Ls['ours-k@10']['recall']:.3f}** of the evidence turns vs {Ls['vector@10']['recall']:.3f} (vector) "
              f"and {Ls['keyword@10']['recall']:.3f} (BM25); at k=5 {Ls['ours-k@5']['recall']:.3f} vs "
              f"{Ls['vector@5']['recall']:.3f} / {Ls['keyword@5']['recall']:.3f}. A modest, honest gain: "
              "LoCoMo is English chit-chat with few entities, so the graph and alias channels have little to grip."]
    L += ["", "![recall vs tokens](recall_vs_tokens.png)", "", "![latency](latency.png)", "",
          f"## Maga-CM ({maga['n_items']} memories, {maga['n_questions']} questions, embedder {maga['embedder']})", "",
          "Seed: `bench/context/data/amma_seed.json` (family, doctor, neighbour, medicines incl. a changed dose, "
          "routines, preferences, ~2 weeks of episodes). Questions are English (as the speech-to-English pivot "
          "delivers them), Hinglish, Devanagari and code-mixed, each labelled with the memories it needs. "
          "Multi-script keywords were generated once at write time by Haiku 5.5 (`bench.py keywords`, cached in "
          "`data/amma_keywords.json`). Recall = share of gold memories in the pack; precision = share of returned "
          "items that are gold (the profile block counts against it).", "",
          "| system | recall | hit | precision | tokens | items | p50 ms | p95 ms |", "|---|---|---|---|---|---|---|---|"]
    for n in ["ours@300", "ours@600", "ours@800", "ours@1200", "ours-k@1", "ours-k@3", "ours-k@5", "ours-k@10",
              "vector@1", "vector@3", "vector@5", "vector@10", "keyword@1", "keyword@3", "keyword@5", "keyword@10",
              "full"]:
        L.append(row(n, S[n]))
    L += ["", "By question type (ours@800): " + ", ".join(f"{k} {v:.2f}" for k, v in o["by_type"].items()), "",
          "### Ablation (budget 800)", "", "![ablation](ablation.png)", "",
          "| variant | recall | hit | precision | tokens | items | p50 ms | p95 ms |", "|---|---|---|---|---|---|---|---|"]
    for n in ["ours@800", "-dense", "-bm25", "-entity", "-graph", "-time", "-aliases", "-priors", "-profile",
              "-adaptive cut"]:
        L.append(row("full engine" if n == "ours@800" else "without " + n[1:], S[n]))
    L += ["", "![by script](by_script.png)", ""]
    if maga_g:
        g = maga_g["systems"]
        L += ["### Embedder: e5-small int8 (118 MB) vs embeddinggemma-300m fp32 (1.2 GB)", "",
              "| embedder | ours@800 recall | tokens | ours-k@5 recall | vector@5 recall | p50 ms | p95 ms |",
              "|---|---|---|---|---|---|---|",
              f"| e5-small | {o['recall']:.3f} | {o['tokens']:.0f} | {S['ours-k@5']['recall']:.3f} | "
              f"{S['vector@5']['recall']:.3f} | {o['p50']:.2f} | {o['p95']:.2f} |",
              f"| embeddinggemma | {g['ours@800']['recall']:.3f} | {g['ours@800']['tokens']:.0f} | "
              f"{g['ours-k@5']['recall']:.3f} | {g['vector@5']['recall']:.3f} | {g['ours@800']['p50']:.2f} | "
              f"{g['ours@800']['p95']:.2f} |", ""]
    if loco:
        Ls = loco["systems"]
        L += [f"## LoCoMo-10 ({loco['n_turns']:,} turns, {loco['n_questions']:,} questions, categories 1-4)", "",
              "Each conversation is its own namespace; each turn is one memory with speaker and capitalized-word "
              "entities (no LLM extraction, so this tests the read path alone). Recall = share of the evidence "
              "dia_ids retrieved. Dataset: snap-research/locomo, CC BY-NC 4.0, downloaded by `bench.py locomo`.", "",
              "| system | recall | hit | tokens | items | p50 ms | p95 ms | multi-hop | temporal | open-domain | single-hop |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
        for n, r in Ls.items():
            if n == "full":
                continue
            c = r["by_cat"]
            L.append(f"| {n} | {r['recall']:.3f} | {r['hit']:.3f} | {r['tokens']:,.0f} | {r['items']:.1f} | "
                     f"{r['p50']:.2f} | {r['p95']:.2f} | {c['multi-hop']:.2f} | {c['temporal']:.2f} | "
                     f"{c['open-domain']:.2f} | {c['single-hop']:.2f} |")
        L.append(f"| full context | 1.000 | 1.000 | {Ls['full']['tokens']:,.0f} | all | 0 | 0 | 1 | 1 | 1 | 1 |")
        if loco_g:
            G = loco_g["systems"]
            L += ["", "With embeddinggemma-300m: " + ", ".join(
                f"{n} {G[n]['recall']:.3f}" for n in ("ours-k@5", "ours-k@10", "vector@5", "vector@10") if n in G)]
    L += ["", "## Honest caveats", "",
          "- Maga-CM is small (51 scored questions) and was written by us; the fusion constants (RRF k=10, adaptive "
          "cut 0.6) were tuned on it, so LoCoMo is the held-out check.",
          "- Recall here is retrieval recall, not answer accuracy; no LLM judge yet.",
          "- On LoCoMo the recency/importance priors cost ~2 points (`-priors` row): they are tuned for a live "
          "assistant, where recent and important things matter, not for a quiz over months-old chit-chat.",
          "- Latency was measured with other heavy processes on the machine; on an idle machine e5-small embeds "
          "in ~2.6 ms (context/research/context-engines.md)."]
    (R / "RESULTS.md").write_text("\n".join(L) + "\n")


if __name__ == "__main__":
    main()
