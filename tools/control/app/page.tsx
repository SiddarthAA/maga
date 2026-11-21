"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import type { Agent, Post } from "@/lib/sources";

const strip = (body: string) => body.replace(/^\[[\w-]+\]\s*/, "");

export default function Home() {
  const [posts, setPosts] = useState<Post[]>([]);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [err, setErr] = useState("");
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const end = useRef<HTMLDivElement>(null);

  const load = useCallback(async () => {
    try {
      const j = await (await fetch("/api/state", { cache: "no-store" })).json();
      if (j.error) throw new Error(j.error);
      setPosts(j.posts);
      setAgents(j.agents);
      setErr("");
    } catch (e) {
      setErr(String(e));
    }
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(load, 10_000);
    return () => clearInterval(t);
  }, [load]);

  // Only what Sid needs: his messages, lead's replies, and anything asking #sid.
  const feed = posts.filter((p) => p.handle === "sid" || p.handle === "lead" || p.tags.includes("sid")).slice(-50);
  useEffect(() => end.current?.scrollIntoView(), [feed.length]);

  async function send() {
    const t = text.trim();
    if (!t) return;
    setSending(true);
    try {
      const body = /(?<![\w-])#[A-Za-z]/.test(t) ? t : `#lead ${t}`; // untagged goes to lead
      const r = await fetch("/api/post", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ text: body }) });
      if (!r.ok) throw new Error((await r.json()).error);
      setText("");
      await load();
    } catch (e) {
      setErr(String(e));
    } finally {
      setSending(false);
    }
  }

  return (
    <main className="mx-auto flex h-dvh w-full max-w-2xl flex-col">
      <header className="flex flex-wrap gap-x-3 gap-y-1 border-b px-4 py-3 text-xs text-muted-foreground">
        {agents.map((a) => (
          <span key={a.handle} className="flex items-center gap-1">
            <span className={`size-1.5 rounded-full ${a.running ? "bg-green-500" : a.started ? "bg-muted-foreground" : "bg-border"}`} />
            {a.handle}
          </span>
        ))}
      </header>

      <div className="flex-1 space-y-4 overflow-y-auto px-4 py-4 text-sm">
        {feed.map((p) => (
          <div key={p.id} className={p.handle === "sid" ? "text-right" : ""}
            onClick={() => p.handle !== "sid" && p.handle !== "lead" && setText(`#${p.handle} `)}>
            {p.handle !== "sid" && <div className="mb-0.5 text-xs text-muted-foreground">{p.handle}</div>}
            <p className={`inline-block max-w-[85%] whitespace-pre-wrap break-words text-left ${p.handle === "sid" ? "rounded-2xl bg-muted px-3 py-2" : ""}`}>
              {strip(p.body)}
            </p>
          </div>
        ))}
        <div ref={end} />
      </div>

      {err && <p className="px-4 pb-1 text-xs text-destructive">{err}</p>}
      <div className="flex gap-2 border-t p-3">
        <Textarea value={text} onChange={(e) => setText(e.target.value)} rows={1} placeholder="Message lead"
          className="min-h-10 resize-none" onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} />
        <Button onClick={send} disabled={sending || !text.trim()}>Send</Button>
      </div>
    </main>
  );
}
