import type { Metadata } from "next";
import Link from "next/link";

import { DemoButtons } from "@/components/auth/DemoButtons";
import { LoginForm } from "@/components/auth/LoginForm";

export const metadata: Metadata = { title: "Sign in · HELIX AI" };

export default function LoginPage() {
  return (
    <>
      <section aria-labelledby="signin-heading" className="grid gap-5">
        <h2 id="signin-heading" className="text-2xl font-bold">
          Sign in
        </h2>
        <LoginForm />
        <p className="text-sm text-ink-muted">
          New here?{" "}
          <Link href="/register" className="font-semibold text-mandatory underline underline-offset-4">
            Create a workspace
          </Link>
        </p>
      </section>
      <div className="border-t border-rule pt-8">
        <DemoButtons />
      </div>
    </>
  );
}
