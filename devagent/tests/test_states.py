import itertools

import pytest

from devagent.states import (
    HALTED,
    TERMINAL,
    TRANSITIONS,
    InvalidTransition,
    State,
    assert_transition,
)

S = State
# ARCHITECTURE §5 table, plus §13 D1/D2 (FIX->BLOCKED; any non-terminal -> FAILED).
TABLE = {
    (S.IDLE, S.ORIENT),
    (S.ORIENT, S.SELECT_TASK),
    (S.ORIENT, S.BLOCKED),
    (S.SELECT_TASK, S.PLAN),
    (S.SELECT_TASK, S.COMPLETED),
    (S.PLAN, S.APPROVAL_CHECK),
    (S.PLAN, S.BLOCKED),
    (S.APPROVAL_CHECK, S.CREATE_WORKSPACE),
    (S.APPROVAL_CHECK, S.AWAITING_APPROVAL),
    (S.APPROVAL_CHECK, S.BLOCKED),
    (S.AWAITING_APPROVAL, S.APPROVAL_CHECK),
    (S.AWAITING_APPROVAL, S.NEXT_ITERATION),
    (S.CREATE_WORKSPACE, S.IMPLEMENT),
    (S.CREATE_WORKSPACE, S.FAILED),
    (S.IMPLEMENT, S.VERIFY),
    (S.IMPLEMENT, S.BLOCKED),
    (S.VERIFY, S.REVIEW),
    (S.VERIFY, S.FIX),
    (S.VERIFY, S.BLOCKED),
    (S.REVIEW, S.RECORD),
    (S.REVIEW, S.FIX),
    (S.REVIEW, S.BLOCKED),
    (S.FIX, S.VERIFY),
    (S.FIX, S.BLOCKED),
    (S.RECORD, S.COMMIT),
    (S.COMMIT, S.NEXT_ITERATION),
    (S.COMMIT, S.BLOCKED),
    (S.NEXT_ITERATION, S.SELECT_TASK),
    (S.BLOCKED, S.ORIENT),
}
NON_TERMINAL = [s for s in State if s not in TERMINAL]
TABLE |= {(s, S.PAUSED) for s in NON_TERMINAL if s is not S.PAUSED}
TABLE |= {(s, S.FAILED) for s in NON_TERMINAL}
TABLE |= {(S.PAUSED, s) for s in NON_TERMINAL if s is not S.PAUSED}


def test_has_the_18_required_states() -> None:
    assert len(State) == 18


@pytest.mark.parametrize(("a", "b"), sorted(TABLE))
def test_every_table_transition_allowed(a: State, b: State) -> None:
    assert_transition(a, b)


def test_unlisted_transitions_rejected() -> None:
    for a, b in itertools.product(State, State):
        if (a, b) not in TABLE:
            with pytest.raises(InvalidTransition):
                assert_transition(a, b)
    assert {(a, b) for a, nxt in TRANSITIONS.items() for b in nxt} == TABLE


def test_terminal_states_have_no_exits() -> None:
    assert TERMINAL == {S.COMPLETED, S.FAILED}
    for t in TERMINAL:
        assert TRANSITIONS[t] == frozenset()


def test_every_non_terminal_can_pause() -> None:
    for s in NON_TERMINAL:
        if s is not S.PAUSED:
            assert S.PAUSED in TRANSITIONS[s]


def test_halted_states() -> None:
    assert HALTED == {S.BLOCKED, S.PAUSED, S.AWAITING_APPROVAL}
