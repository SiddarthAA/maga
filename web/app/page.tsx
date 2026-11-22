"use client";
import Link from "next/link";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Check, ChevronDown, MessageCircle, Music, Phone, Pill, ShieldAlert, X } from "lucide-react";
import { Skeleton } from "@/components/ui/skeleton";
import {
  actionWords, api, clock, clockOf, dayStatus, hhmm, isScam, istNow, loadBrief, loadDay, loadTraces, pronoun, slots, translate, useParents,
  type Brief, type Day, type Memory, type Parent, type Slot, type Trace,
} from "@/lib/maga";
import { cn } from "@/lib/utils";
import { FamilyTasks, OnboardingTicks } from "./tasks";

const minOf = (ts: number) => { const d = new Date(ts * 1000 + 5.5 * 3600 * 1000); return d.getUTCHours() * 60 + d.getUTCMinutes(); };
const late = (x: Slot) => x.status === "taken" && !!x.ts && minOf(x.ts) - hhmm(x.time) > 60;

/** The status sentence, computed from doses and alerts (deterministic), and the line under it when there's no brief. */
function sentence(p: Parent, day: Day, s: Slot[]) {
  const { her, She } = pronoun(p, day.settings);
  const st = dayStatus(day);
  const missed = s.find((x) => x.status === "missed");
  const open = s.find((x) => x.status === "unmarked");
  const crit = day.alerts.find((a) => a.severity === "critical");
  if (st === "alert") return { st, head: crit && !missed ? `${p.name} needs you.` : `${p.name} needs you: ${she(She)} missed ${her} ${missed ? `${missed.med.name} ${missed.med.dose}` : "medicine"}.`, sub: crit?.text ?? "Maga reminded her twice.", missed: missed ?? open };
  if (st === "check") return { st, head: `${p.name} is fine, with one thing to check.`, sub: open ? `${She} hasn't marked ${her} ${clockOf(open.time)} ${open.med.name} as taken yet.` : "There's an alert worth a look.", missed: open };
  return { st, head: `${p.name} is doing well today.`, sub: s.length ? `${She}'s taken every medicine due so far.` : "Nothing needs you right now.", missed: undefined };
}
const she = (She: string) => She.toLowerCase();

// ---------- the day strip: a thin labelled line from 6 AM to 11 PM ----------
const START = 6 * 60, END = 23 * 60;
type Mark = { min: number; kind: "taken" | "due" | "missed" | "unmarked" | "music" | "call" | "scam" | "talk"; label: string };
const PRIORITY: Mark["kind"][] = ["missed", "scam", "unmarked", "taken", "due", "call", "music", "talk"];
const ICON = { taken: Check, missed: X, due: Pill, unmarked: Pill, music: Music, call: Phone, scam: ShieldAlert, talk: MessageCircle };
const TONE: Record<Mark["kind"], string> = {
  taken: "bg-good-dot text-white", missed: "bg-bad text-white", due: "bg-card text-foreground ring-2 ring-highlight", unmarked: "bg-card text-warn ring-2 ring-highlight",
  music: "bg-card text-foreground ring-1 ring-border", call: "bg-card text-foreground ring-1 ring-border", scam: "bg-bad-bg text-bad ring-1 ring-bad/40", talk: "bg-card text-muted-foreground ring-1 ring-border",
};
const kindOf = (m: Memory): Mark["kind"] | null =>
  m.kind === "episode" ? (/youtube|bhajan|chalisa|video/i.test(m.text) ? "music" : /call_contact|called|फ़ोन लगा/i.test(m.text) ? "call" : "talk") : null;

function DayStrip({ day, s }: { day: Day; s: Slot[] }) {
  const box = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(800);
  useLayoutEffect(() => {
    if (!box.current) return;
    setW(box.current.getBoundingClientRect().width || 800);
    const ro = new ResizeObserver(([e]) => setW(e.contentRect.width || 800));
    ro.observe(box.current);
    return () => ro.disconnect();
  }, []);
  const ms: Mark[] = [
    ...s.map((x) => ({ min: x.ts ? minOf(x.ts) : hhmm(x.time), kind: x.status, label: `${x.med.name}: ${x.status === "taken" ? `taken${late(x) ? " late" : ""} at ${clock(x.ts!)}` : x.status === "missed" ? `missed, ${clockOf(x.time)}` : x.status === "due" ? `due at ${clockOf(x.time)}` : `not marked yet (${clockOf(x.time)})`}` })),
    ...day.alerts.filter(isScam).map((a) => ({ min: minOf(a.ts), kind: "scam" as const, label: `Stopped a scam message at ${clock(a.ts)}` })),
    ...day.memories.flatMap((m) => { const k = kindOf(m); return k ? [{ min: minOf(m.ts), kind: k, label: `Talked with Maga at ${clock(m.ts)}` }] : []; }),
  ];
  const x = (m: number) => (Math.min(1, Math.max(0, (m - START) / (END - START)))) * w;
  const lead = (g: Mark[]) => [...g].sort((a, b) => PRIORITY.indexOf(a.kind) - PRIORITY.indexOf(b.kind))[0];
  // a word under each marker; close markers merge (by on-screen space for their labels) and show the most important one
  const word = (g: Mark[]) => {
    const m = lead(g), meds = g.filter((k) => k.kind === "taken").length;
    return m.kind === "taken" ? (meds > 1 ? "medicines" : m.label.split(":")[0]) : m.kind === "scam" ? "scam stopped" : m.kind === "music" ? "bhajan"
      : m.kind === "call" ? "call" : m.kind === "talk" ? "talked" : m.kind === "missed" ? `missed ${m.label.split(":")[0]}` : m.label.split(":")[0];
  };
  const room = (g: Mark[]) => Math.max(28, word(g).length * 6.6 + 10);
  const groups: Mark[][] = [];
  [...ms].sort((a, b) => a.min - b.min).forEach((m) => {
    const g = groups.at(-1);
    if (g && x(m.min) - x(lead(g).min) < (room(g) + room([m])) / 2) g.push(m); else groups.push([m]);
  });
  const now = istNow().minutes;
  return (
    <div ref={box} className="relative mt-7 h-[68px]" aria-label="Her day so far">
      {[[START, "6 AM"], [12 * 60, "Noon"], [18 * 60, "6 PM"], [END, "11 PM"]].map(([m, l]) => (
        <span key={l} className="absolute top-0 -translate-x-1/2 whitespace-nowrap text-[11px] text-muted-foreground/80 first:translate-x-0 last:-translate-x-full" style={{ left: x(m as number) }}>{l}</span>
      ))}
      <div className="absolute inset-x-0 top-7 h-px bg-border" />
      {now > START && <div className="absolute left-0 top-7 h-px bg-highlight/70" style={{ width: x(now) }} />}
      {now > START && now < END && <span className="absolute top-7 size-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-highlight ring-4 ring-highlight/20" style={{ left: x(now) }} title={`Now, ${clockOf(`${Math.floor(now / 60)}:${now % 60}`)}`} />}
      <ul>
        {groups.map((g) => {
          const m = lead(g), Icon = ICON[m.kind];
          return (
            <li key={m.min + m.kind} title={g.map((k) => k.label).join("\n")} className="absolute top-7 z-10 flex -translate-x-1/2 flex-col items-center" style={{ left: x(m.min), marginTop: -14 }}>
              <span className={cn("grid size-7 place-items-center rounded-full", TONE[m.kind])}><Icon className="size-3.5" strokeWidth={2.2} aria-hidden /></span>
              <span aria-hidden className={cn("mt-1 whitespace-nowrap text-[12px]", m.kind === "missed" || m.kind === "scam" ? "text-bad" : "text-muted-foreground")}>{word(g)}</span>
              <span className="sr-only">{g.map((k) => k.label).join(". ")}</span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

// ---------- 'Maga did today': one row per conversation, expanding inline ----------
type Line = { who: "her" | "maga" | "action"; text: string };
function parse(text: string): Line[] {
  return text.split("\n").slice(1).flatMap((l): Line[] => {
    const m = l.match(/^([^:]{1,20}):\s*(.*)$/);
    if (!m || !m[2]) return [];
    const who = m[1].toLowerCase();
    return [{ who: who === "action" ? "action" : who === "maga" ? "maga" : "her", text: who === "action" ? actionWords(m[2]) : m[2] }];
  });
}
type Row = { ts: number; title: string; icon: typeof Check; lines?: Line[]; trace?: Trace; tone?: "ok" | "alert" };
function rowsOf(day: Day, traces: Trace[], him: string): Row[] {
  const midnight = istNow().midnight;
  const eps = day.memories.filter((m) => m.kind === "episode").sort((a, b) => a.ts - b.ts);
  const rows: Row[] = eps.map((e, i) => {
    const lines = parse(e.text);
    const act = lines.find((l) => l.who === "action" && !/^She (said|didn)/.test(l.text));
    const doses = day.doses.filter((d) => d.ts >= midnight && Math.abs(d.ts - e.ts) < 20 * 60 && d.status === "taken");
    const part = minOf(e.ts) < 12 * 60 ? "morning" : minOf(e.ts) < 17 * 60 ? "afternoon" : "night";
    const title = doses.length ? (doses.length > 1 ? `Gave ${him} the ${part} medicines: ${doses.map((d) => d.medication).join(", ")}` : `Gave ${him} ${doses[0].medication}`)
      : act ? act.text : "Talked with Maga";
    const from = eps[i - 1]?.ts ?? e.ts - 3 * 3600;
    const trace = [...traces].filter((t) => t.ts > from && t.ts <= e.ts + 120).sort((a, b) => b.ts - a.ts)[0];
    return { ts: e.ts, title, lines, trace, icon: doses.length ? Check : /youtube|played/i.test(title) ? Music : /scam|kyc|told siddarth/i.test(title) ? ShieldAlert : MessageCircle, tone: doses.length ? "ok" : undefined };
  });
  // alerts and doses with no conversation around them still get a row
  day.alerts.filter((a) => !rows.some((r) => Math.abs(r.ts - a.ts) < 15 * 60))
    .forEach((a) => rows.push({ ts: a.ts, title: isScam(a) ? "Stopped a scam message" : a.text, icon: ShieldAlert, tone: a.severity === "info" ? undefined : "alert" }));
  day.doses.filter((d) => d.ts >= midnight && !rows.some((r) => Math.abs(r.ts - d.ts) < 20 * 60))
    .forEach((d) => rows.push({ ts: d.ts, title: `${d.status === "taken" ? "Took" : "Missed"} ${d.medication}`, icon: d.status === "taken" ? Check : X, tone: d.status === "taken" ? "ok" : "alert" }));
  return rows.sort((a, b) => b.ts - a.ts);
}

function DidRow({ r, name }: { r: Row; name: string }) {
  const [open, setOpen] = useState(false);
  const [en, setEn] = useState<Map<string, string> | null>(null);
  useEffect(() => { if (open && r.lines && !en) translate(r.lines.map((l) => l.text)).then((m) => setEn(new Map(m))); }, [open, r.lines, en]);
  return (
    <li className="py-1">
      <button onClick={() => setOpen(!open)} disabled={!r.lines} aria-expanded={r.lines ? open : undefined}
        className="group flex w-full items-center gap-4 rounded-xl px-2 py-2.5 text-left enabled:hover:bg-secondary/60">
        <span className="tnum w-[72px] shrink-0 text-[14px] text-muted-foreground">{clock(r.ts)}</span>
        <span className="min-w-0 flex-1 text-[16px]">{r.title}</span>
        <r.icon className={cn("size-4 shrink-0", r.tone === "ok" ? "text-good" : r.tone === "alert" ? "text-bad" : "text-muted-foreground")} aria-hidden />
        {r.lines && <ChevronDown className={cn("size-4 shrink-0 text-muted-foreground transition-transform", open && "rotate-180")} aria-hidden />}
      </button>
      {open && r.lines && (
        <div className="mb-3 ml-[88px] mr-2 space-y-2.5 border-l border-border pl-4">
          {r.lines.map((l, i) => l.who === "action" ? (
            <p key={i} className="text-[14px] text-muted-foreground">{l.text}</p>
          ) : (
            <div key={i}>
              <p className="text-[15px]"><span className="mr-2 text-[13px] text-muted-foreground">{l.who === "maga" ? "Maga" : name}</span><span lang={/[ऀ-ॿ]/.test(l.text) ? "hi" : undefined}>{l.text}</span></p>
              {en?.get(l.text) && <p className="text-[13px] text-muted-foreground">{en.get(l.text)}</p>}
            </div>
          ))}
          {r.trace && <Link href={`/memory?trace=${encodeURIComponent(r.trace.id)}`} className="inline-block text-[14px] font-medium underline decoration-border underline-offset-4 hover:decoration-foreground">What Maga looked at</Link>}
        </div>
      )}
    </li>
  );
}

export default function Today() {
  const { parent } = useParents();
  const [days, setDays] = useState<Record<string, Day>>({});
  const [briefs, setBriefs] = useState<Record<string, Brief | null>>({});
  const [traces, setTraces] = useState<Trace[]>([]);
  const [medsOpen, setMedsOpen] = useState(false);
  const [reminded, setReminded] = useState("");
  useEffect(() => {
    if (!parent) return;
    const load = () => loadDay(parent.id, istNow().midnight).then((d) => setDays((x) => ({ ...x, [parent.id]: d })));
    load();
    loadBrief(parent.id).then((b) => setBriefs((x) => ({ ...x, [parent.id]: b })));
    loadTraces(parent.id, 60).then((t) => setTraces(t ?? []));
    const timer = setInterval(load, 30_000);
    return () => clearInterval(timer);
  }, [parent]);
  const day = parent && days[parent.id];
  if (!parent || !day) return (
    <div className="mt-6 max-w-[880px] space-y-4" aria-label="Loading today"><Skeleton className="h-12 w-3/4" /><Skeleton className="h-5 w-2/3" /><Skeleton className="h-14 w-full" /></div>
  );

  const s = slots(day);
  const { st, head, sub, missed } = sentence(parent, day, s);
  const brief = briefs[parent.id];
  // a nudge that only says there's nothing to say is left out
  const nudges = (brief?.nudges ?? []).filter((n) => n.text && !/^(no |nothing)|nothing (stands|notable)|no (standing|notable|pattern)/i.test(n.text)).slice(0, 2);
  const taken = s.filter((x) => x.status === "taken").length;
  const next = s.find((x) => x.status === "due");
  const rows = rowsOf(day, traces, pronoun(parent, day.settings).him);
  const remind = async () => { const ok = await api(`/users/${parent.id}/remind-now`, "POST", {}); setReminded(ok ? `Maga is reminding ${parent.name} now.` : "Couldn't reach her phone. Try again in a moment."); };

  return (
    <div key={parent.id} className="max-w-[880px] pb-10">
      {/* 1. Is she okay? */}
      <section className="hero mt-6 px-6 py-8 sm:px-10 sm:py-10" aria-labelledby="status">
        <h1 id="status" className={cn("font-display text-[34px] font-medium leading-[1.12] sm:text-[44px]", st === "alert" && "text-bad", st === "check" && "text-warn")}>{head}</h1>
        {st !== "ok" && <p className="mt-3 max-w-[640px] text-[18px] leading-relaxed">{sub}</p>/* the reason first when something needs him */}
        {brief === undefined ? <Skeleton className="mt-4 h-5 w-4/5" /> : (brief?.brief || st === "ok") && <p className={cn("max-w-[640px] leading-relaxed text-muted-foreground", st === "ok" ? "mt-3 text-[18px]" : "mt-2 text-[16px]")}>{brief?.brief || sub}</p>}
        {st !== "ok" && missed && (
          <div className="mt-5 flex flex-wrap items-center gap-3">
            <button className="btn-primary" onClick={remind}>Ask Maga to remind {pronoun(parent).him}</button>
            {reminded && <span className="text-[15px] text-muted-foreground" aria-live="polite">{reminded}</span>}
          </div>
        )}
        <DayStrip day={day} s={s} />
        {s.length > 0 && (
          <div className="mt-4">
            <button onClick={() => setMedsOpen(!medsOpen)} aria-expanded={medsOpen} className="inline-flex min-h-9 flex-wrap items-center gap-x-5 gap-y-1 rounded-lg text-[15px]">
              <span className="inline-flex items-center gap-2"><span className={cn("dot", s.some((x) => x.status === "missed") ? "bg-bad" : taken === s.filter((x) => x.status !== "due").length ? "bg-good-dot" : "bg-highlight")} aria-hidden /><b className="tnum font-semibold">{taken} of {s.length}</b> medicines</span>
              {next && <span className="text-muted-foreground">Next: {next.med.name} at {clockOf(next.time)}</span>}
              <ChevronDown className={cn("size-4 text-muted-foreground transition-transform", medsOpen && "rotate-180")} aria-hidden />
            </button>
            {medsOpen && (
              <ul className="rows mt-3 border-t border-border">
                {s.map((x) => (
                  <li key={x.med.name + x.time} className="flex items-center gap-4 py-3 text-[15px]">
                    <span className="tnum w-[72px] shrink-0 text-muted-foreground">{clockOf(x.time)}</span>
                    <span className="min-w-0 flex-1"><span className="font-medium">{x.med.name}</span> <span className="text-muted-foreground">{x.med.dose}{x.med.purpose ? `, for ${x.med.purpose}` : ""}</span></span>
                    <span className={cn("text-[14px]", x.status === "taken" ? "text-good" : x.status === "missed" ? "text-bad" : x.status === "unmarked" ? "text-warn" : "text-muted-foreground")}>
                      {x.status === "taken" ? `Taken${late(x) ? " late," : ""} ${clock(x.ts!)}` : x.status === "missed" ? "Missed" : x.status === "unmarked" ? "Not marked yet" : "Due"}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
        {!!nudges.length && (
          <div className="mt-7 border-t border-border pt-5">
            <h2 className="text-[13px] font-medium text-muted-foreground">Maga noticed</h2>
            <ul className="mt-2 space-y-2">{nudges.map((n, i) => (
              <li key={i} className="flex gap-3 text-[16px]"><span className="dot mt-2.5 size-1.5 bg-highlight" aria-hidden /><span>{n.text}{n.why && <span className="block text-[13px] text-muted-foreground">{n.why}</span>}</span></li>
            ))}</ul>
          </div>
        )}
      </section>

      {rows.length === 0 && <div className="mt-8"><OnboardingTicks p={parent} hideWhenDone /></div>}

      {/* 2. What Maga did */}
      <section className="mt-12" aria-labelledby="did">
        <h2 id="did" className="font-display text-[22px] font-semibold">Maga did today</h2>
        {rows.length === 0 ? <p className="mt-3 text-muted-foreground">A quiet day so far. What {parent.name} does with Maga shows up here.</p> : (
          <ul className="mt-2 divide-y divide-border">{rows.map((r) => <DidRow key={r.ts + r.title} r={r} name={parent.name} />)}</ul>
        )}
        <Link href="/conversations" className="mt-3 inline-block px-2 text-[14px] text-muted-foreground underline decoration-border underline-offset-4 hover:text-foreground">See earlier conversations</Link>
      </section>

      {/* 3. Ask Maga */}
      <div className="mt-12 border-t border-border pt-10"><FamilyTasks p={parent} /></div>
    </div>
  );
}
