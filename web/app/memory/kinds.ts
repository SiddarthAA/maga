// Shared by the page and the graph canvas (the canvas module needs window, so it can't hold these).
export type GFact = { id: string; text: string; kind: string; ts?: number; scope?: string };
export type GNode = { id: string; label: string; kind: string; scope: "personal" | "household"; facts: GFact[]; names?: string[] };
export type Graph = {
  nodes: GNode[]; edges: { src: string; dst: string; rel: string }[]; center: string; fact_nodes: Record<string, string[]>;
  stats: { facts: number; tokens: number; by_kind: Record<string, number>; household: number; personal: number; growth: { day: string; n: number }[] };
};

// Cluster colours by node kind (data-vis palette, tuned to sit with the apple-green primary).
export const KINDS: Record<string, [string, string]> = {
  person: ["People", "#7CC242"], medication: ["Medicines", "#2FA39A"], place: ["Places", "#F2A93B"],
  doctor: ["Doctors", "#4C8BF5"], condition: ["Conditions", "#D9738C"], routine: ["Routines", "#9B7BD8"],
};
const ALIAS: Record<string, string> = { people: "person", contact: "person", relation: "person", medicine: "medication", medicines: "medication", medications: "medication", places: "place", doctors: "doctor", conditions: "condition", routines: "routine", habit: "routine" };
export const kindOf = (k: string) => ALIAS[k] ?? k;
