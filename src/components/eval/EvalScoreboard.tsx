import { cn } from "@/lib/utils";

/** Display order: retrieval, then answer, then agent. Every metric is higher-is-better, 0..1. */
export const METRICS: [key: string, label: string, suite: string][] = [
  ["recall_at_k", "Recall@k", "Retrieval"],
  ["precision_at_k", "Precision@k", "Retrieval"],
  ["mrr", "MRR", "Retrieval"],
  ["context_recall", "Context recall", "Retrieval"],
  ["context_precision", "Context precision", "Retrieval"],
  ["negative_rejection", "Negative rejection", "Retrieval"],
  ["faithfulness", "Faithfulness", "Answer"],
  ["citation_correctness", "Citation correctness", "Answer"],
  ["tool_selection_accuracy", "Tool selection", "Agent"],
  ["tool_execution_success", "Tool execution", "Agent"],
  ["approval_gate_compliance", "Approval gate", "Agent"],
];

export type Scores = Record<string, unknown>;
const num = (v: unknown): v is number => typeof v === "number";
export const present = (summary: Scores) => METRICS.filter(([k]) => num(summary[k]));

/** The one figure a run list shows: answer quality, else retrieval, else agent (agent-only runs). */
export function keyMetric(summary: Scores): string {
  const hit = ["faithfulness", "recall_at_k", "tool_selection_accuracy"].find((k) => num(summary[k]));
  if (!hit) return "—";
  const label = METRICS.find(([k]) => k === hit)?.[1];
  return `${label} ${(summary[hit] as number).toFixed(2)}`;
}

export function signed(d: number): string {
  if (Math.abs(d) < 0.005) return "0.00";
  return `${d > 0 ? "+" : "−"}${Math.abs(d).toFixed(2)}`;
}

function Change({ d }: { d: number }) {
  const dir = Math.abs(d) < 0.005 ? "no change" : d > 0 ? "up" : "down";
  return (
    <span className={cn("inline-flex gap-1.5 whitespace-nowrap", dir === "down" && "font-semibold text-prohibition")}>
      <span>{signed(d)}</span>
      <span className="text-xs">{dir}</span>
    </span>
  );
}

/** One row per metric the run measured: current, baseline, signed change (words, not colour). */
export function EvalScoreboard({
  summary,
  baseline,
  delta,
}: {
  summary: Scores;
  baseline: Scores | null;
  delta: Scores | null;
}) {
  const rows = present(summary);
  const compare = baseline !== null && delta !== null;
  return (
    <div className="grid gap-2">
      {!compare && <p className="text-sm text-ink-muted">No baseline yet</p>}
      <table className="w-full max-w-2xl text-sm">
        <caption className="sr-only">Metrics against the baseline</caption>
        <thead className="border-b border-rule text-left text-xs text-ink-muted">
          <tr>
            <th scope="col" className="py-2 pr-4 font-normal">Metric</th>
            <th scope="col" className="py-2 pr-4 font-normal max-sm:hidden">Suite</th>
            <th scope="col" className="py-2 pr-4 text-right font-normal">This run</th>
            {compare && (
              <>
                <th scope="col" className="py-2 pr-4 text-right font-normal">Baseline</th>
                <th scope="col" className="py-2 text-right font-normal">Change</th>
              </>
            )}
          </tr>
        </thead>
        <tbody className="divide-y divide-rule tabular-nums">
          {rows.map(([key, label, suite]) => (
            <tr key={key}>
              <th scope="row" className="py-2 pr-4 text-left font-semibold">{label}</th>
              <td className="py-2 pr-4 text-ink-muted max-sm:hidden">{suite}</td>
              <td className="py-2 pr-4 text-right text-lg font-bold">{(summary[key] as number).toFixed(2)}</td>
              {compare && (
                <>
                  <td className="py-2 pr-4 text-right">{num(baseline[key]) ? baseline[key].toFixed(2) : "—"}</td>
                  <td className="py-2 text-right">{num(delta[key]) ? <Change d={delta[key]} /> : "—"}</td>
                </>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
