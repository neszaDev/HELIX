import { describe, expect, it } from "vitest";

import { getApiHealth } from "./health";

const respond = (status: number, body: unknown) => async () =>
  new Response(JSON.stringify(body), { status });

describe("getApiHealth", () => {
  it("reports ok when the API and DB are ready", async () => {
    const result = await getApiHealth(respond(200, { status: "ok", db: "ok" }), "http://api");
    expect(result).toEqual({ ok: true, db: "ok" });
  });

  it("reports the DB error when readiness returns 503", async () => {
    const result = await getApiHealth(
      respond(503, { status: "error", db: "error" }),
      "http://api",
    );
    expect(result).toEqual({ ok: false, db: "error" });
  });

  it("reports unknown when the API is unreachable", async () => {
    const unreachable = async () => {
      throw new TypeError("fetch failed");
    };
    const result = await getApiHealth(unreachable, "http://api");
    expect(result).toEqual({ ok: false, db: "unknown" });
  });

  it("reports unknown when no API origin is configured", async () => {
    const result = await getApiHealth(respond(200, { status: "ok", db: "ok" }), undefined);
    expect(result).toEqual({ ok: false, db: "unknown" });
  });
});
