"use client";
import { useEffect, useState } from "react";
import QRCode from "qrcode";
import { api, useParents, type Parent } from "@/lib/maga";

type MedIn = { name: string; dose: string; time: string; food: string; purpose: string };
type PersonIn = { name: string; relation: string; phone: string };
type Pair = { code: string; expires_at?: number; qr_payload: string; placeholder?: boolean };

const STEPS = ["Name", "Language", "Mode", "Medicines", "Family", "Pair"];
const LANGS = [["hi-IN", "Hindi", "हिन्दी"], ["en-IN", "English", "English"], ["kn-IN", "Kannada", "ಕನ್ನಡ"]];
const slug = (s: string) => s.toLowerCase().normalize("NFKD").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "parent";

function PairCard({ id, name }: { id: string; name: string }) {
  const [pair, setPair] = useState<Pair | null>(null);
  const [svg, setSvg] = useState("");
  useEffect(() => {
    api<Pair>(`/users/${id}/pair`, "POST").then((p) =>
      setPair(p ?? { code: "PREVIEW", qr_payload: `maga://pair?tenant=maga&user=${id}&code=PREVIEW`, placeholder: true }));
  }, [id]);
  useEffect(() => {
    if (pair) QRCode.toString(pair.qr_payload, { type: "svg", margin: 0, errorCorrectionLevel: "M", color: { dark: "#1c3566", light: "#ffffff" } }).then(setSvg);
  }, [pair]);
  return (
    <section className="tag" aria-label={`Pairing card for ${name}`}>
      <div className="qr" role="img" aria-label="Pairing QR code" dangerouslySetInnerHTML={{ __html: svg }} />
      <div>
        <p className="say">Scan this once on {name}&apos;s phone.</p>
        <p style={{ margin: 0 }}>After that, Maga knows it&apos;s {name}, which language to speak and how to help.</p>
        <ol>
          <li>Open Maga on {name}&apos;s phone.</li>
          <li>Tap <strong>I have a family code</strong> and point the camera here.</li>
          <li>Say yes to the permissions Maga asks for, one at a time.</li>
        </ol>
        <p className="small" style={{ marginTop: "1rem" }}>Or type the code: <span className="code">{pair?.code ?? "……"}</span>
          {pair?.expires_at ? <> (valid until {new Date(pair.expires_at * 1000).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })})</> : null}</p>
        {pair?.placeholder && <p className="note">Preview code: pairing isn&apos;t switched on in the backend yet, so this one won&apos;t pair a phone.</p>}
      </div>
    </section>
  );
}

export default function Setup() {
  const { parents } = useParents();
  const [step, setStep] = useState(0);
  const [name, setName] = useState("");
  const [lang, setLang] = useState("hi-IN");
  const [mode, setMode] = useState<"instruct" | "auto">("instruct");
  const [meds, setMeds] = useState<MedIn[]>([{ name: "", dose: "", time: "08:00", food: "after breakfast", purpose: "" }]);
  const [people, setPeople] = useState<PersonIn[]>([{ name: "Siddarth", relation: "son", phone: "" }]);
  const [paired, setPaired] = useState<{ id: string; name: string } | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  const finish = async () => {
    setSaving(true); setError("");
    const id = slug(name);
    const exists = parents?.some((p) => p.id === id);
    const u = exists ? true : await api<Parent>("/users", "POST", { id, name, role: "elder", lang, mode, household: "home" });
    if (!u) { setSaving(false); setError("Couldn't save the parent. Check that the backend is running, then try again."); return; }
    await api(`/users/${id}/settings`, "PATCH", { mode });
    await Promise.all([
      ...meds.filter((m) => m.name.trim()).map((m) => api(`/users/${id}/profile/medications`, "POST", { name: m.name, dose: m.dose, times: [m.time], food: m.food, purpose: m.purpose })),
      ...people.filter((p) => p.name.trim()).map((p) => api(`/users/${id}/people`, "POST", p)),
    ]);
    setSaving(false); setPaired({ id, name }); setStep(5);
  };

  const who = name.trim() || "her";
  const next = <button className="btn" type="submit" disabled={step === 0 && !name.trim()}>Next</button>;
  const back = step > 0 && <button type="button" className="link" onClick={() => setStep(step - 1)}>Back</button>;

  return (
    <main className="page">
      <h1 className="title">Set up a parent</h1>
      <p className="lede">Five short questions, then one scan on their phone. You can change everything later.</p>
      {parents && parents.length > 0 && step === 0 && !paired && (
        <p className="small" style={{ marginTop: "1rem" }}>Already set up: {parents.map((p, i) => (
          <span key={p.id}>{i > 0 && ", "}<button className="link" onClick={() => { setPaired({ id: p.id, name: p.name }); setStep(5); }}>show {p.name}&apos;s pairing card</button></span>
        ))}.</p>
      )}
      <ol className="steps" aria-label="Steps">
        {STEPS.map((s, i) => <li key={s} className={i < step ? "done" : i === step ? "now" : ""} aria-current={i === step ? "step" : undefined}>{s}</li>)}
      </ol>

      {step < 5 && (
        <form className="card" onSubmit={(e) => { e.preventDefault(); if (step === 4) finish(); else setStep(step + 1); }}>
          {step === 0 && <>
            <p className="ask">What does the family call her or him?</p>
            <p className="small">Maga uses this name when it talks about them to you, like Amma, Appa or Nani.</p>
            <label className="field" style={{ maxWidth: "24rem", marginTop: "1rem" }}><span>Name</span>
              <input className="input" autoFocus value={name} onChange={(e) => setName(e.target.value)} placeholder="Nani" /></label>
          </>}
          {step === 1 && <>
            <p className="ask">Which language should Maga speak with {who}?</p>
            <p className="small">Maga also follows along if they switch languages mid-sentence.</p>
            <div className="grid2" style={{ marginTop: "1rem" }}>
              {LANGS.map(([v, en, native]) => (
                <label key={v} className="choice"><input type="radio" name="lang" checked={lang === v} onChange={() => setLang(v)} /><b>{native}</b><span>{en}</span></label>
              ))}
            </div>
          </>}
          {step === 2 && <>
            <p className="ask">How should Maga help {who} on the phone?</p>
            <div className="grid2" style={{ marginTop: "1rem" }}>
              <label className="choice"><input type="radio" name="mode" checked={mode === "instruct"} onChange={() => setMode("instruct")} /><b>Instruct</b><span>Maga shows {who} where to tap, step by step. {who} does the tapping.</span></label>
              <label className="choice"><input type="radio" name="mode" checked={mode === "auto"} onChange={() => setMode("auto")} /><b>Auto</b><span>Maga does it for {who}, and always asks before paying, sending money or deleting.</span></label>
            </div>
          </>}
          {step === 3 && <>
            <p className="ask">Which medicines does {who} take?</p>
            <p className="small">Maga reminds {who} at these times, asks again after ten minutes, and tells you at thirty.</p>
            <div className="rows">
              {meds.map((m, i) => (
                <div className="rowline" key={i}>
                  {(["name", "dose", "time", "purpose"] as const).map((k) => (
                    <label className="field" key={k} style={{ margin: 0 }}><span>{{ name: "Medicine", dose: "Dose", time: "Time", purpose: "What it's for" }[k]}</span>
                      <input className="input" type={k === "time" ? "time" : "text"} value={m[k]} placeholder={{ name: "Metformin", dose: "500 mg", time: "", purpose: "diabetes" }[k]}
                        onChange={(e) => setMeds(meds.map((x, j) => (j === i ? { ...x, [k]: e.target.value } : x)))} /></label>
                  ))}
                  <button type="button" className="link danger" onClick={() => setMeds(meds.filter((_, j) => j !== i))}>Remove</button>
                </div>
              ))}
            </div>
            <button type="button" className="btn ghost" onClick={() => setMeds([...meds, { name: "", dose: "", time: "21:00", food: "after dinner", purpose: "" }])}>Add a medicine</button>
          </>}
          {step === 4 && <>
            <p className="ask">Who should Maga know about?</p>
            <p className="small">So that &lsquo;call my son&rsquo; or &lsquo;Pinky ko phone lagao&rsquo; reaches the right person.</p>
            <div className="rows">
              {people.map((p, i) => (
                <div className="rowline people" key={i}>
                  {(["name", "relation", "phone"] as const).map((k) => (
                    <label className="field" key={k} style={{ margin: 0 }}><span>{{ name: "Name", relation: "Who they are to " + who, phone: "Phone" }[k]}</span>
                      <input className="input" type={k === "phone" ? "tel" : "text"} value={p[k]} placeholder={{ name: "Priya", relation: "granddaughter", phone: "+91 98450 11223" }[k]}
                        onChange={(e) => setPeople(people.map((x, j) => (j === i ? { ...x, [k]: e.target.value } : x)))} /></label>
                  ))}
                  <button type="button" className="link danger" onClick={() => setPeople(people.filter((_, j) => j !== i))}>Remove</button>
                </div>
              ))}
            </div>
            <button type="button" className="btn ghost" onClick={() => setPeople([...people, { name: "", relation: "", phone: "" }])}>Add a person</button>
          </>}
          {error && <p className="never" role="alert">{error}</p>}
          <div className="actions">{step === 4 ? <button className="btn" disabled={saving}>{saving ? "Saving…" : `Save and make ${who}'s pairing card`}</button> : next}{back}</div>
        </form>
      )}
      {step === 5 && paired && <>
        <PairCard id={paired.id} name={paired.name} />
        <p className="actions"><button className="link" onClick={() => { setPaired(null); setStep(0); setName(""); }}>Set up someone else</button></p>
      </>}
    </main>
  );
}
