"use client";

import { Sign } from "@/components/signs/Sign";
import { Button } from "@/components/ui/button";

/** Route error boundary body. Server errors arrive redacted; the digest matches the server log. */
export function RouteError({ what, error, retry }: { what: string; error: unknown; retry: () => void }) {
  const digest = error instanceof Error && "digest" in error ? String(error.digest) : undefined;
  return (
    <div role="alert" className="grid max-w-prose gap-3 border-y border-rule py-4">
      <h2 className="text-lg font-bold">
        <Sign kind="failed" size={20} label={`Couldn't load ${what}`} />
      </h2>
      <p className="text-sm text-ink-muted">
        The server didn&apos;t answer as expected. Try again; if it keeps failing, quote the reference below.
      </p>
      {digest && (
        <p className="text-xs text-ink-muted">
          Reference <span className="font-mono">{digest}</span>
        </p>
      )}
      <div>
        <Button onClick={() => retry()}>Try again</Button>
      </div>
    </div>
  );
}
