"use client";

import { usePathname } from "next/navigation";

import { Skeleton } from "@/components/ui/skeleton";

import { DemoPlate } from "./DemoPlate";
import { navTitle } from "./nav";
import { UserMenu } from "./UserMenu";

type Props = {
  org: { name: string; is_demo: boolean };
  user: { full_name: string; email: string; role: string };
};

function Bar({ children }: { children: React.ReactNode }) {
  return (
    <header className="sticky top-0 z-30 flex h-14 items-center gap-4 border-b border-rule bg-ground px-4 md:px-6">
      {children}
    </header>
  );
}

export function TopBar({ org, user }: Props) {
  const title = navTitle(usePathname());
  return (
    <Bar>
      <p className="text-lg font-bold">{title}</p>
      <div className="ml-auto flex min-w-0 items-center gap-3">
        <span className="truncate text-sm text-ink-muted max-sm:hidden">{org.name}</span>
        {org.is_demo && <DemoPlate />}
        <UserMenu name={user.full_name} email={user.email} role={user.role} />
      </div>
    </Bar>
  );
}

export function TopBarSkeleton() {
  return (
    <Bar>
      <Skeleton className="h-5 w-28" />
      <Skeleton className="ml-auto h-5 w-40" />
      <Skeleton className="size-8" />
    </Bar>
  );
}
