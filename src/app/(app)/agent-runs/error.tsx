"use client";

import { RouteError } from "@/components/RouteError";

export default function RunsError({ error, retry }: { error: unknown; retry: () => void }) {
  return <RouteError what="agent runs" error={error} retry={retry} />;
}
