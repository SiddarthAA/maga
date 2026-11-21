import { connection } from "next/server";
import { agents, board, commits } from "@/lib/sources";

export async function GET() {
  await connection(); // always fresh, never prerendered
  try {
    const posts = await board();
    const [a, c] = await Promise.all([agents(posts), commits()]);
    return Response.json({ posts, agents: a, commits: c, at: new Date().toISOString() });
  } catch (e) {
    return Response.json({ error: String(e) }, { status: 500 });
  }
}
