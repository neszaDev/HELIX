import { cn } from "@/lib/utils";

export type SignKind =
  | "read"
  | "approval"
  | "approved"
  | "denied"
  | "running"
  | "ready"
  | "processing"
  | "failed";

const square = <rect x="2" y="2" width="12" height="12" className="fill-safe" />;
const hollow = (
  <rect x="2.75" y="2.75" width="10.5" height="10.5" className="fill-none stroke-ink-muted" strokeWidth="1.5" />
);
const processingSign = (
  <rect x="2.75" y="2.75" width="10.5" height="10.5" className="fill-none stroke-mandatory" strokeWidth="1.5" />
);
const slashed = (
  <g className="stroke-prohibition" strokeWidth="2" fill="none">
    <circle cx="8" cy="8" r="6" />
    <line x1="3.8" y1="12.2" x2="12.2" y2="3.8" />
  </g>
);

// ISO 7010 shapes (DESIGN_BRIEF §8): the shape carries the meaning, the label says it in words.
const SIGNS: Record<SignKind, { label: string; shape: React.ReactNode; pulse?: boolean }> = {
  read: { label: "Read", shape: square },
  ready: { label: "Ready", shape: square },
  approval: {
    label: "Needs approval",
    shape: <path d="M8 1.5 15 14.5H1Z" className="fill-warning stroke-ink" strokeWidth="1.25" strokeLinejoin="round" />,
  },
  approved: { label: "Approved", shape: <circle cx="8" cy="8" r="6.5" className="fill-mandatory" /> },
  denied: { label: "Rejected", shape: slashed },
  failed: { label: "Failed", shape: slashed },
  running: { label: "Running", shape: hollow, pulse: true },
  processing: { label: "Processing", shape: processingSign, pulse: true },
};

export function Sign({
  kind,
  label,
  size = 16,
  className,
}: {
  kind: SignKind;
  label?: string;
  size?: 16 | 20;
  className?: string;
}) {
  const sign = SIGNS[kind];
  return (
    <span className={cn("inline-flex items-center gap-2", className)}>
      <svg
        width={size}
        height={size}
        viewBox="0 0 16 16"
        aria-hidden="true"
        className={cn("shrink-0", sign.pulse && "sign-running")}
      >
        {sign.shape}
      </svg>
      <span>{label ?? sign.label}</span>
    </span>
  );
}
