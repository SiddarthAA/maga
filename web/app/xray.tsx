"use client";
import { useState } from "react";
import { ChevronDown } from "lucide-react";
import { WHY, type Trace } from "@/lib/maga";
import { cn } from "@/lib/utils";
import { Chip } from "./ui";

/** Tokens read against the budget: a thin bar so "a few hundred, not everything" is visible at a glance. */
export function TokenBar({ used, budget, className }: { used: number; budget: number; className?: string }) {
  const pct = budget ? Math.min(100, (used / budget) * 100) : 0;
  return (
    <div className={className}>
      <p className="tnum text-[13px] text-muted-foreground"><b className="font-semibold text-foreground">{used.toLocaleString("en-IN")}</b> of {budget.toLocaleString("en-IN")} tokens read</p>
      <div className="mt-1.5 h-1.5 rounded-full bg-secondary" aria-hidden><div className="h-full rounded-full bg-highlight" style={{ width: `max(4px, ${pct}%)` }} /></div>
    </div>
  );
}

/** The facts one answer used, with which signal found each. */
export function TraceFacts({ t }: { t: Trace }) {
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-[13px] text-muted-foreground">
        <Chip>Intent: {t.intent.replace(/_/g, " ")}</Chip>
        <span className="tnum">found in {Math.round(t.latency_ms)} ms</span>
      </div>
      <TokenBar used={t.used_tokens} budget={t.budget} />
      {!!t.known_tokens && <p className="tnum text-[13px] text-muted-foreground">Out of {t.known_tokens.toLocaleString("en-IN")} tokens{t.known_facts ? ` (${t.known_facts.toLocaleString("en-IN")} facts)` : ""} Maga knows about them.</p>}
      <ul className="rows">
        {t.items.map((it) => (
          <li key={it.id} className="flex items-start gap-3 py-2 text-[15px]">
            <span className="w-[112px] shrink-0 pt-0.5"><Chip className="text-[12px]">{WHY[it.why] ?? it.why}</Chip></span>
            <span className="min-w-0 flex-1">{it.text}</span>
          </li>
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
      {open && <div className="mt-2 w-full max-w-[560px] rounded-xl bg-secondary/60 p-4 text-left ring-1 ring-border"><TraceFacts t={t} /></div>}
    </div>
  );
}
