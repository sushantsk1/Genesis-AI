"""Citizen identity, temperament, needs, goals, plans, and skills contracts."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Personality(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    openness: int = Field(ge=0, le=1000)
    conscientiousness: int = Field(ge=0, le=1000)
    extraversion: int = Field(ge=0, le=1000)
    agreeableness: int = Field(ge=0, le=1000)
    emotional_sensitivity: int = Field(ge=0, le=1000)
    ambition: int = Field(ge=0, le=1000)
    risk_tolerance: int = Field(ge=0, le=1000)
    empathy: int = Field(ge=0, le=1000)
    honesty: int = Field(ge=0, le=1000)
    aggression: int = Field(ge=0, le=1000)
    curiosity: int = Field(ge=0, le=1000)


class Values(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    autonomy: int = Field(ge=0, le=1000)
    fairness: int = Field(ge=0, le=1000)
    loyalty: int = Field(ge=0, le=1000)
    security: int = Field(ge=0, le=1000)
    tradition: int = Field(ge=0, le=1000)
    wealth: int = Field(ge=0, le=1000)
    knowledge: int = Field(ge=0, le=1000)


class Emotions(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    fear: int = Field(default=0, ge=0, le=1000)
    anger: int = Field(default=0, ge=0, le=1000)
    joy: int = Field(default=500, ge=0, le=1000)
    grief: int = Field(default=0, ge=0, le=1000)
    stress: int = Field(default=100, ge=0, le=1000)
    loneliness: int = Field(default=0, ge=0, le=1000)
    boredom: int = Field(default=0, ge=0, le=1000)
    recognition_deficit: int = Field(default=0, ge=0, le=1000)
    curiosity_drive: int = Field(default=300, ge=0, le=1000)


class CitizenState(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1)
    name: str = Field(min_length=1, max_length=64)
    birth_day: int
    death_day: int | None = None
    death_cause: str | None = None
    appearance_seed: int = Field(ge=0)
    reproductive_category: Literal["A", "B"]
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    settlement_id: str | None = None
    household_id: str | None = None
    account_id: str = Field(min_length=1)
    job: str | None = None
    hobby: str = "storytelling"
    health_milli: int = Field(default=1000, ge=0, le=1000)
    hunger_milli: int = Field(default=100, ge=0, le=1000)
    thirst_milli: int = Field(default=100, ge=0, le=1000)
    fatigue_milli: int = Field(default=100, ge=0, le=1000)
    safety_deficit_milli: int = Field(default=0, ge=0, le=1000)
    social_deficit_milli: int = Field(default=100, ge=0, le=1000)
    life_satisfaction_milli: int = Field(default=700, ge=0, le=1000)
    emotion: Emotions = Field(default_factory=Emotions)
    personality: Personality
    values: Values
    status: Literal["alive", "dead", "detained"] = "alive"
    detained_until_day: int | None = None
    illness_days_remaining: int = Field(default=0, ge=0)
    illness_daily_damage_milli: int = Field(default=0, ge=0)
    last_decision_day: int = -1
    last_decision_mode: Literal["utility", "llm_primary", "llm_strategic", "fallback", "genesis"] = "genesis"
    last_llm_day: int = -1
    last_llm_attempt_day: int = -1
    last_goal_reassess_day: int = 0
    action_preferences: dict[str, int] = Field(default_factory=dict)
    recent_action_families: list[str] = Field(default_factory=list)
    failed_action_counts: dict[str, int] = Field(default_factory=dict)


class GoalState(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1)
    citizen_id: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    target_id: str | None = None
    priority_milli: int = Field(ge=0, le=1000)
    progress_milli: int = Field(default=0, ge=0, le=1000)
    status: Literal["active", "completed", "failed", "abandoned"] = "active"
    is_long_term: bool = False
    deadline_day: int | None = None
    created_day: int = Field(ge=0)


class PlanState(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1)
    citizen_id: str = Field(min_length=1)
    origin_decision_event: str
    origin_mode: Literal["utility", "llm_primary", "llm_strategic", "fallback"]
    goal_id: str | None = None
    template_id: str = Field(min_length=1)
    target_ids: list[str] = Field(default_factory=list)
    created_day: int = Field(ge=0)
    review_due_day: int = Field(ge=0)
    expiry_day: int = Field(ge=0)
    step_index: int = Field(default=0, ge=0)
    status: Literal["active", "completed", "interrupted", "expired"] = "active"
    interrupt_reason: str | None = None
    rules_version: str = "2.0.0"
