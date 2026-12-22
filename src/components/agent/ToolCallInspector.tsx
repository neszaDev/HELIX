import type { Args } from "@/lib/events";

function Json({ label, value }: { label: string; value: unknown }) {
  return (
    <details className="group">
      <summary className="cursor-pointer py-1 text-xs text-ink-muted hover:text-ink">{label}</summary>
      <pre className="overflow-x-auto bg-wash p-2 font-mono text-xs leading-5 whitespace-pre-wrap break-words">
        {JSON.stringify(value, null, 2)}
      </pre>
    </details>
  );
}

/** Arguments and result as mono JSON, collapsed until asked for. */
export function ToolCallInspector({ args, result }: { args: Args; result: Args | null }) {
  return (
    <div className="grid gap-1">
      <Json label="Arguments" value={args} />
      {result ? <Json label="Result" value={result} /> : null}
    </div>
  );
}
