// @vitest-environment jsdom
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import type { Citation } from "@/lib/events";

import { CitationViewer } from "./CitationViewer";

const m = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("@/lib/api/client", () => ({ api: m.api }));

const A: Citation = { code: "DOC-02 p.4", chunk_id: "c1", document_id: "d1", page: 4, filename: "returns.pdf", score: 0.8 };

function Harness() {
  const [c, setC] = useState<Citation | null>(null);
  return (
    <>
      <button type="button" onClick={() => setC(A)}>
        DOC-02 p.4
      </button>
      <CitationViewer citation={c} onClose={() => setC(null)} />
    </>
  );
}

describe("CitationViewer", () => {
  it("marks the cited passage and returns focus to the code on Esc", async () => {
    m.api.mockResolvedValue([
      { id: "c0", chunk_index: 0, page_number: 4, content: "Other text", token_count: 3 },
      { id: "c1", chunk_index: 1, page_number: 4, content: "Opened boxes are not returnable.", token_count: 5 },
    ]);
    render(<Harness />);
    const code = screen.getByRole("button", { name: "DOC-02 p.4" });
    await userEvent.click(code);
    expect(await screen.findByText("Cited passage")).toBeInTheDocument();
    expect(m.api).toHaveBeenCalledWith("/documents/d1/chunks?page=4");
    // Passages count from 1 for people; the anchor keeps the stored index.
    expect(screen.getByText("#2")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open DOC-02 p.4 in Knowledge" })).toHaveAttribute("href", "/knowledge/d1?page=4#p4-c1");
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByText("Cited passage")).toBeNull();
    expect(code).toHaveFocus();
  });
});
