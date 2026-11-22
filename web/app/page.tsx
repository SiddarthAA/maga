"use client";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Check, MessageCircle, Music, Phone, Pill, ShieldAlert, TriangleAlert, X } from "lucide-react";
import { api, clock, clockOf, dayStatus, hhmm, isScam, istNow, loadDay, pronoun, slots, useParents, type Alert, type Day, type Memory, type Parent, type Slot } from "@/lib/maga";
import { cn } from "@/lib/utils";
import { Chip } from "./ui";
import { FamilyTasks, OnboardingTicks } from "./tasks";

// The sun path: 5 AM at the left horizon, 11 PM at the right.
const START = 5 * 60, END = 23 * 60, W = 1000, H = 250, CX = 500, BASE = 225, RX = 440, RY = 190;
const at = (min: number) => {
  const f = Math.min(1, Math.max(0, (min - START) / (END - START)));
  const t = Math.PI * (1 - f);
  return { x: CX + RX * Math.cos(t), y: BASE - RY * Math.sin(t) };
};
const minOf = (ts: number) => { const d = new Date(ts * 1000 + 5.5 * 3600 * 1000); return d.getUTCHours() * 60 + d.getUTCMinutes(); };

type Mark = { min: number; kind: "taken" | "due" | "missed" | "unmarked" | "music" | "call" | "scam" | "talk"; label: string };
const memKind = (m: Memory): Mark["kind"] | null =>
  m.kind === "episode" ? "talk" : m.kind !== "event" ? null : /youtube|bhajan|video|chalisa|play/i.test(m.text) ? "music" : /call|phone/i.test(m.text) ? "call" : "talk";

function marks(day: Day, s: Slot[]): Mark[] {
  const out: Mark[] = s.map((x) => ({
    min: x.ts ? minOf(x.ts) : hhmm(x.time), kind: x.status,
    label: `${x.med.name} ${x.status === "taken" ? `taken${late(x) ? " late" : ""} at ${clock(x.ts!)}` : x.status === "due" ? `due at ${clockOf(x.time)}` : x.status === "missed" ? `missed at ${clockOf(x.time)}` : `not marked yet (${clockOf(x.time)})`}`,
  }));
  day.alerts.filter(isScam).forEach((a) => out.push({ min: minOf(a.ts), kind: "scam", label: `Scam message blocked at ${clock(a.ts)}` }));
  day.memories.forEach((m) => { const k = memKind(m); if (k) out.push({ min: minOf(m.ts), kind: k, label: `${clock(m.ts)}: ${m.text.split("\n")[0].slice(0, 90)}` }); });
  // keep markers from piling up: one per kind per 20 minutes
  return out.filter((m, i) => !out.slice(0, i).some((o) => o.kind === m.kind && Math.abs(o.min - m.min) < 20));
}

/** Taken more than an hour after it was due (the engine's 'late'). */
const late = (x: Slot) => x.status === "taken" && !!x.ts && minOf(x.ts) - hhmm(x.time) > 60;
// When markers are close in time, show the one that matters most, with a count.
const PRIORITY: Mark["kind"][] = ["missed", "scam", "unmarked", "taken", "due", "call", "music", "talk"];
function cluster(ms: Mark[], width: number): Mark[][] {
  // by on-screen distance, not minutes: near the horizon the arc is nearly vertical, so an hour can be a few pixels
  const px = (m: Mark) => { const p = at(m.min); return [(p.x / W) * width, (p.y / H) * (width * H / W)]; };
  const groups: Mark[][] = [];
  [...ms].sort((a, b) => a.min - b.min).forEach((m) => {
    const g = groups.at(-1);
    const [x1, y1] = g ? px(g[0]) : [0, 0], [x2, y2] = px(m);
    if (g && Math.hypot(x2 - x1, y2 - y1) < 34) g.push(m); else groups.push([m]);
  });
  const lead = (g: Mark[]) => [...g].sort((a, b) => PRIORITY.indexOf(a.kind) - PRIORITY.indexOf(b.kind));
  // a group is drawn at its most important marker, so merge neighbours whose drawn markers would still touch
  for (let i = 1; i < groups.length; i++) {
    const [x1, y1] = px(lead(groups[i - 1])[0]), [x2, y2] = px(lead(groups[i])[0]);
    if (Math.hypot(x2 - x1, y2 - y1) < 34) { groups[i - 1].push(...groups.splice(i, 1)[0]); i = 0; }
  }
  return groups.map(lead);
}

const MARK_STYLE: Record<Mark["kind"], string> = {
  taken: "bg-good-dot text-white", missed: "bg-bad text-white", due: "bg-card text-foreground ring-2 ring-highlight",
  unmarked: "bg-card text-warn ring-2 ring-dashed ring-highlight", music: "bg-card text-foreground ring-1 ring-border",
  call: "bg-card text-foreground ring-1 ring-border", scam: "bg-bad-bg text-bad ring-1 ring-bad/40", talk: "bg-card text-muted-foreground ring-1 ring-border",
};
const MARK_ICON = { taken: Check, missed: X, due: Pill, unmarked: Pill, music: Music, call: Phone, scam: ShieldAlert, talk: MessageCircle };

function DayArc({ day, s }: { day: Day; s: Slot[] }) {
  const now = istNow().minutes;
  const n = at(now);
  const ms = marks(day, s);
  // markers closer than one marker's width merge into one with a count (on a phone that's often an hour or more)
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(800);
  useLayoutEffect(() => {
    if (!box.current) return;
    setWidth(box.current.getBoundingClientRect().width || 800); // before the first paint, so phones never flash the crowded version
    const ro = new ResizeObserver(([e]) => setWidth(e.contentRect.width || 800));
    ro.observe(box.current);
    return () => ro.disconnect();
  }, []);
  const groups = cluster(ms, width);
  return (
    <div ref={box} className="relative w-full" style={{ aspectRatio: `${W} / ${H}` }}>
      <svg viewBox={`0 0 ${W} ${H}`} className="absolute inset-0 size-full overflow-visible" aria-hidden>
        <path d={`M ${CX - RX} ${BASE} A ${RX} ${RY} 0 0 1 ${CX + RX} ${BASE}`} pathLength={1} className="arc-path arc-draw" fill="none" stroke="var(--border)" strokeWidth="2" strokeLinecap="round" />
        {now > START && <path d={`M ${CX - RX} ${BASE} A ${RX} ${RY} 0 0 1 ${n.x} ${n.y}`} pathLength={1} className="arc-path arc-draw" fill="none" stroke="var(--highlight)" strokeOpacity="0.55" strokeWidth="2.5" strokeLinecap="round" />}
        <line x1={CX - RX - 30} x2={CX + RX + 30} y1={BASE} y2={BASE} stroke="var(--border)" strokeWidth="1" />
      </svg>
      {[[START, "5 AM", "left"], [12 * 60, "Noon", "top"], [END, "11 PM", "right"]].map(([m, l, side]) => {
        const p = at(m as number);
        return <span key={l as string} className="absolute whitespace-nowrap text-[13px] text-muted-foreground" style={{ left: `${(p.x / W) * 100}%`, top: `${(p.y / H) * 100}%`, transform: side === "top" ? "translate(-50%, -190%)" : "translate(-50%, 70%)" }}>{l}</span>;
      })}
      <ul aria-label="Today on the day arc">
        {groups.map((g, i) => {
          const m = g[0], p = at(m.min), Icon = MARK_ICON[m.kind];
          return (
            <li key={i} title={g.map((x) => x.label).join("\n")} className={cn("arc-marker absolute z-10 grid size-7 place-items-center rounded-full sm:size-8", MARK_STYLE[m.kind])} style={{ left: `${(p.x / W) * 100}%`, top: `${(p.y / H) * 100}%`, ["--i" as string]: i }}>
              <Icon className="size-4" strokeWidth={2} aria-hidden />
              {g.length > 1 && <span aria-hidden className="tnum absolute -right-1.5 -top-1.5 grid h-4 min-w-4 place-items-center rounded-full bg-foreground px-1 text-[10px] font-semibold leading-none text-background">+{g.length - 1}</span>}
              <span className="sr-only">{g.map((x) => x.label).join(". ")}</span>
            </li>
          );
        })}
      </ul>
      {now > START && now < END && (
        <span className="arc-marker absolute" style={{ left: `${(n.x / W) * 100}%`, top: `${(n.y / H) * 100}%`, ["--i" as string]: groups.length }}>
          <span className="block size-3.5 rounded-full bg-highlight ring-4 ring-highlight/25" />
          <span className="sr-only">Now, {clockOf(`${Math.floor(now / 60)}:${now % 60}`)}</span>
        </span>
      )}
    </div>
  );
}

function sentence(p: Parent, day: Day, s: Slot[]) {
  const { her, She } = pronoun(p, day.settings);
  const st = dayStatus(day);
  const missed = s.find((x) => x.status === "missed");
  const open = s.find((x) => x.status === "unmarked");
  const crit = day.alerts.find((a) => a.severity === "critical");
  if (st === "alert") return { st, head: `${p.name} needs you.`, sub: crit ? crit.text : `${She} missed ${her} ${clockOf(missed!.time)} ${missed!.med.name}. Maga reminded twice.` };
  if (st === "check") return { st, head: `${p.name} is doing fine, with one thing to check.`, sub: open ? `${She} hasn't marked ${her} ${clockOf(open.time)} ${open.med.name} as taken yet. Maga will ask again.` : "There's an alert waiting for you below." };
  return { st, head: `${p.name} is doing well today.`, sub: s.length ? `${She}'s taken every medicine due so far.` : "Nothing needs you right now." };
}

type Event = { ts: number; icon: typeof Check; text: string; tone?: "ok" | "alert" };
function happenings(day: Day): Event[] {
  const out: Event[] = [];
  const midnight = istNow().midnight; // day.doses also holds last night's (fetched from 3 h before midnight for slot matching)
  day.doses.filter((d) => d.ts >= midnight).forEach((d) => out.push({ ts: d.ts, icon: d.status === "taken" ? Check : X, text: `${d.status === "taken" ? "Took" : "Missed"} ${d.medication}`, tone: d.status === "taken" ? "ok" : "alert" }));
  day.alerts.forEach((a) => out.push({ ts: a.ts, icon: isScam(a) ? ShieldAlert : TriangleAlert, text: a.text, tone: a.severity === "info" ? undefined : "alert" }));
  day.memories.forEach((m) => {
    if (m.kind === "event") out.push({ ts: m.ts, icon: memKind(m) === "music" ? Music : memKind(m) === "call" ? Phone : MessageCircle, text: m.text });
    if (m.kind === "episode") { const said = m.text.split("\n").find((l) => !/^(conversation|maga:|action:)/i.test(l)); if (said) out.push({ ts: m.ts, icon: MessageCircle, text: `Talked with Maga: “${said.replace(/^[^:]+:\s*/, "")}”` }); }
  });
  return out.sort((a, b) => b.ts - a.ts).slice(0, 8);
}

const SLOT_CHIP: Record<Slot["status"], ["ok" | "check" | "alert" | "quiet", string]> = {
  taken: ["ok", "Taken"], due: ["quiet", "Due"], missed: ["alert", "Missed"], unmarked: ["check", "Not marked"],
};

export default function Today() {
  const { parent } = useParents();
  const [days, setDays] = useState<Record<string, Day>>({});
  useEffect(() => {
    if (!parent) return;
    const load = () => loadDay(parent.id, istNow().midnight).then((d) => setDays((x) => ({ ...x, [parent.id]: d })));
    load();
    const t = setInterval(load, 30_000);
    return () => clearInterval(t);
  }, [parent]);
  const day = parent && days[parent.id];
  if (!parent || !day) return <div className="hero mt-4 h-[420px] animate-pulse bg-card" aria-label="Loading today" />;

  const s = slots(day);
  const { st, head, sub } = sentence(parent, day, s);
  const last = [...day.memories].sort((a, b) => b.ts - a.ts)[0];
  const events = happenings(day);
  const attention = day.alerts.filter((a) => a.severity !== "info" && !a.acked);
  const taken = s.filter((x) => x.status === "taken").length;
  const ack = async (a: Alert) => { await api(`/alerts/${a.id}`, "PATCH", { acked: true }); setDays((x) => ({ ...x, [parent.id]: { ...day, alerts: day.alerts.map((y) => (y.id === a.id ? { ...y, acked: 1 } : y)) } })); };

  return (
    <div key={parent.id} className="space-y-6">
      <section className="hero mt-4 px-5 pb-8 pt-8 sm:px-10 sm:pt-10" aria-labelledby="status">
        <div className="mx-auto max-w-[820px]"><DayArc day={day} s={s} /></div>
        <ul className="mx-auto mt-6 flex max-w-[820px] flex-wrap justify-center gap-x-5 gap-y-2 text-[13px] text-muted-foreground" aria-label="Key">
          <li className="flex items-center gap-1.5"><span className="dot bg-good-dot" />Medicine taken</li>
          <li className="flex items-center gap-1.5"><span className="dot ring-2 ring-highlight" />Due or not marked</li>
          <li className="flex items-center gap-1.5"><span className="dot bg-bad" />Missed or scam</li>
          <li className="flex items-center gap-1.5"><span className="dot ring-1 ring-muted-foreground" />Talked or played something</li>
          <li className="flex items-center gap-1.5"><span className="dot bg-highlight ring-2 ring-highlight/25" />Now</li>
        </ul>
        <div className="mt-8 sm:mt-10">
          <h1 id="status" className="font-display text-[31px] font-medium leading-[1.12] sm:text-[44px]">
            <span className={cn("dot mr-3 size-3 align-middle", st === "ok" ? "bg-good-dot" : st === "check" ? "bg-highlight" : "bg-bad")} aria-hidden />
            {head}
          </h1>
          <p className="mt-3 max-w-[620px] text-[16px] text-muted-foreground">{sub}</p>
          <dl className="mt-6 flex flex-wrap gap-x-8 gap-y-3 text-[15px]">
            <div className="flex items-baseline gap-2"><dt className="sr-only">Medicines</dt><dd className="tnum font-display text-[25px] font-semibold">{taken}/{s.length}</dd><span className="text-muted-foreground">medicines taken</span></div>
            <div className="flex items-baseline gap-2"><dt className="sr-only">Scams</dt><dd className="tnum font-display text-[25px] font-semibold">{day.alerts.filter(isScam).length}</dd><span className="text-muted-foreground">scams blocked</span></div>
            <div className="flex items-baseline gap-2"><dt className="sr-only">Talks</dt><dd className="tnum font-display text-[25px] font-semibold">{day.memories.filter((m) => m.kind === "episode").length}</dd><span className="text-muted-foreground">talks with Maga</span></div>
            <div className="flex items-baseline gap-2"><dt className="sr-only">Last active</dt><span className="text-muted-foreground">{last ? `Last spoke with Maga at ${clock(last.ts)}` : "Hasn't spoken with Maga yet today"}</span></div>
          </dl>
        </div>
      </section>

      <OnboardingTicks p={parent} hideWhenDone />
      <FamilyTasks p={parent} />

      {attention.length > 0 && (
        <section className="panel border-bad/30 bg-bad-bg/50 p-5 sm:p-6" aria-labelledby="attn">
          <h2 id="attn" className="font-display text-[20px] font-semibold">Needs your attention</h2>
          <ul className="rows mt-3">
            {attention.map((a) => (
              <li key={a.id} className="flex flex-wrap items-center gap-3 py-3">
                <TriangleAlert className="size-4 text-bad" aria-hidden />
                <span className="tnum w-16 text-[13px] text-muted-foreground">{clock(a.ts)}</span>
                <span className="min-w-0 basis-full sm:flex-1 sm:basis-auto">{a.text}</span>
                <button onClick={() => ack(a)} className="min-h-9 rounded-full px-3 text-[13px] font-medium ring-1 ring-border hover:bg-card">Mark as seen</button>
              </li>
            ))}
          </ul>
        </section>
      )}

      <div className="grid gap-6 lg:grid-cols-[1.1fr_1fr]">
        <section className="panel p-5 sm:p-6" aria-labelledby="meds">
          <h2 id="meds" className="font-display text-[20px] font-semibold">Medicines today</h2>
          {s.length === 0 ? <p className="mt-3 text-muted-foreground">No medicines yet. Add them in What Maga knows, and Maga reminds {parent.name} on time.</p> : (
            <ul className="rows mt-3">
              {s.map((x) => (
                <li key={x.med.name + x.time} className="flex items-center gap-4 py-3.5">
                  <span className="tnum w-[72px] shrink-0 text-[15px] text-muted-foreground">{clockOf(x.time)}</span>
                  <span className="min-w-0 flex-1">
                    <span className="font-medium">{x.med.name}</span> <span className="text-muted-foreground">{x.med.dose}</span>
                    <span className="block text-[13px] text-muted-foreground">{[x.med.purpose && `For ${x.med.purpose}`, x.med.food].filter(Boolean).join(", ")}</span>
                  </span>
                  <Chip tone={SLOT_CHIP[x.status][0]}>{x.status === "taken" ? `Taken${late(x) ? " late," : ""} ${clock(x.ts!)}` : SLOT_CHIP[x.status][1]}</Chip>
                </li>
              ))}
            </ul>
          )}
        </section>
        <section className="panel p-5 sm:p-6" aria-labelledby="happened">
          <h2 id="happened" className="font-display text-[20px] font-semibold">What happened today</h2>
          {events.length === 0 ? <p className="mt-3 text-muted-foreground">A quiet day so far. Things {parent.name} does with Maga show up here.</p> : (
            <ol className="relative mt-4 space-y-4 before:absolute before:bottom-2 before:left-[15px] before:top-2 before:w-px before:bg-border">
              {events.map((e, i) => (
                <li key={i} className="relative flex gap-3">
                  <span className={cn("z-10 grid size-8 shrink-0 place-items-center rounded-full bg-card ring-1 ring-border", e.tone === "ok" && "text-good", e.tone === "alert" && "text-bad")}><e.icon className="size-4" aria-hidden /></span>
                  <span className="min-w-0 pt-1"><span className="tnum block text-[13px] text-muted-foreground">{clock(e.ts)}</span><span className="line-clamp-2">{e.text}</span></span>
                </li>
              ))}
            </ol>
          )}
        </section>
      </div>
    </div>
  );
}
