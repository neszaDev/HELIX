// @vitest-environment jsdom
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { initialRun, type RunState } from "@/components/agent/run-state";

import { ChatWorkspace } from "./ChatWorkspace";

const m = vi.hoisted(() => ({ ctx: {} as Record<string, unknown> }));
vi.mock("./run-context", () => ({ useChatRun: () => m.ctx }));
vi.mock("@/lib/api/client", () => ({ api: vi.fn(), apiStream: vi.fn() }));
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

beforeEach(() => state({}));

describe("ChatWorkspace", () => {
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
});
