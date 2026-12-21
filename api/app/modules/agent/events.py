from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class Event:
    """One SSE event (docs/API.md): run, status, step, step_result, token, citation, usage,
    done or error."""

    name: str
    data: dict[str, Any]
