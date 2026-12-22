import type { components } from "@/lib/api/schema";
import type { Args, Citation, HelixEvent, UsageEvt } from "@/lib/events";

export type RunStatus = "IDLE" | "RUNNING" | "AWAITING_APPROVAL" | "COMPLETED" | "FAILED" | "REJECTED" | "CANCELLED";

export type WorkItem = {
  toolCallId: string;
  step: number;
  tool: string;
  args: Args;
  status: string;
  preview: string | null;
  result: Args | null;
  latencyMs: number | null;
  error: string | null;
  decidedAt: string | null;
  note: string | null;
};

export type Pending = { toolCallId: string; step: number; tool: string; args: Args; summary: string };

export type RunState = {
  runId: string | null;
  code: string | null;
  status: RunStatus;
  phase: string | null;
  items: WorkItem[];
  answer: string;
  citations: Citation[];
  usage: UsageEvt | null;
  pending: Pending | null;
  messageId: string | null;
  errorCode: string | null;
  problem: { title?: string; detail?: string } | null;
  /** Set when this is a showcase replay of a recorded run (never a live one). */
  recordedAt: string | null;
};

export type RunAction = HelixEvent | { event: "reset" } | { event: "load"; data: RunState };

export const initialRun: RunState = {
  runId: null,
  code: null,
  status: "IDLE",
  phase: null,
  items: [],
  answer: "",
  citations: [],
  usage: null,
  pending: null,
  messageId: null,
  errorCode: null,
  problem: null,
  recordedAt: null,
};

export const toolClass = (tool: string): "read" | "write" => (tool === "create_support_ticket" ? "write" : "read");

export const isTerminal = (status: string) => ["COMPLETED", "FAILED", "REJECTED", "CANCELLED"].includes(status);

function patchItem(items: WorkItem[], id: string, patch: Partial<WorkItem>): WorkItem[] {
  return items.map((i) => (i.toolCallId === id ? { ...i, ...patch } : i));
}

/** Folds one SSE event into the permit state. Pure: the same events always give the same permit. */
export function runReducer(state: RunState, action: RunAction): RunState {
  switch (action.event) {
    case "reset":
      return initialRun;
    case "load":
      return action.data;
    case "replay":
      return { ...initialRun, recordedAt: action.data.recorded_at };
    case "run":
      // A resumed run (approve/reject) keeps its work items but writes a new answer; a new run starts clean.
      return action.data.run_id === state.runId
        ? { ...state, status: "RUNNING", pending: null, problem: null, answer: "", citations: [], messageId: null }
        : {
            ...initialRun,
            runId: action.data.run_id,
            code: action.data.code,
            status: "RUNNING",
            // The run that follows `replay` is the recorded one; any other new run is live.
            recordedAt: state.runId === null ? state.recordedAt : null,
          };
    case "status":
      return { ...state, phase: action.data.phase };
    case "step": {
      const d = action.data;
      const item: WorkItem = {
        toolCallId: d.tool_call_id,
        step: d.step,
        tool: d.tool,
        args: d.arguments,
        status: d.status,
        preview: null,
        result: null,
        latencyMs: null,
        error: null,
        decidedAt: null,
        note: null,
      };
      return { ...state, items: [...state.items.filter((i) => i.toolCallId !== d.tool_call_id), item] };
    }
    case "step_result": {
      const d = action.data;
      return { ...state, items: patchItem(state.items, d.tool_call_id, { status: d.status, preview: d.result_preview, latencyMs: d.latency_ms }) };
    }
    case "approval_required": {
      const d = action.data;
      return {
        ...state,
        items: patchItem(state.items, d.tool_call_id, { status: "AWAITING_APPROVAL" }),
        pending: { toolCallId: d.tool_call_id, step: d.step, tool: d.tool, args: d.arguments, summary: d.summary },
      };
    }
    case "token":
      return { ...state, answer: state.answer + action.data.content };
    case "citation":
      return state.citations.some((c) => c.chunk_id === action.data.chunk_id)
        ? state
        : { ...state, citations: [...state.citations, action.data] };
    case "usage":
      return { ...state, usage: action.data };
    case "done": {
      const status = action.data.status as RunStatus;
      return {
        ...state,
        status,
        phase: null,
        messageId: action.data.message_id,
        pending: status === "AWAITING_APPROVAL" ? state.pending : null,
      };
    }
    case "error":
      return { ...state, status: "FAILED", phase: null, problem: { title: action.data.title, detail: action.data.detail } };
    default:
      return state;
  }
}

type RunDetail = components["schemas"]["RunDetail"];

/** The stored run as permit state: used on page load and after a dropped stream. */
export function runFromDetail(d: RunDetail): RunState {
  const items: WorkItem[] = [...d.tool_calls]
    .sort((a, b) => a.step - b.step)
    .map((c) => ({
      toolCallId: c.id,
      step: c.step,
      tool: c.tool_name,
      args: c.arguments,
      status: c.status,
      preview: null,
      result: c.result,
      latencyMs: c.latency_ms,
      error: c.error_message,
      decidedAt: c.decided_at,
      note: c.decision_note,
    }));
  const waiting = d.status === "AWAITING_APPROVAL" ? items.find((i) => i.status === "AWAITING_APPROVAL") : undefined;
  const answer = d.messages.findLast((m) => m.role === "assistant");
  return {
    ...initialRun,
    runId: d.id,
    code: d.code,
    status: d.status as RunStatus,
    items,
    answer: answer?.content ?? "",
    citations: (answer?.citations ?? []) as Citation[],
    usage: { input_tokens: d.input_tokens, output_tokens: d.output_tokens, iterations: d.iterations, budget: null },
    pending: waiting ? { toolCallId: waiting.toolCallId, step: waiting.step, tool: waiting.tool, args: waiting.args, summary: "" } : null,
    messageId: answer?.id ?? null,
    errorCode: d.error_code,
  };
}
