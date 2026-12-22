"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";

import { NAV, type NavItem } from "./nav";

const SOON = "Not built yet";

function RailItem({ item, active }: { item: NavItem; active: boolean }) {
  const Icon = item.icon;
  const base =
    "relative flex size-11 items-center justify-center snap before:absolute before:inset-y-1 before:-left-1.5 before:w-0.5";
  const body = item.built ? (
    <Link
      href={item.href}
      aria-label={item.label}
      aria-current={active ? "page" : undefined}
      className={cn(
        base,
        active ? "bg-wash text-ink before:bg-mandatory" : "text-ink-muted hover:bg-wash hover:text-ink",
      )}
    >
      <Icon className="size-5" aria-hidden />
    </Link>
  ) : (
    <button
      type="button"
      aria-disabled="true"
      aria-label={`${item.label} (${SOON.toLowerCase()})`}
      className={cn(base, "cursor-not-allowed text-ink-muted/50")}
    >
      <Icon className="size-5" aria-hidden />
    </button>
  );
  return (
    <Tooltip>
      <TooltipTrigger asChild>{body}</TooltipTrigger>
      <TooltipContent side="right">{item.built ? item.label : `${item.label} · ${SOON}`}</TooltipContent>
    </Tooltip>
  );
}

function TabItem({ item, active }: { item: NavItem; active: boolean }) {
  const Icon = item.icon;
  const inner = (
    <>
      <Icon className="size-5" aria-hidden />
      <span className="text-2xs leading-none">{item.label}</span>
    </>
  );
  const base = "flex min-h-14 flex-1 flex-col items-center justify-center gap-1 border-t-2";
  return item.built ? (
    <Link
      href={item.href}
      aria-current={active ? "page" : undefined}
      className={cn(base, active ? "border-mandatory font-semibold text-ink" : "border-transparent text-ink-muted")}
    >
      {inner}
    </Link>
  ) : (
    <span aria-disabled="true" title={SOON} className={cn(base, "border-transparent text-ink-muted/50")}>
      {inner}
      <span className="sr-only">({SOON.toLowerCase()})</span>
    </span>
  );
}

/** 56 px rail at md and up; below md a bottom tab bar of the first five items (Settings is in the user menu). */
export function NavRail() {
  const pathname = usePathname();
  const isActive = (href: string) => pathname === href || pathname.startsWith(`${href}/`);
  return (
    <>
      <nav
        aria-label="Main"
        className="sticky top-0 hidden h-dvh w-14 shrink-0 flex-col items-center gap-1 border-r border-rule bg-surface py-3 md:flex"
      >
        <span aria-hidden className="mb-3 flex size-8 items-center justify-center bg-ink font-mono text-xs font-bold text-surface">
          HX
        </span>
        {NAV.map((item) => (
          <RailItem key={item.href} item={item} active={isActive(item.href)} />
        ))}
      </nav>
      <nav
        aria-label="Main"
        className="fixed inset-x-0 bottom-0 z-40 flex border-t border-rule bg-surface pb-[env(safe-area-inset-bottom)] md:hidden"
      >
        {NAV.filter((n) => n.href !== "/settings").map((item) => (
          <TabItem key={item.href} item={item} active={isActive(item.href)} />
        ))}
      </nav>
    </>
  );
}
