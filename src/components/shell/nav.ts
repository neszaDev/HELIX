import {
  BookOpenText,
  ClipboardList,
  Gauge,
  LayoutDashboard,
  type LucideIcon,
  MessageSquareText,
  Settings,
} from "lucide-react";

export type NavItem = { href: string; label: string; icon: LucideIcon; built: boolean };

// shortcut: `built` marks routes that ship in later milestones (M7–M8); drop it once all exist.
export const NAV: NavItem[] = [
  { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard, built: false },
  { href: "/knowledge", label: "Knowledge", icon: BookOpenText, built: true },
  { href: "/chat", label: "Chat", icon: MessageSquareText, built: false },
  { href: "/agent-runs", label: "Agent runs", icon: ClipboardList, built: false },
  { href: "/evaluations", label: "Evaluations", icon: Gauge, built: false },
  { href: "/settings", label: "Settings", icon: Settings, built: false },
];

export function navTitle(pathname: string): string {
  return NAV.find((n) => pathname === n.href || pathname.startsWith(`${n.href}/`))?.label ?? "HELIX AI";
}
