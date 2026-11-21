import { post } from "@/lib/sources";

export async function POST(req: Request) {
  const { text } = await req.json().catch(() => ({}));
  if (typeof text !== "string" || !text.trim() || text.length > 4000) {
    return Response.json({ error: "text required (max 4000 chars)" }, { status: 400 });
  }
  try {
    await post(text.trim());
    return Response.json({ ok: true });
  } catch (e) {
    return Response.json({ error: String(e) }, { status: 502 });
  }
}
