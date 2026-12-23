"""A2_PLAN T2: the Claude runtime wired into the CLI and the orchestrator."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from devagent.tasks import discover, enqueue
from devagent.workspace import Workspaces
from tests.harness import dev, script
from tests.test_a1 import Recording, seed
from tests.test_claude_runtime import Fake
from tests.test_cli_e2e import Cli


def test_planner_context_carries_the_candidate_files(
    repo: Path, env_factory: Callable[..., Any]
) -> None:
    """D16: the Planner has no file tools; it reads the base branch's files from its inputs."""
    seed(repo)
    env = env_factory()
    found, _ = discover(Workspaces(repo, env.config.worktree_root), "main")
    enqueue(env.store, [c for c in found if c.source_ref == "api/app/core/limits.py:1"])
    env.orch.runtime = rec = Recording(env.runtime)
    env.go()
    [plan] = [a for a in rec.seen if a.role == "planner"]
    files = plan.inputs["file_contents"]
    assert "no rate limit on register" in files["api/app/core/limits.py"]
    assert not any(".env" in f for f in files)


def test_fix_resumes_the_last_developer_session(env_factory: Callable[..., Any]) -> None:
    env = env_factory(script(developer__GREEN=[dev("GREEN")]))
    env.store.add_task("Needs a fix", "")
    env.orch.runtime = rec = Recording(env.runtime)
    env.go()
    [fix] = [a for a in rec.seen if a.phase == "FIX"]
    [(last,)] = env.q(
        "select external_session_id from agent_sessions where role='developer'"
        " order by started_at desc, rowid desc limit 1 offset 1"
    )
    assert last and fix.inputs["resume_session_id"] == last


def _claude_cli(cli: Callable[..., Cli], tmp_path: Path, plan: dict[str, Any]) -> tuple[Cli, Fake]:
    fake = Fake(tmp_path)
    fake.plan(plan)
    return cli(), fake


def test_at9_claude_runtime_refused_when_the_login_is_unusable(
    cli: Callable[..., Cli], tmp_path: Path
) -> None:
    c, fake = _claude_cli(cli, tmp_path, {"auth": [{"set": {"authMethod": "console"}}]})
    c.add("Anything")
    out = c("start", "--runtime", "claude", "--claude-bin", str(fake.bin))
    assert out.returncode == 2 and "login" in out.stderr and "claude.ai" in out.stderr
    assert c.q("select count(*) from agent_runs")[0][0] == 0 and fake.calls() == []
    assert "example.invalid" not in out.stderr


def test_at9_claude_runtime_drives_a_session_through_the_cli(
    cli: Callable[..., Cli], tmp_path: Path
) -> None:
    blocked = {
        "summary": "s",
        "files_to_change": [],
        "tests_to_add": [],
        "change_class": "docs",
        "actions_needing_approval": [],
        "risks": [],
        "blocked_reason": "needs the author",
    }
    c, fake = _claude_cli(cli, tmp_path, {"session": [{"output": blocked}]})
    c.add("Plan me")
    out = c("start", "--runtime", "claude", "--claude-bin", str(fake.bin))
    assert out.returncode == 3, out.stderr
    run = c.run()
    assert run["runtime"] == "claude" and "planner reports blocked" in run["halt_reason"]
    [call] = fake.calls()
    assert call["argv"][call["argv"].index("--tools") + 1] == ""
    [(status, ext)] = c.q("select status, external_session_id from agent_sessions")
    assert status == "OK" and ext == call["argv"][call["argv"].index("--session-id") + 1]
    assert json.loads(run["config_json"])["claude_bin"] == str(fake.bin)


def test_reviewer_gets_the_diff_and_red_logs_inline(env_factory: Callable[..., Any]) -> None:
    """A2 T3 finding: the Reviewer's file tools are confined to the worktree, so artifact
    paths outside it were unreadable (the hook denied them in run 48440db5)."""
    env = env_factory()
    env.store.add_task("Task one", "do it")
    env.orch.runtime = rec = Recording(env.runtime)
    env.go()
    [review] = [a for a in rec.seen if a.role == "reviewer"]
    assert "diff --git" in review.inputs["diff"]
    assert review.inputs["red"] and all("log_tail" in g for g in review.inputs["red"])
