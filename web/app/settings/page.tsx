"use client";
import { useEffect, useState } from "react";
import { Switch } from "@/components/ui/switch";
import { api, APPS, useParents, type Settings } from "@/lib/maga";
import { PageTitle, ParentTabs } from "../ui";

const VOICES = [["son", "Son", "as your son would, in a warm male voice"], ["daughter", "Daughter", "as a daughter would, in a warm female voice"]] as const;

export default function SettingsPage() {
  const { parent } = useParents();
  const [s, setS] = useState<Settings | null>(null);
  const [saved, setSaved] = useState("");
  useEffect(() => { if (parent) api<Settings>(`/users/${parent.id}/settings`).then((x) => setS(x ?? {})); }, [parent]);
  const save = async (patch: Settings, what: string) => {
    if (!parent) return;
    setS((x) => ({ ...x, ...patch }));
    const ok = await api(`/users/${parent.id}/settings`, "PATCH", patch);
    if (patch.mode) await api(`/users/${parent.id}`, "PATCH", { mode: patch.mode });
    setSaved(ok ? `Saved: ${what}` : "Couldn't save. Check that the backend is running.");
  };
  const name = parent?.name ?? "";
  const apps = [...new Set([...Object.keys(APPS), ...(s?.allowed_apps ?? [])])];
  return (
    <>
      <PageTitle title="Settings" lede="How Maga helps each parent, what it may touch, and the voice they hear. Changes apply to the next thing they ask."><ParentTabs /></PageTitle>
      <p aria-live="polite" className="mb-3 min-h-6 text-[13px] font-medium text-good">{saved}</p>
      {s && parent && (
        <div className="panel divide-y divide-border">
          <section className="grid gap-4 p-5 sm:grid-cols-[240px_1fr] sm:p-6">
            <div><h2 className="font-display text-[20px] font-semibold">How Maga helps</h2><p className="text-[13px] text-muted-foreground">{name} can still say &lsquo;तुम ही कर दो&rsquo; to hand Maga one task.</p></div>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="choice"><input type="radio" name="mode" checked={(s.mode ?? parent.mode) === "instruct"} onChange={() => save({ mode: "instruct" }, "Instruct mode")} /><span className="block font-medium">Instruct</span><span className="text-[15px] text-muted-foreground">Maga shows {name} where to tap.</span></label>
              <label className="choice"><input type="radio" name="mode" checked={(s.mode ?? parent.mode) === "auto"} onChange={() => save({ mode: "auto" }, "Auto mode")} /><span className="block font-medium">Auto</span><span className="text-[15px] text-muted-foreground">Maga does it, and always asks before paying.</span></label>
            </div>
          </section>
          <section className="grid gap-4 p-5 sm:grid-cols-[240px_1fr] sm:p-6">
            <div><h2 className="font-display text-[20px] font-semibold">Apps Maga may use</h2><p className="text-[13px] text-muted-foreground">In Auto mode, Maga only works inside these.</p></div>
            <ul className="grid gap-x-6 sm:grid-cols-2">{apps.map((pkg) => {
              const on = (s.allowed_apps ?? []).includes(pkg);
              return <li key={pkg}><label className="flex min-h-11 cursor-pointer items-center justify-between gap-3 border-b border-border py-1">{APPS[pkg] ?? pkg}
                <Switch checked={on} onCheckedChange={() => save({ allowed_apps: on ? (s.allowed_apps ?? []).filter((x) => x !== pkg) : [...(s.allowed_apps ?? []), pkg] }, `${APPS[pkg] ?? pkg} ${on ? "off" : "on"}`)} /></label></li>;
            })}</ul>
          </section>
          <section className="grid gap-4 p-5 sm:grid-cols-[240px_1fr] sm:p-6">
            <div><h2 className="font-display text-[20px] font-semibold">Spending limit</h2><p className="text-[13px] text-muted-foreground">Maga asks {name} before every payment, even below this.</p></div>
            <form className="flex items-end gap-3" onSubmit={(e) => { e.preventDefault(); const v = Number(new FormData(e.currentTarget).get("limit")); if (v >= 0) save({ spend_limit: v }, `limit ₹${v}`); }}>
              <label className="field w-40"><span>Rupees per payment</span><input className="input tnum" name="limit" type="number" min={0} step={50} defaultValue={s.spend_limit ?? 500} key={parent.id} /></label>
              <button className="btn-quiet">Save limit</button>
            </form>
          </section>
          <section className="grid gap-4 p-5 sm:grid-cols-[240px_1fr] sm:p-6">
            <div><h2 className="font-display text-[20px] font-semibold">Maga&rsquo;s voice</h2><p className="text-[13px] text-muted-foreground">Applies from Maga&rsquo;s next sentence. Whichever voice speaks, Maga always says it is Maga.</p></div>
            <div>
              <div role="radiogroup" aria-label="Maga's voice" className="inline-flex rounded-full bg-secondary p-1">
                {VOICES.map(([v, label]) => {
                  const on = (s.maga_voice ?? "son") === v;
                  return <button key={v} role="radio" aria-checked={on} onClick={() => !on && save({ maga_voice: v }, `${label.toLowerCase()}'s voice`)}
                    className={`min-h-10 rounded-full px-6 text-[15px] transition-colors ${on ? "bg-card font-medium shadow-[0_1px_2px_rgba(31,37,71,.08)] ring-1 ring-border" : "text-muted-foreground hover:text-foreground"}`}>{label}</button>;
                })}
              </div>
              <p className="mt-3 text-[15px] text-muted-foreground">Maga speaks to {name} {VOICES.find(([v]) => v === (s.maga_voice ?? "son"))![2]}.</p>
            </div>
          </section>
        </div>
      )}
    </>
  );
}
