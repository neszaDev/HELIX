import Link from "next/link";

import { formatDate } from "@/components/documents/format";
import type { components } from "@/lib/api/schema";

import { RunSign } from "./RunSign";

export type Run = components["schemas"]["RunItem"];

const TH = "h-10 px-3 text-left text-xs font-semibold text-ink-muted whitespace-nowrap";
const TD = "px-3 py-2 align-top max-md:p-0";
const UNIT = "md:hidden";
// Stacked rows below md lose the header row; these name the cells that do not name themselves.
const LABEL = "sr-only md:hidden";

/** Run history: code, status sign, request, tools, tokens, latency, start. Stacks below md. */
export function RunTable({ runs }: { runs: Run[] }) {
  if (runs.length === 0) {
    return (
      <p className="border-y border-rule py-6">
        No runs yet.{" "}
        <Link href="/chat" className="text-mandatory underline underline-offset-4">
          Ask something in Chat
        </Link>
        .
      </p>
    );
  }
  return (
    <div className="border-y border-rule">
      <table className="w-full text-sm max-md:block">
        <thead className="border-b border-rule max-md:hidden">
          <tr>
            <th scope="col" className={TH}>Code</th>
            <th scope="col" className={TH}>Status</th>
            <th scope="col" className={TH}>Request</th>
            <th scope="col" className={`${TH} text-right`}>Tools</th>
            <th scope="col" className={`${TH} text-right`}>Tokens</th>
            <th scope="col" className={`${TH} text-right`}>Latency</th>
            <th scope="col" className={`${TH} max-lg:hidden`}>Started</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-rule max-md:block">
          {runs.map((r) => (
            <tr
              key={r.id}
              className="snap hover:bg-wash max-md:flex max-md:flex-wrap max-md:items-baseline max-md:gap-x-3 max-md:gap-y-1 max-md:px-1 max-md:py-3"
            >
              <td className={`${TD} font-mono text-xs leading-6 whitespace-nowrap`}>
                <Link href={`/agent-runs/${r.id}`} className="font-semibold text-mandatory underline-offset-4 hover:underline">
                  {r.code}
                </Link>
              </td>
              <td className={`${TD} whitespace-nowrap`}>
                <RunSign status={r.status} />
              </td>
              <td className={`${TD} max-md:basis-full md:w-full md:max-w-0 md:truncate`} title={r.input}>
                <span className={LABEL}>Request: </span>
                {r.input}
              </td>
              <td className={`${TD} tabular text-right max-md:text-ink-muted`}>
                {r.tool_count}
                <span className={UNIT}> {r.tool_count === 1 ? "tool" : "tools"}&nbsp;·</span>
              </td>
              <td className={`${TD} tabular text-right max-md:text-ink-muted`}>
                {r.input_tokens + r.output_tokens}
                <span className={UNIT}> tokens&nbsp;·</span>
              </td>
              <td className={`${TD} tabular text-right whitespace-nowrap max-md:text-ink-muted`}>
                <span className={LABEL}>Latency: </span>
                {r.latency_ms === null ? "—" : `${r.latency_ms} ms`}
              </td>
              <td className={`${TD} whitespace-nowrap text-ink-muted max-lg:hidden`}>{formatDate(r.started_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
