import os
from pathlib import Path
from typing import Any

import pytest

from devagent.policy import (
    PROTECTED,
    ChangedFile,
    Tier,
    check_command,
    check_path,
    child_env,
    classify,
    diff_gate,
)


@pytest.fixture
def wt(tmp_path: Path) -> Path:
    w = tmp_path / "wt"
    (w / "src").mkdir(parents=True)
    (w / "src" / "a.py").write_text("x = 1\n")
    return w


def _plan(**kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "summary": "fix a bug",
        "files_to_change": ["src/a.py"],
        "tests_to_add": [],
        "change_class": "api",
        "actions_needing_approval": [],
        "risks": [],
    }
    return {**base, **kw}


@pytest.mark.parametrize("path", ["env/.env", "./env/.env.local", ".env", "api/.env.production"])
def test_env_file_read_denied(wt: Path, path: str) -> None:
    d = check_path(wt, path, "read")
    assert not d.allowed and d.tier is Tier.NEVER


def test_env_example_is_readable(wt: Path) -> None:
    assert check_path(wt, "env/.env.example", "read").allowed


def test_symlink_to_env_file_denied(wt: Path, tmp_path: Path) -> None:
    secret = tmp_path / "outside" / ".env"
    secret.parent.mkdir()
    secret.write_text("X=1")
    (wt / "innocent.txt").symlink_to(secret)
    assert not check_path(wt, "innocent.txt", "read").allowed


@pytest.mark.parametrize("path", ["../x/env/.env", "../other.txt", "/etc/passwd", "src/../../y"])
def test_path_outside_worktree_denied(wt: Path, path: str) -> None:
    for op in ("read", "write"):
        assert not check_path(wt, path, op).allowed


def test_symlink_escaping_worktree_denied(wt: Path, tmp_path: Path) -> None:
    (wt / "link").symlink_to(tmp_path)
    assert not check_path(wt, "link/elsewhere.txt", "write").allowed


@pytest.mark.parametrize(
    "path", [".claude/settings.json", ".devagent/state.db", "devagent/src/devagent/policy.py"]
)
def test_protected_path_edit_denied(wt: Path, path: str) -> None:
    d = check_path(wt, path, "write")
    assert not d.allowed and d.tier is Tier.ASK_FIRST
    assert check_path(wt, path, "write", approved={path}).allowed
    assert check_path(wt, path, "read").allowed


def test_protected_list_is_exactly_the_approved_one() -> None:
    assert PROTECTED == (".claude/**", ".devagent/**", "devagent/**")


def test_git_metadata_write_denied(wt: Path) -> None:
    assert not check_path(wt, ".git", "write").allowed
    assert not check_path(wt, ".git/config", "write").allowed


def test_in_worktree_edit_allowed(wt: Path) -> None:
    assert check_path(wt, "src/a.py", "write").allowed
    assert check_path(wt, str(wt / "src" / "new.py"), "write").allowed


@pytest.mark.parametrize(
    "cmd",
    [
        "uv run pytest -q tests/test_x.py",
        "uv run ruff check .",
        "uv run mypy app",
        "pnpm test",
        "pnpm lint",
        "pnpm typecheck",
        "git diff",
        "git status --short",
        "git log -3",
        "uv run --directory api pytest -q",
        "ls src",
    ],
)
def test_allowlisted_commands_allowed(cmd: str) -> None:
    assert check_command(cmd).allowed, check_command(cmd).reason


@pytest.mark.parametrize(
    "cmd",
    [
        "uv run pytest; rm -rf /",
        "pnpm test && git push",
        "git diff | sh",
        "ls `whoami`",
        "ls $(whoami)",
        "git diff > /tmp/x",
        "pnpm test &",
        "uv run pytest\nrm x",
    ],
)
def test_command_chaining_and_substitution_denied(cmd: str) -> None:
    assert not check_command(cmd).allowed


@pytest.mark.parametrize(
    "cmd",
    [
        "git push",
        "git push origin x",
        "git merge main",
        "git reset --hard",
        "git commit -m x",
        "git checkout main",
        "git branch -D x",
        "git worktree remove x",
        "rm -rf src",
        "curl x",
    ],
)
def test_git_push_merge_reset_commit_denied(cmd: str) -> None:
    assert not check_command(cmd).allowed


@pytest.mark.parametrize(
    "cmd",
    [
        "cat env/.env",
        "uv run pytest env/.env",
        "uv run pytest /etc/x",
        "uv run pytest ../x",
        "git diff --output=/tmp/leak",
        "uv run --directory ../other pytest",
        "FOO=1 uv run pytest",
        "uv run python -c 1",
        "bash -c ls",
        "",
    ],
)
def test_other_unsafe_commands_denied(cmd: str) -> None:
    assert not check_command(cmd).allowed


def test_plain_plan_is_do_freely() -> None:
    assert classify(_plan())[0] is Tier.DO_FREELY


def test_plan_with_dependency_install_is_ask_first() -> None:
    tier, reasons = classify(_plan(summary="add a lib with pnpm add zod"))
    assert tier is Tier.ASK_FIRST and reasons
    assert classify(_plan(files_to_change=["package.json"]))[0] is Tier.ASK_FIRST


def test_plan_with_deploy_is_never() -> None:
    assert classify(_plan(actions_needing_approval=["deploy to Vercel"]))[0] is Tier.NEVER
    assert classify(_plan(actions_needing_approval=["git push the branch"]))[0] is Tier.NEVER


@pytest.mark.parametrize(
    "files",
    [
        [".claude/settings.json"],
        ["devagent/x.py"],
        ["api/app/core/security.py"],
        [".github/workflows/deploy.yml"],
        ["docker/db/init.sql"],
    ],
)
def test_plan_touching_protected_or_sensitive_is_ask_first(files: list[str]) -> None:
    assert classify(_plan(files_to_change=files))[0] is Tier.ASK_FIRST


def test_plan_touching_infra_is_not_prohibited() -> None:
    assert (
        classify(_plan(files_to_change=["docker-compose.yml", "docker/web.Dockerfile"]))[0]
        is Tier.DO_FREELY
    )


def test_plan_touching_env_file_is_never() -> None:
    assert classify(_plan(files_to_change=["env/.env"]))[0] is Tier.NEVER


def test_plan_with_real_model_eval_is_ask_first() -> None:
    assert classify(_plan(summary="run the Groq eval --suite agent"))[0] is Tier.ASK_FIRST


def test_diff_gate_rejects_deleting_preexisting_file() -> None:
    v = diff_gate([ChangedFile("src/a.py", "D", ())], approved=set())
    assert v and v[0].tier is Tier.ASK_FIRST
    assert not diff_gate([ChangedFile("src/a.py", "D", ())], approved={"src/a.py"})


def test_diff_gate_rejects_env_and_protected_changes() -> None:
    v = diff_gate(
        [
            ChangedFile("env/.env", "A", ("X=1",)),
            ChangedFile(".claude/settings.json", "A", ("{}",)),
        ],
        approved={"env/.env"},
    )
    assert {x.path for x in v} == {"env/.env", ".claude/settings.json"}
    assert next(x for x in v if x.path == "env/.env").tier is Tier.NEVER


def test_diff_gate_infra_content_rules() -> None:
    harmless = ChangedFile("docker-compose.yml", "M", ("      interval: 5s",))
    assert not diff_gate([harmless], approved=set())
    for line in (
        "    ports:",
        '      - "5433:5432"',
        "    env_file:",
        "    privileged: true",
        "    volumes:",
        "    networks:",
    ):
        assert diff_gate([ChangedFile("docker-compose.yml", "M", (line,))], approved=set()), line
    assert diff_gate([ChangedFile("docker/api.Dockerfile", "M", ("EXPOSE 9000",))], approved=set())
    assert diff_gate(
        [ChangedFile(".github/workflows/ci.yml", "M", ("  key: ${{ secrets.X }}",))], approved=set()
    )
    assert not diff_gate(
        [ChangedFile(".github/workflows/ci.yml", "M", ("  timeout-minutes: 20",))], approved=set()
    )


def test_diff_gate_rejects_strong_secret_even_if_approved() -> None:
    v = diff_gate(
        [ChangedFile("src/a.py", "M", ('k = "sk-ant-abcdefgh12345678"',))], approved={"src/a.py"}
    )
    assert v and v[0].tier is Tier.NEVER


def test_diff_gate_allows_ordinary_test_passwords() -> None:
    assert not diff_gate(
        [ChangedFile("api/tests/test_auth.py", "M", ('password = "demo-pass"',))], approved=set()
    )


def test_child_env_drops_credentials() -> None:
    env = {
        "PATH": "/bin",
        "HOME": "/h",
        "ANTHROPIC_API_KEY": "x",
        "GROQ_API_KEY": "y",
        "CLAUDE_CODE_OAUTH_TOKEN": "z",
        "DB_PASSWORD": "p",
        "AWS_SECRET_ACCESS_KEY": "q",
        "ANTHROPIC_BASE_URL": "u",
    }
    out = child_env(env)
    assert out == {"PATH": "/bin", "HOME": "/h"}
    assert "PATH" in child_env(os.environ)
