import { connection } from "next/server";
import { Suspense } from "react";

import { Sign, type SignKind } from "@/components/signs/Sign";
import { getApiHealth } from "@/lib/health";

type Row = { label: string; kind: SignKind; text: string };

function StatusList({ rows }: { rows: Row[] }) {
  return (
    <dl className="divide-y divide-rule border-y border-rule text-sm">
      {rows.map((row) => (
        <div key={row.label} className="flex items-center justify-between gap-6 py-2">
          <dt className="text-ink-muted">{row.label}</dt>
          <dd className="font-semibold">
            <Sign kind={row.kind} label={row.text} />
          </dd>
        </div>
      ))}
    </dl>
  );
}

async function LiveStatus() {
  await connection();
  const health = await getApiHealth();
  const reached = health.db !== "unknown";
  return (
    <StatusList
      rows={[
        reached
          ? { label: "API", kind: "ready", text: "Ready" }
          : { label: "API", kind: "failed", text: "Unreachable" },
        health.db === "ok"
          ? { label: "Database", kind: "ready", text: "Ready" }
          : { label: "Database", kind: "failed", text: reached ? "Down" : "Unknown" },
      ]}
    />
  );
}

export function SystemStatus() {
  const checking = (label: string): Row => ({ label, kind: "running", text: "Checking" });
  return (
    <section aria-labelledby="status-heading">
      <h2 id="status-heading" className="mb-2 text-sm font-semibold">
        System status
      </h2>
      <Suspense fallback={<StatusList rows={[checking("API"), checking("Database")]} />}>
        <LiveStatus />
      </Suspense>
    </section>
  );
}
