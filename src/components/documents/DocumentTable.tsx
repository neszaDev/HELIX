import Link from "next/link";

import { Sign, type SignKind } from "@/components/signs/Sign";
import type { components } from "@/lib/api/schema";

import { DocumentActions } from "./DocumentActions";
import { formatBytes, formatDate } from "./format";

export type Doc = components["schemas"]["DocumentOut"];

export const STATUS: Record<string, { kind: SignKind; label: string }> = {
  READY: { kind: "ready", label: "Ready" },
  PROCESSING: { kind: "processing", label: "Processing" },
  PENDING: { kind: "processing", label: "Queued" },
  FAILED: { kind: "failed", label: "Failed" },
};

const TH = "h-10 px-3 text-left text-xs font-semibold text-ink-muted whitespace-nowrap";
const TD = "px-3 py-2 align-top";

export function DocumentTable({ docs, canManage }: { docs: Doc[]; canManage: boolean }) {
  return (
    <div className="overflow-x-auto border-y border-rule">
      <table className="w-full text-sm">
        <thead className="border-b border-rule">
          <tr>
            <th scope="col" className={TH}>Code</th>
            <th scope="col" className={TH}>File</th>
            <th scope="col" className={TH}>Status</th>
            <th scope="col" className={`${TH} text-right max-md:hidden`}>Pages</th>
            <th scope="col" className={`${TH} text-right max-sm:hidden`}>Chunks</th>
            <th scope="col" className={`${TH} text-right max-md:hidden`}>Size</th>
            <th scope="col" className={`${TH} max-lg:hidden`}>Added</th>
            {canManage && (
              <th scope="col" className={TH}>
                <span className="sr-only">Actions</span>
              </th>
            )}
          </tr>
        </thead>
        <tbody className="divide-y divide-rule">
          {docs.map((d) => {
            const status = STATUS[d.status] ?? STATUS.PENDING;
            return (
              <tr key={d.id} className="snap hover:bg-wash">
                <td className={`${TD} font-mono text-xs leading-6 whitespace-nowrap`}>
                  <Link href={`/knowledge/${d.id}`} className="font-semibold text-mandatory underline-offset-4 hover:underline">
                    {d.code}
                  </Link>
                </td>
                <td className={`${TD} w-full max-w-0 truncate`} title={d.filename}>
                  {d.filename}
                </td>
                <td className={TD}>
                  <Sign kind={status.kind} label={status.label} className="whitespace-nowrap" />
                  {d.status === "FAILED" && d.error_message && (
                    <p className="mt-0.5 max-w-[40ch] text-xs text-prohibition">{d.error_message}</p>
                  )}
                </td>
                <td className={`${TD} tabular text-right max-md:hidden`}>{d.page_count ?? "–"}</td>
                <td className={`${TD} tabular text-right max-sm:hidden`}>{d.chunk_count}</td>
                <td className={`${TD} tabular text-right whitespace-nowrap max-md:hidden`}>{formatBytes(d.size_bytes)}</td>
                <td className={`${TD} whitespace-nowrap text-ink-muted max-lg:hidden`}>{formatDate(d.created_at)}</td>
                {canManage && (
                  <td className="px-1 py-0.5 align-top">
                    <DocumentActions id={d.id} filename={d.filename} status={d.status} chunks={d.chunk_count} />
                  </td>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
