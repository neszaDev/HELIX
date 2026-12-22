import Link from "next/link";

import { Sign } from "@/components/signs/Sign";
import { ApiError } from "@/lib/api/problem";

/** A 403 page body: said plainly, with the way back. */
export function Forbidden() {
  return (
    <div role="alert" className="grid max-w-prose gap-3 border-y border-rule py-4">
      <h1 className="text-lg font-bold">
        <Sign kind="denied" size={20} label="Admins only." />
      </h1>
      <p className="text-sm text-ink-muted">Your role can&apos;t open this page. Ask an admin if you need it.</p>
      <Link href="/chat" className="w-fit text-sm font-semibold text-mandatory underline underline-offset-4">
        Back to Chat
      </Link>
    </div>
  );
}

/** Resolves to null on a 403 so the page can render <Forbidden />; anything else still throws. */
export async function unlessForbidden<T>(read: Promise<T>): Promise<T | null> {
  try {
    return await read;
  } catch (err) {
    if (err instanceof ApiError && err.status === 403) return null;
    throw err;
  }
}
