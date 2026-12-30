import Link from "next/link";

import { RunSign } from "@/components/agent/RunSign";
import { formatDate } from "@/components/documents/format";
import { present } from "@/components/eval/EvalScoreboard";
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
  documents_processing: number;
  documents_failed: number;
  latest_eval: { id: string; dataset: string; completed_at: string | null; summary: Record<string, unknown> } | null;
  series: Bucket[];
  recent_runs: { id: string; run_code: string; status: string; input: string; started_at: string }[];
};
export type Approval = { tool_call_id: string; run_id: string; run_code: string; tool: string; created_at: string };
export type Quota = { runs_used: number; runs_limit: number; live: boolean };


const seconds = (ms: number | null) => (ms === null ? null : (ms / 1000).toFixed(1));
const count = (n: number) => n.toLocaleString("en-GB");
const H2 = "text-base font-bold";

/** /dashboard body: real usage, knowledge health, pending work, and recent traces. */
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
    <div className="grid gap-10">
      <section aria-label="Workspace activity" className="grid grid-cols-2 gap-x-6 gap-y-6 sm:grid-cols-4">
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
        <MetricFigure label="Approvals waiting" value={count(data.pending_approvals)} />
        {/* The top-bar meter carries this from md up. */}
        {quota && (
          <MetricFigure className="md:hidden" label="Runs today" value={`${quota.runs_used}/${quota.runs_limit}`} />
        )}
      </section>

      <section aria-label="Run activity" className="grid gap-3 border-t border-rule pt-5">
        <h2 className={H2}>Run activity</h2>
        {data.runs === 0 ? (
          <p className="text-sm text-ink-muted">No runs in this range. Start a conversation to record the first run.</p>
        ) : (
          <RunsChart series={data.series} range={data.range} />
        )}
      </section>

      <section className="grid gap-4 border-t border-rule pt-5">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className={H2}>Knowledge health</h2>
          <Link href="/knowledge" className="text-sm text-mandatory underline underline-offset-4">Open knowledge</Link>
        </div>
        <div className="grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-4">
          <MetricFigure label="Documents ready" value={count(data.documents_ready)} />
          <MetricFigure label="Processing or queued" value={count(data.documents_processing)} />
          <MetricFigure label="Failed" value={count(data.documents_failed)} />
          <MetricFigure label="Total in view" value={count(data.documents_ready + data.documents_processing + data.documents_failed)} />
        </div>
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

      <section className="grid gap-3 border-t border-rule pt-5">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className={H2}>Recent activity</h2>
          <Link href="/agent-runs" className="text-sm text-mandatory underline underline-offset-4">All agent runs</Link>
        </div>
        {data.recent_runs.length === 0 ? (
          <p className="text-sm text-ink-muted">No agent runs have been recorded yet.</p>
        ) : (
          <ul className="divide-y divide-rule border-y border-rule">
            {data.recent_runs.map((run) => (
              <li key={run.id}>
                <Link href={`/agent-runs/${run.id}`} className="flex min-h-12 flex-wrap items-center gap-x-4 gap-y-1 px-2 py-2 text-sm hover:bg-wash">
                  <span className="font-mono font-semibold text-mandatory">{run.run_code}</span>
                  <span className="min-w-0 flex-1 truncate">{run.input}</span>
                  <RunSign status={run.status} />
                  <time dateTime={run.started_at} className="text-xs text-ink-muted">{formatDate(run.started_at)}</time>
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
            {present(latest.summary)
              .slice(0, 4)
              .map(([key, label]) => (
                <MetricFigure key={key} label={label} value={(latest.summary[key] as number).toFixed(2)} />
              ))}
          </div>
        </section>
      )}
    </div>
  );
}
