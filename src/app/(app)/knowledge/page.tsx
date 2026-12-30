import type { Metadata } from "next";

import { DocumentTable, type Doc } from "@/components/documents/DocumentTable";
import { DocumentUploader } from "@/components/documents/DocumentUploader";
import { PageContainer } from "@/components/shell/PageContainer";
import { serverApi } from "@/lib/api/server";
import { canManageDocuments } from "@/lib/roles";
import { getSession } from "@/lib/session";

export const metadata: Metadata = { title: "Knowledge · HELIX AI" };

// shortcut: first 100 documents only, no paging control; add cursor paging when an org passes 100.
const LIMIT = 100;

export default async function KnowledgePage() {
  const [session, page] = await Promise.all([
    getSession(),
    serverApi<{ items: Doc[]; next_cursor: string | null }>(`/documents?limit=${LIMIT}`),
  ]);
  const { organization } = session;
  const canManage = canManageDocuments(session);
  const docs = page.items;
  const ready = docs.filter((d) => d.status === "READY").length;
  const processing = docs.filter((d) => d.status === "PENDING" || d.status === "PROCESSING").length;
  const failed = docs.filter((d) => d.status === "FAILED").length;

  return (
    <PageContainer className="gap-6">
      <header className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
        <h1 className="text-2xl font-bold">Documents</h1>
        <p className="text-sm text-ink-muted">
          The policies the assistant searches and cites.
          {organization.is_demo && " The demo knowledge base is read-only."}
        </p>
      </header>
      {canManage && <DocumentUploader />}
      {docs.length > 0 && (
        <dl
          aria-label="Document status summary for the current list"
          className="grid grid-cols-2 gap-x-6 gap-y-3 border-y border-rule py-4 text-sm sm:grid-cols-4"
        >
          <div>
            <dt className="text-xs text-ink-muted">Ready</dt>
            <dd className="mt-1 flex items-center gap-2 font-semibold text-safe">
              <span aria-hidden className="size-2.5 bg-safe" />{ready}
            </dd>
          </div>
          <div>
            <dt className="text-xs text-ink-muted">Processing / queued</dt>
            <dd className="mt-1 flex items-center gap-2 font-semibold text-mandatory">
              <span aria-hidden className="size-2.5 border-2 border-mandatory" />{processing}
            </dd>
          </div>
          <div>
            <dt className="text-xs text-ink-muted">Failed</dt>
            <dd className="mt-1 flex items-center gap-2 font-semibold text-prohibition">
              <span aria-hidden className="size-2.5 rounded-full bg-prohibition" />{failed}
            </dd>
          </div>
          <div>
            <dt className="text-xs text-ink-muted">Documents in view</dt>
            <dd className="mt-1 font-semibold tabular-nums">{docs.length}</dd>
          </div>
        </dl>
      )}
      {docs.length === 0 ? (
        <p className="border-y border-rule py-8 text-sm">
          {canManage
            ? "No documents yet. Upload a policy PDF to make it searchable."
            : "No documents yet. An admin can upload policy documents."}
        </p>
      ) : (
        <>
          <DocumentTable docs={docs} canManage={canManage} />
          {page.next_cursor && (
            <p className="text-xs text-ink-muted">Showing the newest {LIMIT} documents.</p>
          )}
        </>
      )}
    </PageContainer>
  );
}
