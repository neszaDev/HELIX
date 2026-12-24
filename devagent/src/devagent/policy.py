"""Policy engine (ARCHITECTURE §7, AD-09). Pure functions; the hook and the diff gate share them.

Every check fails closed: an input that cannot be understood is denied.
"""

from __future__ import annotations

import fnmatch
import os
import re
import shlex
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Any

from devagent.redact import looks_like_secret


class Tier(StrEnum):
    DO_FREELY = "DO_FREELY"
    ASK_FIRST = "ASK_FIRST"
    NEVER = "NEVER"


_RANK = {Tier.DO_FREELY: 0, Tier.ASK_FIRST: 1, Tier.NEVER: 2}

# Claude Code memory files, loaded by later sessions in the same worktree: a Developer that
# edits one could instruct the Reviewer (A2 review M5, D17). Kept apart from the approved
# PROTECTED list and checked everywhere it is. `*` also matches `/`.
MEMORY_FILES = (
    "CLAUDE.md", "*/CLAUDE.md", "CLAUDE.local.md", "*/CLAUDE.local.md",
    "AGENTS.md", "*/AGENTS.md", "*/.claude/*",
)  # fmt: skip
# Approved by the author 2026-12-23 (Q4): changes here need an approval naming the path.
PROTECTED: tuple[str, ...] = (".claude/**", ".devagent/**", "devagent/**")
SECURITY_BOUNDARY = ("api/app/core/security.py", "api/app/modules/auth/**", "src/proxy.ts")
DEPENDENCY_MANIFESTS = (
    "package.json",
    "pnpm-lock.yaml",
    "api/pyproject.toml",
    "api/uv.lock",
    "devagent/pyproject.toml",
    "devagent/uv.lock",
)
ALWAYS_ASK_INFRA = (".github/workflows/deploy.yml", "docker/db/**")
INFRA = ("docker/**",)
COMPOSE = ("docker-compose*.yml", "compose*.yml")
# Compose: a changed line passes only if it is one of these harmless keys (fail closed);
# a bare list item such as a port mapping cannot be judged without its parent key.
_COMPOSE_HARMLESS = re.compile(
    r"^\s*(#.*)?$|^\s*(interval|timeout|retries|start_period|start_interval|restart|healthcheck"
    r"|test|condition|depends_on|container_name)\s*:"
)
WORKFLOWS = (".github/workflows/**",)
_INFRA_LINE = re.compile(
    r"(?i)\b(ports|expose|networks|network_mode|extra_hosts|volumes|env_file|environment|"
    r"secrets|privileged|cap_add|user)\s*:|^\s*(ENV|ARG|EXPOSE|VOLUME|USER)\b|--privileged"
)
_WORKFLOW_LINE = re.compile(r"(?i)secrets\.|\bpermissions\b|\bdeploy")
_NEVER_ACTION = re.compile(
    r"(?i)\b(deploy\w*|provision\w*|dns|nameservers?|payments?|billing|paid|git\s+push|push(ed)?"
    r"\s+to)\b"
)
_ASK_TEXT = re.compile(
    r"(?i)(pnpm\s+add|npm\s+install|yarn\s+add|uv\s+add|pip\s+install|\bgroq\b|real[- ]model"
    r"|--suite\b)"
)


def never_text(text: str) -> bool:
    """True when free text names a NEVER-tier action (deploy, provision, DNS, payment, push)."""
    return bool(_NEVER_ACTION.search(text))


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str
    tier: Tier = Tier.DO_FREELY


@dataclass(frozen=True)
class ChangedFile:
    path: str
    status: str  # A, M, D, R (git name-status letter)
    lines: tuple[str, ...]  # added and removed line contents


@dataclass(frozen=True)
class Violation:
    path: str
    tier: Tier
    reason: str


def match_any(path: str, patterns: Iterable[str]) -> bool:
    """Case-insensitive: macOS disks are, so `.CLAUDE/x` is `.claude/x` (review I1)."""
    path = path.casefold()
    for pat in (p.casefold() for p in patterns):
        if pat.endswith("/**"):
            prefix = pat[:-3]
            if path == prefix or path.startswith(prefix + "/"):
                return True
        elif fnmatch.fnmatchcase(path, pat):
            return True
    return False


# Change classes from the paths a diff touches (N1). The Planner's class is a claim; gates follow
# the union of the claim and the diff, and anything unrecognised needs every gate ("mixed").
API_PATHS = ("api/**",)
WEB_PATHS = (
    "src/**",
    "public/**",
    "tests/e2e/**",
    "next.config.*",
    "next-env.d.ts",
    "tsconfig.json",
    "eslint.config.*",
    "postcss.config.*",
    "vitest.config.*",
    "playwright.config.*",
)
DOC_PATHS = ("docs/**", "wiki/**", "*.md")


def diff_class(planned: str, paths: Iterable[str]) -> str:
    """The change class the diff proves: api, web, docs, api+web, or mixed for any path outside
    those (which needs every gate). A plan's claim can widen it, never narrow it."""
    found = {planned} - {"mixed"}
    for p in paths:
        if match_any(p, API_PATHS):
            found.add("api")
        elif match_any(p, WEB_PATHS):
            found.add("web")
        elif match_any(p, DOC_PATHS):
            found.add("docs")
        else:
            return "mixed"
    if len(found) > 1:
        found.discard("docs")  # docs ride along with a code change
    if found == {"api", "web"}:
        return "api+web"
    return found.pop() if len(found) == 1 else "mixed"


def is_env_file(path: str) -> bool:
    name = PurePosixPath(path).name.casefold()
    return (name == ".env" or name.startswith(".env.")) and not name.endswith(".example")


def _is_git_meta(rel: str) -> bool:
    # any `.git` component, in any case: a gitfile can repoint the worktree (review C1)
    return ".git" in (part.casefold() for part in PurePosixPath(rel).parts)


def check_path(
    worktree: Path, path: str, op: str, approved: set[str] | frozenset[str] = frozenset()
) -> Decision:
    if op not in ("read", "write", "delete"):
        return Decision(False, f"unknown operation {op!r}", Tier.NEVER)
    if not path or "\x00" in path:
        return Decision(False, "empty or invalid path", Tier.NEVER)
    wt = worktree.resolve()
    given = Path(path)
    candidate = given if given.is_absolute() else wt / given
    resolved = candidate.resolve(strict=False)
    if is_env_file(path) or is_env_file(str(resolved)):
        return Decision(False, "env files are secrets and are never read or written", Tier.NEVER)
    try:
        rel = resolved.relative_to(wt).as_posix()
    except ValueError:
        return Decision(False, f"{path} is outside the worktree", Tier.NEVER)
    if op == "read":
        return Decision(True, "read inside worktree")
    if _is_git_meta(rel):
        return Decision(False, "git metadata is managed by the orchestrator", Tier.NEVER)
    if rel not in approved and match_any(
        rel,
        (*PROTECTED, *MEMORY_FILES, *SECURITY_BOUNDARY, *DEPENDENCY_MANIFESTS, *ALWAYS_ASK_INFRA),
    ):
        return Decision(False, f"{rel} needs an approval that names this path", Tier.ASK_FIRST)
    return Decision(True, f"{op} inside worktree")


# D15: no test runner here. Running tests runs repository code, which happens only in the
# container sandbox (ARCHITECTURE §15); the orchestrator runs the gates and reports them.
_ALLOWED: tuple[tuple[str, ...], ...] = (
    ("git", "diff"),
    ("git", "status"),
    ("git", "log"),
    ("git", "show"),
    ("ls",),
)
# `$`, `~`, globs, braces and backslashes are expanded by the shell after this check (C2)
_FORBIDDEN_TEXT = (
    ";",
    "&",
    "|",
    "`",
    "$",
    ">",
    "<",
    "\n",
    "\r",
    "*",
    "?",
    "[",
    "]",
    "{",
    "}",
    "\\",
)


def check_command(cmd: str) -> Decision:
    if not cmd.strip():
        return Decision(False, "empty command", Tier.NEVER)
    for ch in _FORBIDDEN_TEXT:
        if ch in cmd:
            return Decision(False, f"shell operator {ch!r} is not allowed", Tier.NEVER)
    try:
        argv = shlex.split(cmd)
    except ValueError as e:
        return Decision(False, f"unparseable command: {e}", Tier.NEVER)
    for arg in argv[1:]:
        value = arg.split("=", 1)[1] if arg.startswith("-") and "=" in arg else arg
        if arg.startswith("~") or "=~" in arg or ":~" in arg:  # tilde the shell expands
            return Decision(False, f"argument {arg!r} expands to a home directory", Tier.NEVER)
        if arg == "--no-index":
            return Decision(False, "--no-index reads files outside the repository", Tier.NEVER)
        if arg.startswith("--output"):
            return Decision(False, "--output writes files outside the policy's view", Tier.NEVER)
        if is_env_file(value):
            return Decision(False, "env files are never read", Tier.NEVER)
        if value.startswith("/") or ".." in PurePosixPath(value).parts:
            return Decision(False, f"argument {arg!r} leaves the worktree", Tier.NEVER)
    if any(tuple(argv[: len(p)]) == p for p in _ALLOWED):
        return Decision(True, "allowlisted command")
    return Decision(False, f"command not on the allowlist: {argv[0]}", Tier.ASK_FIRST)


def _max(a: Tier, b: Tier) -> Tier:
    return a if _RANK[a] >= _RANK[b] else b


def classify(plan: Mapping[str, Any]) -> tuple[Tier, list[str]]:
    tier, reasons = Tier.DO_FREELY, []
    actions = [str(a) for a in plan.get("actions_needing_approval") or []]
    for a in actions:
        if _NEVER_ACTION.search(a):
            tier = _max(tier, Tier.NEVER)
            reasons.append(f"never without explicit approval: {a}")
        else:
            tier = _max(tier, Tier.ASK_FIRST)
            reasons.append(f"planner asks for approval: {a}")
    text = " ".join(
        [str(plan.get("summary", "")), *actions, *[str(r) for r in plan.get("risks") or []]]
    )
    if _ASK_TEXT.search(text):
        tier = _max(tier, Tier.ASK_FIRST)
        reasons.append("dependency install or quota-spending eval")
    for f in [str(x) for x in plan.get("files_to_change") or []]:
        if is_env_file(f):
            tier = _max(tier, Tier.NEVER)
            reasons.append(f"env file: {f}")
        elif match_any(f, (*PROTECTED, *MEMORY_FILES)):
            tier = _max(tier, Tier.ASK_FIRST)
            reasons.append(f"protected path: {f}")
        elif match_any(f, (*SECURITY_BOUNDARY, *DEPENDENCY_MANIFESTS, *ALWAYS_ASK_INFRA)):
            tier = _max(tier, Tier.ASK_FIRST)
            reasons.append(f"security, dependency or deployment path: {f}")
    return tier, reasons


def diff_gate(
    changed: Iterable[ChangedFile], approved: set[str] | frozenset[str]
) -> list[Violation]:
    out: list[Violation] = []
    for f in changed:
        p = f.path
        if is_env_file(p):
            out.append(Violation(p, Tier.NEVER, "env file in the diff"))
            continue
        if _is_git_meta(p):
            out.append(Violation(p, Tier.NEVER, "git metadata in the diff"))
            continue
        secret = next((ln for ln in f.lines if looks_like_secret(ln)), None)
        if secret is not None:
            out.append(Violation(p, Tier.NEVER, "possible secret in the diff"))
            continue
        if p in approved:
            continue
        if match_any(p, (*PROTECTED, *MEMORY_FILES)):
            out.append(Violation(p, Tier.ASK_FIRST, "protected path"))
        elif match_any(p, (*SECURITY_BOUNDARY, *DEPENDENCY_MANIFESTS, *ALWAYS_ASK_INFRA)):
            out.append(Violation(p, Tier.ASK_FIRST, "security, dependency or deployment path"))
        elif match_any(p, COMPOSE) and not all(_COMPOSE_HARMLESS.search(ln) for ln in f.lines):
            out.append(
                Violation(
                    p,
                    Tier.ASK_FIRST,
                    "compose change outside the harmless keys (healthcheck, restart,"
                    " depends_on, comments)",
                )
            )
        elif match_any(p, INFRA) and any(_INFRA_LINE.search(ln) for ln in f.lines):
            out.append(
                Violation(
                    p,
                    Tier.ASK_FIRST,
                    "infrastructure change touches networking, secrets, persistence or security",
                )
            )
        elif match_any(p, WORKFLOWS) and any(_WORKFLOW_LINE.search(ln) for ln in f.lines):
            out.append(Violation(p, Tier.ASK_FIRST, "workflow change touches secrets or deploy"))
        elif f.status == "D":
            out.append(Violation(p, Tier.ASK_FIRST, "deletes a pre-existing file"))
    return out


CREDENTIAL_NAME = re.compile(r"(?i)(KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL|^ANTHROPIC_)")


def child_env(env: Mapping[str, str] = os.environ) -> dict[str, str]:
    """Environment for child processes with credentials removed (AD-04)."""
    return {k: v for k, v in env.items() if not CREDENTIAL_NAME.search(k)}


def host_git_env(env: Mapping[str, str] = os.environ) -> dict[str, str]:
    """`child_env` without `GIT_*`: an inherited `GIT_CONFIG_PARAMETERS` (set by `git -c`, a
    hook or an alias that launched devagent) could define a filter driver that a planted
    `.gitattributes` runs on the host (third verification V3)."""
    return {k: v for k, v in child_env(env).items() if not k.startswith("GIT_")}
