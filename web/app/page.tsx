"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { ArrowUpRight } from "lucide-react";
import { Skeleton } from "@/components/ui/skeleton";
import { api, clock, istNow, loadBrief, loadDay, loadTraces, pronoun, slots, useParents, type Brief, type Day, type Parent, type Trace } from "@/lib/maga";
import { cn } from "@/lib/utils";
import { DayPath, ExpertTag, MedRing, rowsOf, sentence, STATUS_WORD } from "./day";
import { STATUS_DOT } from "./ui";

const greeting = () => { const h = Number(new Date().toLocaleString("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", hour12: false })); return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening"; };

/** One rich card per parent: ring, status, the brief, a mini day path, the last two things Maga did, a nudge. */
function ParentCard({ p, day, brief, traces }: { p: Parent; day?: Day; brief?: Brief | null; traces: Trace[] }) {
  if (!day) return <div className="rounded-[28px] border border-border bg-card p-7"><Skeleton className="h-24 w-full" /><Skeleton className="mt-4 h-4 w-3/4" /><Skeleton className="mt-6 h-12 w-full" /></div>;
  const s = slots(day);
  const { st, sub } = sentence(p, day, s);
  const rows = rowsOf(day, traces, pronoun(p, day.settings).him).slice(0, 2);
  const nudge = (brief?.nudges ?? []).find((n) => n.text && !/^(no |nothing)|no (standing|notable|pattern)/i.test(n.text));
  return (
    <Link href={`/parent/${p.id}`} className="group block rounded-[28px] border border-border bg-card p-7 transition-[box-shadow,transform] duration-200 hover:-translate-y-0.5 hover:shadow-[var(--glow)] focus-visible:shadow-[var(--glow)]">
      <div className="flex items-start gap-5">
        <MedRing s={s} size={92} />
        <div className="min-w-0 flex-1">
          <div className="flex items-center justify-between gap-3">
            <h2 className="font-display text-[34px] leading-none">{p.name}</h2>
            <ArrowUpRight className="size-5 text-muted-foreground transition-transform group-hover:-translate-y-0.5 group-hover:translate-x-0.5" aria-hidden />
          </div>
          <p className={cn("mt-2 inline-flex items-center gap-2 text-[15px] font-medium", st === "alert" ? "text-bad" : st === "check" ? "text-warn" : "text-good")}><span className={cn("dot", STATUS_DOT[st])} aria-hidden />{STATUS_WORD[st]}</p>
          {st !== "ok" && <p className="mt-1 text-[14px]">{sub}</p>}
        </div>
      </div>
      {brief === undefined ? <Skeleton className="mt-5 h-4 w-5/6" /> : <p className="mt-5 line-clamp-3 text-[15px] leading-relaxed text-muted-foreground">{brief?.brief || sub}</p>}
      <div className="mt-5"><DayPath day={day} s={s} compact /></div>
      <ul className="mt-4 space-y-2">
        {rows.map((r) => (
          <li key={r.ts + r.title} className="flex items-center gap-3 text-[14px]">
            <span className="tnum w-[64px] shrink-0 text-muted-foreground">{clock(r.ts)}</span>
            <span className="min-w-0 flex-1 truncate">{r.title}</span>
            <ExpertTag name={r.expert} plain />
          </li>
        ))}
        {!rows.length && <li className="text-[14px] text-muted-foreground">A quiet day so far.</li>}
      </ul>
      {nudge && <p className="mt-4 rounded-2xl bg-background px-4 py-3 text-[14px] ring-1 ring-border"><span className="mr-2 font-medium text-good">Maga noticed</span>{nudge.text}</p>}
    </Link>
  );
}

export default function Home() {
  const { parents } = useParents();
  const [guardian, setGuardian] = useState("");
  const [hello, setHello] = useState("");
  const [days, setDays] = useState<Record<string, Day>>({});
  const [briefs, setBriefs] = useState<Record<string, Brief | null>>({});
  const [traces, setTraces] = useState<Record<string, Trace[]>>({});
  useEffect(() => {
    setHello(greeting());
    api<{ name: string }[]>("/users?role=guardian").then((g) => setGuardian(g?.[0]?.name ?? ""));
  }, []);
  useEffect(() => {
    if (!parents?.length) return;
    const mid = istNow().midnight;
    parents.forEach((p) => {
      loadDay(p.id, mid).then((d) => setDays((x) => ({ ...x, [p.id]: d })));
      loadBrief(p.id).then((b) => setBriefs((x) => ({ ...x, [p.id]: b })));
      loadTraces(p.id, 40).then((t) => setTraces((x) => ({ ...x, [p.id]: t ?? [] })));
    });
  }, [parents]);

  const states = (parents ?? []).map((p) => days[p.id] && { p, ...sentence(p, days[p.id], slots(days[p.id])) }).filter(Boolean) as ({ p: Parent } & ReturnType<typeof sentence>)[];
  const worst = states.find((x) => x.st === "alert") ?? states.find((x) => x.st === "check");
  const names = (parents ?? []).map((p) => p.name);
  const family = !parents ? "" : states.length < (parents?.length ?? 0) ? "" : worst ? worst.head : `${names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)} are` : `${names[0]} is`} doing fine today.`;

  return (
    <div className="max-w-[1120px] pb-10">
      <h1 className="mt-8 min-h-[64px] font-display text-[48px] italic leading-[1.05] sm:text-[60px]">{hello && `${hello}${guardian ? `, ${guardian}` : ""}.`}</h1>
      {family ? <p className={cn("mt-3 text-[20px]", worst?.st === "alert" ? "text-bad" : worst?.st === "check" ? "text-warn" : "text-muted-foreground")}>{family}</p> : <Skeleton className="mt-4 h-6 w-1/2" />}
      <div className="mt-10 grid gap-6 lg:grid-cols-2">
        {(parents ?? []).map((p) => <ParentCard key={p.id} p={p} day={days[p.id]} brief={briefs[p.id]} traces={traces[p.id] ?? []} />)}
        {parents?.length === 0 && <p className="text-muted-foreground">No parents set up yet. <Link href="/setup" className="underline">Set up a parent</Link>.</p>}
      </div>
    </div>
  );
}
