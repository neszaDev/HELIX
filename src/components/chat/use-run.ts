"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useReducer, useRef, useState } from "react";

import { isTerminal, runFromDetail, runReducer, type RunState } from "@/components/agent/run-state";
import { api, ApiError, apiStream } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { parseSSE } from "@/lib/sse";

type RunDetail = components["schemas"]["RunDetail"];

const LOST = "Connection lost. The run continues; checking for the result…";
const UNREACHABLE = "Couldn't reach the server. Reload the page to see the result.";
const QUOTA = "The free model quota is used up. Try again later.";
// The API stops a run after RUN_TIMEOUT_S (120 s); polling a little past that is enough.
const MAX_POLLS = 90;

const REASON: Record<string, string> = {
  iteration_limit: "step budget reached",
  token_budget: "token budget reached",
  quota_exceeded: "free model quota used up",
};

export function outcome(s: RunState): string {
  switch (s.status) {
    case "COMPLETED": {
      const n = s.citations.length;
      return `Answer ready, ${n} source${n === 1 ? "" : "s"}`;
    }
    case "AWAITING_APPROVAL":
      return "Waiting for your approval";
    case "REJECTED":
      return "Ticket not created";
    case "CANCELLED":
      return "Run cancelled";
    case "FAILED":
      return `Run failed: ${(s.errorCode && REASON[s.errorCode]) || s.problem?.detail || "unexpected error"}`;
    default:
      return "";
  }
}

const titleCase = (s: string) => s.charAt(0) + s.slice(1).toLowerCase().replaceAll("_", " ");
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** Drives one conversation's runs: streams, approval decisions, and recovery after a dropped stream. */
export function useRun(seed: RunState, { pollMs = 2000 }: { pollMs?: number } = {}) {
  const router = useRouter();
  const [run, dispatch] = useReducer(runReducer, seed);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [announce, setAnnounce] = useState("");
  const [decided, setDecided] = useState<string | null>(null);
  // The question being sent, shown until the stored user message arrives. `after` is the run it follows.
  const [question, setQuestion] = useState<{ text: string; after: string | null } | null>(null);
  const current = useRef(run);
  const abort = useRef<AbortController | null>(null);
  useEffect(() => {
    current.current = run;
  }, [run]);
  useEffect(() => () => abort.current?.abort(), []);

  const settle = useCallback(
    (s: RunState) => {
      setAnnounce(outcome(s));
      router.refresh();
    },
    [router],
  );

  const reload = useCallback(
    async (runId: string, budget: RunState["usage"]) => {
      const loaded = runFromDetail(await api<RunDetail>(`/agent/runs/${runId}`));
      // A stored run does not record its limits; keep the ones the stream reported.
      if (loaded.usage && budget?.budget) loaded.usage.budget = budget.budget;
      dispatch({ event: "load", data: loaded });
      return loaded;
    },
    [],
  );

  const recover = useCallback(
    async (s: RunState, signal: AbortSignal) => {
      setNotice(LOST);
      for (let i = 0; i < MAX_POLLS && !signal.aborted; i++) {
        await sleep(pollMs);
        try {
          const loaded = await reload(s.runId!, s.usage);
          if (isTerminal(loaded.status) || loaded.status === "AWAITING_APPROVAL") {
            setNotice(null);
            settle(loaded);
            return;
          }
        } catch {
          // The API may still be unreachable: keep polling until the cap.
        }
      }
      if (!signal.aborted) setNotice(UNREACHABLE);
    },
    [pollMs, reload, settle],
  );

  /** Returns true once the API accepted the request (the run exists), false if it was refused. */
  const consume = useCallback(
    async (open: (signal: AbortSignal) => Promise<ReadableStream<Uint8Array>>, start: RunState) => {
      abort.current?.abort();
      const ctrl = new AbortController();
      abort.current = ctrl;
      setBusy(true);
      setNotice(null);
      setAnnounce("");
      let s = start;
      let started = false;
      let done = false;
      try {
        const body = await open(ctrl.signal);
        for await (const event of parseSSE(body)) {
          s = runReducer(s, event);
          dispatch(event);
          if (event.event === "run") started = true;
          if (event.event === "done") done = true;
        }
      } catch (err) {
        // Refused before the run started (quota, rate limit, 409): the caller reports it.
        // After `run`, a broken stream falls through to polling: the run continues server-side.
        if (!started) throw err;
      }
      if (done) settle(s);
      else if (s.runId && !ctrl.signal.aborted) await recover(s, ctrl.signal);
      setBusy(false);
      return true;
    },
    [recover, settle],
  );

  const send = useCallback(
    async (convId: string, content: string) => {
      setDecided(null);
      setQuestion({ text: content, after: current.current.runId });
      try {
        return await consume((signal) => apiStream(`/conversations/${convId}/messages`, { content }, signal), current.current);
      } catch (err) {
        const e = err as ApiError;
        setNotice(e.code === "quota_exceeded" ? QUOTA : e.detail);
        setBusy(false);
        setQuestion(null);
        return false;
      }
    },
    [consume],
  );

  const decide = useCallback(
    async (decision: "approve" | "reject", note: string) => {
      const s = current.current;
      if (!s.runId || !s.pending) return;
      const body = { tool_call_id: s.pending.toolCallId, ...(note ? { note } : {}) };
      try {
        await consume((signal) => apiStream(`/agent/runs/${s.runId}/${decision}`, body, signal), s);
      } catch (err) {
        const e = err as ApiError;
        setBusy(false);
        if (e.code === "already_decided") {
          setDecided(titleCase(String(e.body.decision ?? "decided")));
          settle(await reload(s.runId, s.usage));
        } else {
          setNotice(e.detail);
        }
      }
    },
    [consume, reload, settle],
  );

  /** Adopt a stored run (another conversation's page), dropping this one's notices. */
  const load = useCallback((s: RunState) => {
    dispatch({ event: "load", data: s });
    setNotice(null);
    setAnnounce("");
    setDecided(null);
    setQuestion(null);
  }, []);

  return { run, busy, notice, announce, decided, question, send, decide, load };
}
