"use client";
// The chat dock on every page: a floating 'Ask Maga anything…' bar that opens a right-side chat panel.
// Do-requests become family tasks (rendered inline, live); anything else is a question for POST /users/{u}/ask.
import { Suspense, useEffect, useRef, useState, type FormEvent } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { ArrowUp, Car, Pill, Sparkles, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api, TENANT, useParents, type Med, type Parent, type Row } from "@/lib/maga";
import { cn } from "@/lib/utils";
import { ChatTask } from "./chat/task";
import { RIDE_EVENT } from "./demo-flow";

type Expert = "ride" | "youtube" | "medicine" | "groceries";
type Msg = { id: string; me?: boolean; text?: string; task?: { id: string; name: string }; trace?: { id: string; user: string }; choose?: string };
const KEY = "maga.chat";
const uid = () => `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 7)}`;

/** A do-request's expert, 'call' (not something Maga can do from here), or null for a question. */
export function expertOf(t: string): Expert | "call" | null {
  if (/^(did|does|do|has|have|had|is|was|are|were|what|what's|whats|when|where|which|who|why|how|any|tell me)\b/i.test(t.trim())) return null;
  if (/\b(book|ride|cab|auto|taxi|uber|ola|rapido|drop (her|him))\b/i.test(t)) return "ride";
  if (/\b(play|put on)\b/i.test(t)) return "youtube";
  if (/\bremind\b/i.test(t)) return "medicine";
  if (/\b(order|buy)\b/i.test(t)) return "groceries";
  if (/\b(call|ring|phone)\b/i.test(t)) return "call";
  return null;
}

/** The parent named in the text: name, id, aliases (माँ, पापा), and mom/dad in English. */
function named(t: string, parents: Parent[]): Parent | undefined {
  const low = t.toLowerCase();
  return parents.find((p) => {
    const extra = p.aliases.includes("माँ") ? ["mom", "mum", "mother", "maa"] : p.aliases.includes("पापा") ? ["dad", "father", "papa"] : [];
    return [p.name, p.id, ...p.aliases, ...extra].some((n) => n && (/[^\x00-\x7f]/.test(n) ? t.includes(n) : new RegExp(`\\b${n.toLowerCase().replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\b`).test(low)));
  });
}

// Suspense: usePathname would otherwise block prerendering on dynamic routes like /parent/[id]
export const ChatDock = () => <Suspense><Dock /></Suspense>;

function Dock() {
  const { parents, setCurrent } = useParents();
  const path = usePathname();
  const pageParent = parents?.find((p) => p.id === path?.match(/^\/parent\/([^/?#]+)/)?.[1]);
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  // read once on the client; nothing renders from msgs until the panel opens (after hydration), so no mismatch
  const [msgs, setMsgs] = useState<Msg[]>(() => { try { return JSON.parse(sessionStorage.getItem(KEY) ?? "[]"); } catch { return []; } });
  const [busy, setBusy] = useState(false);
  const [ride, setRide] = useState(0); // bumped by the Demo flow: remount QuickPicks on Book a ride
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => { // after hydration: ?chat=open opens the panel (for links and the recording)
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (new URLSearchParams(location.search).get("chat") === "open") setOpen(true);
    const demoRide = () => { setOpen(true); setRide((n) => n + 1); };
    addEventListener(RIDE_EVENT, demoRide);
    return () => removeEventListener(RIDE_EVENT, demoRide);
  }, []);
  useEffect(() => {
    try { sessionStorage.setItem(KEY, JSON.stringify(msgs.slice(-60))); } catch {}
    end.current?.scrollIntoView({ block: "end" });
  }, [msgs, busy]);
  useEffect(() => {
    if (!open) return;
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    addEventListener("keydown", esc);
    // on wide screens the page makes room (layout pads by --chat-w); below 1200 px the panel overlays
    const wide = matchMedia("(min-width: 1200px)");
    const room = () => document.documentElement.style.setProperty("--chat-w", wide.matches ? "420px" : "0px");
    room();
    wide.addEventListener("change", room);
    return () => {
      removeEventListener("keydown", esc);
      wide.removeEventListener("change", room);
      document.documentElement.style.setProperty("--chat-w", "0px");
    };
  }, [open]);

  const say = (m: Omit<Msg, "id">) => setMsgs((l) => [...l, { id: uid(), ...m }]);

  /** Do it (a family task) or answer it (ask), for one parent. */
  async function run(t: string, p: Parent, forced?: Expert) {
    const expert = forced ?? expertOf(t);
    if (expert === "call") return say({ text: `I can't place calls from here yet. I can book ${p.name} a ride, play something on ${p.id === "appa" ? "his" : "her"} phone, remind a medicine or order groceries.` });
    setBusy(true);
    if (expert) {
      const res = await fetch(`/api/v1/tenants/${TENANT}/users/${p.id}/tasks`, {
        method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ expert, request: t, asker: "siddarth" }),
      }).catch(() => null);
      const body = await res?.json().catch(() => null);
      const id = res?.ok ? (body?.task ?? body?.id) : null;
      setBusy(false);
      return say(id ? { task: { id: String(id), name: p.name } }
        : { text: typeof body?.detail === "string" ? `${body.detail}.` : `I couldn't reach ${p.name}'s phone just now. Try again in a moment.` });
    }
    const r = await api<{ answer: string; trace_id?: string }>(`/users/${p.id}/ask`, "POST", { question: t, asker: "siddarth" });
    setBusy(false);
    say(r?.answer ? { text: r.answer, trace: r.trace_id ? { id: r.trace_id, user: p.id } : undefined } : { text: "I can't answer questions yet; try asking me to do something." });
  }

  function send(t: string, p?: Parent, forced?: Expert) {
    t = t.trim();
    if (!t || busy) return;
    say({ me: true, text: t });
    setText("");
    const who = p ?? named(t, parents ?? []) ?? pageParent ?? (parents?.length === 1 ? parents[0] : undefined);
    if (who) return run(t, who, forced);
    if (!parents?.length) return say({ text: "I can't see the family list right now. Try again in a moment." });
    say({ text: `${parents.map((x) => x.name).join(" or ")}?`, choose: t });
  }
  const pick = (m: Msg, p: Parent) => {
    setMsgs((l) => l.map((x) => (x.id === m.id ? { ...x, choose: undefined, text: `For ${p.name}.` } : x)));
    run(m.choose!, p);
  };
  const submit = (e: FormEvent) => { e.preventDefault(); send(text); };

  const bar = (inPanel: boolean) => (
    <form onSubmit={submit} className={cn("flex items-center gap-2 rounded-full border bg-background py-1.5 pl-4 pr-1.5 transition-shadow focus-within:border-primary focus-within:shadow-glow", !inPanel && "shadow-float")}>
      <Sparkles className="size-4 shrink-0 text-primary" aria-hidden />
      <Input value={text} onChange={(e) => { setText(e.target.value); setOpen(true); }} onFocus={() => setOpen(true)} autoFocus={inPanel}
        placeholder="Ask Maga anything…" aria-label="Ask Maga anything"
        className="h-9! border-0! bg-transparent! px-0! text-[15px]! shadow-none ring-0! outline-none!" />
      <Button type="submit" size="icon-lg" className="rounded-full" disabled={!text.trim() || busy} aria-label="Send"><ArrowUp aria-hidden /></Button>
    </form>
  );

  return (
    <>
      {!open && <div className="fixed bottom-5 left-1/2 z-30 w-[min(560px,calc(100vw-32px))] -translate-x-1/2">{bar(false)}</div>}
      {open && (
        <aside aria-label="Chat with Maga" className="fixed inset-y-0 right-0 z-40 flex w-full flex-col border-l bg-background shadow-[-16px_0_48px_-24px_rgba(30,58,43,.25)] sm:w-[420px]">
          <header className="flex items-center gap-2 border-b px-4 py-3">
            <span className="size-2 rounded-full bg-primary shadow-glow" aria-hidden />
            <h2 className="flex-1 font-heading text-[22px] leading-none">Maga</h2>
            <Button variant="ghost" size="icon" onClick={() => setOpen(false)} aria-label="Close chat"><X aria-hidden /></Button>
          </header>
          <div className="flex-1 space-y-3 overflow-y-auto px-4 py-4">
            {!msgs.length && <Bubble>Ask how {parents?.map((p) => p.name).join(" or ") || "they"} {parents && parents.length > 1 ? "are" : "is"} doing, or ask me to do something on their phone. I always ask you before anything is booked or paid.</Bubble>}
            {msgs.map((m) => m.task ? <ChatTask key={m.id} id={m.task.id} name={m.task.name} /> : (
              <Bubble key={m.id} me={m.me}>
                {m.text}
                {m.trace && <Link href={`/memory?trace=${encodeURIComponent(m.trace.id)}`} onClick={() => setCurrent(m.trace!.user)} className="mt-1.5 block text-[13px] font-medium text-good underline-offset-2 hover:underline">What Maga looked at</Link>}
                {m.choose && <span className="mt-2 flex gap-2">{parents?.map((p) => <Chip key={p.id} onClick={() => pick(m, p)}>{p.name}</Chip>)}</span>}
              </Bubble>
            ))}
            {busy && <Bubble><span className="inline-flex gap-1 py-1" aria-label="Maga is thinking">{[0, 1, 2].map((i) => <span key={i} className="size-1.5 animate-pulse rounded-full bg-muted-foreground" style={{ animationDelay: `${i * 150}ms` }} />)}</span></Bubble>}
            <div ref={end} />
          </div>
          <div className="space-y-2 border-t px-4 pb-4 pt-3">
            {parents && parents.length > 0 && <QuickPicks key={`${pageParent?.id}-${ride}`} parents={parents} initial={ride ? parents.find((x) => x.id === "amma") ?? pageParent : pageParent} preset={ride > 0} send={(t, p, x) => send(t, p, x)} />}
            {bar(true)}
          </div>
        </aside>
      )}
    </>
  );
}

function Bubble({ me, children }: { me?: boolean; children: React.ReactNode }) {
  return (
    <div className={cn("flex", me && "justify-end")}>
      <div className={cn("max-w-[85%] rounded-2xl px-3.5 py-2 text-[15px] leading-snug", me ? "rounded-br-md bg-primary text-primary-foreground" : "rounded-bl-md border bg-card")}>{children}</div>
    </div>
  );
}

function Chip({ on, onClick, children }: { on?: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button type="button" onClick={onClick} aria-pressed={on}
      className={cn("inline-flex min-h-8 items-center gap-1.5 rounded-full border px-3 text-[13px] transition-[box-shadow,background-color] hover:shadow-glow", on ? "border-primary bg-primary text-primary-foreground" : "bg-background")}>
      {children}
    </button>
  );
}

/** Book a ride (her saved places + Auto/Cab) and Remind her medicine (her medicines), for the chosen parent. */
function QuickPicks({ parents, initial, preset, send }: { parents: Parent[]; initial?: Parent; preset?: boolean; send: (t: string, p: Parent, x: Expert) => void }) {
  const [pid, setPid] = useState(initial?.id ?? parents[0].id);
  const p = parents.find((x) => x.id === pid) ?? parents[0];
  const [tab, setTab] = useState<"ride" | "medicine" | null>(preset ? "ride" : null);
  const [places, setPlaces] = useState<string[]>([]);
  const [meds, setMeds] = useState<string[]>([]);
  const [place, setPlace] = useState<string | null>(null);
  const [cab, setCab] = useState(false);
  useEffect(() => {
    api<Row<{ name: string }>[]>(`/users/${p.id}/profile/places`).then((r) => {
      const names = (r ?? []).map((x) => x.data.name).filter(Boolean);
      setPlaces(names);
      if (preset) setPlace((cur) => cur ?? names.find((n) => /temple|mandir|मंदिर/i.test(n)) ?? null);
    });
    api<Row<Med>[]>(`/users/${p.id}/profile/medications`).then((r) => setMeds((r ?? []).map((x) => x.data.name).filter(Boolean)));
  }, [p.id, preset]);
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <Chip on={tab === "ride"} onClick={() => setTab(tab === "ride" ? null : "ride")}><Car className="size-3.5" aria-hidden />Book a ride</Chip>
        <Chip on={tab === "medicine"} onClick={() => setTab(tab === "medicine" ? null : "medicine")}><Pill className="size-3.5" aria-hidden />Remind medicine</Chip>
        {parents.length > 1 && (
          <span className="ml-auto flex items-center gap-1 text-[12px] text-muted-foreground">for
            {parents.map((x) => <button key={x.id} type="button" onClick={() => { setPid(x.id); setPlace(null); }} aria-pressed={x.id === p.id} className={cn("rounded-full px-2 py-0.5", x.id === p.id ? "bg-secondary font-medium text-foreground" : "hover:text-foreground")}>{x.name}</button>)}
          </span>
        )}
      </div>
      {tab === "ride" && (
        <div className="space-y-2 rounded-xl bg-card p-2.5">
          <div className="flex flex-wrap gap-1.5">
            {places.length ? places.map((n) => <Chip key={n} on={place === n} onClick={() => setPlace(n)}>{n}</Chip>)
              : <span className="text-[13px] text-muted-foreground">No saved places for {p.name} yet. Type where to go below.</span>}
          </div>
          <div className="flex items-center gap-1.5">
            <Chip on={!cab} onClick={() => setCab(false)}>Auto</Chip>
            <Chip on={cab} onClick={() => setCab(true)}>Cab</Chip>
            <Button size="sm" className="ml-auto rounded-full px-3" disabled={!place}
              onClick={() => { send(`Book ${p.name} ${cab ? "a cab" : "an auto"} to ${place}`, p, "ride"); setTab(null); }}>
              Send<ArrowUp aria-hidden />
            </Button>
          </div>
        </div>
      )}
      {tab === "medicine" && (
        <div className="flex flex-wrap gap-1.5 rounded-xl bg-card p-2.5">
          {meds.length ? meds.map((n) => <Chip key={n} onClick={() => { send(`Remind ${p.name} to take ${n}`, p, "medicine"); setTab(null); }}>{n}</Chip>)
            : <span className="text-[13px] text-muted-foreground">No medicines saved for {p.name} yet.</span>}
        </div>
      )}
    </div>
  );
}
