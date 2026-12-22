// @vitest-environment jsdom
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { BudgetStrip } from "./BudgetStrip";
import { Permit } from "./Permit";
import { initialRun, type RunState, type WorkItem } from "./run-state";

const item = (over: Partial<WorkItem>): WorkItem => ({
  toolCallId: `t${over.step ?? 1}`,
  step: 1,
  tool: "search_knowledge",
  args: { query: "tiles" },
  status: "SUCCEEDED",
  preview: "3 sources",
  result: null,
  latencyMs: 41,
  error: null,
  decidedAt: null,
  note: null,
  ...over,
});
const run = (over: Partial<RunState>): RunState => ({ ...initialRun, runId: "r", code: "RUN-0007", status: "RUNNING", ...over });

describe("Permit", () => {
  it("numbers work items with the run code", () => {
    render(<Permit run={run({ items: [item({})] })} variant="panel" />);
    expect(screen.getByText("RUN-0007 #1")).toBeInTheDocument();
    expect(screen.getByText("41 ms")).toBeInTheDocument();
  });

  it("every status has a text label", () => {
    const statuses: [string, string, string][] = [
      ["PENDING", "search_knowledge", "Running"],
      ["SUCCEEDED", "search_knowledge", "Read"],
      ["AWAITING_APPROVAL", "create_support_ticket", "Needs approval"],
      ["APPROVED", "create_support_ticket", "Approved"],
      ["SUCCEEDED", "create_support_ticket", "Approved"],
      ["REJECTED", "create_support_ticket", "Rejected"],
      ["FAILED", "get_order_status", "Failed"],
      ["TIMED_OUT", "get_order_status", "Timed out"],
    ];
    const items = statuses.map(([status, tool], i) => item({ step: i + 1, status, tool }));
    render(<Permit run={run({ items })} variant="panel" />);
    const list = screen.getByRole("list", { name: "Work items" });
    for (const [, , label] of statuses) expect(list).toHaveTextContent(label);
    expect(screen.getAllByRole("listitem")).toHaveLength(statuses.length);
  });

  it("announces a settled step", () => {
    render(<Permit run={run({ items: [item({})] })} variant="panel" />);
    expect(screen.getByRole("status")).toHaveTextContent("Step 1: search_knowledge succeeded");
  });

  it("the page variant leaves the heading and budget to the page", () => {
    render(<Permit run={run({ items: [item({})] })} variant="page" />);
    expect(screen.queryByText("Work items")).toBeNull();
    expect(screen.queryByText(/Budget|Iterations/)).toBeNull();
    expect(screen.getByRole("list", { name: "Work items" })).toBeInTheDocument();
  });

  it("numbers the panel sections; sign-off only when a gate is in it", () => {
    const { rerender } = render(<Permit run={run({ items: [item({})] })} variant="panel" />);
    expect(screen.getByRole("heading", { name: "1 Budget" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "2 Work items" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "3 Sign-off" })).toBeNull();
    rerender(
      <Permit run={run({ items: [item({})] })} variant="panel">
        <p>gate</p>
      </Permit>,
    );
    expect(screen.getByRole("heading", { name: "3 Sign-off" })).toBeInTheDocument();
  });

  it("empty state", () => {
    render(<Permit run={initialRun} variant="panel" />);
    expect(screen.getByText("No run yet. Ask something and each step appears here.")).toBeInTheDocument();
  });
});

describe("BudgetStrip", () => {
  it("budget strip never overflows", () => {
    render(<BudgetStrip usage={{ input_tokens: 100, output_tokens: 20, iterations: 9, budget: { max_tokens: 12000, max_iterations: 6 } }} />);
    expect(screen.getByTestId("budget-steps")).toHaveTextContent("Iterations 9/6");
    expect(screen.getByTestId("fill-steps")).toHaveStyle({ width: "100%" });
    expect(screen.getByTestId("budget-tokens")).toHaveTextContent("Tokens 120/12000");
  });

  it("a stored run shows usage without limits", () => {
    render(<BudgetStrip usage={{ input_tokens: 100, output_tokens: 20, iterations: 2, budget: null }} />);
    expect(screen.getByText("Iterations 2 · Tokens 120")).toBeInTheDocument();
    expect(screen.getByText("Limits are shown on live runs")).toBeInTheDocument();
  });

  it("budget strip without usage shows the empty frame", () => {
    render(<BudgetStrip usage={null} />);
    expect(screen.getByText("Budget reported when the run ends")).toBeInTheDocument();
  });

  it("labels a replayed run as recorded", () => {
    render(<Permit run={run({ recordedAt: "2026-12-22T09:00:00+00:00", status: "COMPLETED" })} variant="panel" />);
    expect(screen.getByText("Recorded run")).toBeInTheDocument();
  });

  it("a live run has no recorded label", () => {
    render(<Permit run={run({})} variant="panel" />);
    expect(screen.queryByText("Recorded run")).toBeNull();
  });
});
