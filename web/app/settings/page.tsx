"use client";
import { useEffect, useState } from "react";
import { Switch } from "@/components/ui/switch";
import { api, APPS, useParents, type Settings } from "@/lib/maga";
import { PageTitle, ParentTabs } from "../ui";

const VOICES = [["sarvam", "Sarvam, a warm son's voice", "Used every day while we test."], ["elevenlabs", "ElevenLabs", "The most natural voice, for the live demo."]];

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
            <div><h2 className="font-display text-[20px] font-semibold">Voice</h2><p className="text-[13px] text-muted-foreground">Whichever voice speaks, Maga always says it is Maga.</p></div>
            <div className="grid gap-3 sm:grid-cols-2">{VOICES.map(([v, t, d]) => (
              <label key={v} className="choice"><input type="radio" name="voice" checked={(s.voice ?? "sarvam") === v} onChange={() => save({ voice: v }, t)} /><span className="block font-medium">{t}</span><span className="text-[15px] text-muted-foreground">{d}</span></label>
            ))}</div>
          </section>
        </div>
      )}
    </>
  );
}
