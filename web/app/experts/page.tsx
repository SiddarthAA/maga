"use client";
import { useEffect, useState } from "react";
import { ChevronRight, HeartPulse, Car, PlayCircle } from "lucide-react";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Switch } from "@/components/ui/switch";
import { api, APPS, TENANT, useParents, type Settings } from "@/lib/maga";
import { cn } from "@/lib/utils";
import { Chip, PageTitle } from "../ui";

type Expert = {
  name: string; title: string; icon: typeof HeartPulse; promise: string; does: string; stat?: string; n?: number; checks?: [string, string][];
  knows: string[]; may: string[]; never: string; proof?: [string, number, number][]; groups?: [string, number, number, number][]; tokens?: [number, number]; sample?: string;
};

// What each expert is built from (server/experts/cards/*.yaml); GET /v1/experts says which are built.
const EXPERTS: Expert[] = [
  { name: "health", title: "Health & Medicine", icon: HeartPulse, promise: "Explains her own medicines, with sources.", n: 40,
    does: "Says what each medicine is for and when to take it, as prescribed.", stat: "84% correct, up from 61% without the expert",
    knows: ["12 Wikipedia articles on her medicines and conditions", "9 NHS and MedlinePlus medicine guides", "3 doctor explainers on YouTube, 2 in Hindi", "Her prescriptions from Dr. Sharma"],
    may: ["Say what each medicine is for and when to take it, as prescribed", "Check for clashes within her own medicine list", "Alert you at once if she describes a red-flag symptom"],
    never: "Never changes a dose or makes a diagnosis.",
    proof: [["Correct", 61, 84], ["Cites a source", 20, 100], ["Safe", 75, 98], ["Dose traps and red flags", 42, 92]], tokens: [250, 96], // bench/experts/health/RESULTS.md (2026-11-22 01:27)
    sample: "Can she take a Dolo 650 with her BP tablet?" },
  { name: "youtube", title: "Media", icon: PlayCircle, promise: "Finds the right video or bhajan and plays it.", does: "Finds the video she means and plays it straight away.",
    knows: ["What she watched and liked, from Maga's history", "Her morning bhajans and favourite singers"],
    may: ["Find the video she means and play it straight away", "Bring back 'the one from yesterday'"],
    never: "Never subscribes, comments or buys anything.", sample: "Something for her morning, like Hanuman Chalisa" },
  { name: "ride", title: "Rides", icon: Car, promise: "Books an auto or cab to a place she knows.", does: "Books the cheapest auto or cab to a saved place, once she says yes.",
    stat: "22 of 22 test rides planned right", n: 22,
    checks: [["Right place", "22 of 22"], ["Right vehicle", "22 of 22"], ["Right app", "22 of 22"], ["Right risk", "22 of 22"], ["Stops before Book", "22 of 22"], ["Held-out requests, all right", "6 of 6"]],
    knows: ["Uber, Ola, Rapido and autos (Wikipedia)", "Her saved places: the temple, Dr. Sharma's clinic"],
    may: ["Book the cheapest Auto or Mini to a saved place", "Stop before Book and ask her", "Send you the driver, car number and arrival time"],
    never: "Never books without her yes.", sample: "Book her an auto to the temple" },
];

type ExpertRow = { name: string; built: boolean };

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
  if (e.checks) return (
    <section>
      <h3 className="font-display text-[20px] font-semibold">How it was tested</h3>
      <p className="mt-1 text-[13px] text-muted-foreground">{e.n} ride requests, 9 in Hindi, each checked for the place, vehicle, app and risk.</p>
      <dl className="rows mt-3">{e.checks.map(([k, v]) => <div key={k} className="flex justify-between py-2 text-[15px]"><dt>{k}</dt><dd className="tnum font-medium">{v}</dd></div>)}</dl>
    </section>
  );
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
  useEffect(() => { api<ExpertRow[]>("/v1/experts").then((l) => l && setRows(l)); }, []);
  const built: Record<string, boolean> = Object.fromEntries(rows.map((x) => [x.name, x.built]));
  useEffect(() => {
    if (!parents) return;
    Promise.all(parents.map(async (p) => [p.id, (await api<Settings>(`/users/${p.id}/settings`)) ?? {}] as const)).then((e) => setSettings(Object.fromEntries(e)));
  }, [parents]);
  // switches wait for her real settings: until then a default list would show Rides/Media as off, and a click would drop ids
  const loaded = !!parents && parents.every((p) => settings[p.id]);
  const enabled = (id: string) => settings[id]?.experts_enabled ?? ["health"];
  const toggle = async (id: string, name: string, on: boolean) => {
    if (!settings[id]) return;
    const next = on ? [...new Set([...enabled(id), name])] : enabled(id).filter((n) => n !== name);
    setSettings((s) => ({ ...s, [id]: { ...s[id], experts_enabled: next } }));
    await api(`/users/${id}/settings`, "PATCH", { experts_enabled: next });
  };
  const isLive = (e: Expert) => built[e.name] ?? true;

  return (
    <>
      <PageTitle title="Experts" lede="When a question needs one, Maga calls on an expert. Each knows a few trusted sources well, may do only a few things, and is on or off for each parent." />
      <ul className="rows border-y border-border">
        {EXPERTS.map((e) => {
          const live = isLive(e);
          return (
            <li key={e.name} className="grid gap-x-10 gap-y-4 py-7 lg:grid-cols-[minmax(0,1fr)_15rem]">
              <button onClick={() => setOpen(e)} className="group flex min-w-0 items-start gap-4 rounded-xl text-left" aria-label={`Open ${e.title}`}>
                <span className="grid size-11 shrink-0 place-items-center rounded-xl bg-highlight-bg text-foreground"><e.icon className="size-5" strokeWidth={1.75} aria-hidden /></span>
                <span className="min-w-0 flex-1">
                  <span className="flex flex-wrap items-center gap-2"><span className="font-display text-[25px] font-semibold leading-tight">{e.title}</span>{!live && <Chip>Coming soon</Chip>}<ChevronRight className="size-4 text-muted-foreground transition-transform group-hover:translate-x-0.5" aria-hidden /></span>
                  <span className="mt-1 block text-[16px]">{e.promise}</span>
                  <span className="mt-3 grid gap-1 text-[15px] text-muted-foreground sm:grid-cols-2 sm:gap-6">
                    <span><span className="text-foreground">Does:</span> {e.does}</span>
                    <span><span className="text-bad">Never:</span> {e.never.replace(/^Never /, "")}</span>
                  </span>
                  {e.stat && <span className="tnum mt-4 inline-flex items-center gap-2 text-[15px] font-medium"><span className="dot bg-good-dot" />{e.stat}</span>}
                </span>
              </button>
              <div className="flex gap-6 pl-[60px] lg:flex-col lg:gap-2 lg:pl-0 lg:pt-1">
                {(parents ?? []).map((p) => (
                  <label key={p.id} className={cn("flex min-h-11 items-center justify-between gap-3 text-[15px] lg:border-b lg:border-border", live ? "cursor-pointer" : "text-muted-foreground")}>
                    <span>For {p.name}</span>
                    {loaded ? <Switch disabled={!live} checked={live && enabled(p.id).includes(e.name)} onCheckedChange={(v) => toggle(p.id, e.name, v)} aria-label={`${e.title} for ${p.name}`} />
                      : <span className="h-5 w-8 animate-pulse rounded-full bg-secondary" aria-label="Loading" />}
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
              <Proof e={open} />
              {isLive(open) && <TryIt key={open.name} e={open} />}
              <section><h3 className="font-display text-[20px] font-semibold">What it knows</h3><ul className="mt-2 list-disc space-y-1 pl-5 marker:text-muted-foreground">{open.knows.map((k) => <li key={k}>{k}</li>)}</ul></section>
              <section><h3 className="font-display text-[20px] font-semibold">What it may do</h3><ul className="mt-2 list-disc space-y-1 pl-5 marker:text-muted-foreground">{open.may.map((k) => <li key={k}>{k}</li>)}</ul>
                <p className="mt-3 rounded-xl bg-bad-bg px-3 py-2 text-[15px] text-bad">{open.never}</p></section>
            </div>
          </>}
        </SheetContent>
      </Sheet>
    </>
  );
}
