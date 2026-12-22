"use client";

import { ChevronRight } from "lucide-react";
import { useState } from "react";

import { Sign } from "@/components/signs/Sign";
import { Button } from "@/components/ui/button";

import { METRICS } from "./EvalScoreboard";

type Ref = { doc: string; page: number | null; score?: number };
export type CaseResult = {
  case_id: string;
  category: string;
  metrics: Record<string, number>;
  passed: boolean;
  details: Record<string, unknown>;
  latency_ms: number | null;
};

const refs = (v: unknown) =>
  Array.isArray(v) && v.length
    ? (v as Ref[]).map((r) => `${r.doc}${r.page ? ` p.${r.page}` : ""}${r.score !== undefined ? ` (${r.score.toFixed(2)})` : ""}`).join(", ")
    : "none";
const list = (v: unknown) => (Array.isArray(v) && v.length ? v.join(", ") : "none");

function keyMetric(m: Record<string, number>, threshold: number | null): string {
  // Retrieval and negative cases pass or fail on the top similarity score against the threshold.
  if (typeof m.best_score === "number" && threshold !== null) {
    return `Top score ${m.best_score.toFixed(2)} / ${threshold.toFixed(2)}`;
  }
  const hit = METRICS.find(([k]) => typeof m[k] === "number");
  return hit ? `${hit[1]} ${m[hit[0]].toFixed(2)}` : "—";
}

function Facts({ d }: { d: Record<string, unknown> }) {
  const rows: [string, string][] = [];
  if (typeof d.question === "string") rows.push(["Question", d.question]);
  if ("expected" in d) rows.push(["Expected sources", refs(d.expected)]);
  if ("retrieved" in d) rows.push(["Retrieved", refs(d.retrieved)]);
  if ("cited" in d) rows.push(["Cited", refs(d.cited)]);
  if ("expected_tool" in d) rows.push(["Expected tool", d.expected_tool === null ? "none" : String(d.expected_tool)]);
  if ("tools" in d) rows.push(["Tools chosen", list(d.tools)]);
  if (typeof d.answer === "string") rows.push(["Answer", d.answer || "(no answer)"]);
  if (typeof d.judge_rationale === "string") rows.push(["Judge", d.judge_rationale]);
  if (typeof d.judge_error === "string") rows.push(["Judge", `Not scored: ${d.judge_error.replace("_", " ")}`]);
  return (
    <dl className="grid gap-x-4 gap-y-1.5 py-3 pl-7 text-sm sm:grid-cols-[9rem_1fr]">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-ink-muted">{k}</dt>
          <dd className="break-words whitespace-pre-wrap">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Every case of a run; each expands to what was expected against what happened. */
export function CaseTable({ results, threshold }: { results: CaseResult[]; threshold: number | null }) {
  const [failedOnly, setFailedOnly] = useState(false);
  const shown = failedOnly ? results.filter((r) => !r.passed) : results;
  const failed = results.filter((r) => !r.passed).length;
  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center gap-3">
        <p className="text-sm text-ink-muted tabular-nums">
          {results.length} cases, {failed} failed
        </p>
        <Button variant="outline" size="sm" aria-pressed={failedOnly} onClick={() => setFailedOnly((f) => !f)}>
          Failed only
        </Button>
      </div>
      {shown.length === 0 ? (
        <p className="text-sm text-ink-muted">No failed cases.</p>
      ) : (
        <ul aria-label="Cases" className="divide-y divide-rule border-y border-rule">
          {shown.map((r) => (
            <li key={r.case_id}>
              <details className="group">
                <summary className="grid min-h-11 list-none [&::-webkit-details-marker]:hidden cursor-pointer grid-cols-[1.25rem_7rem_6rem_1fr_auto] items-center gap-3 px-1 text-sm hover:bg-wash max-sm:grid-cols-[1.25rem_1fr_auto]">
                  <ChevronRight aria-hidden className="size-4 text-ink-muted group-open:rotate-90" />
                  <span className="font-mono font-semibold">{r.case_id}</span>
                  <span className="text-ink-muted max-sm:hidden">{r.category}</span>
                  <span className="tabular-nums max-sm:hidden">{keyMetric(r.metrics, threshold)}</span>
                  {r.passed ? <Sign kind="ready" label="Passed" /> : <Sign kind="failed" />}
                </summary>
                <Facts d={r.details} />
              </details>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
