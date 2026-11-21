"use client";
import { useEffect, useState } from "react";
import { api, clock, dayName, hhmm, istNow, pronoun, timeWords, useParents, type Alert, type Dose, type Med, type Parent, type Row, type Settings } from "@/lib/maga";
import { Envelopes, Postmark, Stamp } from "./ui";

type Routine = { title: string; kind: string; schedule: string; details: string };
type Day = { meds: Med[]; doses: Dose[]; alerts: Alert[]; routines: Routine[]; settings: Settings; summary?: string };
type Slot = { med: Med; time: string; status: "taken" | "missed" | "due" | "unmarked"; ts?: number };

const isScam = (a: Alert) => /scam|fraud|suspicious|kyc|otp|lottery/i.test(a.text);

/** Each prescribed time today, matched with what the dose log says happened. */
function slots(day: Day, now: number): Slot[] {
  const out: Slot[] = [];
  for (const med of day.meds) {
    const events = day.doses.filter((d) => d.medication.toLowerCase().startsWith(med.name.toLowerCase())).sort((a, b) => a.ts - b.ts);
    [...med.times].sort().forEach((time, i) => {
      const e = events[i];
      out.push(e ? { med, time, status: e.status, ts: e.ts } : { med, time, status: hhmm(time) > now ? "due" : "unmarked" });
    });
  }
  return out.sort((a, b) => hhmm(a.time) - hhmm(b.time));
}

function Letter({ p, day }: { p: Parent; day: Day }) {
  const { her, she, She, him, Her } = pronoun(p, day.settings);
  const now = istNow();
  const s = slots(day, now.minutes);
  const scams = day.alerts.filter(isScam);
  const urgent = day.alerts.filter((a) => a.severity === "critical" && !isScam(a));
  const routines = day.routines.filter((r) => /daily|every day/i.test(r.schedule) || r.schedule.toLowerCase().includes(now.weekday.toLowerCase()));
  const label = (m: Med) => <><strong>{m.name}</strong> ({m.dose}{m.purpose ? `, for ${m.purpose}` : ""})</>;
  const taken = s.filter((x) => x.status === "taken");
  const due = s.filter((x) => x.status === "due");
  const open = s.filter((x) => x.status === "unmarked");
  const missed = s.filter((x) => x.status === "missed");

  return (
    <article className="letter arrive" key={p.id} aria-label={`Today's letter about ${p.name}`}>
      <Stamp parent={p} big />
      <Postmark place={p.household === "home" ? "Home" : p.household} date={new Date().toLocaleDateString("en-GB", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", year: "2-digit" }).toUpperCase()} />
      <div className="sheet">
        <div className="ruled">
          <p className="dateline">{dayName(Date.now() / 1000)}, at home</p>
          <p className="salute">Dear Siddarth,</p>
          {s.length === 0 && <p>I don&apos;t have any of {p.name}&apos;s medicines yet. Add them on <a href="/memory">What Maga knows</a> and I&apos;ll remind {him} at the right times.</p>}
          {taken.length > 0 && (
            <p>{p.name} took {her} {taken.map((x, i) => <span key={x.med.name + x.time}>{i > 0 && (i === taken.length - 1 ? " and " : ", ")}{label(x.med)} at {clock(x.ts!)}{x.med.food ? `, ${x.med.food}` : ""}</span>)}.{" "}
              {due.length === 0 && open.length === 0 && missed.length === 0 && <>That&apos;s everything for today.</>}</p>
          )}
          {missed.length > 0 && (
            <p><span className="miss">{She} missed {her} {missed.map((x) => `${x.med.name} at ${timeWords(x.time)}`).join(" and ")}.</span> I reminded {him} twice and let you know on Telegram.</p>
          )}
          {open.length > 0 && (
            <p>{She} hasn&apos;t told me about {her} {open.map((x, i) => <span key={x.med.name + x.time}>{i > 0 && " or "}{x.med.name} from {timeWords(x.time).replace(" tonight", " at night")}</span>)} yet. I&apos;ll ask {him} gently, and tell you if it&apos;s missed.</p>
          )}
          {due.length > 0 && (
            <p>{due.map((x, i) => <span key={x.med.name + x.time}>{i > 0 && " "}{i === 0 ? <>{Her} </> : <>Then {her} </>}{label(x.med)} is due at {timeWords(x.time)}{x.med.food ? `, ${x.med.food}` : ""}.</span>)}{" "}
              I&apos;ll remind {him} then, and again ten minutes later if needed.</p>
          )}
          {urgent.map((a) => <p key={a.id}><span className="miss">At {clock(a.ts)}: {a.text}</span> I alerted you straight away.</p>)}
          <p>{scams.length === 0
            ? <>No suspicious messages reached {him} today.</>
            : <>I stopped <strong>{scams.length} {scams.length === 1 ? "message" : "messages"}</strong> that looked like a scam. The last one, at {clock(scams.at(-1)!.ts)}: &ldquo;{scams.at(-1)!.text.slice(0, 140)}&rdquo; I warned {him} calmly and told you.</>}
          </p>
          {routines.length > 0 && <p>{routines.map((r) => `${r.title} (${r.schedule.replace(/^daily at /i, "")})`).join(", ")}: the usual, today too.</p>}
          {day.summary && <p><em>From tonight&apos;s note:</em> {day.summary}</p>}
          <p>{She}&apos;s in <strong>{day.settings.mode === "auto" ? "Auto" : "Instruct"}</strong> mode: {day.settings.mode === "auto" ? `I do things for ${him}, and always ask before paying.` : `I show ${him} where to tap, and ${she} does the rest.`}</p>
          <p className="sign">With love from home,<b>Maga</b></p>
        </div>
        <aside className="margin" aria-label="Today at a glance">
          <h3>Today&apos;s medicines</h3>
          <ul className="ledger">
            {s.map((x) => (
              <li key={x.med.name + x.time}>
                <span className={`tick ${x.status}`} aria-hidden>{x.status === "taken" ? "✓" : x.status === "missed" ? "✗" : "○"}</span>
                <div><b>{x.med.name}</b> {x.med.dose}
                  <span>{x.status === "taken" ? `taken at ${clock(x.ts!)}` : x.status === "missed" ? `missed (${x.time})` : x.status === "due" ? `due at ${x.time}` : `not marked yet (${x.time})`}</span>
                </div>
              </li>
            ))}
            {s.length === 0 && <li><span className="tick">○</span><div><span>No medicines added yet</span></div></li>}
          </ul>
          <div className="tally">
            <div><b>{taken.length}/{s.length}</b>taken</div>
            <div><b>{scams.length}</b>{scams.length === 1 ? "scam" : "scams"} stopped</div>
            <div><b>{day.alerts.length}</b>{day.alerts.length === 1 ? "alert" : "alerts"}</div>
          </div>
        </aside>
      </div>
    </article>
  );
}

export default function Home() {
  const { parents, parent, setCurrent } = useParents();
  const [days, setDays] = useState<Record<string, Day>>({});

  useEffect(() => {
    if (!parents?.length) return;
    const { midnight } = istNow();
    const load = async () => {
      const [alerts, sums] = await Promise.all([api<Alert[]>(`/alerts?since=${midnight}`), api<{ user?: string; text?: string; ts: number }[]>(`/summaries?since=${midnight}`)]);
      const entries = await Promise.all(parents.map(async (p) => {
        const [meds, doses, routines, settings] = await Promise.all([
          api<Row<Med>[]>(`/users/${p.id}/profile/medications`), api<Dose[]>(`/users/${p.id}/doses?since=${midnight}`),
          api<Routine[]>(`/users/${p.id}/routines`), api<Settings>(`/users/${p.id}/settings`),
        ]);
        const summary = sums?.filter((x) => !x.user || x.user === p.id).at(-1)?.text;
        return [p.id, { meds: (meds ?? []).map((r) => r.data), doses: doses ?? [], routines: routines ?? [], settings: settings ?? {}, alerts: (alerts ?? []).filter((a) => a.user === p.id), summary }] as const;
      }));
      setDays(Object.fromEntries(entries));
    };
    load();
    const t = setInterval(load, 30_000);
    return () => clearInterval(t);
  }, [parents]);

  const notes = Object.fromEntries(Object.entries(days).map(([id, d]) => {
    const s = slots(d, istNow().minutes);
    const bad = s.filter((x) => x.status === "missed").length + d.alerts.filter((a) => a.severity !== "info").length;
    return [id, { text: bad ? `${bad} to look at` : `${s.filter((x) => x.status === "taken").length} of ${s.length} medicines taken`, warn: bad > 0 }];
  }));

  return (
    <main className="page">
      <h1 className="title">Letters from home</h1>
      <p className="lede">What Amma and Appa did today, written up by Maga, the voice on their phones. It updates by itself through the day.</p>
      {parents && parents.length === 0 && <p className="empty" style={{ marginTop: "2rem" }}>No parents set up yet. <a href="/setup">Set up a parent</a> to get the first letter.</p>}
      {parents && parents.length > 0 && <Envelopes parents={parents} current={parent?.id} onPick={setCurrent} notes={notes} />}
      {parent && days[parent.id] && <Letter p={parent} day={days[parent.id]} />}
      {parent && !days[parent.id] && <div className="letter"><div className="sheet"><p className="hand" style={{ fontSize: "1.4rem" }}>Opening the letter…</p></div></div>}
    </main>
  );
}
