import Link from "next/link";

import { cn } from "@/lib/utils";

export const RANGES = ["24h", "7d", "30d"] as const;
export type Range = (typeof RANGES)[number];

export function RangeTabs({ range }: { range: Range }) {
  return (
    <nav aria-label="Time range" className="flex border border-rule">
      {RANGES.map((r) => (
        <Link
          key={r}
          href={`/dashboard?range=${r}`}
          aria-current={r === range ? "page" : undefined}
          className={cn(
            "inline-flex h-11 items-center px-4 text-sm tabular-nums",
            r === range ? "bg-ink font-semibold text-surface" : "hover:bg-wash",
          )}
        >
          {r}
        </Link>
      ))}
    </nav>
  );
}
