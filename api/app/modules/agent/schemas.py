import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    tool_call_id: uuid.UUID
    note: str | None = Field(default=None, max_length=500)


class CancelOut(BaseModel):
    id: uuid.UUID
    status: str


class ApprovalItem(BaseModel):
    tool_call_id: uuid.UUID
    run_id: uuid.UUID
    run_code: str
    tool: str
    arguments: dict[str, Any]
    created_at: datetime


class ApprovalPage(BaseModel):
    items: list[ApprovalItem]


class RunItem(BaseModel):
    id: uuid.UUID
    code: str
    status: str
    input: str
    tool_count: int
    input_tokens: int
    output_tokens: int
    latency_ms: int | None
    started_at: datetime
    requires_approval: bool


class RunPage(BaseModel):
    items: list[RunItem]
    next_cursor: str | None


class ToolCallOut(BaseModel):
    id: uuid.UUID
    step: int
    tool_name: str
    arguments: dict[str, Any]
    result: dict[str, Any] | None
    status: str
    requires_approval: bool
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    decision_note: str | None
    error_message: str | None
    latency_ms: int | None
    created_at: datetime


class LlmCallOut(BaseModel):
    provider: str
    model: str
    purpose: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    status: str
    error_code: str | None
    created_at: datetime


class RunMessage(BaseModel):
    id: uuid.UUID
    role: str
    content: str
    citations: list[dict[str, Any]]
    created_at: datetime


class RunDetail(BaseModel):
    id: uuid.UUID
    code: str
    status: str
    input: str
    conversation_id: uuid.UUID
    user_id: uuid.UUID
    reasoning_summary: str | None
    provider: str | None
    model: str | None
    iterations: int
    input_tokens: int
    output_tokens: int
    latency_ms: int | None
    error_code: str | None
    started_at: datetime
    completed_at: datetime | None
    tool_calls: list[ToolCallOut]
    llm_calls: list[LlmCallOut]
    messages: list[RunMessage]
