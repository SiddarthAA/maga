"use client";
import { useCallback, useEffect, useState } from "react";
import { api, useParents } from "@/lib/maga";
import { Envelopes } from "../ui";

type D = Record<string, unknown>;
type Item = { id: number | string; data: D };
type Section = { key: string; title: string; list: string; item: string; flat?: boolean; readonly?: boolean; line: (d: D) => [string, string] };

const s = (v: unknown) => (Array.isArray(v) ? v.join(", ") : v == null ? "" : String(v));
const join = (...parts: unknown[]) => parts.map(s).filter(Boolean).join(", ");

const SECTIONS: Section[] = [
  { key: "people", title: "People", list: "people", item: "people", flat: true, line: (d) => [s(d.name), join(d.relation, d.phone, d.notes)] },
  { key: "relations", title: "How the family fits together", list: "profile/relations", item: "profile/relations", line: (d) => [`${s(d.src)} is ${s(d.rel).replace(/-/g, " ")} ${s(d.dst)}`, ""] },
  { key: "medications", title: "Medicines", list: "profile/medications", item: "profile/medications", line: (d) => [`${s(d.name)} ${s(d.dose)}`, join(s(d.times) && `at ${s(d.times)}`, d.food, d.purpose && `for ${s(d.purpose)}`, d.prescribed_by && `from ${s(d.prescribed_by)}`)] },
  { key: "conditions", title: "Health", list: "profile/conditions", item: "profile/conditions", line: (d) => [s(d.name), join(d.since && `since ${s(d.since)}`, d.notes)] },
  { key: "doctors", title: "Doctors", list: "profile/doctors", item: "profile/doctors", line: (d) => [s(d.name), join(d.speciality, d.clinic, d.phone)] },
  { key: "routines", title: "Routines", list: "routines", item: "routines", flat: true, line: (d) => [s(d.title), join(d.schedule, d.details)] },
  { key: "preferences", title: "Likes and habits", list: "profile/preferences", item: "profile/preferences", line: (d) => [s(d.text), s(d.topic)] },
  { key: "memory", title: "Recent memories", list: "memory?limit=60", item: "memory", flat: true, readonly: true, line: (d) => [s(d.text).length > 220 ? s(d.text).slice(0, 220) + "…" : s(d.text), join(d.kind, d.ts && new Date(Number(d.ts) * 1000).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "short" }))] },
];
const HIDDEN = new Set(["id", "tenant", "user", "spoken"]);
// the engine mirrors the profile rows too; those already have their own cards above
const MIRRORED = new Set(["person", "relation", "medication", "condition", "doctor", "routine", "preference"]);

function Fact({ sec, base, it, onChange }: { sec: Section; base: string; it: Item; onChange: () => void }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [title, sub] = sec.line(it.data);
  const keys = Object.keys(it.data).filter((k) => !HIDDEN.has(k));
  const save = async () => {
    const patch = Object.fromEntries(keys.map((k) => [k, Array.isArray(it.data[k]) ? draft[k].split(",").map((x) => x.trim()).filter(Boolean) : draft[k]]));
    await api(`${base}/${sec.item}/${encodeURIComponent(it.id)}`, "PATCH", patch);
    setEditing(false); onChange();
  };
  const forget = async () => {
    if (!confirm(`Forget "${title}"? Maga won't use it any more.`)) return;
    await api(`${base}/${sec.item}/${encodeURIComponent(it.id)}`, "DELETE"); onChange();
  };
  return (
    <li>
      <div className="fact">
        <div style={{ whiteSpace: "pre-line" }}>{title}{sub && <span>{sub}</span>}</div>
        <div className="tools">
          {!sec.readonly && <button className="link" onClick={() => { setDraft(Object.fromEntries(keys.map((k) => [k, s(it.data[k])]))); setEditing(!editing); }}>{editing ? "Cancel" : "Edit"}</button>}
          <button className="link danger" onClick={forget}>Forget</button>
        </div>
      </div>
      {editing && (
        <form className="edit" onSubmit={(e) => { e.preventDefault(); save(); }}>
          {keys.map((k) => (
            <label className="field" key={k}><span>{k.replace(/_/g, " ")}</span>
              <input className="input" value={draft[k] ?? ""} onChange={(e) => setDraft({ ...draft, [k]: e.target.value })} /></label>
          ))}
          <div><button className="btn">Save</button></div>
        </form>
      )}
    </li>
  );
}

export default function Memory() {
  const { parents, parent, setCurrent } = useParents();
  const [items, setItems] = useState<Record<string, Item[] | null>>({});
  const base = parent ? `/users/${parent.id}` : "";

  const load = useCallback(async () => {
    if (!base) return;
    const out = await Promise.all(SECTIONS.map(async (sec) => {
      const raw = await api<unknown>(`${base}/${sec.list}`);
      const rows = Array.isArray(raw) ? raw : raw && typeof raw === "object" && Array.isArray((raw as { items?: unknown[] }).items) ? (raw as { items: unknown[] }).items : null;
      return [sec.key, rows && rows.filter((r) => sec.key !== "memory" || !MIRRORED.has(String((r as D).kind))).slice(0, 15).map((r) => { const row = r as D & { id: number }; return { id: row.id, data: sec.flat ? row : (row.data as D) }; })] as const;
    }));
    setItems(Object.fromEntries(out));
  }, [base]);
  useEffect(() => { load(); }, [load]);

  return (
    <main className="page">
      <h1 className="title">What Maga knows</h1>
      <p className="lede">Everything Maga uses when {parent?.name ?? "they"} talks to it. Fix anything that&apos;s wrong, or make Maga forget it.</p>
      {parents && <Envelopes parents={parents} current={parent?.id} onPick={setCurrent} />}
      <div className="cards">
        {SECTIONS.map((sec) => {
          const list = items[sec.key];
          if (sec.key === "memory" && list === null) return (
            <section className="card" key={sec.key}><h2 className="h2">{sec.title}</h2>
              <p className="small">Things Maga picks up from conversations, like &lsquo;took the night tablet&rsquo; or &lsquo;Priya visited&rsquo;, will appear here once the memory view is switched on in the backend.</p></section>
          );
          return (
            <section className="card" key={sec.key}>
              <h2 className="h2">{sec.title}</h2>
              {list === undefined ? <p className="small">Reading…</p> : !list?.length ? <p className="small">Nothing here yet.</p> : (
                <ul className="facts">{list.map((it) => <Fact key={it.id} sec={sec} base={base} it={it} onChange={load} />)}</ul>
              )}
            </section>
          );
        })}
      </div>
    </main>
  );
}
