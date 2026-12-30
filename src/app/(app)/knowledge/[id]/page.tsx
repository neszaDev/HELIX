import { ArrowLeft, Download } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { ChunkList } from "@/components/documents/ChunkList";
import { STATUS } from "@/components/documents/DocumentTable";
import { formatBytes, formatDate } from "@/components/documents/format";
import { Sign } from "@/components/signs/Sign";
import { PageContainer } from "@/components/shell/PageContainer";
import type { components } from "@/lib/api/schema";
import { ApiError } from "@/lib/api/problem";
import { serverApi } from "@/lib/api/server";
import { cn } from "@/lib/utils";

export const metadata: Metadata = { title: "Document · HELIX AI" };

type Detail = components["schemas"]["DocumentDetail"];
type Chunk = components["schemas"]["ChunkOut"];

async function load<T>(path: string): Promise<T> {
  try {
    return await serverApi<T>(path);
  } catch (err) {
    // A foreign org's ID is a 404 by design; a malformed ID is a 422. Both mean "no such document".
    if (err instanceof ApiError && (err.status === 404 || err.status === 422)) notFound();
    throw err;
  }
}

export default async function DocumentPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ page?: string }>;
}) {
  const { id } = await params;
  const raw = (await searchParams).page;
  const page = raw && /^\d+$/.test(raw) ? Number(raw) : undefined;
  const [doc, chunks] = await Promise.all([
    load<Detail>(`/documents/${encodeURIComponent(id)}`),
    load<Chunk[]>(`/documents/${encodeURIComponent(id)}/chunks${page ? `?page=${page}` : ""}`),
  ]);
  const status = STATUS[doc.status] ?? STATUS.PENDING;
  const pages = Array.from({ length: doc.page_count ?? 0 }, (_, i) => i + 1);
  const tab = (active: boolean) =>
    cn(
      "inline-flex h-11 min-w-11 items-center justify-center px-3 font-mono text-xs snap",
      active ? "bg-ink font-bold text-surface" : "text-ink hover:bg-wash",
    );

  return (
    <PageContainer className="gap-8">
      <Link href="/knowledge" className="inline-flex w-fit items-center gap-1 text-sm text-mandatory hover:underline">
        <ArrowLeft className="size-4" aria-hidden /> Documents
      </Link>
      <header className="grid gap-4 border-b border-rule pb-6">
        <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
          <span className="font-mono text-sm font-bold">{doc.code}</span>
          <h1 className="min-w-0 text-2xl font-bold break-words">{doc.filename}</h1>
        </div>
        <dl className="flex flex-wrap items-end gap-x-10 gap-y-4 text-sm">
          <div>
            <dt className="text-xs text-ink-muted">Status</dt>
            <dd className="font-semibold">
              <Sign kind={status.kind} label={status.label} />
            </dd>
          </div>
          <div>
            <dt className="text-xs text-ink-muted">Pages</dt>
            <dd className="tabular text-4xl leading-tight font-bold">{doc.page_count ?? "–"}</dd>
          </div>
          <div>
            <dt className="text-xs text-ink-muted">Chunks</dt>
            <dd className="tabular text-4xl leading-tight font-bold">{doc.chunk_count}</dd>
          </div>
          <div>
            <dt className="text-xs text-ink-muted">Size</dt>
            <dd className="tabular text-4xl leading-tight font-bold">{formatBytes(doc.size_bytes)}</dd>
          </div>
          <div>
            <dt className="text-xs text-ink-muted">Added</dt>
            <dd className="leading-tight font-semibold">{formatDate(doc.created_at)}</dd>
          </div>
        </dl>
        {doc.status === "FAILED" && doc.error_message && (
          <p role="alert" className="text-sm">
            <Sign kind="failed" label={doc.error_message} />
          </p>
        )}
        <a
          href={`/api/v1/documents/${doc.id}/file`}
          className="inline-flex w-fit items-center gap-2 text-sm font-semibold text-mandatory hover:underline"
        >
          <Download className="size-4" aria-hidden /> Download original
        </a>
      </header>
      <section aria-labelledby="chunks-heading" className="grid gap-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 id="chunks-heading" className="text-lg font-bold">
            Chunks <span className="font-normal text-ink-muted">· {chunks.length} shown</span>
          </h2>
          {pages.length > 1 && (
            <nav aria-label="Filter by page" className="flex flex-wrap gap-1">
              <Link href={`/knowledge/${doc.id}`} aria-current={page ? undefined : "page"} className={tab(!page)}>
                All
              </Link>
              {pages.map((p) => (
                <Link
                  key={p}
                  href={`/knowledge/${doc.id}?page=${p}`}
                  aria-current={page === p ? "page" : undefined}
                  className={tab(page === p)}
                >
                  p.{p}
                </Link>
              ))}
            </nav>
          )}
        </div>
        {chunks.length === 0 ? (
          <p className="border-y border-rule py-8 text-sm">
            {page ? `No chunks on page ${page}.` : "No chunks yet. They appear once ingestion finishes."}
          </p>
        ) : (
          <ChunkList code={doc.code} chunks={chunks} />
        )}
      </section>
    </PageContainer>
  );
}
