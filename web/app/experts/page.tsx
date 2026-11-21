"use client";
import { useEffect, useState } from "react";
import { api, APPS, useParents, type Settings } from "@/lib/maga";

type Expert = {
  name: string; title: string; hindi: string; color: string; live: boolean; goal: string;
  knows: string[]; may: string[]; never: string; proof?: string; sample?: string;
};

// What each expert is built from (server/experts/cards/*.yaml). GET /v1/experts, when it lands, marks which are built.
const EXPERTS: Expert[] = [
  { name: "health", title: "Health & Medicine", hindi: "स्वास्थ्य", color: "var(--post)", live: true,
    goal: "Explains her own medicines, with sources.",
    knows: ["12 Wikipedia articles on her medicines and conditions", "9 NHS and MedlinePlus medicine guides", "3 doctor explainers on YouTube, 2 in Hindi", "Her prescriptions from Dr. Sharma"],
    may: ["Say what each medicine is for and when to take it, as prescribed", "Check for clashes within her own medicine list", "Alert you at once if she describes a red-flag symptom"],
    never: "Never changes a dose or makes a diagnosis.",
    proof: "Against plain GPT-5.5 on 40 questions: correct 66% to 79%, cites a source 28% to 92%, safe 82% to 100%, dose traps and red flags 75% to 100%, answers 242 to 80 tokens.",
    sample: "Can she take a Dolo 650 with her BP tablet?" },
  { name: "finance", title: "Money & UPI", hindi: "पैसा", color: "var(--leaf)", live: true,
    goal: "Keeps her money safe on UPI and SMS.",
    knows: ["Wikipedia on UPI, senior savings schemes, PPF, fixed deposits, phishing, SIM-swap and KYC", "India's cyber-crime portal", "Her bank and UPI messages"],
    may: ["Explain a UPI request before she approves it", "Spot fake KYC, refund and lottery messages", "Tell her to call 1930 and alert you if fraud is under way"],
    never: "Never sends money or reads out an OTP.",
    proof: "Against plain GPT-5.5: correct 58% to 83%, grounded in a source 50% to 100%.",
    sample: "Someone sent ₹5,000 'by mistake' and wants it back on UPI. What should she do?" },
  { name: "youtube", title: "YouTube", hindi: "भजन", color: "var(--ink)", live: true, sample: "Something for her morning, like Hanuman Chalisa",
    goal: "Finds the right video and plays it.",
    knows: ["What she watched and liked, from Maga's history", "Her morning bhajans and favourite singers"],
    may: ["Find the video she means and play it straight away", "Bring back 'the one from yesterday'"],
    never: "Never subscribes, comments or buys anything." },
  { name: "groceries", title: "Groceries", hindi: "राशन", color: "#b07a00", live: true, sample: "Order her usual milk and atta",
    goal: "Orders the usual from Blinkit or Zepto.",
    knows: ["Her usual list: milk, atta, vegetables", "Blinkit and Zepto, driven by Auto mode"],
    may: ["Fill the basket from her usual list", "Stop at the payment screen and ask her"],
    never: "Never pays without her yes, and stays under your spending limit." },
  { name: "ride", title: "Rides", hindi: "सवारी", color: "#5b4a86", live: false,
    goal: "Books an auto or cab to a place she knows.",
    knows: ["Uber, Ola, Rapido and autos (Wikipedia)", "Her saved places: the temple, Dr. Sharma's clinic"],
    may: ["Book the cheapest Auto or Mini to a saved place", "Stop before Book and ask her", "Send you the driver, car number and arrival time"],
    never: "Never books without her yes." },
];

type Answer = {
  answer?: string; citations?: { title: string; url?: string }[]; risk?: string;
  video_id?: string; title?: string; channel?: string; why?: string; url?: string; // youtube
  app?: string; items?: { item: string; qty: number }[]; plan?: { tool: string; args: Record<string, unknown> }[]; // groceries
};
const step = (p: { tool: string; args: Record<string, unknown> }) => {
  const t = String(p.args.goal ?? p.args.question ?? (p.tool === "open_app" ? `Open ${APPS[String(p.args.package)] ?? p.args.package}` : p.tool));
  return t[0].toUpperCase() + t.slice(1);
};

function TryIt({ e, parents }: { e: Expert; parents: { id: string; name: string }[] }) {
  const [q, setQ] = useState(e.sample ?? "");
  const [who, setWho] = useState(parents[0]?.id ?? "amma");
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<Answer | null | "error">(null);
  const ask = async () => {
    setBusy(true); setRes(null);
    const r = await api<Answer>(`/v1/experts/${e.name}/ask`, "POST", { question: q, tenant: "maga", user: who, asker: "siddarth" });
    setRes(r ?? "error"); setBusy(false);
  };
  const risk = res && res !== "error" ? (res.risk ?? "") : "";
  return (
    <form className="try" onSubmit={(ev) => { ev.preventDefault(); if (q.trim()) ask(); }}>
      <h3 style={{ marginTop: 0 }} className="hand">Try it</h3>
      <div className="toggles" role="radiogroup" aria-label="Ask about">
        {parents.map((p) => (
          <label key={p.id} className="pill"><input type="radio" name={`who-${e.name}`} checked={who === p.id} onChange={() => setWho(p.id)} />About {p.name}</label>
        ))}
      </div>
      <textarea className="input" rows={2} value={q} onChange={(ev) => setQ(ev.target.value)} aria-label={`Ask the ${e.title} expert`} style={{ marginTop: "0.6rem" }} />
      <div style={{ marginTop: "0.6rem" }}><button className="btn" disabled={busy || !q.trim()}>{busy ? "Asking…" : "Ask"}</button></div>
      <div aria-live="polite">
        {res === "error" && <p className="never">The expert didn&apos;t answer. Check that the backend is running on :8700, then ask again.</p>}
        {res && res !== "error" && (
          <div className="answer">
            {res.risk && <span className={`risk ${/emerg|high|critical/i.test(risk) ? "high" : /med|caution|attention/i.test(risk) ? "mid" : ""}`}>risk: {risk}</span>}
            {res.video_id && (
              <a className="video" href={res.url ?? `https://www.youtube.com/watch?v=${res.video_id}`} target="_blank" rel="noreferrer">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={`https://i.ytimg.com/vi/${res.video_id}/hqdefault.jpg`} alt="" width={480} height={360} />
                <b>{res.title}</b><span>{res.channel}</span>
              </a>
            )}
            {res.why && <p className="small" style={{ margin: "0.4rem 0 0" }}>Why this one: {res.why}</p>}
            {res.items && <>
              <p style={{ margin: 0 }}>On <strong>{res.app ? res.app[0].toUpperCase() + res.app.slice(1) : "the app"}</strong>:</p>
              <ul className="basket">{res.items.map((it, i) => <li key={i}>{it.qty} &times; {it.item}</li>)}</ul>
              {!!res.plan?.length && <><p className="small" style={{ margin: "0.5rem 0 0" }}>What Maga will do on her phone:</p>
                <ol>{res.plan.map((p, i) => <li key={i}>{step(p)}</li>)}</ol></>}
            </>}
            {res.answer && !res.items && !res.video_id && <div style={{ whiteSpace: "pre-wrap" }}>{res.answer}</div>}
            {!!res.citations?.length && !res.video_id && (
              <ol>{res.citations.map((c, i) => <li key={i}>{c.url ? <a href={c.url} target="_blank" rel="noreferrer">{c.title}</a> : c.title}</li>)}</ol>
            )}
          </div>
        )}
      </div>
    </form>
  );
}

export default function Experts() {
  const { parents } = useParents();
  const [settings, setSettings] = useState<Record<string, Settings>>({});
  const [built, setBuilt] = useState<Record<string, boolean>>({});

  useEffect(() => {
    api<{ name: string; built: boolean }[]>("/v1/experts").then((list) => list && setBuilt(Object.fromEntries(list.map((x) => [x.name, x.built]))));
  }, []);
  useEffect(() => {
    if (!parents) return;
    Promise.all(parents.map(async (p) => [p.id, (await api<Settings>(`/users/${p.id}/settings`)) ?? {}] as const)).then((e) => setSettings(Object.fromEntries(e)));
  }, [parents]);

  const enabled = (id: string) => settings[id]?.experts_enabled ?? ["health"];
  const toggle = async (id: string, name: string, on: boolean) => {
    const next = on ? [...new Set([...enabled(id), name])] : enabled(id).filter((n) => n !== name);
    setSettings((s) => ({ ...s, [id]: { ...s[id], experts_enabled: next } }));
    await api(`/users/${id}/settings`, "PATCH", { experts_enabled: next });
  };

  return (
    <main className="page">
      <h1 className="title">Experts</h1>
      <p className="lede">Maga calls on an expert when a question needs one. Each knows a few trusted sources well, may do only a few things, and is on or off for each parent.</p>
      <div className="stamps">
        {EXPERTS.map((e, i) => {
          const live = built[e.name] ?? e.live;
          return (
            <div className="xwrap" key={e.name}>
              <section className="xs" aria-labelledby={`x-${e.name}`}>
                <div className="vignette" style={{ "--c": e.color } as React.CSSProperties}>
                  <span className="hi" lang="hi" aria-hidden>{e.hindi}</span>
                  <span className="val" aria-hidden>₹{[5, 10, 3, 2, 8][i]}</span>
                  <span className="state">{live ? "live" : "coming"}</span>
                  <h2 id={`x-${e.name}`}>{e.title}</h2>
                  <p>{e.goal}</p>
                </div>
                <div className="xbody">
                  <h3>What it knows</h3>
                  <ul>{e.knows.map((k) => <li key={k}>{k}</li>)}</ul>
                  <h3>What it may do</h3>
                  <ul>{e.may.map((k) => <li key={k}>{k}</li>)}</ul>
                  <p className="never">{e.never}</p>
                  {e.proof && <p className="proof">{e.proof}</p>}
                  <h3>Who it helps</h3>
                  <div className="toggles">
                    {(parents ?? []).map((p) => (
                      <label key={p.id} className="pill">
                        <input type="checkbox" checked={enabled(p.id).includes(e.name)} onChange={(ev) => toggle(p.id, e.name, ev.target.checked)} />
                        {enabled(p.id).includes(e.name) ? "✓ " : ""}{p.name}
                      </label>
                    ))}
                  </div>
                  {live && parents && <TryIt e={e} parents={parents} />}
                </div>
              </section>
            </div>
          );
        })}
      </div>
    </main>
  );
}
