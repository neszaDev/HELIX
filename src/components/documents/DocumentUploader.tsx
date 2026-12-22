"use client";

import { useRouter } from "next/navigation";
import { useId, useState } from "react";

import { ProblemNote } from "@/components/ProblemNote";
import { Sign } from "@/components/signs/Sign";
import { api, ApiError } from "@/lib/api/client";
import { networkError } from "@/lib/api/problem";
import { cn } from "@/lib/utils";

import { plural } from "./format";
import { validateFile } from "./validate";

type Uploaded = { status: string; chunk_count: number; error_message: string | null };
type Row = {
  key: string;
  name: string;
  file: File;
  state: "queued" | "ingesting" | "ready" | "failed";
  note?: string;
  problem?: ApiError;
};

function RowSign({ row }: { row: Row }) {
  if (row.state === "queued") return <Sign kind="processing" label="Queued" />;
  if (row.state === "ingesting") return <Sign kind="running" label="Ingesting" />;
  if (row.state === "ready") return <Sign kind="ready" label={row.note} />;
  return <Sign kind="failed" />;
}

export function DocumentUploader() {
  const router = useRouter();
  const inputId = useId();
  const [rows, setRows] = useState<Row[]>([]);
  const [over, setOver] = useState(false);

  const patch = (key: string, next: Partial<Row>) =>
    setRows((rs) => rs.map((r) => (r.key === key ? { ...r, ...next } : r)));

  async function add(files: File[]) {
    if (files.length === 0) return;
    const batch = files.map((f, i): Row => {
      const problem = validateFile(f);
      return {
        key: `${Date.now()}-${i}-${f.name}`,
        name: f.name,
        file: f,
        state: problem ? "failed" : "queued",
        note: problem ?? undefined,
      };
    });
    setRows((rs) => [...batch, ...rs]);
    let changed = false;
    // One at a time: ingestion runs inside the request and the API locks the org per upload.
    for (const row of batch.filter((r) => r.state === "queued")) {
      patch(row.key, { state: "ingesting" });
      const body = new FormData();
      body.append("file", row.file);
      try {
        const doc = await api<Uploaded>("/documents", { method: "POST", body });
        changed = true;
        patch(
          row.key,
          doc.status === "READY"
            ? { state: "ready", note: `Ready · ${plural(doc.chunk_count, "chunk")}` }
            : { state: "failed", note: doc.error_message ?? "Ingestion failed." },
        );
      } catch (err) {
        const problem = err instanceof ApiError ? err : networkError();
        patch(row.key, { state: "failed", note: problem.detail, problem });
      }
    }
    if (changed) router.refresh();
  }

  return (
    <section aria-label="Upload documents" className="grid gap-3">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          void add(Array.from(e.dataTransfer.files));
        }}
        className={cn(
          "flex flex-col items-start gap-3 border border-dashed border-edge bg-surface px-5 py-5 snap sm:flex-row sm:items-center",
          over && "border-solid border-mandatory bg-wash",
        )}
      >
        <p className="text-sm">
          <span className="font-semibold">Drop PDF or TXT files here</span>
          <span className="text-ink-muted"> · up to 4 MB each, text-based PDFs only</span>
        </p>
        <label
          htmlFor={inputId}
          className="inline-flex h-11 cursor-pointer items-center bg-primary px-4 text-sm font-semibold text-primary-foreground snap hover:bg-primary/90 has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-mandatory sm:ml-auto"
        >
          Choose files
          <input
            id={inputId}
            type="file"
            multiple
            accept=".pdf,.txt,application/pdf,text/plain"
            className="sr-only"
            onChange={(e) => {
              void add(Array.from(e.currentTarget.files ?? []));
              e.currentTarget.value = "";
            }}
          />
        </label>
      </div>
      {/* Always mounted so the first status change is announced. */}
      <ul aria-live="polite" className="divide-y divide-rule border-y border-rule text-sm empty:hidden">
          {rows.map((row) => (
            <li key={row.key} className="grid gap-x-4 gap-y-0.5 py-2 sm:grid-cols-[1fr_auto]">
              <span className="truncate font-mono text-xs leading-6">{row.name}</span>
              <span className="font-semibold">
                <RowSign row={row} />
              </span>
              {row.state === "failed" &&
                (row.problem?.status === 401 ? (
                  <ProblemNote problem={row.problem} className="sm:col-span-2" />
                ) : (
                  <span className="text-prohibition sm:col-span-2">{row.note}</span>
                ))}
            </li>
          ))}
      </ul>
    </section>
  );
}
