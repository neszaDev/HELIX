from pathlib import Path

import pytest

from devagent.config import Config, ConfigError, Limits, load_config
from tests.conftest import SANDBOX_TOML


def test_defaults_match_architecture() -> None:
    lim = Limits()
    assert (lim.tasks_per_run, lim.fix_attempts, lim.transient_retries) == (5, 3, 1)
    assert (lim.session_timeout_s, lim.task_timeout_s, lim.sessions_per_run) == (1800, 7200, 40)


def test_override_from_toml(tmp_path: Path) -> None:
    f = tmp_path / "c.toml"
    f.write_text(
        'base_branch = "main"\nworktree_root = "wt"\n'
        "[limits]\ntasks_per_run = 2\n"
        '[[gates]]\nname = "unit"\ncommand = ["true"]\n'
        '[[red_gates]]\nname = "new"\ncommand = ["sh", "{tests}"]\nmatch = "tests/**"\n'
        + SANDBOX_TOML  # gates that run repository code need one (§15)
    )
    cfg = load_config(f, repo=tmp_path)
    assert isinstance(cfg, Config)
    assert cfg.limits.tasks_per_run == 2 and cfg.limits.fix_attempts == 3
    assert cfg.base_branch == "main"
    assert cfg.worktree_root == (tmp_path / "wt").resolve()
    assert cfg.state_dir == (tmp_path / ".devagent").resolve()
    assert cfg.gates[0].name == "unit" and cfg.gates[0].classes == frozenset({"any"})
    assert cfg.red_gates[0].match == "tests/**"
    assert cfg.discovery_ref == "main"  # discovery reads the base branch unless configured


@pytest.mark.parametrize("value", [0, -1, "x"])
def test_rejects_non_positive_limit(tmp_path: Path, value: object) -> None:
    f = tmp_path / "c.toml"
    rendered = f'"{value}"' if isinstance(value, str) else str(value)
    f.write_text(f'base_branch = "main"\n[limits]\nfix_attempts = {rendered}\n')
    with pytest.raises(ConfigError):
        load_config(f, repo=tmp_path)


def test_rejects_unknown_limit(tmp_path: Path) -> None:
    f = tmp_path / "c.toml"
    f.write_text('base_branch = "main"\n[limits]\nretries_forever = 1\n')
    with pytest.raises(ConfigError):
        load_config(f, repo=tmp_path)


def test_repo_config_loads() -> None:
    repo = Path(__file__).resolve().parents[2]
    cfg = load_config(repo / "devagent" / "config.toml", repo=repo)
    assert cfg.base_branch == "m9-deploy-readiness"
    assert cfg.worktree_root == (repo.parent / "Customer_support.worktrees").resolve()
    assert not cfg.worktree_root.is_relative_to(repo)
    assert cfg.limits == Limits()
    assert {g.name for g in cfg.red_gates} == {"api-new-tests", "web-new-tests"}
    assert "api-pytest" in {g.name for g in cfg.gates}
    assert cfg.discovery_ref == "HEAD"  # discovery follows the checkout (A1)


# N2 (discovery 2026-12-24): a compose gate can never name the developer's default project.
@pytest.mark.parametrize(
    "cmd",
    [
        '["docker", "compose", "up", "-d"]',
        '["docker", "compose", "-p", "helix", "up"]',
        '["docker", "compose", "--project-name", "helix-dev", "-f", "x.yml", "up"]',
    ],
)
def test_compose_gate_must_name_the_isolated_project(tmp_path: Path, cmd: str) -> None:
    (tmp_path / "c.toml").write_text(
        f'base_branch = "m"\n[[gates]]\nname = "stack"\ncommand = {cmd}\n'
        'unsupported = "no socket"\n'
    )
    with pytest.raises(ConfigError, match="helix-e2e"):
        load_config(tmp_path / "c.toml", repo=tmp_path)


def test_compose_gate_on_the_isolated_project_loads(tmp_path: Path) -> None:
    (tmp_path / "c.toml").write_text(
        'base_branch = "m"\n[[gates]]\nname = "stack"\n'
        'command = ["docker", "compose", "-p", "helix-e2e", "-f",'
        ' "docker-compose.yml", "-f", "docker/compose.e2e.yml", "up"]\nunsupported = "no socket"\n'
    )
    assert load_config(tmp_path / "c.toml", repo=tmp_path).gates[0].name == "stack"


def test_repo_config_has_no_gate_on_the_default_stack() -> None:
    repo = Path(__file__).resolve().parents[2]
    cfg = load_config(repo / "devagent" / "config.toml", repo=repo)
    stack = {g.name: g for g in cfg.gates}["stack-up"]
    assert stack.command[stack.command.index("-p") + 1] == "helix-e2e"
    assert {g.name for g in cfg.gates if "infra" in g.classes} >= {"stack-up", "smoke"}


def test_repo_config_builds_the_web_app_offline() -> None:
    # N8a: fonts are captured into the image from layout.tsx, so the build runs with no network
    repo = Path(__file__).resolve().parents[2]
    cfg = load_config(repo / "devagent" / "config.toml", repo=repo)
    gates = {g.name: g for g in cfg.gates}
    assert gates["web-build"].unsupported is None
    assert gates["bundle-secrets"].unsupported is None
    assert cfg.sandbox is not None and "src/app/layout.tsx" in cfg.sandbox.build_files
    assert gates["web-build"].command[0] == "/opt/fonts/with-fonts"
    assert "NEXT_FONT_GOOGLE_MOCKED_RESPONSES=" in (repo / cfg.sandbox.dockerfile).read_text()
