// @vitest-environment jsdom
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh, replace: vi.fn() }) }));

import { DocumentTable, type Doc } from "./DocumentTable";

const fetchMock = vi.fn();
beforeEach(() => vi.stubGlobal("fetch", fetchMock));
afterEach(() => {
  vi.unstubAllGlobals();
  fetchMock.mockReset();
});

const doc = (over: Partial<Doc>): Doc => ({
  id: "11111111-1111-1111-1111-111111111111",
  code: "DOC-01",
  filename: "returns.pdf",
  mime_type: "application/pdf",
  size_bytes: 52_000,
  status: "READY",
  page_count: 3,
  chunk_count: 9,
  error_message: null,
  created_at: "2026-12-20T10:00:00Z",
  doc_number: 1,
  ...over,
});

const docs = [
  doc({}),
  doc({ id: "2", code: "DOC-02", filename: "delivery.pdf", status: "PROCESSING" }),
  doc({ id: "3", code: "DOC-03", filename: "scan.pdf", status: "FAILED", error_message: "No text found." }),
];

describe("DocumentTable", () => {
  it("labels every status in words", () => {
    render(<DocumentTable docs={docs} canManage={false} />);
    expect(screen.getByText("Ready")).toBeInTheDocument();
    expect(screen.getByText("Processing")).toBeInTheDocument();
    expect(screen.getByText("Failed")).toBeInTheDocument();
  });

  it("shows a failed row's error", () => {
    render(<DocumentTable docs={docs} canManage={false} />);
    expect(screen.getByText("No text found.")).toBeInTheDocument();
  });

  it("offers Retry and Delete only to managers", () => {
    const { unmount } = render(<DocumentTable docs={docs} canManage={false} />);
    expect(screen.queryByRole("button", { name: /retry/i })).toBeNull();
    expect(screen.queryByRole("button", { name: /delete/i })).toBeNull();
    unmount();
    render(<DocumentTable docs={docs} canManage />);
    expect(screen.getByRole("button", { name: "Retry scan.pdf" })).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /^Delete / })).toHaveLength(3);
  });

  it("deletes only after confirming in a dialog that names the file", async () => {
    fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 }));
    const user = userEvent.setup();
    render(<DocumentTable docs={docs} canManage />);
    await user.click(screen.getByRole("button", { name: "Delete returns.pdf" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(/returns\.pdf/)).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole("button", { name: "Delete document" }));
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/v1/documents/11111111-1111-1111-1111-111111111111");
    expect(init.method).toBe("DELETE");
    await vi.waitFor(() => expect(refresh).toHaveBeenCalled());
  });

  it("offers a way to sign in when the session ended mid-action", async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ status: 401, detail: "Your session expired. Sign in again." }), {
        status: 401,
        headers: { "content-type": "application/problem+json" },
      }),
    );
    const user = userEvent.setup();
    render(<DocumentTable docs={docs} canManage />);
    await user.click(screen.getByRole("button", { name: "Delete returns.pdf" }));
    const dialog = await screen.findByRole("alertdialog");
    await user.click(within(dialog).getByRole("button", { name: "Delete document" }));
    const link = await within(dialog).findByRole("link", { name: "Sign in" });
    expect(link).toHaveAttribute("href", "/login");
  });
});
