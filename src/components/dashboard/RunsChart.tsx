"use client";

import { useState } from "react";

import type { Range } from "./RangeTabs";

export type Bucket = { bucket: string; runs: number; completed: number; errors: number; tokens: number };

const W = 1000;
const H = 200;
const TOP = 12;
const BOTTOM = H - 20;

export function bucketLabel(iso: string, range: Range): string {
  const d = new Date(iso);
  return range === "24h"
    ? d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "UTC" })
    : d.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
}

/** Total activity area with completed and failed traces; the table keeps exact values inspectable. */
export function RunsChart({ series, range }: { series: Bucket[]; range: Range }) {
  const [active, setActive] = useState<number | null>(null);
  const max = Math.max(1, ...series.map((s) => s.runs));
  const xAt = (i: number) => (series.length < 2 ? W / 2 : (i / (series.length - 1)) * W);
  const yAt = (n: number) => BOTTOM - (n / max) * (BOTTOM - TOP);
  const points = (pick: (s: Bucket) => number) => series.map((s, i) => `${xAt(i)},${yAt(pick(s))}`).join(" ");
  const totalRuns = series.reduce((n, s) => n + s.runs, 0);
  const completedRuns = series.reduce((n, s) => n + s.completed, 0);
  const failedRuns = series.reduce((n, s) => n + s.errors, 0);
  const ticks = [0, Math.floor((series.length - 1) / 2), series.length - 1];
  const selected = active === null ? null : series[active];
  const unit = range === "24h" ? "hour" : "day";

  return (
    <figure className="grid gap-3">
      <figcaption className="flex flex-wrap items-center gap-x-5 gap-y-2 text-xs">
        <span className="text-sm font-semibold">Runs per {unit}</span>
        <span className="inline-flex items-center gap-2"><span aria-hidden className="size-3 border border-mandatory bg-mandatory/15" />Total runs</span>
        <span className="inline-flex items-center gap-2"><span aria-hidden className="h-0.5 w-4 bg-safe" />Successful</span>
        <span className="inline-flex items-center gap-2"><span aria-hidden className="h-0.5 w-4 bg-prohibition" />Failed</span>
        <span className="ml-auto text-ink-muted">{completedRuns.toLocaleString("en-GB")} completed · {failedRuns.toLocaleString("en-GB")} failed · {totalRuns.toLocaleString("en-GB")} total</span>
      </figcaption>
      <div className="grid grid-cols-[2rem_minmax(0,1fr)] gap-x-3">
        <div aria-hidden className="flex h-52 flex-col justify-between text-right text-xs text-ink-muted tabular-nums">
          <span>{max}</span><span>{Math.ceil(max / 2)}</span><span>0</span>
        </div>
        <div className="relative min-w-0">
          <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="h-52 w-full overflow-visible" aria-label={`${totalRuns} total runs, ${completedRuns} completed, ${failedRuns} failed in this period`}>
            {[0, 0.5, 1].map((step) => {
              const y = TOP + step * (BOTTOM - TOP);
              return <line key={step} x1="0" x2={W} y1={y} y2={y} className="stroke-rule" strokeWidth="1" />;
            })}
            <polygon points={`0,${BOTTOM} ${points((s) => s.runs)} ${W},${BOTTOM}`} className="fill-mandatory/15" />
            <polyline points={points((s) => s.runs)} fill="none" className="stroke-mandatory" strokeWidth="2.5" vectorEffect="non-scaling-stroke" />
            <polyline points={points((s) => s.completed)} fill="none" className="stroke-safe" strokeWidth="2.5" vectorEffect="non-scaling-stroke" />
            <polyline points={points((s) => s.errors)} fill="none" className="stroke-prohibition" strokeWidth="2.5" strokeDasharray="5 4" vectorEffect="non-scaling-stroke" />
            {series.map((s, i) => (
              <g
                key={s.bucket}
                tabIndex={0}
                role="img"
                aria-label={`${bucketLabel(s.bucket, range)}: ${s.runs} total, ${s.completed} successful, ${s.errors} failed`}
                onFocus={() => setActive(i)}
                onBlur={() => setActive(null)}
                onMouseEnter={() => setActive(i)}
                onMouseLeave={() => setActive(null)}
                className="cursor-crosshair outline-none"
              >
                <rect x={xAt(i) - W / series.length / 2} y="0" width={W / series.length} height={H} fill="transparent" />
                <circle cx={xAt(i)} cy={yAt(s.runs)} r={active === i ? 5 : 3} className="fill-surface stroke-mandatory" strokeWidth="2" vectorEffect="non-scaling-stroke" />
                {active === i && <circle cx={xAt(i)} cy={yAt(s.runs)} r="9" className="fill-none stroke-mandatory" strokeWidth="2" vectorEffect="non-scaling-stroke" />}
                {active === i && <line x1={xAt(i)} x2={xAt(i)} y1={TOP} y2={BOTTOM} className="stroke-edge" strokeDasharray="3 4" vectorEffect="non-scaling-stroke" />}
              </g>
            ))}
          </svg>
          {selected && (
            <div aria-live="polite" className="pointer-events-none absolute top-2 left-2 grid gap-1 border border-rule bg-surface px-3 py-2 text-xs">
              <strong>{bucketLabel(selected.bucket, range)} UTC</strong>
              <span>Total runs: {selected.runs}</span>
              <span>Successful: {selected.completed}</span>
              <span>Failed: {selected.errors}</span>
              <span>Tokens: {selected.tokens.toLocaleString("en-GB")}</span>
            </div>
          )}
        </div>
        <span />
        <div aria-hidden className="flex justify-between text-xs text-ink-muted tabular-nums">
          {ticks.map((t, k) => <span key={`${t}-${k}`}>{series[t] ? bucketLabel(series[t].bucket, range) : ""}</span>)}
        </div>
      </div>
      <details className="text-sm">
        <summary className="w-fit cursor-pointer py-2 text-mandatory underline underline-offset-4">View chart data</summary>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[32rem] text-sm">
            <caption className="sr-only">Runs per {unit} with completed, failed, and token counts</caption>
            <thead className="border-b border-rule text-left text-xs text-ink-muted"><tr>
              <th scope="col" className="py-2 font-normal">{unit === "hour" ? "Hour (UTC)" : "Day"}</th>
              <th scope="col" className="py-2 text-right font-normal">Total</th>
              <th scope="col" className="py-2 text-right font-normal">Successful</th>
              <th scope="col" className="py-2 text-right font-normal">Failed</th>
              <th scope="col" className="py-2 text-right font-normal">Tokens</th>
            </tr></thead>
            <tbody className="divide-y divide-rule tabular-nums">{series.map((s) => <tr key={s.bucket}>
              <td className="py-1.5">{bucketLabel(s.bucket, range)}</td><td className="py-1.5 text-right">{s.runs}</td>
              <td className="py-1.5 text-right">{s.completed}</td><td className="py-1.5 text-right">{s.errors}</td>
              <td className="py-1.5 text-right">{s.tokens.toLocaleString("en-GB")}</td>
            </tr>)}</tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}
