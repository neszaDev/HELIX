"""Runtime adapter interface (AD-03). A0 ships only MockRuntime; Claude comes in A2."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol


class SessionStatus(StrEnum):
    OK = "OK"
    ERROR = "ERROR"
    TIMEOUT = "TIMEOUT"
    USAGE_LIMIT = "USAGE_LIMIT"
    INVALID_OUTPUT = "INVALID_OUTPUT"
    AUTH_BLOCKED = "AUTH_BLOCKED"


@dataclass(frozen=True)
class Assignment:
    role: str  # planner | developer | reviewer
    phase: str  # PLAN | RED | GREEN | FIX | REVIEW
    task_id: str
    task_title: str
    worktree: Path | None
    timeout_s: int
    inputs: dict[str, Any]


@dataclass(frozen=True)
class SessionResult:
    status: SessionStatus
    output: dict[str, Any] | None
    external_session_id: str | None = None
    usage: dict[str, Any] = field(default_factory=dict)
    transcript: str = ""
    detail: str = ""


class Runtime(Protocol):
    name: str

    def run(self, assignment: Assignment) -> SessionResult: ...
