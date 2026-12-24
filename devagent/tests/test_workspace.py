from pathlib import Path

import pytest

from devagent.workspace import GitError, Workspaces
from tests.conftest import git


@pytest.fixture
def ws_mgr(repo: Path, tmp_path: Path) -> Workspaces:
    return Workspaces(repo, tmp_path / "worktrees")


def test_create_makes_branch_and_worktree_outside_repo(ws_mgr: Workspaces, repo: Path) -> None:
    ws = ws_mgr.create("t1", "Fix the Thing!", "main")
    assert ws.branch == "agent/t1-fix-the-thing"
    assert ws.path.is_dir() and not ws.path.is_relative_to(repo)
    assert git(ws.path, "rev-parse", "--abbrev-ref", "HEAD") == ws.branch
    assert ws.base_sha == git(repo, "rev-parse", "main")


def test_worktree_root_inside_repo_refused(repo: Path) -> None:
    with pytest.raises(GitError):
        Workspaces(repo, repo / ".worktrees")


def test_create_is_idempotent(ws_mgr: Workspaces) -> None:
    a = ws_mgr.create("t1", "x", "main")
    (a.path / "f.txt").write_text("keep me")
    b = ws_mgr.create("t1", "x", "main")
    assert a == b and (b.path / "f.txt").read_text() == "keep me"


def test_create_recreates_missing_worktree_on_existing_branch(
    ws_mgr: Workspaces, repo: Path
) -> None:
    a = ws_mgr.create("t1", "x", "main")
    (a.path / "f.txt").write_text("1")
    ws_mgr.commit(a, "feat: f", "t1", "0" * 64)
    import shutil

    shutil.rmtree(a.path)
    b = ws_mgr.create("t1", "x", "main")
    assert (b.path / "f.txt").read_text() == "1" and b.base_sha == a.base_sha


def test_commit_adds_trailer_and_is_idempotent(ws_mgr: Workspaces) -> None:
    ws = ws_mgr.create("t1", "x", "main")
    (ws.path / "f.txt").write_text("1")
    sha = ws_mgr.commit(ws, "feat: f", "t1", "ab" * 32)
    body = git(ws.path, "log", "-1", "--format=%B")
    assert "Devagent-Task: t1" in body and f"Devagent-Audit-Head: {'ab' * 32}" in body
    assert ws_mgr.commit(ws, "feat: f", "t1", "cd" * 32) == sha
    assert git(ws.path, "rev-list", "--count", f"{ws.base_sha}..HEAD") == "1"


def test_commit_with_nothing_to_commit_raises(ws_mgr: Workspaces) -> None:
    ws = ws_mgr.create("t1", "x", "main")
    with pytest.raises(GitError, match="nothing to commit"):
        ws_mgr.commit(ws, "feat: none", "t1", "0" * 64)


def test_changed_files_reports_added_modified_deleted(ws_mgr: Workspaces) -> None:
    ws = ws_mgr.create("t1", "x", "main")
    (ws.path / "new file.txt").write_text("added line\n")
    (ws.path / "README.md").write_text("changed\n")
    (ws.path / "tests" / "base.sh").unlink()
    got = {c.path: c for c in ws_mgr.changed_files(ws)}
    assert {p: c.status for p, c in got.items()} == {
        "new file.txt": "A",
        "README.md": "M",
        "tests/base.sh": "D",
    }
    assert "added line" in got["new file.txt"].lines
    assert {"hi", "changed"} <= set(got["README.md"].lines)


def test_inspect_reports_state(ws_mgr: Workspaces) -> None:
    ws = ws_mgr.create("t1", "x", "main")
    st = ws_mgr.inspect(ws, "t1")
    assert st.exists and st.branch_exists and not st.dirty and st.trailer_sha is None
    (ws.path / "f.txt").write_text("1")
    assert ws_mgr.inspect(ws, "t1").dirty
    sha = ws_mgr.commit(ws, "feat", "t1", "0" * 64)
    st = ws_mgr.inspect(ws, "t1")
    assert st.trailer_sha == sha and st.extra_commits == 0 and not st.dirty


def test_inspect_counts_foreign_commits(ws_mgr: Workspaces) -> None:
    ws = ws_mgr.create("t1", "x", "main")
    (ws.path / "g.txt").write_text("1")
    git(ws.path, "add", "-A")
    git(ws.path, "commit", "-q", "-m", "manual")
    assert ws_mgr.inspect(ws, "t1").extra_commits == 1


def test_repo_clean_ignores_untracked(ws_mgr: Workspaces, repo: Path) -> None:
    (repo / "untracked.txt").write_text("x")
    assert ws_mgr.repo_clean()
    (repo / "README.md").write_text("dirty")
    assert not ws_mgr.repo_clean()


def test_module_exposes_no_merge_push_delete() -> None:
    names = [n.lower() for n in dir(Workspaces) if not n.startswith("_")]
    for bad in ("merge", "push", "delete", "remove", "reset", "rebase"):
        assert not any(bad in n for n in names), bad
