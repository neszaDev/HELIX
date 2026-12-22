import {
  BookOpenText,
  ClipboardList,
  Gauge,
  LayoutDashboard,
  type LucideIcon,
  MessageSquareText,
  Settings,
} from "lucide-react";

export type NavItem = { href: string; label: string; icon: LucideIcon };

export const NAV: NavItem[] = [
  { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { href: "/knowledge", label: "Knowledge", icon: BookOpenText },
  { href: "/chat", label: "Chat", icon: MessageSquareText },
  { href: "/agent-runs", label: "Agent runs", icon: ClipboardList },
  { href: "/evaluations", label: "Evaluations", icon: Gauge },
  { href: "/settings", label: "Settings", icon: Settings },
];

export function navTitle(pathname: string): string {
  return NAV.find((n) => pathname === n.href || pathname.startsWith(`${n.href}/`))?.label ?? "HELIX AI";
}
