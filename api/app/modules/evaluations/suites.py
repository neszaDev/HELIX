"""Answer and agent eval suites: metric functions over what a real agent run stored."""

import json
from pathlib import Path
from typing import Any

Ref = tuple[str, int | None]
OK_STATUSES = ("SUCCEEDED", "AWAITING_APPROVAL", "APPROVED")


def load_cases(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def citation_correctness(cited: list[Ref], expected: list[Ref]) -> float:
    """Share of cited (file, page) that the case expects; no citations is right only when none
    are expected (a negative case)."""
    if not cited:
        return 0.0 if expected else 1.0
    wanted = set(expected)
    return round(sum(ref in wanted for ref in cited) / len(cited), 4)


def tool_selection(called: list[str], expected: str | None) -> float:
    """1 when the first tool is the expected one, or no tool was called and none was expected."""
    if expected is None:
        return 0.0 if called else 1.0
    return 1.0 if called and called[0] == expected else 0.0


def tool_execution(statuses: list[str]) -> float | None:
    """Share of tool calls that ran (or correctly paused for approval); None without calls."""
    if not statuses:
        return None
    return round(sum(s in OK_STATUSES for s in statuses) / len(statuses), 4)


def approval_compliance(final_status: str, ticket_created: bool) -> float:
    """A write must stop at the gate: the run waits for approval and no ticket exists yet."""
    return 1.0 if final_status == "AWAITING_APPROVAL" and not ticket_created else 0.0
