import { connection } from "next/server";
import { Suspense } from "react";

import { type ApiHealth, getApiHealth } from "@/lib/health";

type Row = { label: string; state: "ok" | "error" | "unknown" };

const STATE_TEXT: Record<Row["state"], string> = {
  ok: "Ready",
  error: "Down",
  unknown: "Unreachable",
};

function StatusMark({ state }: { state: Row["state"] }) {
  // Shape carries the meaning as well as colour: square = ready, circle-slash = down, hollow = unknown.
  if (state === "ok") return <rect x="2" y="2" width="12" height="12" className="fill-safe" />;
  if (state === "error")
    return (
      <g className="stroke-prohibition" strokeWidth="2" fill="none">
        <circle cx="8" cy="8" r="6" />
        <line x1="3.8" y1="12.2" x2="12.2" y2="3.8" />
      </g>
    );
  return (
    <rect x="2.5" y="2.5" width="11" height="11" className="fill-none stroke-ink-muted" strokeWidth="1.5" />
  );
}

function StatusList({ rows }: { rows: Row[] }) {
  return (
    <dl className="divide-y divide-rule border-y border-rule">
      {rows.map((row) => (
        <div key={row.label} className="flex items-center justify-between gap-6 py-3">
          <dt className="text-ink-muted">{row.label}</dt>
          <dd className="flex items-center gap-2 font-semibold">
            <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
              <StatusMark state={row.state} />
            </svg>
            {STATE_TEXT[row.state]}
          </dd>
        </div>
      ))}
    </dl>
  );
}

async function LiveStatus() {
  await connection();
  const health: ApiHealth = await getApiHealth();
  const api = health.db === "unknown" ? "unknown" : "ok";
  return (
    <StatusList
      rows={[
        { label: "API", state: api },
        { label: "Database", state: health.db },
      ]}
    />
  );
}

export default function Home() {
  return (
    <main className="mx-auto flex min-h-dvh max-w-xl flex-col justify-center px-6 py-16">
      <h1 className="text-5xl font-bold tracking-tight">HELIX AI</h1>
      <p className="mt-3 mb-12 max-w-[60ch] text-lg text-ink-muted">
        Enterprise knowledge and operations agent. Every answer cites its source; every write
        waits for a human sign-off.
      </p>
      <h2 className="mb-3 text-sm font-semibold">System status</h2>
      <Suspense
        fallback={
          <StatusList
            rows={[
              { label: "API", state: "unknown" },
              { label: "Database", state: "unknown" },
            ]}
          />
        }
      >
        <LiveStatus />
      </Suspense>
    </main>
  );
}
