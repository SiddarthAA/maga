"use client";
import { useCallback, useEffect, useState } from "react";
import { MoreHorizontal, Plus } from "lucide-react";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { api, clock, clockOf, dayName, istNow, loadTraces, useParents, type Trace } from "@/lib/maga";
import { PageTitle, ParentTabs } from "../ui";
import { TraceFunnel } from "../xray";

type D = Record<string, unknown>;
type Item = { id: number | string; data: D };
type Section = { key: string; list: string; item: string; flat?: boolean; readonly?: boolean; line: (d: D) => [string, string] };

const s = (v: unknown) => (Array.isArray(v) ? v.join(", ") : v == null ? "" : String(v));
const join = (...parts: unknown[]) => parts.map(s).filter(Boolean).join(", ");
const cap = (t: string) => (t ? t[0].toUpperCase() + t.slice(1) : t);

const SECTIONS: Record<string, Section> = {
  people: { key: "people", list: "people", item: "people", flat: true, line: (d) => [s(d.name), cap(join(d.relation, d.phone))] },
  medications: { key: "medications", list: "profile/medications", item: "profile/medications", line: (d) => [`${s(d.name)} ${s(d.dose)}`, cap(join(Array.isArray(d.times) && d.times.length && `at ${(d.times as string[]).map(clockOf).join(", ")}`, d.food, d.purpose && `for ${s(d.purpose)}`))] },
  conditions: { key: "conditions", list: "profile/conditions", item: "profile/conditions", line: (d) => [cap(s(d.name)), s(d.notes)] },
  doctors: { key: "doctors", list: "profile/doctors", item: "profile/doctors", line: (d) => [s(d.name), cap(join(d.speciality, d.clinic, d.phone))] },
  places: { key: "places", list: "profile/places", item: "profile/places", line: (d) => [s(d.name), cap(join(d.address, s(d.aliases) && `also called ${s(d.aliases)}`, d.notes))] },
  routines: { key: "routines", list: "routines", item: "routines", flat: true, line: (d) => [s(d.title), cap(join(d.schedule, d.details))] },
  preferences: { key: "preferences", list: "profile/preferences", item: "profile/preferences", line: (d) => [cap(s(d.text)), ""] },
  memory: { key: "memory", list: "memory?limit=200", item: "memory", flat: true, readonly: true, line: (d) => [cap(s(d.text)), d.ts ? when(Number(d.ts)) : ""] },
};
// relations repeat what People already says, so Family is people only
const GROUPS: [string, string[]][] = [
  ["Family", ["people"]], ["Health", ["conditions", "medications", "doctors"]],
  ["Places", ["places"]], ["Routines and likes", ["routines", "preferences"]], ["Recent memories", ["memory"]],
];
/** '7:21 AM today' or '7:21 AM, Saturday 21 November', always IST. */
const when = (ts: number) => (ts >= istNow().midnight ? `${clock(ts)} today` : `${clock(ts)}, ${dayName(ts)}`);
const HIDDEN = new Set(["id", "tenant", "user", "spoken"]);
// the engine mirrors profile rows and keeps whole conversations; those live in their own sections
const SKIP_MEMORY = new Set(["person", "contact", "relation", "medication", "condition", "doctor", "routine", "preference", "place", "episode", "dose_event"]);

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
    <div className="py-3">
      <div className="flex items-start gap-3">
        {sec.readonly
          ? <div className="min-w-0 flex-1"><dt className="line-clamp-3 text-[15px]">{title}</dt>{sub && <dd className="tnum text-[13px] text-muted-foreground">{sub}</dd>}</div>
          : <div className="grid min-w-0 flex-1 gap-x-6 sm:grid-cols-[minmax(0,11rem)_minmax(0,1fr)]"><dt className="text-[15px] font-medium">{title}</dt><dd className="text-[15px] text-muted-foreground">{sub}</dd></div>}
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
    </div>
  );
}

/** Add a place she goes (Rides uses these to find 'the temple' or 'Dr. Sharma's clinic'). */
function AddPlace({ base, onAdded }: { base: string; onAdded: () => void }) {
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ name: "", address: "", aliases: "" });
  const [err, setErr] = useState("");
  const save = async () => {
    const ok = await api(`${base}/profile/places`, "POST", { name: f.name.trim(), address: f.address.trim(), aliases: f.aliases.split(",").map((a) => a.trim()).filter(Boolean) });
    if (!ok) { setErr("Couldn't save the place. The backend may not have places yet; try again once it does."); return; }
    setF({ name: "", address: "", aliases: "" }); setErr(""); setOpen(false); onAdded();
  };
  if (!open) return <button className="btn-quiet mt-3" onClick={() => setOpen(true)}><Plus className="size-4" aria-hidden />Add a place</button>;
  return (
    <form className="mt-3 grid gap-3 rounded-xl bg-secondary p-4 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); if (f.name.trim()) save(); }}>
      <label className="field"><span>Place</span><input className="input" autoFocus value={f.name} placeholder="Temple" onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
      <label className="field"><span>Also called</span><input className="input" value={f.aliases} placeholder="mandir, मंदिर" onChange={(e) => setF({ ...f, aliases: e.target.value })} /></label>
      <label className="field sm:col-span-2"><span>Address</span><input className="input" value={f.address} placeholder="Hanuman Mandir, 4th Cross, Jayanagar" onChange={(e) => setF({ ...f, address: e.target.value })} /></label>
      {err && <p role="alert" className="text-[15px] text-bad sm:col-span-2">{err}</p>}
      <div className="flex gap-2 sm:col-span-2"><button className="btn-primary" disabled={!f.name.trim()}>Save place</button><button type="button" className="btn-quiet" onClick={() => setOpen(false)}>Cancel</button></div>
    </form>
  );
}

/** How Maga answered: her recent questions, each replayed as the context engine's funnel. */
function Answered({ user, name }: { user: string; name: string }) {
  const [traces, setTraces] = useState<Trace[] | null>(null);
  const [pick, setPick] = useState<string>("");
  const [en, setEn] = useState<Record<string, string>>({});
  useEffect(() => {
    setTraces(null);
    loadTraces(user, 20).then((l) => {
      const list = (l ?? []).sort((a, b) => b.ts - a.ts);
      const want = new URLSearchParams(window.location.search).get("trace");
      setTraces(list);
      setPick(want && list.some((t) => String(t.id) === want) ? want : String(list[0]?.id ?? ""));
      const hindi = [...new Set(list.map((t) => t.query).filter((q) => /[ऀ-ॿ]/.test(q)))];
      // until /v1/translate exists this is null and the Hindi stands alone
      if (hindi.length) api<{ texts: string[] }>("/v1/translate", "POST", { texts: hindi, to: "en" }).then((r) => r?.texts && setEn(Object.fromEntries(hindi.map((q, i) => [q, r.texts[i]]))));
    });
  }, [user]);
  useEffect(() => { if (traces && new URLSearchParams(window.location.search).get("trace")) document.getElementById("answered")?.scrollIntoView(); }, [traces]);
  const choose = (id: string) => {
    setPick(id);
    const u = new URL(window.location.href); u.searchParams.set("trace", id); window.history.replaceState(null, "", u);
  };
  const t = traces?.find((x) => String(x.id) === pick);
  return (
    <section id="answered" aria-labelledby="answered-h" className="scroll-mt-8">
      <h2 id="answered-h" className="font-display text-[25px] font-semibold">How Maga answered</h2>
      <p className="mt-1 text-[15px] text-muted-foreground">For each question, Maga picks the few facts that matter and leaves the rest out.</p>
      {traces === null ? <p className="mt-6 text-muted-foreground">Reading…</p> : !t ? <p className="mt-6 text-muted-foreground">When {name} next asks Maga something, you&apos;ll see here how it found the answer.</p> : <>
        {traces.length > 1 && (
          <label className="field mt-6"><span>{name}&apos;s recent questions</span>
            <select className="input" value={pick} onChange={(e) => choose(e.target.value)}>
              {traces.map((x) => <option key={x.id} value={String(x.id)}>{`${when(x.ts)}: ${x.query}`}</option>)}
            </select>
          </label>
        )}
        <div className="mt-8 border-l-2 border-highlight pl-5">
          <p className="text-[13px] text-muted-foreground">{name} asked, {when(t.ts)}</p>
          <p className="mt-1 font-display text-[25px] font-medium leading-snug">&ldquo;{t.query}&rdquo;</p>
          {en[t.query] && <p className="mt-1 text-[13px] text-muted-foreground">{en[t.query]}</p>}
        </div>
        <div className="mt-8"><TraceFunnel t={t} /></div>
      </>}
    </section>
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
  const name = parent?.name ?? "them";

  return (
    <>
      <PageTitle title="Memory" lede={`What Maga knows about ${name}, and how it used that to answer. Fix anything wrong, or make Maga forget it.`}><ParentTabs /></PageTitle>
      <div className="grid gap-16 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] lg:gap-14">
        <div>
          <h2 className="font-display text-[25px] font-semibold">What Maga knows about {name}</h2>
          <div className="mt-6 space-y-10">
            {GROUPS.map(([title, keys]) => {
              const rows = keys.flatMap((k) => (items[k] ?? []).map((it) => ({ sec: SECTIONS[k], it })));
              const loading = keys.some((k) => items[k] === undefined);
              return (
                <section key={title} aria-labelledby={`g-${title}`}>
                  <h3 id={`g-${title}`} className="border-b border-border pb-2 font-display text-[20px] font-semibold">{title}</h3>
                  {loading ? <p className="mt-3 text-muted-foreground">Reading…</p> : rows.length === 0 ? <p className="mt-3 text-muted-foreground">{keys.includes("places") ? `No places yet. Add the temple or the doctor's clinic, and Maga can book a ride there.` : "Nothing here yet."}</p> : (
                    <dl className="rows">{rows.map(({ sec, it }) => <Row key={`${sec.key}-${it.id}`} sec={sec} base={base} it={it} onChange={load} />)}</dl>
                  )}
                  {keys.includes("places") && base && <AddPlace base={base} onAdded={load} />}
                </section>
              );
            })}
          </div>
        </div>
        <div className="lg:sticky lg:top-6 lg:self-start">{parent && <Answered key={parent.id} user={parent.id} name={parent.name} />}</div>
      </div>
    </>
  );
}
