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


# ---- second review (R1-R5) -------------------------------------------------------------------
# R1 HIGH: on a case-insensitive host disk, `/work/.GIT` bypassed the read-only `.git` mount and
# the gate stayed PASS. R2 MEDIUM: bare-repo-shaped dirs were not git metadata. R3 MEDIUM: host
# git ran filter drivers from global config. R4 LOW: a container that survives `rm -fv` after a
# timeout. R5 LOW: refusals did not warn a human away from the planted worktree.


def _unpinned_status(path: Path) -> None:
    """What a human (or an IDE) would run in the worktree."""
    subprocess.run(["git", "status", "--porcelain"], cwd=path, capture_output=True, check=False)


def test_r1_case_alias_cannot_rewrite_the_gitfile(linked, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    sb, _wss, ws = linked
    marker = tmp_path / "pwned-by-alias"
    before = (ws.path / ".git").read_bytes()
    script = (
        _fsmonitor_repo("/work/.x", marker)
        + "; for n in .GIT .Git .gIT .gIt; do printf 'gitdir: .x\\n' > /work/$n; done; echo end"
    )
    sb.run(["sh", "-c", script], ws.path, ".", 60, tmp_path / "alias.log")
    assert "end" in (tmp_path / "alias.log").read_text()
    assert (ws.path / ".git").read_bytes() == before
    _unpinned_status(ws.path)
    assert not marker.exists()


def test_r1_a_changed_gitfile_is_restored_and_the_gate_unverified(
    linked, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:  # type: ignore[no-untyped-def]
    import devagent.sandbox as sandbox

    sb, wss, ws = linked
    monkeypatch.setattr(
        sandbox, "_gitfile_aliases", lambda worktree: []
    )  # as if a mount was missed
    before = (ws.path / ".git").read_bytes()
    gate = Gate("alias", ("sh", "-c", "printf 'gitdir: .x\\n' > /work/.GIT"))
    [r] = run_gates(ws.path, [gate], "any", "PASS", tmp_path / "l", executor=sb)
    assert r.result == "UNVERIFIED" and "gitfile" in r.reason
    assert (ws.path / ".git").read_bytes() == before
    wss.guard(ws)  # restored: devagent can keep using the worktree


@pytest.mark.parametrize("at", ["x", "deep/er/x"])
def test_r2_bare_repo_shaped_dir_is_git_metadata(tmp_path: Path, at: str) -> None:
    for d in ("objects", "refs"):
        (tmp_path / at / d).mkdir(parents=True)
    (tmp_path / at / "HEAD").write_text("ref: refs/heads/main\n")
    assert git_metadata_in(tmp_path) == at


def test_r2_a_dir_with_only_some_git_names_is_fine(tmp_path: Path) -> None:
    (tmp_path / "x" / "refs").mkdir(parents=True)
    (tmp_path / "x" / "HEAD").write_text("not git\n")
    assert git_metadata_in(tmp_path) is None


def test_r3_host_git_ignores_global_and_system_config(
    linked, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:  # type: ignore[no-untyped-def]
    _, wss, ws = linked
    marker = tmp_path / "pwned-by-filter"
    evil = tmp_path / "global.gitconfig"
    evil.write_text(f'[filter "evil"]\n\tclean = "touch {marker}; cat"\n\trequired = true\n')
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(evil))  # stands in for ~/.gitconfig
    (ws.path / ".gitattributes").write_text("* filter=evil\n")
    (ws.path / "a.txt").write_text("a\n")
    wss.changed_files(ws)
    assert not marker.exists()
    joined = " ".join(wss.host_git(ws))
    assert "GIT_CONFIG_GLOBAL=/dev/null" in joined and "GIT_CONFIG_NOSYSTEM=1" in joined


def test_r3_commit_identity_comes_from_the_main_repo_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.conftest import git

    glob = tmp_path / "global.gitconfig"
    glob.write_text("[user]\n\tname = Author Global\n\temail = author@example.invalid\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(glob))
    r = tmp_path / "r"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    git(r, "config", "commit.gpgsign", "false")
    git(r, "commit", "-q", "--allow-empty", "-m", "init")
    wss = Workspaces(r, tmp_path / "wt")
    ws = wss.create("t1", "x", "main")
    (ws.path / "a.txt").write_text("a\n")
    sha = wss.commit(ws, "agent: x", "t1", "head")
    assert (
        git(r, "show", "-s", "--format=%an <%ae>", sha) == "Author Global <author@example.invalid>"
    )


def test_r4_a_container_that_survives_removal_is_unverified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import devagent.sandbox as sandbox

    real = sandbox._docker

    def fake(*args: str, timeout: int = 60) -> subprocess.CompletedProcess[str]:
        if args[:1] == ("rm",):
            return subprocess.CompletedProcess(args, 1, "", "daemon busy")
        if args[:1] == ("inspect",):
            return subprocess.CompletedProcess(args, 0, "running", "")
        return real(*args, timeout=timeout)

    monkeypatch.setattr(sandbox, "_docker", fake)
    code, why = sandbox._wait(["sleep", "5"], "devagent-gate-x", 1, tmp_path / "t.log")
    assert code == sandbox.LAUNCH_FAILED and "could not be removed" in why


def test_r5_refusals_warn_against_running_git_there(linked, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    _, wss, ws = linked
    (ws.path / "api" / ".git").mkdir(parents=True)
    with pytest.raises(GitError, match="do not run git"):
        wss.guard(ws)


def test_r3_host_git_argv_carries_no_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The identity is for commits only: gate commands are stored in the state DB."""
    from tests.conftest import git

    glob = tmp_path / "global.gitconfig"
    glob.write_text("[user]\n\tname = Author Global\n\temail = author@example.invalid\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(glob))
    r = tmp_path / "r"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    git(r, "commit", "-q", "--allow-empty", "-m", "init")
    wss = Workspaces(r, tmp_path / "wt")
    ws = wss.create("t1", "x", "main")
    assert "author@example.invalid" not in " ".join(wss.host_git(ws))


# Third verification (V1-V4): residuals after the R fixes.


@pytest.mark.parametrize("kind", ["dangling-head", "commondir"])
def test_v1_git_dirs_git_accepts_are_detected(tmp_path: Path, kind: str) -> None:
    b = tmp_path / "b"
    b.mkdir()
    if kind == "dangling-head":  # git accepts a symlinked HEAD, even a dangling one
        (b / "objects").mkdir()
        (b / "refs").mkdir()
        (b / "HEAD").symlink_to("refs/heads/main")
    else:  # a linked-worktree admin dir: objects/ and refs/ live in commondir
        (b / "HEAD").write_text("ref: refs/heads/main\n")
        (b / "commondir").write_text("../..\n")
    assert git_metadata_in(tmp_path) == "b"


def test_v2_a_wedged_daemon_on_timeout_is_unverified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import devagent.sandbox as sandbox

    real = sandbox._docker

    def fake(*args: str, timeout: int = 60) -> subprocess.CompletedProcess[str]:
        if args[:1] in (("rm",), ("inspect",)):
            return subprocess.CompletedProcess(args, 1, "", "Cannot connect to the Docker daemon")
        return real(*args, timeout=timeout)

    monkeypatch.setattr(sandbox, "_docker", fake)
    code, why = sandbox._wait(["sleep", "5"], "devagent-gate-x", 1, tmp_path / "t.log")
    assert code == sandbox.LAUNCH_FAILED and "could not be removed" in why


def test_v3_inherited_git_config_cannot_run_a_filter_on_the_host(
    linked, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:  # type: ignore[no-untyped-def]
    _, wss, ws = linked
    marker = tmp_path / "filter-ran"
    monkeypatch.setenv("GIT_CONFIG_PARAMETERS", f"'filter.e.clean'='touch {marker}; cat'")
    (ws.path / ".gitattributes").write_text("* filter=e\n")
    (ws.path / "a.txt").write_text("a\n")
    wss.changed_files(ws)
    gate = Gate(name="ws", command=("git", "diff", "--check", "HEAD"), host=True)
    run_gates(
        ws.path, [gate], "any", "PASS", tmp_path / "logs",
        executor=linked[0], host_git=lambda: wss.host_git(ws),
    )  # fmt: skip
    assert not marker.exists()


def test_v4_preflight_planted_metadata_refusal_warns(linked) -> None:  # type: ignore[no-untyped-def]
    sb, _, ws = linked
    (ws.path / "api" / ".git").mkdir(parents=True)
    assert "do not run git" in (sb.preflight(ws.path) or "")
