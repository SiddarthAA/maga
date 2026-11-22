"use client";
import { useState, type ReactNode } from "react";
import { ChevronDown } from "lucide-react";
import { type Trace, type TraceItem } from "@/lib/maga";
import { cn } from "@/lib/utils";

// How the engine found each fact, in plain words (graph = linked, keyword = words, vector = meaning).
const WHY_WORD: Record<string, string> = {
  graph: "linked", bm25: "words", keyword: "words", vector: "meaning", semantic: "meaning", recent: "recent", profile: "profile", now: "right now",
};
const WHY_HINT: Record<string, string> = {
  linked: "Found by following her family links", words: "Matched the words she used", meaning: "Matched what she meant",
  recent: "Happened recently", profile: "Part of her profile", "right now": "About this moment",
};
// What kind of fact it is, as a son would say it.
const KIND: Record<string, string> = {
  contact: "Family", person: "Family", relation: "Family", medication: "Medicines", dose_event: "Medicines taken", condition: "Health",
  doctor: "Doctors", place: "Places", routine: "Routines", preference: "Likes", episode: "Past conversations", action: "Things Maga did",
  profile: "About her", now: "Right now",
};
const cap = (t: string) => (t ? t[0].toUpperCase() + t.slice(1) : t);
const n = (v: number) => v.toLocaleString("en-IN");
const ms = (v: number) => (v < 1 ? "under 1" : n(Math.round(v)));

export function WhyChip({ why }: { why: string }) {
  const w = WHY_WORD[why] ?? why;
  return <span title={WHY_HINT[w]} className="inline-flex shrink-0 items-center rounded-full bg-secondary px-2 py-px text-[12px] text-muted-foreground">{w}</span>;
}

/** Tokens read against the budget: a thin bar so "a few hundred, not everything" is visible at a glance. */
export function TokenBar({ used, budget, className }: { used: number; budget: number; className?: string }) {
  const pct = budget ? Math.min(100, (used / budget) * 100) : 0;
  return (
    <div className={className}>
      <p className="tnum text-[13px] text-muted-foreground"><b className="font-semibold text-foreground">{n(used)}</b> of {n(budget)} tokens sent to the model</p>
      <div className="mt-1.5 h-1.5 rounded-full bg-secondary" aria-hidden><div className="h-full rounded-full bg-highlight" style={{ width: `max(4px, ${pct}%)` }} /></div>
    </div>
  );
}

const groupByKind = (items: TraceItem[]) => {
  const out = new Map<string, TraceItem[]>();
  for (const it of items) { const k = KIND[it.kind] ?? "Other"; out.set(k, [...(out.get(k) ?? []), it]); }
  return [...out];
};

/** The facts one answer used, grouped, each with how it was found (compact, for inline use). */
export function TraceFacts({ t }: { t: Trace }) {
  return (
    <div className="space-y-3">
      <p className="tnum text-[13px] text-muted-foreground">Searched in {ms(t.latency_ms)} ms{t.known_facts ? `, out of ${n(t.known_facts)} facts Maga knows` : ""}.</p>
      <TokenBar used={t.used_tokens} budget={t.budget} />
      <ul className="rows">
        {t.items.map((it) => (
          <li key={it.id} className="flex items-baseline gap-3 py-2 text-[15px]"><span className="min-w-0 flex-1">{cap(it.text)}</span><WhyChip why={it.why} /></li>
        ))}
      </ul>
      {t.skipped > 0 && <p className="text-[13px] text-muted-foreground">Left out <span className="tnum">{t.skipped}</span> other {t.skipped === 1 ? "fact" : "facts"} that weren&apos;t needed for this question.</p>}
    </div>
  );
}

function Stage({ node, children, last }: { node: string; children: ReactNode; last?: boolean }) {
  return (
    <li className={cn("relative pl-8", !last && "pb-9")}>
      {!last && <span aria-hidden className="absolute bottom-0 left-[5px] top-4 w-px bg-border" />}
      <span aria-hidden className={cn("absolute left-0 top-[11px] size-[11px] rounded-full ring-4 ring-background", node)} />
      {children}
    </li>
  );
}
const Big = ({ children }: { children: ReactNode }) => <b className="tnum font-display text-[31px] font-semibold leading-none tracking-tight">{children}</b>;
const Bar = ({ pct, className }: { pct: number; className: string }) => (
  <div className="mt-3 h-2 rounded-full bg-secondary" aria-hidden><div className={cn("h-full rounded-full transition-[width] duration-700 motion-reduce:transition-none", className)} style={{ width: `max(6px, ${Math.min(100, pct)}%)` }} /></div>
);

/** One retrieval as a funnel: everything she has, how fast it was searched, the few facts picked, the rest left out, what the model got. */
export function TraceFunnel({ t }: { t: Trace }) {
  const known = t.known_facts ?? t.items.length + t.skipped;
  const share = (v: number) => (known ? (v / known) * 100 : 0);
  return (
    <ol aria-label="How Maga found what to say">
      <Stage node="bg-foreground/25">
        <p className="text-[17px]"><Big>{n(known)}</Big> facts Maga knows about her</p>
        <Bar pct={100} className="bg-foreground/20" />
      </Stage>
      <Stage node="bg-foreground/25">
        <p className="text-[17px]">Searched in <Big>{ms(t.latency_ms)}</Big> ms</p>
        <p className="mt-1 text-[13px] text-muted-foreground">By linked people and places, by her words, and by what she meant.</p>
      </Stage>
      <Stage node="bg-highlight">
        <p className="text-[17px]"><Big>{t.items.length}</Big> picked</p>
        <Bar pct={share(t.items.length)} className="bg-highlight" />
        <div className="mt-5 space-y-5">
          {groupByKind(t.items).map(([label, items]) => (
            <section key={label}>
              <h4 className="text-[13px] font-medium text-muted-foreground">{label}</h4>
              <ul className="mt-1.5 space-y-2">
                {items.map((it) => <li key={it.id} className="flex items-baseline gap-3 text-[15px] leading-snug"><span className="min-w-0 flex-1">{cap(it.text)}</span><WhyChip why={it.why} /></li>)}
              </ul>
            </section>
          ))}
        </div>
      </Stage>
      <Stage node="bg-border">
        <p className="text-[17px] text-muted-foreground"><Big>{n(t.skipped)}</Big> left out</p>
        <p className="mt-1 text-[13px] text-muted-foreground">Not needed for this question, so the model never saw them.</p>
      </Stage>
      <Stage node="bg-good-dot" last>
        <p className="text-[17px]"><Big>{n(t.used_tokens)}</Big> of {n(t.budget)} tokens sent to the model</p>
        <Bar pct={t.budget ? (t.used_tokens / t.budget) * 100 : 0} className="bg-good-dot" />
      </Stage>
    </ol>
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
      {open && <div className="mt-2 w-full max-w-[560px] rounded-xl bg-secondary/60 p-4 text-left ring-1 ring-border"><TraceFacts t={t} /></div>}
    </div>
  );
}
