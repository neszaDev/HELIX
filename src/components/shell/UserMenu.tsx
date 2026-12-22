"use client";

import { LogOut, Settings } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { signOut } from "./sign-out";

export function UserMenu({ name, email, role }: { name: string; email: string; role: string }) {
  const router = useRouter();
  const initials = name
    .split(/\s+/)
    .map((w) => w[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();

  const [failed, setFailed] = useState<string | null>(null);

  async function onSignOut() {
    const problem = await signOut();
    // Never claim a sign-out that didn't happen: on a shared computer the session would stay live.
    if (problem) return setFailed(`Sign-out failed: ${problem}`);
    router.replace("/login");
    router.refresh();
  }

  return (
    <>
    {failed && (
      <p role="alert" className="text-xs font-semibold text-prohibition">
        {failed}
      </p>
    )}
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon" aria-label={`${initials}, Account: ${name}`}>
          <span className="flex size-8 items-center justify-center border border-ink font-mono text-xs font-bold">
            {initials}
          </span>
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="min-w-56">
        <DropdownMenuLabel className="grid gap-0.5 font-normal">
          <span className="font-semibold">{name}</span>
          <span className="text-xs text-ink-muted">{email}</span>
          <span className="font-mono text-2xs text-ink-muted">{role}</span>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem asChild className="md:hidden">
          <Link href="/settings">
            <Settings aria-hidden /> Settings
          </Link>
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={onSignOut}>
          <LogOut aria-hidden /> Sign out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
    </>
  );
}
