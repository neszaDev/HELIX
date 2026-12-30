import type { Metadata } from "next";

import { type Approval, Dashboard, type Overview, type Quota } from "@/components/dashboard/Dashboard";
import { type Range, RANGES, RangeTabs } from "@/components/dashboard/RangeTabs";
import { PageContainer } from "@/components/shell/PageContainer";
import { serverApi } from "@/lib/api/server";
import { getSession } from "@/lib/session";

export const metadata: Metadata = { title: "Dashboard · HELIX AI" };

export default async function DashboardPage({ searchParams }: { searchParams: Promise<{ range?: string }> }) {
  const raw = (await searchParams).range;
  const range: Range = RANGES.find((r) => r === raw) ?? "7d";
  const [session, data, approvals, quota] = await Promise.all([
    getSession(),
    serverApi<Overview>(`/metrics/overview?range=${range}`),
    serverApi<{ items: Approval[] }>("/approvals?status=pending").then((p) => p.items),
    serverApi<Quota>("/quota").catch(() => null),
  ]);
  return (
    <PageContainer className="gap-8">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
          <h1 className="text-2xl font-bold">Dashboard</h1>
          <p className="text-sm text-ink-muted">
            {session.user.role === "ADMIN" ? "Agent use across the organisation." : "Your agent runs."}
          </p>
        </div>
        <RangeTabs range={range} />
      </header>
      <Dashboard data={data} approvals={approvals} quota={quota} admin={session.user.role === "ADMIN"} />
    </PageContainer>
  );
}
