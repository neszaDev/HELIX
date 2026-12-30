import type { Metadata } from "next";
import Link from "next/link";

import { type Run, RunTable } from "@/components/agent/RunTable";
import { PageContainer } from "@/components/shell/PageContainer";
import { serverApi } from "@/lib/api/server";
import { getSession } from "@/lib/session";
import { cn } from "@/lib/utils";

export const metadata: Metadata = { title: "Agent runs · HELIX AI" };

const FILTERS: [string, string | undefined][] = [
  ["All", undefined],
  ["Running", "RUNNING"],
  ["Needs approval", "AWAITING_APPROVAL"],
  ["Completed", "COMPLETED"],
  ["Failed", "FAILED"],
  ["Rejected", "REJECTED"],
];
const STATUSES = new Set(FILTERS.map(([, s]) => s).filter(Boolean));

type Query = { status?: string; mine?: string; cursor?: string };

function href(q: Query): string {
  const params = new URLSearchParams(Object.entries(q).filter((e): e is [string, string] => !!e[1]));
  const s = params.toString();
  return s ? `/agent-runs?${s}` : "/agent-runs";
}

export default async function AgentRunsPage({ searchParams }: { searchParams: Promise<Query> }) {
  const raw = await searchParams;
  const status = raw.status && STATUSES.has(raw.status) ? raw.status : undefined;
  const mine = raw.mine === "true" ? "true" : undefined;
  const [session, page] = await Promise.all([
    getSession(),
    serverApi<{ items: Run[]; next_cursor: string | null }>(href({ status, mine, cursor: raw.cursor }).replace("/agent-runs", "/agent/runs")),
  ]);
  const admin = session.user.role === "ADMIN";
  const tab = (active: boolean) =>
    cn("inline-flex h-11 items-center px-3 text-sm snap", active ? "bg-ink font-semibold text-surface" : "hover:bg-wash");

  return (
    <PageContainer className="gap-6">
      <header className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
        <h1 className="text-2xl font-bold">Agent runs</h1>
        <p className="text-sm text-ink-muted">Every request the agent handled, step by step.</p>
      </header>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <nav aria-label="Filter by status" className="flex flex-wrap">
          {FILTERS.map(([label, s]) => (
            <Link key={label} href={href({ status: s, mine })} aria-current={status === s ? "page" : undefined} className={tab(status === s)}>
              {label}
            </Link>
          ))}
        </nav>
        {admin ? (
          <nav aria-label="Whose runs" className="flex border border-rule">
            <Link href={href({ status })} aria-current={!mine ? "page" : undefined} className={tab(!mine)}>
              Everyone
            </Link>
            <Link href={href({ status, mine: "true" })} aria-current={mine ? "page" : undefined} className={tab(!!mine)}>
              Mine
            </Link>
          </nav>
        ) : null}
      </div>
      <RunTable runs={page.items} />
      {/* shortcut: forward-only paging (no "newer" link); add it when run counts make paging back common. */}
      {page.next_cursor ? (
        <Link href={href({ status, mine, cursor: page.next_cursor })} className="w-fit text-sm text-mandatory underline underline-offset-4">
          Older runs
        </Link>
      ) : null}
    </PageContainer>
  );
}
