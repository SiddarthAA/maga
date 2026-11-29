"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Skeleton } from "@/components/ui/skeleton";
import { api, clock, clockOf, dayIdx, dueOf, istNow, loadBrief, loadDay, loadTraces, pronoun, slots, useParents, type Brief, type Day, type Dose, type Trace } from "@/lib/maga";
import { cn } from "@/lib/utils";
import { DayPath, DidRow, late, MedRing, rowsOf, sentence } from "../../day";
import { RecentTasks } from "../../tasks";

/** Seven days of doses: the share of scheduled slots marked taken, per day (a slot belongs to the day it was due). */
function Adherence({ day, week }: { day: Day; week: Dose[] }) {
  const today = dayIdx(istNow().midnight); // the clock is read in render like the rest of the day view; the 30 s poll re-renders it
  const days = Array.from({ length: 7 }, (_, i) => today - 6 + i).map((d) => {
    let due = 0, taken = 0;
    for (const m of day.meds) for (const t of m.times) {
      due++;
      if (week.some((x) => x.status === "taken" && x.medication.toLowerCase().startsWith(m.name.toLowerCase()) && JSON.stringify(dueOf(x.ts, m.times)) === JSON.stringify([d, t]))) taken++;
    }
    const label = new Date((d * 86400 - 5.5 * 3600) * 1000 + 6 * 3600 * 1000).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata", weekday: "short" });
    return { d, due, taken, label };
  });
  return (
    <div>
      <p className="text-[13px] text-muted-foreground">Last 7 days</p>
      <div className="mt-2 flex items-end gap-2" role="img" aria-label={days.map((x) => `${x.label}: ${x.taken} of ${x.due}`).join(", ")}>
        {days.map((x) => (
          <div key={x.d} className="flex flex-col items-center gap-1">
            <div className="relative h-14 w-6 overflow-hidden rounded-md bg-secondary">
              <div className={cn("absolute inset-x-0 bottom-0 rounded-md", x.d === today ? "bg-primary/60" : "bg-primary")} style={{ height: `${x.due ? (x.taken / x.due) * 100 : 0}%` }} />
            </div>
            <span className={cn("text-[11px]", x.d === today ? "font-medium text-foreground" : "text-muted-foreground")}>{x.label}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

function ParentPage() {
  const { id } = useParams<{ id: string }>();
  const { parents, setCurrent } = useParents();
  const parent = parents?.find((p) => p.id === id);
  const [day, setDay] = useState<Day | null>(null);
  const [brief, setBrief] = useState<Brief | null | undefined>(undefined);
  const [traces, setTraces] = useState<Trace[]>([]);
  const [week, setWeek] = useState<Dose[]>([]);
  const [note, setNote] = useState("");
  const [shown, setShown] = useState(id);
  if (shown !== id) { setShown(id); setDay(null); setBrief(undefined); } // another parent: back to loading
  useEffect(() => {
    if (!id) return;
    setCurrent(id);
    const mid = istNow().midnight;
    const load = () => loadDay(id, mid).then(setDay);
    load();
    loadBrief(id).then(setBrief);
    loadTraces(id, 60).then((t) => setTraces(t ?? []));
    api<Dose[]>(`/users/${id}/doses?since=${mid - 7 * 86400}`).then((d) => setWeek(d ?? []));
    const t = setInterval(load, 30_000);
    return () => clearInterval(t);
  }, [id]); // eslint-disable-line react-hooks/exhaustive-deps -- setCurrent is a new function each render; this runs per parent

  if (parents && !parent) return <p className="mt-10 text-muted-foreground">There&apos;s no one called that here. <Link href="/" className="underline">Go home</Link>.</p>;
  if (!parent || !day) return <div className="mt-8 max-w-[960px] space-y-4"><Skeleton className="h-14 w-2/3" /><Skeleton className="h-5 w-1/2" /><Skeleton className="h-32 w-full rounded-3xl" /></div>;

  const s = slots(day);
  const { st, head, sub, reason } = sentence(parent, day, s);
  const { him, her } = pronoun(parent, day.settings);
  const nudges = (brief?.nudges ?? []).filter((n) => n.text && !/^(no |nothing)|no (standing|notable|pattern)/i.test(n.text)).slice(0, 2);
  const rows = rowsOf(day, traces, him);
  const next = s.find((x) => x.status === "due");
  const remind = async () => { const ok = await api(`/users/${parent.id}/remind-now`, "POST", {}); setNote(ok ? `Maga is reminding ${parent.name} now.` : "Couldn't reach the phone. Try again in a moment."); };

  return (
    <div className="max-w-[1000px] pb-10">
      <section className="mt-6 rounded-[28px] border border-border bg-card px-6 py-8 sm:px-10" aria-labelledby="status">
        <h1 id="status" className={cn("font-display text-[40px] leading-[1.08] sm:text-[52px]", st === "alert" && "text-bad", st === "check" && "text-warn")}>{head}</h1>
        {st !== "ok" && <p className="mt-3 text-[18px]">{sub}</p>}
        {brief === undefined ? <Skeleton className="mt-3 h-5 w-3/4" /> : (brief?.brief || st === "ok") && <p className="mt-2 max-w-[680px] text-[17px] leading-relaxed text-muted-foreground">{brief?.brief || sub}</p>}
        {(st !== "ok" || nudges.length > 0) && (
          <div className="mt-5 space-y-3">
            {nudges.map((n, i) => (
              <div key={i} className="flex flex-wrap items-center gap-3 rounded-2xl bg-background px-4 py-3 ring-1 ring-border">
                <span className="dot bg-primary" aria-hidden /><span className="min-w-0 flex-1 basis-[calc(100%-2rem)] text-[15px] sm:basis-auto">{n.text}{n.why && <span className="block text-[13px] text-muted-foreground">{n.why}</span>}</span>
                {n.action?.kind === "remind" && <button className="btn-primary min-h-9 px-4 text-[14px]" onClick={remind}>{n.action.label || "Remind"}</button>}
              </div>
            ))}
            {st !== "ok" && <div className="flex flex-wrap items-center gap-3"><button className="rounded-full bg-primary px-5 py-2.5 text-[15px] font-semibold text-primary-foreground shadow-[var(--glow)] hover:brightness-95" onClick={remind}>Ask Maga to remind {him}{reason ? ` about ${reason.med.name}` : ""}</button>{note && <span className="text-[15px] text-muted-foreground" aria-live="polite">{note}</span>}</div>}
          </div>
        )}
        <div className="mt-8"><DayPath day={day} s={s} /></div>
      </section>

      <section className="mt-6 grid gap-6 rounded-[28px] border border-border px-6 py-7 sm:px-10 lg:grid-cols-[auto_1fr_auto] lg:items-center" aria-labelledby="meds">
        <MedRing s={s} />
        <div className="min-w-0">
          <h2 id="meds" className="font-display text-[28px] leading-tight">Medicines today</h2>
          {next && <p className="text-[15px] text-muted-foreground">Next: {next.med.name} at {clockOf(next.time)}</p>}
          <ul className="mt-3 divide-y divide-border">
            {s.map((x) => (
              <li key={x.med.name + x.time} className="flex items-center gap-4 py-2.5 text-[15px]">
                <span className="tnum w-[68px] shrink-0 text-muted-foreground">{clockOf(x.time)}</span>
                <span className="min-w-0 flex-1"><span className="font-medium">{x.med.name}</span> <span className="text-muted-foreground">{x.med.dose}{x.med.purpose ? `, for ${x.med.purpose}` : ""}</span></span>
                <span className={cn("text-[14px] font-medium", x.status === "taken" ? "text-good" : x.status === "missed" ? "text-bad" : x.status === "unmarked" ? "text-warn" : "text-muted-foreground")}>
                  {x.status === "taken" ? `Taken${late(x) ? " late," : ""} ${clock(x.ts!)}` : x.status === "missed" ? "Missed" : x.status === "unmarked" ? "Not marked yet" : "Due"}
                </span>
              </li>
            ))}
            {!s.length && <li className="py-3 text-muted-foreground">No medicines yet. Add them in Memory, and Maga reminds {him} on time.</li>}
          </ul>
        </div>
        <Adherence day={day} week={week} />
      </section>

      <section className="mt-10" aria-labelledby="did">
        <h2 id="did" className="font-display text-[28px]">Maga did today</h2>
        {rows.length === 0 ? <p className="mt-2 text-muted-foreground">A quiet day so far. What {parent.name} does with Maga shows up here.</p>
          : <ul className="mt-2 divide-y divide-border">{rows.map((r) => <DidRow key={r.ts + r.title} r={r} name={parent.name} />)}</ul>}
        <Link href="/conversations" className="mt-2 inline-block px-2 text-[14px] text-muted-foreground underline decoration-border underline-offset-4 hover:text-foreground">See earlier conversations</Link>
      </section>

      <RecentTasks p={parent} />

      <p className="mt-10 border-t border-border pt-6 text-[15px] text-muted-foreground">
        Want something done for {parent.name}?{" "}
        <button className="font-medium text-good underline decoration-primary/40 underline-offset-4" onClick={() => document.querySelector<HTMLInputElement>('input[aria-label="Ask Maga anything"]')?.focus()}>Ask Maga anything from the bar below.</button>
      </p>
      <span className="sr-only">{her}</span>
    </div>
  );
}

// the route's params and pathname are request data, so the page renders inside Suspense
export default function Page() {
  return <Suspense fallback={<div className="mt-8 max-w-[960px] space-y-4"><Skeleton className="h-14 w-2/3" /><Skeleton className="h-32 w-full rounded-3xl" /></div>}><ParentPage /></Suspense>;
}
