"""Role output contracts (ARCHITECTURE §8). The orchestrator re-validates every output."""

from __future__ import annotations

from pathlib import Path
from typing import Any

_STR = {"type": "string"}
_STRS = {"type": "array", "items": _STR}
_OPT_STR = {"type": ["string", "null"]}

SCHEMAS: dict[str, dict[str, Any]] = {
    "planner": {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "summary",
            "files_to_change",
            "tests_to_add",
            "change_class",
            "actions_needing_approval",
            "risks",
        ],
        "properties": {
            "summary": _STR,
            "files_to_change": _STRS,
            "tests_to_add": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["path", "name"],
                    "properties": {"path": _STR, "name": _STR, "asserts": _STR},
                },
            },
            "change_class": {"type": "string", "enum": ["api", "web", "docs", "mixed"]},
            "actions_needing_approval": _STRS,
            "risks": _STRS,
            "no_test_reason": _OPT_STR,
            "blocked_reason": _OPT_STR,
        },
    },
    "developer": {
        "type": "object",
        "additionalProperties": False,
        "required": ["phase", "files_changed", "tests_touched", "notes"],
        "properties": {
            "phase": {"type": "string", "enum": ["RED", "GREEN", "FIX"]},
            "files_changed": _STRS,
            "tests_touched": _STRS,
            "notes": _STR,
            "blocked_reason": _OPT_STR,
        },
    },
    "reviewer": {
        "type": "object",
        "additionalProperties": False,
        "required": ["verdict", "findings"],
        "properties": {
            "verdict": {"type": "string", "enum": ["APPROVED", "CHANGES_REQUIRED", "BLOCKED"]},
            "findings": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["severity", "summary"],
                    "properties": {
                        "severity": {
                            "type": "string",
                            "enum": ["CRITICAL", "HIGH", "MEDIUM", "LOW"],
                        },
                        "file": _OPT_STR,
                        "line": {"type": ["integer", "null"]},
                        "summary": _STR,
                    },
                },
            },
        },
    },
}

_TYPES: dict[str, tuple[type, ...]] = {
    "object": (dict,),
    "array": (list,),
    "string": (str,),
    "integer": (int,),
    "boolean": (bool,),
    "null": (type(None),),
}


def _check(value: Any, schema: dict[str, Any], where: str, errors: list[str]) -> None:
    types = schema.get("type")
    if types is not None:
        names = [types] if isinstance(types, str) else types
        ok = any(
            isinstance(value, _TYPES[n]) and not (n == "integer" and isinstance(value, bool))
            for n in names
        )
        if not ok:
            errors.append(f"{where}: expected {'/'.join(names)}")
            return
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{where}: {value!r} not in {schema['enum']}")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for req in schema.get("required", []):
            if req not in value:
                errors.append(f"{where}.{req}: required")
        if schema.get("additionalProperties") is False:
            for extra in set(value) - set(props):
                errors.append(f"{where}.{extra}: not allowed")
        for k, sub in props.items():
            if k in value:
                _check(value[k], sub, f"{where}.{k}", errors)
    if isinstance(value, list) and "items" in schema:
        for i, item in enumerate(value):
            _check(item, schema["items"], f"{where}[{i}]", errors)


def validate(role: str, output: Any) -> list[str]:
    errors: list[str] = []
    _check(output, SCHEMAS[role], role, errors)
    return errors


def prompt_path(role: str) -> Path:
    """The system-prompt file appended to a role's session (A2 runtime)."""
    path = Path(__file__).parent / "prompts" / f"{role}.md"
    if not path.is_file():
        raise KeyError(f"no prompt for role {role!r}")
    return path
