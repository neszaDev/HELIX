"""Configuration: limits (AD-11), gates (AD-07), paths (AD-06)."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path, PurePosixPath
from typing import Any

from devagent.policy import CREDENTIAL_NAME, is_env_file


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Limits:
    tasks_per_run: int = 5
    fix_attempts: int = 3
    transient_retries: int = 1
    session_timeout_s: int = 1800
    task_timeout_s: int = 7200
    sessions_per_run: int = 40


@dataclass(frozen=True)
class Gate:
    name: str
    command: tuple[str, ...]
    classes: frozenset[str] = frozenset({"any"})
    timeout_s: int = 900
    cwd: str = "."
    match: str | None = None  # glob that selects which plan test paths {tests} expands to
    precheck: tuple[str, ...] | None = None  # non-zero exit -> UNVERIFIED
    host: bool = False  # runs on the host: only `git diff`, never repository code (§15)
    unsupported: str | None = None  # recorded as SKIPPED with this reason, never run
    services: tuple[str, ...] = ()  # "postgres": a throwaway database on an internal network


@dataclass(frozen=True)
class Postgres:
    image: str = "pgvector/pgvector:pg17"
    init: str | None = None  # SQL file read from the base branch, never from the worktree
    database: str = "postgres"
    user: str = "postgres"  # the password is the user name: the database is thrown away
    env: tuple[tuple[str, str], ...] = ()  # gate env; {host} is the database's host name


@dataclass(frozen=True)
class Sandbox:
    """Container for every gate that runs repository code (ARCHITECTURE §15)."""

    image: str
    dockerfile: str
    manifests: tuple[str, ...] = ()  # their content names the image tag
    build_files: tuple[str, ...] = ()  # build context only, outside the tag (review R-M4)
    node_modules: bool = False  # mount the image's /work/node_modules read-only
    cache_dirs: tuple[str, ...] = ()  # worktree-relative paths given a tmpfs
    env: tuple[tuple[str, str], ...] = ()
    memory: str = "4g"
    cpus: str = "4"
    pids: int = 1024
    tmpfs_mb: int = 1024
    postgres: Postgres | None = None


@dataclass(frozen=True)
class Config:
    repo: Path
    base_branch: str
    worktree_root: Path
    state_dir: Path
    limits: Limits = field(default_factory=Limits)
    setup: tuple[Gate, ...] = ()
    red_gates: tuple[Gate, ...] = ()
    gates: tuple[Gate, ...] = ()
    discovery_ref: str = ""  # where task discovery reads docs and code; "" means base_branch
    sandbox: Sandbox | None = None

    def __post_init__(self) -> None:
        if not self.discovery_ref:
            object.__setattr__(self, "discovery_ref", self.base_branch)


def _limits(raw: dict[str, Any]) -> Limits:
    known = {f.name for f in fields(Limits)}
    unknown = set(raw) - known
    if unknown:
        raise ConfigError(f"unknown limits: {sorted(unknown)}")
    for k, v in raw.items():
        if not isinstance(v, int) or isinstance(v, bool) or v <= 0:
            raise ConfigError(f"limit {k} must be a positive integer, got {v!r}")
    return Limits(**raw)


_HOST_DIFF_DENIED = ("--no-index", "--ext-diff", "--textconv", "--output")
_SERVICES = frozenset({"postgres"})
_IMAGE = re.compile(r"^[a-z0-9][a-z0-9._/-]*$")
_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _gate(raw: dict[str, Any]) -> Gate:
    try:
        name = str(raw["name"])
        cmd = raw["command"]
        if not cmd or not all(isinstance(c, str) for c in cmd):
            raise ConfigError(f"gate {name}: command must be a non-empty string list")
        pre = raw.get("precheck")
        gate = Gate(
            name=name,
            command=tuple(cmd),
            classes=frozenset(raw.get("classes", ["any"])),
            timeout_s=int(raw.get("timeout_s", 900)),
            cwd=str(raw.get("cwd", ".")),
            match=raw.get("match"),
            precheck=tuple(pre) if pre else None,
            host=raw.get("host", False) is True,
            unsupported=str(raw["unsupported"]) if raw.get("unsupported") else None,
            services=tuple(raw.get("services", ())),
        )
    except KeyError as e:
        raise ConfigError(f"gate missing {e}") from e
    if gate.host and (
        gate.command[:2] != ("git", "diff")
        or any(a.startswith(_HOST_DIFF_DENIED) for a in gate.command)
        or gate.precheck
        or gate.services
    ):
        raise ConfigError(f"gate {name}: a host gate may only run `git diff` (ARCHITECTURE §15)")
    if set(gate.services) - _SERVICES:
        raise ConfigError(f"gate {name}: unknown service in {list(gate.services)}")
    if "compose" in gate.command and _compose_project(gate.command) != "helix-e2e":
        # N2: a gate must never rebuild or recreate the developer's default `helix` stack
        raise ConfigError(f"gate {name}: a compose gate must name `-p helix-e2e`")
    return gate


def _compose_project(cmd: tuple[str, ...]) -> str | None:
    for flag in ("-p", "--project-name"):
        if flag in cmd[:-1]:
            return cmd[cmd.index(flag) + 1]
    return None


def _rel(key: str, value: Any) -> str:
    v = str(value)
    bad = not v or v.startswith("/") or ".." in PurePosixPath(v).parts or "," in v
    if bad or is_env_file(v):  # a comma would add fields to a docker --mount spec (S5)
        raise ConfigError(f"sandbox {key}: {v!r} must be a relative path inside the repo")
    return v


def _env(key: str, raw: Any) -> tuple[tuple[str, str], ...]:
    if not isinstance(raw, dict):
        raise ConfigError(f"sandbox {key} must be a table")
    for k, v in raw.items():
        if not _ENV_NAME.match(k) or CREDENTIAL_NAME.search(k) or not isinstance(v, str):
            raise ConfigError(f"sandbox {key}: {k!r} is not an allowed env name and string value")
    return tuple(sorted(raw.items()))


def _sandbox(raw: dict[str, Any] | None) -> Sandbox | None:
    if raw is None:
        return None
    try:
        pg = raw.get("postgres")
        sb = Sandbox(
            image=str(raw["image"]),
            dockerfile=str(raw["dockerfile"]),
            manifests=tuple(_rel("manifests", m) for m in raw.get("manifests", [])),
            build_files=tuple(_rel("build_files", f) for f in raw.get("build_files", [])),
            node_modules=raw.get("node_modules", False) is True,
            cache_dirs=tuple(_rel("cache_dirs", c) for c in raw.get("cache_dirs", [])),
            env=_env("env", raw.get("env", {})),
            memory=raw.get("memory", "4g"),
            cpus=raw.get("cpus", "4"),
            pids=raw.get("pids", 1024),
            tmpfs_mb=raw.get("tmpfs_mb", 1024),
            postgres=None
            if pg is None
            else Postgres(
                image=str(pg.get("image", "pgvector/pgvector:pg17")),
                init=_rel("postgres.init", pg["init"]) if pg.get("init") else None,
                database=str(pg.get("database", "postgres")),
                user=str(pg.get("user", "postgres")),
                env=_env("postgres.env", pg.get("env", {})),
            ),
        )
    except KeyError as e:
        raise ConfigError(f"sandbox missing {e}") from e
    ok = (
        _IMAGE.match(sb.image)
        and isinstance(sb.memory, str)
        and re.fullmatch(r"[1-9][0-9]*[kmg]", sb.memory)
        and isinstance(sb.cpus, str)
        and re.fullmatch(r"[0-9]+(\.[0-9]+)?", sb.cpus)
        and float(sb.cpus) > 0
        and all(
            isinstance(n, int) and not isinstance(n, bool) and n > 0 for n in (sb.pids, sb.tmpfs_mb)
        )
        and (sb.postgres is None or _IMAGE.match(sb.postgres.image.split(":")[0]))
    )
    if not ok:
        raise ConfigError("sandbox: image, memory, cpus, pids or tmpfs_mb is invalid")
    return sb


def load_config(path: Path, repo: Path) -> Config:
    try:
        raw = tomllib.loads(path.read_text())
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise ConfigError(f"cannot read {path}: {e}") from e
    if "base_branch" not in raw:
        raise ConfigError("base_branch is required")
    repo = repo.resolve()
    cfg = Config(
        repo=repo,
        base_branch=str(raw["base_branch"]),
        worktree_root=(repo / raw.get("worktree_root", "../Customer_support.worktrees")).resolve(),
        state_dir=(repo / raw.get("state_dir", ".devagent")).resolve(),
        limits=_limits(raw.get("limits", {})),
        setup=tuple(_gate(g) for g in raw.get("setup", [])),
        red_gates=tuple(_gate(g) for g in raw.get("red_gates", [])),
        gates=tuple(_gate(g) for g in raw.get("gates", [])),
        discovery_ref=str(raw.get("discovery_ref", "")),
        sandbox=_sandbox(raw.get("sandbox")),
    )
    contained = [
        g for g in (*cfg.setup, *cfg.red_gates, *cfg.gates) if not (g.host or g.unsupported)
    ]
    if contained and cfg.sandbox is None:
        raise ConfigError("gates that run repository code need a [sandbox] section (§15)")
    if any("postgres" in g.services for g in contained) and (
        cfg.sandbox is None or cfg.sandbox.postgres is None
    ):
        raise ConfigError("a gate uses the postgres service but [sandbox.postgres] is missing")
    return cfg
