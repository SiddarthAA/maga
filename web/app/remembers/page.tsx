"use client";
import { useEffect, useState } from "react";
import { api, clock, dayName, loadTraces, useParents, WHY, type Memory, type Trace } from "@/lib/maga";
import { PageTitle, ParentTabs } from "../ui";
import { TraceFacts } from "../xray";

const median = (xs: number[]) => { const s = [...xs].sort((a, b) => a - b); return s.length ? s[Math.floor(s.length / 2)] : 0; };

export default function Remembers() {
  const { parent } = useParents();
  const [traces, setTraces] = useState<Trace[] | null | undefined>(undefined);
  const [estimate, setEstimate] = useState(0);
  const [shown, setShown] = useState(parent);
  if (shown !== parent) { setShown(parent); setTraces(undefined); } // another parent: back to loading
  useEffect(() => {
    if (!parent) return;
    loadTraces(parent.id, 20).then((t) => setTraces(t && [...t].sort((a, b) => b.ts - a.ts)));
    // fallback only, for traces without known_tokens: a rough size of everything Maga keeps (~4 characters per token)
    api<Memory[]>(`/users/${parent.id}/memory?limit=1000`).then((m) => setEstimate(Math.round((m ?? []).reduce((n, x) => n + x.text.length, 0) / 4)));
  }, [parent]);
  const name = parent?.name ?? "them";
  const read = median((traces ?? []).map((t) => t.used_tokens));
  const measured = traces?.find((t) => t.known_tokens)?.known_tokens; // the engine's own count, newest first
  const known = measured ?? estimate;
  const signals = Object.entries((traces ?? []).flatMap((t) => t.items).reduce<Record<string, number>>((a, it) => ({ ...a, [it.why]: (a[it.why] ?? 0) + 1 }), {})).sort((a, b) => b[1] - a[1]);

  return (
    <>
      <PageTitle title="How Maga remembers" lede={`Maga doesn't reread everything it knows about ${name} each time. For every question it picks the few facts that matter, and here you can see exactly which.`}><ParentTabs /></PageTitle>
      {traces === undefined && <div className="panel h-56 animate-pulse" />}
      {traces === null || traces?.length === 0 ? (
        <p className="panel p-6 text-muted-foreground">Nothing to show yet. {traces === null ? "The backend isn't sharing what Maga reads yet; this fills in once it does." : `The next time ${name} talks to Maga, you'll see what it looked at here.`}</p>
      ) : traces && (
        <>
          <section className="hero p-6 sm:p-10" aria-labelledby="scale">
            <h2 id="scale" className="font-display text-[25px] font-medium leading-snug sm:text-[31px]">
              For a typical question Maga reads <span className="tnum">{read.toLocaleString("en-IN")}</span> tokens{known > read ? <>, out of {measured ? "the" : "about"} <span className="tnum">{known.toLocaleString("en-IN")}</span> it knows about {name}</> : ""}.
            </h2>
            {known > read && (
              <div className="mt-6 space-y-3" aria-hidden>
                <div><p className="text-[13px] text-muted-foreground">Everything Maga knows</p><div className="mt-1 h-3 rounded-full bg-border" /></div>
                <div><p className="text-[13px] text-muted-foreground">What it reads for one question</p><div className="mt-1 h-3 rounded-full bg-highlight" style={{ width: `max(6px, ${(read / known) * 100}%)` }} /></div>
              </div>
            )}
            {signals.length > 0 && (
              <p className="mt-6 text-[15px] text-muted-foreground">How it found them: {signals.map(([w, n], i) => <span key={w}>{i > 0 && ", "}<b className="font-medium text-foreground">{WHY[w] ?? w}</b> <span className="tnum">{n}</span></span>)}.</p>
            )}
          </section>
          <h2 className="mb-3 mt-10 font-display text-[20px] font-semibold">Latest questions</h2>
          <ul className="space-y-4">
            {traces.map((t) => (
              <li key={t.id} className="panel p-5 sm:p-6">
                <p className="text-[13px] text-muted-foreground">{dayName(t.ts)}, {clock(t.ts)}</p>
                <p className="mb-4 mt-1 font-display text-[20px] font-medium">&ldquo;{t.query}&rdquo;</p>
                <TraceFacts t={t} />
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}
