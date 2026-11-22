"use client";
import { useEffect, useState, type ReactNode } from "react";
import Link from "next/link";
import { Check } from "lucide-react";
import { Switch } from "@/components/ui/switch";
import { api, APPS, normOnboarding, pronoun, useParents, type OnboardStep, type Parent, type Settings } from "@/lib/maga";
import { cn } from "@/lib/utils";
import { PageTitle } from "../ui";

const VOICES = [["son", "Son", "George", "as a son would, in a warm male voice"], ["daughter", "Daughter", "Alice", "as a daughter would, in a warm female voice"]] as const;

function Section({ title, note, children }: { title: string; note?: ReactNode; children: ReactNode }) {
  return (
    <section className="hover-glow grid gap-4 rounded-[24px] border border-border bg-card px-6 py-6 md:grid-cols-[15rem_minmax(0,1fr)] md:gap-10 md:px-8">
      <div><h2 className="font-display text-[26px] leading-tight">{title}</h2>{note && <p className="mt-1 text-[13px] text-muted-foreground">{note}</p>}</div>
      <div className="min-w-0">{children}</div>
    </section>
  );
}

export default function SettingsPage() {
  const { parent } = useParents();
  const [s, setS] = useState<Settings | null>(null);
  const [steps, setSteps] = useState<OnboardStep[] | null>(null);
  const [family, setFamily] = useState<Parent[]>([]);
  const [saved, setSaved] = useState("");
  useEffect(() => {
    if (!parent) return;
    api<Settings>(`/users/${parent.id}/settings`).then((x) => setS(x ?? {}));
    api<unknown>(`/users/${parent.id}/onboarding`).then((x) => setSteps(normOnboarding(x)));
  }, [parent]);
  useEffect(() => { api<Parent[]>("/users?role=guardian").then((g) => setFamily(g ?? [])); }, []);
  const save = async (patch: Settings, what: string) => {
    if (!parent) return;
    setS((x) => ({ ...x, ...patch }));
    const ok = await api(`/users/${parent.id}/settings`, "PATCH", patch);
    if (patch.mode) await api(`/users/${parent.id}`, "PATCH", { mode: patch.mode });
    setSaved(ok ? `Saved: ${what}` : "Couldn't save. Check that the backend is running.");
    return !!ok;
  };
  const [modeMsg, setModeMsg] = useState<"" | "saved" | "error">("");
  const setMode = async (m: "instruct" | "auto") => { setModeMsg(""); setModeMsg((await save({ mode: m }, m === "auto" ? "do it for them" : "show where to tap")) ? "saved" : "error"); };
  const name = parent?.name ?? "";
  const p = parent ? pronoun(parent, s ?? undefined) : null;
  const apps = [...new Set([...Object.keys(APPS), ...(s?.allowed_apps ?? [])])];
  const mode = s?.mode ?? parent?.mode;
  // the app reports setup steps only once it has paired, so any reported step means the phone is paired
  const paired = !!steps?.some((x) => x.done);
  const voice = VOICES.find(([v]) => v === (s?.maga_voice ?? "son"))!;

  return (
    <div className="max-w-[960px] space-y-4 pb-10">
      <PageTitle title="Settings" lede={`How Maga helps ${name || "each parent"}. Changes apply to the next thing ${p?.she ?? "they"} asks.`} />
      <p aria-live="polite" className="-mt-4 mb-4 min-h-6 text-[13px] font-medium text-good">{saved}</p>
      {s && parent && p && <>
        <Section title={`${p.Her} phone`} note={paired ? undefined : `Pair ${name}'s phone to finish setting up.`}>
          <p className="flex items-center gap-2 text-[16px]"><span className={cn("dot", paired ? "bg-good-dot" : "bg-highlight")} />{paired ? "Paired with Maga" : "Not paired yet"}</p>
          {!!steps?.length && <ul className="mt-4 grid gap-x-8 sm:grid-cols-2">{steps.map((x) => (
            <li key={x.key} className="flex min-h-11 items-center justify-between gap-3 border-b border-border text-[15px]">
              {x.label}
              {x.done ? <span className="inline-flex items-center gap-1 text-good"><Check className="size-4" aria-hidden />Done</span> : <span className="text-muted-foreground">Not yet</span>}
            </li>
          ))}</ul>}
          {!paired && <Link href="/setup" className="btn-quiet mt-4">Pair {name}&apos;s phone</Link>}
        </Section>

        <Section title="Maga's voice" note="Applies from Maga's next sentence. Whichever voice speaks, Maga always says it is Maga.">
          <div role="radiogroup" aria-label="Maga's voice" className="inline-flex rounded-full bg-secondary p-1">
            {VOICES.map(([v, label, who]) => {
              const on = voice[0] === v;
              return <button key={v} role="radio" aria-checked={on} onClick={() => !on && save({ maga_voice: v }, `${who}'s voice`)}
                className={cn("min-h-10 rounded-full px-5 text-[15px] transition-colors", on ? "bg-card font-medium shadow-[0_1px_2px_rgba(31,37,71,.08)] ring-1 ring-border" : "text-muted-foreground hover:text-foreground")}>{label} <span className="text-muted-foreground">({who})</span></button>;
            })}
          </div>
          <p className="mt-3 text-[15px] text-muted-foreground">Maga speaks to {name} in {voice[2]}&apos;s voice, {voice[3]}.</p>
        </Section>

        <Section title="What Maga may open" note={`${name} can always say 'तुम ही कर दो' to hand Maga one task.`}>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="choice"><input type="radio" name="mode" checked={mode === "instruct"} onChange={() => setMode("instruct")} /><span className="block font-medium">Show {p.him} where to tap</span><span className="text-[15px] text-muted-foreground">Maga points, {name} taps.</span></label>
            <label className="choice"><input type="radio" name="mode" checked={mode === "auto"} onChange={() => setMode("auto")} /><span className="block font-medium">Do it for {p.him}</span><span className="text-[15px] text-muted-foreground">Maga taps for {p.him}, and always asks before paying.</span></label>
          </div>
          <p className="mt-2 flex flex-wrap items-center gap-x-3 text-[13px] text-muted-foreground" aria-live="polite">
            Rides and tasks you send always run for {p.him}.
            {modeMsg === "saved" && <span className="inline-flex items-center gap-1 font-medium text-good"><Check className="size-3.5" aria-hidden />Saved</span>}
            {modeMsg === "error" && <span className="font-medium text-bad">Couldn&apos;t save. Try again.</span>}
          </p>
          <ul className="mt-6 grid gap-x-8 sm:grid-cols-2">{apps.map((pkg) => {
            const on = (s.allowed_apps ?? []).includes(pkg);
            const label = APPS[pkg] ?? "Another app";
            return <li key={pkg}><label className="flex min-h-11 cursor-pointer items-center justify-between gap-3 border-b border-border text-[15px]">{label}
              <Switch checked={on} onCheckedChange={() => save({ allowed_apps: on ? (s.allowed_apps ?? []).filter((x) => x !== pkg) : [...(s.allowed_apps ?? []), pkg] }, `${label} ${on ? "off" : "on"}`)} /></label></li>;
          })}</ul>
        </Section>

        <Section title="Spending limit" note={`Maga asks ${name} before every payment, even below this.`}>
          <form className="flex items-end gap-3" onSubmit={(e) => { e.preventDefault(); const v = Number(new FormData(e.currentTarget).get("limit")); if (v >= 0) save({ spend_limit: v }, `limit ₹${v}`); }}>
            <label className="field w-44"><span>Rupees per payment</span><input className="input tnum" name="limit" type="number" min={0} step={50} defaultValue={s.spend_limit ?? 500} key={parent.id} /></label>
            <button className="btn-quiet">Save limit</button>
          </form>
        </Section>

        <Section title="Family" note="Who hears from Maga when something needs attention.">
          {family.length ? <ul>{family.map((g) => (
            <li key={g.id} className="flex min-h-11 items-center justify-between gap-3 border-b border-border text-[15px]"><span className="font-medium">{g.name}</span><span className="text-muted-foreground">Gets every alert</span></li>
          ))}</ul> : <p className="text-muted-foreground">No one gets alerts yet.</p>}
        </Section>

        <Section title="Set up another parent" note="Add their medicines and family, then pair their phone.">
          <Link href="/setup" className="btn-quiet">Set up another parent</Link>
        </Section>
      </>}
    </div>
  );
}
