"use client";

import { RouteError } from "@/components/RouteError";

export default function KnowledgeError({ error, retry }: { error: unknown; retry: () => void }) {
  return <RouteError what="documents" error={error} retry={retry} />;
}
