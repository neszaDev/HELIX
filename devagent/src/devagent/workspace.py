"""Git worktree manager (AD-06, AD-12). One branch and one worktree per task, outside the repo.

There is deliberately no merge, push, branch-delete, reset or worktree-remove function:
integration is a human action.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from devagent.policy import ChangedFile, child_env, is_env_file


class GitError(RuntimeError):
    pass


@dataclass(frozen=True)
class Workspace:
    path: Path
    branch: str
    base_sha: str


@dataclass(frozen=True)
class WorkspaceState:
    exists: bool
    branch_exists: bool
    head_sha: str | None
    dirty: bool
    trailer_sha: str | None
    extra_commits: int  # commits on the branch beyond base that are not this task's commit


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:40].rstrip("-") or "task"


class Workspaces:
    def __init__(self, repo: Path, root: Path) -> None:
        self.repo = repo.resolve()
        self.root = root.resolve()
        if self.root.is_relative_to(self.repo):
            raise GitError(f"worktree root {self.root} must be outside the repo {self.repo}")

    def _git(self, *args: str, cwd: Path | None = None, check: bool = True) -> str:
        proc = subprocess.run(
            ["git", *args],
            cwd=cwd or self.repo,
            capture_output=True,
            text=True,
            env=child_env(),
            check=False,
        )
        if check and proc.returncode != 0:
            raise GitError(f"git {' '.join(args[:2])} failed: {proc.stderr.strip()[:500]}")
        return proc.stdout.strip()

    def rev(self, ref: str) -> str | None:
        out = self._git("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", check=False)
        return out or None

    def read_at(self, ref: str, path: str) -> str | None:
        """A tracked file's text at `ref` (None if absent). Env files are never read."""
        if is_env_file(path):
            return None
        proc = subprocess.run(
            ["git", "show", f"{ref}:{path}"],
            cwd=self.repo,
            capture_output=True,
            text=True,
            env=child_env(),
            check=False,
        )
        return proc.stdout if proc.returncode == 0 else None

    def grep_at(self, ref: str, pattern: str, paths: list[str], *flags: str) -> list[str]:
        """`git grep` over the tree at `ref`; env files are excluded before git opens them."""
        out = self._git(
            "-c",
            "core.quotePath=false",  # unquoted paths, so is_env_file sees real names
            "grep",
            "-I",
            *flags,
            "-e",
            pattern,
            ref,
            "--",
            *paths,
            ":(exclude,icase,glob)**/.env",
            ":(exclude,icase,glob)**/.env.*",
            check=False,
        )
        prefix = f"{ref}:"
        lines = [ln.removeprefix(prefix) for ln in out.splitlines()]
        return [ln for ln in lines if ln and not is_env_file(ln.split(":", 1)[0])]

    def repo_clean(self) -> bool:
        return self._git("status", "--porcelain", "--untracked-files=no") == ""

    def path_for(self, task_id: str) -> Path:
        return self.root / task_id

    def create(self, task_id: str, slug: str, base: str) -> Workspace:
        branch = f"agent/{task_id}-{slugify(slug)}"
        path = self.path_for(task_id)
        base_sha = self.rev(base)
        if base_sha is None:
            raise GitError(f"base branch {base!r} does not exist")
        if self.rev(f"refs/heads/{branch}"):
            fork = self._git("merge-base", base, branch)
            if not (path / ".git").exists():
                self._git("worktree", "prune")
                self.root.mkdir(parents=True, exist_ok=True)
                self._git("worktree", "add", "-q", str(path), branch)
            elif self._git("rev-parse", "--abbrev-ref", "HEAD", cwd=path) != branch:
                raise GitError(f"{path} exists but is not on {branch}")
            return Workspace(path, branch, fork)
        if path.exists():
            raise GitError(f"{path} exists but branch {branch} does not")
        self.root.mkdir(parents=True, exist_ok=True)
        self._git("worktree", "add", "-q", "-b", branch, str(path), base_sha)
        return Workspace(path, branch, base_sha)

    def assert_own(self, ws: Workspace) -> None:
        """Refuse a worktree whose git dir or branch is not the task's own (review C1)."""
        if not (ws.path / ".git").is_file():
            raise GitError(f"{ws.path} is not a linked worktree (its .git is not a gitfile)")
        common = Path(
            self._git("rev-parse", "--path-format=absolute", "--git-common-dir", cwd=ws.path)
        ).resolve()
        own = Path(self._git("rev-parse", "--absolute-git-dir", cwd=ws.path)).resolve()
        main = Path(self._git("rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
        head = self._git("symbolic-ref", "-q", "HEAD", cwd=ws.path, check=False)
        if common != main or own == main or not own.is_relative_to(main / "worktrees"):
            raise GitError(f"worktree {ws.path} points at a foreign git dir {own}")
        if head != f"refs/heads/{ws.branch}":
            raise GitError(f"worktree {ws.path} is on {head or 'a detached HEAD'}, not {ws.branch}")

    def changed_files(self, ws: Workspace) -> list[ChangedFile]:
        """Everything that differs from the fork point: committed, staged, unstaged, untracked."""
        self.assert_own(ws)
        self._git("add", "-A", cwd=ws.path)
        out: list[ChangedFile] = []
        raw = self._git(
            "diff", "--cached", "--name-status", "--no-renames", "-z", ws.base_sha, cwd=ws.path
        )
        parts = [p for p in raw.split("\0") if p]
        for status, path in zip(parts[0::2], parts[1::2], strict=True):
            patch = self._git(
                "diff", "--cached", "--no-renames", "-U0", ws.base_sha, "--", path, cwd=ws.path
            )
            lines = tuple(
                ln[1:]
                for ln in patch.splitlines()
                if ln[:1] in "+-" and not ln.startswith(("+++", "---"))
            )
            out.append(ChangedFile(path, status[0], lines))
        return out

    def diff_text(self, ws: Workspace) -> str:
        self.assert_own(ws)
        self._git("add", "-A", cwd=ws.path)
        return self._git("diff", "--cached", ws.base_sha, cwd=ws.path)

    def audit_anchors(self) -> list[tuple[str, str]]:
        """(task id, `Devagent-Audit-Head`) of every agent commit; ORIENT checks this DB's."""
        out = self._git(
            "log",
            "--branches=agent/*",
            "--format=%(trailers:key=Devagent-Task,valueonly,separator=%x2C)%x09"
            "%(trailers:key=Devagent-Audit-Head,valueonly,separator=%x2C)",
            check=False,
        )
        pairs = set()
        for ln in out.splitlines():
            tid, _, head = ln.partition("\t")
            if tid.strip() and head.strip():
                pairs.add((tid.split(",")[0].strip(), head.split(",")[0].strip()))
        return sorted(pairs)

    def staged_tree(self, ws: Workspace) -> str:
        """Stage everything and return the tree id the task commit must hold."""
        self.assert_own(ws)
        self._git("add", "-A", cwd=ws.path)
        return self._git("write-tree", cwd=ws.path)

    def commit_facts(self, sha: str) -> tuple[list[str], str]:
        parents, _, tree = self._git("show", "-s", "--format=%P%x09%T", sha).partition("\t")
        return parents.split(), tree.strip()

    def find_task_commit(self, ws: Workspace, task_id: str) -> str | None:
        out = self._git(
            "log",
            "--format=%H",
            "-F",
            f"--grep=Devagent-Task: {task_id}",
            f"{ws.base_sha}..{ws.branch}",
        )
        return out.splitlines()[0] if out else None

    def commit(self, ws: Workspace, message: str, task_id: str, audit_head: str) -> str:
        existing = self.find_task_commit(ws, task_id)
        if existing:
            return existing
        self.assert_own(ws)
        self._git("add", "-A", cwd=ws.path)
        staged = subprocess.run(
            ["git", "diff", "--cached", "--quiet"], cwd=ws.path, env=child_env(), check=False
        )
        if staged.returncode == 0:
            raise GitError("nothing to commit")
        body = f"{message}\n\nDevagent-Task: {task_id}\nDevagent-Audit-Head: {audit_head}\n"
        proc = subprocess.run(
            ["git", "commit", "-q", "-F", "-"],
            cwd=ws.path,
            input=body,
            capture_output=True,
            text=True,
            env=child_env(),
            check=False,
        )
        if proc.returncode != 0:
            raise GitError(f"git commit failed: {proc.stderr.strip()[:500]}")
        return self._git("rev-parse", "HEAD", cwd=ws.path)

    def inspect(self, ws: Workspace, task_id: str) -> WorkspaceState:
        branch_sha = self.rev(f"refs/heads/{ws.branch}")
        exists = (ws.path / ".git").exists()
        dirty = exists and self._git("status", "--porcelain", cwd=ws.path) != ""
        trailer = self.find_task_commit(ws, task_id) if branch_sha else None
        total = (
            int(self._git("rev-list", "--count", f"{ws.base_sha}..{ws.branch}"))
            if branch_sha
            else 0
        )
        return WorkspaceState(
            exists,
            branch_sha is not None,
            branch_sha,
            dirty,
            trailer,
            total - (1 if trailer else 0),
        )
