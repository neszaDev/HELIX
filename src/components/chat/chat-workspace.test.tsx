// @vitest-environment jsdom
import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { initialRun, type RunState } from "@/components/agent/run-state";

import { ChatWorkspace } from "./ChatWorkspace";

const m = vi.hoisted(() => ({ ctx: {} as Record<string, unknown>, api: vi.fn() }));
vi.mock("./run-context", () => ({ useChatRun: () => m.ctx }));
vi.mock("@/lib/api/client", () => ({ api: m.api, apiStream: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn(), replace: vi.fn() }) }));

const step = { toolCallId: "t1", step: 1, tool: "search_knowledge", args: {}, status: "RUNNING", preview: null, result: null, latencyMs: null, error: null, decidedAt: null, note: null };
const state = (run: Partial<RunState>, over: Record<string, unknown> = {}) => {
  m.ctx = {
    run: { ...initialRun, ...run },
    busy: false,
    notice: null,
    announce: "",
    decided: null,
    question: null,
    send: vi.fn(),
    decide: vi.fn(),
    load: vi.fn(),
    ...over,
  };
};
const view = (convId: string, seed: RunState = initialRun) => render(<ChatWorkspace convId={convId} messages={[]} notes={{}} seed={seed} />);

beforeEach(() => {
  m.api.mockReset();
  state({});
});

describe("ChatWorkspace", () => {
  it("says in the thread that the run waits for sign-off", () => {
    state(
      { runId: "r1", code: "RUN-0088", status: "AWAITING_APPROVAL" },
      { question: { text: "Raise a ticket", after: null, convId: "c1" } },
    );
    view("c1");
    expect(screen.getByRole("log")).toHaveTextContent("Waiting for sign-off · RUN-0088");
  });

  it("names the page with a level-one heading for screen readers", () => {
    view("c1");
    expect(screen.getByRole("heading", { level: 1, name: "Chat" })).toBeInTheDocument();
  });

  it("shows an already-decided outcome once the gate has closed", () => {
    state({ runId: "r1", status: "COMPLETED" }, { decided: "Approved" });
    view("c1");
    expect(screen.getByText("Already decided: Approved")).toBeInTheDocument();
  });

  it("does not show another conversation's live question and answer", () => {
    state({ runId: "r9", status: "RUNNING", answer: "Partial answer from A" }, { busy: true, question: { text: "Asked in A", after: null, convId: "cA" } });
    view("cB");
    expect(screen.queryByText("Asked in A")).toBeNull();
    expect(screen.queryByText("Partial answer from A")).toBeNull();
  });

  it("the permit trigger counts work items", () => {
    state({ runId: "r1", status: "RUNNING", items: [step] });
    view("c1");
    expect(screen.getByRole("button", { name: /^View permit · 1 work item\b/ })).toBeInTheDocument();
  });

  it("a replay started elsewhere does not stop this conversation adopting its own run", () => {
    const load = vi.fn();
    state({ runId: "rec", status: "COMPLETED", recordedAt: "2026-12-22T09:00:00Z" }, { load, question: { text: "q", after: null, convId: null } });
    const seed = { ...initialRun, runId: "r5", status: "AWAITING_APPROVAL" as const };
    view("cX", seed);
    expect(load).toHaveBeenCalledWith(seed);
  });

  it("the replay stays in the conversation it was started in", () => {
    const load = vi.fn();
    state({ runId: "rec", status: "COMPLETED", recordedAt: "2026-12-22T09:00:00Z" }, { load, question: { text: "q", after: null, convId: "c1" } });
    view("c1", { ...initialRun, runId: "r5", status: "COMPLETED" });
    expect(load).not.toHaveBeenCalled();
  });

  it("replay buttons are disabled while a write waits for approval", async () => {
    m.api.mockImplementation(async (path: string) =>
      path === "/quota" ? { live: false } : { items: [{ id: "s1", code: "RUN-0003", input: "Can a customer return?", recorded_at: "", tools: [] }] },
    );
    state({ runId: "r1", status: "AWAITING_APPROVAL" });
    view("c1");
    await waitFor(() => expect(screen.getByRole("button", { name: /RUN-0003/ })).toBeDisabled());
  });
});
