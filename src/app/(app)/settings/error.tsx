"use client";

import { RouteError } from "@/components/RouteError";

export default function SettingsError({ error, retry }: { error: unknown; retry: () => void }) {
  return <RouteError what="settings" error={error} retry={retry} />;
}
