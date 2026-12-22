"use client";

import { SendHorizontal } from "lucide-react";
import { useEffect, useId, useState } from "react";

import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";

const MAX = 4000;
const WARN_FROM = 3600;

export function Composer({
  disabledReason,
  onSend,
  draftKey,
  initial,
}: {
  disabledReason: string | null;
  onSend: (text: string) => Promise<boolean>;
  draftKey: string;
  initial?: string;
}) {
  const id = useId();
  const [text, setText] = useState(initial ?? "");
  // The draft survives a reload or a forced sign-in (APP_FLOW §9). Read after mount: sessionStorage is browser-only.
  useEffect(() => {
    const saved = initial ? null : sessionStorage.getItem(draftKey);
    // eslint-disable-next-line react-hooks/set-state-in-effect -- one-time restore of a browser-only value
    if (saved) setText(saved);
  }, [draftKey, initial]);

  const trimmed = text.trim();
  const tooLong = trimmed.length > MAX;
  const canSend = !disabledReason && trimmed.length > 0 && !tooLong;

  function change(value: string) {
    setText(value);
    if (value) sessionStorage.setItem(draftKey, value);
    else sessionStorage.removeItem(draftKey);
  }

  async function submit() {
    if (!canSend) return;
    if (await onSend(trimmed)) change("");
  }

  return (
    <form
      className="grid gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
    >
      <Label htmlFor={id} className="sr-only">
        Message
      </Label>
      <div className="flex items-end gap-2">
        <Textarea
          id={id}
          value={text}
          rows={2}
          disabled={!!disabledReason}
          aria-invalid={tooLong || undefined}
          aria-describedby={`${id}-hint`}
          placeholder="Ask about a policy, an order or a product"
          className="max-h-60 min-h-11 resize-none"
          onChange={(e) => change(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              void submit();
            }
          }}
        />
        <Button type="submit" size="icon" disabled={!canSend} aria-label="Send">
          <SendHorizontal className="size-5" aria-hidden />
        </Button>
      </div>
      <p id={`${id}-hint`} className="flex min-h-5 justify-between gap-4 text-xs text-ink-muted">
        <span>{disabledReason ?? "Enter to send, Shift+Enter for a new line"}</span>
        {trimmed.length >= WARN_FROM ? (
          <span className={cn("tabular", tooLong && "font-semibold text-prohibition")}>
            {trimmed.length}/{MAX}
          </span>
        ) : null}
      </p>
    </form>
  );
}
