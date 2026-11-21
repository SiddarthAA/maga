"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import type { Agent, Commit, Post } from "@/lib/sources";

type State = { posts: Post[]; agents: Agent[]; commits: Commit[]; at: string };

const ago = (iso: string) => {
  const s = Math.max(0, (Date.now() - Date.parse(iso)) / 1000);
  return s < 60 ? `${Math.round(s)}s` : s < 3600 ? `${Math.round(s / 60)}m` : `${Math.round(s / 3600)}h`;
};
const strip = (body: string) => body.replace(/^\[[\w-]+\]\s*/, "");

function PostCard({ p, action }: { p: Post; action?: React.ReactNode }) {
  return (
    <div className="rounded-lg border p-3 text-sm">
      <div className="mb-1 flex flex-wrap items-center gap-1.5">
        <Badge variant={p.handle === "sid" ? "default" : "secondary"}>{p.handle}</Badge>
        {p.tags.map((t) => <Badge key={t} variant="outline">#{t}</Badge>)}
        <span className="ml-auto text-xs text-muted-foreground">{ago(p.at)}</span>
      </div>
      <p className="whitespace-pre-wrap break-words">{strip(p.body)}</p>
      {action}
    </div>
  );
}

export default function Home() {
  const [s, setS] = useState<State | null>(null);
  const [err, setErr] = useState("");
  const [tab, setTab] = useState("chat");
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const chatEnd = useRef<HTMLDivElement>(null);

  const load = useCallback(async () => {
    try {
      const j = await (await fetch("/api/state", { cache: "no-store" })).json();
      if (j.error) throw new Error(j.error);
      setS(j);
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

  const posts = s?.posts ?? [];
  const chat = posts.filter((p) => p.handle === "sid" || p.handle === "lead").slice(-40);
  // A question to #sid counts as answered once Sid posts something tagging that handle afterwards.
  const asks = posts
    .filter((p) => p.handle !== "sid" && p.tags.includes("sid"))
    .map((p) => ({ p, answered: posts.some((q) => q.handle === "sid" && q.id > p.id && q.tags.includes(p.handle)) }))
    .reverse();
  const open = asks.filter((a) => !a.answered).length;

  useEffect(() => { if (tab === "chat") chatEnd.current?.scrollIntoView(); }, [tab, chat.length]);

  async function send() {
    const t = text.trim();
    if (!t) return;
    setSending(true);
    try {
      // No tag means it's for the lead session.
      const body = /(?<![\w-])#[A-Za-z]/.test(t) ? t : `#lead ${t}`;
      const r = await fetch("/api/post", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ text: body }) });
      const j = await r.json();
      if (!r.ok) throw new Error(j.error);
      setText("");
      await load();
    } catch (e) {
      setErr(String(e));
    } finally {
      setSending(false);
    }
  }

  return (
    <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-3 p-3">
      <header className="flex items-center gap-2">
        <h1 className="text-lg font-semibold">Maga control</h1>
        <span className="ml-auto text-xs text-muted-foreground">{s ? `updated ${ago(s.at)} ago` : "loading…"}</span>
        <Button size="sm" variant="outline" onClick={load}>Refresh</Button>
      </header>
      {err && <p className="rounded-md bg-destructive/10 p-2 text-sm text-destructive">{err}</p>}

      <Tabs value={tab} onValueChange={(v) => setTab(String(v))} className="flex-1">
        <TabsList className="w-full">
          <TabsTrigger value="chat">Chat</TabsTrigger>
          <TabsTrigger value="you">You{open > 0 && <Badge variant="destructive" className="ml-1">{open}</Badge>}</TabsTrigger>
          <TabsTrigger value="agents">Agents</TabsTrigger>
          <TabsTrigger value="board">Board</TabsTrigger>
          <TabsTrigger value="code">Code</TabsTrigger>
        </TabsList>

        <TabsContent value="chat" className="flex flex-col gap-2">
          <p className="text-xs text-muted-foreground">You and the lead session. Untagged messages go to #lead; add #voice, #web… to talk to a session directly.</p>
          {chat.map((p) => (
            <div key={p.id} className={p.handle === "sid" ? "ml-8" : "mr-8"}><PostCard p={p} /></div>
          ))}
          <div ref={chatEnd} />
          <div className="sticky bottom-0 flex flex-col gap-2 bg-background pt-2 pb-1">
            <Textarea value={text} onChange={(e) => setText(e.target.value)} placeholder="Tell lead what to do next…" rows={3}
              onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) send(); }} />
            <Button onClick={send} disabled={sending || !text.trim()}>{sending ? "Sending…" : "Send"}</Button>
          </div>
        </TabsContent>

        <TabsContent value="you" className="flex flex-col gap-2">
          <p className="text-xs text-muted-foreground">Posts tagging #sid. Reply opens the chat box tagged to that session.</p>
          {asks.length === 0 && <p className="text-sm text-muted-foreground">Nothing needs you right now.</p>}
          {asks.map(({ p, answered }) => (
            <div key={p.id} className={answered ? "opacity-50" : ""}>
              <PostCard p={p} action={
                <Button size="sm" variant={answered ? "ghost" : "default"} className="mt-2"
                  onClick={() => { setText(`#${p.handle} `); setTab("chat"); }}>
                  {answered ? "Answered · reply again" : "Reply"}
                </Button>
              } />
            </div>
          ))}
        </TabsContent>

        <TabsContent value="agents" className="flex flex-col gap-2">
          {s?.agents.map((a) => (
            <Card key={a.handle} size="sm">
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  {a.handle}
                  <Badge variant={a.running ? "default" : a.started ? "secondary" : "outline"}>
                    {a.running ? "running" : a.started ? "stopped" : "not started"}
                  </Badge>
                  {a.dirty > 0 && <Badge variant="outline">{a.dirty} uncommitted</Badge>}
                </CardTitle>
                <CardDescription>
                  {a.started ? (a.lastCommit ?? "no commits") : `start it: tools/session ${a.handle}`}
                </CardDescription>
              </CardHeader>
              <CardContent className="flex flex-col gap-2 text-sm">
                {a.status
                  ? <pre className="whitespace-pre-wrap break-words rounded-md bg-muted p-2 font-mono text-xs">{a.status}</pre>
                  : <p className="text-xs text-muted-foreground">No .board/status.md yet.</p>}
                {a.lastPost && <p className="text-xs"><span className="text-muted-foreground">Last post {ago(a.lastPost.at)} ago:</span> {strip(a.lastPost.body).slice(0, 240)}</p>}
              </CardContent>
            </Card>
          ))}
        </TabsContent>

        <TabsContent value="board" className="flex flex-col gap-2">
          {[...posts].reverse().map((p) => <PostCard key={p.id} p={p} />)}
        </TabsContent>

        <TabsContent value="code" className="flex flex-col gap-2">
          {s?.commits.map((c) => (
            <div key={c.hash} className="rounded-lg border p-3 text-sm">
              <div className="mb-1 flex items-center gap-1.5">
                <Badge variant="secondary">{c.handle}</Badge>
                <code className="text-xs">{c.hash}</code>
                <span className="ml-auto text-xs text-muted-foreground">{c.when}</span>
              </div>
              <p className="font-medium">{c.subject}</p>
              <p className="mt-1 break-all font-mono text-xs text-muted-foreground">
                {c.files.slice(0, 6).join("  ")}{c.files.length > 6 && `  +${c.files.length - 6} more`}
              </p>
            </div>
          ))}
        </TabsContent>
      </Tabs>
    </main>
  );
}
