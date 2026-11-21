"use client";
import { useEffect, useState } from "react";
import { api, APPS, useParents, type Settings } from "@/lib/maga";
import { Envelopes } from "../ui";

const VOICES = [
  ["sarvam", "Sarvam: a warm son's voice", "Used every day while we test. Speaks Hindi and English."],
  ["elevenlabs", "ElevenLabs: the demo voice", "The most natural voice, for the live demo."],
];

export default function Care() {
  const { parents, parent, setCurrent } = useParents();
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
    <main className="page">
      <h1 className="title">Care settings</h1>
      <p className="lede">How Maga helps each of them, what it may touch, and whose voice they hear. Changes apply on the next thing they ask.</p>
      {parents && <Envelopes parents={parents} current={parent?.id} onPick={setCurrent} />}
      {s && parent && (
        <div className="card" style={{ marginTop: "2rem", display: "grid", gap: "2.25rem" }}>
          <p aria-live="polite" className="saved" style={{ margin: 0, minHeight: "1.5rem" }}>{saved}</p>
          <section>
            <h2 className="h2">How Maga helps {name}</h2>
            <p className="small" style={{ margin: "0 0 0.8rem" }}>{name} can still say &lsquo;तुम ही कर दो&rsquo; to let Maga do one task for them.</p>
            <div className="grid2" role="radiogroup">
              <label className="choice"><input type="radio" name="mode" checked={(s.mode ?? parent.mode) === "instruct"} onChange={() => save({ mode: "instruct" }, "Instruct mode")} /><b>Instruct</b><span>Maga shows {name} where to tap. {name} does the tapping.</span></label>
              <label className="choice"><input type="radio" name="mode" checked={(s.mode ?? parent.mode) === "auto"} onChange={() => save({ mode: "auto" }, "Auto mode")} /><b>Auto</b><span>Maga does it for {name}, and always asks before paying.</span></label>
            </div>
          </section>
          <section>
            <h2 className="h2">Apps Maga may open and tap in</h2>
            <p className="small" style={{ margin: "0 0 0.8rem" }}>In Auto mode, Maga only works inside these. Anything else, it explains instead.</p>
            <div className="toggles">
              {apps.map((pkg) => {
                const on = (s.allowed_apps ?? []).includes(pkg);
                return (
                  <label key={pkg} className="pill"><input type="checkbox" checked={on}
                    onChange={() => save({ allowed_apps: on ? (s.allowed_apps ?? []).filter((x) => x !== pkg) : [...(s.allowed_apps ?? []), pkg] }, `${APPS[pkg] ?? pkg} ${on ? "off" : "on"}`)} />
                    {on ? "✓ " : ""}{APPS[pkg] ?? pkg}</label>
                );
              })}
            </div>
          </section>
          <section>
            <h2 className="h2">Spending limit</h2>
            <p className="small" style={{ margin: "0 0 0.4rem" }}>The most Maga will help {name} spend in one go. Maga asks {name} before every payment, even below this.</p>
            <form onSubmit={(e) => { e.preventDefault(); const v = Number(new FormData(e.currentTarget).get("limit")); if (v >= 0) save({ spend_limit: v }, `limit ₹${v}`); }} style={{ display: "flex", gap: "1rem", alignItems: "end" }}>
              <label className="field" style={{ margin: 0, width: "10rem" }}><span>Rupees</span><input className="input" name="limit" type="number" min={0} step={50} defaultValue={s.spend_limit ?? 500} key={parent.id} /></label>
              <button className="btn ghost">Save limit</button>
            </form>
          </section>
          <section>
            <h2 className="h2">The voice {name} hears</h2>
            <div className="grid2" role="radiogroup" style={{ marginTop: "0.6rem" }}>
              {VOICES.map(([v, t, d]) => (
                <label key={v} className="choice"><input type="radio" name="voice" checked={(s.voice ?? "sarvam") === v} onChange={() => save({ voice: v }, t.split(":")[0])} /><b>{t}</b><span>{d}</span></label>
              ))}
            </div>
            <p className="small" style={{ marginTop: "0.6rem" }}>Whichever voice speaks, Maga always says it is Maga.</p>
          </section>
        </div>
      )}
    </main>
  );
}
