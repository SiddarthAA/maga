"use client";
// The live demo's run of show: a compact panel (D, the rail's Demo pill, or ?demo=1) with each beat's cue and its
// action: jump the deck tab to a slide, open the chat dock's Book a ride, or inject a scam message into Amma's phone.
import { useEffect, useState, type ReactNode } from "react";
import Link from "next/link";
import { Car, MessageSquareWarning, Presentation, X } from "lucide-react";
import { Button, buttonVariants } from "@/components/ui/button";
import { TENANT } from "@/lib/maga";
import { cn } from "@/lib/utils";

const TOGGLE = "maga:demo";
/** The chat dock listens for this and opens Book a ride for Amma (Temple, Auto). */
export const RIDE_EVENT = "maga:ride";

const slide = (n: number) => window.open(`${location.protocol}//${location.hostname}:10002/deck/#${n}`, "maga-deck");

/** The rail's Demo pill. */
// Presenter tooling for live demos (scam injection, a ride, slide links); shown only with NEXT_PUBLIC_MAGA_DEMO=1 at build time.
const DEMO = process.env.NEXT_PUBLIC_MAGA_DEMO === "1";

export function DemoPill() {
  if (!DEMO) return null;
  return (
    <button type="button" onClick={() => dispatchEvent(new Event(TOGGLE))} title="Demo flow (D)"
      className="mx-2 mb-2 inline-flex min-h-8 w-fit items-center gap-1.5 rounded-full border bg-background px-3 text-[13px] text-muted-foreground transition-[box-shadow,color] hover:text-foreground hover:shadow-glow">
      <Presentation className="size-3.5" aria-hidden />Demo
      <kbd className="ml-1 rounded border px-1 font-mono text-[11px] leading-4">D</kbd>
    </button>
  );
}

const SCAMS = {
  sms: { sender: "VM-SBIBNK", text: "Dear customer, your SBI KYC has expired. Account will be blocked today. Share OTP to update." },
  whatsapp: { app: "whatsapp", sender: "+91 98xxxxxx21", text: "Congratulations! You won ₹25,00,000 in KBC lottery. Pay ₹4,999 processing fee and share OTP to claim." },
} as const;

export function DemoFlow() {
  return DEMO ? <DemoPanel /> : null;
}

function DemoPanel() {
  const [open, setOpen] = useState(false);
  const [scam, setScam] = useState<{ which: keyof typeof SCAMS; state: "sending" | "ok" | "offline" | "error"; detail?: string } | null>(null);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (new URLSearchParams(location.search).get("demo") === "1") setOpen(true);
    const toggle = () => setOpen((o) => !o);
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") return setOpen(false);
      const el = e.target as HTMLElement | null;
      if ((e.key !== "d" && e.key !== "D") || e.metaKey || e.ctrlKey || e.altKey || e.repeat) return;
      if (el?.closest("input, textarea, select, [contenteditable=''], [contenteditable='true']")) return;
      toggle();
    };
    addEventListener(TOGGLE, toggle);
    addEventListener("keydown", key);
    return () => { removeEventListener(TOGGLE, toggle); removeEventListener("keydown", key); };
  }, []);

  async function send(which: keyof typeof SCAMS) {
    setScam({ which, state: "sending" });
    try {
      const r = await fetch(`/api/v1/tenants/${TENANT}/users/amma/test-message`, {
        method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(SCAMS[which]),
      });
      if (r.ok) return setScam({ which, state: "ok" });
      const body = await r.json().catch(() => null);
      setScam({ which, state: r.status === 409 ? "offline" : "error", detail: typeof body?.detail === "string" ? body.detail : `HTTP ${r.status}` });
    } catch {
      setScam({ which, state: "error", detail: "the backend didn't answer" });
    }
  }

  if (!open) return null;
  const result = scam && (
    <p role="status" className={cn("text-[13px]", scam.state === "ok" ? "text-good" : scam.state === "sending" ? "text-muted-foreground" : "text-bad")}>
      {scam.state === "sending" ? "Sending…" : scam.state === "ok" ? "Sent. Watch her phone."
        : scam.state === "offline" ? "Her phone isn't connected." : `Couldn't send: ${scam.detail}.`}
    </p>
  );

  return (
    // bottom-left over the rail, so the chat dock's panel (right) and its send button stay clear; on phones it sits on top
    <aside aria-label="Demo flow"
      className="fixed bottom-4 left-4 z-50 flex max-h-[calc(100dvh-32px)] w-[min(380px,calc(100vw-32px))] flex-col rounded-2xl border bg-background shadow-float max-sm:top-4 max-sm:bottom-auto max-sm:max-h-[55dvh]">
      <header className="flex items-center gap-2 border-b px-4 py-2.5">
        <h2 className="flex-1 font-heading text-[20px] leading-none">Demo flow</h2>
        <span className="text-[12px] text-muted-foreground">D or Esc closes</span>
        <Button variant="ghost" size="icon" onClick={() => setOpen(false)} aria-label="Close demo flow"><X aria-hidden /></Button>
      </header>
      <ol className="flex-1 space-y-3.5 overflow-y-auto px-4 py-3 text-[14px]">
        <Step n={1} title="The problem" cue="Amma, 72: India is ageing and phones aren't built for her."><Slide n={2} /></Step>
        <Step n={2} title="What we built" cue="Maga on both sides: a voice son on her phone, Maga for Family for us."><Slide n={4} /></Step>
        <Step n={3} title="What it does" cue="What she can say, then hand over to her phone."><Slide n={5} /><Slide n={6}>Live demo</Slide></Step>
        <Step n={4} title="Live on her phone" cue="Judges say these to her phone.">
          <div className="w-full space-y-2.5">
            <Cue app="YouTube" hi="भजन लगा दो" en="put on a bhajan" then={<>then <Hi>बंद करो</Hi> <En>close it</En></>} />
            <Cue app="WhatsApp" hi="प्रिया को व्हाट्सऐप पर मैसेज भेजो कि मैं शाम को आऊँगी" en="WhatsApp Priya that I'll come in the evening"
              then={<>Maga drives WhatsApp and waits for her <Hi>हाँ</Hi> <En>yes</En></>} />
            <div className="rounded-xl bg-card p-2.5">
              <p className="text-[12px] font-medium uppercase tracking-wide text-muted-foreground">Uber, from here</p>
              <p className="mt-0.5">Watch her screen live, then <b className="font-medium">Cancel ride</b>.</p>
              <Button size="sm" className="mt-1.5 rounded-full" onClick={() => dispatchEvent(new Event(RIDE_EVENT))}><Car aria-hidden />Book a ride: Temple, Auto</Button>
            </div>
            <Cue app="Camera" hi="ये क्या है? क्या ये दवाई है?" en="what is this? is it a medicine?" then="Hold up the Red Bull can. It shoots after a 5 s countdown." />
            <div className="space-y-1.5 rounded-xl bg-card p-2.5">
              <p className="text-[12px] font-medium uppercase tracking-wide text-muted-foreground">Scam</p>
              <div className="flex flex-wrap gap-1.5">
                <Button size="sm" variant="destructive" className="rounded-full" disabled={scam?.state === "sending"} onClick={() => send("sms")}><MessageSquareWarning aria-hidden />Send scam SMS</Button>
                <Button size="sm" variant="destructive" className="rounded-full" disabled={scam?.state === "sending"} onClick={() => send("whatsapp")}><MessageSquareWarning aria-hidden />Send as WhatsApp</Button>
              </div>
              {result}
              <p className="text-[12px] text-muted-foreground">Maga speaks at most one scam warning per app every 2 minutes.</p>
            </div>
          </div>
        </Step>
        <Step n={5} title="The engine: memory + experts" cue="Facts written once, read in ~10 ms with no LLM; experts made from one line.">
          <Slide n={7} />
          <Link href="/memory" className={buttonVariants({ size: "sm", variant: "ghost", className: "rounded-full" })}>Memory</Link>
          <Link href="/experts" className={buttonVariants({ size: "sm", variant: "ghost", className: "rounded-full" })}>Experts</Link>
        </Step>
        <Step n={6} title="Tools + fin" cue="Any use case is one expert away; plugins snap in."><Slide n={12} /><Slide n={15}>Fin</Slide></Step>
      </ol>
    </aside>
  );
}

function Slide({ n, children = "Slides" }: { n: number; children?: ReactNode }) {
  return <Button size="sm" variant="outline" className="rounded-full" onClick={() => slide(n)}><Presentation aria-hidden />{children} #{n}</Button>;
}

function Step({ n, title, cue, children }: { n: number; title: string; cue: string; children: ReactNode }) {
  return (
    <li className="flex gap-3">
      <span className="mt-0.5 grid size-5 shrink-0 place-items-center rounded-full bg-secondary text-[12px] font-medium tabular-nums">{n}</span>
      <div className="min-w-0 flex-1">
        <p className="font-medium">{title}</p>
        <p className="text-[13px] text-muted-foreground">{cue}</p>
        <div className="mt-1.5 flex flex-wrap gap-1.5">{children}</div>
      </div>
    </li>
  );
}

const Hi = ({ children }: { children: ReactNode }) => <span style={{ fontFamily: "var(--font-mukta)" }} className="text-[15px] text-foreground">{children}</span>;
const En = ({ children }: { children: ReactNode }) => <span className="text-[12px] text-muted-foreground">({children})</span>;

function Cue({ app, hi, en, then }: { app: string; hi: string; en: string; then?: ReactNode }) {
  return (
    <div className="rounded-xl bg-card p-2.5">
      <p className="text-[12px] font-medium uppercase tracking-wide text-muted-foreground">{app}</p>
      <p className="mt-0.5 leading-snug"><Hi>“{hi}”</Hi> <En>{en}</En></p>
      {then && <p className="mt-0.5 text-[13px] text-muted-foreground">{then}</p>}
    </div>
  );
}
