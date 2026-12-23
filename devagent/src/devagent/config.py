"""Configuration: limits (AD-11), gates (AD-07), paths (AD-06)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any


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


def _gate(raw: dict[str, Any]) -> Gate:
    try:
        cmd = raw["command"]
        if not cmd or not all(isinstance(c, str) for c in cmd):
            raise ConfigError(f"gate {raw.get('name')}: command must be a non-empty string list")
        pre = raw.get("precheck")
        return Gate(
            name=str(raw["name"]),
            command=tuple(cmd),
            classes=frozenset(raw.get("classes", ["any"])),
            timeout_s=int(raw.get("timeout_s", 900)),
            cwd=str(raw.get("cwd", ".")),
            match=raw.get("match"),
            precheck=tuple(pre) if pre else None,
        )
    except KeyError as e:
        raise ConfigError(f"gate missing {e}") from e


def load_config(path: Path, repo: Path) -> Config:
    try:
        raw = tomllib.loads(path.read_text())
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise ConfigError(f"cannot read {path}: {e}") from e
    if "base_branch" not in raw:
        raise ConfigError("base_branch is required")
    repo = repo.resolve()
    return Config(
        repo=repo,
        base_branch=str(raw["base_branch"]),
        worktree_root=(repo / raw.get("worktree_root", "../Customer_support.worktrees")).resolve(),
        state_dir=(repo / raw.get("state_dir", ".devagent")).resolve(),
        limits=_limits(raw.get("limits", {})),
        setup=tuple(_gate(g) for g in raw.get("setup", [])),
        red_gates=tuple(_gate(g) for g in raw.get("red_gates", [])),
        gates=tuple(_gate(g) for g in raw.get("gates", [])),
        discovery_ref=str(raw.get("discovery_ref", "")),
    )
