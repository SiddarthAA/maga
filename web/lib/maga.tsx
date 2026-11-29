"use client";
// Client helpers: the backend proxy, shared parent state, and the day model behind Today.
import { createContext, useContext, useEffect, useState, useSyncExternalStore, type ReactNode } from "react";

export const TENANT = process.env.NEXT_PUBLIC_MAGA_TENANT || "maga"; // an e2e build points at a test tenant
/** The son using this app, sent as `asker` so Maga talks about her, not to her. The seed family's guardian (server/api/store.py). */
export const GUARDIAN = "ravi";
const T = `/api/v1/tenants/${TENANT}`;

/** Calls the backend through our proxy. Returns null on any failure, so pages can feature-detect. */
export async function api<R = unknown>(path: string, method = "GET", body?: unknown): Promise<R | null> {
  try {
    const r = await fetch(path.startsWith("/v1/") ? `/api${path}` : T + path, {
      method, cache: "no-store", headers: { "content-type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (!r.ok) return null;
    return r.status === 204 ? ({} as R) : ((await r.json()) as R);
  } catch {
    return null;
  }
}

export type Parent = { id: string; name: string; lang: string; mode: "instruct" | "auto"; household: string; aliases: string[] };
export type Row<D = Record<string, unknown>> = { id: number; kind: string; data: D };
export type Med = { name: string; dose: string; times: string[]; food: string; purpose: string; prescribed_by: string; spoken?: string };
export type Dose = { medication: string; status: "taken" | "missed"; ts: number; slot?: string };
export type Alert = { id: number; user: string; severity: "info" | "attention" | "critical"; text: string; ts: number; acked: number };
export type Settings = { mode?: string; allowed_apps?: string[]; spend_limit?: number; experts_enabled?: string[]; maga_voice?: "son" | "daughter"; address?: string; pronoun?: string };

export type Memory = { id: string; kind: string; text: string; ts: number; source?: string };
export type Status = "ok" | "check" | "alert";
type Ctx = { parents: Parent[] | null; parent?: Parent; setCurrent: (id: string) => void; status: Record<string, Status> };
const ParentCtx = createContext<Ctx>({ parents: null, setCurrent: () => {}, status: {} });

/** The family's parents, which one is open (remembered per browser), and a status per parent for the switcher. */
export function ParentProvider({ children }: { children: ReactNode }) {
  const [parents, setParents] = useState<Parent[] | null>(null);
  // read once on the client (the server has no localStorage); nothing renders from it until parents load, so no mismatch
  const [current, setCurrentState] = useState(() => { try { return localStorage.getItem("maga.parent") || "amma"; } catch { return "amma"; } });
  const [status, setStatus] = useState<Record<string, Status>>({});
  useEffect(() => { api<Parent[]>("/users?role=elder").then((p) => setParents(p ?? [])); }, []);
  useEffect(() => {
    if (!parents?.length) return;
    const { midnight } = istNow();
    Promise.all(parents.map(async (p) => {
      const d = await loadDay(p.id, midnight);
      return [p.id, dayStatus(d)] as const;
    })).then((e) => setStatus(Object.fromEntries(e)));
  }, [parents]);
  const setCurrent = (id: string) => {
    setCurrentState(id);
    try { localStorage.setItem("maga.parent", id); } catch {}
  };
  const parent = parents?.find((p) => p.id === current) ?? parents?.[0];
  return <ParentCtx.Provider value={{ parents, parent, setCurrent, status }}>{children}</ParentCtx.Provider>;
}
export const useParents = () => useContext(ParentCtx);

const noSubscribe = () => () => {};
/** A value only the browser should compute (the clock in IST): "" while prerendering and hydrating, then the real one. */
export const useBrowserValue = (get: () => string) => useSyncExternalStore(noSubscribe, get, () => "");

/** Everything Today needs about one parent's day. */
export type Day = { meds: Med[]; doses: Dose[]; alerts: Alert[]; memories: Memory[]; settings: Settings };
export async function loadDay(user: string, since: number): Promise<Day> {
  const [meds, doses, alerts, memories, settings] = await Promise.all([
    api<Row<Med>[]>(`/users/${user}/profile/medications`), api<Dose[]>(`/users/${user}/doses?since=${since - 3 * 3600}`),
    api<Alert[]>(`/alerts?since=${since}&user=${user}`), api<Memory[]>(`/users/${user}/memory?limit=80`),
    api<Settings>(`/users/${user}/settings`),
  ]);
  return {
    meds: (meds ?? []).map((r) => r.data), doses: doses ?? [], alerts: (alerts ?? []).filter((a) => a.user === user),
    memories: (Array.isArray(memories) ? memories : []).filter((m) => m.ts >= since), settings: settings ?? {},
  };
}
export type Slot = { med: Med; time: string; status: "taken" | "missed" | "due" | "unmarked"; ts?: number };
// Dose days follow the context engine (2dc0600): IST, and a dose belongs to the day it was due.
const IST_OFF = 5.5 * 3600;
export const dayIdx = (ts: number) => Math.floor((ts + IST_OFF) / 86400);
/** [due day, slot time] a dose belongs to: the nearest scheduled time on its day or the day before, logged up to 3 h early. */
export function dueOf(ts: number, times: string[]): [number, string] | null {
  let best: [number, number, string] | null = null;
  for (const back of [0, 1]) for (const t of times) {
    const gap = ts - ((dayIdx(ts) - back) * 86400 - IST_OFF + hhmm(t) * 60);
    if (gap >= -3 * 3600 && (!best || Math.abs(gap) < Math.abs(best[0]))) best = [gap, dayIdx(ts) - back, t];
  }
  return best && [best[1], best[2]];
}
/** Each prescribed time today with the LATEST dose entry for that slot (a 'taken' after a 'missed' wins). */
export function slots(day: Day, now = istNow().minutes, today = dayIdx(Date.now() / 1000)): Slot[] {
  const out: Slot[] = [];
  for (const med of day.meds) {
    const mine = day.doses.filter((d) => d.medication.toLowerCase().startsWith(med.name.toLowerCase()));
    for (const time of [...med.times].sort()) {
      const e = mine.filter((d) => { const due = dueOf(d.ts, med.times); return due && due[0] === today && due[1] === time; })
        .sort((a, b) => b.ts - a.ts)[0];
      out.push(e ? { med, time, status: e.status, ts: e.ts } : { med, time, status: hhmm(time) > now ? "due" : "unmarked" });
    }
  }
  return out.sort((a, b) => hhmm(a.time) - hhmm(b.time));
}
export const isScam = (a: Alert) => /scam|fraud|suspicious|kyc|otp|lottery/i.test(a.text);
export function dayStatus(d: Day): Status {
  const s = slots(d);
  if (s.some((x) => x.status === "missed") || d.alerts.some((a) => a.severity === "critical")) return "alert";
  if (s.some((x) => x.status === "unmarked") || d.alerts.some((a) => a.severity === "attention" && !a.acked)) return "check";
  return "ok";
}
export const STATUS_WORDS: Record<Status, string> = { ok: "Doing well", check: "One thing to check", alert: "Needs you" };

/** Her name in Devanagari, if the family gave one (for the stamp). */
export const hindiName = (p: Parent) => p.aliases.filter((a) => /[\u0900-\u097F]/.test(a)).sort((a, b) => b.length - a.length)[0] ?? p.name;
export const pronoun = (p: Parent, s?: Settings) => (s?.pronoun === "his" || p.id === "appa" ? { her: "his", she: "he", She: "He", him: "him", Her: "His" } : { her: "her", she: "she", She: "She", him: "her", Her: "Her" });

// Home is in India: every time on these pages is shown in IST.
const IST = "Asia/Kolkata";
export const clockOf = (t: string) => { const [h, m] = t.split(":").map(Number); return `${((h + 11) % 12) + 1}:${String(m).padStart(2, "0")} ${h < 12 ? "AM" : "PM"}`; };
export const clock = (ts: number) => new Date(ts * 1000).toLocaleTimeString("en-IN", { timeZone: IST, hour: "numeric", minute: "2-digit" }).replace(/\s?(am|pm)/i, (m) => " " + m.trim().toUpperCase());
export const dayName = (ts: number) => new Date(ts * 1000).toLocaleDateString("en-IN", { timeZone: IST, weekday: "long", day: "numeric", month: "long" });
export function istNow() {
  const parts = Object.fromEntries(new Intl.DateTimeFormat("en-GB", { timeZone: IST, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false, weekday: "long" }).formatToParts(new Date()).map((p) => [p.type, p.value]));
  const midnight = Date.UTC(+parts.year, +parts.month - 1, +parts.day) / 1000 - 5.5 * 3600;
  return { midnight, minutes: (+parts.hour % 24) * 60 + +parts.minute, weekday: parts.weekday as string };
}
export const hhmm = (t: string) => { const [h, m] = t.split(":").map(Number); return h * 60 + m; };

export const APPS: Record<string, string> = {
  "com.google.android.youtube": "YouTube", "com.google.android.dialer": "Phone", "com.google.android.apps.photos": "Photos",
  "com.android.camera2": "Camera", "com.ubercab": "Uber", "com.android.settings": "Settings", "com.whatsapp": "WhatsApp",
  "com.google.android.apps.maps": "Maps", "com.olacabs.customer": "Ola", "com.grofers.customerapp": "Blinkit", "com.zeptoconsumerapp": "Zepto",
  "com.phonepe.app": "PhonePe", "com.google.android.apps.nbu.paisa.user": "Google Pay",
};

/** One context retrieval the engine served (GET /users/{u}/context-traces; docs/contracts.md, Round-6 shapes). */
export type TraceItem = { id: string; kind: string; text: string; score: number; scope: string; why: string };
export type Trace = { id: string; ts: number; query: string; intent: string; budget: number; used_tokens: number; latency_ms: number; items: TraceItem[]; skipped: number; known_facts?: number; known_tokens?: number };
export const WHY: Record<string, string> = {
  bm25: "Memory search", vector: "Meaning match", graph: "Family graph", recent: "Recent", profile: "Profile", now: "Right now",
};
export const loadTraces = (user: string, limit = 50) => api<Trace[]>(`/users/${user}/context-traces?limit=${limit}`);

/** Family tasks (docs/contracts.md, 'Family tasks'): the son asks, Maga does it on her phone, he approves Book/Pay. */
export type TaskState = "queued" | "running" | "needs_approval" | "done" | "booked" | "ride_cancelled" | "declined" | "failed" | "offline" | "cancelled";
export type Task = {
  id: string; user: string; expert: string; request: string; state: TaskState; ts?: number; created?: number; asker?: string;
  steps: { ts: number; text: string }[]; approval?: { question: string; detail?: string; fare?: string | number }; result?: unknown; error?: string;
};
export const LIVE: TaskState[] = ["queued", "running", "needs_approval"];
/** States worth polling: live ones, plus a booked ride (its OTP arrives later, and it can still be cancelled). */
export const WATCH: TaskState[] = [...LIVE, "booked"];
/** A booked ride's trip (docs/contracts.md, 'Ride lifecycle'): read from Uber's screen after Request. */
export type Trip = { vehicle?: string; place?: string; fare?: string | number; driver?: string; plate?: string; otp?: string | number; eta?: string };
export const tripOf = (t: Task): Trip | null => { const r = t.result as { trip?: Trip } | null; return r && typeof r === "object" && r.trip && typeof r.trip === "object" ? r.trip : null; };
export const cancelRide = (id: string) => api(`/v1/tasks/${encodeURIComponent(id)}/cancel_ride`, "POST", {});
/** "Amma asked" for rides she booked by voice, "You asked" for the son's. */
export const askedBy = (t: Task, p?: Parent) => (t.asker && p && t.asker === p.id ? `${p.name} asked` : t.asker && t.asker === t.user ? "She asked" : "You asked");
/** A place without geocode tail: 'Sri Venkateswara Temple, 15th Cross, Malleswaram, Bengaluru 560003, India' -> 'Sri Venkateswara Temple, Malleswaram'. */
export function placeName(p?: string) {
  if (!p) return "";
  const parts = p.split(",").map((x) => x.trim()).filter((x) => x && !/^(india|karnataka|\d{6}|.*\b\d{6}\b.*)$/i.test(x) && !/\b(bengaluru|bangalore)\b/i.test(x));
  const area = parts.slice(1).find((x) => !/\d|cross|main|road|rd\b|street|st\b|block|stage|phase|layout/i.test(x));
  return [parts[0], area].filter(Boolean).join(", ");
}
export const getTask = (id: string) => api<Task>(`/v1/tasks/${encodeURIComponent(id)}`);
export const cancelTask = (id: string) => api(`/v1/tasks/${encodeURIComponent(id)}/cancel`, "POST", {});
export const answerTask = (id: string, approved: boolean) => api(`/v1/tasks/${encodeURIComponent(id)}/approve`, "POST", { approved });
export const listTasks = (user: string, limit = 6) => api<Task[]>(`/users/${user}/tasks?limit=${limit}`);

/** Her phone's setup, from GET /users/{u}/onboarding: an array, {steps:[...]}, or {key: bool}. */
export type OnboardStep = { key: string; label: string; done: boolean };
const OB_LABEL: Record<string, string> = {
  mic: "Microphone", microphone: "Microphone", accessibility: "Screen help", screen: "Screen help", screen_help: "Screen help",
  notifications: "Notifications", notification: "Notifications", overlay: "Show over other apps", show_over_apps: "Show over other apps",
  voice_test: "Voice test", test_voice: "Voice test", voice: "Voice test",
};
export function normOnboarding(raw: unknown): OnboardStep[] | null {
  if (!raw || typeof raw !== "object") return null;
  const inner = (raw as { steps?: unknown }).steps ?? raw; // {steps: [...] | {key: bool}} or the list/map itself
  const list: unknown[] = Array.isArray(inner) ? inner
    : Object.entries(inner as Record<string, unknown>).map(([key, v]) => ({ key, done: typeof v === "object" && v ? (v as { done?: boolean }).done : v }));
  return list.map((x) => {
    const r = x as { key?: string; name?: string; label?: string; done?: unknown; ok?: unknown };
    const key = String(r.key ?? r.name ?? "");
    return { key, label: r.label ?? OB_LABEL[key] ?? key.replace(/_/g, " "), done: !!(r.done ?? r.ok) };
  }).filter((s) => s.key);
}

/** The daily brief (GET /users/{u}/brief, docs/contracts.md): a sentence about her day plus 0-2 nudges with their evidence. */
export type Brief = { brief: string; nudges: { text: string; why?: string; action?: { label: string; kind: "call" | "remind" | "ask"; arg?: string } }[]; ts?: number; source?: string };
export const loadBrief = (user: string) => api<Brief>(`/users/${user}/brief`);

/** Hindi lines to plain English (POST /v1/translate), cached per text; null where it isn't available. */
const translated = new Map<string, string>();
export async function translate(texts: string[]): Promise<Map<string, string>> {
  const todo = [...new Set(texts.filter((t) => /[ऀ-ॿ]/.test(t) && !translated.has(t)))].slice(0, 40);
  if (todo.length) {
    const r = await api<{ texts: string[] }>("/v1/translate", "POST", { texts: todo, to: "en" });
    r?.texts?.forEach((en, i) => { if (en && en !== todo[i]) translated.set(todo[i], en); });
  }
  return translated;
}

/** An episode's 'Action:' line in plain words (no package names, no severities). */
export function actionWords(t: string) {
  const fail = t.match(/\(failed: ([^)]+)\)/);
  t = t.replace(/\s*\|\s*ref\s*\{.*$/, "");  // the "| ref {video_id…}" tail is for Maga's memory, not for the family
  const tool = t.match(/^(\w+)\s*\{/);  // a raw tool call ("open_ride {"app": "uber", "drop_query": …}") in plain words
  if (tool) {
    const app = t.match(/"app":\s*"([^"]+)/)?.[1], drop = t.match(/"drop_query":\s*"([^"]+)/)?.[1];
    t = tool[1] === "open_ride" ? `Opened ${app ? app[0].toUpperCase() + app.slice(1) : "Uber"}${drop ? ` to ${drop}` : ""}`
      : tool[1].replace(/_/g, " ");
  }
  t = t.replace(/\s*\((ok|failed[^)]*)\)\s*$/, "").replace(/com\.[\w.]+/g, (pkg) => APPS[pkg] ?? (/maps/.test(pkg) ? "Maps" : pkg.split(".").at(-1)!));
  t = t.replace(/^alerted the family\s*(\((info|attention|critical)\))?\s*:?\s*/i, "Told you: ").replace(/\s*\((info|attention|critical)\)/gi, "");
  t = t.replace(/^media pause$/, "Paused the video").replace(/^media play$/, "Resumed the video").replace(/^media next$/, "Next video").replace(/^asked '([^']+)' -> yes$/, "She said yes").replace(/^asked '([^']+)' -> no.*$/, "She didn't answer");
  t = t[0].toUpperCase() + t.slice(1);
  return fail ? `${t.replace(/^Opened/, "Couldn't open")}: ${fail[1].replace("family settings", "your settings")}` : t;
}
