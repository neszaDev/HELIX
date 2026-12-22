// @vitest-environment jsdom
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ReplayBanner } from "./ReplayBanner";

const runs = [
  { id: "r1", code: "RUN-0001", input: "Can a customer return opened boxes of floor tiles?", recorded_at: "2026-12-22T09:00:00+00:00", tools: ["search_knowledge"] },
  { id: "r2", code: "RUN-0002", input: "Was ORD-1042 delivered in full?", recorded_at: "2026-12-22T09:01:00+00:00", tools: ["get_order_status"] },
];

describe("ReplayBanner", () => {
  it("explains the quota and replays a chosen run", async () => {
    const onReplay = vi.fn();
    render(<ReplayBanner runs={runs} onReplay={onReplay} />);
    expect(
      screen.getByText("The free model quota is used up for today. Replay a recorded run to see how the agent works."),
    ).toBeInTheDocument();
    expect(screen.getAllByRole("button")).toHaveLength(2);
    await userEvent.setup().click(screen.getByRole("button", { name: /RUN-0002/ }));
    expect(onReplay).toHaveBeenCalledWith(runs[1]);
  });
});
