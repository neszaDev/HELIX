import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { RunSign } from "@/components/agent/RunSign";
import { formatDate } from "@/components/documents/format";
import { type CaseResult, CaseTable } from "@/components/eval/CaseTable";
import { EvalScoreboard, METRICS, type Scores } from "@/components/eval/EvalScoreboard";
import { MetricDeltaChart } from "@/components/eval/MetricDeltaChart";
import { PageContainer } from "@/components/shell/PageContainer";
import { MarkBaselineButton } from "@/components/eval/RunEvalButton";
import { Forbidden, unlessForbidden } from "@/components/Forbidden";
import { ApiError } from "@/lib/api/problem";
import { serverApi } from "@/lib/api/server";
import { getSession } from "@/lib/session";

import type { EvalRun } from "../page";

export const metadata: Metadata = { title: "Evaluation · HELIX AI" };

type Detail = EvalRun & { results: CaseResult[]; baseline_delta: Scores | null };

/** The baseline's values, recovered from this run's values and the stored deltas. */
function baselineOf(summary: Scores, delta: Scores | null): Scores | null {
  if (!delta) return null;
  return Object.fromEntries(
    METRICS.flatMap(([k]) =>
      typeof summary[k] === "number" && typeof delta[k] === "number"
        ? [[k, Math.round(((summary[k] as number) - (delta[k] as number)) * 10000) / 10000]]
        : [],
    ),
  );
}

export default async function EvaluationPage({ params }: { params: Promise<{ id: string }> }) {
  const [{ id }, { user, organization }] = await Promise.all([params, getSession()]);
  if (user.role !== "ADMIN") return <Forbidden />;
  const run = await unlessForbidden(serverApi<Detail>(`/evaluations/${id}`)).catch((err) => {
    if (err instanceof ApiError && (err.status === 404 || err.status === 422)) notFound();
    throw err;
  });
  if (!run) return <Forbidden />;
  const baseline = baselineOf(run.summary, run.baseline_delta);
  const stopped = typeof run.summary.stopped === "string" ? run.summary.stopped : null;
  const demo = user.is_demo || organization.is_demo;
  return (
    <PageContainer className="gap-8">
      <header className="grid gap-2">
        <Link href="/evaluations" className="w-fit text-sm text-mandatory underline underline-offset-4">
          Evaluations
        </Link>
        <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
          <h1 className="font-mono text-2xl font-bold">{run.dataset_name}</h1>
          <RunSign status={run.status} />
          {run.is_baseline && <span className="text-sm text-ink-muted">Baseline</span>}
        </div>
        <p className="text-sm text-ink-muted tabular-nums">
          Version <span className="font-mono">{run.dataset_version}</span> · started {formatDate(run.started_at)}
          {typeof run.config.llm === "string" && (
            <>
              {" "}· model <span className="font-mono">{run.config.llm}</span>
            </>
          )}
        </p>
        {stopped && (
          <p className="text-sm font-semibold text-prohibition">
            Stopped early: {stopped.replace("_", " ")}. The cases scored before it stopped are kept.
          </p>
        )}
      </header>
      <section className="grid gap-4">
        <h2 className="text-base font-bold">Scoreboard</h2>
        <EvalScoreboard summary={run.summary} baseline={baseline} delta={run.baseline_delta} />
        <MetricDeltaChart summary={run.summary} baseline={baseline} />
        {!demo && run.status === "COMPLETED" && !run.is_baseline && <MarkBaselineButton id={run.id} />}
      </section>
      <section className="grid gap-4 border-t border-rule pt-4">
        <h2 className="text-base font-bold">Cases</h2>
        <CaseTable results={run.results} threshold={typeof run.config.threshold === "number" ? run.config.threshold : null} />
      </section>
    </PageContainer>
  );
}
