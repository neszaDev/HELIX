import { NextRequest } from "next/server";
import { getRedirectUrl, unstable_doesMiddlewareMatch } from "next/experimental/testing/server";
import { describe, expect, it } from "vitest";

import { config, proxy } from "./proxy";

const req = (path: string, cookie?: string) =>
  new NextRequest(`http://localhost:3000${path}`, cookie ? { headers: { cookie } } : undefined);

describe("proxy", () => {
  it("sends a signed-out visitor to /login", () => {
    const res = proxy(req("/knowledge"));
    expect(res.status).toBe(307);
    expect(getRedirectUrl(res)).toBe("http://localhost:3000/login");
  });

  it("sends a signed-in visitor from / to /knowledge", () => {
    const res = proxy(req("/", "helix_session=abc"));
    expect(getRedirectUrl(res)).toBe("http://localhost:3000/knowledge");
  });

  it("lets a signed-in visitor through", () => {
    const res = proxy(req("/knowledge", "helix_session=abc"));
    expect(getRedirectUrl(res)).toBeNull();
  });

  it.each(["/login", "/register", "/api/v1/health", "/_next/static/x.css", "/favicon.ico"])(
    "does not run on %s",
    (url) => {
      expect(unstable_doesMiddlewareMatch({ config, url })).toBe(false);
    },
  );

  it.each(["/", "/knowledge", "/knowledge/abc"])("runs on %s", (url) => {
    expect(unstable_doesMiddlewareMatch({ config, url })).toBe(true);
  });
});
