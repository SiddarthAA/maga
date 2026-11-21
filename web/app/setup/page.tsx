"use client";
import { useEffect, useState } from "react";
import QRCode from "qrcode";
import { Check, Plus, X } from "lucide-react";
import { api, useParents, type Parent } from "@/lib/maga";
import { cn } from "@/lib/utils";
import { PageTitle } from "../ui";
import { OnboardingTicks } from "../tasks";

type MedIn = { name: string; dose: string; time: string; food: string; purpose: string };
type PersonIn = { name: string; relation: string; phone: string };
type PlaceIn = { name: string; address: string; aliases: string };
type Pair = { code: string; expires_at?: number; qr_payload: string; placeholder?: boolean };

const STEPS = ["Who", "Language and mode", "Medicines", "Family", "Places", "Pair phone"];
const PAIR = STEPS.length - 1;
const LANGS = [["hi-IN", "हिन्दी", "Hindi"], ["en-IN", "English", "English"], ["kn-IN", "ಕನ್ನಡ", "Kannada"]];
const slug = (s: string) => s.toLowerCase().normalize("NFKD").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "parent";

function Countdown({ until }: { until: number }) {
  const [now, setNow] = useState(() => Date.now() / 1000);
  useEffect(() => { const t = setInterval(() => setNow(Date.now() / 1000), 1000); return () => clearInterval(t); }, []);
  const left = Math.max(0, Math.round(until - now));
  return <span className="tnum">{left > 0 ? `Code works for ${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")} more` : "This code has expired. Make a new one."}</span>;
}

function PairPanel({ id, name }: { id: string; name: string }) {
  const [pair, setPair] = useState<Pair | null>(null);
  const [svg, setSvg] = useState("");
  const [n, setN] = useState(0);
  useEffect(() => {
    api<Pair>(`/users/${id}/pair`, "POST").then((p) => setPair(p ?? { code: "------", qr_payload: `maga://pair?tenant=maga&user=${id}&code=PREVIEW`, placeholder: true }));
  }, [id, n]);
  useEffect(() => { if (pair) QRCode.toString(pair.qr_payload, { type: "svg", margin: 0, errorCorrectionLevel: "M", color: { dark: "#1f2547", light: "#ffffff" } }).then(setSvg); }, [pair]);
  return (
    <section className="hero grid items-center gap-8 p-6 sm:p-10 md:grid-cols-[auto_1fr]" aria-label={`Pair ${name}'s phone`}>
      <div className="mx-auto w-full max-w-[280px] rounded-[18px] bg-card p-5 ring-1 ring-border">
        <div className="aspect-square [&_svg]:size-full" role="img" aria-label="Pairing QR code" dangerouslySetInnerHTML={{ __html: svg }} />
      </div>
      <div>
        <h2 className="font-display text-[31px] font-medium leading-tight sm:text-[39px]">Open Maga on {name}&apos;s phone and scan this.</h2>
        <ol className="mt-5 space-y-2 text-[16px]">
          {[`Unlock ${name}'s phone and open Maga. It opens straight to the scanner.`, "Point the camera at this code.", "Allow the permissions Maga asks for, one at a time."].map((t, i) => (
            <li key={i} className="flex gap-3"><span className="tnum grid size-6 shrink-0 place-items-center rounded-full bg-secondary text-[13px] font-medium">{i + 1}</span>{t}</li>
          ))}
        </ol>
        <div className="mt-6 rounded-xl bg-secondary px-4 py-3">
          <p className="text-[13px] text-muted-foreground">Or type this code</p>
          <p className="font-mono text-[39px] font-medium leading-tight tracking-[0.18em]">{pair?.code ?? "······"}</p>
          <p className="text-[13px] text-muted-foreground">{pair?.expires_at ? <Countdown until={pair.expires_at} /> : pair?.placeholder ? "Pairing is off in the backend, so this is only a preview." : "Making a code…"}</p>
        </div>
        <button className="btn-quiet mt-4" onClick={() => setN(n + 1)}>Make a new code</button>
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
  const [places, setPlaces] = useState<PlaceIn[]>([{ name: "", address: "", aliases: "" }]);
  const [paired, setPaired] = useState<{ id: string; name: string; direct?: boolean } | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const who = name.trim() || "them";

  const finish = async () => {
    setSaving(true); setError("");
    const id = slug(name);
    const ok = parents?.some((p) => p.id === id) || (await api<Parent>("/users", "POST", { id, name, role: "elder", lang, mode, household: "home" }));
    if (!ok) { setSaving(false); setError("Couldn't save. Check that the backend is running, then try again."); return; }
    await api(`/users/${id}/settings`, "PATCH", { mode });
    await Promise.all([
      ...meds.filter((m) => m.name.trim()).map((m) => api(`/users/${id}/profile/medications`, "POST", { name: m.name, dose: m.dose, times: [m.time], food: m.food, purpose: m.purpose })),
      ...people.filter((p) => p.name.trim()).map((p) => api(`/users/${id}/people`, "POST", p)),
      // places are optional; the route may not exist yet on an older backend, which just skips them
      ...places.filter((p) => p.name.trim()).map((p) => api(`/users/${id}/profile/places`, "POST", { name: p.name, address: p.address, aliases: p.aliases.split(",").map((a) => a.trim()).filter(Boolean) })),
    ]);
    setSaving(false); setPaired({ id, name }); setStep(PAIR);
  };

  return (
    <>
      {paired?.direct ? <PageTitle title={`Pairing ${paired.name}'s phone`} lede={`${paired.name} is already set up. One scan connects the phone.`} /> : <>
      <PageTitle title="Set up a parent" lede="A few short steps, then one scan on their phone. You can change everything later." />
      <ol className="mb-6 grid grid-cols-6 gap-2" aria-label="Steps">
        {STEPS.map((s, i) => (
          <li key={s} aria-current={i === step ? "step" : undefined} className="min-w-0">
            <div className={cn("h-1 rounded-full", i <= step ? "bg-highlight" : "bg-border")} />
            <div className={cn("mt-2 flex items-center gap-1.5 text-[13px]", i === step ? "font-medium text-foreground" : "text-muted-foreground")}>
              <span className={cn("tnum grid size-5 shrink-0 place-items-center rounded-full text-[11px]", i < step ? "bg-good-dot text-white" : i === step ? "bg-foreground text-background" : "ring-1 ring-border")}>{i < step ? <Check className="size-3" /> : i + 1}</span>
              <span className="hidden truncate sm:inline">{s}</span>
            </div>
          </li>
        ))}
      </ol></>}
      {step === 0 && !paired && !!parents?.length && (
        <p className="mb-4 text-[15px] text-muted-foreground">Already set up: {parents.map((p, i) => (
          <span key={p.id}>{i > 0 && ", "}<button className="font-medium text-foreground underline decoration-border underline-offset-4 hover:decoration-foreground" onClick={() => { setPaired({ id: p.id, name: p.name, direct: true }); setStep(PAIR); }}>pair {p.name}&apos;s phone</button></span>
        ))}.</p>
      )}
      {step < PAIR && (
        <form className="panel p-6 sm:p-8" onSubmit={(e) => { e.preventDefault(); if (step === PAIR - 1) finish(); else setStep(step + 1); }}>
          {step === 0 && <div className="max-w-[420px]">
            <h2 className="font-display text-[25px] font-semibold">What does the family call them?</h2>
            <p className="mt-1 text-muted-foreground">Maga uses this name when it talks to you about them.</p>
            <label className="field mt-5"><span>Name</span><input className="input" autoFocus required value={name} onChange={(e) => setName(e.target.value)} placeholder="Nani" /></label>
          </div>}
          {step === 1 && <div className="space-y-6">
            <div><h2 className="font-display text-[25px] font-semibold">Which language should Maga speak with {who}?</h2>
              <div className="mt-4 grid gap-3 sm:grid-cols-3">{LANGS.map(([v, native, en]) => <label key={v} className="choice"><input type="radio" name="lang" checked={lang === v} onChange={() => setLang(v)} /><span className="block text-[20px] font-medium">{native}</span><span className="text-[13px] text-muted-foreground">{en}</span></label>)}</div></div>
            <div><h2 className="font-display text-[25px] font-semibold">How should Maga help?</h2>
              <div className="mt-4 grid gap-3 sm:grid-cols-2">
                <label className="choice"><input type="radio" name="mode" checked={mode === "instruct"} onChange={() => setMode("instruct")} /><span className="block font-medium">Instruct</span><span className="text-[15px] text-muted-foreground">Maga shows {who} where to tap. They do the tapping.</span></label>
                <label className="choice"><input type="radio" name="mode" checked={mode === "auto"} onChange={() => setMode("auto")} /><span className="block font-medium">Auto</span><span className="text-[15px] text-muted-foreground">Maga does it for {who}, and always asks before paying.</span></label>
              </div></div>
          </div>}
          {step === 2 && <div>
            <h2 className="font-display text-[25px] font-semibold">Which medicines does {who} take?</h2>
            <p className="mt-1 text-muted-foreground">Maga reminds at these times, asks again after 10 minutes, and tells you at 30.</p>
            <div className="mt-5 space-y-3">{meds.map((m, i) => (
              <div key={i} className="grid grid-cols-2 items-end gap-3 sm:grid-cols-[1.4fr_.8fr_.8fr_1.2fr_auto]">
                {(["name", "dose", "time", "purpose"] as const).map((k) => (
                  <label key={k} className="field"><span>{{ name: "Medicine", dose: "Dose", time: "Time", purpose: "What it's for" }[k]}</span>
                    <input className="input" type={k === "time" ? "time" : "text"} value={m[k]} placeholder={{ name: "Metformin", dose: "500 mg", time: "", purpose: "Diabetes" }[k]} onChange={(e) => setMeds(meds.map((x, j) => (j === i ? { ...x, [k]: e.target.value } : x)))} /></label>
                ))}
                <button type="button" className="grid size-11 place-items-center rounded-xl text-muted-foreground hover:bg-secondary" aria-label="Remove medicine" onClick={() => setMeds(meds.filter((_, j) => j !== i))}><X className="size-4" /></button>
              </div>))}</div>
            <button type="button" className="btn-quiet mt-4" onClick={() => setMeds([...meds, { name: "", dose: "", time: "21:00", food: "after dinner", purpose: "" }])}><Plus className="size-4" />Add a medicine</button>
          </div>}
          {step === 3 && <div>
            <h2 className="font-display text-[25px] font-semibold">Who should Maga know about?</h2>
            <p className="mt-1 text-muted-foreground">So that &lsquo;call my son&rsquo; reaches the right person.</p>
            <div className="mt-5 space-y-3">{people.map((p, i) => (
              <div key={i} className="grid grid-cols-2 items-end gap-3 sm:grid-cols-[1.2fr_1fr_1.2fr_auto]">
                {(["name", "relation", "phone"] as const).map((k) => (
                  <label key={k} className="field"><span>{{ name: "Name", relation: `Who they are to ${who}`, phone: "Phone" }[k]}</span>
                    <input className="input" type={k === "phone" ? "tel" : "text"} value={p[k]} placeholder={{ name: "Priya", relation: "Granddaughter", phone: "+91 98450 11223" }[k]} onChange={(e) => setPeople(people.map((x, j) => (j === i ? { ...x, [k]: e.target.value } : x)))} /></label>
                ))}
                <button type="button" className="grid size-11 place-items-center rounded-xl text-muted-foreground hover:bg-secondary" aria-label="Remove person" onClick={() => setPeople(people.filter((_, j) => j !== i))}><X className="size-4" /></button>
              </div>))}</div>
            <button type="button" className="btn-quiet mt-4" onClick={() => setPeople([...people, { name: "", relation: "", phone: "" }])}><Plus className="size-4" />Add a person</button>
          </div>}
          {step === 4 && <div>
            <h2 className="font-display text-[25px] font-semibold">Where does {who} go? <span className="font-sans text-[15px] font-normal text-muted-foreground">Optional</span></h2>
            <p className="mt-1 text-muted-foreground">So that &lsquo;take me to the temple&rsquo; or &lsquo;book a cab to the doctor&rsquo; knows where to go.</p>
            <div className="mt-5 space-y-3">{places.map((p, i) => (
              <div key={i} className="grid grid-cols-2 items-end gap-3 sm:grid-cols-[1fr_1.6fr_1fr_auto]">
                {(["name", "address", "aliases"] as const).map((k) => (
                  <label key={k} className="field"><span>{{ name: "Place", address: "Address", aliases: "Also called" }[k]}</span>
                    <input className="input" value={p[k]} placeholder={{ name: "Temple", address: "Hanuman Mandir, 4th Cross, Jayanagar", aliases: "mandir, मंदिर" }[k]} onChange={(e) => setPlaces(places.map((x, j) => (j === i ? { ...x, [k]: e.target.value } : x)))} /></label>
                ))}
                <button type="button" className="grid size-11 place-items-center rounded-xl text-muted-foreground hover:bg-secondary" aria-label="Remove place" onClick={() => setPlaces(places.filter((_, j) => j !== i))}><X className="size-4" /></button>
              </div>))}</div>
            <button type="button" className="btn-quiet mt-4" onClick={() => setPlaces([...places, { name: "", address: "", aliases: "" }])}><Plus className="size-4" />Add a place</button>
          </div>}
          {error && <p role="alert" className="mt-4 text-bad">{error}</p>}
          <div className="mt-8 flex flex-wrap items-center gap-3 border-t border-border pt-5">
            <button className="btn-primary" disabled={(step === 0 && !name.trim()) || saving}>{step === PAIR - 1 ? (saving ? "Saving…" : `Save and pair ${who}'s phone`) : "Continue"}</button>
            {step > 0 && <button type="button" className="btn-quiet" onClick={() => setStep(step - 1)}>Back</button>}
          </div>
        </form>
      )}
      {step === PAIR && paired && <>
        <PairPanel id={paired.id} name={paired.name} />
        {parents?.find((p) => p.id === paired.id) && <div className="mt-6"><OnboardingTicks p={parents.find((p) => p.id === paired.id)!} /></div>}
        <button className="btn-quiet mt-4" onClick={() => { setPaired(null); setStep(0); setName(""); }}>Set up someone else</button>
      </>}
    </>
  );
}
