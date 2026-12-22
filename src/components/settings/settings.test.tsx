// @vitest-environment jsdom
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

import { AiSettings, type AiConfig } from "./AiSettings";
import { PasswordForm } from "./PasswordForm";
import { ProfileForm } from "./ProfileForm";

const fetchMock = vi.fn();
beforeEach(() => vi.stubGlobal("fetch", fetchMock));
afterEach(() => {
  vi.unstubAllGlobals();
  vi.resetAllMocks();
});

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const user = { full_name: "Ada Admin", email: "ada@example.com", role: "ADMIN" };
const DEMO = "The demo account can't be changed.";

describe("ProfileForm", () => {
  it("saves the trimmed name and says so", async () => {
    fetchMock.mockResolvedValue(json(200, { user: { ...user, full_name: "Ada Lovelace" } }));
    const u = userEvent.setup();
    render(<ProfileForm user={user} demo={false} />);
    expect(screen.getByText("ada@example.com")).toBeInTheDocument();
    const name = screen.getByLabelText("Full name");
    await u.clear(name);
    await u.type(name, "  Ada Lovelace  ");
    await u.click(screen.getByRole("button", { name: "Save profile" }));
    expect(await screen.findByText("Saved")).toBeInTheDocument();
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/v1/me");
    expect(init.method).toBe("PATCH");
    expect(JSON.parse(init.body)).toEqual({ full_name: "Ada Lovelace" });
    expect(refresh).toHaveBeenCalled();
  });

  it("replaces both forms with a notice for the demo account", () => {
    render(
      <>
        <ProfileForm user={user} demo />
        <PasswordForm demo />
      </>,
    );
    expect(screen.getAllByText(DEMO)).toHaveLength(2);
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
  });
});

describe("PasswordForm", () => {
  async function fill(current: string, next: string) {
    const u = userEvent.setup();
    render(<PasswordForm demo={false} />);
    await u.type(screen.getByLabelText("Current password"), current);
    await u.type(screen.getByLabelText("New password"), next);
    await u.click(screen.getByRole("button", { name: "Change password" }));
  }

  it("blocks a short new password before sending", async () => {
    await fill("old-password-1", "short");
    expect(screen.getByText("Use at least 12 characters.")).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("puts a wrong current password on its field", async () => {
    fetchMock.mockResolvedValue(
      json(400, { status: 400, code: "invalid_password", detail: "The current password is wrong." }),
    );
    await fill("wrong-password", "a-new-long-password");
    expect(await screen.findByText("The current password is wrong.")).toBeInTheDocument();
    expect(screen.getByLabelText("Current password")).toHaveAttribute("aria-invalid", "true");
  });

  it("confirms the change and the signed-out sessions", async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 204 }));
    await fill("old-password-1", "a-new-long-password");
    expect(await screen.findByText("Password changed. Other sessions were signed out.")).toBeInTheDocument();
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/v1/me/password");
    expect(JSON.parse(init.body)).toEqual({
      current_password: "old-password-1",
      new_password: "a-new-long-password",
    });
  });
});

describe("AiSettings", () => {
  const config: AiConfig = {
    active_provider: "groq",
    providers: [
      { name: "groq/openai/gpt-oss-20b", configured: true, healthy: false, circuit: "open", quota_state: "rate_limited", open_until: "2026-12-22T10:00:00Z" },
      { name: "groq/openai/gpt-oss-120b", configured: true, healthy: true, circuit: "closed", quota_state: "ok", open_until: null },
    ],
    embedding_model: "BAAI/bge-small-en-v1.5",
    embedding_dim: 384,
    retrieval: { top_k: 5, threshold: 0.35, chunk_size: 700, overlap: 100 },
    limits: { max_iterations: 6, max_tokens_per_run: 12000, runs_per_day: 50, demo_runs_per_day: 20, global_llm_calls_per_day: 500 },
  };

  it("shows an open circuit with the failed sign", () => {
    render(<AiSettings config={config} />);
    const table = within(screen.getByRole("table", { name: /Model providers/ }));
    const row = table.getByText("groq/openai/gpt-oss-20b").closest("tr")!;
    const open = within(row).getByText("Open");
    expect(open.parentElement?.querySelector("svg")).not.toBeNull();
    expect(within(table.getByText("groq/openai/gpt-oss-120b").closest("tr")!).getByText("Closed")).toBeInTheDocument();
    expect(screen.getByText("0.35")).toBeInTheDocument();
  });
});
