import { Suspense } from "react";

import { NavRail } from "@/components/shell/NavRail";
import { TopBar, TopBarSkeleton } from "@/components/shell/TopBar";
import { getSession } from "@/lib/session";

async function SessionBar() {
  const { user, organization } = await getSession();
  return <TopBar org={organization} user={user} />;
}

function RailSkeleton() {
  return <div aria-hidden className="hidden h-dvh w-14 shrink-0 border-r border-rule bg-surface md:block" />;
}

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-dvh">
      <Suspense fallback={<RailSkeleton />}>
        <NavRail />
      </Suspense>
      <div className="flex min-w-0 flex-1 flex-col pb-16 md:pb-0">
        <Suspense fallback={<TopBarSkeleton />}>
          <SessionBar />
        </Suspense>
        <main className="flex-1 px-4 py-6 md:px-8">{children}</main>
      </div>
    </div>
  );
}
