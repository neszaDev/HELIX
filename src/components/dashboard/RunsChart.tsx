"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

import type { Range } from "./RangeTabs";

export type Bucket = { bucket: string; runs: number; errors: number; tokens: number };

const H = 120; // plot height in viewBox units
const SLOT = 10;
const BAR = 6;
const GAP = 0.6; // surface gap between the error segment and the rest of the bar

export function bucketLabel(iso: string, range: Range): string {
  const d = new Date(iso);
  return range === "24h"
    ? d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "UTC" })
    : d.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
}

/** Runs per bucket as ink bars, the failed share in prohibition red at the base; a table twin. */
export function RunsChart({ series, range }: { series: Bucket[]; range: Range }) {
  const [table, setTable] = useState(false);
  const max = Math.max(1, ...series.map((s) => s.runs));
  const unit = range === "24h" ? "hour" : "day";
  const ticks = [0, Math.floor((series.length - 1) / 2), series.length - 1];
  return (
    <figure className="grid gap-3">
      <figcaption className="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs">
        <span className="text-sm font-semibold">Runs per {unit}</span>
        <span className="inline-flex items-center gap-1.5">
          <span aria-hidden className="size-2.5 bg-ink" /> Runs
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span aria-hidden className="size-2.5 bg-prohibition" /> Failed
        </span>
        <Button variant="ghost" size="sm" className="ml-auto" onClick={() => setTable((t) => !t)}>
          {table ? "Hide table" : "Show table"}
        </Button>
      </figcaption>
      <div aria-hidden className={cn("grid grid-cols-[auto_1fr] gap-x-2", table && "hidden")}>
        <div className="flex h-40 flex-col justify-between text-right text-2xs text-ink-muted tabular-nums">
          <span>{max}</span>
          <span>0</span>
        </div>
        <svg
          viewBox={`0 0 ${series.length * SLOT} ${H}`}
          preserveAspectRatio="none"
          className="h-40 w-full border-b border-ink"
        >
          {series.map((s, i) => {
            const x = i * SLOT + (SLOT - BAR) / 2;
            const total = (s.runs / max) * H;
            const failed = (s.errors / max) * H;
            const ok = Math.max(0, total - failed - (failed && total > failed ? GAP : 0));
            return (
              <g key={s.bucket}>
                <rect x={x} y={H - failed} width={BAR} height={failed} className="fill-prohibition" />
                <rect x={x} y={H - total} width={BAR} height={ok} className="fill-ink" />
                {/* hit target: the whole slot, taller than the mark */}
                <rect x={i * SLOT} y={0} width={SLOT} height={H} className="fill-transparent hover:fill-wash/60">
                  <title>{`${bucketLabel(s.bucket, range)}: ${s.runs} runs, ${s.errors} failed`}</title>
                </rect>
              </g>
            );
          })}
        </svg>
        <span />
        <div className="flex justify-between text-2xs text-ink-muted tabular-nums">
          {ticks.map((t, k) => (
            <span key={k}>{series[t] ? bucketLabel(series[t].bucket, range) : ""}</span>
          ))}
        </div>
      </div>
      <table className={cn("w-full text-sm", !table && "sr-only")}>
        <caption className="sr-only">Runs per {unit}</caption>
        <thead className="border-b border-rule text-left text-xs text-ink-muted">
          <tr>
            <th scope="col" className="py-1.5 font-normal">{unit === "hour" ? "Hour (UTC)" : "Day"}</th>
            <th scope="col" className="py-1.5 text-right font-normal">Runs</th>
            <th scope="col" className="py-1.5 text-right font-normal">Failed</th>
            <th scope="col" className="py-1.5 text-right font-normal">Tokens</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-rule tabular-nums">
          {series.map((s) => (
            <tr key={s.bucket}>
              <td className="py-1.5">{bucketLabel(s.bucket, range)}</td>
              <td className="py-1.5 text-right">{s.runs}</td>
              <td className="py-1.5 text-right">{s.errors}</td>
              <td className="py-1.5 text-right">{s.tokens.toLocaleString("en-GB")}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </figure>
  );
}
