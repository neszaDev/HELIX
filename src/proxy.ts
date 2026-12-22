import { type NextRequest, NextResponse } from "next/server";

/** Optimistic check only: the API still authorises every request with the session itself. */
export function proxy(req: NextRequest) {
  if (!req.cookies.has("helix_session")) return NextResponse.redirect(new URL("/login", req.url));
  if (req.nextUrl.pathname === "/") return NextResponse.redirect(new URL("/knowledge", req.url));
  return NextResponse.next();
}

export const config = {
  matcher: ["/((?!api/|login|register|_next/static|_next/image|favicon.ico).*)"],
};
