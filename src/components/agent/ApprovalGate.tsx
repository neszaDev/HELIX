"use client";

import { useEffect, useId, useRef, useState } from "react";

import { Sign } from "@/components/signs/Sign";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";

import type { Pending } from "./run-state";

/** Yellow-black barrier band: the only place the warning colour is used as a surface. */
const BAND = { backgroundImage: "repeating-linear-gradient(-45deg, var(--warning) 0 12px, var(--ink) 12px 24px)" };

export function ApprovalGate({
  pending,
  busy,
  onDecide,
  decided = null,
}: {
  pending: Pending;
  busy: boolean;
  onDecide: (decision: "approve" | "reject", note: string) => void;
  decided?: string | null;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  const noteId = useId();
  const [note, setNote] = useState("");
  useEffect(() => {
    heading.current?.focus();
  }, [pending.toolCallId]);

  return (
    <section aria-labelledby={`${noteId}-h`} className="border-2 border-ink bg-surface">
      <div className="h-3" style={BAND} aria-hidden />
      <div className="grid gap-3 p-4">
        <h3 id={`${noteId}-h`} ref={heading} tabIndex={-1} className="flex items-center gap-2 text-lg font-semibold">
          <Sign kind="approval" label="" size={20} />
          <span>Approval needed · step {pending.step}</span>
        </h3>
        {pending.summary ? (
          <p className="text-base">{pending.summary}</p>
        ) : (
          <div className="grid gap-1">
            <p className="font-mono text-sm font-semibold">{pending.tool}</p>
            <pre className="overflow-x-auto bg-wash p-2 font-mono text-xs whitespace-pre-wrap">{JSON.stringify(pending.args, null, 2)}</pre>
          </div>
        )}
        {decided ? (
          <p className="font-semibold">Already decided: {decided}</p>
        ) : (
          <>
            <div className="grid gap-1">
              <Label htmlFor={noteId}>Note (optional)</Label>
              <Textarea id={noteId} maxLength={500} rows={2} value={note} onChange={(e) => setNote(e.target.value)} disabled={busy} />
            </div>
            <div className="flex flex-wrap gap-2">
              <Button disabled={busy} onClick={() => onDecide("approve", note.trim())}>
                Approve ticket
              </Button>
              <Button variant="outline" disabled={busy} onClick={() => onDecide("reject", note.trim())}>
                Reject ticket
              </Button>
            </div>
          </>
        )}
      </div>
      <div className="h-3" style={BAND} aria-hidden />
    </section>
  );
}
