"""PreToolUse hook (AD-09 layer 3): Claude Code passes the tool call as JSON on stdin.

Exit 0 allows the call; exit 2 blocks it and Claude sees stderr. Anything unexpected
(bad JSON, unknown tool, audit failure) is denied: the hook fails closed.
"""

from __future__ import annotations

import json
from pathlib import Path, PurePosixPath
from typing import Any

from devagent.policy import Decision, Tier, check_command, check_path
from devagent.store import Store

_READ_TOOLS = {"Read": "file_path", "NotebookRead": "notebook_path"}
_WRITE_TOOLS = {
    "Write": "file_path",
    "Edit": "file_path",
    "MultiEdit": "file_path",
    "NotebookEdit": "notebook_path",
}
_SEARCH_TOOLS = {"Grep", "Glob", "LS"}


def _pattern_ok(value: Any) -> bool:
    return value is None or (
        isinstance(value, str)
        and not value.startswith("/")
        and ".." not in PurePosixPath(value).parts
    )


def decide(tool: str, inp: dict[str, Any], worktree: Path, approved: set[str]) -> Decision:
    if tool in _READ_TOOLS or tool in _WRITE_TOOLS:
        key = _READ_TOOLS.get(tool) or _WRITE_TOOLS[tool]
        path = inp.get(key)
        if not isinstance(path, str):
            return Decision(False, f"{tool}: missing {key}", Tier.NEVER)
        return check_path(worktree, path, "read" if tool in _READ_TOOLS else "write", approved)
    if tool in _SEARCH_TOOLS:
        path = inp.get("path")
        if path is not None:
            if not isinstance(path, str):
                return Decision(False, f"{tool}: bad path", Tier.NEVER)
            d = check_path(worktree, path, "read")
            if not d.allowed:
                return d
        for key in ("pattern", "glob") if tool == "Glob" else ("glob",):
            if not _pattern_ok(inp.get(key)):
                return Decision(False, f"{tool}: {key} leaves the worktree", Tier.NEVER)
        return Decision(True, "search inside worktree")
    if tool == "Bash":
        cmd = inp.get("command")
        if not isinstance(cmd, str):
            return Decision(False, "Bash: missing command", Tier.NEVER)
        return check_command(cmd)
    if tool == "StructuredOutput":  # the session's final answer; it touches nothing (M4)
        return Decision(True, "structured output")
    return Decision(False, f"tool {tool!r} is not permitted", Tier.NEVER)


def pretooluse(raw: str, worktree: Path, store: Store, task_id: str) -> tuple[int, str]:
    try:
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise ValueError("payload is not an object")
        tool, inp = payload.get("tool_name"), payload.get("tool_input")
        if not isinstance(tool, str) or not isinstance(inp, dict):
            raise ValueError("tool_name/tool_input missing")
        d = decide(tool, inp, worktree, store.approved_scope(task_id))
    except Exception as e:  # fail closed on any parse or policy error
        tool, d = "?", Decision(False, f"malformed hook input: {type(e).__name__}", Tier.NEVER)
    try:
        store.audit(
            "hook",
            "policy_allow" if d.allowed else "policy_deny",
            {"tool": tool, "reason": d.reason, "tier": d.tier},
            task_id=task_id,
        )
    except Exception as e:
        return 2, f"devagent policy: audit failed ({type(e).__name__}); denying"
    return (0, "") if d.allowed else (2, f"devagent policy: {d.reason}")
