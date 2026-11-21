import { connection } from "next/server";

// Every browser call goes through here to the backend (the browser can't reach 127.0.0.1:8700).
const BASE = process.env.MAGA_BACKEND ?? "http://127.0.0.1:8700";

async function forward(req: Request, ctx: RouteContext<"/api/[...path]">) {
  await connection();
  const { path } = await ctx.params;
  if (path[0] !== "v1") return Response.json({ error: "not found" }, { status: 404 });
  const target = `${BASE}/${path.map(encodeURIComponent).join("/")}${new URL(req.url).search}`;
  const body = req.method === "GET" || req.method === "HEAD" ? undefined : await req.text();
  try {
    const r = await fetch(target, { method: req.method, body, headers: { "content-type": "application/json" }, cache: "no-store" });
    return new Response(r.body, { status: r.status, headers: { "content-type": r.headers.get("content-type") ?? "application/json" } });
  } catch {
    return Response.json({ error: "backend unreachable" }, { status: 502 });
  }
}

export { forward as GET, forward as POST, forward as PATCH, forward as DELETE };
