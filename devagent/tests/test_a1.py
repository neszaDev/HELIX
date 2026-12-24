"""A1 acceptance tests AT-11..AT-17 (docs/agent/A1_PLAN.md §2).

Throwaway git repos, fake gates and the mock runtime only: no Claude, Groq or network.
"""

from __future__ import annotations

import copy
import json
import signal
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from devagent.runtime.base import Assignment, SessionResult
from devagent.tasks import discover, enqueue
from devagent.workspace import Workspaces
from tests.conftest import git
from tests.test_cli_e2e import BASE, Cli

FAKE_SECRET = "gsk_" + "Z" * 40

PROGRESS = """# Progress

## 2026-01-01 · M1

- did things

## Definition of Done (master prompt §11)

- [x] Product documentation exists
- [ ] Evaluation dataset runs successfully against Groq within the free quota
- [ ] Health check endpoint reports readiness
"""

BRIEF = """# Brief

## 9. Open work (backlog)

**Next actions, in recommended order**
1. Run `--suite agent` against Groq on a day with untouched quota (needs the author's go-ahead).
2. Deployment: blocked on explicit approval. Provision the services.

**Deferred minors recorded in `docs/PROGRESS.md`** (verify each against the code first):
- Auth/platform (M1): register has no rate limit; no `RateLimit-*` headers.
- RAG/eval (M3): the dataset is saturated (recall 1.0; needs v2).
- Code shortcuts (`grep -rn "shortcut:" api/app src`): forward-only paging on agent runs.

---

## 10. Signals
"""


def seed(repo: Path, env_file: bool = True) -> None:
    files = {
        "docs/PROGRESS.md": PROGRESS,
        "docs/AGENT_LOOP_BRIEF.md": BRIEF,
        ".claude/CLAUDE.md": "# rules\nTDD: failing test first.\n",
        "wiki/log.md": "# Wiki log\n",
        "src/app/runs/page.tsx": "// shortcut: forward-only paging on runs; add back links.\n",
        "api/app/core/limits.py": "# shortcut: no rate limit on register; add one later.\n",
        "src/.env.local": f"# shortcut: secret stuff\nGROQ_API_KEY={FAKE_SECRET}\n",
    }
    if not env_file:  # the sandbox refuses to mount a worktree that holds one (§15)
        del files["src/.env.local"]
    for rel, text in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    git(repo, "add", "-A", "-f")
    git(repo, "commit", "-q", "-m", "seed")


@pytest.fixture
def seeded(repo: Path, tmp_path: Path) -> tuple[Path, Workspaces]:
    seed(repo)
    return repo, Workspaces(repo, tmp_path / "wt")


def test_at11_discovers_every_source_kind_from_the_base_branch(
    seeded: tuple[Path, Workspaces],
) -> None:
    repo, ws = seeded
    (repo / "src" / "wip.ts").write_text("// shortcut: only in the working tree\n")
    found, _excluded = discover(ws, "main")
    kinds = {c.source for c in found}
    assert kinds == {"dod", "shortcut", "deferred_minor", "next_action"}
    refs = {c.source_ref for c in found if c.source == "shortcut"}
    assert refs == {"src/app/runs/page.tsx:1", "api/app/core/limits.py:1"}
    titles = " | ".join(c.title for c in found)
    assert "Health check endpoint reports readiness" in titles
    assert "register has no rate limit" in titles and "RateLimit-" in titles
    assert "RAG/eval (M3): the dataset is saturated (recall 1.0; needs v2)" in titles
    assert "working tree" not in titles
    assert "forward-only paging on agent runs" not in titles  # shortcuts come from code
    minor = next(c for c in found if c.source == "deferred_minor")
    assert "verify" in minor.body.lower()


def test_at12_second_discover_adds_nothing(seeded: tuple[Path, Workspaces], tmp_path: Path) -> None:
    from devagent.store import Store

    _, ws = seeded
    store = Store.open(tmp_path / "s.db")
    found, _ = discover(ws, "main")
    added, existing = enqueue(store, found)
    assert added == len(found) and existing == 0
    titles = sorted(r[0] for r in store.db.execute("select title from tasks"))
    again, _ = discover(ws, "main")
    assert enqueue(store, again) == (0, len(found))
    assert sorted(r[0] for r in store.db.execute("select title from tasks")) == titles
    ev = list(store.db.execute("select detail_json from audit_events where kind='discover'"))
    assert len(ev) == 2


def test_at13_never_tier_items_are_excluded_and_quota_items_go_last(
    seeded: tuple[Path, Workspaces], tmp_path: Path
) -> None:
    from devagent.store import Store

    _, ws = seeded
    found, excluded = discover(ws, "main")
    assert [c.title for c in excluded] and all("eploy" in c.title for c in excluded)
    assert not any("eploy" in c.title for c in found)
    groq = [c for c in found if "Groq" in c.title]
    assert len(groq) == 2 and all(c.priority == 95 for c in groq)
    store = Store.open(tmp_path / "s.db")
    enqueue(store, found, excluded)
    [detail] = [
        json.loads(r[0])
        for r in store.db.execute("select detail_json from audit_events where kind='discover'")
    ]
    assert detail["excluded"] == len(excluded) and detail["added"] == len(found)


def test_at14_env_files_are_never_read(seeded: tuple[Path, Workspaces], tmp_path: Path) -> None:
    from devagent.store import Store

    _, ws = seeded
    found, excluded = discover(ws, "main")
    for c in [*found, *excluded]:
        assert ".env" not in (c.source_ref or "") and "secret stuff" not in c.title
        assert FAKE_SECRET not in c.body
    store = Store.open(tmp_path / "s.db")
    enqueue(store, found, excluded)
    store.db.close()
    assert FAKE_SECRET.encode() not in (tmp_path / "s.db").read_bytes()


class Recording:
    """Wraps a runtime and keeps every assignment it was given."""

    def __init__(self, inner: Any) -> None:
        self.inner, self.name, self.seen = inner, inner.name, []

    def run(self, a: Assignment) -> SessionResult:
        self.seen.append(a)
        return self.inner.run(a)  # type: ignore[no-any-return]


def test_at15_planner_gets_rules_and_candidate_files(
    repo: Path, env_factory: Callable[..., Any]
) -> None:
    seed(repo)
    env = env_factory()
    ws = Workspaces(repo, env.config.worktree_root)
    found, _ = discover(ws, "main")
    shortcut = next(c for c in found if c.source_ref == "api/app/core/limits.py:1")
    enqueue(env.store, [shortcut])
    env.orch.runtime = rec = Recording(env.runtime)
    env.go()
    [plan] = [a for a in rec.seen if a.role == "planner"]
    assert "TDD: failing test first." in plan.inputs["claude_md"]
    assert plan.inputs["source"] == "shortcut"
    assert plan.inputs["source_ref"] == "api/app/core/limits.py:1"
    assert "api/app/core/limits.py" in plan.inputs["candidate_files"]
    assert not any(".env" in f for f in plan.inputs["candidate_files"])


def _discovered_cli(cli: Callable[..., Cli], repo: Path, env_file: bool = False) -> Cli:
    seed(repo, env_file)
    c = cli(tasks_per_run=1)
    out = c("discover")
    assert out.returncode == 0, out.stderr
    return c


def _task_commit(c: Cli) -> str:
    [sha] = c.commits()
    return sha


def test_at16_record_writes_progress_and_wiki_in_the_task_commit(
    cli: Callable[..., Cli], repo: Path
) -> None:
    c = _discovered_cli(cli, repo)
    out = c.start(env={"DEVAGENT_FAULT": "after_record"})
    assert out.returncode == -signal.SIGKILL
    assert c.run()["state"] == "RECORD"
    out = c("resume")
    assert out.returncode == 0, out.stderr
    assert c.run()["state"] == "COMPLETED"
    sha = _task_commit(c)
    files = git(repo, "show", "--name-only", "--format=", sha).splitlines()
    assert "docs/PROGRESS.md" in files and "wiki/log.md" in files
    progress = git(repo, "show", f"{sha}:docs/PROGRESS.md")
    [task] = c.q("select id from tasks where status='DONE'")
    marker = f"devagent task {task['id'][:8]}"
    assert progress.count(marker) == 1  # resume after the kill did not write it twice
    assert progress.index(marker) < progress.index("## Definition of Done")
    assert "PASS" in progress and c.run()["id"][:8] in progress
    wiki = git(repo, "show", f"{sha}:wiki/log.md")
    assert wiki.count(marker) == 1 and "ingest | agent task" in wiki


def test_tracked_env_file_blocks_the_run_instead_of_mounting_it(
    cli: Callable[..., Cli], repo: Path
) -> None:
    c = _discovered_cli(cli, repo, env_file=True)
    out = c.start()
    assert out.returncode == 3, out.stdout + out.stderr
    run = c.run()
    assert run["state"] == "BLOCKED" and "UNVERIFIED" in run["halt_reason"]
    [vr] = c.q("select result, reason from verification_runs")
    assert vr["result"] == "UNVERIFIED" and "env file src/.env.local" in vr["reason"]
    assert c.commits() == []


def test_discover_cli_dry_run_queues_nothing(cli: Callable[..., Cli], repo: Path) -> None:
    seed(repo)
    c = cli()
    out = c("discover", "--dry-run", "--json")
    assert out.returncode == 0, out.stderr
    data = json.loads(out.stdout)
    assert data["new"] and data["excluded"]
    assert not c.db_path.exists() or c.q("select * from tasks") == []


def test_at17_kill_inside_a_transaction_leaves_an_intact_db(
    cli: Callable[..., Cli],
) -> None:
    from devagent.store import Store

    c = cli(copy.deepcopy(BASE))
    c.add("Task one")
    # killed inside the SELECT_TASK -> PLAN write, after the selection itself committed
    out = c.start(env={"DEVAGENT_FAULT": "mid_tx:PLAN"})
    assert out.returncode == -signal.SIGKILL
    db = sqlite3.connect(c.db_path)
    try:
        assert db.execute("pragma integrity_check").fetchone()[0] == "ok"
    finally:
        db.close()
    assert c.run()["state"] == "SELECT_TASK"  # the killed transaction left no partial row
    assert Store.open(c.db_path).verify_audit_chain().ok
    out = c("resume")
    assert out.returncode == 0, out.stderr
    assert c.run()["state"] == "COMPLETED"
    assert [r[0] for r in c.q("select status from tasks")] == ["DONE"]
    assert len(c.commits()) == 1


@pytest.mark.parametrize(
    ("role", "rules"),
    [
        ("planner", ["blocked_reason", "do not change files", "verify", "no_test_reason"]),
        ("developer", ["do not commit", "never weaken", "worktree", "red", "blocked_reason"]),
        ("reviewer", ["diff", "critical", "do not change files", "red"]),
    ],
)
def test_role_prompts_state_the_rules(role: str, rules: list[str]) -> None:
    from devagent.roles import prompt_path

    text = prompt_path(role).read_text().lower()
    for rule in rules:
        assert rule in text, f"{role} prompt lacks {rule!r}"
    assert "env/.env" in text  # every role is told the env files are off limits
