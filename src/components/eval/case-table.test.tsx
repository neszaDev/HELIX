// @vitest-environment jsdom
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { CaseTable } from "./CaseTable";

const row = (case_id: string, category: string, metrics: Record<string, number>, passed: boolean) => ({
  case_id,
  category,
  metrics,
  passed,
  details: {},
  latency_ms: 3,
});

describe("CaseTable", () => {
  it("shows the score that decided a retrieval or negative case", () => {
    render(
      <CaseTable
        threshold={0.6}
        results={[
          row("ret-018", "retrieval", { recall_at_k: 1, best_score: 0.58 }, false),
          row("neg-001", "negative", { best_score: 0.41 }, true),
        ]}
      />,
    );
    expect(screen.getByText("Top score 0.58 / 0.60")).toBeInTheDocument();
    expect(screen.getByText("Top score 0.41 / 0.60")).toBeInTheDocument();
  });
});
