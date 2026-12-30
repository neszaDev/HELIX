import type { Metadata } from "next";

import { type AiConfig, AiSettings } from "@/components/settings/AiSettings";
import { PasswordForm } from "@/components/settings/PasswordForm";
import { ProfileForm } from "@/components/settings/ProfileForm";
import { PageContainer } from "@/components/shell/PageContainer";
import { serverApi } from "@/lib/api/server";
import { getSession } from "@/lib/session";

export const metadata: Metadata = { title: "Settings · HELIX AI" };

const H2 = "text-base font-bold";

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="grid gap-4 border-t border-rule pt-4">
      <h2 className={H2}>{title}</h2>
      {children}
    </section>
  );
}

export default async function SettingsPage() {
  const { user, organization } = await getSession();
  const admin = user.role === "ADMIN";
  const demo = user.is_demo || organization.is_demo;
  const ai = admin ? await serverApi<AiConfig>("/settings/ai") : null;
  return (
    <PageContainer className="max-w-3xl gap-8">
      <header className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
        <h1 className="text-2xl font-bold">Settings</h1>
        <p className="text-sm text-ink-muted">Your account{admin ? " and how the agent is configured" : ""}.</p>
      </header>
      <Section title="1 Profile">
        <ProfileForm user={user} demo={demo} />
      </Section>
      <Section title="2 Password">
        <PasswordForm demo={demo} />
      </Section>
      {ai && (
        <Section title="3 AI">
          <AiSettings config={ai} />
        </Section>
      )}
    </PageContainer>
  );
}
