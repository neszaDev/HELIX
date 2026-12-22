"use client";

import { Button } from "@/components/ui/button";

import { FormProblem } from "./fields";
import { useAuthSubmit } from "./use-auth-submit";

export function DemoButtons() {
  const { pending, problem, submit } = useAuthSubmit();
  return (
    <section aria-labelledby="demo-heading" className="grid gap-3">
      <h2 id="demo-heading" className="text-sm font-semibold">
        Try the demo
      </h2>
      <p className="text-sm text-ink-muted">
        A seeded workspace with policy documents and orders. Uploads are off in the demo.
      </p>
      <div className="grid grid-cols-2 gap-3">
        <Button variant="outline" disabled={pending} onClick={() => submit("/auth/demo", { role: "EMPLOYEE" })}>
          Demo employee
        </Button>
        <Button variant="outline" disabled={pending} onClick={() => submit("/auth/demo", { role: "ADMIN" })}>
          Demo admin
        </Button>
      </div>
      <FormProblem problem={problem} />
    </section>
  );
}
