"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { api, ApiError } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import type { Citation } from "@/lib/events";
import { cn } from "@/lib/utils";

type Chunk = components["schemas"]["ChunkOut"];

function Passages({ citation }: { citation: Citation }) {
  const [chunks, setChunks] = useState<Chunk[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const cited = useRef<HTMLLIElement>(null);

  useEffect(() => {
    let live = true;
    const page = citation.page ? `?page=${citation.page}` : "";
    api<Chunk[]>(`/documents/${citation.document_id}/chunks${page}`).then(
      (c) => live && setChunks(c),
      (e: ApiError) => live && setProblem(e.status === 404 ? "This document was deleted." : e.detail),
    );
    return () => {
      live = false;
    };
  }, [citation]);
  useEffect(() => {
    // Block body: scrollIntoView now returns a Promise, and an effect may only return a cleanup.
    void cited.current?.scrollIntoView?.({ block: "center" });
  }, [chunks]);

  if (problem) return <p className="px-4 text-sm">{problem}</p>;
  if (!chunks) {
    return (
      <div aria-busy="true" aria-label="Loading the passage" className="grid gap-3 px-4">
        <Skeleton className="h-4 w-3/4" />
        <Skeleton className="h-24 w-full" />
      </div>
    );
  }
  const hit = chunks.find((c) => c.id === citation.chunk_id);
  return (
    <>
      <ol className="grid flex-1 content-start gap-1 overflow-y-auto px-4">
        {chunks.map((c) => {
          const isCited = c.id === citation.chunk_id;
          return (
            <li
              key={c.id}
              ref={isCited ? cited : undefined}
              tabIndex={isCited ? -1 : undefined}
              className={cn("grid gap-1 px-3 py-3 text-sm", isCited ? "border-y-2 border-mandatory bg-wash" : "text-ink-muted")}
            >
              <span className="font-mono text-xs">
                #{c.chunk_index + 1}
                {isCited ? <strong className="ml-2 font-sans text-ink">Cited passage</strong> : null}
              </span>
              <p className="whitespace-pre-wrap">{c.content}</p>
            </li>
          );
        })}
      </ol>
      {hit ? (
        <Link
          href={`/knowledge/${citation.document_id}${citation.page ? `?page=${citation.page}` : ""}#p${citation.page ?? 0}-c${hit.chunk_index}`}
          className="mx-4 mb-4 inline-flex h-11 items-center text-sm text-mandatory underline underline-offset-4"
        >
          Open {citation.code} in Knowledge
        </Link>
      ) : null}
    </>
  );
}

/** Opens the exact passage behind a citation code, with the cited chunk marked. */
export function CitationViewer({ citation, onClose }: { citation: Citation | null; onClose: () => void }) {
  // Controlled sheet without a Radix Trigger: remember the code button and give focus back to it.
  const opener = useRef<HTMLElement | null>(null);
  return (
    <Sheet open={!!citation} onOpenChange={(open) => !open && onClose()}>
      <SheetContent
        side="right"
        className="w-full gap-3 sm:max-w-[480px]"
        onOpenAutoFocus={() => {
          opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
        }}
        onCloseAutoFocus={(e) => {
          e.preventDefault();
          opener.current?.focus();
        }}
      >
        {citation ? (
          <>
            <SheetHeader className="pr-14">
              <SheetTitle className="font-mono">{citation.code}</SheetTitle>
              <SheetDescription>{citation.filename}</SheetDescription>
            </SheetHeader>
            <Passages key={citation.chunk_id} citation={citation} />
          </>
        ) : null}
      </SheetContent>
    </Sheet>
  );
}
