import { Sign } from "@/components/signs/Sign";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { ApiError } from "@/lib/api/problem";

export function Field({
  name,
  label,
  error,
  hint,
  ...input
}: React.ComponentProps<"input"> & { name: string; label: string; error?: string; hint?: string }) {
  const describedBy = [hint && `${name}-hint`, error && `${name}-error`].filter(Boolean).join(" ");
  return (
    <div className="grid gap-1.5">
      <Label htmlFor={name}>{label}</Label>
      <Input
        id={name}
        name={name}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy || undefined}
        {...input}
      />
      {hint && !error && (
        <p id={`${name}-hint`} className="text-xs text-ink-muted">
          {hint}
        </p>
      )}
      {error && (
        <p id={`${name}-error`} className="text-xs font-semibold text-prohibition">
          {error}
        </p>
      )}
    </div>
  );
}

/** A failed request, said where it happened, with the ID support needs. */
export function FormProblem({ problem }: { problem: ApiError | null }) {
  if (!problem) return null;
  return (
    <div role="alert" className="grid gap-0.5 border-y border-rule py-2 text-sm">
      <Sign kind="failed" label={problem.detail} className="font-semibold" />
      {problem.requestId && (
        <p className="pl-6 text-xs text-ink-muted">
          Request ID <span className="font-mono">{problem.requestId}</span>
        </p>
      )}
    </div>
  );
}
