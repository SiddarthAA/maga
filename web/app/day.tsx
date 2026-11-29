"use client";
// Shared pieces of a parent's day: the status sentence, the glowing day path, medicine rings and 'Maga did today'.
import Link from "next/link";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Car, Check, ChevronDown, MessageCircle, Music, Phone, Pill, ShieldAlert, X } from "lucide-react";
import {
  actionWords, clock, clockOf, dayStatus, hhmm, isScam, istNow, pronoun, translate,
  type Day, type Memory, type Parent, type Slot, type Status, type Trace,
} from "@/lib/maga";
import { cn } from "@/lib/utils";

const minOf = (ts: number) => { const d = new Date(ts * 1000 + 5.5 * 3600 * 1000); return d.getUTCHours() * 60 + d.getUTCMinutes(); };
export const late = (x: Slot) => x.status === "taken" && !!x.ts && minOf(x.ts) - hhmm(x.time) > 60;

/** The status sentence, computed from doses and alerts (deterministic), and the reason under it. */
export function sentence(p: Parent, day: Day, s: Slot[]): { st: Status; head: string; sub: string; reason?: Slot } {
  const { her, She } = pronoun(p, day.settings);
  const st = dayStatus(day);
  const missed = s.find((x) => x.status === "missed");
  const open = s.find((x) => x.status === "unmarked");
  const crit = day.alerts.find((a) => a.severity === "critical");
  if (st === "alert") return { st, head: missed ? `${p.name} needs you: ${She.toLowerCase()} missed ${her} ${missed.med.name}.` : `${p.name} needs you.`, sub: crit?.text ?? "Maga reminded twice.", reason: missed ?? open };
  if (st === "check") return { st, head: `${p.name} is fine, with one thing to check.`, sub: open ? `${She} hasn't marked ${her} ${clockOf(open.time)} ${open.med.name} as taken yet.` : "There's an alert worth a look.", reason: open };
  return { st, head: `${p.name} is doing well today.`, sub: s.length ? `${She}'s taken every medicine due so far.` : "Nothing needs you right now." };
}

// ---------- the glowing day path: 6 AM to 11 PM ----------
const START = 6 * 60, END = 23 * 60;
type Mark = { min: number; kind: "taken" | "due" | "missed" | "unmarked" | "music" | "call" | "scam" | "talk" | "ride"; label: string; word: string };
const PRIORITY: Mark["kind"][] = ["missed", "scam", "unmarked", "ride", "taken", "due", "call", "music", "talk"];
const ICON = { taken: Check, missed: X, due: Pill, unmarked: Pill, music: Music, call: Phone, scam: ShieldAlert, talk: MessageCircle, ride: Car };
const episodeKind = (m: Memory): Mark["kind"] => /youtube|bhajan|chalisa|video|played/i.test(m.text) ? "music" : /uber|ola|auto to|cab|ride/i.test(m.text) ? "ride" : /call_contact|called|फ़ोन लगा/i.test(m.text) ? "call" : "talk";

function marksOf(day: Day, s: Slot[]): Mark[] {
  const taken = s.filter((x) => x.status === "taken" && x.ts);
  const together = (x: Slot) => taken.filter((y) => Math.abs(y.ts! - x.ts!) < 15 * 60);
  return [
    // two or more medicines taken together are one node: 'morning medicines'
    ...s.filter((x) => x.status !== "taken" || !x.ts || together(x)[0] === x).map((x) => x.status === "taken" && x.ts && together(x).length > 1
      ? { min: minOf(x.ts), kind: "taken" as const, word: `${minOf(x.ts) < 12 * 60 ? "morning" : minOf(x.ts) < 17 * 60 ? "afternoon" : "night"} medicines`, label: `${together(x).map((y) => y.med.name).join(" and ")}: taken at ${clock(x.ts)}` }
      : ({ min: x.ts ? minOf(x.ts) : hhmm(x.time), kind: x.status, word: x.med.name,
      label: `${x.med.name}: ${x.status === "taken" ? `taken${late(x) ? " late" : ""} at ${clock(x.ts!)}` : x.status === "missed" ? `missed (${clockOf(x.time)})` : x.status === "due" ? `due at ${clockOf(x.time)}` : `not marked yet (${clockOf(x.time)})`}` })),
    ...day.alerts.filter(isScam).map((a) => ({ min: minOf(a.ts), kind: "scam" as const, word: "scam stopped", label: `Stopped a scam message at ${clock(a.ts)}` })),
    ...day.memories.filter((m) => m.kind === "episode").map((m) => { const k = episodeKind(m); return { min: minOf(m.ts), kind: k, word: k === "music" ? "bhajan" : k === "ride" ? "ride" : k === "call" ? "call" : "talked", label: `Talked with Maga at ${clock(m.ts)}` }; }),
  ];
}

/** A smooth glowing line with lit event nodes, word labels, hollow amber due nodes and a pulsing 'now'. Draws in once. */
export function DayPath({ day, s, compact }: { day: Day; s: Slot[]; compact?: boolean }) {
  const box = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(800);
  useLayoutEffect(() => {
    if (!box.current) return;
    setW(box.current.getBoundingClientRect().width || 800);
    const ro = new ResizeObserver(([e]) => setW(e.contentRect.width || 800));
    ro.observe(box.current);
    return () => ro.disconnect();
  }, []);
  const H = compact ? 64 : 120, amp = compact ? 14 : 30, base = compact ? 40 : 78;
  const pos = (m: number) => { const f = Math.min(1, Math.max(0, (m - START) / (END - START))); return { x: 8 + f * (w - 16), y: base - amp * Math.sin(Math.PI * f) }; };
  const pts = Array.from({ length: 41 }, (_, i) => pos(START + ((END - START) * i) / 40));
  const d = pts.map((p, i) => `${i ? "L" : "M"}${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(" ");
  const now = istNow().minutes, np = pos(now);
  const nowPts = pts.filter((p) => p.x <= np.x);
  const lit = nowPts.map((p, i) => `${i ? "L" : "M"}${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(" ") + ` L${np.x.toFixed(1)} ${np.y.toFixed(1)}`;
  // close markers merge under the most important one, with room for their word labels
  const lead = (g: Mark[]) => [...g].sort((a, b) => PRIORITY.indexOf(a.kind) - PRIORITY.indexOf(b.kind))[0];
  const word = (g: Mark[]) => { const m = lead(g); return m.kind === "taken" && g.filter((k) => k.kind === "taken").length > 1 ? "medicines" : m.word; };
  const room = (g: Mark[]) => (compact ? 24 : Math.max(30, word(g).length * 6.6 + 12));
  const groups: Mark[][] = [];
  [...marksOf(day, s)].sort((a, b) => a.min - b.min).forEach((m) => {
    const g = groups.at(-1);
    // labels alternate below/above the line, so neighbours only need room for half of each label
    if (g && pos(m.min).x - pos(lead(g).min).x < (compact ? 22 : Math.max(30, (room(g) + room([m])) / 4))) g.push(m); else groups.push([m]);
  });
  const fid = compact ? "glow-s" : "glow-l";
  return (
    <div ref={box} className="relative w-full" style={{ height: H + (compact ? 0 : 26) }} aria-label="Her day so far">
      <svg width={w} height={H} className="absolute inset-0 overflow-visible" aria-hidden>
        <defs><filter id={fid} x="-10%" y="-60%" width="120%" height="220%"><feGaussianBlur stdDeviation={compact ? 2.5 : 4} result="b" /><feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge></filter></defs>
        <path d={d} fill="none" stroke="var(--border)" strokeWidth={compact ? 2 : 2.5} strokeLinecap="round" />
        {now > START && <path d={lit} pathLength={1} className="arc-path arc-draw" fill="none" stroke="var(--primary)" strokeWidth={compact ? 2.5 : 3.5} strokeLinecap="round" filter={`url(#${fid})`} />}
      </svg>
      {now > START && now < END && <span className="absolute z-20 size-3 -translate-x-1/2 -translate-y-1/2" style={{ left: np.x, top: np.y }} title="Now">
        <span className="absolute inset-0 rounded-full bg-primary motion-safe:animate-ping opacity-60" /><span className="absolute inset-0 rounded-full bg-primary ring-2 ring-background" /></span>}
      <ul>
        {groups.map((g, gi) => {
          const m = lead(g), p = pos(m.min), Icon = ICON[m.kind], above = !compact && gi % 2 === 1;
          const tone = m.kind === "taken" ? "bg-primary text-primary-foreground shadow-[var(--glow)]" : m.kind === "missed" || m.kind === "scam" ? "bg-alert text-white" : m.kind === "due" || m.kind === "unmarked" ? "bg-background text-warn ring-2 ring-highlight" : "bg-background text-foreground ring-1 ring-primary/50 shadow-[var(--glow)]";
          return (
            <li key={m.min + m.kind} title={g.map((k) => k.label).join("\n")} className={cn("absolute z-10 flex -translate-x-1/2 items-center", above ? "flex-col-reverse" : "flex-col")} style={{ left: p.x, top: above ? undefined : p.y - (compact ? 10 : 14), bottom: above ? `calc(100% - ${p.y + 14}px)` : undefined }}>
              <span className={cn("grid place-items-center rounded-full", compact ? "size-5" : "size-7", tone)}><Icon className={compact ? "size-3" : "size-3.5"} strokeWidth={2.4} aria-hidden /></span>
              {!compact && <span aria-hidden className={cn("whitespace-nowrap text-[12px]", above ? "mb-1" : "mt-1", m.kind === "missed" || m.kind === "scam" ? "text-bad" : "text-muted-foreground")}>{word(g)}</span>}
              <span className="sr-only">{g.map((k) => k.label).join(". ")}</span>
            </li>
          );
        })}
      </ul>
      {!compact && [[START, "6 AM"], [12 * 60, "Noon"], [18 * 60, "6 PM"], [END, "11 PM"]].map(([m, l]) => (
        <span key={l} className="absolute bottom-0 -translate-x-1/2 whitespace-nowrap text-[11px] text-muted-foreground first:translate-x-0 last:-translate-x-full" style={{ left: pos(m as number).x }}>{l}</span>
      ))}
    </div>
  );
}

/** Apple-Health-style rings: one per medicine slot today, filled when taken, tomato when missed, a hint of amber when due. */
export function MedRing({ s, size = 132 }: { s: Slot[]; size?: number }) {
  const taken = s.filter((x) => x.status === "taken").length, stroke = size / 13;
  return (
    <div className="relative shrink-0" style={{ width: size, height: size }} role="img" aria-label={`${taken} of ${s.length} medicines taken today`}>
      <svg width={size} height={size} className="-rotate-90">
        {s.map((x, i) => {
          const r = size / 2 - stroke / 2 - i * (stroke + 3), c = 2 * Math.PI * r;
          const fill = x.status === "taken" ? 1 : x.status === "missed" ? 1 : x.status === "unmarked" ? 0.5 : 0.08;
          const col = x.status === "taken" ? "var(--primary)" : x.status === "missed" ? "var(--alert)" : "var(--warn-dot)";
          return r > stroke ? (
            <g key={x.med.name + x.time}>
              <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="var(--border)" strokeWidth={stroke} />
              <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke={col} strokeWidth={stroke} strokeLinecap="round" strokeDasharray={`${c * fill} ${c}`} style={x.status === "taken" ? { filter: "drop-shadow(0 0 4px #7cc24299)" } : undefined} />
            </g>
          ) : null;
        })}
      </svg>
      <span className="absolute inset-0 grid place-content-center text-center"><b className="tnum text-[20px] font-semibold leading-none">{taken}/{s.length}</b></span>
    </div>
  );
}

// ---------- 'Maga did today' ----------
export type Line = { who: "her" | "maga" | "action"; text: string };
/** An episode's text ('Conversation at …' then 'Amma: …', 'Maga: …', 'Action: …' lines) as lines, actions in plain words. */
export function episodeLines(text: string): Line[] {
  return text.split("\n").slice(1).flatMap((l): Line[] => {
    const m = l.match(/^([^:]{1,20}):\s*(.*)$/);
    if (!m || !m[2]) return [];
    const who = m[1].toLowerCase();
    return [{ who: who === "action" ? "action" : who === "maga" ? "maga" : "her", text: who === "action" ? actionWords(m[2]) : m[2] }];
  });
}
export type Row = { ts: number; title: string; icon: typeof Check; lines?: Line[]; trace?: Trace; tone?: "ok" | "alert"; expert?: "health" | "ride" | "youtube" };
const EXPERT_TAG = { health: "Health", ride: "Rides", youtube: "Media" };

export function rowsOf(day: Day, traces: Trace[], him: string): Row[] {
  const midnight = istNow().midnight;
  const eps = day.memories.filter((m) => m.kind === "episode").sort((a, b) => a.ts - b.ts);
  const rows: Row[] = eps.map((e, i) => {
    const lines = episodeLines(e.text);
    const act = lines.find((l) => l.who === "action" && !/^She (said|didn)/.test(l.text));
    const doses = day.doses.filter((d) => d.ts >= midnight && Math.abs(d.ts - e.ts) < 20 * 60 && d.status === "taken");
    const part = minOf(e.ts) < 12 * 60 ? "morning" : minOf(e.ts) < 17 * 60 ? "afternoon" : "night";
    const title = doses.length ? (doses.length > 1 ? `Gave ${him} the ${part} medicines: ${doses.map((d) => d.medication).join(", ")}` : `Gave ${him} ${doses[0].medication}`) : act ? act.text : "Talked with Maga";
    const from = eps[i - 1]?.ts ?? e.ts - 3 * 3600;
    const trace = [...traces].filter((t) => t.ts > from && t.ts <= e.ts + 120).sort((a, b) => b.ts - a.ts)[0];
    const expert = doses.length || /medicine|tablet|dose/i.test(title) ? "health" : /youtube|played/i.test(title) ? "youtube" : /uber|ride|auto|cab|booked/i.test(title) ? "ride" : undefined;
    return { ts: e.ts, title, lines, trace, expert, icon: doses.length ? Check : expert === "youtube" ? Music : expert === "ride" ? Car : /scam|kyc|told ravi/i.test(title) ? ShieldAlert : MessageCircle, tone: doses.length ? "ok" : undefined };
  });
  day.alerts.filter((a) => !rows.some((r) => Math.abs(r.ts - a.ts) < 15 * 60))
    .forEach((a) => rows.push({ ts: a.ts, title: isScam(a) ? "Stopped a scam message" : a.text, icon: ShieldAlert, tone: a.severity === "info" ? undefined : "alert" }));
  day.doses.filter((d) => d.ts >= midnight && !rows.some((r) => Math.abs(r.ts - d.ts) < 20 * 60))
    .forEach((d) => rows.push({ ts: d.ts, title: `${d.status === "taken" ? "Took" : "Missed"} ${d.medication}`, icon: d.status === "taken" ? Check : X, tone: d.status === "taken" ? "ok" : "alert", expert: "health" }));
  return rows.sort((a, b) => b.ts - a.ts);
}

export function ExpertTag({ name, plain }: { name?: Row["expert"]; plain?: boolean }) {
  if (!name) return null;
  if (plain) return <span className="rounded-full bg-background px-2 py-0.5 text-[12px] font-medium ring-1 ring-border">{EXPERT_TAG[name]}</span>; // inside another link
  return <Link href={`/experts/${name}`} onClick={(e) => e.stopPropagation()} className="rounded-full bg-secondary px-2 py-0.5 text-[12px] font-medium text-foreground ring-1 ring-border hover:shadow-[var(--glow)]">{EXPERT_TAG[name]}</Link>;
}

export function DidRow({ r, name }: { r: Row; name: string }) {
  const [open, setOpen] = useState(false);
  const [en, setEn] = useState<Map<string, string> | null>(null);
  useEffect(() => { if (open && r.lines && !en) translate(r.lines.map((l) => l.text)).then((m) => setEn(new Map(m))); }, [open, r.lines, en]);
  return (
    <li>
      <div className="flex items-center gap-3 rounded-xl px-2 py-2.5 hover:bg-card">
        <span className="tnum w-[68px] shrink-0 text-[14px] text-muted-foreground">{clock(r.ts)}</span>
        <span className={cn("grid size-7 shrink-0 place-items-center rounded-full", r.tone === "ok" ? "bg-primary/15 text-good" : r.tone === "alert" ? "bg-bad-bg text-bad" : "bg-secondary text-foreground")}><r.icon className="size-3.5" aria-hidden /></span>
        <button onClick={() => setOpen(!open)} disabled={!r.lines} aria-expanded={r.lines ? open : undefined} className="min-w-0 flex-1 text-left text-[15px]">{r.title}</button>
        <ExpertTag name={r.expert} />
        {r.lines && <button onClick={() => setOpen(!open)} aria-label={open ? "Hide the conversation" : "Show the conversation"} className="grid size-8 place-items-center rounded-lg text-muted-foreground hover:bg-secondary"><ChevronDown className={cn("size-4 transition-transform", open && "rotate-180")} /></button>}
      </div>
      {open && r.lines && (
        <div className="mb-3 ml-[110px] mr-2 space-y-2.5 border-l-2 border-primary/40 pl-4">
          {r.lines.map((l, i) => l.who === "action" ? <p key={i} className="text-[14px] text-muted-foreground">{l.text}</p> : (
            <div key={i}>
              <p className="text-[15px]"><span className="mr-2 text-[13px] text-muted-foreground">{l.who === "maga" ? "Maga" : name}</span><span lang={/[ऀ-ॿ]/.test(l.text) ? "hi" : undefined}>{l.text}</span></p>
              {en?.get(l.text) && <p className="text-[13px] text-muted-foreground">{en.get(l.text)}</p>}
            </div>
          ))}
          {r.trace && <Link href={`/memory?trace=${encodeURIComponent(r.trace.id)}`} className="inline-block text-[14px] font-medium text-good underline decoration-primary/40 underline-offset-4">What Maga looked at</Link>}
        </div>
      )}
    </li>
  );
}
