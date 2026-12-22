"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";

import { Field, FormProblem } from "./fields";
import { useAuthSubmit } from "./use-auth-submit";

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function LoginForm() {
  const { pending, problem, submit } = useAuthSubmit();
  const [errors, setErrors] = useState<{ email?: string; password?: string }>({});

  function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const email = String(form.get("email") ?? "").trim();
    const password = String(form.get("password") ?? "");
    const next = {
      email: !email ? "Enter your email" : EMAIL.test(email) ? undefined : "Enter a valid email address",
      password: password ? undefined : "Enter your password",
    };
    setErrors(next);
    if (!next.email && !next.password) void submit("/auth/login", { email, password });
  }

  return (
    <form noValidate onSubmit={onSubmit} className="grid gap-4">
      <Field name="email" label="Email" type="email" autoComplete="username" error={errors.email} />
      <Field
        name="password"
        label="Password"
        type="password"
        autoComplete="current-password"
        error={errors.password}
      />
      <FormProblem problem={problem} />
      <Button type="submit" disabled={pending}>
        {pending ? "Signing in…" : "Sign in"}
      </Button>
    </form>
  );
}
