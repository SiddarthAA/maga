"use client";
import { useEffect, useState } from "react";
import { ShieldAlert, TriangleAlert, Info } from "lucide-react";
import { api, clock, dayName, isScam, useParents, type Alert } from "@/lib/maga";
import { cn } from "@/lib/utils";
import { PageTitle } from "../ui";

type Summary = { id?: number; text: string; ts: number };

export default function History() {
  const { parents } = useParents();
  const [alerts, setAlerts] = useState<Alert[] | null>(null);
  const [letters, setLetters] = useState<Summary[] | null>(null);
  const [who, setWho] = useState("all");
  useEffect(() => {
    api<Alert[]>("/alerts?since=0").then((a) => setAlerts((a ?? []).slice().reverse()));
    api<Summary[]>("/summaries?since=0").then((s) => setLetters((s ?? []).slice().reverse()));
  }, []);
  const name = (id: string) => parents?.find((p) => p.id === id)?.name ?? id;
  const shown = (alerts ?? []).filter((a) => who === "all" || a.user === who);
  const ack = async (a: Alert) => { await api(`/alerts/${a.id}`, "PATCH", { acked: true }); setAlerts((xs) => xs && xs.map((x) => (x.id === a.id ? { ...x, acked: 1 } : x))); };
  return (
    <>
      <PageTitle title="Alerts and letters" lede="Every alert Maga sent you, and the short letter it writes each evening at 8 PM. Alerts also reach you on Telegram.">
        <div role="radiogroup" aria-label="Whose" className="inline-flex rounded-full bg-secondary p-1">
          {[{ id: "all", name: "Everyone" }, ...(parents ?? [])].map((p) => (
            <button key={p.id} role="radio" aria-checked={who === p.id} onClick={() => setWho(p.id)} className={cn("min-h-9 rounded-full px-4 text-[15px]", who === p.id ? "bg-card font-medium ring-1 ring-border" : "text-muted-foreground")}>{p.name}</button>
          ))}
        </div>
      </PageTitle>
      <div className="grid gap-6 lg:grid-cols-[1.2fr_1fr]">
        <section className="panel p-5 sm:p-6" aria-labelledby="al">
          <h2 id="al" className="font-display text-[20px] font-semibold">Alerts</h2>
          {alerts && shown.length === 0 && <p className="mt-3 text-muted-foreground">No alerts. When Maga stops a scam, hears something urgent or a medicine is missed, it shows up here.</p>}
          <ul className="rows mt-2">{shown.map((a) => {
            const Icon = isScam(a) ? ShieldAlert : a.severity === "info" ? Info : TriangleAlert;
            return (
              <li key={a.id} className="flex flex-wrap gap-3 py-3 sm:flex-nowrap">
                <Icon className={cn("mt-0.5 size-4 shrink-0", a.severity === "info" ? "text-muted-foreground" : "text-bad")} aria-hidden />
                <div className="min-w-0 flex-1 basis-[calc(100%-2rem)] sm:basis-auto"><p>{a.text}</p><p className="text-[13px] text-muted-foreground">{name(a.user)}, {dayName(a.ts)} at {clock(a.ts)}{a.acked ? ", seen" : ""}</p></div>
                {!a.acked && <button className="ml-7 h-9 shrink-0 rounded-full px-3 text-[13px] font-medium ring-1 ring-border hover:bg-secondary sm:ml-0" onClick={() => ack(a)}>Mark as seen</button>}
              </li>
            );
          })}</ul>
        </section>
        <section className="panel p-5 sm:p-6" aria-labelledby="lt">
          <h2 id="lt" className="font-display text-[20px] font-semibold">Evening letters</h2>
          {letters?.length === 0 && <p className="mt-3 text-muted-foreground">No letters yet. The first one arrives at 8 PM.</p>}
          <ul className="rows mt-2">{letters?.map((l, i) => (
            <li key={l.id ?? i} className="py-4"><p className="text-[13px] text-muted-foreground">{dayName(l.ts)}</p><p className="mt-1 whitespace-pre-wrap font-display text-[17px] leading-relaxed">{l.text}</p></li>
          ))}</ul>
        </section>
      </div>
    </>
  );
}
