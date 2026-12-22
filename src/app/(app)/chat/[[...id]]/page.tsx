import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { initialRun, runFromDetail } from "@/components/agent/run-state";
import { type Message, notesFor } from "@/components/chat/ChatThread";
import { ChatWorkspace } from "@/components/chat/ChatWorkspace";
import { RecentConversations } from "@/components/chat/RecentConversations";
import { ApiError } from "@/lib/api/problem";
import type { components } from "@/lib/api/schema";
import { serverApi } from "@/lib/api/server";

export const metadata: Metadata = { title: "Chat · HELIX AI" };

type RunDetail = components["schemas"]["RunDetail"];

async function messagesOf(id: string): Promise<Message[]> {
  try {
    return await serverApi<Message[]>(`/conversations/${encodeURIComponent(id)}/messages`);
  } catch (err) {
    // A foreign or deleted conversation is a 404; a malformed ID is a 422.
    if (err instanceof ApiError && (err.status === 404 || err.status === 422)) notFound();
    throw err;
  }
}

// One optional catch-all for /chat and /chat/{id}: after the first message the URL changes with
// history.replaceState, and the refresh must render the same page so the live stream survives.
export default async function ChatPage({ params }: { params: Promise<{ id?: string[] }> }) {
  const { id } = await params;
  if (id && id.length > 1) notFound();
  const convId = id?.[0] ?? null;
  if (!convId) {
    return (
      <ChatWorkspace convId={null} messages={[]} notes={{}} seed={initialRun}>
        <RecentConversations />
      </ChatWorkspace>
    );
  }
  const messages = await messagesOf(convId);
  const runId = messages.at(-1)?.agent_run_id;
  const run = runId ? await serverApi<RunDetail>(`/agent/runs/${runId}`) : null;
  return <ChatWorkspace convId={convId} messages={messages} notes={notesFor(run)} seed={run ? runFromDetail(run) : initialRun} />;
}
