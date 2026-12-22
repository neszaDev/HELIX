"use client";

import { PanelLeftClose, PanelLeftOpen } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";

import { NAV, type NavItem } from "./nav";

const SOON = "Not built yet";
const KEY = "helix.rail";

function Badge({ count }: { count: number }) {
  if (count === 0) return null;
  return (
    <>
      <span aria-hidden className="tabular bg-warning px-1 font-mono text-2xs leading-4 font-bold text-ink">
        {count}
      </span>
      <span role="status" className="sr-only">
        {count} pending approval{count === 1 ? "" : "s"}
      </span>
    </>
  );
}

function RailItem({ item, active, badge, expanded }: { item: NavItem; active: boolean; badge: number; expanded: boolean }) {
  const Icon = item.icon;
  const base = cn(
    "relative flex h-11 items-center snap before:absolute before:inset-y-1 before:-left-1.5 before:w-0.5",
    expanded ? "w-full gap-3 px-3" : "w-11 justify-center",
  );
  const inner = (
    <>
      <Icon className="size-5 shrink-0" aria-hidden />
      {expanded ? <span className="flex-1 truncate text-sm">{item.label}</span> : null}
      <span className={cn(!expanded && "absolute -top-0.5 -right-0.5")}>
        <Badge count={badge} />
      </span>
    </>
  );
  const body = item.built ? (
    <Link
      href={item.href}
      aria-label={item.label}
      aria-current={active ? "page" : undefined}
      className={cn(
        base,
        active ? "bg-wash font-semibold text-ink before:bg-mandatory" : "text-ink-muted hover:bg-wash hover:text-ink",
      )}
    >
      {inner}
    </Link>
  ) : (
    <button
      type="button"
      aria-disabled="true"
      aria-label={`${item.label} (${SOON.toLowerCase()})`}
      className={cn(base, "cursor-not-allowed text-ink-muted/50")}
    >
      {inner}
    </button>
  );
  if (expanded && item.built) return body;
  return (
    <Tooltip>
      <TooltipTrigger asChild>{body}</TooltipTrigger>
      <TooltipContent side="right">{item.built ? item.label : `${item.label} · ${SOON}`}</TooltipContent>
    </Tooltip>
  );
}

function TabItem({ item, active, badge }: { item: NavItem; active: boolean; badge: number }) {
  const Icon = item.icon;
  const inner = (
    <>
      <span className="relative">
        <Icon className="size-5" aria-hidden />
        <span className="absolute -top-1.5 left-3.5">
          <Badge count={badge} />
        </span>
      </span>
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

/**
 * 56 px rail at md and up, expandable to 220 px with labels (remembered per browser);
 * below md a bottom tab bar of the first five items (Settings is in the user menu).
 */
export function NavRail({ pending = 0 }: { pending?: number }) {
  const pathname = usePathname();
  const [expanded, setExpanded] = useState(false);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- one-time restore of a browser-only preference
    if (localStorage.getItem(KEY) === "expanded") setExpanded(true);
  }, []);
  const toggle = () => {
    localStorage.setItem(KEY, expanded ? "collapsed" : "expanded");
    setExpanded(!expanded);
  };
  const isActive = (href: string) => pathname === href || pathname.startsWith(`${href}/`);
  const badgeFor = (item: NavItem) => (item.href === "/agent-runs" ? pending : 0);
  const Toggle = expanded ? PanelLeftClose : PanelLeftOpen;
  return (
    <>
      <nav
        aria-label="Main"
        className={cn(
          "sticky top-0 hidden h-dvh shrink-0 flex-col gap-1 border-r border-rule bg-surface py-3 md:flex",
          expanded ? "w-[220px] items-stretch px-3" : "w-14 items-center",
        )}
      >
        <span className={cn("mb-3 flex h-8 items-center gap-2", !expanded && "justify-center")}>
          <span aria-hidden className="flex size-8 shrink-0 items-center justify-center bg-ink font-mono text-xs font-bold text-surface">
            HX
          </span>
          {expanded ? <span className="text-sm font-bold">HELIX AI</span> : null}
        </span>
        {NAV.map((item) => (
          <RailItem key={item.href} item={item} active={isActive(item.href)} badge={badgeFor(item)} expanded={expanded} />
        ))}
        <button
          type="button"
          onClick={toggle}
          aria-expanded={expanded}
          aria-label={expanded ? "Collapse navigation" : "Expand navigation"}
          className={cn(
            "mt-auto flex h-11 items-center text-ink-muted snap hover:bg-wash hover:text-ink",
            expanded ? "w-full gap-3 px-3" : "w-11 justify-center",
          )}
        >
          <Toggle className="size-5" aria-hidden />
          {expanded ? <span className="text-sm">Collapse</span> : null}
        </button>
      </nav>
      <nav
        aria-label="Main"
        className="fixed inset-x-0 bottom-0 z-40 flex border-t border-rule bg-surface pb-[env(safe-area-inset-bottom)] md:hidden"
      >
        {NAV.filter((n) => n.href !== "/settings").map((item) => (
          <TabItem key={item.href} item={item} active={isActive(item.href)} badge={badgeFor(item)} />
        ))}
      </nav>
    </>
  );
}
