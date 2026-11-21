import { connection } from "next/server";
import { agents, board } from "@/lib/sources";

export async function GET() {
  await connection(); // always fresh, never prerendered
  try {
    const [posts, a] = await Promise.all([board(), agents()]);
    return Response.json({ posts, agents: a });
  } catch (e) {
    return Response.json({ error: String(e) }, { status: 500 });
  }
}
