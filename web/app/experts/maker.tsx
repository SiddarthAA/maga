"use client";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { BookOpen, Check, Globe, LoaderCircle, PlayCircle, Plus, X } from "lucide-react";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Switch } from "@/components/ui/switch";
import { api, useParents } from "@/lib/maga";
import { cn } from "@/lib/utils";

type Kind = "wikipedia" | "web" | "youtube";
type Step = { step: string; detail?: unknown; ts: number };
type Job = { state: "running" | "done" | "error"; steps: Step[]; expert?: { name: string; title: string; goal: string }; error?: string };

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

// A worked example, so the form never starts blank.
const EXAMPLE = {
  title: "Diabetes diet",
  goal: "Help Amma choose everyday Indian meals and snacks that keep her blood sugar steady, explain why, and gently say which foods to keep small. Inform, never prescribe.",
  sources: ["Diabetic diet", "Glycemic index", "https://www.nhs.uk/conditions/type-2-diabetes/food-and-keeping-active/"],
  may: ["Suggest meals and snacks from foods she already eats", "Explain why a food raises or steadies blood sugar", "Answer questions about portions and meal timing"],
  never: ["Change her medicines or doses", "Promise a cure or a special diet", "Ignore signs of a sugar low; it tells the family instead"],
};
const slug = (s: string) => s.toLowerCase().normalize("NFKD").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 24).replace(/-$/, "") || "expert";
const detailText = (d: unknown) =>
  d && typeof d === "object" ? [(d as { title?: string }).title, (d as { chunks?: number }).chunks != null && `${(d as { chunks: number }).chunks} passages`].filter(Boolean).join(", ") : d ? String(d) : "";
/** The backend's step sentences, minus internal names: "Wikipedia: X (Wikipedia)", "into expert-x", "source/personal/trap". */
const tidy = (t: string) => t.replace(/ \(Wikipedia\)/g, "").replace(/ into expert-[\w-]+/, "")
  .replace(/\bsource (\d)/g, "from its sources $1").replace(/\bpersonal (\d)/g, "about her $1").replace(/\btrap (\d)/g, "safety checks $1").replace(/ -> /g, " to ");
const STEP_WORDS: Record<string, (d: string) => string> = {
  card: () => "Wrote the expert card", fetch: (d) => `Read ${d || "a source"}`, index: (d) => `Indexed what it read${d ? `: ${d}` : ""}`,
  eval: (d) => `Tested it against the plain model${d ? `: ${d}` : ""}`, done: () => "Ready",
};
function fixFor(err: string) {
  if (/wikipedia|no such page|not found|404/i.test(err)) return "Check the Wikipedia title is spelled as it is on Wikipedia, or paste the article's link instead.";
  if (/youtube|transcript|caption/i.test(err)) return "That video may not have captions. Try a different video, or remove it.";
  if (/fetch|http|timeout|connect|ssl/i.test(err)) return "One of the links didn't open. Check it opens in your browser, or remove it and build again.";
  return "Check that the backend is running, then build again.";
}

function List({ label, items, set, placeholder }: { label: string; items: string[]; set: (v: string[]) => void; placeholder: string }) {
  return (
    <fieldset>
      <legend className="font-display text-[20px] font-semibold">{label}</legend>
      <div className="mt-2 space-y-2">
        {items.map((v, i) => (
          <div key={i} className="flex gap-2">
            <input className="input" value={v} placeholder={placeholder} aria-label={`${label} ${i + 1}`} onChange={(e) => set(items.map((x, j) => (j === i ? e.target.value : x)))} />
            <button type="button" className="grid size-11 shrink-0 place-items-center rounded-xl text-muted-foreground hover:bg-secondary" aria-label="Remove" onClick={() => set(items.filter((_, j) => j !== i))}><X className="size-4" /></button>
          </div>
        ))}
      </div>
      {items.length < 6 && <button type="button" className="btn-quiet mt-2" onClick={() => set([...items, ""])}><Plus className="size-4" />Add</button>}
    </fieldset>
  );
}

export function MakeExpert({ open, onOpenChange, onBuilt, result }: { open: boolean; onOpenChange: (v: boolean) => void; onBuilt: () => void; result: (row: unknown) => ReactNode }) {
  const { parents } = useParents();
  const [title, setTitle] = useState(EXAMPLE.title);
  const [goal, setGoal] = useState(EXAMPLE.goal);
  const [sources, setSources] = useState<string[]>(EXAMPLE.sources);
  const [may, setMay] = useState<string[]>(EXAMPLE.may);
  const [never, setNever] = useState<string[]>(EXAMPLE.never);
  const [users, setUsers] = useState<string[]>(["amma"]);
  const [job, setJob] = useState<Job | null>(null);
  const [startError, setStartError] = useState("");
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);
  useEffect(() => () => { if (timer.current) clearInterval(timer.current); }, []);

  const srcs = sources.map(detect).filter((x): x is NonNullable<typeof x> => !!x);
  const ready = title.trim() && goal.trim() && srcs.length > 0 && users.length > 0;

  const build = async () => {
    setStartError(""); setJob(null);
    const spec = { name: slug(title), title: title.trim(), goal: goal.trim(), sources: srcs.map(({ kind, ref }) => ({ kind, ref })),
      may_do: may.map((x) => x.trim()).filter(Boolean), never: never.map((x) => x.trim()).filter(Boolean), users };
    // fetch directly (not api()) so the backend's reason reaches the son when it refuses
    const res = await fetch("/api/v1/experts", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(spec) }).catch(() => null);
    const body = await res?.json().catch(() => null);
    const r = res?.ok ? (body as { job?: string }) : null;
    if (!r?.job) {
      const why = typeof body?.detail === "string" ? body.detail : Array.isArray(body?.detail) ? body.detail.map((d: { loc?: string[]; msg?: string }) => `${d.loc?.at(-1)}: ${d.msg}`).join("; ") : "";
      setStartError(`Couldn't start the build${why ? `: ${why}` : ": the backend isn't answering"}. ${res?.status === 422 ? "Fix that field and build again." : res?.status === 409 ? "Give it a different name, or use the one you already have." : "Try again in a minute."}`);
      return;
    }
    setJob({ state: "running", steps: [] });
    timer.current = setInterval(async () => {
      const j = await api<Job>(`/v1/experts/jobs/${r.job}`);
      if (!j) return;
      setJob(j);
      if (j.state !== "running") { clearInterval(timer.current!); if (j.state === "done") onBuilt(); }
    }, 1500);
  };

  // What's left to do, so the list shows the whole journey while it runs.
  const raw = job?.steps.filter((s) => s.step !== "error") ?? [];
  const evals = raw.filter((s) => s.step === "eval");
  const steps = [...raw.filter((s) => s.step !== "eval"), ...evals.slice(-1)].sort((a, b) => a.ts - b.ts);
  const testing = job?.state === "running" && !!evals.length && !/^scored/i.test(detailText(evals.at(-1)!.detail));
  const fetched = steps.filter((s) => s.step === "fetch").length;
  const pending = job?.state === "running" ? [
    ...(steps.some((s) => s.step === "card") ? [] : ["Writing the expert card"]),
    ...srcs.slice(fetched).map((s) => `Reading ${s.ref.replace(/^https?:\/\/(www\.)?/, "")}`),
    ...(steps.some((s) => s.step === "index") ? [] : ["Indexing what it read"]),
    ...(evals.length ? [] : ["Testing it against the plain model"]),
  ] : [];
  const forWhom = (parents ?? []).filter((p) => users.includes(p.id)).map((p) => p.name).join(" and ");

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="overflow-y-auto data-[side=right]:w-full data-[side=right]:sm:max-w-[600px]">
        <SheetHeader className="px-6 pt-6">
          <SheetTitle className="font-display text-[25px] font-semibold">Make an expert</SheetTitle>
          <SheetDescription className="text-[15px]">Give Maga a few trusted sources and a clear job. It reads them, tests itself against the plain model, and then helps {forWhom || "your parents"} with it.</SheetDescription>
        </SheetHeader>
        <div className="space-y-8 px-6 pb-10">
          {!job && (
            <form className="space-y-8" onSubmit={(e) => { e.preventDefault(); if (ready) build(); }}>
              <fieldset className="space-y-4">
                <legend className="font-display text-[20px] font-semibold">What should it help with?</legend>
                <label className="field"><span>Name</span><input className="input" value={title} onChange={(e) => setTitle(e.target.value)} /></label>
                <label className="field"><span>Its job, in a sentence or two</span><textarea className="input" rows={3} value={goal} onChange={(e) => setGoal(e.target.value)} /></label>
              </fieldset>
              <fieldset>
                <legend className="font-display text-[20px] font-semibold">Sources it learns from</legend>
                <p className="mt-1 text-[13px] text-muted-foreground">Paste a Wikipedia title or link, a web page or a YouTube link. Up to 6.</p>
                <div className="mt-3 space-y-2">
                  {sources.map((v, i) => {
                    const d = detect(v);
                    const Icon = d ? KIND_ICON[d.kind] : Globe;
                    return (
                      <div key={i} className="flex items-start gap-2">
                        <div className="min-w-0 flex-1">
                          <input className="input" value={v} placeholder="Diabetic diet, or a link" aria-label={`Source ${i + 1}`} aria-describedby={`src-${i}`} onChange={(e) => setSources(sources.map((x, j) => (j === i ? e.target.value : x)))} />
                          <p id={`src-${i}`} className="mt-1 flex items-center gap-1.5 text-[13px] text-muted-foreground">{d ? <><Icon className="size-3.5" aria-hidden />{d.label}{d.kind === "wikipedia" ? `: ${d.ref}` : ""}</> : "Empty, so it's skipped"}</p>
                        </div>
                        <button type="button" className="grid size-11 shrink-0 place-items-center rounded-xl text-muted-foreground hover:bg-secondary" aria-label={`Remove source ${i + 1}`} onClick={() => setSources(sources.filter((_, j) => j !== i))}><X className="size-4" /></button>
                      </div>
                    );
                  })}
                </div>
                {sources.length < 6 && <button type="button" className="btn-quiet mt-2" onClick={() => setSources([...sources, ""])}><Plus className="size-4" />Add a source</button>}
              </fieldset>
              <List label="What it may do" items={may} set={setMay} placeholder="Suggest meals from foods she already eats" />
              <List label="What it must never do" items={never} set={setNever} placeholder="Change her medicines" />
              <fieldset>
                <legend className="font-display text-[20px] font-semibold">Who it helps</legend>
                <div className="mt-2 flex gap-6">{(parents ?? []).map((p) => (
                  <label key={p.id} className="flex min-h-11 cursor-pointer items-center gap-2"><Switch checked={users.includes(p.id)} onCheckedChange={(v) => setUsers(v ? [...users, p.id] : users.filter((u) => u !== p.id))} />{p.name}</label>
                ))}</div>
              </fieldset>
              {startError && <p role="alert" className="rounded-xl bg-bad-bg px-3 py-2 text-[15px] text-bad">{startError}</p>}
              <div className="flex items-center gap-3 border-t border-border pt-5">
                <button className="btn-primary" disabled={!ready}>Build expert</button>
                <span className="text-[13px] text-muted-foreground">Takes a minute or two.</span>
              </div>
            </form>
          )}
          {job && (
            <section aria-live="polite" aria-labelledby="building">
              <h3 id="building" className="font-display text-[20px] font-semibold">{job.state === "done" ? `${job.expert?.title ?? title} is ready${forWhom ? ` for ${forWhom}` : ""}.` : job.state === "error" ? "The build stopped." : `Building ${title}…`}</h3>
              <ol className="mt-4 space-y-3">
                {steps.filter((s) => s.step !== "done").map((s, i, all) => (
                  <li key={i} className="flex gap-3">{testing && i === all.length - 1 && s.step === "eval"
                    ? <LoaderCircle className="size-6 shrink-0 animate-spin p-0.5 text-highlight" aria-hidden />
                    : <span className="grid size-6 shrink-0 place-items-center rounded-full bg-good-dot text-white"><Check className="size-3.5" aria-hidden /></span>}<span>{typeof s.detail === "string" && s.detail.includes(" ") ? tidy(s.detail) : (STEP_WORDS[s.step] ?? ((d: string) => d || s.step))(detailText(s.detail))}</span></li>
                ))}
                {pending.map((t, i) => (
                  <li key={t} className={cn("flex gap-3", i > 0 && "text-muted-foreground")}>
                    {i === 0 ? <LoaderCircle className="size-6 shrink-0 animate-spin p-0.5 text-highlight" aria-hidden /> : <span className="size-6 shrink-0 rounded-full ring-1 ring-border" aria-hidden />}
                    <span>{t}{i === 0 && "…"}</span>
                  </li>
                ))}
              </ol>
              {job.state === "error" && (
                <div role="alert" className="mt-5 rounded-xl bg-bad-bg p-4 text-[15px]">
                  <p className="font-medium text-bad">{job.error ?? "Something went wrong while building."}</p>
                  <p className="mt-1">{fixFor(job.error ?? "")}</p>
                  <button className="btn-quiet mt-3" onClick={() => setJob(null)}>Back to the form</button>
                </div>
              )}
              {job.state === "done" && job.expert && <div className="mt-8 space-y-8 border-t border-border pt-6">{result(job.expert)}</div>}
            </section>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}
