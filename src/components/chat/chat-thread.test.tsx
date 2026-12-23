// @vitest-environment jsdom
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { initialRun } from "@/components/agent/run-state";

import { ChatThread, type Message, notesFor } from "./ChatThread";
import { ChatWorkspace } from "./ChatWorkspace";

const m = vi.hoisted(() => ({ send: vi.fn(), decide: vi.fn() }));
vi.mock("./run-context", () => ({
  useChatRun: () => ({ run: initialRun, busy: false, notice: null, announce: "", decided: null, question: null, send: m.send, decide: m.decide, load: vi.fn() }),
}));
vi.mock("@/lib/api/client", () => ({ api: vi.fn(), apiStream: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

const msg = (over: Partial<Message>): Message => ({
  id: "m1",
  role: "assistant",
  content: "Answer",
  citations: [],
  agent_run_id: "r1",
  created_at: "2026-12-22T10:00:00Z",
  ...over,
});

describe("ChatThread", () => {
  it("a finished replay renders its citation codes as buttons", () => {
    const citation = { code: "DOC-01 p.1", chunk_id: "c1", document_id: "d1", page: 1, filename: "f.txt", score: 0.8 };
    render(
      <ChatThread
        messages={[]}
        notes={{}}
        live={{ question: "q", answer: "Within 30 days [DOC-01 p.1]", phase: null, recorded: true, citations: [citation] }}
        onOpen={() => {}}
      />,
    );
    expect(screen.getByText("Recorded run")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /DOC-01 p\.1/ })).toBeInTheDocument();
  });

  it("keeps the entries a list inside the log, so each item is announced as a list item", () => {
    render(<ChatThread messages={[msg({ id: "u", role: "user", content: "Q" }), msg({})]} notes={{}} live={null} onOpen={() => {}} />);
    expect(within(screen.getByRole("log")).getByRole("list").children).toHaveLength(2);
  });

  it("shows a waiting line, not silence, while a write waits for sign-off", () => {
    render(<ChatThread messages={[]} notes={{}} live={{ question: "Raise a ticket", answer: "", phase: null, awaiting: "RUN-0088" }} onOpen={() => {}} />);
    expect(within(screen.getByRole("log")).getByText("Waiting for sign-off · RUN-0088")).toBeInTheDocument();
  });

  it("drops the run code from the waiting line when the run has none yet", () => {
    render(<ChatThread messages={[]} notes={{}} live={{ question: "Raise a ticket", answer: "", phase: null, awaiting: "" }} onOpen={() => {}} />);
    expect(within(screen.getByRole("log")).getByText("Waiting for sign-off")).toBeInTheDocument();
  });

  it("links each answer to the permit of the run that wrote it", () => {
    render(<ChatThread messages={[msg({ id: "u", role: "user", content: "Q" }), msg({})]} notes={{}} live={null} onOpen={() => {}} />);
    const links = screen.getAllByRole("link", { name: "Open permit" });
    expect(links).toHaveLength(1);
    expect(links[0]).toHaveAttribute("href", "/agent-runs/r1");
  });

  it("log role and no per-token announcements", () => {
    render(<ChatThread messages={[]} notes={{}} live={{ question: "Q?", answer: "partial ans", phase: "generating" }} onOpen={() => {}} />);
    const log = screen.getByRole("log");
    expect(log).toHaveTextContent("partial ans");
    expect(log).toHaveTextContent("Writing the answer…");
    for (const s of screen.queryAllByRole("status")) expect(s).not.toHaveTextContent("partial ans");
  });

  it("shows the not-in-knowledge-base notice only for flagged messages", () => {
    render(
      <ChatThread
        messages={[msg({ id: "a" }), msg({ id: "b", content: "No idea" })]}
        notes={{ b: { kind: "no-source" } }}
        live={null}
        onOpen={() => {}}
      />,
    );
    const items = screen.getAllByRole("listitem");
    expect(within(items[0]).queryByText("Not in the knowledge base")).toBeNull();
    expect(within(items[1]).getByText("Not in the knowledge base")).toBeInTheDocument();
  });

  it("failed run links to its trace", () => {
    render(
      <ChatThread messages={[msg({ id: "f", content: "Stopped" })]} notes={{ f: { kind: "failed", runId: "r9" } }} live={null} onOpen={() => {}} />,
    );
    expect(screen.getByRole("link", { name: "View trace" })).toHaveAttribute("href", "/agent-runs/r9");
  });
});

describe("ChatWorkspace", () => {
  it("suggestions fill the composer without sending", async () => {
    render(<ChatWorkspace convId={null} messages={[]} notes={{}} seed={initialRun} />);
    await userEvent.click(screen.getByRole("button", { name: "Was ORD-1042 delivered in full?" }));
    expect(screen.getByLabelText("Message")).toHaveValue("Was ORD-1042 delivered in full?");
    expect(m.send).not.toHaveBeenCalled();
  });
});

describe("notesFor", () => {
  const base = { id: "r1", tool_calls: [] as { tool_name: string }[], messages: [{ id: "a1", role: "assistant", citations: [] as unknown[] }] };
  it("flags an uncited answer after a knowledge search", () => {
    expect(notesFor({ ...base, status: "COMPLETED", tool_calls: [{ tool_name: "search_knowledge" }] })).toEqual({ a1: { kind: "no-source" } });
  });
  it("does not flag an answer without a search, or with citations", () => {
    expect(notesFor({ ...base, status: "COMPLETED" })).toEqual({});
    expect(
      notesFor({ ...base, status: "COMPLETED", tool_calls: [{ tool_name: "search_knowledge" }], messages: [{ id: "a1", role: "assistant", citations: [{}] }] }),
    ).toEqual({});
  });
  it("links a failed run's message to its trace", () => {
    expect(notesFor({ ...base, status: "FAILED" })).toEqual({ a1: { kind: "failed", runId: "r1" } });
  });
  it("no run, no notes", () => {
    expect(notesFor(null)).toEqual({});
  });
});
