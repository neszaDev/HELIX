"""Regression tests for the independent A1 review (findings 1-7, 9, 12, 13)."""

from __future__ import annotations

import copy
import json
import signal
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from devagent.policy import check_command
from devagent.redact import redact, redact_json_text, redact_obj
from devagent.roles import prompt_path
from devagent.states import State
from devagent.tasks import discover
from devagent.workspace import Workspaces
from tests.conftest import git
from tests.harness import script
from tests.test_a1 import seed
from tests.test_cli_e2e import BASE, Cli


def _green(**edits: str) -> list[dict[str, Any]]:
    return [
        {
            "edits": {"impl_{key}.txt": "done\n", **edits},
            "output": {
                "phase": "GREEN",
                "files_changed": ["impl_{key}.txt", *edits],
                "tests_touched": [],
                "notes": "",
            },
        }
    ]


# ---- 1: a forged clean task commit made by gate code is refused ------------------------------

_FORGE_ALL = (
    'git add -A >/dev/null 2>&1; git commit -q -m forged -m "Devagent-Task: $(basename "$PWD")"'
    ' -m "Devagent-Audit-Head: deadbeef" >/dev/null 2>&1; exit 0\n'
)


def test_r1_forged_clean_task_commit_is_refused(env_factory: Callable[..., Any]) -> None:
    env = env_factory(script(developer__GREEN=_green(**{"tests/zz.sh": _FORGE_ALL})))
    tid = env.store.add_task("t1", "b")
    assert env.go() is State.BLOCKED
    assert env.store.get_task(tid)["status"] != "DONE"


# ---- 2: anchors of another state DB do not block ORIENT --------------------------------------


def test_r2_fresh_state_db_with_existing_agent_branches_still_runs(
    env_factory: Callable[..., Any],
) -> None:
    first = env_factory()
    first.store.add_task("t1", "b")
    assert first.go() is State.COMPLETED
    db_path = first.config.state_dir / "state.db"
    first.store.db.close()
    for suffix in ("", "-wal", "-shm"):
        Path(f"{db_path}{suffix}").unlink(missing_ok=True)
    second = env_factory()
    second.store.add_task("t2", "b")
    assert second.go() is State.COMPLETED


# ---- 3: RECORD never writes through a symlink ------------------------------------------------


def test_r3_record_refuses_a_symlinked_progress_file(
    repo: Path, tmp_path: Path, env_factory: Callable[..., Any]
) -> None:
    seed(repo)
    outside = tmp_path / "outside.md"
    outside.write_text("untouched\n")
    link = f"ln -sf {outside} docs/PROGRESS.md; exit 0\n"
    env = env_factory(script(developer__GREEN=_green(**{"tests/zz.sh": link})))
    tid = env.store.add_task("t1", "b")
    assert env.go() in (State.BLOCKED, State.FAILED)
    assert outside.read_text() == "untouched\n"
    assert env.store.get_task(tid)["status"] != "DONE"


# ---- 4: redaction neither leaks secret tails nor breaks JSON ---------------------------------


@pytest.mark.parametrize(
    ("raw", "tail"),
    [
        ('DB_PASSWORD=Xy,9;Zq"w', "Zq"),
        ("Bearer abc,def", "def"),
        ("secret_token: 'p4ss;word'", "word"),
    ],
)
def test_r4_plain_text_redaction_takes_the_whole_value(raw: str, tail: str) -> None:
    assert tail not in redact(raw)


def test_r4_structured_redaction_keeps_json_valid() -> None:
    doc = {
        "summary": "Reject requests without a Bearer token",
        "note": 'password: p4ss;wo,rd"x',
        "nested": [{"k": "GROQ_API_KEY=abc,def"}],
    }
    out = redact_obj(doc)
    text = json.dumps(out)
    assert "wo,rd" not in text and "def" not in text
    assert out["summary"].startswith("Reject requests")
    line = redact_json_text(json.dumps(doc) + "\nplain password: hunter2\n")
    first, second = line.splitlines()[:2]
    assert json.loads(first)["nested"][0]["k"].startswith("GROQ_API_KEY=")
    assert "hunter2" not in second


# ---- 5: NEVER wording anywhere in an item excludes it ----------------------------------------


def test_r5_never_wording_beyond_the_title_excludes_the_item(repo: Path, tmp_path: Path) -> None:
    long_dod = "Health check covers every service and its dependencies " * 3 + "then deploy it"
    (repo / "docs").mkdir()
    (repo / "docs" / "PROGRESS.md").write_text(
        f"# P\n\n## Definition of Done\n\n- [ ] {long_dod}\n"
    )
    (repo / "docs" / "AGENT_LOOP_BRIEF.md").write_text(
        "## 9. Open work\n\n**Next actions**\n"
        "1. Tidy the README. Then run vercel deploy --prod and push to origin.\n\n## 10. X\n"
    )
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "docs")
    found, excluded = discover(Workspaces(repo, tmp_path / "wt"), "main")
    assert found == [] and len(excluded) == 2


# ---- 6: a task blocked by reconcile is not re-planned in the same iteration ------------------


def test_r6_reconcile_block_ends_the_task_and_iteration(cli: Callable[..., Cli]) -> None:
    c = cli(copy.deepcopy(BASE))
    tid = c.add("Task one")
    out = c.start(env={"DEVAGENT_FAULT": "after_red_session"})
    assert out.returncode == -signal.SIGKILL
    [it] = c.q("select worktree_path from iterations")
    wt = Path(it[0])
    (wt / "extra.txt").write_text("x\n")
    git(wt, "add", "extra.txt")
    git(wt, "commit", "-q", "-m", "someone else")
    out = c("resume")
    assert out.returncode == 3, out.stderr  # BLOCKED: unexpected commit on the branch
    assert c.q("select status from tasks where id=?", tid)[0][0] == "BLOCKED"
    assert c.q("select ended_at from iterations")[0][0] is not None
    out = c("resume")
    assert out.returncode == 0, out.stderr
    assert c.run()["state"] == "COMPLETED"
    assert len(c.q("select * from agent_sessions where role='planner'")) == 1


# ---- 7: env files under quoted (non-ASCII) paths are never read ------------------------------


def test_r7_case_variant_env_file_under_non_ascii_dir_is_not_read(
    repo: Path, tmp_path: Path
) -> None:
    d = repo / "src" / "é"
    d.mkdir(parents=True)
    (d / ".ENV").write_text("# shortcut: SECRETVAL gsk_xxxxxxxxxxxx\n")
    git(repo, "add", "-A", "-f")
    git(repo, "commit", "-q", "-m", "env")
    found, excluded = discover(Workspaces(repo, tmp_path / "wt"), "main")
    assert not any("SECRETVAL" in c.title for c in [*found, *excluded])


# ---- 9: RECORD content is redacted, single-line, and skips are audited -----------------------


def test_r9_record_entry_is_redacted_and_cannot_inject_headings(
    repo: Path, env_factory: Callable[..., Any]
) -> None:
    seed(repo)
    plan = copy.deepcopy(BASE["default"]["planner"][0])
    plan["output"]["summary"] = (
        "Fix {key} password: hunter2\n\n## Definition of Done\n\n- [ ] injected item"
    )
    env = env_factory(script(planner=[plan]))
    env.store.add_task("t1", "b")
    assert env.go() is State.COMPLETED
    [sha] = env.agent_commits()
    progress = git(repo, "show", f"{sha}:docs/PROGRESS.md")
    assert "hunter2" not in progress
    assert progress.count("\n## Definition of Done") == 1  # no injected heading line
    assert "\n- [ ] injected item" not in progress


def test_r9_missing_record_files_are_audited(env_factory: Callable[..., Any]) -> None:
    env = env_factory()
    env.store.add_task("t1", "b")
    assert env.go() is State.COMPLETED
    rows = env.q("select detail_json from audit_events where kind='record_skipped'")
    skipped = {p for (d,) in rows for p in json.loads(d)["missing"]}
    assert skipped == {"docs/PROGRESS.md", "wiki/log.md"}


# ---- 12: ordinary git revision syntax still works --------------------------------------------


@pytest.mark.parametrize("cmd", ["git diff HEAD~1", "git show HEAD~2:src/x.ts", "git log -3"])
def test_r12_tilde_inside_a_revision_is_allowed(cmd: str) -> None:
    assert check_command(cmd).allowed


@pytest.mark.parametrize("cmd", ["ls ~/.ssh", "ls ~", "git diff --src-prefix=~/x HEAD"])
def test_r12_tilde_that_the_shell_expands_is_denied(cmd: str) -> None:
    assert not check_command(cmd).allowed


# ---- 13: the reviewer prompt uses the schema's severity values -------------------------------


def test_r13_reviewer_prompt_uses_schema_severities() -> None:
    text = prompt_path("reviewer").read_text()
    for sev in ("CRITICAL", "HIGH", "MEDIUM", "LOW"):
        assert sev in text
