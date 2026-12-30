// @vitest-environment jsdom
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { Dashboard, type Overview } from "./Dashboard";
import { MetricFigure } from "./MetricFigure";
import { RunsChart } from "./RunsChart";

const series = [
  { bucket: "2026-12-20T00:00:00+00:00", runs: 4, completed: 3, errors: 1, tokens: 900 },
  { bucket: "2026-12-21T00:00:00+00:00", runs: 0, completed: 0, errors: 0, tokens: 0 },
  { bucket: "2026-12-22T00:00:00+00:00", runs: 2, completed: 2, errors: 0, tokens: 300 },
];
const overview: Overview = {
  range: "7d",
  runs: 6,
  success_rate: 0.8333,
  p50_latency_ms: 840,
  p95_latency_ms: 1200,
  tokens_in: 1000,
  tokens_out: 200,
  errors: 1,
  pending_approvals: 1,
  documents_ready: 12,
  documents_processing: 2,
  documents_failed: 1,
  latest_eval: {
    id: "e1",
    dataset: "helix-full",
    completed_at: "2026-12-22T09:00:00+00:00",
    summary: { faithfulness: 0.9, citation_correctness: 0.875, tool_selection_accuracy: 0.68, recall_at_k: 0.95 },
  },
  series,
  recent_runs: [{ id: "r1", run_code: "RUN-0007", status: "COMPLETED", input: "Check delivery status", started_at: "2026-12-22T09:00:00+00:00" }],
};
const approvals = [
  { tool_call_id: "t1", run_id: "r1", run_code: "RUN-0007", tool: "create_support_ticket", created_at: "2026-12-22T09:00:00+00:00" },
];

describe("MetricFigure", () => {
  it("shows the value with its unit under a small label", () => {
    render(<MetricFigure label="p95 latency" value="1.2" unit="s" />);
    expect(screen.getByText("p95 latency")).toBeInTheDocument();
    expect(screen.getByText("1.2 s")).toBeInTheDocument();
  });

  it("shows a dash when there is no value", () => {
    render(<MetricFigure label="Success rate" value={null} unit="%" />);
    expect(screen.getByText("—")).toBeInTheDocument();
  });

  it("says a worse delta in words, not colour alone", () => {
    render(<MetricFigure label="Faithfulness" value="0.80" delta={{ value: "−0.05", worse: true }} />);
    expect(screen.getByText("−0.05 worse")).toBeInTheDocument();
  });
});

describe("RunsChart", () => {
  it("has a table fallback with one row per bucket", async () => {
    render(<RunsChart series={series} range="7d" />);
    const table = screen.getByRole("table", { name: /Runs per day/ });
    expect(within(table).getAllByRole("row")).toHaveLength(series.length + 1);
    expect(within(table).getByText("20 Dec")).toBeInTheDocument();
    await userEvent.setup().click(screen.getByText("View chart data"));
    expect(screen.getByText("View chart data").closest("details")).toHaveAttribute("open");
  });

  it("shows successful, failed, and total activity and exposes a point on keyboard focus", async () => {
    render(<RunsChart series={series} range="7d" />);
    expect(screen.getByText("5 completed · 1 failed · 6 total")).toBeInTheDocument();
    await userEvent.setup().tab();
    expect(screen.getByRole("img", { name: /20 Dec: 4 total, 3 successful, 1 failed/ })).toHaveFocus();
    expect(screen.getByText("Tokens: 900")).toBeInTheDocument();
  });
});

describe("Dashboard", () => {
  it("shows figures, pending approvals and the latest eval to admins", () => {
    render(<Dashboard data={overview} approvals={approvals} quota={null} admin />);
    expect(screen.getByText("83 %")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Knowledge health" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Recent activity" })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: /RUN-0007/ })).toHaveLength(2);
    expect(screen.getByRole("heading", { name: "Latest evaluation" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "All evaluations" })).toHaveAttribute("href", "/evaluations");
  });

  it("the latest eval shows only the metrics its suite measured", () => {
    const retrieval = { ...overview, latest_eval: { ...overview.latest_eval!, summary: { recall_at_k: 1, mrr: 0.93 } } };
    render(<Dashboard data={retrieval} approvals={[]} quota={null} admin />);
    expect(screen.getByText("Recall@k")).toBeInTheDocument();
    expect(screen.getByText("MRR")).toBeInTheDocument();
    expect(screen.queryByText("Faithfulness")).toBeNull();
  });

  it("has no latest-eval block for an employee", () => {
    render(<Dashboard data={overview} approvals={[]} quota={null} admin={false} />);
    expect(screen.queryByRole("heading", { name: "Latest evaluation" })).toBeNull();
  });

  it("says so when the range has no runs", () => {
    const empty = { ...overview, runs: 0, series: series.map((s) => ({ ...s, runs: 0, completed: 0, errors: 0 })) };
    render(<Dashboard data={empty} approvals={[]} quota={null} admin={false} />);
    expect(screen.getByText(/No runs in this range/)).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: /Runs per day/ })).toBeNull();
  });
});
