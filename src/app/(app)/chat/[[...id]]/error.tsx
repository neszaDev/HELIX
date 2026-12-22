"use client";

import { RouteError } from "@/components/RouteError";

export default function ChatError({ error, retry }: { error: unknown; retry: () => void }) {
  return <RouteError what="the conversation" error={error} retry={retry} />;
}
