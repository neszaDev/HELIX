import uuid
from datetime import datetime
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ConfigOverrides(BaseModel):
    model_config = ConfigDict(extra="forbid")
    chunk_size: int | None = Field(None, ge=64, le=1000)
    overlap: int | None = Field(None, ge=0, le=500)
    top_k: int | None = Field(None, ge=1, le=20)
    threshold: float | None = Field(None, ge=0.0, le=1.0)


class EvalCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset: Literal["helix-core"]
    config_overrides: ConfigOverrides | None = None


class EvalConfig(BaseModel):
    chunk_size: int
    overlap: int
    top_k: int
    threshold: float
    embedding_model: str

    @model_validator(mode="after")
    def overlap_below_half(self) -> Self:
        if self.overlap * 2 > self.chunk_size:
            raise ValueError("overlap must be at most half of chunk_size")
        return self


class EvalRunOut(BaseModel):
    id: uuid.UUID
    dataset_name: str
    dataset_version: str
    config: dict[str, Any]
    status: str
    summary: dict[str, Any]
    is_baseline: bool
    started_at: datetime
    completed_at: datetime | None


class EvalResultOut(BaseModel):
    case_id: str
    category: str
    metrics: dict[str, Any]
    passed: bool
    details: dict[str, Any]
    latency_ms: int | None


class EvalDetail(EvalRunOut):
    results: list[EvalResultOut]
    baseline_delta: dict[str, Any] | None


class EvalPage(BaseModel):
    items: list[EvalRunOut]
    next_cursor: str | None
