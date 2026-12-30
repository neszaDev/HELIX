import Link from "next/link";
import { File, FileText } from "lucide-react";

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
const TD = "px-3 py-2 align-top max-md:p-0";
// Below md each row stacks: code + full filename, then sign and counts (DESIGN_BRIEF §5).
const UNIT = "md:hidden";

export function DocumentTable({ docs, canManage }: { docs: Doc[]; canManage: boolean }) {
  return (
    <div className="border-y border-rule">
      <table className="w-full text-sm max-md:block">
        <thead className="border-b border-rule max-md:hidden">
          <tr>
            <th scope="col" className={TH}>Code</th>
            <th scope="col" className={TH}>File</th>
            <th scope="col" className={TH}>Status</th>
            <th scope="col" className={`${TH} text-right`}>Pages</th>
            <th scope="col" className={`${TH} text-right`}>Chunks</th>
            <th scope="col" className={`${TH} text-right`}>Size</th>
            <th scope="col" className={`${TH} max-lg:hidden`}>Added</th>
            {canManage && (
              <th scope="col" className={TH}>
                <span className="sr-only">Actions</span>
              </th>
            )}
          </tr>
        </thead>
        <tbody className="divide-y divide-rule max-md:block">
          {docs.map((d) => {
            const status = STATUS[d.status] ?? STATUS.PENDING;
            return (
              <tr
                key={d.id}
                className="snap hover:bg-wash max-md:flex max-md:flex-wrap max-md:items-baseline max-md:gap-x-3 max-md:gap-y-1 max-md:px-1 max-md:py-3"
              >
                <td className={`${TD} font-mono text-xs leading-6 whitespace-nowrap`}>
                  <Link href={`/knowledge/${d.id}`} className="font-semibold text-mandatory underline-offset-4 hover:underline">
                    {d.code}
                  </Link>
                </td>
                <td className={`${TD} max-md:min-w-0 max-md:flex-1 max-md:break-words md:w-full md:max-w-0 md:truncate`} title={d.filename}>
                  <span className="inline-flex min-w-0 items-center gap-2">
                    {d.filename.toLowerCase().endsWith(".pdf") ? <FileText className="size-4 shrink-0 text-ink-muted" aria-hidden /> : <File className="size-4 shrink-0 text-ink-muted" aria-hidden />}
                    <span className="truncate">{d.filename}</span>
                  </span>
                </td>
                <td className={`${TD} max-md:basis-full`}>
                  <Sign kind={status.kind} label={status.label} className="whitespace-nowrap" />
                  {d.status === "FAILED" && d.error_message && (
                    <p className="mt-0.5 max-w-[40ch] text-xs text-prohibition">{d.error_message}</p>
                  )}
                </td>
                <td className={`${TD} tabular text-right max-md:text-ink-muted ${d.page_count == null ? "max-md:hidden" : ""}`}>
                  {d.page_count ?? "–"}
                  <span className={UNIT}> {d.page_count === 1 ? "page" : "pages"}&nbsp;·</span>
                </td>
                <td className={`${TD} tabular text-right max-md:text-ink-muted`}>
                  {d.chunk_count}
                  <span className={UNIT}> {d.chunk_count === 1 ? "chunk" : "chunks"}&nbsp;·</span>
                </td>
                <td className={`${TD} tabular text-right whitespace-nowrap max-md:text-ink-muted`}>{formatBytes(d.size_bytes)}</td>
                <td className={`${TD} whitespace-nowrap text-ink-muted max-lg:hidden`}>{formatDate(d.created_at)}</td>
                {canManage && (
                  <td className="px-1 py-0.5 align-top max-md:basis-full max-md:p-0">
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
