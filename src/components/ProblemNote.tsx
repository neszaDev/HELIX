import Link from "next/link";

import { Sign } from "@/components/signs/Sign";
import type { ApiError } from "@/lib/api/problem";

/** A failed call, said in place. A 401 means the session ended, so offer the way back in. */
export function ProblemNote({ problem, className }: { problem: ApiError; className?: string }) {
  return (
    <span className={className}>
      <Sign kind="failed" label={problem.detail} />
      {problem.status === 401 && (
        <>
          {" "}
          <Link href="/login" className="font-semibold text-mandatory underline underline-offset-4">
            Sign in
          </Link>
        </>
      )}
    </span>
  );
}
