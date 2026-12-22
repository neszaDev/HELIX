/** SSE events from the agent endpoints (docs/API.md, "SSE stream format"). */
export type Args = Record<string, unknown>;
export type Phase = "thinking" | "retrieving" | "calling_tool" | "generating";

export type RunEvt = { run_id: string; code: string; status: string };
export type StatusEvt = { phase: Phase };
export type StepEvt = { tool_call_id: string; step: number; tool: string; arguments: Args; status: string };
export type StepResultEvt = { tool_call_id: string; step: number; status: string; result_preview: string; latency_ms: number };
export type ApprovalEvt = { tool_call_id: string; step: number; tool: string; arguments: Args; summary: string };
export type TokenEvt = { content: string };
export type Citation = { code: string; chunk_id: string; document_id: string; page: number | null; filename: string; score: number };
export type UsageEvt = {
  input_tokens: number;
  output_tokens: number;
  iterations: number;
  /** null when rebuilt from a stored run, which does not record the budget. */
  budget: { max_tokens: number; max_iterations: number } | null;
};
export type DoneEvt = { run_id: string; status: string; message_id: string | null };
/** First event of a showcase replay: the run being re-emitted was recorded at this time. */
export type ReplayEvt = { recorded_at: string };
export type ErrorEvt = { title?: string; detail?: string; code?: string; status?: number };

export type HelixEvent =
  | { event: "replay"; data: ReplayEvt }
  | { event: "run"; data: RunEvt }
  | { event: "status"; data: StatusEvt }
  | { event: "step"; data: StepEvt }
  | { event: "step_result"; data: StepResultEvt }
  | { event: "approval_required"; data: ApprovalEvt }
  | { event: "token"; data: TokenEvt }
  | { event: "citation"; data: Citation }
  | { event: "usage"; data: UsageEvt }
  | { event: "done"; data: DoneEvt }
  | { event: "error"; data: ErrorEvt };
