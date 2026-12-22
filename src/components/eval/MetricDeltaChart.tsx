import { present, type Scores } from "./EvalScoreboard";

const pct = (v: number) => `${Math.max(0, Math.min(1, v)) * 100}%`;

/**
 * Dumbbell per metric on one shared 0–1 axis: hollow mark = baseline, solid = this run.
 * Decorative twin of EvalScoreboard, which is its table view (same rows, same numbers).
 */
export function MetricDeltaChart({ summary, baseline }: { summary: Scores; baseline: Scores | null }) {
  const rows = present(summary);
  return (
    <figure aria-hidden className="grid max-w-2xl gap-2">
      <figcaption className="flex flex-wrap gap-x-4 text-xs text-ink-muted">
        <span className="inline-flex items-center gap-1.5">
          <span className="size-2.5 rounded-full bg-ink" /> This run
        </span>
        {baseline && (
          <span className="inline-flex items-center gap-1.5">
            <span className="size-2.5 rounded-full border-2 border-ink-muted" /> Baseline
          </span>
        )}
      </figcaption>
      {rows.map(([key, label]) => {
        const now = summary[key] as number;
        const base = baseline && typeof baseline[key] === "number" ? (baseline[key] as number) : null;
        const worse = base !== null && now < base - 0.005;
        return (
          <div key={key} className="grid grid-cols-[10rem_1fr] items-center gap-3 text-xs">
            <span className="truncate">{label}</span>
            <div className="relative h-4 border-l border-rule">
              <div className="absolute inset-x-0 top-1/2 h-px bg-rule" />
              {base !== null && (
                <div
                  className={worse ? "absolute top-1/2 h-0.5 -translate-y-1/2 bg-prohibition" : "absolute top-1/2 h-0.5 -translate-y-1/2 bg-ink"}
                  style={{ left: pct(Math.min(now, base)), width: `calc(${pct(Math.max(now, base))} - ${pct(Math.min(now, base))})` }}
                />
              )}
              {base !== null && (
                <span
                  className="absolute top-1/2 size-2.5 -translate-1/2 rounded-full border-2 border-ink-muted bg-ground"
                  style={{ left: pct(base) }}
                />
              )}
              <span
                className="absolute top-1/2 size-2.5 -translate-1/2 rounded-full bg-ink ring-2 ring-ground"
                style={{ left: pct(now) }}
              />
            </div>
          </div>
        );
      })}
      <div className="grid grid-cols-[10rem_1fr] gap-3 text-2xs text-ink-muted tabular-nums">
        <span />
        <div className="flex justify-between">
          <span>0</span>
          <span>0.5</span>
          <span>1</span>
        </div>
      </div>
    </figure>
  );
}
