"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ChevronLeft } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Switch } from "@/components/ui/switch";
import { api, useParents, type Settings } from "@/lib/maga";
import { AskExpert, fromRow, LIVE, ProofChart, RecentUses, Sources, type ExpertRow } from "../catalog";

function Block({ title, note, children, id }: { title: string; note?: string; children: React.ReactNode; id?: string }) {
  return (
    <section aria-labelledby={id} className="border-t border-border pt-8">
      <h2 id={id} className="font-heading text-[25px] leading-tight">{title}</h2>
      {note && <p className="mt-1 text-[13px] text-muted-foreground">{note}</p>}
      <div className="mt-5">{children}</div>
    </section>
  );
}

export function Detail() {
  const name = decodeURIComponent(String(useParams<{ name: string }>().name ?? ""));
  const { parents } = useParents();
  const [rows, setRows] = useState<ExpertRow[] | null>(null);
  const [settings, setSettings] = useState<Record<string, Settings>>({});
  const [uses, setUses] = useState(0);
  useEffect(() => { api<ExpertRow[]>("/v1/experts").then((l) => setRows(l ?? [])); }, []);
  useEffect(() => {
    if (!parents) return;
    Promise.all(parents.map(async (p) => [p.id, (await api<Settings>(`/users/${p.id}/settings`)) ?? {}] as const)).then((e) => setSettings(Object.fromEntries(e)));
  }, [parents]);
  const row = rows?.find((r) => r.name === name);
  const e = LIVE.find((x) => x.name === name) ?? (row ? fromRow(row) : undefined);
  const loaded = !!parents && parents.every((p) => settings[p.id]);
  const enabled = (id: string) => settings[id]?.experts_enabled ?? ["health"];
  const toggle = async (id: string, on: boolean) => {
    if (!settings[id]) return;
    const next = on ? [...new Set([...enabled(id), name])] : enabled(id).filter((n) => n !== name);
    setSettings((s) => ({ ...s, [id]: { ...s[id], experts_enabled: next } }));
    await api(`/users/${id}/settings`, "PATCH", { experts_enabled: next });
  };

  if (!e) return (
    <div className="mt-8">
      <Link href="/experts" className="inline-flex min-h-9 items-center gap-1 text-[15px] text-muted-foreground hover:text-foreground"><ChevronLeft className="size-4" aria-hidden />All experts</Link>
      <p className="mt-6 text-muted-foreground">{rows === null ? "Reading…" : "There's no expert by that name. It may still be building."}</p>
    </div>
  );
  return (
    <div className="space-y-10 pb-16">
      <Link href="/experts" className="mt-4 inline-flex min-h-9 items-center gap-1 text-[15px] text-muted-foreground hover:text-foreground"><ChevronLeft className="size-4" aria-hidden />All experts</Link>
      <header className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <div>
          <div className="flex items-center gap-3">
            <span className="grid size-12 place-items-center rounded-2xl bg-primary text-primary-foreground shadow-[var(--glow)]"><e.icon className="size-6" strokeWidth={1.75} aria-hidden /></span>
            <Badge variant="secondary" className="gap-1.5"><span className="size-1.5 rounded-full bg-primary" aria-hidden />{e.userMade ? "Made by you" : "Live"}</Badge>
          </div>
          <h1 className="mt-4 font-heading text-[39px] leading-tight sm:text-[49px]">{e.title}</h1>
          <p className="mt-2 max-w-[620px] text-[16px] text-muted-foreground">{e.promise}</p>
          <div className="mt-6 grid gap-6 sm:grid-cols-2">
            <div><p className="text-[13px] font-medium">It may</p><ul className="mt-2 space-y-1.5 text-[15px]">{e.does.map((x) => <li key={x} className="flex gap-2"><span className="mt-2 size-1.5 shrink-0 rounded-full bg-primary" aria-hidden />{x}</li>)}</ul></div>
            {!!e.never.length && <div><p className="text-[13px] font-medium text-destructive">It never</p><ul className="mt-2 space-y-1.5 text-[15px]">{e.never.map((x) => <li key={x} className="flex gap-2"><span className="mt-2 size-1.5 shrink-0 rounded-full bg-destructive" aria-hidden />{x}</li>)}</ul></div>}
          </div>
        </div>
        <Card className="gap-0 self-start rounded-[22px] p-6">
          {e.stat ? <><p className="tnum font-heading text-[49px] leading-none">{e.stat.big}</p><p className="mt-2 text-[13px] text-muted-foreground">{e.stat.label}</p></> : <p className="text-[15px] text-muted-foreground">No test score yet.</p>}
          <div className="mt-5 border-t border-border pt-3">
            {(parents ?? []).map((p) => (
              <label key={p.id} className="flex min-h-11 cursor-pointer items-center justify-between gap-3 text-[15px]">On for {p.name}
                <Switch disabled={!loaded} checked={loaded && enabled(p.id).includes(name)} onCheckedChange={(v) => toggle(p.id, v)} aria-label={`${e.title} for ${p.name}`} />
              </label>
            ))}
          </div>
        </Card>
      </header>

      <div className="grid gap-10 lg:grid-cols-2 lg:gap-14">
        <div className="space-y-10">
          <Block id="proof" title={e.proof?.bars.some((b) => b[1] == null) ? "How it was tested" : "How it compares"}><ProofChart e={e} /></Block>
          <Block id="sources" title="What it learned from"><Sources row={row} /></Block>
        </div>
        <div className="space-y-10 lg:sticky lg:top-6 lg:self-start">
          <Block id="ask" title={`Ask ${e.title}`} note="A live answer, from the same expert Maga uses on her phone."><AskExpert e={e} /></Block>
          <div className={uses ? "" : "hidden"}><Block id="uses" title="Recently asked"><RecentUses name={name} onAny={setUses} /></Block></div>
        </div>
      </div>
    </div>
  );
}
