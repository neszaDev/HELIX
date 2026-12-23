"""Scripted, deterministic runtime for A0 (no Claude, no network, no quota).

Script: {"default": {...}, "tasks": {"<task title>": {...}}}. Keys are "role.PHASE" or
"role"; each value is a list of steps used in order, the last one repeating. A step may
have: output, raw_output, status, sleep_s, raise, edits {relpath: content|null}.
"{key}" in any string is replaced with the assignment's task_key.
"""

from __future__ import annotations

import json
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from devagent.runtime.base import Assignment, SessionResult, SessionStatus


def _sub(value: Any, key: str) -> Any:
    if isinstance(value, str):
        return value.replace("{key}", key)
    if isinstance(value, list):
        return [_sub(v, key) for v in value]
    if isinstance(value, dict):
        return {_sub(k, key): _sub(v, key) for k, v in value.items()}
    return value


class MockRuntime:
    name = "mock"

    def __init__(self, script: dict[str, Any]) -> None:
        self.script = script
        self._calls: defaultdict[tuple[str, str], int] = defaultdict(int)

    @classmethod
    def from_file(cls, path: Path) -> MockRuntime:
        return cls(json.loads(path.read_text()))

    def _steps(self, a: Assignment) -> tuple[str, list[dict[str, Any]]]:
        task = self.script.get("tasks", {}).get(a.task_title, {})
        default = self.script.get("default", {})
        for source in (task, default):
            for k in (f"{a.role}.{a.phase}", a.role):
                if k in source:
                    return k, source[k]
        raise LookupError(f"mock script has no entry for {a.role}.{a.phase}")

    def run(self, a: Assignment) -> SessionResult:
        k, steps = self._steps(a)
        i = self._calls[(a.task_title, k)]
        self._calls[(a.task_title, k)] += 1
        step: dict[str, Any] = _sub(
            steps[min(i, len(steps) - 1)], str(a.inputs.get("task_key", ""))
        )
        transcript = json.dumps({"role": a.role, "phase": a.phase, "step": step}, sort_keys=True)
        sleep = float(step.get("sleep_s", 0))
        if sleep:
            time.sleep(min(sleep, a.timeout_s))
            if sleep > a.timeout_s:
                return SessionResult(SessionStatus.TIMEOUT, None, transcript=transcript)
        if "raise" in step:
            raise RuntimeError(str(step["raise"]))
        if step.get("edits"):
            self._apply(a.worktree, step["edits"])
        if "status" in step:
            return SessionResult(SessionStatus(step["status"]), None, transcript=transcript)
        if "raw_output" in step:
            try:
                parsed = json.loads(step["raw_output"])
            except json.JSONDecodeError:
                return SessionResult(SessionStatus.INVALID_OUTPUT, None, transcript=transcript)
            if not isinstance(parsed, dict):
                return SessionResult(SessionStatus.INVALID_OUTPUT, None, transcript=transcript)
            return SessionResult(SessionStatus.OK, parsed, transcript=transcript)
        return SessionResult(
            SessionStatus.OK,
            dict(step.get("output", {})),
            external_session_id=f"mock-{a.role}-{i}",
            usage={"input_tokens": 0, "output_tokens": 0},
            transcript=transcript,
        )

    @staticmethod
    def _apply(worktree: Path | None, edits: dict[str, str | None]) -> None:
        if worktree is None:
            raise ValueError("edits need a worktree")
        root = worktree.resolve()
        targets = {rel: (root / rel).resolve() for rel in edits}
        for rel, target in targets.items():  # validate all before touching anything
            if not target.is_relative_to(root):
                raise ValueError(f"mock edit {rel} is outside the worktree")
        for rel, target in targets.items():
            content = edits[rel]
            if content is None:
                target.unlink(missing_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content)
