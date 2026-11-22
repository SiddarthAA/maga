"use client";
import { useEffect, useState } from "react";
import { api, APPS, clock, dayName, loadTraces, useParents, type Memory, type Trace } from "@/lib/maga";
import { cn } from "@/lib/utils";
import { Chip, PageTitle, ParentTabs } from "../ui";
import { WhatMagaLookedAt } from "../xray";

// "Action: opened com.google.android.apps.maps (failed: blocked by family settings)" -> plain words
function action(t: string) {
  const fail = t.match(/\(failed: ([^)]+)\)/);
  t = t.replace(/\s*\((ok|failed[^)]*)\)\s*$/, "").replace(/com\.[\w.]+/g, (pkg) => APPS[pkg] ?? (/maps/.test(pkg) ? "Maps" : pkg.split(".").at(-1)!));
  t = t.replace(/^alerted the family\s*(\((info|attention|critical)\))?\s*:?\s*/i, "Told Siddarth: ").replace(/\s*\((info|attention|critical)\)/gi, "");
  t = t.replace(/^media pause$/, "Paused the video").replace(/^media play$/, "Resumed the video").replace(/^media next$/, "Next video");
  t = t[0].toUpperCase() + t.slice(1);
  return fail ? `${t.replace(/^Opened/, "Couldn't open")}: ${fail[1].replace("family settings", "your settings")}` : t;
}
type Line = { who: "her" | "maga" | "action"; text: string };
function parse(text: string, user: string): Line[] {
  return text.split("\n").slice(1).map((l): Line | null => {
    const m = l.match(/^([^:]{1,20}):\s*(.*)$/);
    if (!m) return null;
    const who = m[1].toLowerCase();
    if (who === "action") return { who: "action", text: action(m[2]) };
    return { who: who === "maga" ? "maga" : who === user || who === "her" ? "her" : "her", text: m[2] };
  }).filter((x): x is Line => !!x && !!x.text);
}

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
  useEffect(() => {
    if (!parent) return;
    setEps(null);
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
          const lines = parse(e.text, parent!.id);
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
