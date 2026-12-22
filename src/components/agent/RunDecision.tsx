"use client";

import { useState } from "react";

import { CitationViewer } from "@/components/chat/CitationViewer";
import { CitedText } from "@/components/chat/citations";
import { useRun } from "@/components/chat/use-run";
import { formatDate } from "@/components/documents/format";
import type { Citation } from "@/lib/events";

import { ApprovalGate } from "./ApprovalGate";
import { BudgetStrip } from "./BudgetStrip";
import { Permit } from "./Permit";
import { RunSign } from "./RunSign";
import type { RunState } from "./run-state";

const H2 = "text-lg font-semibold";

/** Permit sections 2–4 for one stored run; a pending write can be decided here and streams in place. */
export function RunDecision({ seed, summary }: { seed: RunState; summary: string | null }) {
  const { run, busy, notice, announce, decided, decide } = useRun(seed);
  const [citation, setCitation] = useState<Citation | null>(null);
  const signed = run.items.filter((i) => i.decidedAt);

  return (
    <>
      <section aria-labelledby="s2" className="grid gap-3">
        <h2 id="s2" className={H2}>2 Work items</h2>
        <Permit run={run} variant="page" />
      </section>
      <section aria-labelledby="s3" className="grid gap-3">
        <h2 id="s3" className={H2}>3 Sign-off</h2>
        {signed.length === 0 && !run.pending ? <p className="text-sm text-ink-muted">No write needed approval.</p> : null}
        <ul className="grid gap-2">
          {signed.map((i) => (
            <li key={i.toolCallId} className="flex flex-wrap items-baseline gap-x-4 gap-y-1 border-y border-rule py-2 text-sm">
              <span className="font-mono text-xs">
                {run.code} #{i.step}
              </span>
              <RunSign status={i.status === "SUCCEEDED" ? "APPROVED" : i.status} />
              <span className="text-ink-muted">{formatDate(i.decidedAt!)}</span>
              {i.note ? <span>“{i.note}”</span> : null}
            </li>
          ))}
        </ul>
        {run.pending ? (
          <div className="max-w-xl">
            <ApprovalGate pending={run.pending} busy={busy} decided={decided} onDecide={(d, note) => void decide(d, note)} />
          </div>
        ) : null}
        {notice ? <p className="text-sm">{notice}</p> : null}
      </section>
      <section aria-labelledby="s4" className="grid gap-3">
        <h2 id="s4" className={H2}>4 Result</h2>
        {run.answer ? (
          <CitedText text={run.answer} citations={run.citations} onOpen={setCitation} />
        ) : (
          <p className="text-sm text-ink-muted">{run.status === "AWAITING_APPROVAL" ? "Waiting for the sign-off." : "No answer stored."}</p>
        )}
        {summary ? (
          <p className="text-sm">
            <span className="font-semibold">Summary </span>
            <span className="font-mono text-xs">{summary}</span>
          </p>
        ) : null}
      </section>
      <BudgetStrip usage={run.usage} />
      <p role="status" aria-atomic="true" className="sr-only">
        {announce}
      </p>
      <CitationViewer citation={citation} onClose={() => setCitation(null)} />
    </>
  );
}
