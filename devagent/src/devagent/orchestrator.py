"""The loop (AD-02, ARCHITECTURE §5). Python decides every transition, limit and verdict.

Each handler is idempotent and returns the next state; `Halt` stops the task with a reason.
Progress is persisted in SQLite before a handler returns, so a crash repeats at most the
current step (see recovery.py).
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from devagent.config import Config
from devagent.faults import fault_point
from devagent.policy import Tier, classify, diff_class, diff_gate
from devagent.redact import redact, redact_json_text
from devagent.roles import validate
from devagent.runtime.base import Assignment, Runtime, SessionResult, SessionStatus
from devagent.sandbox import DockerSandbox
from devagent.states import HALTED, TERMINAL, TRANSITIONS, State
from devagent.store import Store, now
from devagent.tasks import planner_context
from devagent.verify import Executor, GateResult, met, run_gates
from devagent.workspace import GitError, Workspace, Workspaces

S = State
_TASK_STATES = {
    S.PLAN,
    S.APPROVAL_CHECK,
    S.AWAITING_APPROVAL,
    S.CREATE_WORKSPACE,
    S.IMPLEMENT,
    S.VERIFY,
    S.FIX,
    S.REVIEW,
    S.RECORD,
    S.COMMIT,
}


class Halt(Exception):
    """Control-flow signal: stop the current task in `state` with `reason`."""

    def __init__(self, state: State, reason: str, resume_state: State | None = None) -> None:
        super().__init__(reason)
        self.state, self.reason, self.resume_state = state, reason, resume_state


DIFF_CHARS = 60_000  # a larger diff is never cut: the task blocks for a human review (A3 M1)


def _tail(log_path: str | None, chars: int = 2048) -> str:
    if not log_path or not Path(log_path).is_file():
        return ""
    return redact(Path(log_path).read_text(errors="replace")[-chars:])


class Orchestrator:
    def __init__(
        self,
        store: Store,
        runtime: Runtime,
        workspaces: Workspaces,
        config: Config,
        executor: Executor | None = None,
    ) -> None:
        self.store, self.runtime, self.workspaces, self.config = store, runtime, workspaces, config
        # every gate that runs repository code goes to the container sandbox (§15)
        self.executor: Executor = executor or DockerSandbox(config)
        self._handlers: dict[State, Callable[[sqlite3.Row], tuple[State, str]]] = {
            S.ORIENT: self._orient,
            S.SELECT_TASK: self._select,
            S.PLAN: self._plan,
            S.APPROVAL_CHECK: self._approval_check,
            S.AWAITING_APPROVAL: self._awaiting,
            S.CREATE_WORKSPACE: self._create_workspace,
            S.IMPLEMENT: self._implement,
            S.VERIFY: self._verify,
            S.FIX: self._fix,
            S.REVIEW: self._review,
            S.RECORD: self._record,
            S.COMMIT: self._commit,
            S.NEXT_ITERATION: self._next,
        }

    # ---- loop ----------------------------------------------------------------------------
    def run(self, run_id: str) -> State:
        while True:
            run = self.store.get_run(run_id)
            state = State(run["state"])
            if state in TERMINAL or state in (S.BLOCKED, S.PAUSED):
                return state
            if run["stop_requested"]:
                self.store.update_run(run_id, stop_requested=0)
                if state is S.AWAITING_APPROVAL:
                    return state
                self.store.set_state(run_id, S.PAUSED, "stop requested", resume_state=state)
                return S.PAUSED
            self.store.update_run(run_id, pid=os.getpid(), heartbeat_at=now())
            resume: State | None = None
            try:
                self._check_task_timeout(run, state)
                nxt, reason = self._handlers[state](run)
            except Halt as h:
                nxt, reason, resume = h.state, h.reason, h.resume_state
            except GitError as e:  # a refused git operation halts; a human looks at it
                nxt, reason = S.BLOCKED, f"git refused in {state}: {e}"
            except Exception as e:  # never hide an internal error: the run fails loudly
                reason = f"internal error in {state}: {type(e).__name__}: {e}"
                self.store.audit(
                    "orchestrator",
                    "internal_error",
                    {"state": state, "error": reason},
                    run_id=run_id,
                    task_id=run["current_task_id"],
                )
                self._enter(run, S.FAILED, reason)
                return S.FAILED
            if nxt is state:
                if state is S.AWAITING_APPROVAL:
                    return state
                if not self.store.get_run(run_id)["stop_requested"]:
                    self._enter(run, S.FAILED, f"handler for {state} made no progress")
                    return S.FAILED
                continue
            if nxt not in TRANSITIONS[state]:  # e.g. BLOCKED from CREATE_WORKSPACE (review I6)
                reason = f"{reason} ({nxt} is not reachable from {state}; the run fails)"
                nxt = S.FAILED
            self._enter(run, nxt, reason, resume)

    def _enter(
        self, run: sqlite3.Row, nxt: State, reason: str, resume: State | None = None
    ) -> None:
        task_id, iteration_id = run["current_task_id"], run["current_iteration_id"]
        with self.store.tx():
            if task_id and nxt in (S.BLOCKED, S.FAILED):
                self.store.set_task(task_id, status=nxt.value)
                if iteration_id:
                    self.store.update_iteration(iteration_id, ended_at=now(), outcome=nxt.value)
            elif task_id and nxt is S.AWAITING_APPROVAL:
                self.store.set_task(task_id, status="AWAITING_APPROVAL")
            self.store.set_state(
                run["id"],
                nxt,
                reason,
                resume_state=(resume or State(run["state"])) if nxt is S.PAUSED else None,
            )

    def _check_task_timeout(self, run: sqlite3.Row, state: State) -> None:
        if (
            state not in _TASK_STATES
            or not run["current_iteration_id"]
            or state is S.AWAITING_APPROVAL
        ):
            return
        started = datetime.fromisoformat(
            self.store.get_iteration(run["current_iteration_id"])["started_at"]
        )
        # the clock restarts when the run leaves a human-held state (review I7)
        for detail, at in self.store.db.execute(
            "select detail_json, at from audit_events where run_id=? and kind='transition'"
            " order by id desc",
            (run["id"],),
        ):
            if json.loads(detail).get("from") in ("PAUSED", "AWAITING_APPROVAL", "BLOCKED"):
                started = max(started, datetime.fromisoformat(at))
                break
        if (datetime.now(UTC) - started).total_seconds() > self.config.limits.task_timeout_s:
            raise Halt(S.BLOCKED, f"task timeout ({self.config.limits.task_timeout_s}s) exceeded")

    # ---- helpers -------------------------------------------------------------------------
    def _task(self, run: sqlite3.Row) -> sqlite3.Row:
        return self.store.get_task(run["current_task_id"])

    def _dir(self, run: sqlite3.Row, *parts: str) -> Path:
        d = (
            self.config.state_dir
            / "artifacts"
            / str(run["id"])
            / str(run["current_task_id"] or "_run")
        )
        d = d.joinpath(*parts)
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _write_artifact(
        self, run: sqlite3.Row, attempt_id: str | None, kind: str, name: str, text: str
    ) -> Path:
        path = self._dir(run) / name
        # JSON keeps its structure; text (a patch, a report) keeps every line as it is (A3 L6)
        path.write_text(redact_json_text(text) if name.endswith(".json") else redact(text))
        self.store.add_artifact(run["id"], attempt_id, kind, path)
        return path

    def _plan_of(self, run: sqlite3.Row) -> dict[str, Any]:
        art = self.store.latest_artifact(run["id"], "plan", task_id=run["current_task_id"])
        if art is None:
            raise Halt(S.BLOCKED, "no stored plan for the current task")
        plan: dict[str, Any] = json.loads(Path(art["path"]).read_text())
        return plan

    def _workspace(self, run: sqlite3.Row) -> Workspace:
        it = self.store.get_iteration(run["current_iteration_id"])
        if not it["worktree_path"]:
            raise Halt(S.BLOCKED, "iteration has no workspace")
        return Workspace(Path(it["worktree_path"]), it["branch"], it["base_sha"])

    def _attempts(self, run: sqlite3.Row, phase: str | None = None) -> list[sqlite3.Row]:
        rows = self.store.attempts(run["current_iteration_id"])
        return [r for r in rows if phase is None or r["phase"] == phase]

    def _fixes_left(self, run: sqlite3.Row) -> int:
        return self.config.limits.fix_attempts - len(self._attempts(run, "FIX"))

    def _session(
        self,
        run: sqlite3.Row,
        role: str,
        phase: str,
        attempt_id: str,
        inputs: dict[str, Any],
        worktree: Path | None,
    ) -> dict[str, Any]:
        lim = self.config.limits
        task = self._task(run)
        retries = 0
        while True:
            if self.store.count_sessions(run["id"]) >= lim.sessions_per_run:
                raise Halt(S.BLOCKED, f"sessions_per_run limit ({lim.sessions_per_run}) reached")
            sid = self.store.start_session(attempt_id, role, self.runtime.name)
            a = Assignment(
                role,
                phase,
                task["id"],
                task["title"],
                worktree,
                lim.session_timeout_s,
                {
                    "task_key": task["id"][:8],
                    "title": task["title"],
                    "body": task["body"],
                    **inputs,
                },
            )
            try:
                res = self.runtime.run(a)
            except Exception as e:
                res = SessionResult(SessionStatus.ERROR, None, detail=f"{type(e).__name__}: {e}")
            status, detail = res.status, res.detail
            if status is SessionStatus.OK:
                errors = validate(role, res.output)
                if errors:
                    status, detail = SessionStatus.INVALID_OUTPUT, "; ".join(errors[:5])
            path = self._dir(run, "sessions") / f"{sid}.json"
            path.write_text(redact_json_text(res.transcript))
            self.store.end_session(
                sid,
                status.value,
                retries,
                res.external_session_id,
                res.usage,
                str(path),
                hashlib.sha256(path.read_bytes()).hexdigest(),
            )
            self.store.audit(
                role,
                "session",
                {"phase": phase, "status": status, "detail": detail},
                run_id=run["id"],
                task_id=task["id"],
            )
            if status is SessionStatus.OK and res.output is not None:
                return res.output
            if (
                status in (SessionStatus.ERROR, SessionStatus.INVALID_OUTPUT)
                and retries < lim.transient_retries
            ):
                retries += 1
                # a rejected resume looks like any ERROR: the retry starts a fresh session (M3)
                inputs = {k: v for k, v in inputs.items() if k != "resume_session_id"}
                continue
            if status is SessionStatus.USAGE_LIMIT:
                raise Halt(S.PAUSED, "runtime reported a usage limit", State(run["state"]))
            raise Halt(S.BLOCKED, f"{role} {phase} session {status}: {detail}".strip())

    def _gates(self, attempt_id: str, results: list[GateResult]) -> None:
        for r in results:
            self.store.record_gate(
                attempt_id,
                r.gate,
                r.command,
                r.expect,
                r.result,
                r.reason,
                r.exit_code,
                r.duration_ms,
                r.log_path,
            )

    def _developer(
        self, run: sqlite3.Row, phase: str, inputs: dict[str, Any], finish: bool = True
    ) -> str:
        ws = self._workspace(run)
        self.workspaces.guard(ws)  # a session must not start where a gate planted git metadata
        aid = self.store.start_attempt(run["current_iteration_id"], run["current_task_id"], phase)
        out = self._session(
            run,
            "developer",
            phase,
            aid,
            {"plan": self._plan_of(run), "worktree": str(ws.path), **inputs},
            ws.path,
        )
        if out.get("blocked_reason"):
            self.store.end_attempt(aid, "BLOCKED")
            raise Halt(S.BLOCKED, f"developer reports blocked: {out['blocked_reason']}")
        if finish:
            self.store.end_attempt(aid, "DONE")
        return aid

    # ---- handlers ------------------------------------------------------------------------
    def _orient(self, run: sqlite3.Row) -> tuple[State, str]:
        reaped = self.executor.reap()  # a crash can leave a gate container with the worktree
        if reaped:
            self.store.audit(
                "orchestrator", "sandbox_reaped", {"removed": reaped}, run_id=run["id"]
            )
        if not self.workspaces.repo_clean():
            raise Halt(S.BLOCKED, "main checkout has uncommitted changes to tracked files")
        if self.workspaces.rev(run["base_branch"]) is None:
            raise Halt(S.BLOCKED, f"base branch {run['base_branch']} does not exist")
        done = {r[0] for r in self.store.db.execute("select id from tasks where status='DONE'")}
        anchors = [head for tid, head in self.workspaces.audit_anchors() if tid in done]
        chain = self.store.verify_audit_chain(anchors)
        if not chain.ok:
            raise Halt(S.BLOCKED, f"audit integrity check failed: {chain.reason}")
        return S.SELECT_TASK, "oriented"

    def _select(self, run: sqlite3.Row) -> tuple[State, str]:
        iid = run["current_iteration_id"]
        if iid and self.store.get_iteration(iid)["ended_at"] is None:
            if self._task(run)["status"] == "IN_PROGRESS" and not self._attempts(run):
                # crashed after selecting, before PLAN
                return S.PLAN, f"continuing selected task {run['current_task_id'][:8]}"
        limit = self.config.limits.tasks_per_run
        if self.store.count_iterations(run["id"]) >= limit:
            return S.COMPLETED, f"task limit reached ({limit} per run)"
        task = self.store.next_pending_task()
        if task is None:
            return S.COMPLETED, "no pending tasks"
        with self.store.tx():
            iid = self.store.start_iteration(run["id"], task["id"])
            self.store.set_task(task["id"], status="IN_PROGRESS")
            self.store.update_run(run["id"], current_task_id=task["id"], current_iteration_id=iid)
        return S.PLAN, f"selected task {task['id'][:8]}"

    def _plan(self, run: sqlite3.Row) -> tuple[State, str]:
        aid = self.store.start_attempt(run["current_iteration_id"], run["current_task_id"], "PLAN")
        context = planner_context(self.workspaces, run["base_branch"], dict(self._task(run)))
        plan = self._session(run, "planner", "PLAN", aid, context, None)
        if plan.get("blocked_reason"):
            self.store.end_attempt(aid, "BLOCKED")
            raise Halt(S.BLOCKED, f"planner reports blocked: {plan['blocked_reason']}")
        self._write_artifact(
            run, aid, "plan", f"plan-{aid[:8]}.json", json.dumps(plan, indent=2, sort_keys=True)
        )
        self.store.end_attempt(aid, "DONE")
        return S.APPROVAL_CHECK, "plan ready"

    def _approval_check(self, run: sqlite3.Row) -> tuple[State, str]:
        plan = self._plan_of(run)
        tier, reasons = classify(plan)
        task_id = run["current_task_id"]
        self.store.set_task(task_id, tier=tier.value)
        if tier is Tier.NEVER:
            raise Halt(S.BLOCKED, "needs a NEVER-tier action: " + "; ".join(reasons))
        if tier is Tier.DO_FREELY:
            return S.CREATE_WORKSPACE, "tier DO_FREELY"
        latest = self.store.latest_approval(task_id)
        if latest is not None and latest["status"] == "APPROVED":
            return S.CREATE_WORKSPACE, f"approved ({latest['id'][:8]})"
        if latest is None or latest["status"] == "REJECTED":
            self.store.add_approval(
                task_id,
                "; ".join(reasons),
                "tier ASK_FIRST",
                scope=[str(f) for f in plan.get("files_to_change", [])],
            )
        return S.AWAITING_APPROVAL, "approval required: " + "; ".join(reasons)

    def _awaiting(self, run: sqlite3.Row) -> tuple[State, str]:
        latest = self.store.latest_approval(run["current_task_id"])
        if latest is None:
            return S.APPROVAL_CHECK, "no approval row; re-check"
        if latest["status"] == "APPROVED":
            return S.APPROVAL_CHECK, f"approved by {latest['decided_by']}"
        if latest["status"] == "REJECTED":
            with self.store.tx():
                self.store.set_task(run["current_task_id"], status="SKIPPED")
                self.store.update_iteration(
                    run["current_iteration_id"], ended_at=now(), outcome="SKIPPED"
                )
            return S.NEXT_ITERATION, f"rejected by {latest['decided_by']}"
        return S.AWAITING_APPROVAL, "waiting for approval"

    def _create_workspace(self, run: sqlite3.Row) -> tuple[State, str]:
        task = self._task(run)
        ws = self.workspaces.create(task["id"], task["title"], run["base_branch"])
        self.store.update_iteration(
            run["current_iteration_id"],
            branch=ws.branch,
            worktree_path=str(ws.path),
            base_sha=ws.base_sha,
        )
        if self.config.setup:
            results = run_gates(
                ws.path,
                self.config.setup,
                self._plan_of(run)["change_class"],
                "PASS",
                self._dir(run, "logs"),
                executor=self.executor,
                host_git=lambda: self.workspaces.host_git(ws),
            )
            ran = [r for r in results if r.result != "SKIPPED"]
            ok, why = met(results, "PASS")
            self.store.audit(
                "orchestrator",
                "setup",
                {"results": [(r.gate, r.result) for r in results]},
                run_id=run["id"],
                task_id=task["id"],
            )
            # a required gate that could not run is UNVERIFIED too, not a pass (review LOW)
            if not ok and (ran or any(r.required for r in results)):
                raise Halt(S.BLOCKED, f"workspace setup failed: {why}")
        return S.IMPLEMENT, f"workspace {ws.branch}"

    def _implement(self, run: sqlite3.Row) -> tuple[State, str]:
        plan = self._plan_of(run)
        tests = [t["path"] for t in plan.get("tests_to_add", [])]
        red_done = any(a["status"] == "DONE" for a in self._attempts(run, "RED"))
        if plan.get("no_test_reason"):
            self.store.audit(
                "orchestrator",
                "red_skipped",
                {"reason": plan["no_test_reason"]},
                run_id=run["id"],
                task_id=run["current_task_id"],
            )
        elif not red_done:
            if not tests:
                raise Halt(S.BLOCKED, "plan names no tests and gives no no_test_reason")
            # RED is DONE only once its gates failed as required (review I5)
            aid = self._developer(run, "RED", {"phase_rule": "write tests only"}, finish=False)
            fault_point("after_red_session")
            ws = self._workspace(run)
            # a missing test also "fails", so check the planned tests exist first (A0 M5)
            changed = {f.path for f in self.workspaces.changed_files(ws)}
            unwritten = [
                t
                for t in tests
                if t.startswith("/")
                or ".." in PurePosixPath(t).parts
                or t not in changed
                or (ws.path / t).is_symlink()
                or not (ws.path / t).is_file()
            ]
            if unwritten:
                self.store.end_attempt(aid, "BLOCKED")
                raise Halt(
                    S.BLOCKED, f"RED: planned tests not written in the worktree: {unwritten}"
                )
            results = run_gates(
                ws.path,
                self.config.red_gates,
                plan["change_class"],
                "FAIL",
                self._dir(run, "logs"),
                tests,
                executor=self.executor,
                host_git=lambda: self.workspaces.host_git(ws),
            )
            self._gates(aid, results)
            ok, why = met(results, "FAIL")
            if not ok:
                self.store.end_attempt(aid, "BLOCKED")
                raise Halt(S.BLOCKED, f"RED check failed: the new tests must fail first ({why})")
            self.store.end_attempt(aid, "DONE")
            if self.store.get_run(run["id"])["stop_requested"]:
                return S.IMPLEMENT, "RED done; stopping before GREEN"
        self._developer(run, "GREEN", {})
        return S.VERIFY, "implementation done"

    def _verify(self, run: sqlite3.Row) -> tuple[State, str]:
        plan = self._plan_of(run)
        work = [a for a in self._attempts(run) if a["phase"] in ("GREEN", "FIX")]
        if not work:
            raise Halt(S.BLOCKED, "nothing to verify: no GREEN or FIX attempt")
        ws = self._workspace(run)
        tests = [t["path"] for t in plan.get("tests_to_add", [])]
        # the diff decides which gates apply, not only the plan's claim (N1)
        change = diff_class(
            plan["change_class"], [f.path for f in self.workspaces.changed_files(ws)]
        )
        results = run_gates(
            ws.path,
            [*self.config.red_gates, *self.config.gates],
            change,
            "PASS",
            self._dir(run, "logs"),
            tests,
            executor=self.executor,
            host_git=lambda: self.workspaces.host_git(ws),
        )
        self._gates(work[-1]["id"], results)
        ok, why = met(results, "PASS")
        if ok:
            return S.REVIEW, "all required gates PASS"
        if "UNVERIFIED" in why:
            raise Halt(S.BLOCKED, f"verification incomplete: {why}")
        if self._fixes_left(run) > 0:
            return S.FIX, f"gates failed: {why}"
        raise Halt(
            S.BLOCKED,
            f"gates still failing after {self.config.limits.fix_attempts} fix attempts: {why}",
        )

    def _fix(self, run: sqlite3.Row) -> tuple[State, str]:
        attempts = self._attempts(run)
        last = attempts[-1]
        if last["phase"] == "REVIEW":
            feedback: list[dict[str, Any]] = [
                dict(r)
                for r in self.store.db.execute(
                    "select severity, file, line, summary from review_findings where attempt_id=?"
                    " and severity is not null",
                    (last["id"],),
                )
            ]
        else:
            work = [a for a in attempts if a["phase"] in ("GREEN", "FIX")][-1]
            feedback = [
                {
                    "gate": g["gate"],
                    "result": g["result"],
                    "reason": g["reason"],
                    "log_tail": Path(g["log_path"]).read_text()[-2048:]
                    if g["log_path"] and Path(g["log_path"]).exists()
                    else "",
                }
                for g in self.store.gates_for(work["id"])
                if g["result"] == "FAIL"
            ]
        inputs: dict[str, Any] = {"feedback": feedback}
        resume = self.store.db.execute(
            "select s.external_session_id from agent_sessions s join task_attempts a"
            " on a.id = s.attempt_id where a.iteration_id=? and s.role='developer'"
            " and s.status='OK' and s.external_session_id is not null"
            " order by s.started_at desc, s.rowid desc limit 1",
            (run["current_iteration_id"],),
        ).fetchone()
        if resume:  # keep the developer's context (§9); the runtime falls back to a fresh session
            inputs["resume_session_id"] = resume[0]
        self._developer(run, "FIX", inputs)
        return S.VERIFY, f"fix attempt {len(self._attempts(run, 'FIX'))}"

    def _review(self, run: sqlite3.Row) -> tuple[State, str]:
        ws = self._workspace(run)
        aid = self.store.start_attempt(
            run["current_iteration_id"], run["current_task_id"], "REVIEW"
        )
        diff = self._write_artifact(
            run, aid, "diff", f"diff-{aid[:8]}.patch", self.workspaces.diff_text(ws)
        )
        diff_text = diff.read_text(errors="replace")
        if len(diff_text) > DIFF_CHARS:
            self.store.end_attempt(aid, "BLOCKED")
            raise Halt(
                S.BLOCKED,
                f"diff too large to review inline ({len(diff_text)} > {DIFF_CHARS} characters);"
                " a human reviews it",
            )
        work = [a for a in self._attempts(run) if a["phase"] in ("GREEN", "FIX")][-1]
        red = self._attempts(run, "RED")
        gates = [
            {"gate": g["gate"], "expect": g["expect"], "result": g["result"]}
            for g in self.store.gates_for(work["id"])
        ]
        red_gates = (
            [
                {
                    "gate": g["gate"],
                    "result": g["result"],
                    "log": g["log_path"],
                    "log_tail": _tail(g["log_path"]),
                }
                for g in self.store.gates_for(red[-1]["id"])
            ]
            if red
            else []
        )
        task = self._task(run)
        # The reviewer sees the task, the diff and the evidence, never the plan.
        out = self._session(
            run,
            "reviewer",
            "REVIEW",
            aid,
            {
                "task": {"title": task["title"], "body": task["body"]},
                "diff_path": str(diff),
                # inline: the Reviewer's file tools cannot leave the worktree (A2 T3)
                "diff": diff_text,
                "gates": gates,
                "red": red_gates,
            },
            ws.path,
        )
        verdict, findings = out["verdict"], out["findings"]
        for f in findings:
            self.store.record_finding(
                aid, verdict, f["severity"], f.get("file"), f.get("line"), f["summary"]
            )
        if not findings:
            self.store.record_finding(aid, verdict, None, None, None, None)
        self.store.end_attempt(aid, "DONE")
        severities = {f["severity"] for f in findings}
        if verdict == "BLOCKED":
            raise Halt(S.BLOCKED, "reviewer verdict BLOCKED")
        must_fix = verdict == "CHANGES_REQUIRED" or bool(severities & {"CRITICAL", "HIGH"})
        if must_fix:
            if self._fixes_left(run) > 0:
                return S.FIX, "review requires changes"
            raise Halt(
                S.BLOCKED,
                "review still requires changes after "
                f"{self.config.limits.fix_attempts} fix attempts",
            )
        if "MEDIUM" in severities and self._fixes_left(run) > 0:
            return S.FIX, "review found MEDIUM issues"
        return S.RECORD, "review approved"

    def _record(self, run: sqlite3.Row) -> tuple[State, str]:
        task, plan = self._task(run), self._plan_of(run)
        work = [a for a in self._attempts(run) if a["phase"] in ("GREEN", "FIX")][-1]
        gates = self.store.gates_for(work["id"])
        deferred = list(
            self.store.db.execute(
                "select f.severity, f.file, f.summary from review_findings f join task_attempts a"
                " on f.attempt_id=a.id where a.iteration_id=? and f.severity in ('LOW','MEDIUM')",
                (run["current_iteration_id"],),
            )
        )
        lines = [f"# {task['title']}", "", f"Plan: {plan['summary']}", "", "## Gates", ""]
        lines += [
            f"- {g['gate']}: {g['result']} (expect {g['expect']})"
            + (f": {g['reason']}" if g["result"] != "PASS" and g["reason"] else "")
            for g in gates
        ]
        lines += ["", "## Deferred findings", ""]
        lines += [f"- {d['severity']} {d['file'] or ''}: {d['summary']}" for d in deferred] or [
            "- none"
        ]
        self._write_artifact(run, work["id"], "report", "report.md", "\n".join(lines) + "\n")
        self._record_docs(run, task, plan, gates, deferred)
        fault_point("after_record")
        return S.COMMIT, "recorded"

    def _record_docs(
        self,
        run: sqlite3.Row,
        task: sqlite3.Row,
        plan: dict[str, Any],
        gates: list[sqlite3.Row],
        deferred: list[sqlite3.Row],
    ) -> None:
        """PROGRESS entry and wiki log entry in the worktree (D11, A1). Idempotent per task.

        Model-written text is redacted and flattened to one line, so it cannot add headings
        or checklist items (A1 review 9); a symlinked target is refused (A1 review 3).
        """
        ws = self._workspace(run)
        marker = f"devagent task {task['id'][:8]}"
        day = now()[:10]

        def line(text: object) -> str:
            return redact(" ".join(str(text or "").split()))

        title = line(task["title"])
        source = line(" ".join(x for x in (task["source"], task["source_ref"]) if x))
        entry = [
            f"## {day} · agent: {title} ({marker}, branch `{ws.branch}`)",
            "",
            f"- Plan: {line(plan['summary'])}",
            f"- Source: {source}",
            f"- Gates (devagent run {run['id'][:8]}): "
            + "; ".join(f"{g['gate']} {g['result']} (expect {g['expect']})" for g in gates),
            "- Review: approved by the independent reviewer session.",
            "- Deferred findings: "
            + ("; ".join(f"{d['severity']} {line(d['summary'])}" for d in deferred) or "none"),
            f"- Evidence: `.devagent/artifacts/{run['id']}/` (state.db run {run['id'][:8]}).",
            "",
            "",
        ]
        missing = []
        progress = self._record_target(ws, "docs/PROGRESS.md")
        if progress is None:
            missing.append("docs/PROGRESS.md")
        elif marker not in (text := progress.read_text()):
            block = "\n".join(entry)
            i = text.find("\n## Definition of Done")
            text = (
                text[: i + 1] + block + text[i + 1 :]
                if i >= 0
                else text.rstrip("\n") + "\n\n" + block.rstrip("\n") + "\n"
            )
            progress.write_text(text)
        log = self._record_target(ws, "wiki/log.md")
        if log is None:
            missing.append("wiki/log.md")
        elif marker not in (text := log.read_text()):
            log.write_text(
                text.rstrip("\n") + f"\n\n## [{day}] ingest | agent task {title} ({marker})\n"
                f"Recorded by devagent run {run['id'][:8]} on `{ws.branch}`; evidence in"
                " `docs/PROGRESS.md`.\n"
            )
        if missing:
            self.store.audit(
                "orchestrator",
                "record_skipped",
                {"missing": missing},
                run_id=run["id"],
                task_id=task["id"],
            )

    @staticmethod
    def _record_target(ws: Workspace, rel: str) -> Path | None:
        root = ws.path.resolve()
        path = ws.path / rel
        chain = [path, *[p for p in path.parents if p.is_relative_to(ws.path) and p != ws.path]]
        if any(p.is_symlink() for p in chain) or not path.resolve().is_relative_to(root):
            raise Halt(S.BLOCKED, f"RECORD refuses {rel}: it is or passes through a symlink")
        return path if path.is_file() else None

    def _commit(self, run: sqlite3.Row) -> tuple[State, str]:
        ws = self._workspace(run)
        task = self._task(run)
        st = self.workspaces.inspect(ws, task["id"])
        ahead = st.extra_commits + (1 if st.trailer_sha else 0)
        if ahead and not self._is_our_commit(ws, task["id"], st):
            # made by code the gates ran, not by this orchestrator (reviews A0 I3, A1 1)
            raise Halt(S.BLOCKED, f"{ahead} commit(s) on {ws.branch} not made by the orchestrator")
        violations = diff_gate(
            self.workspaces.changed_files(ws), self.store.approved_scope(task["id"])
        )
        if violations:
            for v in violations:
                self.store.audit(
                    "orchestrator",
                    "policy_deny",
                    {"path": v.path, "tier": v.tier, "reason": v.reason},
                    run_id=run["id"],
                    task_id=task["id"],
                )
            raise Halt(
                S.BLOCKED, "diff gate: " + "; ".join(f"{v.path}: {v.reason}" for v in violations)
            )
        try:
            if ahead:
                sha = str(st.trailer_sha)  # crash after our own commit: advance without a new one
            else:
                tree = self.workspaces.staged_tree(ws)
                self.store.audit(
                    "orchestrator",
                    "commit_intent",
                    {"tree": tree, "branch": ws.branch},
                    run_id=run["id"],
                    task_id=task["id"],
                )
                sha = self.workspaces.commit(
                    ws, f"agent: {task['title']}", task["id"], self.store.audit_head()
                )
                if self.workspaces.commit_facts(sha) != ([ws.base_sha], tree):
                    raise Halt(S.BLOCKED, f"commit {sha[:10]} does not hold the staged tree")
        except GitError as e:
            raise Halt(S.BLOCKED, f"commit refused: {e}") from e
        fault_point("after_commit")
        work = [a for a in self._attempts(run) if a["phase"] in ("GREEN", "FIX")][-1]
        with self.store.tx():
            self.store.end_attempt(work["id"], "DONE", head_sha=sha)
            self.store.set_task(task["id"], status="DONE")
            self.store.update_iteration(run["current_iteration_id"], ended_at=now(), outcome="DONE")
            self.store.audit(
                "orchestrator",
                "commit",
                {"sha": sha, "branch": ws.branch},
                run_id=run["id"],
                task_id=task["id"],
            )
        return S.NEXT_ITERATION, f"committed {sha[:10]} on {ws.branch}"

    def _is_our_commit(self, ws: Workspace, task_id: str, st: Any) -> bool:
        """One clean commit on base whose tree is the one recorded before committing."""
        if not st.trailer_sha or st.extra_commits or st.dirty:
            return False
        row = self.store.db.execute(
            "select detail_json from audit_events where task_id=? and kind='commit_intent'"
            " order by id desc limit 1",
            (task_id,),
        ).fetchone()
        if row is None:
            return False
        return self.workspaces.commit_facts(st.trailer_sha) == (
            [ws.base_sha],
            json.loads(row[0])["tree"],
        )

    def _next(self, run: sqlite3.Row) -> tuple[State, str]:
        self.store.update_run(run["id"], current_task_id=None, current_iteration_id=None)
        return S.SELECT_TASK, "next task"


__all__ = ["HALTED", "Halt", "Orchestrator"]
