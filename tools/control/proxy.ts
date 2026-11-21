import { NextResponse, type NextRequest } from "next/server";

// Only the tailnet owner gets in. `tailscale serve` sets Tailscale-User-Login on every proxied
// request (and strips client-sent copies). CONTROL_OWNER is set by tools/control/run.
// Fails closed: no owner configured means nobody gets in.
export function proxy(req: NextRequest) {
  const owner = process.env.CONTROL_OWNER;
  if (owner && req.headers.get("tailscale-user-login") === owner) return NextResponse.next();
  return new NextResponse("forbidden", { status: 403 });
}
