"""Git worktree manager (AD-06, AD-12). One branch and one worktree per task, outside the repo.

There is deliberately no merge, push, branch-delete, reset or worktree-remove function:
integration is a human action.
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from devagent.policy import ChangedFile, child_env, host_git_env, is_env_file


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


# Host git never trusts config the worktree could have planted (review S1): hooks, fsmonitor
# and submodule recursion are off, and the git dir is pinned, so nothing is discovered.
SAFE_GIT = (
    "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
    "-c", "submodule.recurse=false", "-c", "core.untrackedCache=false",
)  # fmt: skip


WARN = "do not run git in this worktree until a human has checked it"


def _bare_shaped(d: Path) -> bool:
    # git's own test for a git dir: HEAD (a file or any symlink), then objects/ and refs/, or a
    # commondir that holds them (review R2, third verification V1)
    head = d / "HEAD"
    if not (head.is_file() or head.is_symlink()):
        return False
    return (d / "commondir").exists() or ((d / "objects").is_dir() and (d / "refs").is_dir())


def git_metadata_in(worktree: Path) -> str | None:
    """The first git dir below the worktree other than its own root gitfile, if any: a `.git`
    entry in any case, or a directory shaped like a bare repository."""
    root = worktree / ".git"
    if root.is_symlink() or (root.exists() and not root.is_file()):
        return ".git"
    for top, dirs, files in os.walk(worktree):
        dirs.sort()
        for name in sorted(dirs + files):
            rel = (Path(top) / name).relative_to(worktree)
            if rel.as_posix() != ".git" and any(p.casefold() == ".git" for p in rel.parts):
                return rel.as_posix()
            if name in dirs and _bare_shaped(Path(top) / name):
                return rel.as_posix()
    return None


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
            ws = Workspace(path, branch, fork)
            self.guard(ws)  # on the branch, registered, nothing planted
            return ws
        if path.exists():
            raise GitError(f"{path} exists but branch {branch} does not")
        self.root.mkdir(parents=True, exist_ok=True)
        self._git("worktree", "add", "-q", "-b", branch, str(path), base_sha)
        return Workspace(path, branch, base_sha)

    def _admin_dir(self, ws: Workspace) -> Path:
        """The worktree's git dir, found from the main repo's own `.git`, never the worktree."""
        common = Path(self._git("rev-parse", "--path-format=absolute", "--git-common-dir"))
        want = ws.path.resolve() / ".git"
        admin_root = common.resolve() / "worktrees"
        for d in sorted(admin_root.iterdir()) if admin_root.is_dir() else []:
            g = d / "gitdir"
            if g.is_file() and Path(g.read_text().strip()) == want:
                return d
        raise GitError(f"{ws.path} is not a registered worktree of {self.repo}")

    def guard(self, ws: Workspace) -> Path:
        """Refuse a worktree that is not the task's own or holds planted git metadata (C1, S1).

        Reads files only; no git command runs inside the worktree before this passes.
        """
        planted = git_metadata_in(ws.path)
        if planted:
            raise GitError(f"git metadata at {planted} in the worktree: {WARN}")
        gitfile = ws.path / ".git"
        if not gitfile.is_file():
            raise GitError(f"{ws.path} is not a linked worktree (its .git is not a gitfile)")
        admin = self._admin_dir(ws)
        if gitfile.read_text().strip() != f"gitdir: {admin}":
            raise GitError(f"the gitfile of {ws.path} points somewhere else: {WARN}")
        head = (admin / "HEAD").read_text().strip()
        if head != f"ref: refs/heads/{ws.branch}":
            raise GitError(f"worktree {ws.path} is on {head!r}, not {ws.branch}")
        return admin

    def _identity(self) -> list[str]:
        """The author's commit identity, read in the main repo, passed explicitly because host
        git in a worktree reads no global config."""
        out: list[str] = []
        for key in ("user.name", "user.email"):
            value = self._git("config", key, check=False)
            if value:
                out += ["-c", f"{key}={value}"]
        return out

    def host_git(self, ws: Workspace) -> list[str]:
        """argv for host git in `ws`: pinned git dir and work tree, unsafe config off, and no
        global or system config, whose filter drivers a planted `.gitattributes` could invoke
        (review R3)."""
        admin = self.guard(ws)
        return [
            "env", "GIT_CONFIG_GLOBAL=/dev/null", "GIT_CONFIG_NOSYSTEM=1",
            "git", *SAFE_GIT, f"--git-dir={admin}", f"--work-tree={ws.path}",
        ]  # fmt: skip

    def _wt(self, ws: Workspace, *args: str, check: bool = True, stdin: str | None = None) -> str:
        proc = subprocess.run(
            [*self.host_git(ws), *args],
            cwd=ws.path,
            capture_output=True,
            text=True,
            input=stdin,
            env=host_git_env(),
            check=False,
        )
        if check and proc.returncode != 0:
            raise GitError(f"git {' '.join(args[:2])} failed: {proc.stderr.strip()[:500]}")
        return proc.stdout.strip()

    def assert_own(self, ws: Workspace) -> None:
        self.guard(ws)

    def changed_files(self, ws: Workspace) -> list[ChangedFile]:
        """Everything that differs from the fork point: committed, staged, unstaged, untracked."""
        self._wt(ws, "add", "-A")
        out: list[ChangedFile] = []
        raw = self._wt(ws, "diff", "--cached", "--name-status", "--no-renames", "-z", ws.base_sha)
        parts = [p for p in raw.split("\0") if p]
        for status, path in zip(parts[0::2], parts[1::2], strict=True):
            patch = self._wt(ws, "diff", "--cached", "--no-renames", "-U0", ws.base_sha, "--", path)
            lines = tuple(
                ln[1:]
                for ln in patch.splitlines()
                if ln[:1] in "+-" and not ln.startswith(("+++", "---"))
            )
            out.append(ChangedFile(path, status[0], lines))
        return out

    def diff_text(self, ws: Workspace) -> str:
        self._wt(ws, "add", "-A")
        return self._wt(ws, "diff", "--cached", ws.base_sha)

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
        self._wt(ws, "add", "-A")
        return self._wt(ws, "write-tree")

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
        self._wt(ws, "add", "-A")
        staged = subprocess.run(
            [*self.host_git(ws), "diff", "--cached", "--quiet"],
            cwd=ws.path,
            env=host_git_env(),
            check=False,
        )
        if staged.returncode == 0:
            raise GitError("nothing to commit")
        body = f"{message}\n\nDevagent-Task: {task_id}\nDevagent-Audit-Head: {audit_head}\n"
        self._wt(ws, *self._identity(), "commit", "-q", "-F", "-", stdin=body)
        return self._wt(ws, "rev-parse", "HEAD")

    def inspect(self, ws: Workspace, task_id: str) -> WorkspaceState:
        branch_sha = self.rev(f"refs/heads/{ws.branch}")
        exists = (ws.path / ".git").exists()
        dirty = exists and self._wt(ws, "status", "--porcelain") != ""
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
