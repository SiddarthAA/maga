"use client";

import { ArrowUp } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type { Agent, Post } from "@/lib/sources";

const strip = (body: string) => body.replace(/^\[[\w-]+\]\s*/, "");
const time = (iso: string) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

export default function Home() {
  const [posts, setPosts] = useState<Post[] | null>(null);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [open, setOpen] = useState<Set<number>>(new Set());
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
  const feed = (posts ?? []).filter((p) => p.handle === "sid" || p.handle === "lead" || p.tags.includes("sid")).slice(-50);
  useEffect(() => { end.current?.scrollIntoView(); }, [feed.length]);

  async function send(e: React.FormEvent) {
    e.preventDefault();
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
    <main className="mx-auto flex h-dvh w-full max-w-xl flex-col">
      <header className="flex items-center justify-between border-b px-4 py-3">
        <span className="flex items-baseline gap-3">
          <span className="text-sm font-semibold tracking-tight">Maga</span>
          <a href="/voices" className="text-xs text-muted-foreground underline-offset-2 hover:underline">voices</a>
        </span>
        <div className="flex gap-2.5 font-mono text-[11px] text-muted-foreground">
          {agents.map((a) => (
            <span key={a.handle} className="flex items-center gap-1" title={a.running ? "running" : a.started ? "stopped" : "not started"}>
              <span className={`size-1.5 rounded-full ${a.running ? "bg-emerald-500" : a.started ? "bg-muted-foreground/60" : "bg-border"}`} />
              {a.handle}
            </span>
          ))}
        </div>
      </header>

      <div className="flex-1 space-y-5 overflow-y-auto px-4 py-5 text-[15px] leading-relaxed">
        {posts === null && !err && <p className="text-sm text-muted-foreground">Connecting…</p>}
        {feed.map((p) => {
          const mine = p.handle === "sid";
          const body = strip(p.body);
          const long = body.length > 280;
          const expanded = open.has(p.id);
          return (
            <div key={p.id} className={mine ? "flex justify-end" : ""}>
              <div className={mine ? "max-w-[85%] rounded-md bg-foreground px-3 py-2 text-background" : "max-w-full"}>
                {!mine && (
                  <div className="mb-1 flex gap-2 font-mono text-[11px] text-muted-foreground">
                    <button type="button" onClick={() => p.handle !== "lead" && setText(`#${p.handle} `)}>{p.handle}</button>
                    <span>{time(p.at)}</span>
                  </div>
                )}
                <p className={`whitespace-pre-wrap break-words ${long && !expanded ? "line-clamp-4" : ""}`}>{body}</p>
                {long && (
                  <button type="button" className="mt-1 text-xs text-muted-foreground underline-offset-2 hover:underline"
                    onClick={() => setOpen((s) => { const n = new Set(s); if (n.has(p.id)) n.delete(p.id); else n.add(p.id); return n; })}>
                    {expanded ? "less" : "more"}
                  </button>
                )}
              </div>
            </div>
          );
        })}
        <div ref={end} />
      </div>

      {err && <p className="px-4 pb-1 font-mono text-xs text-destructive">{err}</p>}
      <form onSubmit={send} className="flex gap-2 border-t px-3 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
        <Input value={text} onChange={(e) => setText(e.target.value)} placeholder="Message lead" className="h-10 text-[15px]" enterKeyHint="send" />
        <Button type="submit" size="icon" className="size-10 shrink-0" disabled={sending || !text.trim()} aria-label="Send">
          <ArrowUp />
        </Button>
      </form>
    </main>
  );
}
