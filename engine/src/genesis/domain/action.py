"""Typed action candidates, intents, and validation contracts (§6, §24.3)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class CandidateAction(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    candidate_id: str = Field(min_length=1, max_length=48)
    action_type: str = Field(min_length=1)
    action_family: str = Field(min_length=1)
    params: dict[str, Any] = Field(default_factory=dict)
    target_id: str | None = None
    target_x: int | None = None
    target_y: int | None = None
    need_relief_milli: int = Field(default=0, ge=0, le=1000)
    goal_progress_milli: int = Field(default=0, ge=0, le=1000)
    value_fit_milli: int = Field(default=500, ge=0, le=1000)
    social_effect_milli: int = Field(default=0, ge=0, le=1000)
    curiosity_milli: int = Field(default=0, ge=0, le=1000)
    commitment_milli: int = Field(default=0, ge=0, le=1000)
    risk_milli: int = Field(default=0, ge=0, le=1000)
    cost_milli: int = Field(default=0, ge=0, le=1000)
    duration_phases: int = Field(default=1, ge=1, le=4)
    priority_class: Literal["emergency", "commitment", "normal", "leisure"] = "normal"
    summary: str = Field(default="", max_length=120)


class PlanCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    plan_candidate_id: str = Field(min_length=1, max_length=48)
    template_id: str = Field(min_length=1)
    goal_kind: str = Field(min_length=1)
    target_ids: list[str] = Field(default_factory=list)
    allowed_horizons: list[Literal[1, 7, 14, 30, 90]] = Field(default_factory=lambda: [7, 14, 30])
    summary: str = Field(default="", max_length=120)


class Intent(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    actor_id: str = Field(min_length=1)
    day: int = Field(ge=0)
    phase: Literal["DAWN", "WORK", "SOCIAL", "NIGHT"]
    candidate_id: str = Field(min_length=1, max_length=48)
    action_type: str = Field(min_length=1)
    params: dict[str, Any] = Field(default_factory=dict)
    rationale: str = Field(default="", max_length=240)
    message: str | None = Field(default=None, max_length=400)
    plan_candidate_id: str | None = Field(default=None, max_length=48)
    horizon_days: Literal[1, 7, 14, 30, 90] | None = None
    source_observation_ids: list[str] = Field(default_factory=list)
    decision_mode: Literal["utility", "llm_primary", "llm_strategic", "fallback"] = "utility"


class ValidationResult(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    ok: bool
    reason_code: str = "ok"
    detail: str = ""
