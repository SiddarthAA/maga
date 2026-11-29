"use client";
import { useEffect, useState } from "react";
import { api, clock, dayName, loadTraces, useParents, type Memory, type Trace } from "@/lib/maga";
import { cn } from "@/lib/utils";
import { episodeLines, type Line } from "../day";
import { Chip, PageTitle, ParentTabs } from "../ui";
import { WhatMagaLookedAt } from "../xray";

const norm = (t: string) => t.toLowerCase().replace(/[^\p{L}\p{N} ]/gu, "").trim();
/** Pair each Maga reply with the context trace of the question it answered: same words if we can, else in order. */
function traceFor(lines: Line[], traces: Trace[]): (Trace | undefined)[] {
  const left = [...traces].sort((a, b) => a.ts - b.ts);
  return lines.map((l, i) => {
    const asked = lines.slice(0, i).reverse().find((x) => x.who !== "action");
    if (l.who !== "maga" || asked?.who !== "her" || !left.length) return undefined;
    const q = norm(asked.text);
    const k = Math.max(0, left.findIndex((t) => norm(t.query) === q || (q.length > 8 && norm(t.query).includes(q))));
    return left.splice(k, 1)[0];
  });
}

export default function Conversations() {
  const { parent } = useParents();
  const [eps, setEps] = useState<Memory[] | null>(null);
  const [traces, setTraces] = useState<Trace[]>([]);
  const [shown, setShown] = useState(parent);
  if (shown !== parent) { setShown(parent); setEps(null); } // another parent: back to loading (React's "adjust state on a prop change")
  useEffect(() => {
    if (!parent) return;
    loadTraces(parent.id, 200).then((t) => setTraces(t ?? []));
    api<Memory[]>(`/users/${parent.id}/memory?kind=episode&limit=20`).then((m) => setEps((m ?? []).filter((x) => x.kind === "episode").sort((a, b) => b.ts - a.ts)));
  }, [parent]);
  return (
    <>
      <PageTitle title="Conversations" lede={`What ${parent?.name ?? "they"} and Maga talked about, and what Maga did.`}><ParentTabs /></PageTitle>
      {eps === null && <div className="panel h-48 animate-pulse" />}
      {eps?.length === 0 && <p className="panel p-6 text-muted-foreground">No conversations yet. When {parent?.name} talks to Maga, the conversation appears here.</p>}
      <div className="space-y-6">
        {eps?.map((e, n) => {
          const lines = episodeLines(e.text);
          const from = eps[n + 1]?.ts ?? e.ts - 3 * 3600;
          const tr = traceFor(lines, traces.filter((t) => t.ts > from && t.ts <= e.ts + 120));
          return (
            <article key={e.id} className="panel p-5 sm:p-6">
              <h2 className="text-[13px] text-muted-foreground">{dayName(e.ts)}, {clock(e.ts)}</h2>
              <ol className="mt-4 space-y-3">
                {lines.map((l, i) => l.who === "action" ? (
                  <li key={i} className="flex justify-center"><Chip className="max-w-full whitespace-normal text-center">{l.text}</Chip></li>
                ) : (
                  <li key={i} className={cn("flex flex-col gap-1", l.who === "maga" ? "items-end" : "items-start")}>
                    <p className={cn("max-w-[80%] rounded-2xl px-4 py-2.5 text-[15px] leading-relaxed", l.who === "maga" ? "rounded-br-md bg-foreground text-background" : "rounded-bl-md bg-secondary")}>
                      <span className="sr-only">{l.who === "maga" ? "Maga: " : `${parent?.name}: `}</span>{l.text}
                    </p>
                    {tr[i] && <WhatMagaLookedAt t={tr[i]!} />}
                  </li>
                ))}
              </ol>
            </article>
          );
        })}
      </div>
    </>
  );
}
