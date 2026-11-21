import { readFile } from "node:fs/promises";
import { connection } from "next/server";
import { manifest, samplePath } from "@/lib/voicelab";

const TYPES: Record<string, string> = { mp3: "audio/mpeg", wav: "audio/wav", ogg: "audio/ogg", m4a: "audio/mp4", pcm: "application/octet-stream" };

// GET /api/voices            -> manifest
// GET /api/voices?file=<rel> -> the audio file
export async function GET(req: Request) {
  await connection();
  const rel = new URL(req.url).searchParams.get("file");
  if (!rel) return Response.json({ samples: await manifest().catch(() => []) });
  const full = await samplePath(rel);
  if (!full) return new Response("not found", { status: 404 });
  try {
    const buf = await readFile(full);
    const ext = full.split(".").pop()?.toLowerCase() ?? "";
    return new Response(buf, { headers: { "content-type": TYPES[ext] ?? "application/octet-stream", "cache-control": "no-store" } });
  } catch {
    return new Response("not found", { status: 404 });
  }
}
