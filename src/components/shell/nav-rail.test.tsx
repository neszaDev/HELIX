// @vitest-environment jsdom
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@/components/ui/tooltip";

import { NavRail } from "./NavRail";

vi.mock("next/navigation", () => ({ usePathname: () => "/chat" }));
afterEach(() => localStorage.clear());

const rail = (pending = 0) =>
  render(
    <TooltipProvider>
      <NavRail pending={pending} />
    </TooltipProvider>,
  );
const desktop = () => screen.getAllByRole("navigation", { name: "Main" })[0];

describe("NavRail", () => {
  it("chat and agent runs are links", () => {
    rail();
    expect(within(desktop()).getByRole("link", { name: "Chat" })).toHaveAttribute("href", "/chat");
    expect(within(desktop()).getByRole("link", { name: /Agent runs/ })).toHaveAttribute("href", "/agent-runs");
  });

  it("every destination is a link now that all pages exist", () => {
    rail();
    const links = within(desktop()).getAllByRole("link").map((l) => l.getAttribute("href"));
    expect(links).toEqual(["/dashboard", "/knowledge", "/chat", "/agent-runs", "/evaluations", "/settings"]);
  });

  it("shows the pending badge with a status label", () => {
    rail(2);
    const status = within(desktop()).getByRole("status");
    expect(status).toHaveTextContent("2 pending approvals");
  });

  it("names the pending count in the link, so the visible badge is part of its name", () => {
    rail(1);
    expect(within(desktop()).getByRole("link", { name: "Agent runs 1 pending approval" })).toHaveAttribute("href", "/agent-runs");
  });

  it("no badge at zero", () => {
    rail(0);
    expect(within(desktop()).queryByText(/pending approval/)).toBeNull();
  });

  it("toggle expands with labels and remembers it", async () => {
    rail();
    const toggle = within(desktop()).getByRole("button", { name: "Expand navigation" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(toggle);
    const collapse = within(desktop()).getByRole("button", { name: "Collapse navigation" });
    expect(collapse).toHaveAttribute("aria-expanded", "true");
    expect(within(desktop()).getByText("Knowledge")).toBeVisible();
    expect(localStorage.getItem("helix.rail")).toBe("expanded");
  });

  it("starts expanded when remembered", () => {
    localStorage.setItem("helix.rail", "expanded");
    rail();
    expect(within(desktop()).getByRole("button", { name: "Collapse navigation" })).toBeInTheDocument();
  });
});
