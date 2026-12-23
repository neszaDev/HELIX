"""In-process orchestrator harness shared by the orchestrator and recovery tests."""

import copy
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from devagent.config import Config, load_config
from devagent.orchestrator import Orchestrator
from devagent.runtime.mock import MockRuntime
from devagent.states import State
from devagent.store import Store
from devagent.verify import _run_one
from devagent.workspace import Workspaces
from tests.conftest import FIXTURES, config_toml, git

BASE = json.loads((FIXTURES / "mock_script.json").read_text())


class HostExecutor:
    """TEST ONLY: runs gates on the host. Never reachable from config or the CLI (§15).

    The in-process orchestrator tests use it so they test the state machine, not Docker; the
    subprocess CLI tests and tests/test_sandbox_docker.py use the real DockerSandbox.
    """

    def workdir(self, worktree: Path) -> str:
        return str(worktree)

    def preflight(self, worktree: Path) -> str | None:
        return None

    def reap(self) -> list[str]:
        return []

    def run(
        self,
        argv: Sequence[str],
        worktree: Path,
        cwd_rel: str,
        timeout_s: int,
        log: Path,
        services: Sequence[str] = (),
    ) -> tuple[int | None, str]:
        try:
            return _run_one(list(argv), worktree / cwd_rel, timeout_s, log)
        except FileNotFoundError:
            return 127, f"{argv[0]} not found"


class Env:
    def __init__(self, repo: Path, tmp: Path, script: dict[str, Any], **limits: int) -> None:
        (tmp / "c.toml").write_text(config_toml(tmp / "wt", **limits))
        self.config: Config = load_config(tmp / "c.toml", repo=repo)
        self.repo = repo
        self.store = Store.open(self.config.state_dir / "state.db")
        self.runtime = MockRuntime(script)
        self.ws = Workspaces(repo, self.config.worktree_root)
        self.orch = Orchestrator(
            self.store, self.runtime, self.ws, self.config, executor=HostExecutor()
        )
        self.run_id = self.store.create_run("main", "mock", {})
        self.store.set_state(self.run_id, State.ORIENT, "start")

    def go(self) -> State:
        return self.orch.run(self.run_id)

    def run_row(self) -> Any:
        return self.store.get_run(self.run_id)

    def q(self, sql: str, *args: Any) -> list[Any]:
        return list(self.store.db.execute(sql, args))

    def agent_commits(self) -> list[str]:
        out = git(self.repo, "log", "--all", "--format=%H", "-F", "--grep=Devagent-Task:")
        return out.splitlines()


def script(**overrides: list[dict[str, Any]]) -> dict[str, Any]:
    s = copy.deepcopy(BASE)
    for k, v in overrides.items():
        s["default"][k.replace("__", ".")] = v
    return s


def dev(phase: str, edits: dict[str, Any] | None = None, **extra: Any) -> dict[str, Any]:
    step: dict[str, Any] = {
        "output": {"phase": phase, "files_changed": [], "tests_touched": [], "notes": "", **extra}
    }
    if edits:
        step["edits"] = edits
    return step
