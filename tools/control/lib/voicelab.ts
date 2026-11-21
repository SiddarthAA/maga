// Voice lab samples written by the voice session: <dir>/manifest.json + audio files.
// Looks in the main checkout first, then the voice worktree (both gitignored server/data).
import { access, readFile } from "node:fs/promises";
import path from "node:path";

export type Sample = {
  id: string; provider: string; model?: string; voice: string; settings?: unknown;
  sentence_id: string; text?: string; file: string; ttfb_ms?: number; total_ms?: number; chars?: number; cost_note?: string;
};

const REPO = path.resolve(process.cwd(), "../.."); // tools/control -> repo root
const CANDIDATES = [path.join(REPO, "server/data/voice_lab"), path.join(`${REPO}-voice`, "server/data/voice_lab")];

export async function labDir(): Promise<string | null> {
  for (const d of CANDIDATES) {
    try { await access(path.join(d, "manifest.json")); return d; } catch { /* try next */ }
  }
  return null;
}

export async function manifest(): Promise<Sample[]> {
  const d = await labDir();
  if (!d) return [];
  const raw = JSON.parse(await readFile(path.join(d, "manifest.json"), "utf8"));
  return Array.isArray(raw) ? raw : (raw.samples ?? []);
}

// Resolve a manifest-relative file safely inside the lab dir (no traversal).
export async function samplePath(rel: string): Promise<string | null> {
  const d = await labDir();
  if (!d) return null;
  const full = path.resolve(d, rel);
  return full.startsWith(d + path.sep) ? full : null;
}
