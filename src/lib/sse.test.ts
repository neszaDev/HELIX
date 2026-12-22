import { describe, expect, it } from "vitest";

import { parseSSE } from "./sse";

const enc = new TextEncoder();
function stream(chunks: string[]) {
  return new ReadableStream<Uint8Array>({
    start(c) {
      for (const s of chunks) c.enqueue(enc.encode(s));
      c.close();
    },
  });
}
async function all(chunks: string[]) {
  const out = [];
  for await (const e of parseSSE(stream(chunks))) out.push(e);
  return out;
}

const RUN = 'id: 1\nevent: run\ndata: {"run_id":"r","code":"RUN-0001","status":"RUNNING"}\n\n';
const PARSED = { event: "run", data: { run_id: "r", code: "RUN-0001", status: "RUNNING" } };

describe("parseSSE", () => {
  it("parses one event", async () => {
    expect(await all([RUN])).toEqual([PARSED]);
  });

  it("parses an event split byte-by-byte", async () => {
    expect(await all([...RUN])).toEqual([PARSED]);
  });

  it("ignores heartbeats", async () => {
    expect(await all([RUN, ": ping\n\n", RUN])).toEqual([PARSED, PARSED]);
  });

  it("joins multi-line data", async () => {
    expect(await all(['event: token\ndata: {"content":\ndata: "a"}\n\n'])).toEqual([
      { event: "token", data: { content: "a" } },
    ]);
  });

  it("accepts CRLF", async () => {
    expect(await all([RUN.replaceAll("\n", "\r\n")])).toEqual([PARSED]);
  });

  it("accepts CRLF split byte-by-byte", async () => {
    expect(await all([...RUN.replaceAll("\n", "\r\n")])).toEqual([PARSED]);
  });

  it("drops a trailing partial frame", async () => {
    expect(await all([RUN, 'event: token\ndata: {"content":"x"}\n'])).toEqual([PARSED]);
  });
});
