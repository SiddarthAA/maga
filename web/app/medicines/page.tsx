"use client";
import { useEffect, useState } from "react";
import { clock, clockOf, istNow, loadDay, slots, useParents, type Day } from "@/lib/maga";
import { Chip, PageTitle, ParentTabs } from "../ui";

export default function Medicines() {
  const { parent } = useParents();
  const [day, setDay] = useState<Day | null>(null);
  const [week, setWeek] = useState<Day | null>(null);
  useEffect(() => {
    if (!parent) return;
    const { midnight } = istNow();
    loadDay(parent.id, midnight).then(setDay);
    loadDay(parent.id, midnight - 6 * 86400).then(setWeek);
  }, [parent]);
  const s = day ? slots(day) : [];
  return (
    <>
      <PageTitle title="Medicines" lede={`What ${parent?.name ?? "they"} takes, when, and how today is going. Maga reminds at each time, asks again after 10 minutes and tells you at 30.`}><ParentTabs /></PageTitle>
      <section className="panel overflow-hidden" aria-label="Medicines">
        {!day ? <div className="h-40 animate-pulse" /> : day.meds.length === 0 ? <p className="p-6 text-muted-foreground">No medicines yet. Add them from Set up a parent or What Maga knows.</p> : (
          <ul className="rows">
            {day.meds.map((m) => {
              const today = s.filter((x) => x.med.name === m.name);
              const taken7 = week?.doses.filter((d) => d.medication.toLowerCase().startsWith(m.name.toLowerCase()) && d.status === "taken").length ?? 0;
              return (
                <li key={m.name} className="grid gap-3 px-5 py-4 sm:grid-cols-[1.4fr_1fr_auto] sm:items-center sm:px-6">
                  <div><p className="font-display text-[20px] font-semibold">{m.name} <span className="font-sans text-[15px] font-normal text-muted-foreground">{m.dose}</span></p>
                    <p className="text-[15px] text-muted-foreground">{[m.purpose && `For ${m.purpose}`, m.food, m.prescribed_by && `from ${m.prescribed_by}`].filter(Boolean).join(", ")}</p></div>
                  <p className="tnum text-[15px]">{m.times.map(clockOf).join(", ")}<span className="block text-[13px] text-muted-foreground">Taken {taken7} {taken7 === 1 ? "time" : "times"} in the last 7 days</span></p>
                  <div className="flex flex-wrap gap-2">{today.map((x) => (
                    <Chip key={x.time} tone={x.status === "taken" ? "ok" : x.status === "missed" ? "alert" : x.status === "unmarked" ? "check" : "quiet"}>
                      {x.status === "taken" ? `Taken ${clock(x.ts!)}` : x.status === "missed" ? "Missed" : x.status === "unmarked" ? "Not marked" : `Due ${clockOf(x.time)}`}
                    </Chip>))}</div>
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </>
  );
}
