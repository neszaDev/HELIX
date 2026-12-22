import { RunSign } from "./RunSign";
import type { WorkItem as Item } from "./run-state";
import { ToolCallInspector } from "./ToolCallInspector";

export function WorkItem({ item, runCode }: { item: Item; runCode: string | null }) {
  return (
    <li className="grid gap-1 border-t border-rule py-3 first:border-t-0">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <span className="flex items-baseline gap-3">
          <span className="font-mono text-xs text-ink-muted">
            {runCode ?? "RUN"} #{item.step}
          </span>
          <span className="font-mono text-sm font-semibold">{item.tool}</span>
        </span>
        <RunSign status={item.status} tool={item.tool} className="text-sm" />
      </div>
      {item.preview || item.error ? (
        <p className="text-sm">{item.error ?? item.preview}</p>
      ) : null}
      {item.latencyMs !== null ? <p className="tabular text-xs text-ink-muted">{item.latencyMs} ms</p> : null}
      <ToolCallInspector args={item.args} result={item.result} />
    </li>
  );
}
