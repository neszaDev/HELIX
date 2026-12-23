// @vitest-environment jsdom
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { Citation } from "@/lib/events";

import { CitedText, splitCitations } from "./citations";

const A: Citation = { code: "DOC-02 p.4", chunk_id: "c1", document_id: "d1", page: 4, filename: "returns.pdf", score: 0.8 };
const B: Citation = { code: "DOC-05", chunk_id: "c2", document_id: "d5", page: null, filename: "care.txt", score: 0.7 };

describe("citations", () => {
  it("turns a returned code into a button", async () => {
    const onOpen = vi.fn();
    render(<CitedText text="Yes [DOC-02 p.4]." citations={[A]} onOpen={onOpen} />);
    const button = screen.getByRole("button", { name: "Open source DOC-02 p.4, returns.pdf" });
    expect(button).toHaveTextContent("DOC-02 p.4");
    await userEvent.click(button);
    expect(onOpen).toHaveBeenCalledWith(A);
  });

  it("renders the model's bold, inline code and list markers instead of showing the raw syntax", () => {
    const { container } = render(
      <CitedText text={"**Yes**, use `TCK-1` [DOC-05]:\n- keep the box\n* bring the receipt"} citations={[B]} onOpen={() => {}} />,
    );
    expect(container.querySelector("strong")).toHaveTextContent("Yes");
    expect(container.querySelector("code")).toHaveTextContent("TCK-1");
    expect(screen.getByRole("button", { name: "Open source DOC-05, care.txt" })).toBeInTheDocument();
    expect(container.textContent).toBe("Yes, use TCK-1 DOC-05:\n• keep the box\n• bring the receipt");
  });

  it("leaves an unmatched marker as plain text", () => {
    render(<CitedText text="See [DOC-09 p.1] here" citations={[A]} onOpen={() => {}} />);
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByText("See [DOC-09 p.1] here")).toBeInTheDocument();
  });

  it("handles two codes and adjacent text", () => {
    expect(splitCitations("A [DOC-02 p.4][DOC-05] b [x]", [A, B])).toEqual(["A ", A, B, " b [x]"]);
  });
});
