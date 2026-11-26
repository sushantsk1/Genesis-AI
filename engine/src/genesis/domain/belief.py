"""Provenanced claims, observations, and citizen beliefs (§5.2, §24.4)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ClaimState(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    subject_id: str = Field(min_length=1)
    object_id: str = ""
    content_code: str = Field(min_length=1)
    origin_event_id: str = Field(min_length=1)
    is_false_rumor: bool = False


class BeliefState(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    citizen_id: str = Field(min_length=1)
    claim_id: str = Field(min_length=1)
    proposition: str = Field(min_length=1)
    confidence_milli: int = Field(ge=0, le=1000)
    provenance_event_ids: list[str] = Field(default_factory=list)
    source_ids: list[str] = Field(default_factory=list)
    last_updated_day: int = Field(ge=0)
    contradicts_claim_id: str | None = None
