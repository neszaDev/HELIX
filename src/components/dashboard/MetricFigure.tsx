import { cn } from "@/lib/utils";

export type Delta = { value: string; worse: boolean };

/** A count that matters: 36 px bold tabular figure, small muted label above, no tile. */
export function MetricFigure({
  label,
  value,
  unit,
  delta,
  className,
}: {
  label: string;
  value: string | number | null;
  unit?: string;
  delta?: Delta;
  className?: string;
}) {
  return (
    <div className={cn("grid content-start gap-1", className)}>
      <p className="text-xs text-ink-muted">{label}</p>
      <p className="text-4xl leading-10 font-bold tabular-nums">
        {value === null ? "—" : `${value}${unit ? ` ${unit}` : ""}`}
      </p>
      {delta && (
        <p className={cn("text-xs font-semibold tabular-nums", delta.worse ? "text-prohibition" : "text-ink")}>
          {`${delta.value} ${delta.worse ? "worse" : "better"}`}
        </p>
      )}
    </div>
  );
}
