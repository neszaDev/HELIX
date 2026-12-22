import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = { title: "Not found · HELIX AI" };

export default function NotFound() {
  return (
    <main className="mx-auto max-w-xl px-6 py-16">
      <div className="grid max-w-prose gap-3 border-y border-rule py-4">
        <h1 className="text-lg font-bold">Page not found</h1>
        <p className="text-sm text-ink-muted">
          Nothing lives at this address. It may have been moved, or the link was mistyped.
        </p>
        <Link href="/chat" className="w-fit text-sm font-semibold text-mandatory underline underline-offset-4">
          Back to Chat
        </Link>
      </div>
    </main>
  );
}
