"use client";

import { RouteError } from "@/components/RouteError";

/** Catches what route-level boundaries can't: a failing (app) layout, e.g. the API down while reading the session. */
export default function AppError({ error, retry }: { error: unknown; retry: () => void }) {
  return (
    <main className="mx-auto max-w-xl px-6 py-16">
      <RouteError what="the workspace" error={error} retry={retry} />
    </main>
  );
}
