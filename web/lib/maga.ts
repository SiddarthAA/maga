"use client";
import { useEffect, useState } from "react";

export const TENANT = "maga";
const T = `/api/v1/tenants/${TENANT}`;

/** Calls the backend through our proxy. Returns null on any failure, so pages can feature-detect. */
export async function api<R = unknown>(path: string, method = "GET", body?: unknown): Promise<R | null> {
  try {
    const r = await fetch(path.startsWith("/v1/experts") ? `/api${path}` : T + path, {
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
export type Settings = { mode?: string; allowed_apps?: string[]; spend_limit?: number; experts_enabled?: string[]; voice?: string; address?: string; pronoun?: string };

/** The family's parents, plus which one is open (remembered per browser). */
export function useParents() {
  const [parents, setParents] = useState<Parent[] | null>(null);
  const [current, setCurrentState] = useState<string>("amma");
  useEffect(() => {
    try { const saved = localStorage.getItem("maga.parent"); if (saved) setCurrentState(saved); } catch {}
    api<Parent[]>("/users?role=elder").then((p) => setParents(p ?? []));
  }, []);
  const setCurrent = (id: string) => {
    setCurrentState(id);
    try { localStorage.setItem("maga.parent", id); } catch {}
  };
  const parent = parents?.find((p) => p.id === current) ?? parents?.[0];
  return { parents, parent, setCurrent };
}

/** Her name in Devanagari, if the family gave one (for the stamp). */
export const hindiName = (p: Parent) => p.aliases.find((a) => /[ऀ-ॿ]/.test(a) && a.length > 2) ?? p.aliases.find((a) => /[ऀ-ॿ]/.test(a)) ?? p.name;
export const pronoun = (p: Parent, s?: Settings) => (s?.pronoun === "his" || p.id === "appa" ? { her: "his", she: "he", She: "He", him: "him", Her: "His" } : { her: "her", she: "she", She: "She", him: "her", Her: "Her" });

// Home is in India: every time on these pages is shown in IST.
const IST = "Asia/Kolkata";
export const clock = (ts: number) => new Date(ts * 1000).toLocaleTimeString("en-IN", { timeZone: IST, hour: "numeric", minute: "2-digit" }).replace(/\s?(am|pm)/i, (m) => " " + m.trim().toUpperCase());
export const dayName = (ts: number) => new Date(ts * 1000).toLocaleDateString("en-IN", { timeZone: IST, weekday: "long", day: "numeric", month: "long" });
export function istNow() {
  const parts = Object.fromEntries(new Intl.DateTimeFormat("en-GB", { timeZone: IST, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false, weekday: "long" }).formatToParts(new Date()).map((p) => [p.type, p.value]));
  const midnight = Date.UTC(+parts.year, +parts.month - 1, +parts.day) / 1000 - 5.5 * 3600;
  return { midnight, minutes: (+parts.hour % 24) * 60 + +parts.minute, weekday: parts.weekday as string };
}
export const hhmm = (t: string) => { const [h, m] = t.split(":").map(Number); return h * 60 + m; };
export const timeWords = (t: string) => {
  const [h, m] = t.split(":").map(Number);
  const part = h < 12 ? "in the morning" : h < 17 ? "in the afternoon" : h < 20 ? "in the evening" : "tonight";
  return `${((h + 11) % 12) + 1}:${String(m).padStart(2, "0")} ${part}`;
};

export const APPS: Record<string, string> = {
  "com.google.android.youtube": "YouTube", "com.google.android.dialer": "Phone", "com.google.android.apps.photos": "Photos",
  "com.android.camera2": "Camera", "com.ubercab": "Uber", "com.android.settings": "Settings", "com.whatsapp": "WhatsApp",
  "com.google.android.apps.maps": "Maps", "com.olacabs.customer": "Ola", "com.grofers.customerapp": "Blinkit", "com.zeptoconsumerapp": "Zepto",
  "com.phonepe.app": "PhonePe", "com.google.android.apps.nbu.paisa.user": "Google Pay",
};
