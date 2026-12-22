// @vitest-environment jsdom
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh, replace: vi.fn() }) }));

import { DocumentUploader } from "./DocumentUploader";
import { validateFile } from "./validate";

const fetchMock = vi.fn();
beforeEach(() => {
  vi.stubGlobal("fetch", fetchMock);
  document.cookie = "helix_csrf=tok-1";
});
afterEach(() => {
  vi.unstubAllGlobals();
  fetchMock.mockReset();
  refresh.mockReset();
});

const file = (name: string, type: string, size = 10) => {
  const f = new File(["x"], name, { type });
  Object.defineProperty(f, "size", { value: size });
  return f;
};
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": status < 400 ? "application/json" : "application/problem+json" },
  });
// Drag-and-drop ignores the picker's accept filter, so the tests do too.
const setup = () => userEvent.setup({ applyAccept: false });

describe("validateFile", () => {
  it("rejects a .docx", () => {
    expect(validateFile(file("a.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"))).toBe(
      "Only PDF or TXT files.",
    );
  });
  it("rejects a .pdf that is really HTML", () => {
    expect(validateFile(file("x.pdf", "text/html"))).toBe("Only PDF or TXT files.");
  });
  it("rejects a file over 4 MB", () => {
    expect(validateFile(file("big.pdf", "application/pdf", 4.1 * 1024 * 1024))).toBe("Larger than 4 MB.");
  });
  it("accepts PDF and TXT", () => {
    expect(validateFile(file("a.pdf", "application/pdf", 4 * 1024 * 1024))).toBeNull();
    expect(validateFile(file("notes.TXT", "text/plain"))).toBeNull();
  });
});

describe("DocumentUploader", () => {
  it("rejects bad files without a request", async () => {
    const user = setup();
    render(<DocumentUploader />);
    await user.upload(screen.getByLabelText("Choose files"), [
      file("a.docx", "application/msword"),
      file("x.pdf", "text/html"),
      file("big.pdf", "application/pdf", 4.1 * 1024 * 1024),
    ]);
    expect(screen.getAllByText("Only PDF or TXT files.")).toHaveLength(2);
    expect(screen.getByText("Larger than 4 MB.")).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("posts a valid PDF and shows ingestion then the chunk count", async () => {
    let answer!: (r: Response) => void;
    fetchMock.mockReturnValueOnce(new Promise<Response>((r) => (answer = r)));
    const user = setup();
    render(<DocumentUploader />);
    await user.upload(screen.getByLabelText("Choose files"), file("policy.pdf", "application/pdf"));
    expect(await screen.findByText("Ingesting")).toBeInTheDocument();
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/v1/documents");
    expect(init.method).toBe("POST");
    expect(init.body).toBeInstanceOf(FormData);
    expect((init.body as FormData).get("file")).toBeInstanceOf(File);
    expect(new Headers(init.headers).get("X-CSRF-Token")).toBe("tok-1");
    answer(json(201, { status: "READY", chunk_count: 12, error_message: null }));
    expect(await screen.findByText("Ready · 12 chunks")).toBeInTheDocument();
    expect(refresh).toHaveBeenCalled();
  });

  it("shows a failed ingestion's reason", async () => {
    fetchMock.mockResolvedValueOnce(json(201, { status: "FAILED", chunk_count: 0, error_message: "No text found." }));
    const user = setup();
    render(<DocumentUploader />);
    await user.upload(screen.getByLabelText("Choose files"), file("scan.pdf", "application/pdf"));
    expect(await screen.findByText("No text found.")).toBeInTheDocument();
  });

  it("shows a demo_restricted refusal inline", async () => {
    fetchMock.mockResolvedValueOnce(
      json(403, { status: 403, code: "demo_restricted", detail: "The demo knowledge base is read-only.", request_id: "r-9" }),
    );
    const user = setup();
    render(<DocumentUploader />);
    await user.upload(screen.getByLabelText("Choose files"), file("policy.pdf", "application/pdf"));
    expect(await screen.findByText("The demo knowledge base is read-only.")).toBeInTheDocument();
  });

  it("offers a way to sign in when the session ended", async () => {
    fetchMock.mockResolvedValueOnce(json(401, { status: 401, detail: "Your session expired. Sign in again." }));
    const user = setup();
    render(<DocumentUploader />);
    await user.upload(screen.getByLabelText("Choose files"), file("policy.pdf", "application/pdf"));
    expect(await screen.findByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/login");
  });
});
