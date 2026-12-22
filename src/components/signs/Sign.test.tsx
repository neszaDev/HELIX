// @vitest-environment jsdom
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Sign, type SignKind } from "./Sign";

const LABELS: Record<SignKind, string> = {
  read: "Read",
  approval: "Needs approval",
  approved: "Approved",
  denied: "Rejected",
  running: "Running",
  ready: "Ready",
  processing: "Processing",
  failed: "Failed",
};

describe("Sign", () => {
  it.each(Object.entries(LABELS))("%s shows its label and hides the shape", (kind, label) => {
    const { container } = render(<Sign kind={kind as SignKind} />);
    expect(screen.getByText(label)).toBeInTheDocument();
    expect(container.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
  });

  it("takes a custom label", () => {
    render(<Sign kind="ready" label="Ready · 12 chunks" />);
    expect(screen.getByText("Ready · 12 chunks")).toBeInTheDocument();
  });
});
