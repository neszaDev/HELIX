"use client";

import { useRouter } from "next/navigation";
import { useEffect, useLayoutEffect, useRef, useState } from "react";

import { ApprovalGate } from "@/components/agent/ApprovalGate";
import { Permit } from "@/components/agent/Permit";
import { RunSign } from "@/components/agent/RunSign";
import { isTerminal, type RunState } from "@/components/agent/run-state";
import { Sign } from "@/components/signs/Sign";
import { Sheet, SheetContent, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { api, type ApiError } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import type { Citation } from "@/lib/events";

import { ChatThread, type Message, type Notes } from "./ChatThread";
import { CitationViewer } from "./CitationViewer";
import { Composer } from "./Composer";
import { ReplayBanner, type ShowcaseRun } from "./ReplayBanner";
import { useChatRun } from "./run-context";

const SUGGESTIONS = [
  "Can a customer return opened boxes of floor tiles?",
  "Was ORD-1042 delivered in full?",
  "Raise a ticket: ORD-1042 arrived with damaged tiles",
];
const WIDE = "(min-width: 1200px)";

/** /chat: the conversation in the centre, the live permit on the right (a sheet below 1200 px). */
export function ChatWorkspace({
  convId,
  messages,
  notes,
  seed,
  children,
}: {
  convId: string | null;
  messages: Message[];
  notes: Notes;
  seed: RunState;
  /** Shown under the suggestions while the conversation is empty (recent conversations). */
  children?: React.ReactNode;
}) {
  const router = useRouter();
  const { run, busy, notice, decided, question, quotaHit, send, decide, load, replay } = useChatRun();
  // Adopt the page's stored run when the page (re)appears or refreshes, unless that run is the one
  // already live here, or the live copy is already final. A run left waiting here and decided on its
  // run page comes back with a new status. Next keeps visited pages alive in a hidden Activity, so this
  // runs on reveal too.
  // A replayed run is not stored anywhere the page can read, so it holds only in the conversation
  // it was started in; anywhere else the page's own run (perhaps awaiting approval) takes over.
  const replayHere = !!run.recordedAt && question?.convId === convId;
  const live = useRef({ busy, runId: run.runId, status: run.status, load, recorded: replayHere });
  useLayoutEffect(() => {
    live.current = { busy, runId: run.runId, status: run.status, load, recorded: replayHere };
  });
  useLayoutEffect(() => {
    const now = live.current;
    if (now.busy || now.recorded) return;
    if (now.runId !== seed.runId || (!isTerminal(now.status) && now.status !== seed.status)) now.load(seed);
  }, [seed]);
  const [fill, setFill] = useState({ text: "", n: 0 });
  const [open, setOpen] = useState(false);
  const [citation, setCitation] = useState<Citation | null>(null);
  const [createProblem, setCreateProblem] = useState<string | null>(null);
  // Replay offer: when /quota says live runs are off, or a send was refused for quota.
  const [quotaOut, setQuotaOut] = useState(false);
  const [showcase, setShowcase] = useState<ShowcaseRun[]>([]);
  useEffect(() => {
    void (async () => {
      try {
        setQuotaOut(!(await api<{ live: boolean }>("/quota")).live);
      } catch {
        // No quota reading: offer replay only after a refused send.
      }
    })();
  }, []);
  const offerReplay = quotaOut || quotaHit;
  useEffect(() => {
    if (!offerReplay) return;
    // 404 outside demo mode: no recorded runs to offer.
    void (async () => {
      try {
        setShowcase((await api<{ items: ShowcaseRun[] }>("/showcase/runs")).items);
      } catch {
        setShowcase([]);
      }
    })();
  }, [offerReplay]);

  // Below 1200 px the permit is a sheet: open it when a write starts waiting for a decision.
  const lastStatus = useRef(run.status);
  useEffect(() => {
    const was = lastStatus.current;
    lastStatus.current = run.status;
    if (run.status === "AWAITING_APPROVAL" && was !== run.status && !window.matchMedia?.(WIDE).matches) {
      setOpen(true);
    }
  }, [run.status]);

  const stored = (role: string) => messages.some((m) => m.role === role && m.agent_run_id === run.runId && run.runId);
  const showQuestion = question && (run.runId === question.after || !stored("user"));
  // The live run may belong to another conversation (sent there, then the user moved here).
  const here = question ? question.convId === convId : run.runId === seed.runId;
  const streaming = here
    ? {
        question: showQuestion ? question.text : null,
        answer: run.answer && !stored("assistant") ? run.answer : "",
        phase: busy ? (run.phase ?? "thinking") : null,
        recorded: !!run.recordedAt && !!question,
        citations: run.recordedAt ? run.citations : undefined,
        awaiting: run.status === "AWAITING_APPROVAL" ? (run.code ?? "") : null,
      }
    : null;

  async function onSend(text: string): Promise<boolean> {
    setCreateProblem(null);
    if (convId) return send(convId, text);
    let id: string;
    try {
      const conv = await api<components["schemas"]["ConversationOut"]>("/conversations", {
        method: "POST",
        json: { title: text.slice(0, 80) },
      });
      id = conv.id;
    } catch (err) {
      setCreateProblem((err as ApiError).detail);
      return false;
    }
    // The stream lives in the chat layout's provider, so it survives moving to the conversation's page.
    const accepted = await send(id, text);
    if (accepted) router.replace(`/chat/${id}`);
    return accepted;
  }

  const disabledReason = busy
    ? "Waiting for the agent"
    : run.status === "AWAITING_APPROVAL"
      ? "Decide the pending approval first"
      : null;
  const gate = run.pending ? (
    <ApprovalGate pending={run.pending} busy={busy} onDecide={(d, note) => void decide(d, note)} />
  ) : null;
  const steps = run.items.length;
  const empty = messages.length === 0 && !streaming?.question && !streaming?.answer;

  return (
    <div className="-mx-4 -my-6 grid h-[calc(100dvh-56px-64px)] md:-mx-6 md:h-[calc(100dvh-56px)] xl:-mx-8 min-[1200px]:grid-cols-[minmax(0,1fr)_380px]">
      <section aria-label="Chat" className="grid min-h-0 grid-rows-[auto_minmax(0,1fr)_auto] min-[1200px]:grid-rows-[minmax(0,1fr)_auto]">
        <h1 className="sr-only">Chat</h1>
        <div className="border-b border-rule px-4 py-2 md:px-6 xl:px-8 min-[1200px]:hidden">
          <Sheet open={open} onOpenChange={setOpen}>
            <SheetTrigger asChild>
              <button
                type="button"
                className="flex h-11 w-full items-center justify-between gap-3 text-sm font-semibold snap hover:bg-wash"
              >
                <span>
                  View permit · {steps} work item{steps === 1 ? "" : "s"}
                </span>
                {" "}
                {run.status !== "IDLE" ? <RunSign status={run.status} /> : null}
              </button>
            </SheetTrigger>
            <SheetContent
              side="bottom"
              className="h-dvh overflow-y-auto pt-10 md:h-[70dvh] min-[1200px]:hidden"
              onOpenAutoFocus={(e) => run.pending && e.preventDefault()}
            >
              <SheetTitle className="sr-only">Permit</SheetTitle>
              <Permit run={run} variant="panel">
                {gate}
              </Permit>
            </SheetContent>
          </Sheet>
        </div>
        <div className="overflow-y-auto px-4 py-6 md:px-6 xl:px-8">
          {empty ? (
            <div className="grid max-w-[72ch] grid-cols-1 gap-4">
              <p className="text-lg">Ask about a policy, an order or a product. Each step the agent takes appears in the permit.</p>
              <ul className="grid gap-2">
                {SUGGESTIONS.map((s) => (
                  <li key={s}>
                    <button
                      type="button"
                      onClick={() => setFill((f) => ({ text: s, n: f.n + 1 }))}
                      className="min-h-11 w-full border border-rule bg-surface px-4 py-2 text-left snap hover:border-ink"
                    >
                      {s}
                    </button>
                  </li>
                ))}
              </ul>
              {children}
            </div>
          ) : (
            <ChatThread messages={messages} notes={notes} live={streaming} onOpen={setCitation} />
          )}
          {offerReplay && showcase.length > 0 ? (
            <div className="mt-6">
              <ReplayBanner runs={showcase} disabled={busy || run.status === "AWAITING_APPROVAL"} onReplay={(r) => void replay(r.id, r.input, convId)} />
            </div>
          ) : null}
          {decided ? (
            <p className="mt-4 max-w-[72ch] border-y border-rule py-2 text-sm font-semibold">Already decided: {decided}</p>
          ) : null}
          {notice || createProblem ? (
            <p className="mt-4 flex max-w-[72ch] items-start gap-2 border-y border-rule py-2 text-sm">
              <Sign kind={notice?.startsWith("Connection lost") ? "running" : "failed"} label={notice ?? createProblem ?? ""} />
            </p>
          ) : null}
        </div>
        <div className="border-t border-rule bg-ground px-4 pt-3 pb-2 md:px-6 xl:px-8">
          <Composer key={fill.n} initial={fill.text || undefined} disabledReason={disabledReason} onSend={onSend} draftKey={`draft:${convId ?? "new"}`} />
        </div>
      </section>
      <aside aria-label="Permit" className="hidden min-h-0 overflow-y-auto border-l border-rule bg-surface min-[1200px]:block">
        <Permit run={run} variant="panel">
          {gate}
        </Permit>
      </aside>
      <CitationViewer citation={citation} onClose={() => setCitation(null)} />
    </div>
  );
}
