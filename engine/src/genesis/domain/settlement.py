"""Settlements, households, structures, crops, institutions, laws, and knowledge contracts."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class SettlementState(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1)
    name: str = Field(min_length=1, max_length=64)
    center_x: int = Field(ge=0)
    center_y: int = Field(ge=0)
    founding_day: int = Field(ge=0)
    institution_id: str | None = None
    status: Literal["active", "abandoned"] = "active"
    public_account_id: str = Field(min_length=1)


class HouseholdState(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1)
    dwelling_id: str | None = None
    shared_account_id: str = Field(min_length=1)
    settlement_id: str | None = None
    member_ids: list[str] = Field(default_factory=list)
    last_child_attempt_day: int = -100


class StructureState(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    owner_account_id: str = Field(min_length=1)
    settlement_id: str | None = None
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    width: int = Field(default=1, ge=1)
    height: int = Field(default=1, ge=1)
    condition_bp: int = Field(default=10000, ge=0, le=10000)
    status: Literal["planned", "active", "unusable", "ruined"] = "active"
    capacity: int = Field(default=4, ge=0)
    inventory_account_id: str | None = None


class CropState(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1)
    plot_id: str = Field(min_length=1)
    owner_id: str = Field(min_length=1)
    planted_day: int = Field(ge=0)
    seed_input_milli: int = Field(ge=0)
    growth_units: int = Field(default=0, ge=0)
    tended_days: int = Field(default=0, ge=0)
    last_tended_day: int = -1
    moisture_milli: int = Field(default=600, ge=0, le=1000)
    fertility_at_planting_milli: int = Field(default=850, ge=0, le=1000)
    damage_milli: int = Field(default=0, ge=0, le=1000)
    status: Literal["growing", "ready", "harvested", "failed"] = "growing"


class InstitutionState(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1)
    name: str = Field(min_length=1, max_length=64)
    kind: str = Field(min_length=1)
    settlement_id: str | None = None
    constitution: str = Field(min_length=1)
    leader_id: str | None = None
    term_start_day: int = Field(default=0, ge=0)
    term_days: int = Field(default=90, ge=1)
    treasury_account_id: str = Field(min_length=1)
    legitimacy_milli: int = Field(default=700, ge=0, le=1000)
    member_ids: list[str] = Field(default_factory=list)


class LawState(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1)
    institution_id: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    parameter: int
    enacted_day: int = Field(ge=0)
    repealed_day: int | None = None
    vote_event_id: str = Field(min_length=1)
