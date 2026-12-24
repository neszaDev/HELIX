"""Run state machine (ARCHITECTURE §5). The orchestrator, not the LLM, owns transitions."""

from __future__ import annotations

from enum import StrEnum


class State(StrEnum):
    IDLE = "IDLE"
    ORIENT = "ORIENT"
    SELECT_TASK = "SELECT_TASK"
    PLAN = "PLAN"
    APPROVAL_CHECK = "APPROVAL_CHECK"
    CREATE_WORKSPACE = "CREATE_WORKSPACE"
    IMPLEMENT = "IMPLEMENT"
    VERIFY = "VERIFY"
    REVIEW = "REVIEW"
    FIX = "FIX"
    RECORD = "RECORD"
    COMMIT = "COMMIT"
    NEXT_ITERATION = "NEXT_ITERATION"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    BLOCKED = "BLOCKED"
    PAUSED = "PAUSED"
    FAILED = "FAILED"
    COMPLETED = "COMPLETED"


class InvalidTransition(RuntimeError):
    pass


S = State
TERMINAL = frozenset({S.COMPLETED, S.FAILED})
HALTED = frozenset({S.BLOCKED, S.PAUSED, S.AWAITING_APPROVAL})

_TABLE: dict[State, set[State]] = {
    S.IDLE: {S.ORIENT},
    S.ORIENT: {S.SELECT_TASK, S.BLOCKED},
    S.SELECT_TASK: {S.PLAN, S.COMPLETED},
    S.PLAN: {S.APPROVAL_CHECK, S.BLOCKED},
    S.APPROVAL_CHECK: {S.CREATE_WORKSPACE, S.AWAITING_APPROVAL, S.BLOCKED},
    S.AWAITING_APPROVAL: {S.APPROVAL_CHECK, S.NEXT_ITERATION},
    S.CREATE_WORKSPACE: {S.IMPLEMENT, S.FAILED},
    S.IMPLEMENT: {S.VERIFY, S.BLOCKED},
    S.VERIFY: {S.REVIEW, S.FIX, S.BLOCKED},
    S.REVIEW: {S.RECORD, S.FIX, S.BLOCKED},
    S.FIX: {S.VERIFY, S.BLOCKED},  # FIX->BLOCKED: ARCHITECTURE §13 D1
    S.RECORD: {S.COMMIT},
    S.COMMIT: {S.NEXT_ITERATION, S.BLOCKED},
    S.NEXT_ITERATION: {S.SELECT_TASK},
    S.BLOCKED: {S.ORIENT},
    S.PAUSED: set(),
    S.FAILED: set(),
    S.COMPLETED: set(),
}
for _s in State:
    if _s in TERMINAL:
        continue
    _TABLE[_s].add(S.FAILED)  # internal error from any live state: ARCHITECTURE §13 D2
    if _s is not S.PAUSED:
        _TABLE[_s].add(S.PAUSED)
        _TABLE[S.PAUSED].add(_s)  # resume returns to the stored resume_state

TRANSITIONS: dict[State, frozenset[State]] = {k: frozenset(v) for k, v in _TABLE.items()}


def assert_transition(a: State, b: State) -> None:
    if b not in TRANSITIONS[a]:
        raise InvalidTransition(f"{a} -> {b} is not an allowed transition")
