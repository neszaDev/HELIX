from pathlib import Path
from typing import Any

import pytest

from devagent.roles import validate
from devagent.runtime.base import Assignment, SessionStatus
from devagent.runtime.mock import MockRuntime

PLAN = {
    "summary": "s {key}",
    "files_to_change": ["impl_{key}.txt"],
    "tests_to_add": [{"path": "tests/t_{key}.sh", "name": "t"}],
    "change_class": "mixed",
    "actions_needing_approval": [],
    "risks": [],
}


def _a(role: str, phase: str, wt: Path | None, title: str = "T1") -> Assignment:
    return Assignment(
        role=role,
        phase=phase,
        task_id="id",
        task_title=title,
        worktree=wt,
        timeout_s=5,
        inputs={"task_key": "k1"},
    )


def _rt(script: dict[str, Any]) -> MockRuntime:
    return MockRuntime(script)


def test_mock_returns_scripted_output_with_key_substituted() -> None:
    r = _rt({"default": {"planner": [{"output": PLAN}]}}).run(_a("planner", "PLAN", None))
    assert r.status is SessionStatus.OK and r.output is not None
    assert r.output["summary"] == "s k1" and r.output["files_to_change"] == ["impl_k1.txt"]
    assert validate("planner", r.output) == []


def test_steps_are_consumed_in_order_and_last_repeats() -> None:
    rt = _rt(
        {
            "default": {
                "reviewer": [
                    {"output": {"verdict": "CHANGES_REQUIRED", "findings": []}},
                    {"output": {"verdict": "APPROVED", "findings": []}},
                ]
            }
        }
    )
    got = [rt.run(_a("reviewer", "REVIEW", None)).output["verdict"] for _ in range(3)]  # type: ignore[index]
    assert got == ["CHANGES_REQUIRED", "APPROVED", "APPROVED"]


def test_task_override_beats_default_and_role_phase_beats_role() -> None:
    rt = _rt(
        {
            "default": {
                "developer": [
                    {
                        "output": {
                            "phase": "GREEN",
                            "files_changed": [],
                            "tests_touched": [],
                            "notes": "default",
                        }
                    }
                ]
            },
            "tasks": {
                "T2": {
                    "developer.RED": [
                        {
                            "output": {
                                "phase": "RED",
                                "files_changed": [],
                                "tests_touched": [],
                                "notes": "t2",
                            }
                        }
                    ]
                }
            },
        }
    )
    assert rt.run(_a("developer", "RED", None, "T2")).output["notes"] == "t2"  # type: ignore[index]
    assert rt.run(_a("developer", "RED", None, "T1")).output["notes"] == "default"  # type: ignore[index]


def test_mock_applies_edits_inside_worktree_only(tmp_path: Path) -> None:
    rt = _rt(
        {
            "default": {
                "developer": [
                    {
                        "edits": {"tests/t_{key}.sh": "exit 1\n"},
                        "output": {
                            "phase": "RED",
                            "files_changed": [],
                            "tests_touched": [],
                            "notes": "",
                        },
                    }
                ]
            }
        }
    )
    rt.run(_a("developer", "RED", tmp_path))
    assert (tmp_path / "tests" / "t_k1.sh").read_text() == "exit 1\n"
    bad = _rt({"default": {"developer": [{"edits": {"../escape.txt": "x"}, "output": {}}]}})
    with pytest.raises(ValueError, match="outside the worktree"):
        bad.run(_a("developer", "RED", tmp_path))
    assert not (tmp_path.parent / "escape.txt").exists()


def test_invalid_output_detected_by_validate() -> None:
    assert validate("planner", {"summary": "x"})
    assert validate("reviewer", {"verdict": "MAYBE", "findings": []})
    assert validate(
        "developer", {"phase": "RED", "files_changed": "x", "tests_touched": [], "notes": ""}
    )
    assert validate("reviewer", {"verdict": "APPROVED", "findings": [], "extra": 1})


def test_raw_non_json_is_invalid_output() -> None:
    r = _rt({"default": {"planner": [{"raw_output": "sure! here is a plan"}]}}).run(
        _a("planner", "PLAN", None)
    )
    assert r.status is SessionStatus.INVALID_OUTPUT and r.output is None


def test_usage_limit_status() -> None:
    r = _rt({"default": {"planner": [{"status": "USAGE_LIMIT"}]}}).run(_a("planner", "PLAN", None))
    assert r.status is SessionStatus.USAGE_LIMIT


def test_sleep_longer_than_timeout_is_timeout() -> None:
    a = Assignment("planner", "PLAN", "id", "T1", None, timeout_s=0, inputs={})
    r = _rt({"default": {"planner": [{"sleep_s": 1, "output": PLAN}]}}).run(a)
    assert r.status is SessionStatus.TIMEOUT


def test_missing_script_entry_raises() -> None:
    with pytest.raises(LookupError):
        _rt({"default": {}}).run(_a("planner", "PLAN", None))
