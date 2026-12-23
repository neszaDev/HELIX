// @vitest-environment jsdom
import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { type Run, RunTable } from "./RunTable";

const run = (over: Partial<Run>): Run => ({
  id: "r1",
  code: "RUN-0007",
  status: "COMPLETED",
  input: "Can a customer return opened boxes of floor tiles?",
  tool_count: 1,
  input_tokens: 100,
  output_tokens: 20,
  latency_ms: 812,
  started_at: "2026-12-22T10:00:00Z",
  requires_approval: false,
  ...over,
});

describe("RunTable", () => {
  it("every row has a labelled status sign", () => {
    render(
      <RunTable
        runs={[
          run({}),
          run({ id: "r2", code: "RUN-0008", status: "AWAITING_APPROVAL", requires_approval: true }),
          run({ id: "r3", code: "RUN-0009", status: "FAILED" }),
        ]}
      />,
    );
    const rows = screen.getAllByRole("row").slice(1);
    expect(within(rows[0]).getByText("Completed")).toBeInTheDocument();
    expect(within(rows[1]).getByText("Needs approval")).toBeInTheDocument();
    expect(within(rows[2]).getByText("Failed")).toBeInTheDocument();
  });

  it("codes link to the run", () => {
    render(<RunTable runs={[run({})]} />);
    expect(screen.getByRole("link", { name: "RUN-0007" })).toHaveAttribute("href", "/agent-runs/r1");
    expect(screen.getByText("120")).toBeInTheDocument();
  });

  it("empty state links to chat", () => {
    render(<RunTable runs={[]} />);
    expect(screen.getByText(/No runs yet\./)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ask something in Chat" })).toHaveAttribute("href", "/chat");
  });

  it("stacked rows name the cells that do not name themselves, for screen readers only", () => {
    render(<RunTable runs={[run({ latency_ms: null })]} />);
    for (const label of ["Request:", "Latency:"]) {
      expect(screen.getByText(label)).toHaveClass("sr-only", "md:hidden");
    }
  });

  it("missing latency shows a dash", () => {
    render(<RunTable runs={[run({ latency_ms: null })]} />);
    expect(screen.getByText("—")).toBeInTheDocument();
  });
});
