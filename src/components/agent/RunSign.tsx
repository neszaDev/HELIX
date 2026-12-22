import { Sign, type SignKind } from "@/components/signs/Sign";

import { toolClass } from "./run-state";

const TEXT: Record<string, [SignKind, string]> = {
  RUNNING: ["running", "Running"],
  PENDING: ["running", "Running"],
  AWAITING_APPROVAL: ["approval", "Needs approval"],
  COMPLETED: ["ready", "Completed"],
  APPROVED: ["approved", "Approved"],
  REJECTED: ["denied", "Rejected"],
  CANCELLED: ["denied", "Cancelled"],
  FAILED: ["failed", "Failed"],
  TIMED_OUT: ["failed", "Timed out"],
};

/** Sign shape and words for a run or tool-call status. A succeeded write was approved first. */
export function signFor(status: string, tool?: string): [SignKind, string] {
  if (status === "SUCCEEDED") return tool && toolClass(tool) === "write" ? ["approved", "Approved"] : ["read", "Read"];
  return TEXT[status] ?? ["running", status.toLowerCase()];
}

export function RunSign({ status, tool, className }: { status: string; tool?: string; className?: string }) {
  const [kind, label] = signFor(status, tool);
  return <Sign kind={kind} label={label} className={className} />;
}
