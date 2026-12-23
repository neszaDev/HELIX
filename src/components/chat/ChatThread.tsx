import Link from "next/link";

import { RecordedPlate } from "@/components/agent/Permit";
import { Sign } from "@/components/signs/Sign";
import type { components } from "@/lib/api/schema";
import type { Citation } from "@/lib/events";

import { CitedText } from "./citations";

export type Message = components["schemas"]["MessageOut"];
export type Note = { kind: "no-source" } | { kind: "failed"; runId: string };
export type Notes = Record<string, Note>;
export type Live = {
  question: string | null;
  answer: string;
  phase: string | null;
  recorded?: boolean;
  /** A finished replay's citations: its answer is never reloaded, so codes render from these. */
  citations?: Citation[];
  /** The run's code while a write waits at the approval gate; the thread says so. */
  awaiting?: string | null;
};

export const PHASE: Record<string, string> = {
  thinking: "Thinking…",
  retrieving: "Searching the knowledge base…",
  calling_tool: "Running a tool…",
  generating: "Writing the answer…",
};

/** The question as a log entry: a hairline and weight mark it, not a bubble. */
function Question({ text }: { text: string }) {
  return (
    <li className="max-w-[72ch] border-t border-rule pt-3 font-semibold whitespace-pre-wrap">
      <span className="sr-only">You: </span>
      {text}
    </li>
  );
}

function NoteLine({ note }: { note: Note }) {
  if (note.kind === "no-source") {
    return (
      <div className="mt-2 grid gap-1 border-y border-rule py-2 text-sm">
        <p className="font-semibold">Not in the knowledge base</p>
        <p className="text-ink-muted">No document covers this, so the answer has no sources.</p>
      </div>
    );
  }
  return (
    <p className="mt-2 flex items-center gap-3 text-sm">
      <Sign kind="failed" label="Run failed" />
      <Link href={`/agent-runs/${note.runId}`} className="text-mandatory underline underline-offset-4">
        View trace
      </Link>
    </p>
  );
}

/** The conversation as a log: stored messages, then the live question and streaming answer. */
export function ChatThread({
  messages,
  notes,
  live,
  onOpen,
}: {
  messages: Message[];
  notes: Notes;
  live: Live | null;
  onOpen: (c: Citation) => void;
}) {
  return (
    // role="log" on the <ol> itself would strip its list semantics and orphan every <li>.
    <div role="log" aria-label="Conversation">
      <ol className="grid content-start gap-6">
        {messages.map((m) =>
          m.role === "user" ? (
            <Question key={m.id} text={m.content} />
          ) : (
            <li key={m.id} className="max-w-[72ch]">
              <span className="sr-only">Agent: </span>
              <CitedText text={m.content} citations={m.citations as Citation[]} onOpen={onOpen} />
              {notes[m.id] ? <NoteLine note={notes[m.id]} /> : null}
              {m.agent_run_id && notes[m.id]?.kind !== "failed" ? (
                <p className="mt-2 text-sm">
                  <Link href={`/agent-runs/${m.agent_run_id}`} className="text-mandatory underline underline-offset-4">
                    Open permit
                  </Link>
                </p>
              ) : null}
            </li>
          ),
        )}
        {live?.recorded ? (
          <li className="max-w-[72ch]">
            <RecordedPlate />
          </li>
        ) : null}
        {live?.question ? <Question text={live.question} /> : null}
        {live && (live.answer || live.phase) ? (
          <li className="max-w-[72ch]" aria-busy={live.phase ? true : undefined}>
            {live.answer && live.citations?.length && !live.phase ? (
              <CitedText text={live.answer} citations={live.citations} onOpen={onOpen} />
            ) : live.answer ? (
              <p className="whitespace-pre-wrap">{live.answer}</p>
            ) : null}
            {live.phase ? (
              <p className="mt-2 text-sm text-ink-muted">
                <Sign kind="running" label={PHASE[live.phase] ?? "Working…"} />
              </p>
            ) : null}
          </li>
        ) : null}
        {live?.awaiting != null && !live.phase ? (
          <li className="max-w-[72ch] text-sm">
            <Sign kind="approval" label={live.awaiting ? `Waiting for sign-off · ${live.awaiting}` : "Waiting for sign-off"} />
          </li>
        ) : null}
      </ol>
    </div>
  );
}

type RunLike = {
  id: string;
  status: string;
  tool_calls: { tool_name: string }[];
  messages: { id: string; role: string; citations: unknown[] }[];
};

/** Notes for the latest run's answer: "not in the knowledge base", or a failed run's trace link. */
export function notesFor(run: RunLike | null): Notes {
  const answer = run?.messages.findLast((m) => m.role === "assistant");
  if (!run || !answer) return {};
  if (run.status === "FAILED") return { [answer.id]: { kind: "failed", runId: run.id } };
  const searched = run.tool_calls.some((c) => c.tool_name === "search_knowledge");
  if (run.status === "COMPLETED" && searched && answer.citations.length === 0) return { [answer.id]: { kind: "no-source" } };
  return {};
}
