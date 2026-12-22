// @vitest-environment jsdom
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ApprovalGate } from "./ApprovalGate";
import type { Pending } from "./run-state";

const PENDING: Pending = {
  toolCallId: "t3",
  step: 3,
  tool: "create_support_ticket",
  args: { order_number: "ORD-1042", priority: "HIGH" },
  summary: 'HIGH DAMAGED ticket "Broken tiles" for ORD-1042',
};

function gate(props: Partial<React.ComponentProps<typeof ApprovalGate>> = {}) {
  const onDecide = vi.fn();
  render(<ApprovalGate pending={PENDING} busy={false} onDecide={onDecide} {...props} />);
  return onDecide;
}

describe("ApprovalGate", () => {
  it("moves focus to the heading on mount", () => {
    gate();
    expect(document.activeElement).toHaveTextContent("Approval needed · step 3");
  });

  it("labels say what they do", () => {
    gate();
    expect(screen.getByRole("button", { name: "Approve ticket" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reject ticket" })).toBeInTheDocument();
    expect(screen.getByText(PENDING.summary)).toBeInTheDocument();
  });

  it("sends the note with the decision", async () => {
    const onDecide = gate();
    await userEvent.type(screen.getByLabelText("Note (optional)"), "photos checked");
    await userEvent.click(screen.getByRole("button", { name: "Approve ticket" }));
    expect(onDecide).toHaveBeenCalledWith("approve", "photos checked");
  });

  it("disables both buttons while pending", async () => {
    const onDecide = gate({ busy: true });
    for (const name of ["Approve ticket", "Reject ticket"]) {
      const button = screen.getByRole("button", { name });
      expect(button).toBeDisabled();
      await userEvent.click(button);
    }
    expect(onDecide).not.toHaveBeenCalled();
  });

  it("caps the note at 500", () => {
    gate();
    expect(screen.getByLabelText("Note (optional)")).toHaveAttribute("maxlength", "500");
  });

  it("shows an already-decided outcome", () => {
    gate({ decided: "Approved" });
    expect(screen.getByText("Already decided: Approved")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /ticket/ })).toBeNull();
  });

  it("falls back to arguments when summary is empty", () => {
    gate({ pending: { ...PENDING, summary: "" } });
    expect(screen.getByText("create_support_ticket")).toBeInTheDocument();
    expect(screen.getByText(/ORD-1042/)).toBeInTheDocument();
  });
});
