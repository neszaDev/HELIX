// @vitest-environment jsdom
import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { initialRun } from "@/components/agent/run-state";
import { ApiError } from "@/lib/api/problem";

import { useRun } from "./use-run";

const m = vi.hoisted(() => ({ api: vi.fn(), apiStream: vi.fn(), refresh: vi.fn() }));
vi.mock("@/lib/api/client", async () => ({ ...(await vi.importActual("@/lib/api/problem")), api: m.api, apiStream: m.apiStream }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: m.refresh }) }));

const enc = new TextEncoder();
const frame = (event: string, data: unknown) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
const body = (...frames: string[]) =>
  new ReadableStream<Uint8Array>({
    start(c) {
      frames.forEach((f) => c.enqueue(enc.encode(f)));
      c.close();
    },
  });
function breaking(first: string) {
  let n = 0;
  return new ReadableStream<Uint8Array>({
    pull(c) {
      if (n++ === 0) c.enqueue(enc.encode(first));
      else c.error(new TypeError("network error"));
    },
  });
}
const RUN = frame("run", { run_id: "r1", code: "RUN-0001", status: "RUNNING" });
const cite = (n: number) => ({ code: `DOC-0${n}`, chunk_id: `c${n}`, document_id: "d", page: null, filename: "f.txt", score: 1 });
const detail = (status: string) => ({
  id: "r1",
  code: "RUN-0001",
  status,
  input: "q",
  conversation_id: "c",
  user_id: "u",
  reasoning_summary: null,
  provider: null,
  model: null,
  iterations: 1,
  input_tokens: 1,
  output_tokens: 1,
  latency_ms: 1,
  error_code: null,
  started_at: "",
  completed_at: null,
  tool_calls: [],
  llm_calls: [],
  messages: status === "COMPLETED" ? [{ id: "m1", role: "assistant", content: "Done", citations: [], created_at: "" }] : [],
});
const awaiting = {
  ...initialRun,
  runId: "r1",
  status: "AWAITING_APPROVAL" as const,
  pending: { toolCallId: "t1", step: 1, tool: "create_support_ticket", args: {}, summary: "s" },
};

beforeEach(() => vi.resetAllMocks());

describe("useRun", () => {
  it("streams events into state and refreshes on done", async () => {
    m.apiStream.mockResolvedValue(
      body(RUN, frame("token", { content: "Hi" }), frame("done", { run_id: "r1", status: "COMPLETED", message_id: "m1" })),
    );
    const { result } = renderHook(() => useRun(initialRun));
    let ok = false;
    await act(async () => {
      ok = await result.current.send("c1", "hello");
    });
    expect(ok).toBe(true);
    expect(m.apiStream).toHaveBeenCalledWith("/conversations/c1/messages", { content: "hello" }, expect.any(AbortSignal));
    await waitFor(() => expect(result.current.busy).toBe(false));
    expect(result.current.run).toMatchObject({ code: "RUN-0001", status: "COMPLETED", answer: "Hi", messageId: "m1" });
    expect(result.current.busy).toBe(false);
    expect(m.refresh).toHaveBeenCalled();
  });

  it("send shows the question live; a refused send clears it", async () => {
    let release: (v: unknown) => void = () => {};
    m.apiStream.mockImplementationOnce(() => new Promise((r) => (release = r)));
    const { result } = renderHook(() => useRun(initialRun));
    let sent: Promise<boolean> = Promise.resolve(true);
    act(() => {
      sent = result.current.send("c1", "hello");
    });
    expect(result.current.question).toEqual({ text: "hello", after: null, convId: "c1" });
    await act(async () => {
      release(Promise.reject(new ApiError(429, "rate_limited", "Slow down.")));
      await sent;
    });
    expect(result.current.question).toBeNull();
  });

  it("quota_exceeded before run sets the notice and returns false", async () => {
    m.apiStream.mockRejectedValue(new ApiError(429, "quota_exceeded", "All free models are cooling down."));
    const { result } = renderHook(() => useRun(initialRun));
    let ok = true;
    await act(async () => {
      ok = await result.current.send("c1", "hello");
    });
    expect(ok).toBe(false);
    expect(result.current.notice).toBe("The free model quota is used up. Try again later.");
    expect(result.current.run.status).toBe("IDLE");
  });

  it("recovers by polling after the stream breaks", async () => {
    m.apiStream.mockResolvedValue(breaking(RUN));
    let release: (v: unknown) => void = () => {};
    m.api
      .mockImplementationOnce(() => new Promise((r) => (release = r)))
      .mockResolvedValueOnce(detail("COMPLETED"));
    const { result } = renderHook(() => useRun(initialRun, { pollMs: 10 }));
    let sent: Promise<boolean> = Promise.resolve(false);
    act(() => {
      sent = result.current.send("c1", "hello");
    });
    await waitFor(() => expect(result.current.notice).toBe("Connection lost. The run continues; checking for the result…"));
    await act(async () => {
      release(detail("RUNNING"));
      expect(await sent).toBe(true);
    });
    expect(m.api).toHaveBeenCalledWith("/agent/runs/r1");
    await waitFor(() => expect(result.current.notice).toBeNull());
    expect(result.current.run).toMatchObject({ status: "COMPLETED", answer: "Done" });
  });

  it("409 already_decided reloads the run", async () => {
    m.apiStream.mockRejectedValue(
      new ApiError(409, "already_decided", "This approval was already decided.", { decision: "APPROVED" }),
    );
    m.api.mockResolvedValue(detail("COMPLETED"));
    const { result } = renderHook(() => useRun(awaiting));
    await act(async () => {
      await result.current.decide("approve", "");
    });
    expect(m.apiStream).toHaveBeenCalledWith("/agent/runs/r1/approve", { tool_call_id: "t1" }, expect.any(AbortSignal));
    expect(result.current.decided).toBe("Approved");
    expect(m.api).toHaveBeenCalledWith("/agent/runs/r1");
    expect(result.current.run.status).toBe("COMPLETED");
  });

  it("sends a note only when given", async () => {
    m.apiStream.mockResolvedValue(body(RUN, frame("done", { run_id: "r1", status: "REJECTED", message_id: "m2" })));
    const { result } = renderHook(() => useRun(awaiting));
    await act(async () => {
      await result.current.decide("reject", "wrong order");
    });
    expect(m.apiStream).toHaveBeenCalledWith(
      "/agent/runs/r1/reject",
      { tool_call_id: "t1", note: "wrong order" },
      expect.any(AbortSignal),
    );
    await waitFor(() => expect(result.current.announce).toBe("Ticket not created"));
  });

  it("announces once", async () => {
    m.apiStream.mockResolvedValue(
      body(
        RUN,
        frame("citation", cite(1)),
        frame("citation", cite(2)),
        frame("done", { run_id: "r1", status: "COMPLETED", message_id: "m1" }),
      ),
    );
    const { result } = renderHook(() => useRun(initialRun));
    await act(async () => {
      await result.current.send("c1", "hello");
    });
    await waitFor(() => expect(result.current.announce).toBe("Answer ready, 2 sources"));
  });

  it("an error event ends the run: no connection-lost notice, the reason is announced", async () => {
    m.apiStream.mockResolvedValue(body(RUN, frame("error", { code: "run_timeout", detail: "The run took too long." })));
    const { result } = renderHook(() => useRun(initialRun, { pollMs: 10 }));
    await act(async () => {
      await result.current.send("c1", "hello");
    });
    await waitFor(() => expect(result.current.announce).toBe("Run failed: The run took too long."));
    expect(result.current.notice).toBeNull();
    expect(result.current.run.status).toBe("FAILED");
    expect(m.api).not.toHaveBeenCalled();
  });

  it("done with a stored message shows the stored answer", async () => {
    m.apiStream.mockResolvedValue(
      body(RUN, frame("token", { content: "raw" }), frame("done", { run_id: "r1", status: "COMPLETED", message_id: "m1" })),
    );
    m.api.mockResolvedValue(detail("COMPLETED"));
    const { result } = renderHook(() => useRun(initialRun));
    await act(async () => {
      await result.current.send("c1", "hello");
    });
    await waitFor(() => expect(result.current.run.answer).toBe("Done"));
    expect(m.api).toHaveBeenCalledWith("/agent/runs/r1");
  });

  it("send resolves once the run starts while the stream goes on", async () => {
    let ctl: ReadableStreamDefaultController<Uint8Array> | undefined;
    m.apiStream.mockResolvedValue(
      new ReadableStream<Uint8Array>({
        start(c) {
          ctl = c;
          c.enqueue(enc.encode(RUN));
        },
      }),
    );
    const { result } = renderHook(() => useRun(initialRun));
    let ok = false;
    await act(async () => {
      ok = await result.current.send("c1", "hello");
    });
    expect(ok).toBe(true);
    expect(result.current.busy).toBe(true);
    await act(async () => {
      ctl!.enqueue(enc.encode(frame("done", { run_id: "r1", status: "COMPLETED", message_id: null })));
      ctl!.close();
    });
    await waitFor(() => expect(result.current.busy).toBe(false));
  });

  it("unmounting does not abort the run's stream", async () => {
    m.apiStream.mockResolvedValue(new ReadableStream<Uint8Array>({ start: (c) => c.enqueue(enc.encode(RUN)) }));
    const { result, unmount } = renderHook(() => useRun(initialRun));
    act(() => {
      void result.current.send("c1", "hello");
    });
    await waitFor(() => expect(m.apiStream).toHaveBeenCalled());
    unmount();
    expect((m.apiStream.mock.calls[0][2] as AbortSignal).aborted).toBe(false);
  });

  it("409 already_decided survives a failed reload", async () => {
    m.apiStream.mockRejectedValue(
      new ApiError(409, "already_decided", "This approval was already decided.", { decision: "REJECTED" }),
    );
    m.api.mockRejectedValue(new TypeError("network error"));
    const { result } = renderHook(() => useRun(awaiting));
    await act(async () => {
      await result.current.decide("approve", "");
    });
    expect(result.current.decided).toBe("Rejected");
  });

  it("409 already_decided on a run still going polls until it ends", async () => {
    m.apiStream.mockRejectedValue(
      new ApiError(409, "already_decided", "This approval was already decided.", { decision: "APPROVED" }),
    );
    m.api.mockResolvedValueOnce(detail("RUNNING")).mockResolvedValue(detail("COMPLETED"));
    const { result } = renderHook(() => useRun(awaiting, { pollMs: 10 }));
    await act(async () => {
      await result.current.decide("approve", "");
    });
    await waitFor(() => expect(result.current.run.status).toBe("COMPLETED"));
  });

  it("replay streams a recorded run over GET into the same permit", async () => {
    m.apiStream.mockResolvedValue(
      body(
        frame("replay", { recorded_at: "2026-12-22T09:00:00+00:00" }),
        RUN,
        frame("token", { content: "Done" }),
        frame("done", { run_id: "r1", status: "COMPLETED", message_id: "m1" }),
      ),
    );
    const { result } = renderHook(() => useRun(initialRun));
    await act(async () => {
      await result.current.replay("r1", "q", null);
    });
    await waitFor(() => expect(result.current.busy).toBe(false));
    expect(m.apiStream).toHaveBeenCalledWith("/showcase/runs/r1/stream", null, expect.any(AbortSignal));
    expect(result.current.run.recordedAt).toBe("2026-12-22T09:00:00+00:00");
    expect(result.current.run.answer).toBe("Done");
    expect(result.current.question?.text).toBe("q");
    expect(m.api).not.toHaveBeenCalled(); // a recorded run is not reloaded from the visitor's runs
  });

  it("a replay that drops mid-stream stops without polling the recorded run", async () => {
    m.apiStream.mockResolvedValue(breaking(frame("replay", { recorded_at: "2026-12-22T09:00:00+00:00" }) + RUN));
    const { result } = renderHook(() => useRun(initialRun, { pollMs: 1 }));
    await act(async () => {
      await result.current.replay("r1", "q", null);
    });
    await waitFor(() => expect(result.current.busy).toBe(false));
    expect(result.current.notice).toBe("The replay was interrupted. Choose it again to replay it.");
    expect(m.api).not.toHaveBeenCalled();
  });
});
