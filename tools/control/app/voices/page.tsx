"use client";

import { useEffect, useMemo, useState } from "react";
import type { Sample } from "@/lib/voicelab";

// One card per voice; each card plays the same sentences, so voices compare like for like.
export default function Voices() {
  const [samples, setSamples] = useState<Sample[] | null>(null);
  const [err, setErr] = useState("");
  const [provider, setProvider] = useState("picks");
  const [sentence, setSentence] = useState("s2");

  useEffect(() => {
    fetch("/api/voices", { cache: "no-store" }).then((r) => r.json())
      .then((j) => setSamples(j.samples ?? [])).catch((e) => setErr(String(e)));
  }, []);

  const voices = useMemo(() => {
    const m = new Map<string, Sample[]>();
    for (const s of samples ?? []) {
      const pick = (s as Sample & { pick?: string }).pick;
      if (provider === "picks" ? !pick : provider !== "all" && s.provider !== provider) continue;
      if (sentence !== "all" && !s.sentence_id.startsWith(sentence)) continue;
      const persona = (s as Sample & { persona?: string }).persona;
      const k = `${pick ? `★ ${pick} · ` : ""}${s.provider} · ${s.voice}${s.model ? ` · ${s.model}` : ""}${persona ? ` · ${persona}` : ""}`;
      m.set(k, [...(m.get(k) ?? []), s]);
    }
    for (const list of m.values()) list.sort((a, b) => a.sentence_id.localeCompare(b.sentence_id));
    return [...m.entries()].sort(([a], [b]) => a.localeCompare(b));
  }, [samples, provider, sentence]);
  const providers = [...new Set((samples ?? []).map((s) => s.provider))].sort();
  const sentences = [...new Set((samples ?? []).map((s) => s.sentence_id.slice(0, 2)))].sort();

  return (
    <main className="mx-auto w-full max-w-xl px-4 py-5">
      <div className="mb-4 flex items-baseline justify-between">
        <h1 className="text-sm font-semibold tracking-tight">Maga voices</h1>
        <a href="/" className="text-xs text-muted-foreground underline-offset-2 hover:underline">back</a>
      </div>
      <div className="mb-4 flex gap-2 font-mono text-xs">
        <select value={provider} onChange={(e) => setProvider(e.target.value)} className="rounded-md border bg-background px-2 py-1">
          <option value="picks">★ shortlist</option>
          <option value="all">all providers</option>
          {providers.map((p) => <option key={p} value={p}>{p}</option>)}
        </select>
        <select value={sentence} onChange={(e) => setSentence(e.target.value)} className="rounded-md border bg-background px-2 py-1">
          <option value="all">all sentences</option>
          {sentences.map((x) => <option key={x} value={x}>{x}</option>)}
        </select>
        <span className="self-center text-muted-foreground">{voices.length} voices</span>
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
