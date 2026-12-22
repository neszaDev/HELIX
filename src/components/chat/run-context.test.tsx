// @vitest-environment jsdom
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { initialRun, type RunState } from "@/components/agent/run-state";

import { ChatWorkspace } from "./ChatWorkspace";
import { RunProvider } from "./run-context";

vi.mock("@/lib/api/client", () => ({ api: vi.fn(), apiStream: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

const run = (over: Partial<RunState>): RunState => ({ ...initialRun, status: "COMPLETED", ...over });
const live = run({ runId: "r1", code: "RUN-0001", usage: { input_tokens: 1, output_tokens: 1, iterations: 1, budget: { max_tokens: 100, max_iterations: 6 } } });
const stored = run({ runId: "r1", code: "RUN-0001", usage: { input_tokens: 1, output_tokens: 1, iterations: 1, budget: null } });
const other = run({ runId: "r2", code: "RUN-0002" });

describe("RunProvider", () => {
  it("a remount with the same run keeps the live state; another run's page loads its own", () => {
    const view = (seed: RunState, key: string) => <ChatWorkspace key={key} convId="c1" messages={[]} notes={{}} seed={seed} />;
    const { rerender } = render(<RunProvider>{view(live, "a")}</RunProvider>);
    expect(screen.getAllByTestId("budget-steps")[0]).toHaveTextContent("Iterations 1/6");
    rerender(<RunProvider>{view(stored, "b")}</RunProvider>);
    expect(screen.getAllByTestId("budget-steps")[0]).toHaveTextContent("Iterations 1/6");
    rerender(<RunProvider>{view(other, "c")}</RunProvider>);
    expect(screen.getAllByText("RUN-0002").length).toBeGreaterThan(0);
  });
});
