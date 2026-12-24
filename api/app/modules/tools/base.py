"""Tool types shared by the registry and each tool."""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.deps import AuthContext
from app.modules.rag.retrieve import Retrieved


def _upper(v: Any) -> Any:
    return v.strip().upper() if isinstance(v, str) else v


# People type ids in any case. The provider checks these patterns before our validator runs,
# so they accept both cases; the stored and queried value is upper case.
OrderNumber = Annotated[
    str, StringConstraints(pattern=r"^[Oo][Rr][Dd]-\d{4}$"), BeforeValidator(_upper)
]
Sku = Annotated[str, StringConstraints(pattern=r"^[A-Za-z]{2,4}-\d{3,5}$"), BeforeValidator(_upper)]


@dataclass(frozen=True, slots=True)
class ToolContext:
    """Injected by the agent from the session; never model-editable."""

    auth: AuthContext
    db: AsyncSession
    settings: Settings
    run_id: uuid.UUID
    step: int


@dataclass(frozen=True, slots=True)
class ToolOutcome:
    result: dict[str, Any]
    retrieved: list[Retrieved] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class Tool:
    name: str
    description: str
    args_model: type[BaseModel]
    cls: Literal["read", "write"]
    run: Callable[[ToolContext, Any], Awaitable[ToolOutcome]]
    # Write tools: checked before asking for approval; returns an error message or None.
    preflight: Callable[[ToolContext, Any], Awaitable[str | None]] | None = None
