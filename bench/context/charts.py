"""Charts + RESULTS.md from bench/context/results/*.json.  Run from server/:

uv run --with matplotlib python ../bench/context/charts.py
"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

R = Path(__file__).resolve().parent / "results"
# validated reference palette (dataviz skill, light mode): slots 1-3 + neutral ink for references
OURS, VEC, KEY, INK, MUTED, GRID, SURF = "#2a78d6", "#eb6834", "#1baf7a", "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb"
plt.rcParams.update(
    {
        "figure.facecolor": SURF,
        "axes.facecolor": SURF,
        "axes.edgecolor": MUTED,
        "axes.labelcolor": INK,
        "xtick.color": MUTED,
        "ytick.color": MUTED,
        "axes.grid": True,
        "grid.color": GRID,
        "grid.linewidth": 0.8,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "font.size": 10,
        "axes.titlesize": 11,
        "axes.titleweight": "bold",
        "legend.frameon": False,
        "axes.axisbelow": True,
    }
)


def load(name):
    p = R / name
    return json.load(open(p)) if p.exists() else None


def recall_vs_tokens(ax, S, title, ours_points):
    for fam, color, label in (("vector", VEC, "vector top-k"), ("keyword", KEY, "keyword (BM25) top-k"), ("ours-k", OURS, "ours, fixed k")):
        pts = sorted((S[n]["tokens"], S[n]["recall"], n.split("@")[1]) for n in S if n.startswith(fam + "@"))
        if not pts:
            continue
        ax.plot(
            [p[0] for p in pts], [p[1] for p in pts], "-o", color=color, lw=2, ms=6, label=label, markeredgecolor=SURF, markeredgewidth=1.5
        )
        x, y, k = pts[-1]
        dy = {"ours-k": 6, "keyword": -4, "vector": -14}[fam]
        ax.annotate(f"k={k}", (x, y), xytext=(6, dy), textcoords="offset points", fontsize=8, color=MUTED)
    sweep = sorted((S[n]["tokens"], S[n]["recall"]) for n in S if n.startswith("cut ") or n == "ours@800")
    if len(sweep) > 1:
        ax.plot([p[0] for p in sweep], [p[1] for p in sweep], ":", color=OURS, lw=1.5)
    n = "ours@800"
    ax.plot(
        S[n]["tokens"],
        S[n]["recall"],
        "D",
        color=OURS,
        ms=9,
        markeredgecolor=SURF,
        markeredgewidth=2,
        label="ours, adaptive (dotted: cut sweep)",
    )
    ax.annotate(
        "ours default", (S[n]["tokens"], S[n]["recall"]), xytext=(-12, 10), textcoords="offset points", fontsize=8, color=INK, ha="right"
    )
    f = S["full"]
    ax.plot(f["tokens"], f["recall"], "s", color=MUTED, ms=8, label="full context")
    ax.annotate(
        f"full context\n{f['tokens']:,.0f} tokens",
        (f["tokens"], f["recall"]),
        xytext=(-70, -28),
        textcoords="offset points",
        fontsize=8,
        color=MUTED,
    )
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
    recall_vs_tokens(
        axes[0][0],
        maga["systems"],
        f"Maga-CM ({sum(r['recall'] is not None for r in maga['systems']['ours@800']['rows'])} scored questions, code-mixed)",
        ["ours@300", "ours@800"],
    )
    if loco:
        recall_vs_tokens(axes[0][1], loco["systems"], f"LoCoMo-10 ({loco['n_questions']} questions)", ["ours@800"])
    axes[0][0].legend(loc="lower right", fontsize=8)
    fig.suptitle("Recall per token: the same tokens buy more of the right context", x=0.01, ha="left", fontweight="bold")
    fig.tight_layout()
    fig.savefig(R / "recall_vs_tokens.png", dpi=150)
    plt.close(fig)

    # 2. latency distribution (ECDF) + local vs network reference
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(11, 4.2), gridspec_kw={"width_ratios": [1.6, 1]})
    series = [
        ("ours@800", maga, OURS, "ours (e5-small)"),
        ("vector@5", maga, VEC, "vector top-5"),
        ("keyword@5", maga, KEY, "keyword top-5"),
    ]
    for name, res, color, label in series:
        xs = sorted(res["systems"][name]["lat"])
        a1.plot(xs, [(i + 1) / len(xs) for i in range(len(xs))], color=color, lw=2, label=label)
    if maga_g:
        xs = sorted(maga_g["systems"]["ours@800"]["lat"])
        a1.plot(xs, [(i + 1) / len(xs) for i in range(len(xs))], color=OURS, lw=2, ls="--", label="ours (embeddinggemma-300m)")
    a1.axvline(50, color=MUTED, lw=1, ls=":")
    a1.annotate("50 ms target", (50, 0.05), xytext=(4, 0), textcoords="offset points", fontsize=8, color=MUTED)
    a1.set_xscale("log")
    a1.set_xlabel("retrieve() latency, ms (log)")
    a1.set_ylabel("share of queries")
    a1.set_title("Read-path latency (Maga-CM, 5 passes, caches cleared)", loc="left")
    a1.annotate("acks skip retrieval", (0.05, 0.08), xytext=(0, 6), textcoords="offset points", fontsize=8, color=MUTED)
    a1.legend(loc="upper left", fontsize=8)
    o = maga["systems"]["ours@800"]
    bars = [
        ("ours retrieve p50", o["p50"]),
        ("ours retrieve p95", o["p95"]),
        ("prefetched (memo hit)", maga["memo_p50"]),
        ("Bedrock rerank, 20 docs", 471),
        ("Bedrock embed, 1 query", 626),
        ("Haiku 5.5 first token", 1900),
    ]
    a2.barh([b[0] for b in bars], [b[1] for b in bars], color=[OURS, OURS, OURS, MUTED, MUTED, MUTED], height=0.6)
    for i, (_, v) in enumerate(bars):
        a2.annotate(
            f"{v:.2f} ms" if v < 1 else f"{v:,.0f} ms" if v >= 100 else f"{v:.1f} ms",
            (v, i),
            xytext=(4, -3),
            textcoords="offset points",
            fontsize=8,
            color=INK,
        )
    a2.set_xscale("log")
    a2.set_xlim(0.01, 2e4)
    a2.invert_yaxis()
    a2.set_xlabel("ms (log)")
    a2.set_title("Local read path vs one remote call", loc="left")
    fig.tight_layout()
    fig.savefig(R / "latency.png", dpi=150)
    plt.close(fig)

    # 3. ablation: ranking quality with each channel removed, at a fixed 3 and 5 items (profile off)
    S = maga["systems"]
    parts = ["dense", "bm25", "entity", "graph", "time", "aliases", "priors"]
    fig, axes = plt.subplots(1, 2, figsize=(11, 4), sharey=True)
    for ax, k in zip(axes, (3, 5)):
        names = [f"ours-k@{k}"] + [f"-{p}@{k}" for p in parts]
        y = range(len(names))
        ax.barh(y, [S[n]["recall"] for n in names], color=[OURS] + [MUTED] * len(parts), height=0.6)
        ax.axvline(S[f"ours-k@{k}"]["recall"], color=OURS, lw=1, ls=":")
        for i, n in enumerate(names):
            ax.annotate(f"{S[n]['recall']:.3f}", (S[n]["recall"], i), xytext=(4, -3), textcoords="offset points", fontsize=8, color=INK)
        ax.set_yticks(list(y), ["full engine"] + ["without " + p for p in parts])
        ax.set_xlim(0.5, 1.02)
        ax.set_xlabel(f"evidence recall in the top {k}")
        ax.set_title(f"Ablation, top {k} (Maga-CM)", loc="left")
    axes[0].invert_yaxis()
    fig.tight_layout()
    fig.savefig(R / "ablation.png", dpi=150)
    plt.close(fig)

    # 4. by script, with and without write-time multi-script aliases
    scripts = list(S["ours-k@5"]["by_script"])
    fig, ax = plt.subplots(figsize=(6.5, 3.8))
    w = 0.38
    for j, (n, color, label) in enumerate((("ours-k@5", OURS, "with write-time aliases"), ("-aliases@5", VEC, "without aliases"))):
        xs = [i + (j - 0.5) * w for i in range(len(scripts))]
        vals = [S[n]["by_script"][s] for s in scripts]
        ax.bar(xs, vals, width=w - 0.04, color=color, label=label)
        for x, v in zip(xs, vals):
            ax.annotate(f"{v:.2f}", (x, v), xytext=(0, 2), textcoords="offset points", ha="center", fontsize=8)
    counts = {s: sum(1 for r in S["ours-k@5"]["rows"] if r["script"] == s and r["recall"] is not None) for s in scripts}
    labels = {"en": "English", "hi-Latn": "Hinglish", "hi-Deva": "Devanagari", "mixed": "code-mixed"}
    ax.set_xticks(range(len(scripts)), [f"{labels.get(s, s)}\n(n={counts[s]})" for s in scripts])
    ax.set_ylim(0, 1.25)
    ax.set_ylabel("evidence recall")
    ax.set_title("Recall in the top 5, by script of the question (Maga-CM)", loc="left")
    ax.legend(loc="upper center", ncol=2, fontsize=8)
    fig.tight_layout()
    fig.savefig(R / "by_script.png", dpi=150)
    plt.close(fig)

    sc = load("scale_e5.json")
    if sc:
        fig, (a1, a2) = plt.subplots(1, 2, figsize=(11, 3.8), gridspec_kw={"width_ratios": [1.3, 1]})
        ns = sorted(int(n) for n in sc["sizes"])
        for key, style, label in (("p50", "-o", "p50"), ("p95", "--o", "p95")):
            a1.plot(
                ns,
                [sc["sizes"][str(n)][key] for n in ns],
                style,
                color=OURS,
                lw=2,
                ms=6,
                label=label,
                markeredgecolor=SURF,
                markeredgewidth=1.5,
            )
        for n in ns:
            v = sc["sizes"][str(n)]
            a1.annotate(
                f"{v['p50']:.1f} / {v['p95']:.1f} ms",
                (n, v["p95"]),
                xytext=(0, 8),
                textcoords="offset points",
                ha="center",
                fontsize=8,
                color=INK,
            )
        a1.set_xscale("log")
        a1.set_xticks(ns, [f"{n:,}" for n in ns])
        a1.set_ylim(0, max(sc["sizes"][str(n)]["p95"] for n in ns) * 1.35)
        a1.set_xlabel("memories in one namespace (log)")
        a1.set_ylabel("retrieve() ms")
        a1.set_title("Latency vs namespace size (exact search, no index)", loc="left")
        a1.legend(loc="upper left", fontsize=8)
        sw = sc["switch"]
        labels = list(sw)
        a2.barh(labels, [sw[k]["p50"] for k in labels], color=[OURS, MUTED], height=0.5)
        for i, k in enumerate(labels):
            a2.annotate(
                f"p50 {sw[k]['p50']:.1f} ms, p95 {sw[k]['p95']:.1f} ms",
                (sw[k]["p50"], i),
                xytext=(4, -3),
                textcoords="offset points",
                fontsize=8,
                color=INK,
            )
        a2.set_xlim(0, max(sw[k]["p95"] for k in labels) * 1.6)
        a2.invert_yaxis()
        a2.set_xlabel("retrieve() ms, round-robin over 50 users")
        a2.set_title("Switching between users/tenants", loc="left")
        fig.tight_layout()
        fig.savefig(R / "scale.png", dpi=150)
        plt.close(fig)
    sr, mh, adv = load("scale_recall_e5.json"), load("households_e5.json"), load("adversarial_e5.json")
    if sr and mh and adv:
        fig, (a1, a2, a3) = plt.subplots(1, 3, figsize=(14, 4))
        ns_ = sorted(int(n) for n in sr["sizes"])
        a1.plot(ns_, [sr["sizes"][str(n)]["p50"] for n in ns_], "-o", color=OURS, lw=2, label="p50 ms")
        a1.plot(ns_, [sr["sizes"][str(n)]["p95"] for n in ns_], "--o", color=OURS, lw=2, label="p95 ms")
        for n in ns_:
            v = sr["sizes"][str(n)]
            a1.annotate(
                f"recall {v['recall']:.2f}", (n, v["p95"]), xytext=(0, 8), textcoords="offset points", ha="center", fontsize=8, color=INK
            )
        a1.set_xscale("symlog", linthresh=10000)
        a1.set_xticks(ns_, [f"+{n // 1000}k" if n else "seed only" for n in ns_])
        a1.set_ylim(0, max(sr["sizes"][str(n)]["p95"] for n in ns_) * 1.4)
        a1.set_xlabel("other memories in her file")
        a1.set_ylabel("retrieve() ms")
        a1.set_title("One user, up to 100k memories", loc="left")
        a1.legend(loc="upper left", fontsize=8)
        bars = [("warm (40 users)", mh["warm_p50"], mh["warm_p95"]), ("random user of 2,000", mh["random_user_p50"], mh["random_user_p95"])]
        a2.barh([b[0] for b in bars], [b[1] for b in bars], color=[OURS, MUTED], height=0.5)
        for i, (_, p50, p95) in enumerate(bars):
            a2.annotate(f"p50 {p50:.1f} / p95 {p95:.1f} ms", (p50, i), xytext=(4, -3), textcoords="offset points", fontsize=8, color=INK)
        a2.set_xlim(0, max(b[2] for b in bars) * 1.8)
        a2.invert_yaxis()
        a2.set_xlabel("retrieve() ms")
        a2.set_title(
            f"{mh['households']:,} households / {mh['people']:,} people:\n{mh['leaked_items']} leaks in "
            f"{mh['queries_checked']} queries, {mh['per_namespace_kb']:.0f} KB RAM per hot user",
            loc="left",
            fontsize=10,
        )
        cats = list(adv["by_cat"])
        a3.barh(cats, [adv["by_cat"][c]["top1"] for c in cats], color=OURS, height=0.5)
        for i, c in enumerate(cats):
            a3.annotate(
                f"{adv['by_cat'][c]['top1']:.0%} (n={adv['by_cat'][c]['n']})",
                (adv["by_cat"][c]["top1"], i),
                xytext=(4, -3),
                textcoords="offset points",
                fontsize=8,
                color=INK,
            )
        a3.set_xlim(0, 1.3)
        a3.invert_yaxis()
        a3.set_xlabel("right answer first")
        a3.set_title("Adversarial personal memory", loc="left")
        fig.tight_layout()
        fig.savefig(R / "round5.png", dpi=150)
        plt.close(fig)
    qa = load("qa_e5.json")
    if qa:
        fig, axes = plt.subplots(1, 2, figsize=(11, 4.2))
        for ax, (key, title) in zip(axes, (("maga", "Maga-CM (51 questions)"), ("locomo", "LoCoMo-10 (100, stratified)"))):
            for n, r in qa[key].items():
                fam = n.split("@")[0]
                color = {"ours": OURS, "ours-k": OURS, "vector": VEC, "keyword": KEY}.get(fam, MUTED)
                ax.plot(
                    r["tokens"],
                    r["accuracy"],
                    "D" if fam.startswith("ours") else "s" if n == "full" else "o",
                    color=color,
                    ms=9,
                    markeredgecolor=SURF,
                    markeredgewidth=1.5,
                )
                label = {"full": "full context"}.get(n, n.replace("ours@800", "ours (default)").replace("ours-k@", "ours k="))
                dx, dy, ha = {
                    "ours-k@10": (8, 4, "left"),
                    "vector@10": (8, -20, "left"),
                    "ours@800": (-10, -14, "right") if key == "locomo" else (8, -4, "left"),
                }.get(n, (8, -4, "left"))
                ax.annotate(
                    f"{label}\n{r['accuracy']:.0%} at {r['tokens']:,.0f} tok",
                    (r["tokens"], r["accuracy"]),
                    xytext=(dx, dy),
                    textcoords="offset points",
                    fontsize=8,
                    color=INK,
                    ha=ha,
                )
            ax.set_xscale("log")
            ax.set_xlim(min(r["tokens"] for r in qa[key].values()) / 3, ax.get_xlim()[1] * 4)
            ax.set_ylim(0, 1)
            ax.set_xlabel("context tokens per query (log)")
            ax.set_ylabel("answer accuracy (LLM judge)")
            ax.set_title(title, loc="left")
        fig.suptitle(f"Answer accuracy per token (reader {qa['reader']}, judge {qa['judge']})", x=0.01, ha="left", fontweight="bold")
        fig.tight_layout()
        fig.savefig(R / "accuracy_vs_tokens.png", dpi=150)
        plt.close(fig)
    write_md(maga, loco, maga_g, loco_g, qa, sc)


def row(n, r, extra=""):
    return (
        f"| {n} | {r['recall']:.3f} | {r['hit']:.3f} | {r.get('precision', float('nan')):.3f} | {r['tokens']:,.0f} | "
        f"{(r['items'] or 0):.1f} | {r['p50']:.2f} | {r['p95']:.2f} |{extra}"
    )


def write_md(maga, loco, maga_g, loco_g, qa=None, sc=None):
    ep, tn, hh = load("episodic_e5.json"), load("tenants_e5.json"), load("household_e5.json")
    S = maga["systems"]
    o = S["ours@800"]
    L = [
        "# Context engine benchmark results",
        "",
        "Generated by `bench/context/charts.py` from `results/*.json` (run `bench/context/bench.py maga|locomo` first). "
        "Measured on the dev laptop (i9-10980HK, CPU only) while the emulator and five other agents were running, "
        "so latency numbers carry that load.",
        "",
        "## Headline",
        "",
    ]
    vk = S["vector@5"]
    L += [
        f"- **Maga-CM:** at the 800-token budget the backend sends, the engine finds **{o['recall']:.0%}** of the "
        f"needed facts using **{o['tokens']:.0f} tokens** ({o['items']:.1f} items, the always-on profile block "
        f"included). Plain vector top-5 finds {vk['recall']:.0%} with {vk['tokens']:.0f} tokens; full context finds "
        f"everything with {S['full']['tokens']:,.0f} tokens (**{S['full']['tokens'] / o['tokens']:.0f}x more**).",
        f"- **Speed:** retrieve p50 **{o['p50']:.1f} ms**, p95 **{o['p95']:.1f} ms** (target: 50 / 80 ms), "
        f"local only. A pack prefetched on a partial transcript comes back in {maga['memo_p50']:.2f} ms; a cold "
        f"namespace (first touch after a restart) in {maga['cold_p50']:.1f} ms p50.",
        f"- **Ack routing:** {o['none_routed']}/{o['none_total']} pure acknowledgements ('thank you Maga', 'haan "
        f"theek hai') skip retrieval (profile block only), with {o['false_none']} wrong skips.",
    ]
    if loco:
        Ls = loco["systems"]
        L += [
            f"- **LoCoMo-10** ({loco['n_questions']} questions, raw turns, no LLM extraction): at k=10 ours recalls "
            f"**{Ls['ours-k@10']['recall']:.3f}** of the evidence turns vs {Ls['vector@10']['recall']:.3f} (vector) "
            f"and {Ls['keyword@10']['recall']:.3f} (BM25); at k=5 {Ls['ours-k@5']['recall']:.3f} vs "
            f"{Ls['vector@5']['recall']:.3f} / {Ls['keyword@5']['recall']:.3f}; the default adaptive pack recalls "
            f"{Ls['ours@800']['recall']:.3f} with {Ls['ours@800']['tokens']:.0f} tokens. A modest, honest gain: "
            "LoCoMo is English chit-chat with few entities, so the graph and alias channels have little to grip."
        ]
    if qa:
        m, lq = qa["maga"], qa["locomo"]
        L += [
            f"- **Answer accuracy** (reader {qa['reader']}, judge {qa['judge']}): on Maga-CM ours "
            f"{m['ours@800']['accuracy']:.0%} with {m['ours@800']['tokens']:.0f} tokens vs full context "
            f"{m['full']['accuracy']:.0%} with {m['full']['tokens']:,.0f}; vector top-5 {m['vector@5']['accuracy']:.0%}, "
            f"keyword top-5 {m['keyword@5']['accuracy']:.0%}. On LoCoMo (100 stratified questions) ours k=10 "
            f"{lq['ours-k@10']['accuracy']:.0%} with {lq['ours-k@10']['tokens']:.0f} tokens vs full context "
            f"{lq['full']['accuracy']:.0%} with {lq['full']['tokens']:,.0f} tokens "
            f"(**{lq['full']['tokens'] / lq['ours-k@10']['tokens']:.0f}x the tokens**); vector k=10 "
            f"{lq['vector@10']['accuracy']:.0%}; the default adaptive pack ({lq['ours@800']['tokens']:.0f} tokens) "
            f"scored {lq['ours@800']['accuracy']:.0%}. With n=100 the noise is about +-5 points."
        ]
    if ep:
        E = ep["systems"]
        L += [
            f"- **Episodic memory** ({ep['n_questions']} questions over 2 days of conversations with actions, e.g. "
            f"'what did we do this morning', 'did I take my medicine', 'kal subah kaunsa bhajan lagaya tha'): recall "
            f"**{E['ours@800']['recall']:.3f}** (hit {E['ours@800']['hit']:.2f}) vs vector top-5 "
            f"{E['vector@5']['recall']:.3f} and keyword top-5 {E['keyword@5']['recall']:.3f}; p50 "
            f"**{E['ours@800']['p50']:.1f} ms**, p95 {E['ours@800']['p95']:.1f} ms. Without time parsing recall drops "
            f"to {E['-time']['recall']:.3f}."
        ]
    if tn:
        L += [
            f"- **Multi-tenant:** Maga's elder and a kirana-shop assistant in one engine, both with user id 'amma': "
            f"{tn['queries_checked']} queries asked in both tenants, **{tn['leaked_items']} items leaked** across. "
            f"Switching tenant on every query costs p50 {tn['alternating']['p50']:.1f} ms vs "
            f"{tn['same_tenant']['p50']:.1f} ms staying in one (both warm); a cold switch (namespace not in RAM) "
            f"{tn['cold_switch']['p50']:.1f} ms."
        ]
    if hh:
        H = hh["systems"]["ours (routed)"]
        U = hh["systems"]["ours (no routing)"]
        L += [
            f"- **Household + intent routing** (Amma, Appa and guardian Siddarth; {hh['n_questions']} questions "
            f"asked as different members): intent picked right **{H['intent_acc']:.0%}**, recall **{H['recall']:.3f}** "
            f"with **{H['tokens']:.0f} tokens** per pack (unrouted: {U['recall']:.3f} with {U['tokens']:.0f}), "
            f"**{H['leaks']} leaks** of one elder's personal facts into the other's packs, p50 **{H['p50']:.1f} ms** / "
            f"p95 {H['p95']:.1f} ms. One node per person: {hh['entities'].get('Siddarth')} entity for Siddarth across "
            f"both parents' entries and aliases, {hh['entities'].get('Ravi')} for two different Ravis."
            + (
                f" Relation words resolve for the asker: 'call my wife/husband/son' top-1 right "
                f"{min(r['top1'] for r in hh['relations'].values()):.0%} ({hh['relations']['household first']['cases']} "
                "cases x 2 write orders)."
                if hh.get("relations")
                else ""
            )
        ]
    L += ["", "![recall vs tokens](recall_vs_tokens.png)", "", "![latency](latency.png)", ""]
    if qa:
        L += ["![accuracy vs tokens](accuracy_vs_tokens.png)", "", "| set | system | accuracy | tokens | n |", "|---|---|---|---|---|"]
        for key in ("maga", "locomo"):
            for n, r in qa[key].items():
                L.append(f"| {key} | {n} | {r['accuracy']:.3f} | {r['tokens']:,.0f} | {r['n']} |")
        L.append("")
    L += [
        f"## Maga-CM ({maga['n_items']} memories, {maga['n_questions']} questions, embedder {maga['embedder']})",
        "",
        "Seed: `bench/context/data/amma_seed.json` (family, doctor, neighbour, medicines incl. a changed dose, "
        "routines, preferences, ~2 weeks of episodes). Questions are English (as the speech-to-English pivot "
        "delivers them), Hinglish, Devanagari and code-mixed, each labelled with the memories it needs. "
        "Multi-script keywords were generated once at write time by Haiku 5.5 (`bench.py keywords`, cached in "
        "`data/amma_keywords.json`). Recall = share of gold memories in the pack; precision = share of returned "
        "items that are gold (the profile block counts against it).",
        "",
        "| system | recall | hit | precision | tokens | items | p50 ms | p95 ms |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for n in [
        "ours@300",
        "ours@600",
        "ours@800",
        "ours@1200",
        "ours-k@1",
        "ours-k@3",
        "ours-k@5",
        "ours-k@10",
        "vector@1",
        "vector@3",
        "vector@5",
        "vector@10",
        "keyword@1",
        "keyword@3",
        "keyword@5",
        "keyword@10",
        "full",
    ]:
        L.append(row(n, S[n]))
    L += [
        "",
        "By question type (ours@800): " + ", ".join(f"{k} {v:.2f}" for k, v in o["by_type"].items()),
        "",
        "### Ablation",
        "",
        "Ranking quality with one piece removed, at a fixed 3 and 5 items (profile off), so every row costs the same tokens:",
        "",
        "![ablation](ablation.png)",
        "",
        "| variant | recall@3 | recall@5 | hit@5 | precision@5 |",
        "|---|---|---|---|---|",
    ]
    for p in ["", "dense", "bm25", "entity", "graph", "time", "aliases", "priors"]:
        a3, a5 = (S[f"ours-k@{k}"] if not p else S[f"-{p}@{k}"] for k in (3, 5))
        L.append(
            f"| {'full engine' if not p else 'without ' + p} | {a3['recall']:.3f} | {a5['recall']:.3f} | "
            f"{a5['hit']:.3f} | {a5['precision']:.3f} |"
        )
    L += [
        "",
        "Packing at budget 800:",
        "",
        "| variant | recall | hit | precision | tokens | items | p50 ms | p95 ms |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for n in ["ours@800", "-profile", "-adaptive cut"]:
        L.append(row("full engine" if n == "ours@800" else "without " + n[1:], S[n]))
    L += [
        "",
        "Adaptive cut sweep (stop when a fact scores below cut x the top score; default 0.4):",
        "",
        "| cut | recall | hit | precision | tokens | items | p50 ms | p95 ms |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for n in ["cut 0.2", "cut 0.3", "ours@800", "cut 0.5", "cut 0.6"]:
        if n in S:
            L.append(row("0.4 (default)" if n == "ours@800" else n[4:], S[n]))
    L += ["", "![by script](by_script.png)", ""]
    if maga_g:
        g = maga_g["systems"]
        L += [
            "### Embedder: e5-small int8 (118 MB) vs embeddinggemma-300m fp32 (1.2 GB)",
            "",
            f"(embeddinggemma run at adaptive cut {maga_g.get('cut', 0.6)}; the fixed-k columns don't depend on it)",
            "",
            "| embedder | ours@800 recall | tokens | ours-k@5 recall | vector@5 recall | p50 ms | p95 ms |",
            "|---|---|---|---|---|---|---|",
            f"| e5-small | {o['recall']:.3f} | {o['tokens']:.0f} | {S['ours-k@5']['recall']:.3f} | "
            f"{S['vector@5']['recall']:.3f} | {o['p50']:.2f} | {o['p95']:.2f} |",
            f"| embeddinggemma | {g['ours@800']['recall']:.3f} | {g['ours@800']['tokens']:.0f} | "
            f"{g['ours-k@5']['recall']:.3f} | {g['vector@5']['recall']:.3f} | {g['ours@800']['p50']:.2f} | "
            f"{g['ours@800']['p95']:.2f} |",
            "",
        ]
    if loco:
        Ls = loco["systems"]
        L += [
            f"## LoCoMo-10 ({loco['n_turns']:,} turns, {loco['n_questions']:,} questions, categories 1-4)",
            "",
            "Each conversation is its own namespace; each turn is one memory with speaker and capitalized-word "
            "entities (no LLM extraction, so this tests the read path alone). Recall = share of the evidence "
            "dia_ids retrieved. Dataset: snap-research/locomo, CC BY-NC 4.0, downloaded by `bench.py locomo`.",
            "",
            "| system | recall | hit | tokens | items | p50 ms | p95 ms | multi-hop | temporal | open-domain | single-hop |",
            "|---|---|---|---|---|---|---|---|---|---|---|",
        ]
        for n, r in Ls.items():
            if n == "full":
                continue
            c = r["by_cat"]
            L.append(
                f"| {n} | {r['recall']:.3f} | {r['hit']:.3f} | {r['tokens']:,.0f} | {r['items']:.1f} | "
                f"{r['p50']:.2f} | {r['p95']:.2f} | {c['multi-hop']:.2f} | {c['temporal']:.2f} | "
                f"{c['open-domain']:.2f} | {c['single-hop']:.2f} |"
            )
        L.append(f"| full context | 1.000 | 1.000 | {Ls['full']['tokens']:,.0f} | all | 0 | 0 | 1 | 1 | 1 | 1 |")
        if loco_g:
            G = loco_g["systems"]
            L += [
                "",
                "With embeddinggemma-300m: "
                + ", ".join(f"{n} {G[n]['recall']:.3f}" for n in ("ours-k@5", "ours-k@10", "vector@5", "vector@10") if n in G),
            ]
    if ep:
        E = ep["systems"]
        L += [
            "",
            "## Episodic memory: 'what did we do this morning?'",
            "",
            "`data/amma_recent.json`: 14 conversations over Fri-Sat in the backend's episode format (her lines in "
            "the English pivot, Maga's replies in Hindi, actions such as `played 'Shree Hanuman Chalisa' on "
            "YouTube`), written on top of the 2-week seed (89 memories in all), with write-time keywords from the "
            "background LLM call. Questions are asked at Sat 18:30 and parse आज/कल/सुबह/शाम/दोपहर/रात/अभी, "
            "this morning, last night and weekdays into time windows; 'did I ...?' with no time word leans on the "
            "last day. The recent-episodes block (last 2 conversations, compact) rides along only on "
            "conversational or temporal questions.",
            "",
            "| system | recall | hit | precision | tokens | items | p50 ms | p95 ms |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for n, r in E.items():
            L.append(row(n, r))
    if hh:
        H = hh["systems"]
        L += [
            "",
            "## Household, structured profile and intent routing",
            "",
            "`data/household.json`: one household (guardian `siddarth`, elders `amma` and `appa`), written with the "
            "contract's structured kinds (person, relation, doctor, medication, dose_event, condition, routine, "
            "preference, event). People, relations and doctors go to the shared family file; medicines, doses, "
            "routines and episodes to each person's own file. Each question is asked as a specific member and "
            "labelled with its intent; `forbid` lists the other elder's personal facts. A leak is any item from the "
            "other elder's file when the question doesn't name them, or any forbidden key.",
            "",
            "| system | recall | tokens | leaks | intent accuracy | p50 ms | p95 ms |",
            "|---|---|---|---|---|---|---|",
        ]
        for n, r in H.items():
            acc = f"{r['intent_acc']:.2f}" if n == "ours (routed)" else "n/a"
            L.append(f"| {n} | {r['recall']:.3f} | {r['tokens']:.0f} | {r['leaks']} | {acc} | {r['p50']:.2f} | {r['p95']:.2f} |")
        L += [
            "",
            "Per intent (routed):",
            "",
            "| intent | n | routed right | recall | tokens | p50 ms | p95 ms |",
            "|---|---|---|---|---|---|---|",
        ]
        for i, v in H["ours (routed)"]["by_intent"].items():
            rec = "empty pack (correct)" if v["recall"] is None else f"{v['recall']:.3f}"
            L.append(f"| {i} | {v['n']} | {v['routed_ok']:.2f} | {rec} | {v['tokens']:.0f} | {v['p50']:.2f} | {v['p95']:.2f} |")
        if hh.get("relations"):
            L += [
                "",
                "Relation resolution (the backend's repro: 'call my wife / husband / son' from each elder, English, "
                "Hindi, Hinglish; the right person must come first, phrased for the asker, e.g. 'Amma is your wife. "
                "Phone: ...'):",
                "",
                "| write order | cases | top-1 right | phrased for the asker | p50 ms |",
                "|---|---|---|---|---|",
            ]
            for order, r in hh["relations"].items():
                L.append(f"| {order} | {r['cases']} | {r['top1']:.0%} | {r['asker_phrasing']:.0%} | {r['p50']:.2f} |")
        L += [
            "",
            "Event extraction (live, gpt-5.4-mini, `python -m context.extract`): 'मैंने दवाई ले ली' at 21:20 -> "
            "dose_event Metformin taken (2.8 s, background), and the medicine pack then says 'Metformin 500 mg - "
            "taken at 09:20 PM'; 'Siddarth ka phone aaya tha' -> a call event linked to Siddarth (1.4 s).",
        ]
    sr, mh, adv = load("scale_recall_e5.json"), load("households_e5.json"), load("adversarial_e5.json")
    if sr or mh or adv:
        L += ["", "## Scale, many households, adversarial (docs/decisions.md #48)", "", "![round 5](round5.png)", ""]
    if sr:
        L += [
            "One user's file holding the 75-memory Maga seed plus 10k-100k other memories (real LoCoMo turns with "
            "their real embeddings, resampled with a little noise), all 51 Maga questions through the default "
            "routed pack:",
            "",
            "| other memories | recall | tokens | p50 ms | p95 ms | cold load ms | process RSS MB |",
            "|---|---|---|---|---|---|---|",
        ]
        for n in sorted(int(x) for x in sr["sizes"]):
            v = sr["sizes"][str(n)]
            L.append(
                f"| {n:,} | {v['recall']:.3f} | {v['tokens']:.0f} | {v['p50']:.2f} | {v['p95']:.2f} | "
                f"{v['load_ms']:.0f} | {v['rss_mb']:.0f} |"
            )
        L.append("")
    if mh:
        L += [
            f"{mh['households']:,} households, {mh['people']:,} people ({mh['files']:,} SQLite files, "
            f"{mh['disk_mb']:.0f} MB on disk) in one engine with an LRU of 50 hot namespaces:",
            "",
            f"- Isolation: {mh['queries_checked']} queries from 300 random elders, **{mh['leaked_items']} items** from "
            "another household or from the other elder's medicines/routines.",
            f"- Latency: a random user (mostly a cold open) p50 {mh['random_user_p50']:.1f} / p95 "
            f"{mh['random_user_p95']:.1f} ms; a warm working set of 40 users p50 {mh['warm_p50']:.1f} / p95 "
            f"{mh['warm_p95']:.1f} ms.",
            f"- RAM: {mh['rss_lru50_mb']:.0f} MB with 50 hot namespaces; {mh['rss_all_hot_mb']:.0f} MB with all "
            f"2,000 elders hot, about {mh['per_namespace_kb']:.0f} KB per hot user (the embedder is ~120 MB of that "
            "baseline).",
            "",
        ]
    if adv:
        L += [
            f"Adversarial personal memory ({adv['n']} questions: look-alike names Ravi / Ravi Kumar / Ravindra, "
            "Lakshmi / Laxmi, Dr. Sharma / Sharma ji; code-mix and aliases; changed facts where the newest must win "
            "and the old one must not appear unmarked; past references to the exact video/link/place): right answer "
            f"first **{adv['top1']:.0%}**, p50 {adv['p50']:.1f} / p95 {adv['p95']:.1f} ms.",
            "",
            "| category | n | right first |",
            "|---|---|---|",
        ]
        for c, v in adv["by_cat"].items():
            L.append(f"| {c} | {v['n']} | {v['top1']:.0%} |")
        L.append("")
    if tn:
        L += [
            "",
            "## Multi-tenant demo",
            "",
            "Tenant `bench` (Maga's elder, the 2-week seed) and tenant `shop` (a kirana-shop assistant, "
            "`data/shop_seed.json`) in the same engine and process, both with user id `amma`. Every Maga and shop "
            "question was asked in both tenants; an item from the other tenant counts as a leak.",
            "",
            f"- Files: {', '.join('`' + f + '`' for f in tn['files'])} (one SQLite file per tenant/user)",
            f"- Isolation: {tn['queries_checked']} queries, {tn['leaked_items']} leaked items",
            f"- Shop tenant recall {tn['shop_recall']:.2f} at {tn['shop_tokens']:.0f} tokens",
            f"- Latency, warm: same tenant p50 {tn['same_tenant']['p50']:.2f} / p95 {tn['same_tenant']['p95']:.2f} ms; "
            f"alternating tenants p50 {tn['alternating']['p50']:.2f} / p95 {tn['alternating']['p95']:.2f} ms; "
            f"cold switch p50 {tn['cold_switch']['p50']:.2f} / p95 {tn['cold_switch']['p95']:.2f} ms",
            "",
            "'Call Ravi' means the son in one tenant and a customer with credit in the other:",
            "",
        ]
        for t, v in tn["example"].items():
            L += [f"`{t}/amma` (first 3 items):", "", "```", *v.splitlines()[:3], "```", ""]
    if sc:
        L += [
            "",
            "## Scale and tenant switching (synthetic memories, real query embedding)",
            "",
            "![scale](scale.png)",
            "",
            "| memories | p50 ms | p95 ms | cold load ms |",
            "|---|---|---|---|",
        ]
        for n in sorted(int(x) for x in sc["sizes"]):
            v = sc["sizes"][str(n)]
            L.append(f"| {n:,} | {v['p50']:.2f} | {v['p95']:.2f} | {v['load_ms']:.0f} |")
        L += [""] + [f"- {k}: p50 {v['p50']:.2f} ms, p95 {v['p95']:.2f} ms" for k, v in sc["switch"].items()]
    L += [
        "",
        "## Honest caveats",
        "",
        "- Maga-CM is small (51 scored questions) and was written by us; the fusion constants (RRF k=10, adaptive "
        "cut 0.4) were tuned on it, so LoCoMo is the held-out check.",
        "- The QA judge is one run of an LLM (no averaging over runs), the LoCoMo QA subset is 100 questions, and "
        "the reader runs with reasoning off, so absolute accuracies sit below published LoCoMo numbers; compare "
        "systems within this table only.",
        "- LoCoMo memories here are raw turns (no LLM extraction), the hardest setting for the engine.",
        "- The graph channel (PPR) costs top-3/top-5 ranking on Maga-CM (it brings in multi-hop neighbours that push "
        "out direct hits) but raises multi-hop recall inside the budget (0.75 -> 0.88, e.g. 'call the person who has "
        "my spare key' -> the neighbour's phone) and LoCoMo k=10 recall a little, so it stays on. Weighting it 0.5 "
        "fixes top-3 but loses the multi-hop wins.",
        "- On LoCoMo the recency/importance priors cost ~2 points (`ours-k@10 -priors` row): they are tuned for a live "
        "assistant, where recent and important things matter, not for a quiz over months-old chit-chat.",
        "- Answer accuracy (QA tables) was measured before intent routing and the household work; the retrieval "
        "numbers above are from the current engine. LoCoMo recall moved from 0.660 to 0.635 at budget 800 with "
        "routing (its 'did ...' questions now also lean on the last day), still above vector search.",
        "- The adversarial set was written and fixed in the same hour (two misses fixed: whole names beat name parts, "
        "and 'do that again' takes the newest action), so 100% there is an upper bound too.",
        "- The household question set and the intent rules were written by the same session, so 100% routing "
        "there is an upper bound; the prototype fallback (embedding similarity) only decides queries no rule covers.",
        "- The episodic and multi-tenant runs were measured at a load average of ~20 on 16 threads (the whole team "
        "building at once), so their latencies are pessimistic.",
        "- Latency was measured with other heavy processes on the machine; on an idle machine e5-small embeds "
        "in ~2.6 ms (docs/research/context-engines.md).",
    ]
    (R / "RESULTS.md").write_text("\n".join(L) + "\n")


if __name__ == "__main__":
    main()
