"use client";

import { useState } from "react";

import { Field, FormProblem } from "@/components/auth/fields";
import { fieldErrors } from "@/components/auth/use-auth-submit";
import { Sign } from "@/components/signs/Sign";
import { Button } from "@/components/ui/button";
import { api, ApiError } from "@/lib/api/client";
import { networkError } from "@/lib/api/problem";

import { DEMO_NOTE } from "./ProfileForm";

const MIN_PASSWORD = 12;
type Errors = { current_password?: string; new_password?: string };

/** Changing the password signs out every other session; this one stays signed in. */
export function PasswordForm({ demo }: { demo: boolean }) {
  const [pending, setPending] = useState(false);
  const [done, setDone] = useState(false);
  const [errors, setErrors] = useState<Errors>({});
  const [problem, setProblem] = useState<ApiError | null>(null);

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const data = new FormData(form);
    const current_password = String(data.get("current_password") ?? "");
    const new_password = String(data.get("new_password") ?? "");
    const next: Errors = {
      current_password: current_password ? undefined : "Enter your current password",
      new_password:
        new_password.length >= MIN_PASSWORD ? undefined : `Use at least ${MIN_PASSWORD} characters.`,
    };
    setDone(false);
    setProblem(null);
    setErrors(next);
    if (next.current_password || next.new_password) return;
    setPending(true);
    try {
      await api("/me/password", { method: "POST", json: { current_password, new_password } });
      form.reset();
      setDone(true);
    } catch (err) {
      const p = err instanceof ApiError ? err : networkError();
      if (p.code === "invalid_password") setErrors({ current_password: p.detail });
      else if (p.status === 422) setErrors(fieldErrors(p));
      else setProblem(p);
    } finally {
      setPending(false);
    }
  }

  if (demo) return <p className="text-sm text-ink-muted">{DEMO_NOTE}</p>;
  return (
    <form noValidate onSubmit={onSubmit} className="grid max-w-md gap-4">
      <Field
        name="current_password"
        label="Current password"
        type="password"
        autoComplete="current-password"
        error={errors.current_password}
      />
      <Field
        name="new_password"
        label="New password"
        type="password"
        autoComplete="new-password"
        hint={`At least ${MIN_PASSWORD} characters.`}
        error={errors.new_password}
      />
      <FormProblem problem={problem} />
      <div className="flex flex-wrap items-center gap-4">
        <Button type="submit" disabled={pending}>
          {pending ? "Changing…" : "Change password"}
        </Button>
        <span role="status" className="text-sm">
          {done && <Sign kind="approved" label="Password changed. Other sessions were signed out." />}
        </span>
      </div>
    </form>
  );
}
