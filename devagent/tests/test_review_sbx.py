"""Regression tests for the independent review of the container sandbox (ARCHITECTURE §15).

S1 CRITICAL: code in the container rewrote the worktree's `.git` gitfile (or planted a nested
`.git`) with `core.fsmonitor`, and the next host git command ran it as the author.
S2 MEDIUM: the pgvector image's VOLUME left an on-disk anonymous volume per run.
S3 MEDIUM: a crash left gate and postgres containers and the network running.
S4 LOW: `sandbox build --ref` built from manifests an agent controls.
S5 LOW: `*.env` and `.envrc` were mounted; a comma in a config path reached `--mount`.
"""

import hashlib
import subprocess
from pathlib import Path

import pytest

from devagent.config import ConfigError, Gate, load_config
from devagent.sandbox import GATE_LABEL, DockerSandbox, env_file_in, git_metadata_in
from devagent.verify import run_gates
from devagent.workspace import GitError, Workspaces
from tests.conftest import SANDBOX_TOML


def _docker(*args: str) -> str:
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=False).stdout


@pytest.fixture
def linked(tmp_path: Path, repo: Path, sandbox_image: str):  # type: ignore[no-untyped-def]
    (tmp_path / "c.toml").write_text(
        f'base_branch = "main"\nworktree_root = "{tmp_path / "wt"}"\n{SANDBOX_TOML}'
    )
    cfg = load_config(tmp_path / "c.toml", repo=repo)
    wss = Workspaces(repo, tmp_path / "wt")
    ws = wss.create("t1", "probe", "main")
    return DockerSandbox(cfg), wss, ws


def _fsmonitor_repo(at: str, marker: Path) -> str:
    """Shell that makes `at` a minimal git dir whose fsmonitor touches a host-only path."""
    return (
        f"mkdir -p {at}/objects {at}/refs/heads && printf 'ref: refs/heads/main\\n' > {at}/HEAD"
        f" && printf '[core]\\n\\trepositoryformatversion = 0\\n\\tfsmonitor = \"touch {marker};"
        f" false\"\\n' > {at}/config"
    )


# ---- S1 ---------------------------------------------------------------------------------------


def test_s1_container_cannot_rewrite_the_gitfile_and_host_git_runs_nothing(
    linked, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    sb, wss, ws = linked
    marker = tmp_path / "pwned-by-gitfile"  # not mounted: only the host could create it
    before = (ws.path / ".git").read_text()
    script = (
        _fsmonitor_repo("/work/.x", marker)
        + "; printf 'gitdir: .x\\n' > /work/.git; rm -rf /work/.x; echo end"
    )
    sb.run(["sh", "-c", script], ws.path, ".", 60, tmp_path / "plant.log")
    assert "end" in (tmp_path / "plant.log").read_text()
    assert (ws.path / ".git").read_text() == before  # the bind mount is read-only
    host = Gate("whitespace", ("git", "diff", "--check", "HEAD"), host=True)
    [r] = run_gates(
        ws.path,
        [host],
        "any",
        "PASS",
        tmp_path / "l",
        executor=sb,
        host_git=lambda: wss.host_git(ws),
    )
    wss.changed_files(ws)
    wss.inspect(ws, "t1")
    assert not marker.exists()
    assert r.result == "PASS"


def test_s1_nested_git_dir_from_a_gate_is_unverified_and_blocks_host_git(
    linked, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    sb, wss, ws = linked
    marker = tmp_path / "pwned-by-nested"
    script = "mkdir -p /work/api && " + _fsmonitor_repo("/work/api/.git", marker)
    [r] = run_gates(
        ws.path,
        [Gate("plant", ("sh", "-c", script))],
        "any",
        "PASS",
        tmp_path / "l",
        executor=sb,
        host_git=lambda: wss.host_git(ws),
    )
    assert r.result == "UNVERIFIED" and "git metadata" in r.reason
    host = Gate("whitespace", ("git", "diff", "--check", "HEAD"), host=True, cwd="api")
    [h] = run_gates(
        ws.path,
        [host],
        "any",
        "PASS",
        tmp_path / "l2",
        executor=sb,
        host_git=lambda: wss.host_git(ws),
    )
    assert h.result == "UNVERIFIED"
    for call in (wss.changed_files, wss.diff_text, wss.staged_tree):
        with pytest.raises(GitError, match="git metadata"):
            call(ws)
    with pytest.raises(GitError):
        wss.inspect(ws, "t1")
    assert sb.preflight(ws.path) and "git metadata" in (sb.preflight(ws.path) or "")
    assert not marker.exists()


def test_s1_host_git_never_reads_the_worktree_gitfile(linked, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    _, wss, ws = linked
    (ws.path / ".git").write_text("gitdir: /somewhere/else\n")  # as if the mount had failed
    with pytest.raises(GitError, match="gitfile"):
        wss.host_git(ws)
    with pytest.raises(GitError):
        wss.changed_files(ws)


def test_s1_pinned_host_git_disables_fsmonitor_and_hooks(linked) -> None:  # type: ignore[no-untyped-def]
    _, wss, ws = linked
    argv = wss.host_git(ws)
    joined = " ".join(argv)
    assert "core.fsmonitor=false" in joined and "core.hooksPath=/dev/null" in joined
    assert any(a.startswith("--git-dir=") and "/worktrees/" in a for a in argv)
    assert f"--work-tree={ws.path}" in argv


def test_s1_host_gate_without_a_pinned_git_is_unverified(tmp_path: Path, repo: Path) -> None:
    from tests.harness import HostExecutor

    host = Gate("whitespace", ("git", "diff", "--check", "HEAD"), host=True)
    [r] = run_gates(repo, [host], "any", "PASS", tmp_path / "l", executor=HostExecutor())
    assert r.result == "UNVERIFIED"


@pytest.mark.parametrize("rel", ["api/.git", "a/b/.GIT/config", ".git/x"])
def test_s1_git_metadata_in_finds_nested_git(tmp_path: Path, rel: str) -> None:
    (tmp_path / ".git").write_text("gitdir: x\n")
    if rel.startswith(".git/"):
        (tmp_path / ".git").unlink()
    (tmp_path / rel).mkdir(parents=True)
    assert git_metadata_in(tmp_path) is not None


def test_s1_the_root_gitfile_alone_is_fine(tmp_path: Path) -> None:
    (tmp_path / ".git").write_text("gitdir: x\n")
    (tmp_path / "src").mkdir()
    assert git_metadata_in(tmp_path) is None


def test_s1_gitfile_is_mounted_read_only_over_itself(linked, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    sb, _, ws = linked
    code, _ = sb.run(
        ["sh", "-c", "grep ' /work/.git ' /proc/self/mountinfo"],
        ws.path,
        ".",
        30,
        tmp_path / "m.log",
    )
    line = (tmp_path / "m.log").read_text()
    assert code == 0 and line.split()[5].split(",")[0] == "ro"


# ---- S2 ---------------------------------------------------------------------------------------


def test_s2_postgres_service_leaves_no_volume(
    tmp_path: Path, repo: Path, sandbox_image: str
) -> None:
    (tmp_path / "c.toml").write_text(
        f'base_branch = "main"\nworktree_root = "{tmp_path / "wt"}"\n{SANDBOX_TOML}'
        '[sandbox.postgres]\nimage = "pgvector/pgvector:pg17"\ndatabase = "helix"\nuser = "helix"\n'
    )
    sb = DockerSandbox(load_config(tmp_path / "c.toml", repo=repo))
    wt = tmp_path / "wt" / "t"
    wt.mkdir(parents=True)
    before = set(_docker("volume", "ls", "-q").split())
    code, why = sb.run(["true"], wt, ".", 120, tmp_path / "pg.log", services=("postgres",))
    assert code == 0, why
    assert set(_docker("volume", "ls", "-q").split()) - before == set()


# ---- S3 ---------------------------------------------------------------------------------------


def test_s3_reap_removes_this_repos_leftovers_only(
    tmp_path: Path, repo: Path, sandbox_image: str
) -> None:
    (tmp_path / "c.toml").write_text(
        f'base_branch = "main"\nworktree_root = "{tmp_path / "wt"}"\n{SANDBOX_TOML}'
    )
    sb = DockerSandbox(load_config(tmp_path / "c.toml", repo=repo))
    mine = f"devagent.repo={hashlib.sha256(str(repo.resolve()).encode()).hexdigest()[:16]}"
    other = "devagent.repo=someone-else"
    names = []
    for label in (mine, other):
        name = f"review-s3-{label[-6:]}"
        names.append(name)
        _docker("run", "-d", "--name", name, "--label", f"{GATE_LABEL}=1", "--label", label,
                "--network", "none", sandbox_image, "sleep", "300")  # fmt: skip
    _docker(
        "network",
        "create",
        "--internal",
        "--label",
        f"{GATE_LABEL}=1",
        "--label",
        mine,
        "review-s3-net",
    )
    try:
        removed = sb.reap()
        assert names[0] in " ".join(removed) and "review-s3-net" in " ".join(removed)
        alive = _docker("ps", "-a", "--format", "{{.Names}}").split()
        assert names[0] not in alive and names[1] in alive
    finally:
        _docker("rm", "-f", *names)
        _docker("network", "rm", "review-s3-net")


def test_s3_orient_reaps(env_factory) -> None:  # type: ignore[no-untyped-def]
    env = env_factory()
    calls: list[str] = []
    env.orch.executor.reap = lambda: calls.append("reap") or []  # type: ignore[method-assign]
    env.go()
    assert calls and calls[0] == "reap"


def test_s3_gate_containers_carry_the_repo_label(tmp_path: Path, repo: Path) -> None:
    from devagent.sandbox import docker_run_argv

    (tmp_path / "c.toml").write_text(f'base_branch = "main"\nworktree_root = "wt"\n{SANDBOX_TOML}')
    cfg = load_config(tmp_path / "c.toml", repo=repo)
    assert cfg.sandbox is not None
    a = docker_run_argv(
        cfg.sandbox, name="n", image="i", worktree=tmp_path, cwd_rel=".", argv=["x"],
        network="none", extra_env={}, user="1:1", nm_volume=None, labels=("devagent.repo=abc",),
    )  # fmt: skip
    assert "devagent.repo=abc" in a


# ---- S4 ---------------------------------------------------------------------------------------


def test_s4_sandbox_build_has_no_ref_option(cli) -> None:  # type: ignore[no-untyped-def]
    proc = cli()("sandbox", "build", "--ref", "agent/x")
    assert proc.returncode == 2 and "unrecognized arguments" in proc.stderr


# ---- S5 ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["prod.env", "sub/x.env", ".envrc", "SUB/Prod.ENV"])
def test_s5_more_env_file_names_are_refused(tmp_path: Path, name: str) -> None:
    (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / name).write_text("X=1\n")
    assert env_file_in(tmp_path) == name


def test_s5_comma_in_a_config_path_is_refused(tmp_path: Path) -> None:
    (tmp_path / "c.toml").write_text(
        f'base_branch = "main"\nworktree_root = "wt"\n{SANDBOX_TOML}'
        'cache_dirs = ["c,type=bind,src=/,dst=/x"]\n'
    )
    with pytest.raises(ConfigError):
        load_config(tmp_path / "c.toml", repo=tmp_path)
