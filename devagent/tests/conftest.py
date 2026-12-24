import copy
import subprocess
from pathlib import Path
from typing import Any

import pytest


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A throwaway git repo on branch `main` with one commit and a passing base test."""
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    git(r, "config", "user.name", "Test")
    git(r, "config", "user.email", "test@example.invalid")
    git(r, "config", "commit.gpgsign", "false")
    (r / "tests").mkdir()
    (r / "tests" / "base.sh").write_text("exit 0\n")
    (r / "README.md").write_text("hi\n")
    (r / ".gitignore").write_text(".devagent/\n")
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "init")
    return r


FIXTURES = Path(__file__).parent / "fixtures"
RED_GATE = 'for t in "$@"; do sh "$t" || exit 1; done'
SUITE_GATE = 'for t in tests/*.sh; do sh "$t" || exit 1; done'


TEST_IMAGE = "devagent-test-sandbox"
TEST_DOCKERFILE = FIXTURES / "sandbox.Dockerfile"
SANDBOX_TOML = (
    f'[sandbox]\nimage = "{TEST_IMAGE}"\ndockerfile = "{TEST_DOCKERFILE}"\n'
    'memory = "256m"\ncpus = "1"\npids = 128\ntmpfs_mb = 16\n'
)


def config_toml(worktree_root: Path, **limits: int) -> str:
    lim = "".join(f"{k} = {v}\n" for k, v in limits.items())
    return (
        f'base_branch = "main"\nworktree_root = "{worktree_root}"\n'
        f"[limits]\n{lim}"
        f'[[red_gates]]\nname = "new-tests"\ncommand = ["sh", "-c", \'{RED_GATE}\', "sh", '
        f'"{{tests}}"]\n'
        f'[[gates]]\nname = "suite"\ncommand = ["sh", "-c", \'{SUITE_GATE}\']\n'
        f"{SANDBOX_TOML}"
    )


@pytest.fixture(scope="session")
def sandbox_image(tmp_path_factory: pytest.TempPathFactory) -> str:
    """The real test image. No Docker means these tests fail: they are never skipped."""
    from devagent.sandbox import build_image

    log = tmp_path_factory.mktemp("sandbox") / "build.log"
    return build_image(TEST_DOCKERFILE.read_bytes(), [], TEST_IMAGE, log)


@pytest.fixture
def env_factory(repo: Path, tmp_path: Path):  # type: ignore[no-untyped-def]
    from tests.harness import BASE, Env

    def make(s: dict[str, Any] | None = None, **limits: int) -> Env:
        return Env(repo, tmp_path, s or copy.deepcopy(BASE), **limits)

    return make


@pytest.fixture
def cli(repo: Path, tmp_path: Path, sandbox_image: str):  # type: ignore[no-untyped-def]
    """Factory for the subprocess CLI driver used by the acceptance tests."""
    from tests.test_cli_e2e import BASE, Cli

    def make(script: dict[str, Any] | None = None, extra_toml: str = "", **limits: int) -> Cli:
        return Cli(repo, tmp_path, script or copy.deepcopy(BASE), extra_toml, **limits)

    return make
