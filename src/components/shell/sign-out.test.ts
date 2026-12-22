// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";

import { signOut } from "./sign-out";

const problem = (status: number, detail: string) =>
  new Response(JSON.stringify({ status, detail }), {
    status,
    headers: { "content-type": "application/problem+json" },
  });

afterEach(() => vi.unstubAllGlobals());

describe("signOut", () => {
  it("succeeds when the server ends the session", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null, { status: 204 })));
    expect(await signOut()).toBeNull();
  });

  it("treats an already-ended session as signed out", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(problem(401, "Sign in to continue.")));
    expect(await signOut()).toBeNull();
  });

  it("reports any other failure instead of pretending", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(problem(503, "Service unavailable.")));
    expect(await signOut()).toBe("Service unavailable.");
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("offline")));
    expect(await signOut()).toMatch(/Can't reach the server/);
  });
});
