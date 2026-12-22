"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { ProblemNote } from "@/components/ProblemNote";
import { Button } from "@/components/ui/button";
import { api, ApiError } from "@/lib/api/client";
import { networkError } from "@/lib/api/problem";

function usePost() {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<ApiError | null>(null);
  async function post<T>(path: string, json: unknown, then: (r: T) => void) {
    setBusy(true);
    setProblem(null);
    try {
      then(await api<T>(path, { method: "POST", json }));
      router.refresh();
    } catch (err) {
      setProblem(err instanceof ApiError ? err : networkError());
    } finally {
      setBusy(false);
    }
  }
  return { busy, problem, post, router };
}

/** Runs the retrieval suite in the request (seconds) and opens the result. */
export function RunEvalButton() {
  const { busy, problem, post, router } = usePost();
  return (
    <div className="grid justify-items-start gap-2">
      <Button
        disabled={busy}
        aria-busy={busy}
        onClick={() => post<{ id: string }>("/evaluations", { dataset: "helix-core" }, (r) => router.push(`/evaluations/${r.id}`))}
      >
        {busy ? "Running retrieval suite…" : "Run retrieval suite"}
      </Button>
      {problem && (
        <ProblemNote
          className="text-sm"
          problem={problem.status === 409 ? new ApiError(409, problem.code, "An evaluation is already running", problem.body) : problem}
        />
      )}
    </div>
  );
}

export function MarkBaselineButton({ id }: { id: string }) {
  const { busy, problem, post } = usePost();
  return (
    <div className="grid justify-items-start gap-2">
      <Button variant="outline" disabled={busy} onClick={() => post(`/evaluations/${id}/baseline`, undefined, () => {})}>
        {busy ? "Marking…" : "Mark as baseline"}
      </Button>
      {problem && <ProblemNote className="text-sm" problem={problem} />}
    </div>
  );
}
