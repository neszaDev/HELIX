import { describe, expect, it } from "vitest";

import type { components } from "@/lib/api/schema";
import type { HelixEvent } from "@/lib/events";

import { initialRun, isTerminal, runFromDetail, runReducer, type RunState, toolClass } from "./run-state";

const fold = (events: HelixEvent[], from: RunState = initialRun) => events.reduce(runReducer, from);
const RUN: HelixEvent = { event: "run", data: { run_id: "r1", code: "RUN-0007", status: "RUNNING" } };
const STEP: HelixEvent = {
  event: "step",
  data: { tool_call_id: "t1", step: 1, tool: "search_knowledge", arguments: { query: "tiles" }, status: "PENDING" },
};
const CITE = { code: "DOC-02 p.4", chunk_id: "c1", document_id: "d1", page: 4, filename: "returns.pdf", score: 0.8 };

describe("runReducer", () => {
  it("run starts a fresh run", () => {
    const busy = fold([RUN, STEP, { event: "token", data: { content: "old" } }]);
    const next = runReducer(busy, { event: "run", data: { run_id: "r2", code: "RUN-0008", status: "RUNNING" } });
    expect(next).toMatchObject({ runId: "r2", code: "RUN-0008", status: "RUNNING", items: [], answer: "" });
  });

  it("a resumed run keeps its work items and clears pending", () => {
    const waiting = fold([
      RUN,
      STEP,
      { event: "token", data: { content: "I can open a ticket." } },
      { event: "citation", data: { code: "DOC-01", chunk_id: "c1", document_id: "d", page: null, filename: "f", score: 1 } },
      { event: "approval_required", data: { tool_call_id: "t1", step: 1, tool: "create_support_ticket", arguments: {}, summary: "s" } },
    ]);
    const resumed = runReducer(waiting, RUN);
    // The answer after a decision is a new message: the interim text must not prefix it.
    expect(resumed).toMatchObject({ status: "RUNNING", pending: null, answer: "", citations: [] });
    expect(resumed.items).toHaveLength(1);
  });

  it("step adds a pending work item; step_result settles it", () => {
    const pending = fold([RUN, STEP]);
    expect(pending.items[0]).toMatchObject({ step: 1, tool: "search_knowledge", status: "PENDING", args: { query: "tiles" } });
    const settled = runReducer(pending, {
      event: "step_result",
      data: { tool_call_id: "t1", step: 1, status: "SUCCEEDED", result_preview: "3 sources", latency_ms: 41 },
    });
    expect(settled.items[0]).toMatchObject({ status: "SUCCEEDED", preview: "3 sources", latencyMs: 41 });
  });

  it("tokens append in order", () => {
    const s = fold([RUN, { event: "token", data: { content: "Opened " } }, { event: "token", data: { content: "boxes" } }]);
    expect(s.answer).toBe("Opened boxes");
  });

  it("approval_required sets pending and marks the item", () => {
    const s = fold([
      RUN,
      { event: "step", data: { tool_call_id: "t2", step: 1, tool: "create_support_ticket", arguments: { title: "x" }, status: "PENDING" } },
      {
        event: "approval_required",
        data: { tool_call_id: "t2", step: 1, tool: "create_support_ticket", arguments: { title: "x" }, summary: "HIGH DAMAGED ticket" },
      },
    ]);
    expect(s.pending).toEqual({ toolCallId: "t2", step: 1, tool: "create_support_ticket", args: { title: "x" }, summary: "HIGH DAMAGED ticket" });
    expect(s.items[0].status).toBe("AWAITING_APPROVAL");
  });

  it("done AWAITING_APPROVAL keeps pending; done COMPLETED clears it", () => {
    const waiting = fold([
      RUN,
      { event: "approval_required", data: { tool_call_id: "t2", step: 1, tool: "create_support_ticket", arguments: {}, summary: "s" } },
      { event: "done", data: { run_id: "r1", status: "AWAITING_APPROVAL", message_id: null } },
    ]);
    expect(waiting.status).toBe("AWAITING_APPROVAL");
    expect(waiting.pending).not.toBeNull();
    const done = runReducer(waiting, { event: "done", data: { run_id: "r1", status: "COMPLETED", message_id: "m1" } });
    expect(done).toMatchObject({ status: "COMPLETED", pending: null, messageId: "m1" });
  });

  it("done keeps streamed text until the stored message replaces it", () => {
    const s = fold([RUN, { event: "token", data: { content: "See [DOC-09 p.1]" } }, { event: "done", data: { run_id: "r1", status: "COMPLETED", message_id: "m1" } }]);
    expect(s.answer).toBe("See [DOC-09 p.1]");
    const stored: RunState = { ...initialRun, status: "COMPLETED", answer: "See" };
    expect(runReducer(s, { event: "load", data: stored })).toBe(stored);
  });

  it("citation and usage are stored; a duplicate chunk is kept once", () => {
    const usage = { input_tokens: 10, output_tokens: 5, iterations: 2, budget: { max_tokens: 12000, max_iterations: 6 } };
    const s = fold([RUN, { event: "citation", data: CITE }, { event: "citation", data: CITE }, { event: "usage", data: usage }]);
    expect(s.citations).toEqual([CITE]);
    expect(s.usage).toEqual(usage);
  });

  it("error sets FAILED and problem", () => {
    const s = fold([RUN, { event: "error", data: { title: "Run timed out", detail: "120 s" } }]);
    expect(s).toMatchObject({ status: "FAILED", problem: { title: "Run timed out", detail: "120 s" } });
  });

  it("unknown events are ignored", () => {
    const s = fold([RUN]);
    expect(runReducer(s, { event: "heartbeat", data: {} } as unknown as HelixEvent)).toBe(s);
  });

  it("reset returns the initial state", () => {
    expect(runReducer(fold([RUN]), { event: "reset" })).toBe(initialRun);
  });
});

type Detail = components["schemas"]["RunDetail"];
type Call = components["schemas"]["ToolCallOut"];
const call = (over: Partial<Call>): Call => ({
  id: "tc",
  step: 1,
  tool_name: "get_order_status",
  arguments: {},
  result: null,
  status: "SUCCEEDED",
  requires_approval: false,
  decided_by: null,
  decided_at: null,
  decision_note: null,
  error_message: null,
  latency_ms: 12,
  created_at: "2026-12-22T10:00:00Z",
  ...over,
});
const detail = (over: Partial<Detail>): Detail => ({
  id: "r1",
  code: "RUN-0007",
  status: "COMPLETED",
  input: "q",
  conversation_id: "c1",
  user_id: "u1",
  reasoning_summary: null,
  provider: "fake",
  model: "fake",
  iterations: 2,
  input_tokens: 100,
  output_tokens: 20,
  latency_ms: 300,
  error_code: null,
  started_at: "2026-12-22T10:00:00Z",
  completed_at: null,
  tool_calls: [],
  llm_calls: [],
  messages: [],
  ...over,
});

describe("runFromDetail", () => {
  it("maps tool_calls to items and the pending write", () => {
    const s = runFromDetail(
      detail({
        status: "AWAITING_APPROVAL",
        tool_calls: [
          call({ id: "a", step: 1, arguments: { order_number: "ORD-1042" }, result: { status: "DELIVERED" } }),
          call({ id: "b", step: 2, tool_name: "create_support_ticket", status: "AWAITING_APPROVAL", requires_approval: true, arguments: { title: "Damaged" }, latency_ms: null }),
        ],
      }),
    );
    expect(s.status).toBe("AWAITING_APPROVAL");
    expect(s.items.map((i) => [i.step, i.tool, i.status])).toEqual([
      [1, "get_order_status", "SUCCEEDED"],
      [2, "create_support_ticket", "AWAITING_APPROVAL"],
    ]);
    expect(s.items[0].result).toEqual({ status: "DELIVERED" });
    expect(s.pending).toEqual({ toolCallId: "b", step: 2, tool: "create_support_ticket", args: { title: "Damaged" }, summary: "" });
    expect(s.usage).toEqual({ input_tokens: 100, output_tokens: 20, iterations: 2, budget: null });
  });

  it("takes the answer and citations from the last assistant message", () => {
    const s = runFromDetail(
      detail({
        messages: [
          { id: "m0", role: "user", content: "q", citations: [], created_at: "" },
          { id: "m1", role: "assistant", content: "Yes [DOC-02 p.4]", citations: [CITE], created_at: "" },
        ],
      }),
    );
    expect(s).toMatchObject({ runId: "r1", code: "RUN-0007", answer: "Yes [DOC-02 p.4]", citations: [CITE], messageId: "m1", pending: null });
  });

  it("keeps the error code of a failed run", () => {
    expect(runFromDetail(detail({ status: "FAILED", error_code: "iteration_limit" })).errorCode).toBe("iteration_limit");
  });
});

describe("helpers", () => {
  it("only the ticket tool is a write", () => {
    expect(toolClass("create_support_ticket")).toBe("write");
    expect(toolClass("search_knowledge")).toBe("read");
  });
  it("terminal statuses", () => {
    expect(["COMPLETED", "FAILED", "REJECTED", "CANCELLED"].every(isTerminal)).toBe(true);
    expect(["RUNNING", "AWAITING_APPROVAL", "IDLE"].some(isTerminal)).toBe(false);
  });

  it("replay marks the run as recorded; its run keeps the mark and a load clears it", () => {
    const replayed = runReducer(initialRun, { event: "replay", data: { recorded_at: "2026-12-22T09:00:00+00:00" } });
    expect(replayed.recordedAt).toBe("2026-12-22T09:00:00+00:00");
    const started = runReducer(replayed, { event: "run", data: { run_id: "r9", code: "RUN-0009", status: "RUNNING" } });
    expect(started.recordedAt).toBe("2026-12-22T09:00:00+00:00");
    expect(runReducer(started, { event: "load", data: initialRun }).recordedAt).toBeNull();
    const live = runReducer(started, { event: "run", data: { run_id: "r10", code: "RUN-0010", status: "RUNNING" } });
    expect(live.recordedAt).toBeNull();
  });
});
