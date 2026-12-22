import { cn } from "@/lib/utils";

import { BudgetStrip } from "./BudgetStrip";
import { RunSign } from "./RunSign";
import type { RunState, WorkItem as Item } from "./run-state";
import { WorkItem } from "./WorkItem";

const H3 = "text-sm font-semibold";

const OUTCOME: Record<string, string> = {
  SUCCEEDED: "succeeded",
  APPROVED: "succeeded",
  FAILED: "failed",
  TIMED_OUT: "timed out",
  REJECTED: "was rejected",
  AWAITING_APPROVAL: "is waiting for approval",
};

function announcement(items: Item[]): string {
  const settled = items.filter((i) => OUTCOME[i.status]).at(-1);
  return settled ? `Step ${settled.step}: ${settled.tool} ${OUTCOME[settled.status]}` : "";
}

/** Marks replayed content everywhere it shows: this is a stored run, not a live one. */
export function RecordedPlate() {
  return (
    <span className="border border-ink px-1.5 py-0.5 font-mono text-2xs font-bold tracking-wide whitespace-nowrap uppercase">
      Recorded run
    </span>
  );
}

/** The live trace as a permit form: header, budget, numbered work items, then the gate slot. */
export function Permit({
  run,
  variant,
  children,
}: {
  run: RunState;
  variant: "panel" | "page";
  children?: React.ReactNode;
}) {
  return (
    <div className={cn("grid content-start gap-4", variant === "panel" && "p-4")}>
      {variant === "panel" ? (
        <header className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
          <h2 className="flex items-baseline gap-3 text-lg font-semibold">
            Permit {run.code ? <span className="font-mono text-sm font-normal whitespace-nowrap">{run.code}</span> : null}
          </h2>
          {run.recordedAt ? <RecordedPlate /> : null}
          {run.status !== "IDLE" ? <RunSign status={run.status} className="text-sm" /> : null}
        </header>
      ) : null}
      {variant === "panel" ? (
        <section className="grid gap-2">
          <h3 className={H3}>1 Budget</h3>
          <BudgetStrip usage={run.usage} />
        </section>
      ) : null}
      <section className="grid gap-1">
        {variant === "panel" ? <h3 className={H3}>2 Work items</h3> : null}
        {run.items.length === 0 ? (
          <p className="text-sm text-ink-muted">
            {run.status === "IDLE" ? "No run yet. Ask something and each step appears here." : "No tools used."}
          </p>
        ) : (
          <ol aria-label="Work items">
            {run.items.map((item) => (
              <WorkItem key={item.toolCallId} item={item} runCode={run.code} />
            ))}
          </ol>
        )}
      </section>
      <p role="status" className="sr-only">
        {announcement(run.items)}
      </p>
      {children && variant === "panel" ? (
        <section className="grid gap-2">
          <h3 className={H3}>3 Sign-off</h3>
          {children}
        </section>
      ) : (
        children
      )}
    </div>
  );
}
