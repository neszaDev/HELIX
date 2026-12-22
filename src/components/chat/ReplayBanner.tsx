import { Sign } from "@/components/signs/Sign";

export type ShowcaseRun = { id: string; code: string; input: string; recorded_at: string; tools: string[] };

/** Shown once the live quota is spent: recorded real runs to replay instead (no model call). */
export function ReplayBanner({
  runs,
  onReplay,
  disabled,
}: {
  runs: ShowcaseRun[];
  onReplay: (run: ShowcaseRun) => void;
  disabled?: boolean;
}) {
  return (
    <section aria-label="Recorded runs" className="grid max-w-[72ch] gap-3 border-y border-rule py-3">
      <p className="text-sm">
        <Sign
          kind="failed"
          label="The free model quota is used up for today. Replay a recorded run to see how the agent works."
        />
      </p>
      <ul className="grid gap-2">
        {runs.map((r) => (
          <li key={r.id}>
            <button
              type="button"
              disabled={disabled}
              onClick={() => onReplay(r)}
              className="flex min-h-11 w-full items-center gap-3 border border-rule bg-surface px-4 py-2 text-left text-sm snap hover:border-ink disabled:cursor-not-allowed disabled:opacity-60"
            >
              <span className="shrink-0 font-mono font-semibold whitespace-nowrap">{r.code}</span>
              <span className="min-w-0">{r.input}</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
