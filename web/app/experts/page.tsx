"use client";
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowUpRight } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Switch } from "@/components/ui/switch";
import { api, useParents, type Settings } from "@/lib/maga";
import { cn } from "@/lib/utils";
import { fromRow, LIVE, SOON, type Expert, type ExpertRow } from "./catalog";
import { MakeExpert } from "./maker";

function LiveCard({ e, toggles }: { e: Expert; toggles: React.ReactNode }) {
  return (
    <Card className="group relative gap-0 rounded-[22px] py-0 ring-1 ring-border transition-shadow duration-300 hover:shadow-[var(--glow)] focus-within:shadow-[var(--glow)]">
      <div className="flex flex-1 flex-col p-6">
        <div className="flex items-start justify-between gap-3">
          <span className="grid size-11 place-items-center rounded-2xl bg-primary/15 text-foreground transition-colors group-hover:bg-primary group-hover:text-primary-foreground"><e.icon className="size-5" strokeWidth={1.75} aria-hidden /></span>
          <Badge variant="secondary" className="gap-1.5"><span className="size-1.5 rounded-full bg-primary" aria-hidden />{e.userMade ? "Made by you" : "Live"}</Badge>
        </div>
        <h3 className="mt-4 font-heading text-[25px] leading-tight">
          <Link href={`/experts/${encodeURIComponent(e.name)}`} className="outline-none after:absolute after:inset-0 after:rounded-[22px] focus-visible:underline">{e.title}</Link>
        </h3>
        <p className="mt-1 line-clamp-2 text-[15px] text-muted-foreground">{e.promise}</p>
        <div className="mt-5 min-h-[64px]">
          {e.stat ? <p><span className="tnum font-heading text-[39px] leading-none">{e.stat.big}</span><span className="mt-1 block text-[13px] text-muted-foreground">{e.stat.label}</span></p>
            : <p className="text-[13px] text-muted-foreground">No test score yet, so no number here.</p>}
        </div>
        <p className="mt-4 line-clamp-2 text-[13px] text-muted-foreground"><span className="text-foreground">Never</span> {e.never.map((x) => x[0].toLowerCase() + x.slice(1)).join(", or ")}.</p>
      </div>
      <div className="relative z-10 flex items-center justify-between gap-4 border-t border-border px-6 py-3">
        <div className="flex flex-wrap gap-x-5">{toggles}</div>
        <ArrowUpRight className="size-4 text-muted-foreground transition-transform group-hover:-translate-y-0.5 group-hover:translate-x-0.5" aria-hidden />
      </div>
    </Card>
  );
}

export default function Experts() {
  const { parents } = useParents();
  const [settings, setSettings] = useState<Record<string, Settings>>({});
  const [rows, setRows] = useState<ExpertRow[]>([]);
  const loadRows = useCallback(() => api<ExpertRow[]>("/v1/experts").then((l) => l && setRows(l)), []);
  const loadSettings = useCallback(() => {
    if (!parents) return;
    Promise.all(parents.map(async (p) => [p.id, (await api<Settings>(`/users/${p.id}/settings`)) ?? {}] as const)).then((e) => setSettings(Object.fromEntries(e)));
  }, [parents]);
  useEffect(() => { loadRows(); }, [loadRows]);
  useEffect(() => { loadSettings(); }, [loadSettings]);
  // switches wait for her real settings: until then a default list would show Rides/Media as off, and a click would drop ids
  const loaded = !!parents && parents.every((p) => settings[p.id]);
  const enabled = (id: string) => settings[id]?.experts_enabled ?? ["health"];
  const toggle = async (id: string, name: string, on: boolean) => {
    if (!settings[id]) return;
    const next = on ? [...new Set([...enabled(id), name])] : enabled(id).filter((n) => n !== name);
    setSettings((s) => ({ ...s, [id]: { ...s[id], experts_enabled: next } }));
    await api(`/users/${id}/settings`, "PATCH", { experts_enabled: next });
  };
  const live = [...LIVE, ...rows.filter((r) => r.user_made && r.built).map(fromRow)];
  const toggles = (e: Expert) => (parents ?? []).map((p) => (
    <label key={p.id} className={cn("flex min-h-11 items-center gap-2 text-[15px]", loaded ? "cursor-pointer" : "text-muted-foreground")}>
      <Switch disabled={!loaded} checked={loaded && enabled(p.id).includes(e.name)} onCheckedChange={(v) => toggle(p.id, e.name, v)} aria-label={`${e.title} for ${p.name}`} />{p.name}
    </label>
  ));

  return (
    <div className="space-y-12 pb-16">
      <header className="mt-4 max-w-[680px]">
        <h1 className="font-heading text-[39px] leading-tight sm:text-[49px]">Her team of experts</h1>
        <p className="mt-2 text-[16px] text-muted-foreground">When a question needs one, Maga calls on an expert. Each knows a few trusted sources well, may do only a few things, and is tested before it helps.</p>
      </header>

      <MakeExpert taken={rows.map((r) => r.name)} onBuilt={() => { loadRows(); loadSettings(); }} />

      <section aria-labelledby="live-h">
        <div className="flex items-baseline justify-between gap-4"><h2 id="live-h" className="font-heading text-[31px]">Working for them now</h2><span className="tnum hidden text-[13px] text-muted-foreground sm:inline">{live.length} live</span></div>
        <ul className="mt-5 grid gap-5 md:grid-cols-2 xl:grid-cols-3">
          {live.map((e) => <li key={e.name} className="flex [&>*]:flex-1"><LiveCard e={e} toggles={toggles(e)} /></li>)}
        </ul>
      </section>

      <section aria-labelledby="soon-h">
        <div className="flex items-baseline justify-between gap-4"><h2 id="soon-h" className="font-heading text-[31px]">Coming soon</h2><span className="tnum hidden text-[13px] text-muted-foreground sm:inline">{SOON.length} being built and tested</span></div>
        <p className="mt-1 text-[15px] text-muted-foreground">Not switched on for anyone yet. Each one goes live only once it passes its own test.</p>
        <ul className="mt-5 grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {SOON.map((s) => (
            <li key={s.title} className="flex items-start gap-4 rounded-[18px] border border-dashed border-border p-5">
              <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-secondary text-muted-foreground"><s.icon className="size-[18px]" strokeWidth={1.75} aria-hidden /></span>
              <div className="min-w-0 flex-1">
                <p className="flex items-start justify-between gap-3"><span className="text-[16px] font-medium text-foreground/80">{s.title}</span><Badge variant="outline" className="shrink-0 text-muted-foreground">Soon</Badge></p>
                <p className="mt-1 text-[13px] text-muted-foreground">{s.promise}</p>
              </div>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
