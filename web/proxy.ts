import { NextResponse, type NextRequest } from "next/server";

// The access gate (Next's proxy, formerly middleware): every request, pages and /api alike, passes through here.
// The app has no login, so it fails closed: 403 unless one of these holds.
//  - Our deployment: web/run sets CONTROL_OWNER to the tailnet owner, and `tailscale serve` adds Tailscale-User-Login
//    to each proxied request (stripping any copy a client sends). Only that login gets in.
//  - Local review: MAGA_WEB_OPEN=1 opens it to anyone who can reach the server, so bind it to 127.0.0.1.
//    It is ignored whenever CONTROL_OWNER is set, so it can't widen the tailnet gate.
export function proxy(req: NextRequest) {
  const owner = process.env.CONTROL_OWNER;
  if (!owner && process.env.MAGA_WEB_OPEN === "1") return NextResponse.next();
  if (owner && req.headers.get("tailscale-user-login") === owner) return NextResponse.next();
  return new NextResponse("forbidden", { status: 403 });
}
