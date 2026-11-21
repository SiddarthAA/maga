"use client";
import { useEffect, useState } from "react";
import { api, clock, dayName, useParents, type Alert } from "@/lib/maga";

type Summary = { id?: number; user?: string; text: string; ts: number };
const SEV = { info: "A note", attention: "Worth a look", critical: "Urgent" };

export default function History() {
  const { parents } = useParents();
  const [alerts, setAlerts] = useState<Alert[] | null>(null);
  const [letters, setLetters] = useState<Summary[] | null>(null);
  const [who, setWho] = useState("all");

  useEffect(() => {
    api<Alert[]>("/alerts?since=0").then((a) => setAlerts((a ?? []).slice().reverse()));
    api<Summary[]>("/summaries?since=0").then((s) => setLetters(s && s.slice().reverse()));
  }, []);

  const name = (id: string) => parents?.find((p) => p.id === id)?.name ?? id;
  const shown = (alerts ?? []).filter((a) => who === "all" || a.user === who);
  const byDay = shown.reduce<Record<string, Alert[]>>((acc, a) => { (acc[dayName(a.ts)] ??= []).push(a); return acc; }, {});
  const ack = async (a: Alert) => {
    await api(`/alerts/${a.id}`, "PATCH", { acked: true });
    setAlerts((xs) => xs && xs.map((x) => (x.id === a.id ? { ...x, acked: 1 } : x)));
  };

  return (
    <main className="page">
      <h1 className="title">History</h1>
      <p className="lede">Every alert Maga sent you, and the evening letters. The same alerts also reach you on Telegram.</p>
      <div className="toggles" role="radiogroup" aria-label="Whose" style={{ marginTop: "1.5rem" }}>
        {[{ id: "all", name: "Everyone" }, ...(parents ?? [])].map((p) => (
          <label key={p.id} className="pill"><input type="radio" name="who" checked={who === p.id} onChange={() => setWho(p.id)} />{p.name}</label>
        ))}
      </div>
      <h2 className="h2" style={{ marginTop: "2.25rem" }}>Alerts</h2>
      {alerts && shown.length === 0 && <p className="empty" style={{ maxWidth: "46rem" }}>No alerts yet. When Maga stops a scam message, hears something urgent, or a medicine is missed, it shows up here.</p>}
      {Object.entries(byDay).map(([day, list]) => (
        <section key={day}>
          <p className="day">{day}</p>
          <ul className="slips">
            {list.map((a) => (
              <li key={a.id} className={`slip ${a.severity}`}>
                <div className="meta">{SEV[a.severity]}, about {name(a.user)}, at {clock(a.ts)}{a.acked ? ", seen" : ""}</div>
                <p>{a.text}</p>
                {!a.acked && <button className="link" onClick={() => ack(a)}>Mark as seen</button>}
              </li>
            ))}
          </ul>
        </section>
      ))}
      <h2 className="h2" style={{ marginTop: "2.75rem" }}>Evening letters</h2>
      {letters === null && <p className="empty" style={{ maxWidth: "46rem" }}>Maga writes you a short letter at 8 PM each day. Past letters will be kept here once the backend stores them.</p>}
      {letters?.length === 0 && <p className="empty" style={{ maxWidth: "46rem" }}>No letters yet. The first one arrives at 8 PM.</p>}
      <ul className="slips">
        {letters?.filter((l) => who === "all" || !l.user || l.user === who).map((l, i) => (
          <li key={l.id ?? i} className="slip"><div className="meta">{dayName(l.ts)}{l.user ? `, about ${name(l.user)}` : ""}</div><p style={{ whiteSpace: "pre-wrap" }}>{l.text}</p></li>
        ))}
      </ul>
    </main>
  );
}
