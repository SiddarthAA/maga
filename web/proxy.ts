import { NextResponse, type NextRequest } from "next/server";

// Only the tailnet owner gets in. `tailscale serve` sets Tailscale-User-Login on every proxied
// request (and strips client-sent copies). CONTROL_OWNER is set by web/run.
// Fails closed: no owner configured means nobody gets in, unless a local reviewer explicitly opens it
// with MAGA_WEB_OPEN=1 (only honoured when CONTROL_OWNER is unset; keep the server on 127.0.0.1 then).
export function proxy(req: NextRequest) {
  const owner = process.env.CONTROL_OWNER;
  if (!owner && process.env.MAGA_WEB_OPEN === "1") return NextResponse.next();
  if (owner && req.headers.get("tailscale-user-login") === owner) return NextResponse.next();
  return new NextResponse("forbidden", { status: 403 });
}
