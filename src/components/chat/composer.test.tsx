// @vitest-environment jsdom
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Composer } from "./Composer";

afterEach(() => sessionStorage.clear());

function setup(props: Partial<React.ComponentProps<typeof Composer>> = {}) {
  const onSend = vi.fn(async () => true);
  render(<Composer disabledReason={null} onSend={onSend} draftKey="draft:c1" {...props} />);
  return { onSend, box: screen.getByLabelText("Message") };
}

describe("Composer", () => {
  it("Enter sends trimmed text; Shift+Enter adds a newline", async () => {
    const { onSend, box } = setup();
    await userEvent.type(box, "  line one{Shift>}{Enter}{/Shift}two  ");
    expect(box).toHaveValue("  line one\ntwo  ");
    expect(onSend).not.toHaveBeenCalled();
    await userEvent.type(box, "{Enter}");
    expect(onSend).toHaveBeenCalledWith("line one\ntwo");
  });

  it("whitespace-only cannot be sent", async () => {
    const { onSend, box } = setup();
    await userEvent.type(box, "   {Enter}");
    expect(onSend).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  });

  it("4001 characters shows 4001/4000 and blocks send", async () => {
    const { onSend, box } = setup();
    await userEvent.click(box);
    await userEvent.paste("x".repeat(4001));
    expect(screen.getByText("4001/4000")).toBeInTheDocument();
    expect(box).toHaveAttribute("aria-invalid", "true");
    await userEvent.type(box, "{Enter}");
    expect(onSend).not.toHaveBeenCalled();
  });

  it("shows the disabled reason", () => {
    const { box } = setup({ disabledReason: "Decide the pending approval first" });
    expect(screen.getByText("Decide the pending approval first")).toBeInTheDocument();
    expect(box).toBeDisabled();
  });

  it("keeps the draft in sessionStorage and clears it after a successful send", async () => {
    sessionStorage.setItem("draft:c1", "saved draft");
    const { box } = setup();
    expect(box).toHaveValue("saved draft");
    await userEvent.type(box, "!");
    expect(sessionStorage.getItem("draft:c1")).toBe("saved draft!");
    await userEvent.type(box, "{Enter}");
    expect(box).toHaveValue("");
    expect(sessionStorage.getItem("draft:c1")).toBeNull();
  });

  it("starts from an initial suggestion", () => {
    const { box } = setup({ initial: "Was ORD-1042 delivered in full?" });
    expect(box).toHaveValue("Was ORD-1042 delivered in full?");
  });
});
