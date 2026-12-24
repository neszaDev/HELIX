"""SQLite runtime state (AD-05, ARCHITECTURE §6). Operational state only, never requirements.

The audit log is append-only at the application layer (no update/delete path here, plus
triggers) and hash-chained so that edits made outside the application are detectable.
SQLite itself is not immutable.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from devagent.faults import fault_point
from devagent.redact import redact, redact_obj
from devagent.states import TRANSITIONS, InvalidTransition, State

GENESIS = "0" * 64

_SCHEMA = """
CREATE TABLE agent_runs (
  id TEXT PRIMARY KEY, state TEXT NOT NULL, resume_state TEXT,
  base_branch TEXT NOT NULL, runtime TEXT NOT NULL CHECK (runtime IN ('mock','claude')),
  config_json TEXT NOT NULL,
  pid INTEGER, heartbeat_at TEXT, stop_requested INTEGER NOT NULL DEFAULT 0,
  halt_reason TEXT, current_task_id TEXT, current_iteration_id TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE tasks (
  id TEXT PRIMARY KEY, source TEXT NOT NULL, source_ref TEXT, title TEXT NOT NULL,
  body TEXT NOT NULL, status TEXT NOT NULL,
  tier TEXT CHECK (tier IN ('DO_FREELY','ASK_FIRST','NEVER')),
  priority INTEGER NOT NULL DEFAULT 100, dedupe_key TEXT UNIQUE,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE iterations (
  id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES agent_runs(id),
  seq INTEGER NOT NULL, task_id TEXT REFERENCES tasks(id),
  branch TEXT, worktree_path TEXT, base_sha TEXT,
  started_at TEXT NOT NULL, ended_at TEXT, outcome TEXT, UNIQUE (run_id, seq));
CREATE TABLE task_attempts (
  id TEXT PRIMARY KEY, iteration_id TEXT NOT NULL REFERENCES iterations(id),
  task_id TEXT NOT NULL REFERENCES tasks(id), n INTEGER NOT NULL, phase TEXT NOT NULL,
  branch TEXT, worktree_path TEXT, base_sha TEXT, head_sha TEXT,
  status TEXT NOT NULL, started_at TEXT NOT NULL, ended_at TEXT);
CREATE TABLE agent_sessions (
  id TEXT PRIMARY KEY, attempt_id TEXT NOT NULL REFERENCES task_attempts(id),
  role TEXT NOT NULL CHECK (role IN ('planner','developer','qa','reviewer')),
  runtime TEXT NOT NULL, external_session_id TEXT, status TEXT NOT NULL,
  retries INTEGER NOT NULL DEFAULT 0, exit_code INTEGER,
  input_tokens INTEGER, output_tokens INTEGER, reported_cost_usd REAL,
  transcript_path TEXT, transcript_sha256 TEXT, started_at TEXT NOT NULL, ended_at TEXT);
CREATE TABLE approvals (
  id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id),
  action TEXT NOT NULL, reason TEXT NOT NULL, scope_json TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL CHECK (status IN ('PENDING','APPROVED','REJECTED')),
  decided_by TEXT, decided_at TEXT, note TEXT, created_at TEXT NOT NULL);
CREATE TABLE verification_runs (
  id TEXT PRIMARY KEY, attempt_id TEXT NOT NULL REFERENCES task_attempts(id),
  gate TEXT NOT NULL, command TEXT NOT NULL,
  expect TEXT NOT NULL CHECK (expect IN ('PASS','FAIL')),
  result TEXT NOT NULL CHECK (result IN ('PASS','FAIL','SKIPPED','UNVERIFIED')),
  reason TEXT, exit_code INTEGER, duration_ms INTEGER, log_path TEXT, started_at TEXT NOT NULL);
CREATE TABLE review_findings (
  id TEXT PRIMARY KEY, attempt_id TEXT NOT NULL REFERENCES task_attempts(id),
  verdict TEXT NOT NULL CHECK (verdict IN ('APPROVED','CHANGES_REQUIRED','BLOCKED')),
  severity TEXT CHECK (severity IN ('CRITICAL','HIGH','MEDIUM','LOW')),
  file TEXT, line INTEGER, summary TEXT, resolved_in_attempt TEXT, created_at TEXT NOT NULL);
CREATE TABLE artifacts (
  id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES agent_runs(id),
  attempt_id TEXT REFERENCES task_attempts(id), kind TEXT NOT NULL,
  path TEXT NOT NULL, sha256 TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE audit_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, task_id TEXT,
  actor TEXT NOT NULL, kind TEXT NOT NULL, detail_json TEXT NOT NULL, at TEXT NOT NULL,
  prev_hash TEXT NOT NULL, hash TEXT NOT NULL);
CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit_events
  BEGIN SELECT RAISE(ABORT, 'audit_events is append-only'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit_events
  BEGIN SELECT RAISE(ABORT, 'audit_events is append-only'); END;
"""


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def new_id() -> str:
    return str(uuid.uuid4())


def _chain_hash(
    prev: str,
    run_id: str | None,
    task_id: str | None,
    actor: str,
    kind: str,
    detail_json: str,
    at: str,
) -> str:
    parts = [prev, run_id or "", task_id or "", actor, kind, detail_json, at]
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


@dataclass(frozen=True)
class AuditCheck:
    ok: bool
    rows: int
    bad_id: int | None = None
    reason: str = ""


_RUN_COLS = {
    "pid",
    "heartbeat_at",
    "stop_requested",
    "halt_reason",
    "current_task_id",
    "current_iteration_id",
}
_ITER_COLS = {"branch", "worktree_path", "base_sha", "ended_at", "outcome"}
_TASK_COLS = {"status", "tier"}


class Store:
    def __init__(self, db: sqlite3.Connection) -> None:
        self.db = db
        self._depth = 0

    @classmethod
    def open(cls, path: Path) -> Store:
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(path, isolation_level=None, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=10000")
        store = cls(db)
        if db.execute("PRAGMA user_version").fetchone()[0] == 0:
            with store.tx():
                for stmt in _split(_SCHEMA):
                    db.execute(stmt)
                db.execute("PRAGMA user_version=1")
        return store

    def close(self) -> None:
        self.db.close()

    @contextmanager
    def tx(self) -> Iterator[None]:
        if self._depth:
            self._depth += 1
            try:
                yield
            finally:
                self._depth -= 1
            return
        self.db.execute("BEGIN IMMEDIATE")
        self._depth = 1
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        else:
            self.db.execute("COMMIT")
        finally:
            self._depth = 0

    # ---- audit -------------------------------------------------------------------------
    def audit(
        self,
        actor: str,
        kind: str,
        detail: dict[str, Any],
        run_id: str | None = None,
        task_id: str | None = None,
    ) -> str:
        detail_json = json.dumps(
            redact_obj(json.loads(json.dumps(detail, default=str))), sort_keys=True
        )
        with self.tx():
            prev = self.audit_head()
            at = now()
            h = _chain_hash(prev, run_id, task_id, actor, kind, detail_json, at)
            self.db.execute(
                "insert into audit_events (run_id, task_id, actor, kind, detail_json, at,"
                " prev_hash, hash) values (?,?,?,?,?,?,?,?)",
                (run_id, task_id, actor, kind, detail_json, at, prev, h),
            )
        return h

    def audit_head(self) -> str:
        row = self.db.execute("select hash from audit_events order by id desc limit 1").fetchone()
        return str(row[0]) if row else GENESIS

    def verify_audit_chain(self, anchors: Iterable[str] = ()) -> AuditCheck:
        prev = GENESIS
        seen: set[str] = set()
        n = 0
        for r in self.db.execute("select * from audit_events order by id"):
            n += 1
            expect = _chain_hash(
                prev, r["run_id"], r["task_id"], r["actor"], r["kind"], r["detail_json"], r["at"]
            )
            if r["prev_hash"] != prev or r["hash"] != expect:
                return AuditCheck(False, n, r["id"], f"chain broken at audit row {r['id']}")
            prev = r["hash"]
            seen.add(prev)
        missing = [a for a in anchors if a != GENESIS and a not in seen]
        if missing:
            return AuditCheck(False, n, None, f"anchor not in chain: {missing[0][:12]}")
        return AuditCheck(True, n)

    # ---- runs --------------------------------------------------------------------------
    def create_run(self, base_branch: str, runtime: str, config: dict[str, Any]) -> str:
        rid = new_id()
        t = now()
        with self.tx():
            self.db.execute(
                "insert into agent_runs (id, state, base_branch, runtime, config_json,"
                " created_at, updated_at) values (?,?,?,?,?,?,?)",
                (rid, State.IDLE, base_branch, runtime, json.dumps(config, sort_keys=True), t, t),
            )
            self.audit(
                "orchestrator", "run_created", {"runtime": runtime, "base": base_branch}, run_id=rid
            )
        return rid

    def get_run(self, run_id: str) -> sqlite3.Row:
        row = self.db.execute("select * from agent_runs where id=?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(run_id)
        return row  # type: ignore[no-any-return]

    def latest_run(self) -> sqlite3.Row | None:
        return self.db.execute(  # type: ignore[no-any-return]
            "select * from agent_runs order by created_at desc limit 1"
        ).fetchone()

    def set_state(
        self,
        run_id: str,
        to: State,
        reason: str = "",
        resume_state: State | None = None,
        actor: str = "orchestrator",
    ) -> None:
        with self.tx():
            cur = State(self.get_run(run_id)["state"])
            ok = to in TRANSITIONS[cur]
            detail = {"from": cur, "to": to, "reason": reason}
            if ok:
                halted = to in (State.BLOCKED, State.PAUSED, State.AWAITING_APPROVAL, State.FAILED)
                self.db.execute(
                    "update agent_runs set state=?, resume_state=?, halt_reason=?, updated_at=?"
                    " where id=?",
                    (
                        to,
                        resume_state if to is State.PAUSED else None,
                        redact(reason) if halted else None,
                        now(),
                        run_id,
                    ),
                )
                if resume_state is not None:
                    detail["resume_state"] = resume_state
                self.audit(actor, "transition", detail, run_id=run_id)
                fault_point(f"mid_tx:{to}")  # crash after the writes, before COMMIT
            else:
                self.audit(actor, "transition_rejected", detail, run_id=run_id)
        if not ok:
            raise InvalidTransition(f"{cur} -> {to} is not an allowed transition")

    def update_run(self, run_id: str, **cols: Any) -> None:
        self._update("agent_runs", _RUN_COLS, run_id, cols, stamp=True)

    # ---- tasks -------------------------------------------------------------------------
    def add_task(
        self,
        title: str,
        body: str,
        source: str = "manual",
        source_ref: str | None = None,
        priority: int = 100,
        dedupe_key: str | None = None,
    ) -> str:
        tid = new_id()
        t = now()
        with self.tx():
            self.db.execute(
                "insert into tasks (id, source, source_ref, title, body, status, priority,"
                " dedupe_key, created_at, updated_at) values (?,?,?,?,?,?,?,?,?,?)",
                (
                    tid,
                    source,
                    source_ref,
                    redact(title),
                    redact(body),
                    "PENDING",
                    priority,
                    dedupe_key,
                    t,
                    t,
                ),
            )
            self.audit("human", "task_added", {"title": title, "source": source}, task_id=tid)
        return tid

    def get_task(self, task_id: str) -> sqlite3.Row:
        row = self.db.execute("select * from tasks where id=?", (task_id,)).fetchone()
        if row is None:
            raise KeyError(task_id)
        return row  # type: ignore[no-any-return]

    def next_pending_task(self) -> sqlite3.Row | None:
        return self.db.execute(  # type: ignore[no-any-return]
            "select * from tasks where status='PENDING' order by priority, created_at, rowid"
            " limit 1"
        ).fetchone()

    def set_task(self, task_id: str, **cols: Any) -> None:
        self._update("tasks", _TASK_COLS, task_id, cols, stamp=True)

    def task_counts(self) -> dict[str, int]:
        return {
            r[0]: r[1]
            for r in self.db.execute("select status, count(*) from tasks group by status")
        }

    # ---- iterations / attempts -----------------------------------------------------------
    def start_iteration(self, run_id: str, task_id: str) -> str:
        iid = new_id()
        with self.tx():
            seq = self.count_iterations(run_id) + 1
            self.db.execute(
                "insert into iterations (id, run_id, seq, task_id, started_at) values (?,?,?,?,?)",
                (iid, run_id, seq, task_id, now()),
            )
        return iid

    def get_iteration(self, iteration_id: str) -> sqlite3.Row:
        row = self.db.execute("select * from iterations where id=?", (iteration_id,)).fetchone()
        if row is None:
            raise KeyError(iteration_id)
        return row  # type: ignore[no-any-return]

    def update_iteration(self, iteration_id: str, **cols: Any) -> None:
        self._update("iterations", _ITER_COLS, iteration_id, cols, stamp=False)

    def count_iterations(self, run_id: str) -> int:
        return int(
            self.db.execute("select count(*) from iterations where run_id=?", (run_id,)).fetchone()[
                0
            ]
        )

    def start_attempt(self, iteration_id: str, task_id: str, phase: str) -> str:
        aid = new_id()
        with self.tx():
            fixes = self.db.execute(
                "select count(*) from task_attempts where iteration_id=? and phase='FIX'",
                (iteration_id,),
            ).fetchone()[0]
            it = self.get_iteration(iteration_id)
            self.db.execute(
                "insert into task_attempts (id, iteration_id, task_id, n, phase, branch,"
                " worktree_path, base_sha, status, started_at) values (?,?,?,?,?,?,?,?,?,?)",
                (
                    aid,
                    iteration_id,
                    task_id,
                    fixes + (2 if phase == "FIX" else 1),
                    phase,
                    it["branch"],
                    it["worktree_path"],
                    it["base_sha"],
                    "RUNNING",
                    now(),
                ),
            )
        return aid

    def end_attempt(self, attempt_id: str, status: str, head_sha: str | None = None) -> None:
        with self.tx():
            self.db.execute(
                "update task_attempts set status=?, head_sha=coalesce(?, head_sha), ended_at=?"
                " where id=?",
                (status, head_sha, now(), attempt_id),
            )

    def attempts(self, iteration_id: str) -> list[sqlite3.Row]:
        return list(
            self.db.execute(
                "select * from task_attempts where iteration_id=? order by started_at, rowid",
                (iteration_id,),
            )
        )

    # ---- sessions ------------------------------------------------------------------------
    def start_session(self, attempt_id: str, role: str, runtime: str) -> str:
        sid = new_id()
        with self.tx():
            self.db.execute(
                "insert into agent_sessions (id, attempt_id, role, runtime, status, started_at)"
                " values (?,?,?,?,?,?)",
                (sid, attempt_id, role, runtime, "RUNNING", now()),
            )
        return sid

    def end_session(
        self,
        session_id: str,
        status: str,
        retries: int,
        external_session_id: str | None,
        usage: dict[str, Any],
        transcript_path: str | None,
        transcript_sha256: str | None,
    ) -> None:
        with self.tx():
            self.db.execute(
                "update agent_sessions set status=?, retries=?, external_session_id=?,"
                " input_tokens=?, output_tokens=?, reported_cost_usd=?, transcript_path=?,"
                " transcript_sha256=?, ended_at=? where id=?",
                (
                    status,
                    retries,
                    external_session_id,
                    usage.get("input_tokens"),
                    usage.get("output_tokens"),
                    usage.get("cost_usd"),
                    transcript_path,
                    transcript_sha256,
                    now(),
                    session_id,
                ),
            )

    def count_sessions(self, run_id: str) -> int:
        return int(
            self.db.execute(
                "select count(*) from agent_sessions s join task_attempts a on s.attempt_id=a.id"
                " join iterations i on a.iteration_id=i.id where i.run_id=?",
                (run_id,),
            ).fetchone()[0]
        )

    # ---- gates / findings ------------------------------------------------------------------
    def record_gate(
        self,
        attempt_id: str,
        gate: str,
        command: str,
        expect: str,
        result: str,
        reason: str,
        exit_code: int | None,
        duration_ms: int,
        log_path: str | None,
    ) -> None:
        with self.tx():
            self.db.execute(
                "insert into verification_runs (id, attempt_id, gate, command, expect, result,"
                " reason, exit_code, duration_ms, log_path, started_at)"
                " values (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    new_id(),
                    attempt_id,
                    gate,
                    redact(command),
                    expect,
                    result,
                    redact(reason),
                    exit_code,
                    duration_ms,
                    log_path,
                    now(),
                ),
            )

    def gates_for(self, attempt_id: str) -> list[sqlite3.Row]:
        """The latest row per gate, in first-run order. A VERIFY rerun after a crash records the
        gates again; the older rows stay as history (A0 M8)."""
        latest: dict[str, sqlite3.Row] = {}
        for r in self.db.execute(
            "select * from verification_runs where attempt_id=? order by started_at, rowid",
            (attempt_id,),
        ):
            latest[r["gate"]] = r
        return list(latest.values())

    def record_finding(
        self,
        attempt_id: str,
        verdict: str,
        severity: str | None,
        file: str | None,
        line: int | None,
        summary: str | None,
    ) -> None:
        with self.tx():
            self.db.execute(
                "insert into review_findings (id, attempt_id, verdict, severity, file, line,"
                " summary, created_at) values (?,?,?,?,?,?,?,?)",
                (
                    new_id(),
                    attempt_id,
                    verdict,
                    severity,
                    file,
                    line,
                    redact(summary) if summary else None,
                    now(),
                ),
            )

    # ---- approvals -------------------------------------------------------------------------
    def add_approval(self, task_id: str, action: str, reason: str, scope: list[str]) -> str:
        aid = new_id()
        with self.tx():
            self.db.execute(
                "insert into approvals (id, task_id, action, reason, scope_json, status,"
                " created_at) values (?,?,?,?,?,?,?)",
                (
                    aid,
                    task_id,
                    redact(action),
                    redact(reason),
                    json.dumps(sorted(scope)),
                    "PENDING",
                    now(),
                ),
            )
            self.audit(
                "orchestrator",
                "approval_requested",
                {"approval_id": aid, "reason": reason, "scope": sorted(scope)},
                task_id=task_id,
            )
        return aid

    def get_approval(self, approval_id: str) -> sqlite3.Row:
        row = self.db.execute("select * from approvals where id=?", (approval_id,)).fetchone()
        if row is None:
            raise KeyError(approval_id)
        return row  # type: ignore[no-any-return]

    def decide_approval(self, approval_id: str, approve: bool, by: str, note: str) -> None:
        with self.tx():
            row = self.get_approval(approval_id)
            if row["status"] != "PENDING":
                raise ValueError(f"approval {approval_id} is already {row['status']}")
            status = "APPROVED" if approve else "REJECTED"
            self.db.execute(
                "update approvals set status=?, decided_by=?, decided_at=?, note=? where id=?",
                (status, by, now(), redact(note), approval_id),
            )
            self.audit(
                "human",
                "approval_decided",
                {"approval_id": approval_id, "status": status, "note": note},
                task_id=row["task_id"],
            )

    def latest_approval(self, task_id: str) -> sqlite3.Row | None:
        return self.db.execute(  # type: ignore[no-any-return]
            "select * from approvals where task_id=? order by created_at desc, rowid desc limit 1",
            (task_id,),
        ).fetchone()

    def pending_approvals(self) -> list[sqlite3.Row]:
        return list(self.db.execute("select * from approvals where status='PENDING'"))

    def approved_scope(self, task_id: str) -> set[str]:
        out: set[str] = set()
        for r in self.db.execute(
            "select scope_json from approvals where task_id=? and status='APPROVED'", (task_id,)
        ):
            out.update(json.loads(r[0]))
        return out

    # ---- artifacts -------------------------------------------------------------------------
    def add_artifact(self, run_id: str, attempt_id: str | None, kind: str, path: Path) -> str:
        aid = new_id()
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        with self.tx():
            self.db.execute(
                "insert into artifacts (id, run_id, attempt_id, kind, path, sha256, created_at)"
                " values (?,?,?,?,?,?,?)",
                (aid, run_id, attempt_id, kind, str(path), digest, now()),
            )
        return aid

    def latest_artifact(
        self, run_id: str, kind: str, task_id: str | None = None
    ) -> sqlite3.Row | None:
        if task_id is None:
            return self.db.execute(  # type: ignore[no-any-return]
                "select * from artifacts where run_id=? and kind=? order by created_at desc,"
                " rowid desc limit 1",
                (run_id, kind),
            ).fetchone()
        return self.db.execute(  # type: ignore[no-any-return]
            "select ar.* from artifacts ar join task_attempts a on ar.attempt_id=a.id"
            " where ar.kind=? and a.task_id=? order by ar.created_at desc, ar.rowid desc limit 1",
            (kind, task_id),
        ).fetchone()

    # ---- helpers ---------------------------------------------------------------------------
    def _update(
        self, table: str, allowed: set[str], key: str, cols: dict[str, Any], stamp: bool
    ) -> None:
        bad = set(cols) - allowed
        if bad:
            raise ValueError(f"cannot update {table} columns {sorted(bad)}")
        if stamp:
            cols = {**cols, "updated_at": now()}
        assignments = ", ".join(f"{c}=?" for c in cols)
        with self.tx():
            self.db.execute(
                f"update {table} set {assignments} where id=?",  # noqa: S608
                (*cols.values(), key),
            )


def _split(script: str) -> list[str]:
    """Split the schema into statements, keeping trigger bodies whole."""
    out: list[str] = []
    buf: list[str] = []
    for line in script.strip().splitlines():
        buf.append(line)
        joined = "\n".join(buf)
        if joined.rstrip().endswith(";") and (
            "CREATE TRIGGER" not in joined or joined.rstrip().endswith("END;")
        ):
            out.append(joined)
            buf = []
    return out
