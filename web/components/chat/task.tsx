"use client";
// One family task, inline in the chat: her phone's screen, the steps ticking, Stop, and the son's OK at Book/Pay.
import { useEffect, useRef, useState } from "react";
import { Check, LoaderCircle, Square } from "lucide-react";
import { Button } from "@/components/ui/button";
import { answerTask, cancelTask, getTask, LIVE, tripOf, WATCH, type Task } from "@/lib/maga";
import { TripCard } from "@/components/trip";
import { cn } from "@/lib/utils";

/** Brain's text made calm: no empty 'About .', no raw '(failed)'. */
const tidy = (t: unknown) => String(t ?? "").replace(/\s*About\s*(₹\s*)?\.(?=\s|$)/g, "").replace(/\s*\((failed|error|ok)[^)]*\)\s*$/i, "").replace(/\s+/g, " ").trim();
const fare = (f: unknown) => (typeof f === "number" ? `₹${f}` : typeof f === "string" && /\d/.test(f) ? (/₹/.test(f) ? f : `₹${f}`) : "");

/** 'Book Uber Auto to Sri Venkateswara Temple, about ₹142?' from whatever the approval carries. */
function question(t: Task) {
  const a = t.approval;
  if (a?.question) return tidy(a.question);
  const d = (a?.detail && typeof a.detail === "object" ? a.detail : {}) as { vehicle?: string; place?: string; fare?: unknown };
  const f = fare(a?.fare) || fare(d.fare);
  return d.place ? `Book ${d.vehicle ?? "a ride"} to ${d.place}${f ? `, about ${f}` : ""}?` : "Shall Maga go ahead?";
}

const resultText = (r: unknown): string => {
  if (typeof r === "string") return tidy(r);
  if (r && typeof r === "object") {
    const o = r as Record<string, unknown>;
    if ((o.trip && typeof o.trip !== "object") || o.plate || o.eta) return ["Booked", o.trip && `: ${o.trip}`, o.plate && `, car ${o.plate}`, o.eta && `, arriving in ${o.eta}`].filter(Boolean).join("") + ".";
    if (o.total) return `Ordered, total ${o.total}.`;
  }
  return "";
};

/** Each end state as one plain sentence. */
function ending(t: Task, name: string): [string, "ok" | "quiet" | "bad"] | null {
  switch (t.state) {
    case "done": return tripOf(t) ? null : [resultText(t.result) || `Done. Maga told ${name}.`, "ok"];
    case "declined": return [`You said not now, so Maga stopped and told ${name} kindly.`, "quiet"];
    case "cancelled": return [`Stopped. Maga told ${name}.`, "quiet"];
    case "offline": return [`${name}'s phone isn't connected right now, so nothing was sent. Try again when her Maga app is open.`, "quiet"];
    case "failed": return [`${tidy(t.error) || "It got stuck on her phone"}. Nothing was booked or paid.`, "bad"];
    default: return null;
  }
}

/** Her screen for this task (GET /v1/tasks/{id}/screen) about every second; preloaded so it never flickers. */
function Phone({ id, name, live }: { id: string; name: string; live: boolean }) {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    if (!live) return; // a finished task keeps its last frame; never ask for one it doesn't have (a 404 is a console error)
    let stop = false;
    const pull = () => {
      const url = `/api/v1/tasks/${encodeURIComponent(id)}/screen?t=${Date.now()}`;
      const img = new Image();
      img.onload = () => { if (!stop) setSrc(url); };
      img.src = url;
    };
    pull();
    const timer = setInterval(pull, 1000);
    return () => { stop = true; clearInterval(timer); };
  }, [id, live]);
  if (!live && !src) return null;
  return (
    <div className="w-[112px] shrink-0 rounded-[20px] bg-[#0f2418] p-1 shadow-float">
      <div className="relative overflow-hidden rounded-[16px] bg-secondary" style={{ aspectRatio: "9 / 19.5" }}>
        {src
          ? // eslint-disable-next-line @next/next/no-img-element
            <img src={src} alt={`${name}'s phone screen`} className="absolute inset-0 size-full object-cover object-top" />
          : <span className="absolute inset-0 grid place-content-center gap-1.5 p-2 text-center text-[11px] leading-tight text-muted-foreground"><LoaderCircle className="mx-auto size-4 animate-spin text-primary" aria-hidden />Waiting for her screen</span>}
      </div>
    </div>
  );
}

export function ChatTask({ id, name }: { id: string; name: string }) {
  const [t, setT] = useState<Task | null>(null);
  const [lost, setLost] = useState(false);
  const [busy, setBusy] = useState(false);
  const done = useRef(false);
  const load = async () => {
    const x = await getTask(id);
    if (!x) { setLost(true); return; }
    setT(x);
    done.current = !WATCH.includes(x.state); // a booked ride keeps updating: the OTP arrives, or it gets cancelled
  };
  useEffect(() => {
    load(); // eslint-disable-line react-hooks/set-state-in-effect -- polling a live task is the point
    const timer = setInterval(() => { if (!done.current) load(); }, 1000);
    return () => clearInterval(timer);
  }, [id]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!t) return lost
    ? <p className="text-[14px] text-muted-foreground">I lost track of this task. It may still finish on {name}&rsquo;s phone.</p>
    : <div className="h-24 animate-pulse rounded-xl bg-secondary" />;
  const live = LIVE.includes(t.state);
  const end = ending(t, name);
  const act = async (f: () => Promise<unknown>) => { setBusy(true); await f(); await load(); setBusy(false); };
  // an offline task's only step repeats the ending; don't say it twice
  const steps = t.state === "offline" ? [] : t.steps;
  return (
    <div className="w-full rounded-2xl border bg-card p-3" aria-live="polite" aria-label="Task progress">
      <div className="flex gap-3">
        <Phone id={t.id} name={name} live={live} />
        <div className="min-w-0 flex-1">
          <p className="text-[14px] font-medium leading-snug">{t.request}</p>
          <ol className="mt-2 space-y-1.5">
            {steps.map((s, i) => {
              const cur = live && t.state !== "needs_approval" && i === steps.length - 1;
              return (
                <li key={i} className="flex items-start gap-2 text-[13px] leading-snug">
                  {cur ? <span className="mt-1 size-2.5 shrink-0 animate-pulse rounded-full bg-primary" aria-hidden />
                    : <span className="mt-0.5 grid size-3.5 shrink-0 place-items-center rounded-full bg-ok text-white"><Check className="size-2.5" aria-hidden /></span>}
                  <span className="min-w-0">{tidy(s.text)}</span>
                </li>
              );
            })}
            {live && !steps.length && <li className="flex items-center gap-2 text-[13px] text-muted-foreground"><span className="size-2.5 animate-pulse rounded-full bg-primary" aria-hidden />Telling {name} first, then starting on her phone</li>}
            {t.state === "needs_approval" && <li className="flex items-center gap-2 text-[13px]"><span className="size-2.5 animate-pulse rounded-full bg-primary" aria-hidden />Waiting for your OK</li>}
          </ol>
          {live && t.state !== "needs_approval" && (
            <Button variant="outline" size="sm" className="mt-3 rounded-full hover:bg-bad-bg hover:text-bad" disabled={busy} onClick={() => act(() => cancelTask(t.id))}>
              <Square className="size-3" aria-hidden />{busy ? "Stopping…" : "Stop"}
            </Button>
          )}
          {end && <p className={cn("mt-2 text-[14px]", end[1] === "ok" ? "text-good" : end[1] === "bad" ? "text-bad" : "text-foreground")}>{end[0]}</p>}
        </div>
      </div>
      {(t.state === "booked" || t.state === "ride_cancelled" || (t.state === "done" && tripOf(t))) && <div className="mt-3"><TripCard t={t} name={name} onChanged={() => { done.current = false; load(); }} /></div>}
      {t.state === "needs_approval" && (
        <div role="alert" className="mt-3 rounded-xl border border-primary/50 bg-background p-3 shadow-glow">
          <p className="text-[15px] font-medium leading-snug">{question(t)}</p>
          <div className="mt-3 flex justify-end gap-2">
            <Button variant="outline" disabled={busy} onClick={() => act(() => answerTask(t.id, false))}>Not now</Button>
            <Button disabled={busy} onClick={() => act(() => answerTask(t.id, true))}>{t.expert === "ride" ? "Book it" : "Go ahead"}</Button>
          </div>
        </div>
      )}
    </div>
  );
}
