"use client";
import { useCallback, useEffect, useState } from "react";
import { MoreHorizontal } from "lucide-react";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { api, clock, dayName, useParents } from "@/lib/maga";
import { PageTitle, ParentTabs } from "../ui";

type D = Record<string, unknown>;
type Item = { id: number | string; data: D };
type Section = { key: string; list: string; item: string; flat?: boolean; readonly?: boolean; line: (d: D) => [string, string] };

const s = (v: unknown) => (Array.isArray(v) ? v.join(", ") : v == null ? "" : String(v));
const join = (...parts: unknown[]) => parts.map(s).filter(Boolean).join(", ");
const cap = (t: string) => (t ? t[0].toUpperCase() + t.slice(1) : t);

const SECTIONS: Record<string, Section> = {
  people: { key: "people", list: "people", item: "people", flat: true, line: (d) => [s(d.name), cap(join(d.relation, d.phone))] },
  relations: { key: "relations", list: "profile/relations", item: "profile/relations", line: (d) => [`${s(d.src)} is ${s(d.rel).replace(/-/g, " ")} ${s(d.dst)}`, ""] },
  medications: { key: "medications", list: "profile/medications", item: "profile/medications", line: (d) => [`${s(d.name)} ${s(d.dose)}`, cap(join(s(d.times) && `at ${s(d.times)}`, d.food, d.purpose && `for ${s(d.purpose)}`))] },
  conditions: { key: "conditions", list: "profile/conditions", item: "profile/conditions", line: (d) => [cap(s(d.name)), s(d.notes)] },
  doctors: { key: "doctors", list: "profile/doctors", item: "profile/doctors", line: (d) => [s(d.name), cap(join(d.speciality, d.clinic, d.phone))] },
  routines: { key: "routines", list: "routines", item: "routines", flat: true, line: (d) => [s(d.title), cap(join(d.schedule, d.details))] },
  preferences: { key: "preferences", list: "profile/preferences", item: "profile/preferences", line: (d) => [cap(s(d.text)), ""] },
  memory: { key: "memory", list: "memory?limit=80", item: "memory", flat: true, readonly: true, line: (d) => [s(d.text), d.ts ? `${dayName(Number(d.ts))}, ${clock(Number(d.ts))}` : ""] },
};
const GROUPS: [string, string[]][] = [
  ["People", ["people", "relations"]], ["Medicines", ["medications"]], ["Health", ["conditions", "doctors"]],
  ["Routines and likes", ["routines", "preferences"]], ["Recent memories", ["memory"]],
];
const HIDDEN = new Set(["id", "tenant", "user", "spoken"]);
// the engine mirrors profile rows and keeps whole conversations; those live in their own sections
const SKIP_MEMORY = new Set(["person", "relation", "medication", "condition", "doctor", "routine", "preference", "episode"]);

function Row({ sec, base, it, onChange }: { sec: Section; base: string; it: Item; onChange: () => void }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [title, sub] = sec.line(it.data);
  const keys = Object.keys(it.data).filter((k) => !HIDDEN.has(k));
  const url = `${base}/${sec.item}/${encodeURIComponent(it.id)}`;
  const save = async () => {
    await api(url, "PATCH", Object.fromEntries(keys.map((k) => [k, Array.isArray(it.data[k]) ? draft[k].split(",").map((x) => x.trim()).filter(Boolean) : draft[k]])));
    setEditing(false); onChange();
  };
  const forget = async () => { if (confirm(`Forget “${title.slice(0, 80)}”? Maga won't use it any more.`)) { await api(url, "DELETE"); onChange(); } };
  return (
    <li className="py-3">
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1"><p className="line-clamp-3">{title}</p>{sub && <p className="text-[13px] text-muted-foreground">{sub}</p>}</div>
        <DropdownMenu>
          <DropdownMenuTrigger className="grid size-9 shrink-0 place-items-center rounded-lg text-muted-foreground hover:bg-secondary" aria-label={`Options for ${title.slice(0, 40)}`}><MoreHorizontal className="size-4" /></DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="min-w-36">
            {!sec.readonly && <DropdownMenuItem onClick={() => { setDraft(Object.fromEntries(keys.map((k) => [k, s(it.data[k])]))); setEditing(true); }}>Edit</DropdownMenuItem>}
            <DropdownMenuItem variant="destructive" onClick={forget}>Forget this</DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
      {editing && (
        <form className="mt-3 grid gap-3 rounded-xl bg-secondary p-4 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); save(); }}>
          {keys.map((k) => <label className="field" key={k}><span>{cap(k.replace(/_/g, " "))}</span><input className="input" value={draft[k] ?? ""} onChange={(e) => setDraft({ ...draft, [k]: e.target.value })} /></label>)}
          <div className="flex gap-2 sm:col-span-2"><button className="btn-primary">Save</button><button type="button" className="btn-quiet" onClick={() => setEditing(false)}>Cancel</button></div>
        </form>
      )}
    </li>
  );
}

export default function Memory() {
  const { parent } = useParents();
  const [items, setItems] = useState<Record<string, Item[] | null>>({});
  const base = parent ? `/users/${parent.id}` : "";
  const load = useCallback(async () => {
    if (!base) return;
    const out = await Promise.all(Object.values(SECTIONS).map(async (sec) => {
      const raw = await api<unknown>(`${base}/${sec.list}`);
      const rows = Array.isArray(raw) ? (raw as D[]) : null;
      return [sec.key, rows && rows.filter((r) => sec.key !== "memory" || !SKIP_MEMORY.has(String(r.kind))).slice(0, 12)
        .map((r) => ({ id: r.id as number | string, data: sec.flat ? r : (r.data as D) }))] as const;
    }));
    setItems(Object.fromEntries(out));
  }, [base]);
  useEffect(() => { load(); }, [load]);

  return (
    <>
      <PageTitle title="What Maga knows" lede={`What Maga uses when ${parent?.name ?? "they"} talks to it. Fix anything wrong, or make Maga forget it.`}><ParentTabs /></PageTitle>
      <div className="gap-6 lg:columns-2">
        {GROUPS.map(([title, keys]) => {
          const rows = keys.flatMap((k) => (items[k] ?? []).map((it) => ({ sec: SECTIONS[k], it })));
          const loading = keys.some((k) => items[k] === undefined);
          return (
            <section key={title} className="panel mb-6 break-inside-avoid p-5 sm:p-6" aria-labelledby={`g-${title}`}>
              <h2 id={`g-${title}`} className="font-display text-[20px] font-semibold">{title}</h2>
              {loading ? <p className="mt-3 text-muted-foreground">Reading…</p> : rows.length === 0 ? <p className="mt-3 text-muted-foreground">Nothing here yet.</p> : (
                <ul className="rows mt-2">{rows.map(({ sec, it }) => <Row key={`${sec.key}-${it.id}`} sec={sec} base={base} it={it} onChange={load} />)}</ul>
              )}
            </section>
          );
        })}
      </div>
    </>
  );
}
