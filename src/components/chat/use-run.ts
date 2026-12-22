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
const REPLAY_CUT = "The replay was interrupted. Choose it again to replay it.";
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
  const [quotaHit, setQuotaHit] = useState(false);
  // The question being sent, shown until the stored user message arrives. `after` is the run it follows.
  const [question, setQuestion] = useState<{ text: string; after: string | null; convId: string | null } | null>(null);
  const current = useRef(run);
  const abort = useRef<AbortController | null>(null);
  useEffect(() => {
    current.current = run;
  }, [run]);
  // No abort on unmount: a hidden page (Activity) unmounts effects, and the run must keep streaming.

  const settle = useCallback(
    (s: RunState) => {
      setAnnounce(outcome(s));
      router.refresh();
    },
    [router],
  );

  /** The stored run, keeping what the stream knew and the store does not: limits and step previews. */
  const reload = useCallback(async (prev: RunState) => {
    const loaded = runFromDetail(await api<RunDetail>(`/agent/runs/${prev.runId}`));
    if (loaded.usage && prev.usage?.budget) loaded.usage.budget = prev.usage.budget;
    loaded.items = loaded.items.map((i) => ({ ...i, preview: prev.items.find((p) => p.toolCallId === i.toolCallId)?.preview ?? null }));
    dispatch({ event: "load", data: loaded });
    return loaded;
  }, []);

  const recover = useCallback(
    async (s: RunState, signal: AbortSignal) => {
      setNotice(LOST);
      for (let i = 0; i < MAX_POLLS && !signal.aborted; i++) {
        await sleep(pollMs);
        try {
          const loaded = await reload(s);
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

  /**
   * Resolves true once the API accepted the request (the run exists) and rejects if it was refused.
   * The stream goes on after that; `busy` stays true until it ends.
   */
  const consume = useCallback(
    (open: (signal: AbortSignal) => Promise<ReadableStream<Uint8Array>>, start: RunState) =>
      new Promise<boolean>((accept, refuse) => {
        abort.current?.abort();
        const ctrl = new AbortController();
        abort.current = ctrl;
        setBusy(true);
        setNotice(null);
        setAnnounce("");
        void (async () => {
          let s = start;
          let started = false;
          let ended = false;
          try {
            const body = await open(ctrl.signal);
            for await (const event of parseSSE(body)) {
              s = runReducer(s, event);
              dispatch(event);
              if (event.event === "run") {
                started = true;
                accept(true);
              }
              // `error` ends the stream as surely as `done`: the run stopped server-side.
              if (event.event === "done" || event.event === "error") ended = true;
            }
          } catch (err) {
            // Refused before the run started (quota, rate limit, 409): the caller reports it.
            // After `run`, a broken stream falls through to polling: the run continues server-side.
            if (!started) {
              setBusy(false);
              refuse(err);
              return;
            }
          }
          accept(true);
          if (ended && isTerminal(s.status) && s.messageId && !s.recordedAt) {
            // The stored answer carries canonical citation markers; the streamed one may not.
            try {
              s = await reload(s);
            } catch {
              // Keep the streamed answer.
            }
          }
          if (ended) settle(s);
          // A recorded run can't be polled (it isn't the visitor's run): say so and stop.
          else if (s.recordedAt) setNotice(REPLAY_CUT);
          else if (s.runId && !ctrl.signal.aborted) await recover(s, ctrl.signal);
          setBusy(false);
        })();
      }),
    [recover, reload, settle],
  );

  const send = useCallback(
    async (convId: string, content: string) => {
      setDecided(null);
      setQuestion({ text: content, after: current.current.runId, convId });
      try {
        return await consume((signal) => apiStream(`/conversations/${convId}/messages`, { content }, signal), current.current);
      } catch (err) {
        const e = err as ApiError;
        if (e.code === "quota_exceeded") setQuotaHit(true);
        setNotice(e.code === "quota_exceeded" ? QUOTA : (e.detail ?? UNREACHABLE));
        setQuestion(null);
        return false;
      }
    },
    [consume],
  );

  /** Streams a recorded showcase run (no model call) into the same permit and thread. */
  const replay = useCallback(
    async (id: string, input: string, convId: string | null) => {
      setDecided(null);
      setQuestion({ text: input, after: current.current.runId, convId });
      try {
        return await consume((signal) => apiStream(`/showcase/runs/${id}/stream`, null, signal), current.current);
      } catch (err) {
        setNotice((err as ApiError).detail ?? UNREACHABLE);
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
        if (e.code !== "already_decided") {
          setNotice(e.detail ?? UNREACHABLE);
          return;
        }
        setDecided(titleCase(String(e.body.decision ?? "decided")));
        try {
          const loaded = await reload(s);
          if (isTerminal(loaded.status) || loaded.status === "AWAITING_APPROVAL") settle(loaded);
          else {
            // Decided elsewhere and still running: follow it to the end.
            const ctrl = new AbortController();
            abort.current = ctrl;
            await recover(loaded, ctrl.signal);
          }
        } catch {
          setNotice(UNREACHABLE);
        }
      }
    },
    [consume, recover, reload, settle],
  );

  /** Adopt a stored run (another conversation's page, or this one decided elsewhere), dropping notices. */
  const load = useCallback((s: RunState) => {
    // The store does not record limits: keep the ones this run's stream reported.
    const budget = current.current.runId === s.runId ? current.current.usage?.budget : null;
    dispatch({ event: "load", data: budget && s.usage ? { ...s, usage: { ...s.usage, budget } } : s });
    setNotice(null);
    setAnnounce("");
    setDecided(null);
    setQuestion(null);
  }, []);

  return { run, busy, notice, announce, decided, question, quotaHit, send, decide, load, replay };
}
