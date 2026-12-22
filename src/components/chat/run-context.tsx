"use client";

import { createContext, useContext } from "react";

import { initialRun } from "@/components/agent/run-state";

import { useRun } from "./use-run";

type ChatRun = ReturnType<typeof useRun>;
const RunContext = createContext<ChatRun | null>(null);

/**
 * Holds the chat's live run in the /chat layout. The page below it remounts when the URL gains the
 * conversation id (a new segment key), and the live stream, budget and announcement must survive that.
 */
export function RunProvider({ children }: { children: React.ReactNode }) {
  const chat = useRun(initialRun);
  return (
    <RunContext value={chat}>
      {children}
      <p role="status" aria-atomic="true" className="sr-only">
        {chat.announce}
      </p>
    </RunContext>
  );
}

export function useChatRun(): ChatRun {
  const chat = useContext(RunContext);
  if (!chat) throw new Error("useChatRun needs a RunProvider (app/(app)/chat/layout.tsx)");
  return chat;
}
