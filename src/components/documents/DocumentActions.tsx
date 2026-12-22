"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { api, ApiError } from "@/lib/api/client";
import { networkError } from "@/lib/api/problem";

import { plural } from "./format";

type Props = { id: string; filename: string; status: string; chunks: number };

export function DocumentActions({ id, filename, status, chunks }: Props) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function run(path: string, method: "POST" | "DELETE") {
    setBusy(true);
    setProblem(null);
    try {
      await api(path, { method });
      setOpen(false);
      router.refresh();
    } catch (err) {
      setProblem((err instanceof ApiError ? err : networkError()).detail);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex items-center justify-end gap-1">
      {status === "FAILED" && (
        <Button
          variant="ghost"
          size="sm"
          disabled={busy}
          aria-label={`Retry ${filename}`}
          onClick={() => run(`/documents/${id}/retry`, "POST")}
        >
          Retry
        </Button>
      )}
      <AlertDialog
        open={open}
        onOpenChange={(o) => {
          setOpen(o);
          setProblem(null);
        }}
      >
        <AlertDialogTrigger asChild>
          <Button variant="ghost" size="sm" aria-label={`Delete ${filename}`} className="text-prohibition">
            Delete
          </Button>
        </AlertDialogTrigger>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete {filename}?</AlertDialogTitle>
            <AlertDialogDescription>
              Its {plural(chunks, "chunk")} leave search results and answers stop citing it. This
              can&apos;t be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          {problem && (
            <p role="alert" className="text-sm font-semibold text-prohibition">
              {problem}
            </p>
          )}
          <AlertDialogFooter>
            <AlertDialogCancel disabled={busy}>Keep it</AlertDialogCancel>
            <Button variant="destructive" disabled={busy} onClick={() => run(`/documents/${id}`, "DELETE")}>
              Delete document
            </Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
      {problem && !open && (
        <p role="alert" className="text-xs font-semibold text-prohibition">
          {problem}
        </p>
      )}
    </div>
  );
}
