// One runnable check for how task steps and questions are tidied: bun web/lib/tidy.check.ts
import { tidy } from "../app/tasks";
const c = (a: string, b: string, f = false) => { const r = tidy(a); console.assert(r.text === b && r.failed === f, JSON.stringify(a), "->", JSON.stringify(r)); };
c("Amma, shall I book the Uber Auto? About .", "Amma, shall I book the Uber Auto?");
c("Amma, shall I book the Uber Auto? About ₹140-190.", "Amma, shall I book the Uber Auto? About ₹140-190.");
c("Clear location text Clear location text", "Clear location text");
c("Tapped t (failed)", "Tapped a key", true);
c("Waiting for your OK: Amma, shall I book the Uber Auto? About .", "Waiting for your OK: Amma, shall I book the Uber Auto?");
c("Opened Uber", "Opened Uber");
console.log("tidy ok");
