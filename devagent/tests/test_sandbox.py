"""Container isolation (ARCHITECTURE §15): config rules, docker argv, mount refusals, routing."""

from pathlib import Path

import pytest

from devagent.config import ConfigError, Gate, load_config
from devagent.policy import Tier, check_command
from devagent.sandbox import docker_run_argv, env_file_in, image_tag, mount_refusal
from devagent.verify import run_gates
from tests.conftest import SANDBOX_TOML, config_toml

GATE = '[[gates]]\nname = "g"\n'


def _load(tmp_path: Path, body: str, repo: Path | None = None):  # type: ignore[no-untyped-def]
    (tmp_path / "c.toml").write_text(f'base_branch = "main"\nworktree_root = "wt"\n{body}')
    return load_config(tmp_path / "c.toml", repo=repo or tmp_path / "repo")


# ---- config ----------------------------------------------------------------------------------


def test_gates_without_a_sandbox_section_are_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="sandbox"):
        _load(tmp_path, GATE + 'command = ["sh", "-c", "true"]\n')


def test_host_gate_must_be_git_diff(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="host"):
        _load(tmp_path, GATE + 'command = ["sh", "-c", "true"]\nhost = true\n' + SANDBOX_TOML)


@pytest.mark.parametrize("flag", ["--no-index", "--ext-diff", "--textconv", "--output=/tmp/x"])
def test_host_git_diff_refuses_flags_that_run_or_write_outside(tmp_path: Path, flag: str) -> None:
    body = GATE + f'command = ["git", "diff", "{flag}"]\nhost = true\n' + SANDBOX_TOML
    with pytest.raises(ConfigError, match="host"):
        _load(tmp_path, body)


def test_host_git_diff_gate_needs_no_sandbox(tmp_path: Path) -> None:
    cfg = _load(tmp_path, GATE + 'command = ["git", "diff", "--check", "HEAD"]\nhost = true\n')
    assert cfg.gates[0].host and cfg.sandbox is None


def test_unsupported_gate_needs_no_sandbox_and_keeps_its_reason(tmp_path: Path) -> None:
    cfg = _load(tmp_path, GATE + 'command = ["pnpm", "e2e"]\nunsupported = "needs docker"\n')
    assert cfg.gates[0].unsupported == "needs docker"


def test_unknown_service_is_refused(tmp_path: Path) -> None:
    body = GATE + 'command = ["true"]\nservices = ["redis"]\n' + SANDBOX_TOML
    with pytest.raises(ConfigError, match="service"):
        _load(tmp_path, body)


def test_postgres_service_needs_postgres_config(tmp_path: Path) -> None:
    body = GATE + 'command = ["true"]\nservices = ["postgres"]\n' + SANDBOX_TOML
    with pytest.raises(ConfigError, match="postgres"):
        _load(tmp_path, body)


@pytest.mark.parametrize("key", ["ANTHROPIC_API_KEY", "GROQ_API_KEY", "DB_PASSWORD", "X-Y"])
def test_sandbox_env_refuses_credential_like_or_bad_names(tmp_path: Path, key: str) -> None:
    body = SANDBOX_TOML + f'env = {{ "{key}" = "x" }}\n'
    with pytest.raises(ConfigError, match="env"):
        _load(tmp_path, body)


@pytest.mark.parametrize(
    ("good", "bad"),
    [
        ('memory = "256m"', 'memory = "lots"'),
        ('cpus = "1"', 'cpus = "-1"'),
        ("pids = 128", "pids = 0"),
        ("tmpfs_mb = 16", 'tmpfs_mb = "16"'),
        ('image = "devagent-test-sandbox"', 'image = "UP:latest"'),
    ],
)
def test_sandbox_limits_are_validated(tmp_path: Path, good: str, bad: str) -> None:
    assert good in SANDBOX_TOML
    with pytest.raises(ConfigError, match="sandbox"):
        _load(tmp_path, SANDBOX_TOML.replace(good, bad))


@pytest.mark.parametrize("rel", ["../x", "/abs", "env/.env"])
def test_manifest_and_cache_paths_must_be_relative_and_not_env(tmp_path: Path, rel: str) -> None:
    for key in ("manifests", "cache_dirs"):
        with pytest.raises(ConfigError):
            _load(tmp_path, SANDBOX_TOML + f'{key} = ["{rel}"]\n')


def test_the_repo_config_parses_and_routes_every_gate(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    cfg = load_config(root / "devagent" / "config.toml", repo=root)
    assert cfg.sandbox is not None and cfg.sandbox.postgres is not None
    by = {g.name: g for g in (*cfg.setup, *cfg.red_gates, *cfg.gates)}
    assert [n for n, g in by.items() if g.host] == ["whitespace"]
    for n in ("stack-up", "smoke"):
        assert by[n].unsupported, n
    assert not by["e2e"].unsupported and by["e2e"].services == ("postgres",)  # N8a
    assert not by["web-build"].unsupported and not by["bundle-secrets"].unsupported  # N8a
    assert by["api-pytest"].services == ("postgres",)
    assert by["api-new-tests"].services == ("postgres",)
    # host prechecks are gone; these run in the sandbox: e2e's script, fonts the image lacks
    assert [n for n, g in by.items() if g.precheck] == ["web-build", "e2e"]
    # pnpm 11 reads only the pnpm_config_ spelling; npm_config_ left `pnpm test` reinstalling
    assert ("pnpm_config_verify_deps_before_run", "false") in cfg.sandbox.env


# ---- docker argv --------------------------------------------------------------------------


def _argv(tmp_path: Path, **kw):  # type: ignore[no-untyped-def]
    cfg = _load(tmp_path, SANDBOX_TOML + 'cache_dirs = ["node_modules/.vite"]\n')
    assert cfg.sandbox is not None
    args = {
        "name": "devagent-gate-x",
        "image": "img:tag",
        "worktree": tmp_path / "wt" / "t",
        "cwd_rel": "api",
        "argv": ["uv", "run", "pytest"],
        "network": "none",
        "extra_env": {},
        "user": "501:20",
        "nm_volume": "devagent-nm-tag",
    }
    args.update(kw)
    return docker_run_argv(cfg.sandbox, **args)


def test_docker_argv_has_every_boundary_flag(tmp_path: Path) -> None:
    a = _argv(tmp_path)
    joined = " ".join(a)
    for flag in (
        "--rm",
        "--init",
        "--network none",
        "--read-only",
        "--cap-drop ALL",
        "--security-opt no-new-privileges",
        "--user 501:20",
        "--memory 256m",
        "--memory-swap 256m",
        "--cpus 1",
        "--pids-limit 128",
        "--workdir /work/api",
        "--label devagent.gate=1",
    ):
        assert flag in joined, flag
    assert a[-4:] == ["img:tag", "uv", "run", "pytest"]
    mounts = [a[i + 1] for i, x in enumerate(a) if x == "--mount"]
    binds = [m for m in mounts if m.startswith("type=bind")]
    assert binds == [f"type=bind,src={tmp_path / 'wt' / 't'},dst=/work"]
    assert "type=volume,src=devagent-nm-tag,dst=/work/node_modules,readonly" in mounts
    assert any(m.startswith("type=tmpfs,dst=/work/node_modules/.vite") for m in mounts)


def test_docker_argv_passes_only_explicit_env_values(tmp_path: Path) -> None:
    a = _argv(tmp_path, extra_env={"TEST_PG": "postgresql://h"})
    envs = [a[i + 1] for i, x in enumerate(a) if x == "--env"]
    assert all("=" in e for e in envs)  # a bare `--env NAME` would copy the host value
    assert "TEST_PG=postgresql://h" in envs and "HOME=/tmp" in envs
    assert "--env-file" not in a and "-v" not in a and "--volume" not in a
    assert "--privileged" not in a and "--pid" not in a and "--ipc" not in a


def test_docker_argv_rejects_cwd_outside_the_worktree(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        _argv(tmp_path, cwd_rel="../x")


# ---- mount and env-file refusals ----------------------------------------------------------


def _cfg_with_root(tmp_path: Path, root: Path, repo: Path):  # type: ignore[no-untyped-def]
    (tmp_path / "c.toml").write_text(f'base_branch = "main"\nworktree_root = "{root}"\n')
    return load_config(tmp_path / "c.toml", repo=repo)


def test_mount_refuses_the_main_checkout_and_its_parents(tmp_path: Path, repo: Path) -> None:
    cfg = _cfg_with_root(tmp_path, tmp_path.parent, repo)
    assert "main checkout" in (mount_refusal(repo, cfg) or "")
    (repo / "sub").mkdir()
    assert "main checkout" in (mount_refusal(repo / "sub", cfg) or "")
    assert "main checkout" in (mount_refusal(tmp_path, cfg) or "")


def test_mount_refuses_a_home_directory(tmp_path: Path, repo: Path) -> None:
    home = Path.home().resolve()
    cfg = _cfg_with_root(tmp_path, home.parent, repo)
    assert "home" in (mount_refusal(home, cfg) or "")


def test_mount_refuses_paths_outside_the_worktree_root(tmp_path: Path, repo: Path) -> None:
    cfg = _cfg_with_root(tmp_path, tmp_path / "wt", repo)
    other = tmp_path / "other"
    other.mkdir()
    assert "worktree root" in (mount_refusal(other, cfg) or "")
    (tmp_path / "wt").mkdir()
    assert "worktree root" in (mount_refusal(tmp_path / "wt", cfg) or "")


def test_mount_refuses_a_symlinked_worktree(tmp_path: Path, repo: Path) -> None:
    cfg = _cfg_with_root(tmp_path, tmp_path / "wt", repo)
    (tmp_path / "wt").mkdir()
    (tmp_path / "wt" / "link").symlink_to(repo)
    assert mount_refusal(tmp_path / "wt" / "link", cfg)


def test_mount_accepts_a_task_worktree(tmp_path: Path, repo: Path) -> None:
    cfg = _cfg_with_root(tmp_path, tmp_path / "wt", repo)
    (tmp_path / "wt" / "t1").mkdir(parents=True)
    assert mount_refusal(tmp_path / "wt" / "t1", cfg) is None


@pytest.mark.parametrize("name", [".env", ".ENV.local", "api/.env.production"])
def test_env_file_anywhere_in_the_worktree_is_found(tmp_path: Path, name: str) -> None:
    (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / name).write_text("X=1\n")
    assert env_file_in(tmp_path) == name


def test_env_example_is_not_an_env_file(tmp_path: Path) -> None:
    (tmp_path / "env").mkdir()
    (tmp_path / "env" / ".env.example").write_text("X=\n")
    assert env_file_in(tmp_path) is None


def test_image_tag_changes_with_any_manifest_or_the_dockerfile() -> None:
    base = image_tag(b"FROM a", [("package.json", b"{}")])
    assert base == image_tag(b"FROM a", [("package.json", b"{}")])
    assert base != image_tag(b"FROM b", [("package.json", b"{}")])
    assert base != image_tag(b"FROM a", [("package.json", b"{ }")])
    assert base != image_tag(b"FROM a", [("other.json", b"{}")])


# ---- routing: no host fallback ------------------------------------------------------------


class Recorder:
    def __init__(self, refusal: str | None = None, code: int | None = 0) -> None:
        self.refusal, self.code, self.calls = refusal, code, []  # type: ignore[var-annotated]

    def workdir(self, worktree: Path) -> str:
        return "/work"

    def preflight(self, worktree: Path) -> str | None:
        return self.refusal

    def run(self, argv, worktree, cwd_rel, timeout_s, log, services=()):  # type: ignore[no-untyped-def]
        self.calls.append((list(argv), cwd_rel, tuple(services)))
        log.write_text("ran\n")
        return self.code, ""


def _gate(**kw):  # type: ignore[no-untyped-def]
    return Gate(name=kw.pop("name", "g"), command=kw.pop("command", ("sh", "-c", "true")), **kw)


def test_sandbox_gates_go_to_the_executor_with_worktree_expanded(tmp_path: Path) -> None:
    ex = Recorder()
    gate = _gate(command=("x", "{worktree}/a"), services=("postgres",))
    [r] = run_gates(tmp_path, [gate], "any", "PASS", tmp_path / "logs", executor=ex)
    assert r.result == "PASS"
    assert ex.calls == [(["x", "/work/a"], ".", ("postgres",))]


def test_preflight_refusal_makes_gates_unverified_and_runs_nothing(tmp_path: Path) -> None:
    ex = Recorder(refusal="env file .env in the worktree")
    marker = tmp_path / "marker"
    gate = _gate(command=("touch", str(marker)))
    [r] = run_gates(tmp_path, [gate], "any", "PASS", tmp_path / "logs", executor=ex)
    assert r.result == "UNVERIFIED" and "env file" in r.reason
    assert ex.calls == [] and not marker.exists()


@pytest.mark.parametrize("code", [125, 126, 127])
def test_sandbox_launch_errors_are_unverified_not_fail(tmp_path: Path, code: int) -> None:
    [r] = run_gates(
        tmp_path, [_gate()], "any", "FAIL", tmp_path / "logs", executor=Recorder(code=code)
    )
    assert r.result == "UNVERIFIED"


def test_unsupported_gate_is_skipped_with_its_reason(tmp_path: Path) -> None:
    ex = Recorder()
    [r] = run_gates(
        tmp_path, [_gate(unsupported="needs docker")], "any", "PASS", tmp_path / "logs", executor=ex
    )
    assert (r.result, r.reason) == ("SKIPPED", "needs docker") and ex.calls == []


def test_host_gate_runs_on_the_host_without_the_executor(tmp_path: Path, repo: Path) -> None:
    ex = Recorder(refusal="would refuse")
    gate = _gate(command=("git", "diff", "--check", "HEAD"), host=True)
    [r] = run_gates(
        repo, [gate], "any", "PASS", tmp_path / "logs", executor=ex, host_git=lambda: ["git"]
    )
    assert r.result == "PASS" and ex.calls == []
    assert "--no-ext-diff" in r.command and "--no-textconv" in r.command


def test_precheck_runs_in_the_executor_too(tmp_path: Path) -> None:
    ex = Recorder()
    gate = _gate(precheck=("pg_isready",))
    run_gates(tmp_path, [gate], "any", "PASS", tmp_path / "logs", executor=ex)
    assert [c[0][0] for c in ex.calls] == ["pg_isready", "sh"]


# ---- D15: the Developer no longer runs repository code on the host ------------------------


@pytest.mark.parametrize(
    "cmd",
    [
        "uv run pytest -q",
        "uv run ruff check .",
        "uv run mypy app",
        "pnpm test",
        "pnpm lint",
        "pnpm typecheck",
        "pnpm exec vitest run",
        "pnpm exec eslint src",
        "uv run --directory api pytest -q",
    ],
)
def test_d15_test_runners_are_not_on_the_developer_allowlist(cmd: str) -> None:
    d = check_command(cmd)
    assert not d.allowed and d.tier == Tier.ASK_FIRST


def test_d15_read_only_git_and_ls_stay_allowed() -> None:
    for cmd in ("git diff HEAD", "git status --short", "git log -3", "git show HEAD", "ls src"):
        assert check_command(cmd).allowed, cmd


def test_config_toml_helper_has_a_sandbox(tmp_path: Path, repo: Path) -> None:
    (tmp_path / "c.toml").write_text(config_toml(tmp_path / "wt"))
    assert load_config(tmp_path / "c.toml", repo=repo).sandbox is not None
