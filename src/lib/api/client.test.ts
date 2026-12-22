// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";

import { api, apiStream } from "./client";
import { ApiError } from "./problem";

function reply(status: number, body?: unknown, type = "application/problem+json") {
  const text = body === undefined ? null : typeof body === "string" ? body : JSON.stringify(body);
  return new Response(text, { status, headers: text ? { "content-type": type } : {} });
}

function stub(make: () => Response | Error) {
  const fn = vi.fn(() => {
    const response = make();
    return response instanceof Error ? Promise.reject(response) : Promise.resolve(response);
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

afterEach(() => {
  vi.unstubAllGlobals();
  document.cookie = "helix_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});

describe("api", () => {
  it("adds CSRF header on POST, not on GET", async () => {
    document.cookie = "helix_csrf=tok";
    const fetch = stub(() => reply(200, { ok: true }, "application/json"));
    await api("/documents", { method: "POST", json: {} });
    await api("/documents");
    const [post, get] = fetch.mock.calls as unknown as [string, RequestInit][];
    expect(post[0]).toBe("/api/v1/documents");
    expect(new Headers(post[1].headers).get("X-CSRF-Token")).toBe("tok");
    expect(new Headers(get[1].headers).get("X-CSRF-Token")).toBeNull();
    expect(post[1].credentials).toBe("same-origin");
  });

  it("serializes json bodies", async () => {
    const fetch = stub(() => reply(200, {}, "application/json"));
    await api("/auth/login", { method: "POST", json: { email: "a@b.c" } });
    const [, init] = fetch.mock.calls[0] as unknown as [string, RequestInit];
    expect(new Headers(init.headers).get("content-type")).toBe("application/json");
    expect(init.body).toBe('{"email":"a@b.c"}');
  });

  it("parses problem details into ApiError", async () => {
    stub(() => reply(409, { title: "Conflict", code: "already_decided", detail: "x", request_id: "r" }));
    const err = await api("/x", { method: "POST" }).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 409, code: "already_decided", detail: "x", requestId: "r" });
  });

  it("401 raises ApiError with code", async () => {
    stub(() => reply(401, { code: "unauthenticated", detail: "Sign in." }));
    await expect(api("/auth/me")).rejects.toMatchObject({ status: 401, code: "unauthenticated" });
  });

  it("non-JSON error body", async () => {
    stub(() => reply(502, "<html>bad gateway</html>", "text/html"));
    await expect(api("/x")).rejects.toMatchObject({ status: 502, code: "http_502" });
  });

  it("network failure", async () => {
    stub(() => new TypeError("Failed to fetch"));
    await expect(api("/x")).rejects.toMatchObject({ status: 0, code: "network" });
  });

  it("204 returns undefined", async () => {
    stub(() => reply(204));
    await expect(api("/auth/logout", { method: "POST" })).resolves.toBeUndefined();
  });
});

describe("apiStream", () => {
  it("sends CSRF and returns the body", async () => {
    document.cookie = "helix_csrf=tok";
    const fetch = stub(() => new Response("event: run\ndata: {}\n\n", { headers: { "content-type": "text/event-stream" } }));
    const body = await apiStream("/conversations/c/messages", { content: "hi" });
    const [[url, init]] = fetch.mock.calls as unknown as [string, RequestInit][];
    expect(url).toBe("/api/v1/conversations/c/messages");
    expect(init.method).toBe("POST");
    expect(new Headers(init.headers).get("X-CSRF-Token")).toBe("tok");
    expect(new Headers(init.headers).get("Accept")).toBe("text/event-stream");
    expect(init.body).toBe('{"content":"hi"}');
    expect(await new Response(body).text()).toBe("event: run\ndata: {}\n\n");
  });

  it("throws ApiError with code on 429", async () => {
    stub(() => reply(429, { code: "quota_exceeded", detail: "All free models are cooling down." }));
    const err = await apiStream("/conversations/c/messages", { content: "hi" }).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).code).toBe("quota_exceeded");
  });
});
