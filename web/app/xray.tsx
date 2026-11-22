"use client";
import { useState } from "react";
import Link from "next/link";
import { ChevronDown } from "lucide-react";
import { type Trace } from "@/lib/maga";
import { cn } from "@/lib/utils";

// How the engine found each fact, in plain words (graph = linked, keyword = words, vector = meaning).
const WHY_WORD: Record<string, string> = {
  graph: "linked", bm25: "words", keyword: "words", vector: "meaning", semantic: "meaning", recent: "recent", profile: "profile", now: "right now",
};
const WHY_HINT: Record<string, string> = {
  linked: "Found by following her family links", words: "Matched the words she used", meaning: "Matched what she meant",
  recent: "Happened recently", profile: "Part of her profile", "right now": "About this moment",
};
const cap = (t: string) => (t ? t[0].toUpperCase() + t.slice(1) : t);
const n = (v: number) => v.toLocaleString("en-IN");
const ms = (v: number) => (v < 1 ? "under 1" : n(Math.round(v)));
export const knownOf = (t: Trace) => t.known_facts ?? t.items.length + t.skipped;

export function WhyChip({ why }: { why: string }) {
  const w = WHY_WORD[why] ?? why;
  return <span title={WHY_HINT[w]} className="inline-flex shrink-0 items-center rounded-full bg-secondary px-2 py-px text-[12px] text-muted-foreground">{w}</span>;
}

/** "13 of 214 facts · 359 of 800 tokens · 19 ms": one retrieval in a line. */
export function TraceNumbers({ t, className }: { t: Trace; className?: string }) {
  return (
    <p className={cn("tnum", className)}>
      <b className="font-semibold">{t.items.length}</b> of {n(knownOf(t))} facts · <b className="font-semibold">{n(t.used_tokens)}</b> of {n(t.budget)} tokens · <b className="font-semibold">{ms(t.latency_ms)}</b> ms
    </p>
  );
}

/** Tokens read against the budget: a thin bar so "a few hundred, not everything" is visible at a glance. */
export function TokenBar({ used, budget, className }: { used: number; budget: number; className?: string }) {
  const pct = budget ? Math.min(100, (used / budget) * 100) : 0;
  return (
    <div className={className}>
      <p className="tnum text-[13px] text-muted-foreground"><b className="font-semibold text-foreground">{n(used)}</b> of {n(budget)} tokens sent to the model</p>
      <div className="mt-1.5 h-1.5 rounded-full bg-secondary" aria-hidden><div className="h-full rounded-full bg-primary transition-[width] duration-700 motion-reduce:transition-none" style={{ width: `max(4px, ${pct}%)` }} /></div>
    </div>
  );
}

/** The facts one answer used, each with how it was found (compact, for inline use). */
export function TraceFacts({ t }: { t: Trace }) {
  return (
    <div className="space-y-3">
      <p className="tnum text-[13px] text-muted-foreground">Searched in {ms(t.latency_ms)} ms, out of {n(knownOf(t))} facts Maga knows.</p>
      <TokenBar used={t.used_tokens} budget={t.budget} />
      <ul className="divide-y divide-border">
        {t.items.map((it) => (
          <li key={it.id} className="flex items-baseline gap-3 py-2 text-[15px]"><span className="min-w-0 flex-1">{cap(it.text)}</span><WhyChip why={it.why} /></li>
        ))}
      </ul>
      {t.skipped > 0 && <p className="text-[13px] text-muted-foreground">Left out <span className="tnum">{t.skipped}</span> other {t.skipped === 1 ? "fact" : "facts"} that weren&apos;t needed for this question.</p>}
    </div>
  );
}

export function WhatMagaLookedAt({ t, align = "right" }: { t: Trace; align?: "left" | "right" }) {
  const [open, setOpen] = useState(false);
  return (
    <div className={cn("w-full", align === "right" && "flex flex-col items-end")}>
      <button onClick={() => setOpen(!open)} aria-expanded={open} className="inline-flex min-h-8 items-center gap-1 rounded-full px-2 text-[13px] text-muted-foreground hover:bg-secondary hover:text-foreground">
        What Maga looked at <span className="tnum">({t.items.length} {t.items.length === 1 ? "fact" : "facts"}, {t.used_tokens} tokens)</span>
        <ChevronDown className={cn("size-3.5 transition-transform", open && "rotate-180")} aria-hidden />
      </button>
      {open && (
        <div className="mt-2 w-full max-w-[560px] rounded-xl bg-card p-4 text-left ring-1 ring-border">
          <TraceFacts t={t} />
          <Link href={`/memory?trace=${encodeURIComponent(t.id)}`} className="mt-3 inline-block text-[13px] font-medium text-foreground underline decoration-primary decoration-2 underline-offset-4">See it in the memory graph</Link>
        </div>
      )}
    </div>
  );
}
