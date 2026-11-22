"use client";
import { useEffect, useRef, useState } from "react";
import { Car, Check, LoaderCircle, Pill, PlayCircle, ShoppingBasket, Square } from "lucide-react";
import {
  answerTask, cancelTask, clock, getTask, TENANT, listTasks, LIVE, normOnboarding, api, useParents,
  type OnboardStep, type Parent, type Task,
} from "@/lib/maga";
import { cn } from "@/lib/utils";
import { Chip } from "./ui";

const EXPERT = {
  ride: { icon: Car, label: "Book a ride", yes: "Book it", no: "Don't book" },
  youtube: { icon: PlayCircle, label: "Play something", yes: "Go ahead", no: "Don't" },
  medicine: { icon: Pill, label: "Medicine reminder", yes: "Go ahead", no: "Don't" },
  groceries: { icon: ShoppingBasket, label: "Order groceries", yes: "Order it", no: "Don't order" },
} as const;
type Expert = keyof typeof EXPERT;
const PREFILL: Record<Expert, (n: string) => string> = {
  ride: (n) => `Book ${n} an auto to the temple`,
  youtube: (n) => `Play Hanuman Chalisa on ${n}'s phone`,
  medicine: (n) => `Remind ${n} about her night medicine now`,
  groceries: (n) => `Order ${n}'s usual milk and atta`,
};
/** Which expert a free-text request is for. */
export const guess = (t: string): Expert | null =>
  /\b(ride|cab|auto|taxi|uber|ola|rapido|temple|clinic|drop|take (her|him) to)\b/i.test(t) ? "ride"
  : /\b(play|bhajan|video|youtube|song|music|chalisa)\b/i.test(t) ? "youtube"
  : /\b(remind|medicine|tablet|dose|dawai|metformin|pill)\b/i.test(t) ? "medicine"
  : /\b(order|grocer|milk|atta|blinkit|zepto|vegetables|buy)\b/i.test(t) ? "groceries" : null;

const STATE_WORDS: Record<Task["state"], [string, "ok" | "check" | "alert" | "quiet"]> = {
  queued: ["Sending to her phone", "quiet"], running: ["Working on her phone", "check"], needs_approval: ["Waiting for your OK", "check"],
  done: ["Done", "ok"], declined: ["You said no", "quiet"], failed: ["Didn't work", "alert"], offline: ["Her phone is offline", "alert"], cancelled: ["Stopped", "quiet"],
};
/** A finished task's result in plain words: a ride reads as a sentence, anything else as labelled parts. */
/** Brain's step and question text, made calm: no empty 'About .', no doubled words ('Clear text Clear text'), no raw '(failed)'. */
export function tidy(t: string): { text: string; failed: boolean } {
  let x = String(t ?? "").replace(/\s*About\s*(₹\s*)?\.(?=\s|$)/g, "").replace(/\s+/g, " ").trim();
  const failed = /\((failed|error)[^)]*\)\s*$/i.test(x);
  x = x.replace(/\s*\((failed|error|ok)[^)]*\)\s*$/i, "");
  const w = x.split(" ");
  if (w.length % 2 === 0 && w.length > 1 && w.slice(0, w.length / 2).join(" ") === w.slice(w.length / 2).join(" ")) x = w.slice(0, w.length / 2).join(" ");
  if (/^Tapped .{1,2}$/i.test(x)) x = "Tapped a key";
  return { text: x.length > 160 ? x.slice(0, 157) + "…" : x, failed };
}
/** The approval's detail: a sentence, or the parts that matter from an object (never the raw screen). */
const fareText = (f: unknown) => (typeof f === "number" ? `₹${f}` : typeof f === "string" && /\d/.test(f) ? f : "");
function approvalLine(a: Task["approval"]): string {
  if (!a) return "";
  const d = a.detail as unknown;
  const what = typeof d === "string" ? tidy(d).text
    : d && typeof d === "object" ? [(d as { vehicle?: string }).vehicle, (d as { place?: string }).place && `to ${(d as { place: string }).place}`].filter(Boolean).join(" ") : "";
  const fare = fareText(a.fare) || (d && typeof d === "object" ? fareText((d as { fare?: unknown }).fare) : "");
  return [what, fare && `Fare ${fare}`].filter(Boolean).join(". ");
}

const resultText = (r: unknown): string => {
  if (r && typeof r === "object" && !Array.isArray(r)) {
    const o = r as Record<string, unknown>;
    if (o.trip || o.plate || o.eta) return [o.trip && `Booked: ${o.trip}.`, o.plate && `Car ${o.plate}`, o.eta && `arriving in ${o.eta}`, o.fare && `fare ${o.fare}`].filter(Boolean).join(", ").replace(/\.,/, ".") + ".";
    if (o.total || o.items) return [`Ordered${o.app ? ` on ${o.app}` : ""}`, o.total && `total ${o.total}`, o.eta && `arriving in ${o.eta}`].filter(Boolean).join(", ") + ".";
  }
  return plain(r);
};
const plain = (r: unknown): string =>
  r == null ? "" : typeof r === "string" ? r : Array.isArray(r) ? r.map(plain).join(", ")
  : Object.entries(r as Record<string, unknown>).filter(([, v]) => v != null && v !== "").map(([k, v]) => `${k[0].toUpperCase()}${k.slice(1).replace(/_/g, " ")}: ${typeof v === "object" ? plain(v) : v}`).join(", ");

/** The approval panel: the one moment the son decides (Book, Pay). */
export function Approval({ t, name, onAnswered, compact }: { t: Task; name: string; onAnswered: () => void; compact?: boolean }) {
  const [busy, setBusy] = useState(false);
  const words = EXPERT[t.expert as Expert] ?? { yes: "Yes, go ahead", no: "No" };
  const answer = async (yes: boolean) => { setBusy(true); await answerTask(t.id, yes); setBusy(false); onAnswered(); };
  return (
    <div role="alert" className={cn("rounded-[18px] border border-highlight/60 bg-highlight-bg", compact ? "flex flex-wrap items-center gap-3 px-4 py-3" : "p-5")}>
      <div className="min-w-0 flex-1">
        <p className={cn("font-display font-semibold", compact ? "text-[17px]" : "text-[22px] leading-snug")}>{(t.approval?.question && tidy(t.approval.question).text) || `Shall Maga go ahead for ${name}?`}</p>
        {approvalLine(t.approval) && <p className="mt-1 text-[15px] text-muted-foreground">{approvalLine(t.approval)}</p>}
        {!compact && <p className="mt-1 text-[13px] text-muted-foreground">Her screen says &lsquo;सिद्धार्थ से पूछ रहा हूँ…&rsquo; until you answer.</p>}
      </div>
      <div className={cn("flex gap-2", !compact && "mt-4")}>
        <button className="btn-primary" disabled={busy} onClick={() => answer(true)}>{words.yes}</button>
        <button className="btn-quiet" disabled={busy} onClick={() => answer(false)}>{words.no}</button>
      </div>
    </div>
  );
}

/** Her phone's screen for this task (GET /v1/tasks/{id}/screen), refreshed every second while it runs; hidden until one exists. */
function LiveScreen({ id, name, live }: { id: string; name: string; live: boolean }) {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    let stop = false;
    const pull = () => {
      const url = `/api/v1/tasks/${encodeURIComponent(id)}/screen?t=${Date.now()}`;
      const img = new Image(); // preload, then swap, so the frame never flickers
      img.onload = () => { if (!stop) setSrc(url); };
      img.src = url;
    };
    pull();
    const timer = live ? setInterval(pull, 1000) : undefined;
    return () => { stop = true; if (timer) clearInterval(timer); };
  }, [id, live]);
  if (!src) return null;
  return (
    <figure className="m-0 justify-self-center">
      <div className="w-[150px] rounded-[24px] bg-[#0d1020] p-[5px] shadow-[0_18px_40px_-20px_rgba(31,37,71,.55)]">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={src} alt={`${name}'s phone screen during this task`} className="block w-full rounded-[19px]" />
      </div>
      <figcaption className="mt-2 flex items-center justify-center gap-1.5 text-[13px] text-muted-foreground">
        {live && <span className="dot size-1.5 bg-bad" aria-hidden />}{name}&rsquo;s phone{live ? ", live" : ""}
      </figcaption>
    </figure>
  );
}

/** One task, live: steps as they arrive, the approval when it's needed, then a plain ending. */
function TaskCard({ id, name, onSettled }: { id: string; name: string; onSettled: () => void }) {
  const [t, setT] = useState<Task | null>(null);
  const [lost, setLost] = useState(false);
  const [stopping, setStopping] = useState(false);
  const settled = useRef(false);
  const load = async () => {
    const x = await getTask(id);
    if (!x) { setLost(true); return; }
    setT(x);
    if (!LIVE.includes(x.state) && !settled.current) { settled.current = true; onSettled(); }
  };
  useEffect(() => {
    load();
    const timer = setInterval(() => { if (!settled.current) load(); }, 1000);
    return () => clearInterval(timer);
  }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  if (lost && !t) return <p className="mt-4 text-[15px] text-bad">Lost track of this task. It may still finish on her phone; check the list below in a moment.</p>;
  if (!t) return <div className="mt-4 h-24 animate-pulse rounded-xl bg-secondary" />;
  const [words, tone] = STATE_WORDS[t.state] ?? ["", "quiet"];
  const live = t.state === "queued" || t.state === "running";
  const stop = async () => { setStopping(true); await cancelTask(t.id); await load(); setStopping(false); };
  return (
    <section className="mt-5 rounded-[18px] border border-border bg-background p-5" aria-live="polite" aria-label="Task progress">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-medium">&ldquo;{t.request}&rdquo;</p>
        <span className="flex items-center gap-2">
          <Chip tone={tone}>{words}</Chip>
          {LIVE.includes(t.state) && <button onClick={stop} disabled={stopping} className="inline-flex min-h-9 items-center gap-1.5 rounded-full px-3 text-[13px] font-medium ring-1 ring-border hover:bg-bad-bg hover:text-bad"><Square className="size-3" aria-hidden />{stopping ? "Stopping…" : "Stop"}</button>}
        </span>
      </div>
      <div className="mt-4 grid gap-5 sm:grid-cols-[minmax(0,1fr)_auto]">
      <ol className="space-y-2.5">
        {t.steps.map((s, i) => {
          const last = i === t.steps.length - 1 && live;
          return (
            <li key={i} className="flex gap-3 text-[15px]">
              {last ? <LoaderCircle className="size-5 shrink-0 animate-spin text-highlight" aria-hidden />
                : tidy(s.text).failed ? <span className="mt-1 size-3 shrink-0 rounded-full ring-2 ring-highlight" style={{ margin: "4px" }} aria-hidden />
                : <span className="grid size-5 shrink-0 place-items-center rounded-full bg-good-dot text-white"><Check className="size-3" aria-hidden /></span>}
              <span className={cn("min-w-0 flex-1", tidy(s.text).failed && "text-muted-foreground")} title={s.text}>{tidy(s.text).text}{tidy(s.text).failed && <span className="text-[13px]"> (didn&rsquo;t work, trying another way)</span>}</span><span className="tnum shrink-0 text-[13px] text-muted-foreground">{clock(s.ts)}</span>
            </li>
          );
        })}
        {!t.steps.length && live && <li className="flex gap-3 text-[15px] text-muted-foreground"><LoaderCircle className="size-5 animate-spin text-highlight" aria-hidden />Telling {name} first, then starting on her phone…</li>}
      </ol>
      <LiveScreen id={t.id} name={name} live={LIVE.includes(t.state)} />
      </div>
      {t.state === "needs_approval" && <div className="mt-4"><Approval t={t} name={name} onAnswered={load} /></div>}
      {t.state === "done" && <p className="mt-4 rounded-xl bg-good-bg px-4 py-3 text-[15px] text-good">{resultText(t.result) || `Done. Maga told ${name}.`}</p>}
      {t.state === "cancelled" && <p className="mt-4 rounded-xl bg-secondary px-4 py-3 text-[15px]">Stopped. Maga told {name}.</p>}
      {t.state === "declined" && <p className="mt-4 rounded-xl bg-secondary px-4 py-3 text-[15px]">You said no, so Maga stopped and told {name} kindly.</p>}
      {t.state === "offline" && <p className="mt-4 rounded-xl bg-bad-bg px-4 py-3 text-[15px] text-bad">{name}&rsquo;s phone isn&rsquo;t connected right now, so nothing was sent. Try again when her phone is on.</p>}
      {t.state === "failed" && <p className="mt-4 rounded-xl bg-bad-bg px-4 py-3 text-[15px] text-bad">{t.error || "Something went wrong on her phone."} Nothing was booked or paid. You can ask again.</p>}
    </section>
  );
}

/** Today: 'Ask Maga to do something for Amma', the live task, and recent tasks. */
export function FamilyTasks({ p }: { p: Parent }) {
  const [text, setText] = useState("");
  const [picked, setPicked] = useState<Expert | null>(null);
  const [active, setActive] = useState<string | null>(null);
  const [recent, setRecent] = useState<Task[] | null>(null);
  const [err, setErr] = useState("");
  const [sending, setSending] = useState(false);
  const expert = picked ?? guess(text);
  // a task still in flight (e.g. started before he navigated away, or approved from the banner) comes back as the live card
  const loadRecent = () => listTasks(p.id, 6).then((l) => {
    setRecent(l);
    const live = l?.find((t) => LIVE.includes(t.state));
    if (live) setActive((a) => a ?? live.id);
  });
  useEffect(() => {
    setActive(null); setText(""); setPicked(null); loadRecent();
    const timer = setInterval(loadRecent, 5000);
    return () => clearInterval(timer);
  }, [p.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const send = async () => {
    if (!expert) { setErr("Say what kind of help it is: a ride, something to play, a medicine reminder or groceries."); return; }
    setErr(""); setSending(true);
    // fetch directly so the backend's own reason (e.g. her phone is offline) reaches the son
    const res = await fetch(`/api/v1/tenants/${TENANT}/users/${p.id}/tasks`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ expert, request: text.trim(), asker: "siddarth" }) }).catch(() => null);
    const body = await res?.json().catch(() => null);
    setSending(false);
    const id = res?.ok && body ? (body.task ?? body.id) : null;
    if (!id) { setErr(typeof body?.detail === "string" ? `${body.detail}.` : `Couldn't reach ${p.name}'s phone through the backend. Check that it's running, then try again.`); return; }
    setActive(id); setText(""); setPicked(null); loadRecent();
  };

  return (
    <section className="panel p-5 sm:p-6" aria-labelledby="ask">
      <h2 id="ask" className="font-display text-[20px] font-semibold">Ask Maga to do something for {p.name}</h2>
      <p className="mt-1 text-[15px] text-muted-foreground">Maga tells {p.name} first, does it on her phone, and asks you before it books or pays.</p>
      <div className="mt-4 flex flex-wrap gap-2">
        {(Object.keys(EXPERT) as Expert[]).map((k) => {
          const { icon: Icon, label } = EXPERT[k];
          return (
            <button key={k} onClick={() => { setPicked(k); setText(PREFILL[k](p.name)); setErr(""); }} aria-pressed={expert === k}
              className={cn("inline-flex min-h-10 items-center gap-2 rounded-full px-4 text-[15px] ring-1 transition-colors", expert === k ? "bg-foreground text-background ring-foreground" : "bg-card ring-border hover:bg-secondary")}>
              <Icon className="size-4" aria-hidden />{label}
            </button>
          );
        })}
      </div>
      <form className="mt-3 flex flex-col gap-3 sm:flex-row" onSubmit={(e) => { e.preventDefault(); if (text.trim()) send(); }}>
        <input className="input flex-1" value={text} onChange={(e) => { setText(e.target.value); setPicked(null); }} placeholder={`For example: book ${p.name} an auto to the temple`} aria-label={`What should Maga do for ${p.name}?`} />
        <button className="btn-primary" disabled={!text.trim() || sending}>{sending ? "Sending…" : "Ask Maga"}</button>
      </form>
      {err && <p role="alert" className="mt-2 text-[15px] text-bad">{err}</p>}
      {active && <TaskCard key={active} id={active} name={p.name} onSettled={loadRecent} />}
      {!!recent?.length && (
        <div className="mt-6">
          <h3 className="text-[13px] text-muted-foreground">Recent</h3>
          <ul className="rows mt-1">
            {recent.filter((t) => t.id !== active).slice(0, 5).map((t) => {
              const Icon = EXPERT[t.expert as Expert]?.icon ?? Check;
              const [words, tone] = STATE_WORDS[t.state] ?? ["", "quiet"];
              return (
                <li key={t.id} className="flex items-center gap-3 py-2.5 text-[15px]">
                  <Icon className="size-4 shrink-0 text-muted-foreground" aria-hidden />
                  <button className="min-w-0 flex-1 truncate text-left hover:underline" onClick={() => setActive(t.id)}>{t.request}</button>
                  <Chip tone={tone}>{words}</Chip>
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </section>
  );
}

/** A banner on every page while a task waits for the son's OK. */
export function ApprovalBanner() {
  const { parents } = useParents();
  const [waiting, setWaiting] = useState<{ t: Task; name: string }[]>([]);
  useEffect(() => {
    if (!parents?.length) return;
    const poll = async () => {
      const lists = await Promise.all(parents.map(async (p) => ((await listTasks(p.id, 5)) ?? []).filter((t) => t.state === "needs_approval").map((t) => ({ t, name: p.name }))));
      setWaiting(lists.flat());
    };
    poll();
    const timer = setInterval(poll, 3000);
    return () => clearInterval(timer);
  }, [parents]);
  if (!waiting.length) return null;
  return (
    <div className="mx-auto mt-3 w-full max-w-[1120px] space-y-2 px-4 sm:px-8">
      {waiting.map(({ t, name }) => <Approval key={t.id} t={t} name={name} compact onAnswered={() => setWaiting((w) => w.filter((x) => x.t.id !== t.id))} />)}
    </div>
  );
}

/** Her phone's setup, live while she goes through it. */
export function OnboardingTicks({ p, hideWhenDone }: { p: Parent; hideWhenDone?: boolean }) {
  const [steps, setSteps] = useState<OnboardStep[] | null | undefined>(undefined);
  useEffect(() => {
    let stop = false;
    const load = () => api<unknown>(`/users/${p.id}/onboarding`).then((r) => { if (!stop) setSteps(normOnboarding(r)); });
    load();
    const timer = setInterval(load, 2000);
    return () => { stop = true; clearInterval(timer); };
  }, [p.id]);
  if (!steps?.length) return null;
  const done = steps.filter((s) => s.done).length;
  if (hideWhenDone && done === steps.length) return null;
  return (
    <section className="panel p-5 sm:p-6" aria-labelledby={`ob-${p.id}`} aria-live="polite">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id={`ob-${p.id}`} className="font-display text-[20px] font-semibold">{p.name}&rsquo;s phone setup</h2>
        <span className="tnum text-[13px] text-muted-foreground">{done === steps.length ? "All set" : `${done} of ${steps.length} done`}</span>
      </div>
      <ul className="mt-3 flex flex-wrap gap-2">
        {steps.map((s) => (
          <li key={s.key}><Chip tone={s.done ? "ok" : "quiet"}>{s.done ? <Check className="size-3.5" aria-hidden /> : <span className="dot size-1.5 bg-muted-foreground/50" aria-hidden />}{s.label}</Chip></li>
        ))}
      </ul>
      {done < steps.length && <p className="mt-3 text-[13px] text-muted-foreground">Maga is talking {p.name} through these on her phone. This updates by itself.</p>}
    </section>
  );
}

