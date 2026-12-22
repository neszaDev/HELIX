import { Sign } from "@/components/signs/Sign";

type Provider = {
  name: string;
  configured: boolean;
  healthy: boolean;
  circuit: "open" | "closed" | string;
  quota_state: string;
  open_until: string | null;
};

export type AiConfig = {
  active_provider: string;
  providers: Provider[];
  embedding_model: string;
  embedding_dim: number;
  retrieval: { top_k: number; threshold: number; chunk_size: number; overlap: number };
  limits: {
    max_iterations: number;
    max_tokens_per_run: number;
    runs_per_day: number;
    demo_runs_per_day: number;
    global_llm_calls_per_day: number;
  };
};

const time = (iso: string) =>
  new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "UTC" });

function Facts({ title, rows }: { title: string; rows: [string, string | number][] }) {
  return (
    <div className="grid gap-2">
      <h3 className="text-sm font-semibold">{title}</h3>
      <dl className="grid grid-cols-[12rem_1fr] gap-y-1.5 text-sm">
        {rows.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-ink-muted">{k}</dt>
            <dd className="font-mono tabular-nums">{v}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

/** Read-only: which free models are wired, whether their circuit is open, and the limits. */
export function AiSettings({ config }: { config: AiConfig }) {
  const { retrieval: r, limits: l } = config;
  return (
    <div className="grid gap-6">
      <div className="overflow-x-auto">
        <table className="w-full min-w-[32rem] text-sm">
          <caption className="sr-only">Model providers, in fallback order</caption>
          <thead className="border-b border-rule text-left text-xs text-ink-muted">
            <tr>
              <th scope="col" className="py-2 pr-4 font-normal">Model</th>
              <th scope="col" className="py-2 pr-4 font-normal">Circuit</th>
              <th scope="col" className="py-2 font-normal">Quota</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-rule">
            {config.providers.map((p) => (
              <tr key={p.name}>
                <td className="py-2 pr-4 font-mono">{p.name}</td>
                <td className="py-2 pr-4">
                  {p.circuit === "open" ? <Sign kind="failed" label="Open" /> : <Sign kind="ready" label="Closed" />}
                </td>
                <td className="py-2 text-ink-muted">
                  {p.open_until ? `Rate limited until ${time(p.open_until)} UTC` : "OK"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Facts
        title="Retrieval"
        rows={[
          ["Embedding model", config.embedding_model],
          ["Dimensions", config.embedding_dim],
          ["Top k", r.top_k],
          ["Similarity threshold", r.threshold],
          ["Chunk size (tokens)", r.chunk_size],
          ["Overlap (tokens)", r.overlap],
        ]}
      />
      <Facts
        title="Limits"
        rows={[
          ["Iterations per run", l.max_iterations],
          ["Tokens per run", l.max_tokens_per_run],
          ["Runs per user per day", l.runs_per_day],
          ["Runs per demo visitor per day", l.demo_runs_per_day],
          ["Model calls per day (all)", l.global_llm_calls_per_day],
        ]}
      />
    </div>
  );
}
