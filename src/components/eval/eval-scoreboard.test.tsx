// @vitest-environment jsdom
import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Forbidden } from "@/components/Forbidden";

import { EvalScoreboard } from "./EvalScoreboard";

const summary = {
  faithfulness: 0.9,
  recall_at_k: 0.95,
  tool_selection_accuracy: 0.68,
  mrr: 0.9,
  citation_correctness: 0.875,
  cases: 60,
};
const baseline = { faithfulness: 0.85, recall_at_k: 0.95, tool_selection_accuracy: 0.7, mrr: 0.9, citation_correctness: 0.875 };
const delta = { faithfulness: 0.05, recall_at_k: 0, tool_selection_accuracy: -0.02, mrr: 0, citation_correctness: 0 };

const metricNames = () =>
  within(screen.getByRole("table", { name: /baseline/i }))
    .getAllByRole("rowheader")
    .map((c) => c.textContent);

describe("EvalScoreboard", () => {
  it("lists retrieval, then answer, then agent metrics, leaving out missing ones", () => {
    render(<EvalScoreboard summary={summary} baseline={baseline} delta={delta} />);
    expect(metricNames()).toEqual(["Recall@k", "MRR", "Faithfulness", "Citation correctness", "Tool selection"]);
    expect(screen.queryByText("Precision@k")).toBeNull();
  });

  it("says the direction of a delta in words", () => {
    render(<EvalScoreboard summary={summary} baseline={baseline} delta={delta} />);
    const row = screen.getByRole("rowheader", { name: "Faithfulness" }).closest("tr")!;
    expect(within(row).getByText("+0.05")).toBeInTheDocument();
    expect(within(row).getByText("up")).toBeInTheDocument();
    const worse = screen.getByRole("rowheader", { name: "Tool selection" }).closest("tr")!;
    expect(within(worse).getByText("−0.02")).toBeInTheDocument();
    expect(within(worse).getByText("down")).toBeInTheDocument();
  });

  it("without a baseline says so and drops the change column", () => {
    render(<EvalScoreboard summary={summary} baseline={null} delta={null} />);
    expect(screen.getByText("No baseline yet")).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "Change" })).toBeNull();
  });
});

describe("Forbidden", () => {
  it("offers the way back to chat", () => {
    render(<Forbidden />);
    expect(screen.getByText("Admins only.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to Chat" })).toHaveAttribute("href", "/chat");
  });
});
