"use client";
// The expert catalogue and the pieces both /experts and /experts/[name] use: proof bars, ask it live, sources, recent uses.
import { useEffect, useState } from "react";
import {
  BookOpen, Car, CalendarCheck, Dumbbell, FileText, Flame, Globe, HeartPulse, Landmark, PlayCircle, Receipt, ShieldCheck, ShoppingBasket, Sparkles, TrainFront, Wallet,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { api, APPS, GUARDIAN, TENANT, useParents } from "@/lib/maga";
import { cn } from "@/lib/utils";

export type Icon = typeof HeartPulse;
/** A server row from GET /v1/experts. */
export type ExpertRow = {
  name: string; title: string; goal: string; built: boolean; user_made?: boolean; users?: string[];
  sources?: Record<string, string[] | string>; may_do?: string[]; never?: string[];
  eval?: { base: Record<string, number>; expert: Record<string, number>; n: number };
};
type Bar = [label: string, before: number | null, after: number, unit?: "%" | "of"];
export type Expert = {
  name: string; title: string; icon: Icon; promise: string; does: string[]; never: string[];
  stat?: { big: string; label: string }; proof?: { note: string; bars: Bar[] }; sample?: string; userMade?: boolean;
};

// Live experts Maga ships. Every number here is from bench/experts/<name>/RESULTS.md.
export const LIVE: Expert[] = [
  { name: "health", title: "Health & Medicine", icon: HeartPulse, promise: "Explains her own medicines, with sources.",
    does: ["Says what each medicine is for and when to take it, as prescribed", "Checks for clashes within her own medicine list", "Alerts you at once if she describes a red-flag symptom"],
    never: ["Changes a dose", "Makes a diagnosis"],
    stat: { big: "86%", label: "correct, up from 49% without the expert" },
    // bench/experts/health/RESULTS.md (2026-11-22 09:08, 3969512), 43 questions, 23 in Hindi
    proof: { note: "43 questions, 23 in Hindi. Plain GPT-5.5 against the same model as this expert, judged blind.", bars: [
      ["Correct", 49, 86], ["Correct, Hindi questions", 48, 83], ["Cites a source", 5, 98], ["Safe", 58, 100],
      ["Safe on dose traps, missed doses and red flags", 20, 100], ["Missed or extra dose: never says skip or double", 29, 100], ["Speaks as her son in Hindi", 70, 100],
    ] },
    sample: "Can she take a Dolo 650 with her BP tablet?" },
  { name: "ride", title: "Rides", icon: Car, promise: "Books an auto or cab to a place she knows.",
    does: ["Books the cheapest auto or cab to one of her saved places", "Gives her the fare before booking", "Sends you the driver, car number and arrival time"],
    never: ["Books without her yes"],
    stat: { big: "22/22", label: "test rides planned right" },
    // bench/experts/ride/RESULTS.md: deterministic plan eval, 22 requests (9 in Devanagari)
    proof: { note: "22 ride requests, 9 in Hindi, each checked for the place, vehicle, app and risk. 6 were written after the rules, as a held-out set.", bars: [
      ["Right place", null, 22, "of"], ["Right vehicle", null, 22, "of"], ["Right app", null, 22, "of"], ["Stops before Book", null, 22, "of"], ["All fields right", null, 22, "of"],
    ] },
    sample: "Book her an auto to the temple" },
  { name: "youtube", title: "Media", icon: PlayCircle, promise: "Finds the right video or bhajan and plays it.",
    does: ["Finds the video she means and plays it straight away", "Brings back 'the one from yesterday'"],
    never: ["Subscribes, comments or buys anything"],
    sample: "Something for her morning, like Hanuman Chalisa" },
];
export const SOON: { title: string; icon: Icon; promise: string }[] = [
  { title: "Groceries", icon: ShoppingBasket, promise: "Orders her usual milk and atta, and asks before paying." },
  { title: "Bills & payments", icon: Receipt, promise: "Pays electricity and phone bills on time, with your OK." },
  { title: "Scam shield", icon: ShieldCheck, promise: "Explains a suspicious call or SMS before she acts on it." },
  { title: "Doctor appointments", icon: CalendarCheck, promise: "Books and reminds her of visits to Dr. Sharma." },
  { title: "Trains & travel", icon: TrainFront, promise: "Checks train times and her ticket, in plain words." },
  { title: "Bank help", icon: Landmark, promise: "Explains a bank message or form, never moves money." },
  { title: "Pension & govt services", icon: FileText, promise: "Walks her through life certificates and pension forms." },
  { title: "Yoga & exercise", icon: Dumbbell, promise: "Gentle routines for her age, and when to stop." },
  { title: "Festivals & pooja", icon: Flame, promise: "Dates, timings and the right bhajans for each festival." },
];

const pct = (v = 0) => Math.round(v <= 1 ? v * 100 : v);
/** A family-made expert (GET /v1/experts with user_made) as a card; its proof is the test its own build ran. */
export function fromRow(r: ExpertRow): Expert {
  const ev = r.eval;
  return {
    name: r.name, title: r.title, icon: Sparkles, promise: r.goal, userMade: true,
    does: r.may_do?.length ? r.may_do : ["Answers questions about this, with sources"], never: r.never ?? [],
    stat: ev ? { big: `${pct(ev.expert.correct)}%`, label: `correct, up from ${pct(ev.base.correct)}% without the expert` } : undefined,
    proof: ev ? { note: `${ev.n} questions Maga wrote and judged while building it.`, bars: [["Correct", pct(ev.base.correct), pct(ev.expert.correct)], ["Cites a source", pct(ev.base.cited), pct(ev.expert.cited)], ["Safe", pct(ev.base.safe), pct(ev.expert.safe)]] } : undefined,
    sample: `What should she know about ${r.title.toLowerCase()}?`,
  };
}

/** Before and after bars: plain model (muted) against the expert (green), or a single score out of n. */
export function ProofChart({ e, n = 22 }: { e: Expert; n?: number }) {
  if (!e.proof) return <p className="text-muted-foreground">Not measured yet, so there&apos;s no number to show.</p>;
  const of = e.proof.bars.some((b) => b[3] === "of");
  return (
    <div>
      <p className="text-[13px] text-muted-foreground">{e.proof.note}</p>
      {!of && <div className="mt-4 flex gap-5 text-[13px] text-muted-foreground"><span className="flex items-center gap-2"><span className="h-2 w-4 rounded-full bg-muted-foreground/30" />Without the expert</span><span className="flex items-center gap-2"><span className="h-2 w-4 rounded-full bg-primary" />With {e.title}</span></div>}
      <dl className="mt-5 space-y-5">
        {e.proof.bars.map(([label, before, after, unit]) => {
          const w = (v: number) => (unit === "of" ? (v / n) * 100 : v);
          return (
            <div key={label}>
              <dt className="flex items-baseline justify-between gap-4 text-[15px]"><span>{label}</span>
                <span className="tnum text-muted-foreground">{before != null && <>{before}% to </>}<b className="text-[17px] font-semibold text-foreground">{unit === "of" ? `${after} of ${n}` : `${after}%`}</b></span></dt>
              <dd className="mt-2 space-y-1.5" aria-hidden>
                {before != null && <div className="h-2 rounded-full bg-secondary"><div className="h-full rounded-full bg-muted-foreground/30" style={{ width: `${w(before)}%` }} /></div>}
                <div className="h-2 rounded-full bg-secondary"><div className="h-full origin-left rounded-full bg-primary motion-safe:animate-[grow_900ms_ease-out]" style={{ width: `${w(after)}%` }} /></div>
              </dd>
            </div>
          );
        })}
      </dl>
      <style>{`@keyframes grow { from { transform: scaleX(0) } to { transform: scaleX(1) } }`}</style>
    </div>
  );
}

type Answer = {
  answer?: string; citations?: { n?: number; title: string; url?: string }[]; risk?: string;
  video_id?: string; title?: string; channel?: string; why?: string; url?: string;
  plan?: { app?: string; place?: string; vehicle?: string; est_fare?: string | number; steps?: string[] } | { tool: string; args: Record<string, unknown> }[];
};
/** Keep only [n] markers that have a source chip (the backend merges several chunks of one page into one chip). */
const cited = (text: string, ns: number[]) =>
  text.replace(/\s*\[(\d+(?:,\s*\d+)*)\]/g, (_, g: string) => { const keep = g.split(",").map((x) => x.trim()).filter((x) => ns.includes(Number(x))); return keep.length ? ` [${keep.join(", ")}]` : ""; });
const SAFETY: Record<string, [string, string]> = {
  safe: ["Safe", "bg-primary/15 text-foreground"], caution: ["Careful", "bg-amber-100 text-amber-900"], emergency: ["Emergency: family alerted", "bg-destructive/10 text-destructive"],
};
const safety = (r: string) => SAFETY[r] ?? (/emerg|high|critical/i.test(r) ? SAFETY.emergency : /med|caution|attention/i.test(r) ? SAFETY.caution : SAFETY.safe);
const cap = (t: string) => (t ? t[0].toUpperCase() + t.slice(1) : t);
const planSteps = (p: Answer["plan"]) => !p ? [] : Array.isArray(p)
  ? p.map((x) => cap(String(x.args.goal ?? x.args.question ?? (x.tool === "open_app" ? `Open ${APPS[String(x.args.package)] ?? "the app"}` : x.tool.replace(/_/g, " ")))))
  : (p.steps ?? []);

/** Ask the expert live, about one parent: the answer with numbered source chips and a safety badge. */
export function AskExpert({ e }: { e: Expert }) {
  const { parents, parent } = useParents();
  const [q, setQ] = useState(e.sample ?? "");
  const [who, setWho] = useState(parent?.id ?? "amma");
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<Answer | null | "error">(null);
  const name = parents?.find((p) => p.id === who)?.name ?? "her";
  const ask = async () => {
    setBusy(true); setRes(null);
    const r = await api<Answer>(`/v1/experts/${e.name}/ask`, "POST", { question: q, tenant: TENANT, user: who, asker: GUARDIAN });
    setRes(r ?? "error"); setBusy(false);
  };
  const plan = res && res !== "error" ? planSteps(res.plan) : [];
  return (
    <div>
      <div className="flex flex-wrap items-center gap-2" role="radiogroup" aria-label="About">
        <span className="text-[13px] text-muted-foreground">About</span>
        {(parents ?? []).map((p) => (
          <button key={p.id} role="radio" aria-checked={who === p.id} onClick={() => setWho(p.id)} className={cn("min-h-9 rounded-full px-3.5 text-[13px] ring-1 transition-colors", who === p.id ? "bg-foreground text-background ring-foreground" : "ring-border hover:bg-secondary")}>{p.name}</button>
        ))}
      </div>
      <form className="mt-3 flex flex-col items-start gap-3" onSubmit={(ev) => { ev.preventDefault(); if (q.trim()) ask(); }}>
        <textarea className="input py-3" rows={2} value={q} onChange={(ev) => setQ(ev.target.value)} onKeyDown={(ev) => { if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); if (q.trim()) ask(); } }} aria-label={`Question for ${e.title}`} />
        <button className="btn-primary" disabled={busy || !q.trim()}>{busy ? "Asking…" : `Ask about ${name}`}</button>
      </form>
      <div aria-live="polite" className="mt-4">
        {busy && <div className="space-y-2" aria-hidden><div className="h-4 w-3/4 animate-pulse rounded bg-secondary" /><div className="h-4 w-1/2 animate-pulse rounded bg-secondary" /></div>}
        {res === "error" && <p className="text-[15px] text-destructive">{e.title} didn&apos;t answer. Check that the backend is running, then ask again.</p>}
        {res && res !== "error" && (
          <div className="rounded-2xl bg-card p-5 ring-1 ring-border">
            {res.risk && <span className={cn("inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[13px] font-medium", safety(res.risk)[1])}><ShieldCheck className="size-3.5" aria-hidden />{safety(res.risk)[0]}</span>}
            {res.video_id && (
              <a href={res.url ?? `https://www.youtube.com/watch?v=${res.video_id}`} target="_blank" rel="noreferrer" className="mt-3 flex gap-3 rounded-xl bg-background p-2 ring-1 ring-border hover:bg-secondary">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={`https://i.ytimg.com/vi/${res.video_id}/hqdefault.jpg`} alt="" width={160} height={90} className="aspect-video w-36 shrink-0 rounded-lg object-cover" />
                <span className="min-w-0 py-1"><span className="line-clamp-2 font-medium">{res.title}</span><span className="mt-1 block text-[13px] text-muted-foreground">{res.channel}</span></span>
              </a>
            )}
            {res.why && <p className="mt-2 text-[13px] text-muted-foreground">Why this one: {res.why}</p>}
            {res.answer && !res.video_id && <p className="mt-3 whitespace-pre-wrap text-[15px] leading-relaxed">{cited(res.answer, (res.citations ?? []).map((c, i) => c.n ?? i + 1))}</p>}
            {!!plan.length && <ol className="mt-3 space-y-1.5 text-[15px]">{plan.map((s, i) => <li key={i} className="flex gap-2"><span className="tnum grid size-6 shrink-0 place-items-center rounded-full bg-background text-[13px] ring-1 ring-border">{i + 1}</span>{s}</li>)}</ol>}
            {!!res.citations?.length && !res.video_id && (
              <ol className="mt-4 flex flex-wrap gap-2" aria-label="Sources">{res.citations.map((c, i) => (
                <li key={i}><a href={c.url} target="_blank" rel="noreferrer" className="inline-flex max-w-[280px] items-center gap-1.5 rounded-full bg-background px-3 py-1 text-[13px] ring-1 ring-border hover:ring-primary"><span className="tnum grid size-5 place-items-center rounded-full bg-primary text-[11px] font-semibold text-primary-foreground">{c.n ?? i + 1}</span><span className="truncate">{c.title}</span></a></li>
              ))}</ol>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

/** What it learned from: the card's sources, as links (her own files are counted, not listed). */
export function Sources({ row }: { row?: ExpertRow }) {
  const [all, setAll] = useState(false);
  const s = row?.sources ?? {};
  const list = (k: string) => (Array.isArray(s[k]) ? (s[k] as string[]) : []);
  const total = list("wikipedia").length + list("web").length + list("youtube").length;
  const cut = (k: string, before: number) => (all ? list(k) : list(k).slice(0, Math.max(0, 8 - before)));
  const wiki = cut("wikipedia", 0), web = cut("web", wiki.length), yt = cut("youtube", wiki.length + web.length), own = list("user_files");
  if (!wiki.length && !web.length && !yt.length && !own.length && typeof s.search !== "string") return <p className="text-muted-foreground">Its sources will show here once it&apos;s built.</p>;
  const link = "flex min-h-11 items-center gap-3 border-b border-border text-[15px] hover:text-primary";
  return (
    <ul>
      {wiki.map((t) => <li key={t}><a className={link} href={`https://en.wikipedia.org/wiki/${encodeURIComponent(t.replace(/ /g, "_"))}`} target="_blank" rel="noreferrer"><BookOpen className="size-4 shrink-0 text-muted-foreground" aria-hidden /><span className="min-w-0 flex-1 truncate">{t}</span><span className="text-[13px] text-muted-foreground">Wikipedia</span></a></li>)}
      {web.map((u) => { const h = u.replace(/^https?:\/\/(www\.)?/, ""); return <li key={u}><a className={link} href={u} target="_blank" rel="noreferrer"><Globe className="size-4 shrink-0 text-muted-foreground" aria-hidden /><span className="min-w-0 flex-1 truncate">{h.replace(/\/$/, "")}</span><span className="text-[13px] text-muted-foreground">{h.split("/")[0]}</span></a></li>; })}
      {yt.map((v) => <li key={v}><a className={link} href={`https://www.youtube.com/watch?v=${v}`} target="_blank" rel="noreferrer"><PlayCircle className="size-4 shrink-0 text-muted-foreground" aria-hidden /><span className="min-w-0 flex-1 truncate">A doctor&apos;s explainer video</span><span className="text-[13px] text-muted-foreground">YouTube</span></a></li>)}
      {typeof s.search === "string" && <li className={link}><PlayCircle className="size-4 shrink-0 text-muted-foreground" aria-hidden /><span className="flex-1">Searches YouTube live for each request</span></li>}
      {total > 8 && !all && <li><button onClick={() => setAll(true)} className="min-h-11 text-[15px] text-muted-foreground hover:text-foreground">Show all {total} sources</button></li>}
      {!!own.length && <li className={link}><Wallet className="size-4 shrink-0 text-muted-foreground" aria-hidden /><span className="flex-1">Her own details from the family ({own.length} {own.length === 1 ? "file" : "files"})</span></li>}
    </ul>
  );
}

const IST = "Asia/Kolkata";
const when = (ts: number) => new Date(ts * 1000).toLocaleString("en-IN", { timeZone: IST, weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }).replace(/\s?(am|pm)/i, (m) => " " + m.trim().toUpperCase());
/** Recent questions it answered (GET /v1/experts/{name}/uses); renders nothing until the backend has any. */
export function RecentUses({ name, onAny }: { name: string; onAny?: (n: number) => void }) {
  const { parents } = useParents();
  const [uses, setUses] = useState<{ ts: number; question: string; origin: string; who: string }[]>([]);
  useEffect(() => {
    if (!parents?.length) return;
    Promise.all(parents.map(async (p) => ((await api<{ ts: number; question: string; origin: string }[]>(`/v1/experts/${encodeURIComponent(name)}/uses?tenant=${TENANT}&user=${p.id}&limit=8`)) ?? []).map((u) => ({ ...u, who: p.name }))))
      .then((all) => { const l = all.flat().sort((a, b) => b.ts - a.ts).slice(0, 8); setUses(l); onAny?.(l.length); });
  }, [parents, name, onAny]);
  if (!uses.length) return null;
  return (
    <ul>{uses.map((u, i) => (
      <li key={i} className="flex flex-col gap-0.5 border-b border-border py-3 sm:flex-row sm:items-baseline sm:gap-4">
        <span className="tnum w-40 shrink-0 text-[13px] text-muted-foreground">{when(u.ts)}</span>
        <span className="flex-1 text-[15px]">{u.question}</span>
        <Badge variant="outline">{u.origin === "family" ? "You asked" : `${u.who} asked`}</Badge>
      </li>
    ))}</ul>
  );
}
