import type { Metadata } from "next";
import Link from "next/link";

import { RunSign } from "@/components/agent/RunSign";
import { METRICS } from "@/components/eval/EvalScoreboard";
import { RunEvalButton } from "@/components/eval/RunEvalButton";
import { Forbidden, unlessForbidden } from "@/components/Forbidden";
import { serverApi } from "@/lib/api/server";
import { getSession } from "@/lib/session";

export const metadata: Metadata = { title: "Evaluations · HELIX AI" };

export type EvalRun = {
  id: string;
  dataset_name: string;
  dataset_version: string;
  config: Record<string, unknown>;
  status: string;
  summary: Record<string, unknown>;
  is_baseline: boolean;
  started_at: string;
  completed_at: string | null;
};

function keyMetric(summary: Record<string, unknown>): string {
  const hit = ["faithfulness", "recall_at_k"].find((k) => typeof summary[k] === "number");
  if (!hit) return "—";
  const label = METRICS.find(([k]) => k === hit)?.[1];
  return `${label} ${(summary[hit] as number).toFixed(2)}`;
}

const STARTED = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  timeZone: "UTC",
});
const started = (iso: string) => STARTED.format(new Date(iso));
const model = (r: EvalRun) => (typeof r.config.llm === "string" ? r.config.llm : "Retrieval only");

function Dataset({ run }: { run: EvalRun }) {
  return (
    <span className="inline-flex flex-wrap items-baseline gap-x-2">
      <Link href={`/evaluations/${run.id}`} className="font-mono font-semibold text-mandatory">
        {run.dataset_name}
      </Link>
      <span className="font-mono text-xs text-ink-muted">{run.dataset_version}</span>
      {run.is_baseline && <span className="text-xs text-ink-muted">baseline</span>}
    </span>
  );
}

export default async function EvaluationsPage() {
  const { user } = await getSession();
  const page = user.role === "ADMIN" ? await unlessForbidden(serverApi<{ items: EvalRun[] }>("/evaluations")) : null;
  if (!page) return <Forbidden />;
  return (
    <div className="grid max-w-6xl gap-6">
      <header className="grid gap-1">
        <h1 className="text-2xl font-bold">Evaluations</h1>
        <p className="max-w-prose text-sm text-ink-muted">
          The retrieval suite runs here in seconds. The answer and agent suites call the free model case by case, so
          they run from the command line (<span className="font-mono">run_eval --suite full</span>) and appear below
          when they finish.
        </p>
      </header>
      <RunEvalButton />
      {page.items.length === 0 ? (
        <p className="text-sm text-ink-muted">No evaluations yet.</p>
      ) : (
        <>
          <table className="w-full text-sm max-md:hidden">
            <caption className="sr-only">Evaluation runs, newest first</caption>
            <thead className="border-b border-rule text-left text-xs text-ink-muted">
              <tr>
                <th scope="col" className="py-2 pr-4 font-normal">Dataset</th>
                <th scope="col" className="py-2 pr-4 font-normal">Status</th>
                <th scope="col" className="py-2 pr-4 font-normal">Started (UTC)</th>
                <th scope="col" className="py-2 pr-4 font-normal">Key metric</th>
                <th scope="col" className="py-2 font-normal">Model</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-rule">
              {page.items.map((r) => (
                <tr key={r.id} className="hover:bg-wash">
                  <td className="py-2 pr-4">
                    <Dataset run={r} />
                  </td>
                  <td className="py-2 pr-4">
                    <RunSign status={r.status} />
                  </td>
                  <td className="py-2 pr-4 tabular-nums">{started(r.started_at)}</td>
                  <td className="py-2 pr-4 tabular-nums">{keyMetric(r.summary)}</td>
                  <td className="py-2 font-mono text-xs">{model(r)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {/* Below md the rows stack: the table's columns would scroll off-screen. */}
          <ul aria-label="Evaluation runs, newest first" className="divide-y divide-rule border-y border-rule md:hidden">
            {page.items.map((r) => (
              <li key={r.id} className="grid gap-1 py-3 text-sm">
                <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
                  <Dataset run={r} />
                  <RunSign status={r.status} />
                </div>
                <p className="text-ink-muted tabular-nums">
                  {started(r.started_at)} UTC · {keyMetric(r.summary)}
                </p>
                <p className="font-mono text-xs">{model(r)}</p>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
