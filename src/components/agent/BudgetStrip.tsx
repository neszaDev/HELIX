import type { UsageEvt } from "@/lib/events";
import { cn } from "@/lib/utils";

function Bar({ id, label, used, max }: { id: string; label: string; used: number; max: number }) {
  const share = Math.min(used / max, 1);
  return (
    <div className="grid gap-1" data-testid={`budget-${id}`}>
      <p className="tabular">
        <span className="block text-xs text-ink-muted">{label}</span>{" "}
        <span className="text-2xl font-semibold">{used}</span>
        <span className="text-sm text-ink-muted">/{max}</span>
      </p>
      <span className="block h-2 w-full bg-rule" aria-hidden>
        <span
          data-testid={`fill-${id}`}
          className={cn("block h-full", share >= 1 ? "bg-prohibition" : "bg-ink")}
          style={{ width: `${share * 100}%` }}
        />
      </span>
    </div>
  );
}

/** Fixed-length iteration and token budget: it fills, never overflows. */
export function BudgetStrip({ usage }: { usage: UsageEvt | null }) {
  const budget = usage?.budget;
  if (usage && !budget) {
    // A stored run keeps its usage but not the limits it ran under.
    return (
      <div className="grid gap-1">
        <span className="tabular font-mono text-xs">
          Iterations {usage.iterations} · Tokens {usage.input_tokens + usage.output_tokens}
        </span>
        <span className="text-xs text-ink-muted">Limits are shown on live runs</span>
      </div>
    );
  }
  if (!usage || !budget) {
    return (
      <div className="grid gap-1">
        <span className="text-xs text-ink-muted">Budget reported when the run ends</span>
        <span className="block h-2 w-full border border-dashed border-rule" aria-hidden />
      </div>
    );
  }
  return (
    <div className="grid grid-cols-2 gap-4">
      <Bar id="steps" label="Iterations" used={usage.iterations} max={budget.max_iterations} />
      <Bar id="tokens" label="Tokens" used={usage.input_tokens + usage.output_tokens} max={budget.max_tokens} />
    </div>
  );
}
