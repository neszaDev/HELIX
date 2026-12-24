import sqlite3
from pathlib import Path

import pytest

from devagent.states import InvalidTransition, State
from devagent.store import Store, redact


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store.open(tmp_path / "state.db")


def _run(store: Store) -> str:
    return store.create_run(base_branch="main", runtime="mock", config={"x": 1})


def test_schema_version_1(store: Store) -> None:
    assert store.db.execute("PRAGMA user_version").fetchone()[0] == 1
    assert store.db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert store.db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    tables = {r[0] for r in store.db.execute("select name from sqlite_master where type='table'")}
    assert {
        "agent_runs",
        "iterations",
        "tasks",
        "task_attempts",
        "agent_sessions",
        "approvals",
        "verification_runs",
        "review_findings",
        "artifacts",
        "audit_events",
    } <= tables


def test_reopen_keeps_data(tmp_path: Path) -> None:
    s = Store.open(tmp_path / "state.db")
    rid = _run(s)
    s.close()
    assert Store.open(tmp_path / "state.db").get_run(rid)["state"] == "IDLE"


def test_set_state_rejects_invalid_and_leaves_row_unchanged(store: Store) -> None:
    rid = _run(store)
    with pytest.raises(InvalidTransition):
        store.set_state(rid, State.COMMIT, "skip ahead")
    assert store.get_run(rid)["state"] == "IDLE"
    kinds = [r["kind"] for r in store.db.execute("select kind from audit_events order by id")]
    assert kinds[-1] == "transition_rejected"


def test_set_state_writes_audit_in_same_transaction(store: Store) -> None:
    rid = _run(store)
    store.set_state(rid, State.ORIENT, "start")
    row = store.db.execute(
        "select detail_json from audit_events where kind='transition' order by id desc limit 1"
    ).fetchone()
    assert '"from": "IDLE"' in row[0] and '"to": "ORIENT"' in row[0]


def test_set_state_paused_records_resume_state(store: Store) -> None:
    rid = _run(store)
    store.set_state(rid, State.ORIENT, "")
    store.set_state(rid, State.PAUSED, "stop", resume_state=State.ORIENT)
    assert store.get_run(rid)["resume_state"] == "ORIENT"


def test_audit_events_are_append_only(store: Store) -> None:
    store.audit("human", "note", {"a": 1})
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        store.db.execute("update audit_events set kind='x'")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        store.db.execute("delete from audit_events")


def test_audit_chain_verifies_when_untouched(store: Store) -> None:
    for i in range(5):
        store.audit("orchestrator", "note", {"i": i})
    check = store.verify_audit_chain()
    assert check.ok and check.rows == 5


def _tamper(store: Store, sql: str) -> None:
    # Simulates someone with file access bypassing the application layer.
    store.db.execute("drop trigger audit_no_update")
    store.db.execute("drop trigger audit_no_delete")
    store.db.execute(sql)


def test_audit_chain_detects_edited_row(store: Store) -> None:
    for i in range(4):
        store.audit("orchestrator", "note", {"i": i})
    _tamper(store, "update audit_events set detail_json='{\"i\": 99}' where id=2")
    check = store.verify_audit_chain()
    assert not check.ok and check.bad_id == 2


def test_audit_chain_detects_deleted_middle_row(store: Store) -> None:
    for i in range(4):
        store.audit("orchestrator", "note", {"i": i})
    _tamper(store, "delete from audit_events where id=2")
    check = store.verify_audit_chain()
    assert not check.ok and check.bad_id == 3


def test_audit_chain_anchor_detects_truncated_tail(store: Store) -> None:
    for i in range(4):
        store.audit("orchestrator", "note", {"i": i})
    anchor = store.audit_head()
    _tamper(store, "delete from audit_events where id=4")
    assert store.verify_audit_chain().ok  # a chain alone cannot see a cut tail
    check = store.verify_audit_chain(anchors=[anchor])
    assert not check.ok and "anchor" in check.reason


def test_redact_masks_key_like_values() -> None:
    raw = (
        "key sk-ant-abcdef1234567890 and gsk_ABCDEFGH12345678 "
        "GROQ_API_KEY=abc123 password: hunter2 Authorization: Bearer xyz.abc "
        "ghp_aaaaaaaaaaaaaaaaaaaa"
    )
    out = redact(raw)
    for secret in (
        "sk-ant-abcdef1234567890",
        "gsk_ABCDEFGH12345678",
        "abc123",
        "hunter2",
        "xyz.abc",
        "ghp_aaaaaaaaaaaaaaaaaaaa",
    ):
        assert secret not in out
    assert "GROQ_API_KEY=[REDACTED]" in out


def test_audit_detail_is_redacted(store: Store) -> None:
    store.audit("developer", "session", {"notes": "token sk-live-1234567890abcd"})
    dump = "\n".join(store.db.iterdump())
    assert "sk-live-1234567890abcd" not in dump


def test_dedupe_key_unique(store: Store) -> None:
    store.add_task("a", "b", dedupe_key="k1")
    with pytest.raises(sqlite3.IntegrityError):
        store.add_task("a2", "b2", dedupe_key="k1")


def test_next_pending_task_is_priority_then_fifo(store: Store) -> None:
    t1 = store.add_task("first", "")
    store.add_task("second", "")
    t3 = store.add_task("urgent", "", priority=1)
    assert store.next_pending_task()["id"] == t3
    store.set_task(t3, status="DONE")
    assert store.next_pending_task()["id"] == t1


def test_approval_lifecycle(store: Store) -> None:
    tid = store.add_task("t", "")
    aid = store.add_approval(tid, "edit protected", "needs ok", scope=[".claude/x"])
    assert store.latest_approval(tid)["status"] == "PENDING"
    store.decide_approval(aid, approve=True, by="human", note="fine")
    assert store.latest_approval(tid)["status"] == "APPROVED"
    assert store.approved_scope(tid) == {".claude/x"}
    with pytest.raises(ValueError):
        store.decide_approval(aid, approve=False, by="human", note="again")
