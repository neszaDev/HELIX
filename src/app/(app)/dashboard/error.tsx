"use client";

import { RouteError } from "@/components/RouteError";

export default function DashboardError({ error, retry }: { error: unknown; retry: () => void }) {
  return <RouteError what="the dashboard" error={error} retry={retry} />;
}
