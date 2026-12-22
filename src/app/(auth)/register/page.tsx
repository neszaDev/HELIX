import type { Metadata } from "next";
import Link from "next/link";

import { RegisterForm } from "@/components/auth/RegisterForm";

export const metadata: Metadata = { title: "Create a workspace · HELIX AI" };

export default function RegisterPage() {
  return (
    <section aria-labelledby="register-heading" className="grid gap-5">
      <h2 id="register-heading" className="text-2xl font-bold">
        Create a workspace
      </h2>
      <p className="-mt-2 text-sm text-ink-muted">You become the admin of a new organisation.</p>
      <RegisterForm />
      <p className="text-sm text-ink-muted">
        Already have an account?{" "}
        <Link href="/login" className="font-semibold text-mandatory underline underline-offset-4">
          Sign in
        </Link>
      </p>
    </section>
  );
}
