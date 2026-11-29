"use client";
// Memory: the context engine made visible. Her graph, how her memory is distributed, and a replay of one question.
import dynamic from "next/dynamic";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { api, clock, dayName, istNow, loadTraces, translate, useParents, type Memory, type Parent, type Row, type Trace } from "@/lib/maga";
import { cn } from "@/lib/utils";
import { X } from "lucide-react";
import { TraceNumbers, WhyChip } from "../xray";
import { KINDS, kindOf, type GFact, type GNode, type Graph } from "./kinds";

const MemoryGraph = dynamic(() => import("./graph"), { ssr: false, loading: () => <Skeleton className="h-[560px] w-full rounded-2xl" /> });

type D = Record<string, unknown>;
const cap = (t: string) => (t ? t[0].toUpperCase() + t.slice(1) : t);
const fmt = (v: number) => v.toLocaleString("en-IN");
const when = (ts: number) => (ts >= istNow().midnight ? `${clock(ts)} today` : `${clock(ts)}, ${dayName(ts)}`);
const hindi = (t: string) => /[ऀ-ॿ]/.test(t);
// fact kinds as a son would say them; the colour follows the graph cluster it belongs to
const FACT_KIND: Record<string, [string, string]> = {
  person: ["People", "person"], contact: ["People", "person"], relation: ["Relations", "person"], medication: ["Medicines", "medication"],
  dose_event: ["Doses taken", "medication"], place: ["Places", "place"], doctor: ["Doctors", "doctor"], condition: ["Conditions", "condition"],
  routine: ["Routines", "routine"], episode: ["Conversations", ""], action: ["Things Maga did", ""], preference: ["Likes", ""],
};

/** Does this text name any of these (word-bounded for Latin names, plain for Devanagari)? */
const mentions = (text: string, names: string[]) =>
  names.some((n) => (hindi(n) ? text.includes(n) : new RegExp(`(^|[^\\p{L}])${n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}($|[^\\p{L}])`, "iu").test(text)));

/** Until GET /memory/graph ships: the same shape, built from /memory and the profile. A fact links to every node it names. */
async function buildGraph(p: Parent): Promise<Graph | null> {
  const b = `/users/${p.id}`;
  const [mem, people, meds, places, doctors, conditions, routines] = await Promise.all([
    api<(Memory & { scope?: string })[]>(`${b}/memory?limit=300`), api<D[]>(`${b}/people`), api<Row[]>(`${b}/profile/medications`),
    api<Row[]>(`${b}/profile/places`), api<Row[]>(`${b}/profile/doctors`), api<Row[]>(`${b}/profile/conditions`), api<D[]>(`${b}/routines`),
  ]);
  if (!Array.isArray(mem)) return null;
  const center = `her:${p.id}`;
  const nodes: GNode[] = [{ id: center, label: p.name, kind: "her", scope: "personal", facts: [] }];
  const add = (kind: string, label: unknown, names: unknown[]) => {
    const l = String(label ?? "").trim();
    if (l && !nodes.some((n) => n.id === `${kind}:${l}`)) nodes.push({ id: `${kind}:${l}`, label: l, kind, scope: "personal", facts: [], names: names.map((x) => String(x ?? "")).filter((x) => x.length >= 3) });
  };
  const arr = (v: unknown) => (Array.isArray(v) ? v : []);
  (people ?? []).forEach((x) => add("person", x.name, [x.name, ...arr(x.aliases)]));
  (meds ?? []).forEach(({ data: x }) => add("medication", x.name, [x.name, String(x.spoken ?? "").split(" ")[0]]));
  (places ?? []).forEach(({ data: x }) => add("place", x.name, [x.name, ...arr(x.aliases)]));
  (doctors ?? []).forEach(({ data: x }) => add("doctor", x.name, [x.name]));
  (conditions ?? []).forEach(({ data: x }) => add("condition", x.name, [x.name]));
  (routines ?? []).forEach((x) => add("routine", x.title, [x.title]));
  const edges = new Map<string, Graph["edges"][number]>();
  nodes.slice(1).forEach((n) => edges.set(`${center}|${n.id}`, { src: center, dst: n.id, rel: n.kind }));
  const fact_nodes: Record<string, string[]> = {};
  const day = (ts: number) => new Date(ts * 1000).toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
  const by_kind: Record<string, number> = {};
  for (const m of mem) {
    const f: GFact = { id: m.id, text: m.text, kind: m.kind, ts: m.ts, scope: m.scope ?? m.id.split(":")[0] };
    by_kind[m.kind] = (by_kind[m.kind] ?? 0) + 1;
    const hit = nodes.filter((n) => n.names && mentions(m.text, n.names));
    (hit.length ? hit : [nodes[0]]).forEach((n) => { n.facts.push(f); if (f.scope === "household") n.scope = "household"; });
    fact_nodes[m.id] = hit.length ? hit.map((n) => n.id) : [center];
    for (const a of hit) for (const c of hit) if (a.id < c.id) edges.set(`${a.id}|${c.id}`, { src: a.id, dst: c.id, rel: "mentioned together" });
  }
  nodes[0].scope = "personal";
  const days = Array.from({ length: 7 }, (_, i) => day(Date.now() / 1000 - (6 - i) * 86400));
  const household = mem.filter((m) => (m.scope ?? m.id).startsWith("household")).length;
  return {
    nodes, edges: [...edges.values()], center, fact_nodes,
    stats: {
      facts: mem.length, tokens: mem.reduce((s, m) => s + Math.ceil(m.text.length / 4), 0), by_kind, household, personal: mem.length - household,
      growth: days.map((d) => ({ day: d, n: mem.filter((m) => day(m.ts) === d).length })),
    },
  };
}

/** The nodes a picked fact lights: the graph's own map, else whichever nodes its text names, else her. */
function nodesFor(g: Graph, id: string, text: string) {
  const mapped = g.fact_nodes[id];
  if (mapped?.length) return mapped;
  const hit = g.nodes.filter((n) => n.id !== g.center && mentions(text, n.names?.length ? n.names : [n.label]));
  return hit.length ? hit.map((n) => n.id) : [g.center];
}

/** Maga's reply in the conversation where she asked this: the episode that contains the question, nearest in time. */
function answerFor(t: Trace, episodes: Memory[]) {
  const ep = episodes.filter((e) => e.text.includes(t.query) || Math.abs(e.ts - t.ts) < 300).sort((a, b) => Math.abs(a.ts - t.ts) - Math.abs(b.ts - t.ts))[0];
  if (!ep) return null;
  const lines = ep.text.split("\n");
  const at = lines.findIndex((l) => l.includes(t.query));
  return lines.slice(at + 1).find((l) => l.startsWith("Maga:"))?.slice(5).trim() ?? null;
}

function Distribution({ g, known }: { g: Graph; known?: number }) {
  const s = g.stats;
  const kinds = Object.entries(s.by_kind).sort((a, b) => b[1] - a[1]);
  const top = kinds[0]?.[1] ?? 1;
  const hh = s.facts ? (s.household / s.facts) * 100 : 0;
  // growth as a running total (the contract gives new facts per day; a cumulative series passes through)
  const base = s.facts - s.growth.reduce((a, x) => a + x.n, 0);
  const cum = s.growth.at(-1)?.n === s.facts ? s.growth.map((x) => x.n) : s.growth.reduce<number[]>((a, x) => [...a, (a.at(-1) ?? Math.max(0, base)) + x.n], []);
  const lo = Math.min(...cum), hi = Math.max(...cum, lo + 1);
  const pts = cum.map((v, i) => `${(i / Math.max(1, cum.length - 1)) * 100},${34 - ((v - lo) / (hi - lo)) * 30}`).join(" ");
  return (
    <Card className="gap-6 p-5">
      <div>
        <p className="tnum font-heading text-[40px] leading-none">{fmt(s.facts)} <span className="text-[20px] text-muted-foreground">facts</span></p>
        <p className="tnum mt-1 text-[13px] text-muted-foreground">{fmt(known ?? s.tokens)} tokens if sent whole</p>
      </div>
      <section aria-label="Facts by kind">
        <h3 className="text-[13px] font-medium text-muted-foreground">By kind</h3>
        <ul className="mt-2 space-y-1.5">
          {kinds.slice(0, 9).map(([k, v]) => {
            const [label, cluster] = FACT_KIND[k] ?? [cap(k.replace(/_/g, " ")), ""];
            return (
              <li key={k} className="grid grid-cols-[7.5rem_1fr_2rem] items-center gap-2 text-[13px]">
                <span className="truncate">{label}</span>
                <span className="h-2 rounded-full bg-secondary"><span className={cn("block h-full rounded-full", !KINDS[cluster] && "bg-muted-foreground/40")} style={{ width: `max(6px, ${(v / top) * 100}%)`, background: KINDS[cluster]?.[1] }} /></span>
                <span className="tnum text-right text-muted-foreground">{v}</span>
              </li>
            );
          })}
        </ul>
      </section>
      <section aria-label="Household and personal">
        <h3 className="text-[13px] font-medium text-muted-foreground">Shared or hers</h3>
        <div className="mt-2 flex h-2.5 overflow-hidden rounded-full bg-secondary" aria-hidden><span className="bg-primary" style={{ width: `${hh}%` }} /></div>
        <p className="tnum mt-1.5 flex justify-between text-[13px]"><span><b className="font-semibold">{s.household}</b> household</span><span><b className="font-semibold">{s.personal}</b> personal</span></p>
      </section>
      <section aria-label="Growth over 7 days">
        <h3 className="text-[13px] font-medium text-muted-foreground">Last 7 days</h3>
        <svg viewBox="0 0 100 36" preserveAspectRatio="none" className="mt-2 h-10 w-full overflow-visible text-primary" aria-hidden>
          <polyline points={`0,36 ${pts} 100,36`} className="fill-primary/15 stroke-none" />
          <polyline points={pts} fill="none" stroke="currentColor" strokeWidth="2" vectorEffect="non-scaling-stroke" strokeLinejoin="round" />
        </svg>
        <p className="tnum mt-1 text-[13px] text-muted-foreground">+{fmt(s.growth.reduce((a, x) => a + x.n, 0))} this week</p>
      </section>
    </Card>
  );
}

/** Places she goes (Rides finds 'the temple' or 'Dr. Sharma's clinic' here): add and remove. */
function Places({ user, name, onChange }: { user: string; name: string; onChange: () => void }) {
  const [list, setList] = useState<Row[] | null>(null);
  const [f, setF] = useState({ name: "", address: "" });
  const [err, setErr] = useState("");
  const base = `/users/${user}/profile/places`;
  const load = useCallback(() => api<Row[]>(base).then((r) => setList(r ?? [])), [base]);
  useEffect(() => { load(); }, [load]);
  const add = async () => {
    const ok = await api(base, "POST", { name: f.name.trim(), address: f.address.trim(), aliases: [] });
    if (!ok) { setErr("Couldn't save the place. Try again."); return; }
    setF({ name: "", address: "" }); setErr(""); load(); onChange();
  };
  const remove = async (r: Row) => {
    if (!confirm(`Remove ${String(r.data.name)}? Maga won't book rides there by name any more.`)) return;
    await api(`${base}/${r.id}`, "DELETE"); load(); onChange();
  };
  return (
    <Card className="gap-3 p-5">
      <h3 className="text-[13px] font-medium text-muted-foreground">Places {name} goes</h3>
      {list === null ? <Skeleton className="h-16" /> : (
        <ul className="divide-y divide-border">
          {list.map((r) => (
            <li key={r.id} className="flex items-start gap-2 py-2">
              <div className="min-w-0 flex-1"><p className="text-[15px] leading-snug">{String(r.data.name)}</p>{r.data.address ? <p className="truncate text-[12px] text-muted-foreground">{String(r.data.address)}</p> : null}</div>
              <Button variant="ghost" size="icon-sm" aria-label={`Remove ${String(r.data.name)}`} onClick={() => remove(r)}><X /></Button>
            </li>
          ))}
          {!list.length && <li className="py-2 text-[13px] text-muted-foreground">No places yet. Add the temple or the clinic, and Maga can book a ride there.</li>}
        </ul>
      )}
      <form className="grid gap-2" onSubmit={(e) => { e.preventDefault(); if (f.name.trim()) add(); }}>
        <Input value={f.name} placeholder="Place, e.g. Temple" aria-label="Place name" onChange={(e) => setF({ ...f, name: e.target.value })} />
        <Input value={f.address} placeholder="Address" aria-label="Address" onChange={(e) => setF({ ...f, address: e.target.value })} />
        {err && <p role="alert" className="text-[13px] text-destructive">{err}</p>}
        <Button type="submit" size="sm" disabled={!f.name.trim()}>Add a place</Button>
      </form>
    </Card>
  );
}

export default function MemoryPage() {
  const { parent } = useParents();
  const [g, setG] = useState<Graph | null | undefined>(undefined);
  const [traces, setTraces] = useState<Trace[] | null>(null);
  const [episodes, setEpisodes] = useState<Memory[]>([]);
  const [pick, setPick] = useState("");
  const [en, setEn] = useState<Map<string, string>>(new Map());
  const [open, setOpen] = useState<GNode | null>(null);
  const [guardian, setGuardian] = useState("");
  useEffect(() => { api<{ name: string }[]>("/users?role=guardian").then((x) => setGuardian(x?.[0]?.name ?? "")); }, []);

  const load = useCallback(() => {
    if (!parent) return;
    api<Graph>(`/users/${parent.id}/memory/graph`).then(async (live) => setG(live?.nodes?.length ? live : await buildGraph(parent)));
  }, [parent]);
  const [shown, setShown] = useState(parent);
  if (shown !== parent) { setShown(parent); setG(undefined); setTraces(null); } // another parent: back to loading
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!parent) return;
    api<Memory[]>(`/users/${parent.id}/memory?kind=episode&limit=50`).then((e) => setEpisodes((e ?? []).filter((x) => x.kind === "episode")));
    loadTraces(parent.id, 20).then((l) => {
      const list = (l ?? []).sort((a, b) => b.ts - a.ts);
      const want = new URLSearchParams(window.location.search).get("trace");
      setTraces(list);
      setPick(want && list.some((t) => String(t.id) === want) ? want : String(list[0]?.id ?? ""));
      translate(list.map((t) => t.query)).then((m) => setEn(new Map(m)));
    });
  }, [parent]);

  const t = traces?.find((x) => String(x.id) === pick);
  const answer = t ? answerFor(t, episodes) : null;
  useEffect(() => { if (answer) translate([answer]).then((m) => setEn(new Map(m))); }, [answer]);
  const lit = useMemo(() => (g && t ? new Set([g.center, ...t.items.flatMap((it) => nodesFor(g, it.id, it.text))]) : null), [g, t]);
  const choose = (id: string) => {
    setPick(id);
    const u = new URL(window.location.href); u.searchParams.set("trace", id); window.history.replaceState(null, "", u);
  };
  const forget = async (f: GFact) => {
    if (!parent || !confirm(`Forget "${f.text.slice(0, 80)}"? Maga won't use it any more.`)) return;
    await api(`/users/${parent.id}/memory/${encodeURIComponent(f.id)}`, "DELETE");
    setOpen((o) => o && { ...o, facts: o.facts.filter((x) => x.id !== f.id) });
    load();
  };
  // one row per distinct question, newest first (an older duplicate opened by ?trace= still shows as picked)
  const questions = (traces ?? []).filter((x, i, a) => a.findIndex((y) => y.query === x.query) === i);
  const name = parent?.name ?? "Her";
  // her questions vs the family's /ask: only the family calls her by name or 'she' (cheap heuristic, no origin field yet)
  const asker = (x: Trace) => (parent && [parent.name, ...parent.aliases].some((a) => a && mentions(x.query, [a])) || /\b(she|her|he|his)\b/i.test(x.query) ? guardian || "Family" : name);

  return (
    <>
      <div className="mb-6 mt-4 max-w-[680px]">
        <h1 className="font-heading text-[40px] italic leading-tight sm:text-[52px]">What Maga remembers</h1>
        <p className="mt-2 text-[15px] text-muted-foreground">Everything Maga knows about {name}, as the graph it thinks with. Replay a question to see which few facts it used.</p>
      </div>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_300px]">
        <Card className="relative overflow-hidden p-0 lg:self-start">
          {g === undefined ? <Skeleton className="h-[560px] w-full" /> : g === null ? (
            <p className="grid h-[560px] place-items-center text-muted-foreground">Couldn&apos;t reach Maga&apos;s memory. Try again in a minute.</p>
          ) : <MemoryGraph g={g} lit={lit} onPick={setOpen} />}
          {g && t && (
            <div className="pointer-events-none absolute inset-x-4 top-4 flex flex-col items-start gap-2">
              <div className="max-w-[440px] rounded-xl bg-background/85 px-4 py-3 shadow-sm ring-1 ring-border backdrop-blur">
                <p className="text-[12px] text-muted-foreground">{asker(t)} asked, {when(t.ts)}</p>
                <p className="font-heading text-[22px] leading-snug">&ldquo;{t.query}&rdquo;</p>
                {en.get(t.query) && <p className="text-[13px] text-muted-foreground">{en.get(t.query)}</p>}
              </div>
            </div>
          )}
          {g && t && (
            <div className="pointer-events-none absolute bottom-4 left-4 rounded-full bg-primary px-4 py-2 text-[13px] text-primary-foreground shadow-[var(--glow,0_8px_32px_-8px_var(--primary))]">
              <TraceNumbers t={t} />
            </div>
          )}
          {g && (
            <ul className="pointer-events-none absolute right-4 top-4 hidden max-w-[260px] flex-wrap justify-end gap-x-3 gap-y-1 text-[12px] text-muted-foreground sm:flex">
              {Object.entries(KINDS).filter(([k]) => g.nodes.some((n) => kindOf(n.kind) === k)).map(([k, [label, c]]) => (
                <li key={k} className="flex items-center gap-1.5"><span className="size-2 rounded-full" style={{ background: c }} />{label}</li>
              ))}
              <li className="flex items-center gap-1.5"><span className="size-2.5 rounded-full ring-1 ring-foreground/50" />Shared</li>
            </ul>
          )}
        </Card>
        <div className="space-y-6">
          {g ? <Distribution g={g} known={traces?.[0]?.known_tokens} /> : <Skeleton className="h-[560px] rounded-2xl" />}
          {parent && <Places key={parent.id} user={parent.id} name={name} onChange={load} />}
        </div>
      </div>

      <section aria-labelledby="replay-h" className="mt-10 grid gap-6 lg:grid-cols-[320px_minmax(0,1fr)]">
        <div>
          <h2 id="replay-h" className="font-heading text-[28px]">Recent questions to Maga</h2>
          <p className="mt-1 text-[13px] text-muted-foreground">Pick one to replay which facts Maga used.</p>
          {traces === null ? <Skeleton className="mt-4 h-40" /> : !questions.length ? (
            <p className="mt-4 text-muted-foreground">When {name} next asks Maga something, you&apos;ll see here how it found the answer.</p>
          ) : (
            <ul className="mt-4 max-h-[340px] space-y-1.5 overflow-y-auto pr-1">
              {questions.map((x) => {
                const on = t?.query === x.query;
                return (
                  <li key={x.id}>
                    <button onClick={() => choose(String(x.id))} aria-pressed={on}
                      className={cn("w-full rounded-xl px-3 py-2 text-left ring-1 ring-border transition hover:bg-card", on && "bg-card ring-primary shadow-[var(--glow,0_8px_32px_-8px_var(--primary))]")}>
                      <span className="block text-[15px] leading-snug">{x.query}</span>
                      <span className="tnum block text-[12px] text-muted-foreground">{asker(x)} asked, {when(x.ts)}{en.get(x.query) ? ` · ${en.get(x.query)}` : ""}</span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
        {t && (
          <Card className="gap-4 p-5">
            <TraceNumbers t={t} className="text-[17px]" />
            {answer && (
              <div className="rounded-xl bg-secondary/60 px-4 py-3">
                <p className="text-[12px] text-muted-foreground">Maga answered</p>
                <p className="text-[17px] leading-snug">{answer}</p>
                {en.get(answer) && <p className="text-[13px] text-muted-foreground">{en.get(answer)}</p>}
              </div>
            )}
            <div>
              <h3 className="text-[13px] font-medium text-muted-foreground">The {t.items.length} facts Maga picked ({fmt(t.skipped)} left out)</h3>
              <ul className="mt-1 divide-y divide-border">
                {t.items.map((it) => (
                  <li key={it.id} className="flex items-baseline gap-3 py-2 text-[15px]">
                    <span className="size-2 shrink-0 translate-y-[-1px] rounded-full" style={{ background: KINDS[FACT_KIND[it.kind]?.[1] ?? ""]?.[1] ?? "var(--muted-foreground)" }} />
                    <span className="min-w-0 flex-1">{cap(it.text)}</span><WhyChip why={it.why} />
                  </li>
                ))}
              </ul>
            </div>
          </Card>
        )}
      </section>

      <Sheet open={!!open} onOpenChange={(o) => !o && setOpen(null)}>
        <SheetContent className="w-full overflow-y-auto sm:max-w-md">
          {open && <>
            <SheetHeader>
              <div className="flex items-center gap-2">
                <span className="size-3 rounded-full" style={{ background: KINDS[kindOf(open.kind)]?.[1] ?? "var(--primary)" }} />
                <Badge variant="secondary">{KINDS[kindOf(open.kind)]?.[0] ?? cap(open.id === g?.center ? name : open.kind)}</Badge>
                {open.scope === "household" && <Badge variant="outline">Shared with the household</Badge>}
              </div>
              <SheetTitle className="font-heading text-[28px] font-normal">{open.label}</SheetTitle>
              <SheetDescription>{open.facts.length} {open.facts.length === 1 ? "fact" : "facts"} Maga knows. Forget anything that&apos;s wrong.</SheetDescription>
            </SheetHeader>
            <ul className="divide-y divide-border px-4 pb-6">
              {open.facts.map((f) => (
                <li key={f.id} className="flex items-start gap-3 py-3">
                  <div className="min-w-0 flex-1">
                    <p className="whitespace-pre-line text-[15px] leading-snug">{cap(f.text)}</p>
                    <p className="tnum mt-0.5 text-[12px] text-muted-foreground">{FACT_KIND[f.kind]?.[0] ?? cap(f.kind)}{f.ts ? ` · ${when(f.ts)}` : ""}{f.scope === "household" ? " · shared" : ""}</p>
                  </div>
                  <Button variant="ghost" size="sm" onClick={() => forget(f)}>Forget</Button>
                </li>
              ))}
            </ul>
          </>}
        </SheetContent>
      </Sheet>
    </>
  );
}
