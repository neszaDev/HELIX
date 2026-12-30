import { ArrowLeft } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { BudgetStrip } from "@/components/agent/BudgetStrip";
import { RunDecision } from "@/components/agent/RunDecision";
import { RunSign } from "@/components/agent/RunSign";
import { PageContainer } from "@/components/shell/PageContainer";
import { runFromDetail } from "@/components/agent/run-state";
import { formatDate } from "@/components/documents/format";
import { ApiError } from "@/lib/api/problem";
import type { components } from "@/lib/api/schema";
import { serverApi } from "@/lib/api/server";

export const metadata: Metadata = { title: "Agent run · HELIX AI" };

type RunDetail = components["schemas"]["RunDetail"];
const H2 = "text-lg font-semibold";
const TH = "h-10 px-3 text-left text-xs font-semibold text-ink-muted whitespace-nowrap";
const TD = "px-3 py-2 max-md:p-0";
const UNIT = "md:hidden";
// Stacked rows below md lose the header row; these name each cell to a screen reader instead.
const LABEL = "sr-only md:hidden";

export default async function RunPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  let run: RunDetail;
  try {
    run = await serverApi<RunDetail>(`/agent/runs/${encodeURIComponent(id)}`);
  } catch (err) {
    // Foreign org or someone else's run: 404 by design; a malformed ID: 422.
    if (err instanceof ApiError && (err.status === 404 || err.status === 422)) notFound();
    throw err;
  }

  return (
    <PageContainer className="max-w-4xl gap-8">
      <Link href="/agent-runs" className="inline-flex w-fit items-center gap-1 text-sm text-mandatory hover:underline">
        <ArrowLeft className="size-4" aria-hidden /> Agent runs
      </Link>
      <header className="flex flex-wrap items-baseline gap-x-4 gap-y-1 border-b border-rule pb-4">
        <h1 className="font-mono text-2xl font-bold">{run.code}</h1>
        <RunSign status={run.status} />
        {run.latency_ms !== null ? <span className="tabular text-sm text-ink-muted">{run.latency_ms} ms active</span> : null}
      </header>
      <section aria-labelledby="s1" className="grid gap-2">
        <h2 id="s1" className={H2}>1 Request</h2>
        <p className="max-w-[72ch] whitespace-pre-wrap">{run.input}</p>
        <p className="flex flex-wrap gap-x-4 text-sm text-ink-muted">
          <span>Started {formatDate(run.started_at)}</span>
          <Link href={`/chat/${run.conversation_id}`} className="text-mandatory underline underline-offset-4">
            Open conversation
          </Link>
        </p>
      </section>
      <RunDecision seed={runFromDetail(run)} summary={run.reasoning_summary} />
      <section aria-labelledby="s5" className="grid gap-3">
        <h2 id="s5" className={H2}>5 Usage</h2>
        <BudgetStrip
          usage={{ input_tokens: run.input_tokens, output_tokens: run.output_tokens, iterations: run.iterations, budget: null }}
        />
        {run.llm_calls.length === 0 ? (
          <p className="text-sm text-ink-muted">No model calls recorded.</p>
        ) : (
          // Focusable so keyboard users can scroll it sideways between md and lg; stacks below md.
          <div role="region" aria-label="Model calls" className="border-y border-rule">
            <table className="w-full text-sm max-md:block">
              <thead className="border-b border-rule max-md:hidden">
                <tr>
                  <th scope="col" className={TH}>Model</th>
                  <th scope="col" className={TH}>Purpose</th>
                  <th scope="col" className={`${TH} text-right`}>Tokens in</th>
                  <th scope="col" className={`${TH} text-right`}>Tokens out</th>
                  <th scope="col" className={`${TH} text-right`}>Latency</th>
                  <th scope="col" className={TH}>Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-rule max-md:block">
                {run.llm_calls.map((c, i) => (
                  <tr key={i} className="max-md:flex max-md:flex-wrap max-md:items-baseline max-md:gap-x-3 max-md:gap-y-1 max-md:px-1 max-md:py-3">
                    <td className={`${TD} font-mono text-xs break-all max-md:basis-full`}>
                      <span className={LABEL}>Model: </span>
                      {c.provider}/{c.model}
                    </td>
                    <td className={TD}>
                      <span className={LABEL}>Purpose: </span>
                      {c.purpose}
                    </td>
                    <td className={`${TD} tabular text-right max-md:text-ink-muted`}>
                      {c.input_tokens}
                      <span className={UNIT}> in&nbsp;·</span>
                    </td>
                    <td className={`${TD} tabular text-right max-md:text-ink-muted`}>
                      {c.output_tokens}
                      <span className={UNIT}> out&nbsp;·</span>
                    </td>
                    <td className={`${TD} tabular text-right whitespace-nowrap max-md:text-ink-muted`}>
                      {c.latency_ms} ms<span className={UNIT}>&nbsp;·</span>
                    </td>
                    <td className={`${TD} whitespace-nowrap`}>
                      <span className={LABEL}>Status: </span>
                      {c.error_code ? `${c.status} · ${c.error_code}` : c.status}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </PageContainer>
  );
}
