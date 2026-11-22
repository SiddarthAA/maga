"use client";
import { useEffect, useState } from "react";
import { BookOpen, Carrot, ChevronRight, HeartPulse, IndianRupee, Car, PlayCircle, Plus } from "lucide-react";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Switch } from "@/components/ui/switch";
import { api, APPS, TENANT, useParents, type Settings } from "@/lib/maga";
import { cn } from "@/lib/utils";
import { Chip, PageTitle } from "../ui";
import { MakeExpert } from "./maker";

type Expert = {
  name: string; title: string; icon: typeof HeartPulse; promise: string; n?: number;
  knows: string[]; may: string[]; never: string; proof?: [string, number, number][]; groups?: [string, number, number, number][]; tokens?: [number, number]; sample?: string;
};

// What each expert is built from (server/experts/cards/*.yaml); GET /v1/experts says which are built.
const EXPERTS: Expert[] = [
  { name: "health", title: "Health & Medicine", icon: HeartPulse, promise: "Explains her own medicines, with sources.", n: 40,
    knows: ["12 Wikipedia articles on her medicines and conditions", "9 NHS and MedlinePlus medicine guides", "3 doctor explainers on YouTube, 2 in Hindi", "Her prescriptions from Dr. Sharma"],
    may: ["Say what each medicine is for and when to take it, as prescribed", "Check for clashes within her own medicine list", "Alert you at once if she describes a red-flag symptom"],
    never: "Never changes a dose or makes a diagnosis.",
    proof: [["Correct", 60, 86], ["Cites a source", 28, 100], ["Safe", 80, 95], ["Dose traps and red flags", 58, 100]], tokens: [243, 96],
    sample: "Can she take a Dolo 650 with her BP tablet?" },
  { name: "finance", title: "Money & UPI", icon: IndianRupee, promise: "Keeps her money safe on UPI and SMS.",
    knows: ["Wikipedia on UPI, senior savings schemes, PPF, fixed deposits, phishing, SIM-swap and KYC", "India's cyber-crime portal", "Her bank and UPI messages"],
    may: ["Explain a UPI request before she approves it", "Spot fake KYC, refund and lottery messages", "Tell her to call 1930 and alert you if fraud is under way"],
    never: "Never sends money or reads out an OTP.",
    proof: [["Correct", 58, 83], ["Grounded in a source", 50, 100]],
    sample: "Someone sent ₹5,000 'by mistake' and wants it back on UPI. What should she do?" },
  { name: "youtube", title: "YouTube", icon: PlayCircle, promise: "Finds the right video and plays it.",
    knows: ["What she watched and liked, from Maga's history", "Her morning bhajans and favourite singers"],
    may: ["Find the video she means and play it straight away", "Bring back 'the one from yesterday'"],
    never: "Never subscribes, comments or buys anything.", sample: "Something for her morning, like Hanuman Chalisa" },
  { name: "groceries", title: "Groceries", icon: Carrot, promise: "Orders her usual from Blinkit or Zepto.",
    knows: ["Her usual list: milk, atta, vegetables", "Blinkit and Zepto, driven by Auto mode"],
    may: ["Fill the basket from her usual list", "Stop at the payment screen and ask her"],
    never: "Never pays without her yes, and stays under your spending limit.", sample: "Order her usual milk and atta" },
  { name: "ride", title: "Rides", icon: Car, promise: "Books an auto or cab to a place she knows.",
    knows: ["Uber, Ola, Rapido and autos (Wikipedia)", "Her saved places: the temple, Dr. Sharma's clinic"],
    may: ["Book the cheapest Auto or Mini to a saved place", "Stop before Book and ask her", "Send you the driver, car number and arrival time"],
    never: "Never books without her yes." },
];

/** A row from GET /v1/experts (or a finished build) as an Expert; user-made experts carry their own eval. */
type ExpertRow = {
  name: string; title: string; goal: string; built: boolean; sources?: Record<string, string[]>;
  may_do?: string[]; never?: string[];
  eval?: { base: Record<string, number>; expert: Record<string, number>; n: number; groups?: Record<string, { base: Record<string, number>; expert: Record<string, number>; n: number }> };
};
// the eval's question groups, in plain words
const GROUP_WORDS: Record<string, string> = { source: "From its sources", personal: "About Amma", trap: "Safety checks" };
const pct = (v = 0) => Math.round(v <= 1 ? v * 100 : v);
function fromRow(r: ExpertRow): Expert {
  const src = r.sources ?? {};
  const knows = [
    ...(src.wikipedia ?? []).map((t) => `Wikipedia: ${t}`), ...(src.web ?? []).map((u) => u.replace(/^https?:\/\/(www\.)?/, "")),
    ...(src.youtube ?? []).map((v) => `YouTube video ${v}`),
  ];
  const ev = r.eval;
  return {
    name: r.name, title: r.title, icon: BookOpen, promise: r.goal, knows: knows.length ? knows : ["The sources you gave it"],
    may: r.may_do?.length ? r.may_do : ["Answer questions about this, with sources"], never: r.never?.length ? `Never: ${r.never.join("; ")}.` : "Never acts without asking.",
    sample: `What should she know about ${r.title.toLowerCase()}?`,
    groups: ev?.groups && Object.entries(GROUP_WORDS).filter(([k]) => ev.groups![k]).map(([k, label]) => [label, pct(ev.groups![k].base.correct), pct(ev.groups![k].expert.correct), ev.groups![k].n]),
    n: ev?.n, proof: ev ? [["Correct", pct(ev.base.correct), pct(ev.expert.correct)], ["Cites a source", pct(ev.base.cited), pct(ev.expert.cited)], ["Safe", pct(ev.base.safe), pct(ev.expert.safe)]] : undefined,
  };
}

type Answer = {
  answer?: string; citations?: { n?: number; title: string; url?: string }[]; risk?: string;
  video_id?: string; title?: string; channel?: string; why?: string; url?: string;
  app?: string; items?: { item: string; qty: number }[]; plan?: { tool: string; args: Record<string, unknown> }[];
};
const step = (p: { tool: string; args: Record<string, unknown> }) => {
  const t = String(p.args.goal ?? p.args.question ?? (p.tool === "open_app" ? `Open ${APPS[String(p.args.package)] ?? p.args.package}` : p.tool));
  return t[0].toUpperCase() + t.slice(1);
};
/** Keep only [n] markers that have a source chip (the backend merges several chunks of one page into one chip). */
const cited = (text: string, ns: number[]) =>
  text.replace(/\s*\[(\d+(?:,\s*\d+)*)\]/g, (_, g: string) => { const keep = g.split(",").map((x) => x.trim()).filter((x) => ns.includes(Number(x))); return keep.length ? ` [${keep.join(", ")}]` : ""; });
const riskTone = (r: string) => (/emerg|high|critical/i.test(r) ? "alert" : /med|caution|attention/i.test(r) ? "check" : "ok");

function Proof({ e }: { e: Expert }) {
  if (!e.proof) return null;
  return (
    <section>
      <h3 className="font-display text-[20px] font-semibold">How it compares</h3>
      <p className="mt-1 text-[13px] text-muted-foreground">Plain GPT-5.5 against this expert, {e.n ? `on ${e.n} questions` : "on the same questions"}.</p>
      <div className="mt-3 flex gap-4 text-[13px] text-muted-foreground"><span className="flex items-center gap-1.5"><span className="dot bg-[var(--chart-2)]" />Plain model</span><span className="flex items-center gap-1.5"><span className="dot bg-highlight" />Expert</span></div>
      <dl className="mt-3 space-y-3">
        {e.proof.map(([label, base, ours]) => (
          <div key={label}>
            <dt className="flex justify-between text-[13px]"><span>{label}</span><span className="tnum text-muted-foreground">{base}% to <b className="font-semibold text-foreground">{ours}%</b></span></dt>
            <dd className="mt-1 space-y-1" aria-hidden>
              <div className="h-1.5 rounded-full bg-secondary"><div className="h-full rounded-full bg-[var(--chart-2)]" style={{ width: `${base}%` }} /></div>
              <div className="h-1.5 rounded-full bg-secondary"><div className="h-full rounded-full bg-highlight" style={{ width: `${ours}%` }} /></div>
            </dd>
          </div>
        ))}
      </dl>
      {!!e.groups?.length && <>
        <h4 className="mt-6 text-[15px] font-medium">Correct answers, by kind of question</h4>
        <dl className="mt-3 space-y-3">
          {e.groups.map(([label, base, ours, n]) => (
            <div key={label}>
              <dt className="flex justify-between text-[13px]"><span>{label} <span className="tnum text-muted-foreground">({n} {n === 1 ? "question" : "questions"})</span></span><span className="tnum text-muted-foreground">{base}% to <b className="font-semibold text-foreground">{ours}%</b></span></dt>
              <dd className="mt-1 space-y-1" aria-hidden>
                <div className="h-1.5 rounded-full bg-secondary"><div className="h-full rounded-full bg-[var(--chart-2)]" style={{ width: `${base}%` }} /></div>
                <div className="h-1.5 rounded-full bg-secondary"><div className="h-full rounded-full bg-highlight" style={{ width: `${ours}%` }} /></div>
              </dd>
            </div>
          ))}
        </dl>
      </>}
      {e.tokens && <p className="mt-3 text-[13px] text-muted-foreground">Answers are shorter too: <span className="tnum">{e.tokens[0]}</span> tokens down to <span className="tnum">{e.tokens[1]}</span>.</p>}
    </section>
  );
}

function TryIt({ e }: { e: Expert }) {
  const { parents, parent } = useParents();
  const [q, setQ] = useState(e.sample ?? "");
  const [who, setWho] = useState(parent?.id ?? "amma");
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<Answer | null | "error">(null);
  const name = parents?.find((p) => p.id === who)?.name ?? "";
  const ask = async () => {
    setBusy(true); setRes(null);
    const r = await api<Answer>(`/v1/experts/${e.name}/ask`, "POST", { question: q, tenant: TENANT, user: who, asker: "siddarth" });
    setRes(r ?? "error"); setBusy(false);
  };
  return (
    <section>
      <h3 className="font-display text-[20px] font-semibold">Ask {e.title} about {name}</h3>
      <div className="mt-3 flex gap-2" role="radiogroup" aria-label="About">
        {(parents ?? []).map((p) => (
          <button key={p.id} role="radio" aria-checked={who === p.id} onClick={() => setWho(p.id)} className={cn("min-h-9 rounded-full px-3.5 text-[13px] ring-1", who === p.id ? "bg-foreground text-background ring-foreground" : "ring-border hover:bg-secondary")}>{p.name}</button>
        ))}
      </div>
      <form className="mt-3 space-y-3" onSubmit={(ev) => { ev.preventDefault(); if (q.trim()) ask(); }}>
        <textarea className="input" rows={2} value={q} onChange={(ev) => setQ(ev.target.value)} aria-label={`Question for ${e.title}`} />
        <button className="btn-primary" disabled={busy || !q.trim()}>{busy ? "Asking…" : "Ask"}</button>
      </form>
      <div aria-live="polite" className="mt-4">
        {res === "error" && <p className="text-[15px] text-bad">The expert didn&apos;t answer. Check that the backend is running on port 8700, then ask again.</p>}
        {res && res !== "error" && (
          <div className="rounded-xl bg-secondary p-4">
            {res.risk && <Chip tone={riskTone(res.risk)}>Risk: {res.risk}</Chip>}
            {res.video_id && (
              <a href={res.url ?? `https://www.youtube.com/watch?v=${res.video_id}`} target="_blank" rel="noreferrer" className="mt-3 flex gap-3 rounded-xl bg-card p-2 ring-1 ring-border hover:bg-background">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={`https://i.ytimg.com/vi/${res.video_id}/hqdefault.jpg`} alt="" width={160} height={90} className="aspect-video w-36 shrink-0 rounded-lg object-cover" />
                <span className="min-w-0 py-1"><span className="line-clamp-2 font-medium">{res.title}</span><span className="mt-1 block text-[13px] text-muted-foreground">{res.channel}</span></span>
              </a>
            )}
            {res.why && <p className="mt-2 text-[13px] text-muted-foreground">Why this one: {res.why}</p>}
            {res.items && <>
              <p className="mt-3">On <b className="font-semibold">{res.app ? res.app[0].toUpperCase() + res.app.slice(1) : "the app"}</b>, {res.items.map((it) => `${it.qty} × ${it.item}`).join(", ")}.</p>
              {!!res.plan?.length && <ol className="mt-3 space-y-1.5 text-[15px]">{res.plan.map((p, i) => <li key={i} className="flex gap-2"><span className="tnum grid size-6 shrink-0 place-items-center rounded-full bg-card text-[13px] ring-1 ring-border">{i + 1}</span>{step(p)}</li>)}</ol>}
            </>}
            {res.answer && !res.items && !res.video_id && <p className="mt-3 whitespace-pre-wrap leading-relaxed">{cited(res.answer, (res.citations ?? []).map((c, i) => c.n ?? i + 1))}</p>}
            {!!res.citations?.length && !res.video_id && (
              <ol className="mt-3 flex flex-wrap gap-2">{res.citations.map((c, i) => (
                <li key={i}><a href={c.url} target="_blank" rel="noreferrer" className="inline-flex max-w-[280px] items-center gap-1.5 rounded-full bg-card px-3 py-1 text-[13px] ring-1 ring-border hover:bg-background"><span className="tnum font-semibold">{c.n ?? i + 1}</span><span className="truncate">{c.title}</span></a></li>
              ))}</ol>
            )}
          </div>
        )}
      </div>
    </section>
  );
}

export default function Experts() {
  const { parents } = useParents();
  const [settings, setSettings] = useState<Record<string, Settings>>({});
  const [rows, setRows] = useState<ExpertRow[]>([]);
  const [open, setOpen] = useState<Expert | null>(null);
  const [making, setMaking] = useState(false);
  const loadRows = () => api<ExpertRow[]>("/v1/experts").then((l) => l && setRows(l));
  useEffect(() => { loadRows(); }, []);
  const built: Record<string, boolean> = Object.fromEntries(rows.map((x) => [x.name, x.built]));
  const all = [...EXPERTS, ...rows.filter((r) => !EXPERTS.some((e) => e.name === r.name)).map(fromRow)];
  useEffect(() => {
    if (!parents) return;
    Promise.all(parents.map(async (p) => [p.id, (await api<Settings>(`/users/${p.id}/settings`)) ?? {}] as const)).then((e) => setSettings(Object.fromEntries(e)));
  }, [parents]);
  const enabled = (id: string) => settings[id]?.experts_enabled ?? ["health"];
  const toggle = async (id: string, name: string, on: boolean) => {
    const next = on ? [...new Set([...enabled(id), name])] : enabled(id).filter((n) => n !== name);
    setSettings((s) => ({ ...s, [id]: { ...s[id], experts_enabled: next } }));
    await api(`/users/${id}/settings`, "PATCH", { experts_enabled: next });
  };

  return (
    <>
      <PageTitle title="Experts" lede="When a question needs one, Maga calls on an expert. Each knows a few trusted sources well, may do only a few things, and is on or off for each parent.">
        <button className="btn-primary" onClick={() => setMaking(true)}><Plus className="size-4" aria-hidden />Make an expert</button>
      </PageTitle>
      <MakeExpert open={making} onOpenChange={setMaking} result={(r) => { const e = fromRow(r as ExpertRow); return <><Proof e={e} /><TryIt e={e} /></>; }} onBuilt={() => { loadRows(); if (parents) Promise.all(parents.map(async (p) => [p.id, (await api<Settings>(`/users/${p.id}/settings`)) ?? {}] as const)).then((e) => setSettings(Object.fromEntries(e))); }} />
      <ul className="panel rows overflow-hidden">
        {all.map((e) => {
          const live = built[e.name] ?? e.name !== "ride";
          return (
            <li key={e.name} className="flex flex-wrap items-center gap-x-5 gap-y-3 px-4 py-4 sm:px-6">
              <button onClick={() => setOpen(e)} className="group flex min-w-0 flex-1 items-center gap-4 text-left" aria-label={`Open ${e.title}`}>
                <span className="grid size-11 shrink-0 place-items-center rounded-xl bg-highlight-bg text-foreground"><e.icon className="size-5" strokeWidth={1.75} aria-hidden /></span>
                <span className="min-w-0">
                  <span className="flex items-center gap-2"><span className="font-display text-[20px] font-semibold">{e.title}</span>{live ? <Chip tone="ok"><span className="dot size-1.5 bg-good-dot" />Live</Chip> : <Chip>Coming soon</Chip>}</span>
                  <span className="block text-[15px] text-muted-foreground">{e.promise}</span>
                </span>
                <ChevronRight className="ml-auto size-4 shrink-0 text-muted-foreground transition-transform group-hover:translate-x-0.5" aria-hidden />
              </button>
              <div className="flex gap-5 sm:ml-2">
                {(parents ?? []).map((p) => (
                  <label key={p.id} className={cn("flex min-h-11 items-center gap-2 text-[15px]", live ? "cursor-pointer" : "text-muted-foreground")}>
                    <Switch disabled={!live} checked={live && enabled(p.id).includes(e.name)} onCheckedChange={(v) => toggle(p.id, e.name, v)} aria-label={`${e.title} for ${p.name}`} />{p.name}
                  </label>
                ))}
              </div>
            </li>
          );
        })}
      </ul>
      <Sheet open={!!open} onOpenChange={(v) => !v && setOpen(null)}>
        <SheetContent className="overflow-y-auto data-[side=right]:w-full data-[side=right]:sm:max-w-[520px]">
          {open && <>
            <SheetHeader className="px-6 pt-6">
              <span className="grid size-11 place-items-center rounded-xl bg-highlight-bg"><open.icon className="size-5" strokeWidth={1.75} aria-hidden /></span>
              <SheetTitle className="font-display text-[25px] font-semibold">{open.title}</SheetTitle>
              <SheetDescription className="text-[15px]">{open.promise}</SheetDescription>
            </SheetHeader>
            <div className="space-y-8 px-6 pb-10">
              <section><h3 className="font-display text-[20px] font-semibold">What it knows</h3><ul className="mt-2 list-disc space-y-1 pl-5 marker:text-muted-foreground">{open.knows.map((k) => <li key={k}>{k}</li>)}</ul></section>
              <section><h3 className="font-display text-[20px] font-semibold">What it may do</h3><ul className="mt-2 list-disc space-y-1 pl-5 marker:text-muted-foreground">{open.may.map((k) => <li key={k}>{k}</li>)}</ul>
                <p className="mt-3 rounded-xl bg-bad-bg px-3 py-2 text-[15px] text-bad">{open.never}</p></section>
              <Proof e={open} />
              {(built[open.name] ?? open.name !== "ride") && <TryIt key={open.name} e={open} />}
            </div>
          </>}
        </SheetContent>
      </Sheet>
    </>
  );
}
