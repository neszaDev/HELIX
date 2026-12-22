"use client";

import { RouteError } from "@/components/RouteError";

export default function EvaluationsError({ error, retry }: { error: unknown; retry: () => void }) {
  return <RouteError what="evaluations" error={error} retry={retry} />;
}
