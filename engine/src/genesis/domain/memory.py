"""Episodic, semantic, and social memory contracts (§5.5)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class MemoryState(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1)
    citizen_id: str = Field(min_length=1)
    day: int = Field(ge=0)
    event_ids: list[str] = Field(default_factory=list)
    kind: Literal["episodic", "semantic", "social", "procedural"]
    salience_milli: int = Field(ge=0, le=1000)
    tags: list[str] = Field(default_factory=list)
    summary: str = Field(max_length=240)
    visibility: Literal["private", "public"] = "private"
    related_citizen_id: str | None = None
