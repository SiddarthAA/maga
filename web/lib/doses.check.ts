// One runnable check for the dose-slot rule: bun web/lib/doses.check.ts
import { dueOf, slots } from "./maga";
const IST = 5.5 * 3600, day = 20414; // a day index; 00:00 IST of that day:
const at = (d: number, h: number, m = 0) => d * 86400 - IST + h * 3600 + m * 60;
const med = { name: "Metformin", dose: "500 mg", times: ["21:00"], food: "", purpose: "", prescribed_by: "" };
const dayOf = (doses: { medication: string; status: "taken" | "missed"; ts: number }[]) => ({ meds: [med], doses, alerts: [], memories: [], settings: {} });
// missed at 21:30, then taken at 21:50: the latest wins
let s = slots(dayOf([{ medication: "Metformin", status: "missed", ts: at(day, 21, 30) }, { medication: "Metformin", status: "taken", ts: at(day, 21, 50) }]), 23 * 60, day);
console.assert(s[0].status === "taken", "latest entry wins", s[0]);
// logged at 00:40 the next day: belongs to yesterday's 21:00, not today's
console.assert(JSON.stringify(dueOf(at(day + 1, 0, 40), ["21:00"])) === JSON.stringify([day, "21:00"]), "after midnight is last night's");
s = slots(dayOf([{ medication: "Metformin", status: "taken", ts: at(day + 1, 0, 40) }]), 10 * 60, day + 1);
console.assert(s[0].status === "due", "today's 21:00 is still due", s[0]);
console.log("dose slots ok");
