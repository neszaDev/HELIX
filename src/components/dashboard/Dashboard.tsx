import Link from "next/link";

import { Sign } from "@/components/signs/Sign";

import { MetricFigure } from "./MetricFigure";
import type { Range } from "./RangeTabs";
import { type Bucket, RunsChart } from "./RunsChart";

export type Overview = {
  range: Range;
  runs: number;
  success_rate: number | null;
  p50_latency_ms: number | null;
  p95_latency_ms: number | null;
  tokens_in: number;
  tokens_out: number;
  errors: number;
  pending_approvals: number;
  documents_ready: number;
  latest_eval: { id: string; dataset: string; completed_at: string | null; summary: Record<string, unknown> } | null;
  series: Bucket[];
};
export type Approval = { tool_call_id: string; run_id: string; run_code: string; tool: string; created_at: string };
export type Quota = { runs_used: number; runs_limit: number; live: boolean };

const EVAL_FIGURES: [string, string][] = [
  ["faithfulness", "Faithfulness"],
  ["citation_correctness", "Citation correctness"],
  ["tool_selection_accuracy", "Tool selection"],
  ["recall_at_k", "Recall@k"],
];

const seconds = (ms: number | null) => (ms === null ? null : (ms / 1000).toFixed(1));
const count = (n: number) => n.toLocaleString("en-GB");
const H2 = "text-base font-bold";

/** /dashboard body: usage figures for the range, the runs chart, approvals waiting, the last eval. */
export function Dashboard({
  data,
  approvals,
  quota,
  admin,
}: {
  data: Overview;
  approvals: Approval[];
  quota: Quota | null;
  admin: boolean;
}) {
  const latest = admin ? data.latest_eval : null;
  return (
    <div className="grid gap-8">
      <section aria-label="Figures" className="grid grid-cols-2 gap-x-6 gap-y-6 sm:grid-cols-4">
        <MetricFigure label="Runs" value={count(data.runs)} />
        <MetricFigure
          label="Success rate"
          value={data.success_rate === null ? null : Math.round(data.success_rate * 100)}
          unit="%"
        />
        <MetricFigure label="p50 latency" value={seconds(data.p50_latency_ms)} unit="s" />
        <MetricFigure label="p95 latency" value={seconds(data.p95_latency_ms)} unit="s" />
        <MetricFigure label="Tokens in" value={count(data.tokens_in)} />
        <MetricFigure label="Tokens out" value={count(data.tokens_out)} />
        <MetricFigure label="Failed runs" value={count(data.errors)} />
        <MetricFigure label="Documents ready" value={count(data.documents_ready)} />
        {quota && <MetricFigure label="Runs today" value={`${quota.runs_used}/${quota.runs_limit}`} />}
      </section>

      <section className="border-t border-rule pt-4">
        {data.runs === 0 ? (
          <p className="text-sm text-ink-muted">No runs in this range.</p>
        ) : (
          <RunsChart series={data.series} range={data.range} />
        )}
      </section>

      <section className="grid gap-3 border-t border-rule pt-4">
        <h2 className={H2}>Waiting for approval</h2>
        {approvals.length === 0 ? (
          <p className="text-sm text-ink-muted">Nothing is waiting for approval.</p>
        ) : (
          <ul className="divide-y divide-rule border-y border-rule">
            {approvals.map((a) => (
              <li key={a.tool_call_id}>
                <Link
                  href={`/agent-runs/${a.run_id}`}
                  className="flex min-h-11 flex-wrap items-center gap-x-4 gap-y-1 px-1 py-2 text-sm hover:bg-wash"
                >
                  <span className="font-mono font-semibold text-mandatory">{a.run_code}</span>
                  <span className="font-mono">{a.tool}</span>
                  <Sign kind="approval" className="ml-auto" />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>

      {latest && (
        <section className="grid gap-4 border-t border-rule pt-4">
          <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
            <h2 className={H2}>Latest evaluation</h2>
            <span className="font-mono text-xs text-ink-muted">{latest.dataset}</span>
            <Link href="/evaluations" className="ml-auto text-sm text-mandatory underline underline-offset-4">
              All evaluations
            </Link>
          </div>
          <div className="grid grid-cols-2 gap-6 sm:grid-cols-4">
            {EVAL_FIGURES.map(([key, label]) => {
              const v = latest.summary[key];
              return <MetricFigure key={key} label={label} value={typeof v === "number" ? v.toFixed(2) : null} />;
            })}
          </div>
        </section>
      )}
    </div>
  );
}
