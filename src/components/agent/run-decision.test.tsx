// @vitest-environment jsdom
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { RunDecision } from "./RunDecision";
import { initialRun } from "./run-state";

const run = { ...initialRun, runId: "r1", code: "RUN-0001", status: "COMPLETED" as const };
vi.mock("@/components/chat/use-run", () => ({
  useRun: () => ({ run, busy: false, notice: null, announce: "", decided: "Rejected", decide: vi.fn() }),
}));
vi.mock("@/lib/api/client", () => ({ api: vi.fn() }));

describe("RunDecision", () => {
  it("shows an already-decided outcome in the sign-off once the gate has closed", () => {
    render(<RunDecision seed={run} summary={null} />);
    expect(screen.getByText("Already decided: Rejected")).toBeInTheDocument();
  });
});
