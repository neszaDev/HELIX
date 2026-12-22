"use client";

import { RouteError } from "@/components/RouteError";

export default function DocumentError({ error, retry }: { error: unknown; retry: () => void }) {
  return <RouteError what="this document" error={error} retry={retry} />;
}
