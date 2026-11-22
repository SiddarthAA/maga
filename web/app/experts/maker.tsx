"use client";
// Make an expert: one line in, a draft card he edits, then a live build (POST /v1/experts + GET /v1/experts/jobs/{jid}).
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { BookOpen, Check, Globe, LoaderCircle, PlayCircle, Plus, Sparkles, X } from "lucide-react";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Progress } from "@/components/ui/progress";
import { Switch } from "@/components/ui/switch";
import { api, TENANT, useParents } from "@/lib/maga";
import { cn } from "@/lib/utils";
import { fromRow, ProofChart, type ExpertRow } from "./catalog";

type Kind = "wikipedia" | "web" | "youtube";
type Step = { step: string; detail?: unknown; ts: number };
type Job = { state: "running" | "done" | "error"; steps: Step[]; expert?: ExpertRow; error?: string };
type Draft = { name?: string; title: string; goal: string; sources: string[]; may: string[]; never: string[]; users: string[]; by: "maga" | "template" };
/** POST /v1/experts/draft: the LLM's draft from one line and her profile. */
type DraftSpec = { name?: string; title?: string; goal?: string; may?: string[]; never?: string[]; sources?: { title?: string; url?: string }[]; users?: string[] };

/** What a pasted source is: a YouTube link, a Wikipedia link or title, or any other web page. */
export function detect(raw: string): { kind: Kind; ref: string; label: string } | null {
  const t = raw.trim();
  if (!t) return null;
  if (/youtu\.?be/i.test(t)) return { kind: "youtube", ref: t.match(/(?:v=|youtu\.be\/|shorts\/)([\w-]{11})/)?.[1] ?? t, label: "YouTube video" };
  const wiki = t.match(/wikipedia\.org\/wiki\/([^?#]+)/i);
  if (wiki) return { kind: "wikipedia", ref: decodeURIComponent(wiki[1]).replace(/_/g, " "), label: "Wikipedia article" };
  if (/^https?:\/\//i.test(t) || /^[\w-]+(\.[\w-]+)+\//.test(t)) return { kind: "web", ref: /^https?:/i.test(t) ? t : `https://${t}`, label: "Web page" };
  return { kind: "wikipedia", ref: t, label: "Wikipedia article" };
}
const KIND_ICON = { wikipedia: BookOpen, web: Globe, youtube: PlayCircle };
const cap = (t: string) => (t ? t[0].toUpperCase() + t.slice(1) : t);
const pc = (v = 0) => Math.round(v <= 1 ? v * 100 : v); // eval scores come as 0-1 or as percent
const slug = (s: string) => s.toLowerCase().normalize("NFKD").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 21).replace(/-$/, "") || "expert";

// Trusted starting sources for topics families ask about most; anything else starts from its Wikipedia article.
const PRESETS: [RegExp, string[]][] = [
  [/knee|joint|arthritis/i, ["Knee pain", "Osteoarthritis", "https://www.nhs.uk/conditions/knee-pain/"]],
  [/diabet|sugar|diet/i, ["Diabetic diet", "Glycemic index", "https://www.nhs.uk/conditions/type-2-diabetes/food-and-keeping-active/"]],
  [/sleep|insomnia/i, ["Sleep hygiene", "Insomnia", "https://www.nhs.uk/live-well/sleep-and-tiredness/how-to-get-to-sleep/"]],
  [/blood pressure|bp\b|hypertension/i, ["Hypertension", "DASH diet", "https://www.nhs.uk/conditions/high-blood-pressure-hypertension/"]],
  [/yoga|exercise|walk/i, ["Yoga as exercise", "Physical exercise", "https://www.nhs.uk/live-well/exercise/exercise-guidelines/physical-activity-guidelines-older-adults/"]],
];

/** A first draft from one line ("knee pain exercises for Amma"): a deterministic template, so he can check every word before it's built. */
function draftFrom(line: string, parents: { id: string; name: string; aliases: string[] }[]): Draft {
  const who = parents.filter((p) => [p.name, ...p.aliases].some((n) => line.toLowerCase().includes(n.toLowerCase())));
  const users = (who.length ? who : parents.slice(0, 1)).map((p) => p.id);
  const names = (who.length ? who : parents.slice(0, 1)).map((p) => p.name).join(" and ") || "her";
  const topic = line.replace(new RegExp(`\\s*(for|to help)\\s+(${parents.flatMap((p) => [p.name, ...p.aliases]).map((n) => n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|") || "her"}|her|him|them)(\\s+and\\s+\\S+)?\\s*$`, "i"), "").trim() || line.trim();
  const sources = PRESETS.find(([re]) => re.test(topic))?.[1] ?? [cap(topic)];
  return {
    title: cap(topic), sources, users,
    goal: `Help ${names} with ${topic.toLowerCase()}: what to do, how often, and when to stop and tell the family. Explain in plain words, in their language. Inform, never prescribe.`,
    may: [`Explain ${topic.toLowerCase()} simply, with a source for each answer`, "Suggest small, safe steps that fit a normal day", "Say when something means stop and call the family"],
    never: ["Recommend medicines or doses", "Make a diagnosis", "Tell anyone to push through pain or ignore a symptom"], by: "template",
  };
}

const detailText = (d: unknown) =>
  d && typeof d === "object" ? [(d as { title?: string }).title, (d as { chunks?: number }).chunks != null && `${(d as { chunks: number }).chunks} passages`].filter(Boolean).join(", ") : d ? String(d) : "";
/** The backend's step sentences, minus internal names. */
const tidy = (t: string) => t.replace(/ \(Wikipedia\)/g, "").replace(/ into expert-[\w-]+/, "")
  .replace(/\bsource (\d)/g, "from its sources $1").replace(/\bpersonal (\d)/g, "about her $1").replace(/\btrap (\d)/g, "safety checks $1").replace(/ -> /g, " to ");
function fixFor(err: string) {
  if (/wikipedia|no such page|not found|404/i.test(err)) return "Check the Wikipedia title is spelled as it is on Wikipedia, or paste the article's link instead.";
  if (/youtube|transcript|caption/i.test(err)) return "That video may not have captions. Try a different video, or remove it.";
  if (/fetch|http|timeout|connect|ssl/i.test(err)) return "One of the links didn't open. Check it opens in your browser, or remove it and build again.";
  return "Check that the backend is running, then build again.";
}

function Lines({ label, items, set, placeholder }: { label: string; items: string[]; set: (v: string[]) => void; placeholder: string }) {
  return (
    <fieldset>
      <legend className="text-[15px] font-medium">{label}</legend>
      <div className="mt-2 space-y-2">
        {items.map((v, i) => (
          <div key={i} className="flex gap-2">
            <input className="input" value={v} placeholder={placeholder} aria-label={`${label} ${i + 1}`} onChange={(e) => set(items.map((x, j) => (j === i ? e.target.value : x)))} />
            <button type="button" className="grid size-11 shrink-0 place-items-center rounded-xl text-muted-foreground hover:bg-secondary" aria-label={`Remove ${label.toLowerCase()} ${i + 1}`} onClick={() => set(items.filter((_, j) => j !== i))}><X className="size-4" /></button>
          </div>
        ))}
      </div>
      {items.length < 6 && <button type="button" className="mt-2 inline-flex min-h-9 items-center gap-1.5 rounded-full px-3 text-[13px] text-muted-foreground hover:bg-secondary hover:text-foreground" onClick={() => set([...items, ""])}><Plus className="size-3.5" />Add</button>}
    </fieldset>
  );
}

type Stage = { label: string; detail: string; state: "done" | "active" | "pending" };
/** The five build stages, lit from the job's steps (card, fetch per source, index, eval, done). */
function stagesOf(job: Job, srcs: number, d: Draft, forWhom: string): Stage[] {
  const s = job.steps;
  const fetches = s.filter((x) => x.step === "fetch");
  const indexed = s.some((x) => x.step === "index");
  const evals = s.filter((x) => x.step === "eval");
  const lastEval = evals.length ? detailText(evals.at(-1)!.detail) : "";
  const done = job.state === "done";
  const ev = job.expert?.eval;
  const flags = [fetches.length > 0 || indexed || done, fetches.length >= srcs || indexed || done, indexed || done, done || /^scored/i.test(lastEval), done];
  const details = [
    `${srcs} trusted ${srcs === 1 ? "source" : "sources"}`,
    fetches.length ? `Read ${Math.min(fetches.length, srcs)} of ${srcs}${detailText(fetches.at(-1)!.detail) ? `: ${tidy(detailText(fetches.at(-1)!.detail)).replace(/^Read /, "")}` : ""}` : `0 of ${srcs}`,
    `${d.may.filter(Boolean).length} things it may do, ${d.never.filter(Boolean).length} it never does`,
    ev ? `Correct ${pc(ev.base.correct)}% without it, ${pc(ev.expert.correct)}% with it` : lastEval ? tidy(lastEval) : "Against the plain model, judged blind",
    `On for ${forWhom || "her"}`,
  ];
  const first = job.state === "running" ? flags.indexOf(false) : -1;
  return ["Finding sources", "Reading", "Writing rules", "Testing", "Ready"].map((label, i) => ({ label, detail: details[i], state: flags[i] ? "done" : i === first ? "active" : "pending" }));
}

function BuildSteps({ stages }: { stages: Stage[] }) {
  return (
    <ol className="space-y-0">
      {stages.map((st, i) => (
        <li key={st.label} className={cn("relative flex gap-4 pb-6 last:pb-0", st.state === "pending" && "text-muted-foreground")}>
          {i < stages.length - 1 && <span aria-hidden className="absolute left-[15px] top-8 h-[calc(100%-2rem)] w-0.5 overflow-hidden rounded-full bg-border"><span className={cn("block w-full origin-top bg-primary transition-transform duration-700 ease-out motion-reduce:transition-none", st.state === "done" ? "h-full scale-y-100" : "h-full scale-y-0")} /></span>}
          <span className="relative grid size-8 shrink-0 place-items-center">
            {st.state === "active" && <span aria-hidden className="absolute inset-0 rounded-full bg-primary/40 motion-safe:animate-ping" />}
            <span className={cn("relative grid size-8 place-items-center rounded-full transition-all duration-500 motion-reduce:transition-none",
              st.state === "done" ? "scale-100 bg-primary text-primary-foreground shadow-[var(--glow)]" : st.state === "active" ? "bg-background text-primary ring-2 ring-primary" : "bg-background ring-1 ring-border")}>
              {st.state === "done" ? <Check className="size-4" aria-hidden /> : st.state === "active" ? <LoaderCircle className="size-4 motion-safe:animate-spin" aria-hidden /> : <span className="tnum text-[13px]">{i + 1}</span>}
            </span>
          </span>
          <div className="min-w-0 pt-1">
            <p className={cn("text-[16px]", st.state !== "pending" && "font-medium")}>{st.label}{st.state === "active" && "…"}</p>
            <p className="text-[13px] text-muted-foreground">{st.detail}</p>
          </div>
        </li>
      ))}
    </ol>
  );
}

export function MakeExpert({ taken, onBuilt }: { taken: string[]; onBuilt: () => void }) {
  const { parents } = useParents();
  const [line, setLine] = useState("");
  const [d, setD] = useState<Draft | null>(null);
  const [drafting, setDrafting] = useState(false);
  const [job, setJob] = useState<Job | null>(null);
  const [startError, setStartError] = useState("");
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);
  useEffect(() => () => { if (timer.current) clearInterval(timer.current); }, []);
  const first = parents?.[0]?.name ?? "Amma";

  const srcs = (d?.sources ?? []).map(detect).filter((x): x is NonNullable<typeof x> => !!x);
  const ready = !!d && d.title.trim() && d.goal.trim() && srcs.length > 0 && d.users.length > 0;
  const forWhom = (parents ?? []).filter((p) => d?.users.includes(p.id)).map((p) => p.name).join(" and ");
  const set = (patch: Partial<Draft>) => setD((x) => x && { ...x, ...patch });

  const build = async () => {
    if (!d) return;
    setStartError(""); setJob(null);
    const base = slug(d.name || d.title);
    let name = base;
    for (let i = 2; taken.includes(name); i++) name = `${base}-${i}`;
    const spec = { name, title: d.title.trim(), goal: d.goal.trim(), sources: srcs.map(({ kind, ref }) => ({ kind, ref })),
      may_do: d.may.map((x) => x.trim()).filter(Boolean), never: d.never.map((x) => x.trim()).filter(Boolean), users: d.users };
    // fetch directly (not api()) so the backend's reason reaches the son when it refuses
    const res = await fetch("/api/v1/experts", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(spec) }).catch(() => null);
    const body = await res?.json().catch(() => null);
    const r = res?.ok ? (body as { job?: string }) : null;
    if (!r?.job) {
      const why = typeof body?.detail === "string" ? body.detail : Array.isArray(body?.detail) ? body.detail.map((x: { loc?: string[]; msg?: string }) => `${x.loc?.at(-1)}: ${x.msg}`).join("; ") : "";
      setStartError(`Couldn't start the build${why ? `: ${why}` : ": the backend isn't answering"}. ${res?.status === 422 ? "Fix that field and build again." : "Try again in a minute."}`);
      return;
    }
    setJob({ state: "running", steps: [] });
    timer.current = setInterval(async () => {
      const j = await api<Job>(`/v1/experts/jobs/${r.job}`);
      if (!j) return;
      setJob(j);
      if (j.state !== "running") { clearInterval(timer.current!); if (j.state === "done") onBuilt(); }
    }, 1200);
  };
  const reset = () => { setJob(null); setD(null); setLine(""); };
  /** Maga drafts the card from her profile; on an error or after 10 s, the template is the starting card. */
  const draft = async () => {
    if (!line.trim() || !parents) return;
    const t = draftFrom(line, parents);
    setDrafting(true);
    const r = await Promise.race([
      api<DraftSpec>("/v1/experts/draft", "POST", { line: line.trim(), tenant: TENANT, user: t.users[0] }),
      new Promise<null>((ok) => setTimeout(() => ok(null), 10_000)),
    ]);
    const srcs = (r?.sources ?? []).map((x) => x.url || x.title || "").filter(Boolean);
    const users = (r?.users ?? []).filter((u) => parents.some((p) => p.id === u));
    setD(r?.title && r.goal ? {
      name: r.name, title: r.title, goal: r.goal, sources: srcs.length ? srcs : t.sources,
      may: r.may?.length ? r.may : t.may, never: r.never?.length ? r.never : t.never, users: users.length ? users : t.users, by: "maga",
    } : t);
    setDrafting(false);
  };
  const stages = job && d ? stagesOf(job, srcs.length, d, forWhom) : [];
  const progress = stages.length ? (stages.filter((s) => s.state === "done").length / stages.length) * 100 : 0;

  return (
    <Card className="relative gap-0 overflow-hidden rounded-[22px] bg-gradient-to-br from-primary/15 via-card to-card py-0 ring-1 ring-primary/30">
      <div className={cn("grid gap-8 p-6 sm:p-8 lg:gap-12", !(d && !job) && "lg:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)]")}>
        <div>
          <span className="grid size-11 place-items-center rounded-2xl bg-primary text-primary-foreground shadow-[var(--glow)]"><Sparkles className="size-5" aria-hidden /></span>
          <h2 className="mt-4 font-heading text-[31px] leading-tight sm:text-[39px]">Make an expert</h2>
          <p className="mt-2 max-w-[440px] text-[15px] text-muted-foreground">Say what you want Maga to learn. It drafts the expert, you check it, and it reads trusted sources, tests itself and switches on for {forWhom || first}.</p>
          {job && <ul className="mt-6 space-y-2" aria-label="Its sources">{srcs.map((s) => { const Icon = KIND_ICON[s.kind]; return <li key={s.ref} className="flex items-center gap-2 text-[13px] text-muted-foreground"><Icon className="size-4 shrink-0" aria-hidden /><span className="truncate">{s.kind === "web" ? s.ref.replace(/^https?:\/\/(www\.)?/, "") : s.ref}</span></li>; })}</ul>}
        </div>
        <div className="min-w-0">
          {drafting && (
            <div className="lg:mt-14" aria-live="polite" aria-busy>
              <p className="flex items-center gap-2 text-[15px] font-medium"><LoaderCircle className="size-4 text-primary motion-safe:animate-spin" aria-hidden />Maga is drafting&hellip;</p>
              <div className="mt-4 space-y-3" aria-hidden>
                <Skeleton className="h-11 w-full rounded-xl" /><Skeleton className="h-20 w-full rounded-xl" />
                <div className="flex gap-3"><Skeleton className="h-11 flex-1 rounded-xl" /><Skeleton className="h-11 flex-1 rounded-xl" /></div>
              </div>
            </div>
          )}
          {!d && !drafting && (
            <form className="flex flex-col gap-3 lg:mt-14" onSubmit={(e) => { e.preventDefault(); draft(); }}>
              <label className="field"><span>What should Maga learn?</span>
                <input className="input h-12 text-[17px]" value={line} placeholder={`Knee pain exercises for ${first}`} onChange={(e) => setLine(e.target.value)} />
              </label>
              <div className="flex flex-wrap items-center gap-2">
                <button className="btn-primary" disabled={!line.trim()}>Draft it</button>
                {[`Knee pain exercises for ${first}`, `Better sleep for ${first}`].map((x) => <button key={x} type="button" onClick={() => setLine(x)} className="min-h-9 rounded-full px-3 text-[13px] text-muted-foreground ring-1 ring-border hover:bg-background hover:text-foreground">{x}</button>)}
              </div>
            </form>
          )}
          {d && !job && (
            <form className="max-w-[920px] space-y-6" onSubmit={(e) => { e.preventDefault(); if (ready) build(); }}>
              <p className="text-[13px] text-muted-foreground">{d.by === "maga" ? `Maga drafted this from what it knows about ${forWhom || first}. Change anything, then build it.` : "Here's a starting card. Change anything, then build it."}</p>
              <label className="field"><span>Name</span><input className="input" value={d.title} onChange={(e) => set({ title: e.target.value })} /></label>
              <label className="field"><span>What it knows and does</span><textarea className="input py-3" rows={3} value={d.goal} onChange={(e) => set({ goal: e.target.value })} /></label>
              <fieldset>
                <legend className="text-[15px] font-medium">Sources it learns from</legend>
                <div className="mt-2 space-y-2">
                  {d.sources.map((v, i) => {
                    const s = detect(v); const Icon = s ? KIND_ICON[s.kind] : Globe;
                    return (
                      <div key={i} className="flex items-center gap-2">
                        <Icon className="size-4 shrink-0 text-muted-foreground" aria-label={s?.label ?? "Empty"} />
                        <input className="input" value={v} placeholder="A Wikipedia title, a web page or a YouTube link" aria-label={`Source ${i + 1}`} onChange={(e) => set({ sources: d.sources.map((x, j) => (j === i ? e.target.value : x)) })} />
                        <button type="button" className="grid size-11 shrink-0 place-items-center rounded-xl text-muted-foreground hover:bg-secondary" aria-label={`Remove source ${i + 1}`} onClick={() => set({ sources: d.sources.filter((_, j) => j !== i) })}><X className="size-4" /></button>
                      </div>
                    );
                  })}
                </div>
                {d.sources.length < 6 && <button type="button" className="mt-2 inline-flex min-h-9 items-center gap-1.5 rounded-full px-3 text-[13px] text-muted-foreground hover:bg-secondary hover:text-foreground" onClick={() => set({ sources: [...d.sources, ""] })}><Plus className="size-3.5" />Add a source</button>}
              </fieldset>
              <div className="grid gap-6 lg:grid-cols-2">
                <Lines label="It may" items={d.may} set={(may) => set({ may })} placeholder="Suggest gentle exercises" />
                <Lines label="It never" items={d.never} set={(never) => set({ never })} placeholder="Recommend painkillers" />
              </div>
              <fieldset>
                <legend className="text-[15px] font-medium">On for</legend>
                <div className="mt-2 flex gap-6">{(parents ?? []).map((p) => (
                  <label key={p.id} className="flex min-h-11 cursor-pointer items-center gap-2 text-[15px]"><Switch checked={d.users.includes(p.id)} onCheckedChange={(v) => set({ users: v ? [...d.users, p.id] : d.users.filter((u) => u !== p.id) })} />{p.name}</label>
                ))}</div>
              </fieldset>
              {startError && <p role="alert" className="rounded-xl bg-destructive/10 px-3 py-2 text-[15px] text-destructive">{startError}</p>}
              <div className="flex flex-wrap items-center gap-3 border-t border-border pt-5">
                <button className="btn-primary" disabled={!ready}>Looks right, build it</button>
                <button type="button" className="btn-quiet" onClick={() => setD(null)}>Start over</button>
                <span className="text-[13px] text-muted-foreground">Takes a minute or two.</span>
              </div>
            </form>
          )}
          {job && d && (
            <section aria-live="polite" aria-labelledby="building">
              <div className="flex items-baseline justify-between gap-4">
                <h3 id="building" className="font-heading text-[25px] leading-tight">{job.state === "done" ? `${d.title} is ready` : job.state === "error" ? "The build stopped" : `Building ${d.title}`}</h3>
                <span className="tnum text-[13px] text-muted-foreground">{Math.round(progress)}%</span>
              </div>
              <Progress value={progress} className="mt-3 h-1.5" />
              <div className="mt-6"><BuildSteps stages={stages} /></div>
              {job.state === "error" && (
                <div role="alert" className="mt-6 rounded-xl bg-destructive/10 p-4 text-[15px]">
                  <p className="font-medium text-destructive">{job.error ?? "Something went wrong while building."}</p>
                  <p className="mt-1">{fixFor(job.error ?? "")}</p>
                  <button className="btn-quiet mt-3" onClick={() => setJob(null)}>Back to the draft</button>
                </div>
              )}
              {job.state === "done" && job.expert && (
                <div className="mt-8 space-y-6 border-t border-border pt-6">
                  <ProofChart e={fromRow(job.expert)} />
                  <div className="flex flex-wrap gap-3">
                    <Link href={`/experts/${encodeURIComponent(job.expert.name)}`} className="btn-primary">Open {job.expert.title}</Link>
                    <button className="btn-quiet" onClick={reset}>Make another</button>
                  </div>
                </div>
              )}
            </section>
          )}
        </div>
      </div>
    </Card>
  );
}
