"""Strict Pydantic schemas for bounded LLM decision output and WorldView (§12.1)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class DecisionOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    plan_candidate_id: str | None = Field(default=None, max_length=48)
    horizon_days: Literal[1, 7, 14, 30, 90] | None = None
    candidate_id: str = Field(min_length=1, max_length=48)
    rationale: str = Field(max_length=240)
    message: str | None = Field(default=None, max_length=400)


class WorldView(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    citizen_id: str
    name: str
    day: int
    phase: Literal["DAWN", "WORK", "SOCIAL", "NIGHT"]
    age_years: int
    x: int
    y: int
    settlement_id: str | None
    job: str | None
    needs: dict[str, int]
    personality: dict[str, int]
    values: dict[str, int]
    inventory: dict[str, int]
    active_goals: list[dict[str, Any]]
    active_plan: dict[str, Any] | None
    beliefs: list[dict[str, Any]]
    memories: list[dict[str, Any]]
    nearby_tiles: list[dict[str, Any]]
    nearby_structures: list[dict[str, Any]]
    nearby_citizens: list[dict[str, Any]]
    local_market_orders: list[dict[str, Any]]
    creator_messages: list[dict[str, Any]]
