import type { Metadata } from "next";
import Link from "next/link";

import { RunSign } from "@/components/agent/RunSign";
import { formatDate } from "@/components/documents/format";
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
        <div className="overflow-x-auto">
          <table className="w-full min-w-[40rem] text-sm">
            <caption className="sr-only">Evaluation runs, newest first</caption>
            <thead className="border-b border-rule text-left text-xs text-ink-muted">
              <tr>
                <th scope="col" className="py-2 pr-4 font-normal">Dataset</th>
                <th scope="col" className="py-2 pr-4 font-normal">Status</th>
                <th scope="col" className="py-2 pr-4 font-normal">Started</th>
                <th scope="col" className="py-2 pr-4 font-normal">Key metric</th>
                <th scope="col" className="py-2 font-normal">Model</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-rule">
              {page.items.map((r) => (
                <tr key={r.id} className="hover:bg-wash">
                  <td className="py-2 pr-4">
                    <Link href={`/evaluations/${r.id}`} className="font-mono font-semibold text-mandatory">
                      {r.dataset_name}
                    </Link>
                    {r.is_baseline && <span className="ml-2 text-xs text-ink-muted">baseline</span>}
                  </td>
                  <td className="py-2 pr-4">
                    <RunSign status={r.status} />
                  </td>
                  <td className="py-2 pr-4 tabular-nums">{formatDate(r.started_at)}</td>
                  <td className="py-2 pr-4 tabular-nums">{keyMetric(r.summary)}</td>
                  <td className="py-2 font-mono text-xs">{typeof r.config.llm === "string" ? r.config.llm : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
