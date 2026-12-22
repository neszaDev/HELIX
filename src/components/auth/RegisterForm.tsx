"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";

import { Field, FormProblem } from "./fields";
import { fieldErrors, useAuthSubmit } from "./use-auth-submit";

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const MIN_PASSWORD = 12;

type Values = { full_name: string; organization_name: string; email: string; password: string };

function validate(v: Values): Partial<Values> {
  return {
    full_name: v.full_name ? undefined : "Enter your name",
    organization_name: v.organization_name ? undefined : "Enter your organisation",
    email: !v.email ? "Enter your email" : EMAIL.test(v.email) ? undefined : "Enter a valid email address",
    password:
      v.password.length >= MIN_PASSWORD ? undefined : `Use at least ${MIN_PASSWORD} characters.`,
  };
}

export function RegisterForm() {
  const { pending, problem, submit } = useAuthSubmit();
  const [errors, setErrors] = useState<Partial<Values>>({});
  const server = fieldErrors(problem);

  function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const get = (k: keyof Values) => String(form.get(k) ?? "");
    const values: Values = {
      full_name: get("full_name").trim(),
      organization_name: get("organization_name").trim(),
      email: get("email").trim(),
      password: get("password"),
    };
    const next = validate(values);
    setErrors(next);
    if (Object.values(next).every((m) => !m)) void submit("/auth/register", values);
  }

  const err = (k: keyof Values) => errors[k] ?? server[k];
  return (
    <form noValidate onSubmit={onSubmit} className="grid gap-4">
      <Field name="full_name" label="Your name" autoComplete="name" error={err("full_name")} />
      <Field
        name="organization_name"
        label="Organisation"
        autoComplete="organization"
        error={err("organization_name")}
      />
      <Field name="email" label="Email" type="email" autoComplete="username" error={err("email")} />
      <Field
        name="password"
        label="Password"
        type="password"
        autoComplete="new-password"
        hint={`At least ${MIN_PASSWORD} characters.`}
        error={err("password")}
      />
      {Object.keys(server).length === 0 && <FormProblem problem={problem} />}
      <Button type="submit" disabled={pending}>
        {pending ? "Creating workspace…" : "Create workspace"}
      </Button>
    </form>
  );
}
