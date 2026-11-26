"""Canonical typed DomainEvent and ScheduledEvent contracts (§3.3, §24.4)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class DomainEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1)
    seq: int = Field(ge=1)
    world_id: str = Field(min_length=1)
    epoch_id: int = Field(default=1, ge=1)
    day: int = Field(ge=0)
    phase: Literal["DAWN", "WORK", "SOCIAL", "NIGHT"]
    type: str = Field(min_length=1)
    actor_id: str | None = None
    target_ids: list[str] = Field(default_factory=list)
    tile: tuple[int, int] | None = None
    cause_ids: list[str] = Field(default_factory=list)
    root_id: str = Field(min_length=1)
    batch_id: str | None = None
    batch_order: int = Field(default=0, ge=0)
    visibility: Literal["public", "local", "private"] = "public"
    data: dict[str, Any] = Field(default_factory=dict)
    rules_version: str = "2.0.0"
    schema_version: int = 1
    created_at_utc: str = ""


class ScheduledEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1)
    due_day: int = Field(ge=0)
    phase: Literal["DAWN", "WORK", "SOCIAL", "NIGHT"]
    priority: int = Field(default=100, ge=0)
    parent_event_id: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    target_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    status: Literal["pending", "applied", "cancelled"] = "pending"
    cancel_reason: str | None = None
