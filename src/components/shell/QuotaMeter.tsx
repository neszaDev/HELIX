import { Sign } from "@/components/signs/Sign";

/** Today's agent runs against the daily cap; hidden below md (the dashboard shows it too). */
export function QuotaMeter({ used, limit, live }: { used: number; limit: number; live: boolean }) {
  const pct = limit > 0 ? Math.min(100, Math.round((used / limit) * 100)) : 100;
  const out = !live || used >= limit;
  return (
    <div className="flex items-center gap-2 text-xs max-md:hidden">
      {out ? (
        <Sign kind="failed" label="Live quota used up" className="font-semibold" />
      ) : (
        <span className="tabular-nums text-ink-muted">
          Runs today {used}/{limit}
        </span>
      )}
      {out && (
        <span className="sr-only">
          Runs today {used}/{limit}
        </span>
      )}
      <span aria-hidden className="h-1.5 w-16 bg-wash">
        <span
          data-testid="quota-fill"
          className={out ? "block h-full bg-prohibition" : "block h-full bg-ink"}
          style={{ width: out ? "100%" : `${pct}%` }}
        />
      </span>
    </div>
  );
}
