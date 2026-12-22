import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));
vi.mock("next/headers", () => ({ cookies: async () => ({ toString: () => "helix_session=abc" }) }));
const { redirect } = vi.hoisted(() => ({
  redirect: vi.fn(() => {
    throw new Error("NEXT_REDIRECT");
  }),
}));
vi.mock("next/navigation", () => ({ redirect }));

import { ApiError } from "./problem";
import { serverApi } from "./server";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  redirect.mockClear();
});

const reply = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

describe("serverApi", () => {
  it("forwards the visitor's cookie to API_ORIGIN", async () => {
    vi.stubEnv("API_ORIGIN", "http://api:8000");
    const fetch = vi.fn().mockResolvedValue(reply(200, { ok: 1 }));
    vi.stubGlobal("fetch", fetch);
    expect(await serverApi("/auth/me")).toEqual({ ok: 1 });
    const [url, init] = fetch.mock.calls[0];
    expect(url).toBe("http://api:8000/api/v1/auth/me");
    expect(init.headers.cookie).toBe("helix_session=abc");
  });

  it("sends an expired session to /login", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(reply(401, { detail: "expired" })));
    await expect(serverApi("/documents")).rejects.toThrow("NEXT_REDIRECT");
    expect(redirect).toHaveBeenCalledWith("/login");
  });

  it("throws other failures as ApiError", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(reply(500, { detail: "boom" })));
    await expect(serverApi("/documents")).rejects.toBeInstanceOf(ApiError);
    expect(redirect).not.toHaveBeenCalled();
  });
});
