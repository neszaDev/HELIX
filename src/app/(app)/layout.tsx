import { Suspense } from "react";

import { NavRail } from "@/components/shell/NavRail";
import { TopBar, TopBarSkeleton } from "@/components/shell/TopBar";
import { serverApi } from "@/lib/api/server";
import { getSession } from "@/lib/session";

type Quota = { runs_used: number; runs_limit: number; live: boolean };

async function SessionBar() {
  // The meter is a hint like the badge: if the quota can't be read, show none.
  const [{ user, organization }, quota] = await Promise.all([
    getSession(),
    serverApi<Quota>("/quota").catch(() => null),
  ]);
  return <TopBar org={organization} user={user} quota={quota} />;
}

async function Rail() {
  // The badge is a hint: if approvals can't be read, show none rather than fail the shell.
  const pending = await serverApi<{ items: unknown[] }>("/approvals?status=pending").then(
    (p) => p.items.length,
    () => 0,
  );
  return <NavRail pending={pending} />;
}

function RailSkeleton() {
  return <div aria-hidden className="hidden h-dvh w-14 shrink-0 border-r border-rule bg-surface md:block" />;
}

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-dvh">
      <a
        href="#main"
        className="sr-only z-50 bg-ink px-4 py-2 text-sm font-semibold text-surface focus:not-sr-only focus:fixed focus:top-2 focus:left-2"
      >
        Skip to content
      </a>
      <Suspense fallback={<RailSkeleton />}>
        <Rail />
      </Suspense>
      <div className="flex min-w-0 flex-1 flex-col pb-16 md:pb-0">
        <Suspense fallback={<TopBarSkeleton />}>
          <SessionBar />
        </Suspense>
        <main id="main" tabIndex={-1} className="flex-1 px-4 py-6 outline-none! md:px-6 xl:px-8">{children}</main>
      </div>
    </div>
  );
}
