"use client";

import { useEffect, useId, useRef, useState } from "react";

import { Sign } from "@/components/signs/Sign";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";

import type { Pending } from "./run-state";

/** Yellow-black barrier band: the only place the warning colour is used as a surface. */
const BAND = { backgroundImage: "repeating-linear-gradient(-45deg, var(--warning) 0 12px, var(--ink) 12px 24px)" };

const LABEL: Record<string, string> = { order_number: "Order" };
const sentence = (s: string) => s.charAt(0).toUpperCase() + s.slice(1).toLowerCase().replaceAll("_", " ");
// Enum values (HIGH, WRONG_ITEM) read as words; free text and codes (ORD-1042) stay as written.
const value = (v: unknown) => (typeof v === "string" ? (/^[A-Z_]+$/.test(v) ? sentence(v) : v) : JSON.stringify(v));

export function ApprovalGate({
  pending,
  busy,
  onDecide,
}: {
  pending: Pending;
  busy: boolean;
  onDecide: (decision: "approve" | "reject", note: string) => void;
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
        <h3 id={`${noteId}-h`} ref={heading} tabIndex={-1} className="flex items-center gap-2 text-lg font-semibold outline-none!">
          <Sign kind="approval" label="" size={20} />
          <span>Approval needed · step {pending.step}</span>
        </h3>
        {pending.summary ? <p className="text-base">{pending.summary}</p> : null}
        <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-4 gap-y-1 text-sm">
          {Object.entries(pending.args).map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="text-ink-muted">{LABEL[k] ?? sentence(k)}</dt>
              <dd className={k === "order_number" ? "font-mono" : undefined}>{value(v)}</dd>
            </div>
          ))}
        </dl>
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
      </div>
      <div className="h-3" style={BAND} aria-hidden />
    </section>
  );
}
