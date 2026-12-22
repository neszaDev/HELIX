"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { Field, FormProblem } from "@/components/auth/fields";
import { fieldErrors } from "@/components/auth/use-auth-submit";
import { Sign } from "@/components/signs/Sign";
import { Button } from "@/components/ui/button";
import { api, ApiError } from "@/lib/api/client";
import { networkError } from "@/lib/api/problem";

export const DEMO_NOTE = "The demo account can't be changed.";
const ROLE: Record<string, string> = { ADMIN: "Admin", EMPLOYEE: "Employee" };

type User = { full_name: string; email: string; role: string };

/** Name is editable; email and role are shown, not changed here. */
export function ProfileForm({ user, demo }: { user: User; demo: boolean }) {
  const router = useRouter();
  const [pending, setPending] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string>();
  const [problem, setProblem] = useState<ApiError | null>(null);

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const full_name = String(new FormData(e.currentTarget).get("full_name") ?? "").trim();
    setSaved(false);
    setProblem(null);
    setError(full_name ? undefined : "Enter your name");
    if (!full_name) return;
    setPending(true);
    try {
      await api("/me", { method: "PATCH", json: { full_name } });
      setSaved(true);
      router.refresh();
    } catch (err) {
      const p = err instanceof ApiError ? err : networkError();
      const field = fieldErrors(p).full_name;
      if (field) setError(field);
      else setProblem(p);
    } finally {
      setPending(false);
    }
  }

  const facts = (
    <dl className="grid grid-cols-[8rem_1fr] gap-y-2 text-sm">
      <dt className="text-ink-muted">Email</dt>
      <dd>{user.email}</dd>
      <dt className="text-ink-muted">Role</dt>
      <dd>{ROLE[user.role] ?? user.role}</dd>
      {demo && (
        <>
          <dt className="text-ink-muted">Name</dt>
          <dd>{user.full_name}</dd>
        </>
      )}
    </dl>
  );
  if (demo)
    return (
      <div className="grid gap-4">
        {facts}
        <p className="text-sm text-ink-muted">{DEMO_NOTE}</p>
      </div>
    );
  return (
    <form noValidate onSubmit={onSubmit} className="grid max-w-md gap-4">
      {facts}
      <Field
        name="full_name"
        label="Full name"
        autoComplete="name"
        maxLength={120}
        defaultValue={user.full_name}
        error={error}
        onChange={() => setSaved(false)}
      />
      <FormProblem problem={problem} />
      <div className="flex items-center gap-4">
        <Button type="submit" disabled={pending}>
          {pending ? "Saving…" : "Save profile"}
        </Button>
        <span role="status" className="text-sm">
          {saved && <Sign kind="approved" label="Saved" />}
        </span>
      </div>
    </form>
  );
}
