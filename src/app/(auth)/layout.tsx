import { SystemStatus } from "@/components/auth/SystemStatus";

export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <main className="mx-auto grid min-h-dvh max-w-5xl gap-12 px-6 py-12 md:grid-cols-[1fr_400px] md:items-center md:gap-20">
      <div className="max-w-md">
        <h1 className="text-5xl font-bold tracking-tight">HELIX AI</h1>
        <p className="mt-4 text-lg text-ink-muted">
          Answers from your policy documents with a cited source for every claim. Every write
          waits for a human sign-off.
        </p>
        <div className="mt-10 hidden md:block">
          <SystemStatus />
        </div>
      </div>
      <div className="grid gap-10">
        {children}
        <div className="md:hidden">
          <SystemStatus />
        </div>
      </div>
    </main>
  );
}
