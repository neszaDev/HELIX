"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { api, ApiError } from "@/lib/api/client";
import { networkError } from "@/lib/api/problem";

/** Posts to a sign-in endpoint; on success the session cookie is set and the workspace opens. */
export function useAuthSubmit() {
  const router = useRouter();
  const [pending, setPending] = useState(false);
  const [problem, setProblem] = useState<ApiError | null>(null);

  async function submit(path: string, json: unknown) {
    setPending(true);
    setProblem(null);
    try {
      await api(path, { method: "POST", json });
      router.replace("/knowledge");
      router.refresh();
    } catch (err) {
      setProblem(err instanceof ApiError ? err : networkError());
      setPending(false);
    }
  }

  return { pending, problem, submit };
}

/** Maps a 422's `errors[]` onto form fields by the last segment of `loc`. */
export function fieldErrors(problem: ApiError | null): Record<string, string> {
  const errors = problem?.status === 422 ? problem.body.errors : undefined;
  if (!Array.isArray(errors)) return {};
  const out: Record<string, string> = {};
  for (const e of errors as { loc?: unknown[]; msg?: string }[]) {
    const field = e.loc?.at(-1);
    if (typeof field === "string" && e.msg) out[field] = e.msg.replace(/^Value error, /, "");
  }
  return out;
}
