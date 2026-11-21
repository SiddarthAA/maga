"use client";

import { useEffect, useMemo, useState } from "react";
import type { Sample } from "@/lib/voicelab";

// One card per voice; each card plays the same sentences, so voices compare like for like.
export default function Voices() {
  const [samples, setSamples] = useState<Sample[] | null>(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    fetch("/api/voices", { cache: "no-store" }).then((r) => r.json())
      .then((j) => setSamples(j.samples ?? [])).catch((e) => setErr(String(e)));
  }, []);

  const voices = useMemo(() => {
    const m = new Map<string, Sample[]>();
    for (const s of samples ?? []) {
      const k = `${s.provider} · ${s.voice}${s.model ? ` · ${s.model}` : ""}`;
      m.set(k, [...(m.get(k) ?? []), s]);
    }
    for (const list of m.values()) list.sort((a, b) => a.sentence_id.localeCompare(b.sentence_id));
    return [...m.entries()].sort(([a], [b]) => a.localeCompare(b));
  }, [samples]);

  return (
    <main className="mx-auto w-full max-w-xl px-4 py-5">
      <div className="mb-4 flex items-baseline justify-between">
        <h1 className="text-sm font-semibold tracking-tight">Maga voices</h1>
        <a href="/" className="text-xs text-muted-foreground underline-offset-2 hover:underline">back</a>
      </div>
      {err && <p className="font-mono text-xs text-destructive">{err}</p>}
      {samples === null && !err && <p className="text-sm text-muted-foreground">Loading…</p>}
      {samples?.length === 0 && <p className="text-sm text-muted-foreground">No samples yet. The voice session is generating them.</p>}
      <div className="space-y-6">
        {voices.map(([name, list]) => (
          <section key={name} className="border-t pt-4">
            <h2 className="mb-2 font-mono text-xs">{name}</h2>
            <div className="space-y-3">
              {list.map((s) => (
                <div key={s.id}>
                  <div className="mb-1 flex gap-2 font-mono text-[11px] text-muted-foreground">
                    <span>{s.sentence_id}</span>
                    {s.ttfb_ms != null && <span>first audio {Math.round(s.ttfb_ms)} ms</span>}
                  </div>
                  {s.text && <p className="mb-1 text-[13px] leading-snug">{s.text}</p>}
                  <audio controls preload="none" className="h-9 w-full" src={`/api/voices?file=${encodeURIComponent(s.file)}`} />
                </div>
              ))}
            </div>
          </section>
        ))}
      </div>
    </main>
  );
}
