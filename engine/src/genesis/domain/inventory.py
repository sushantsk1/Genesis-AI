"""Closed-accounting ledger, market orders, jobs, debts, leases, and estates."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class AccountState(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1)
    owner_type: Literal[
        "citizen",
        "household",
        "settlement",
        "institution",
        "structure",
        "market_escrow",
        "environment",
        "source_sink",
    ]
    owner_id: str | None = None
    kind: Literal["normal", "escrow", "source_sink"] = "normal"
    capacity_limits: dict[str, int] = Field(default_factory=dict)


class MarketOrder(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1)
    actor_id: str = Field(min_length=1)
    market_id: str = Field(min_length=1)
    side: Literal["buy", "sell"]
    resource: str = Field(min_length=1)
    qty_remaining: int = Field(ge=0)
    limit_price_cents: int = Field(ge=1)
    escrow_account_id: str = Field(min_length=1)
    escrow_cents_remaining: int = Field(default=0, ge=0)
    created_seq: int = Field(ge=0)
    expiry_day: int = Field(ge=0)
    status: Literal["open", "filled", "cancelled", "expired"] = "open"


class JobContract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1)
    employer_account_id: str = Field(min_length=1)
    worker_id: str = Field(min_length=1)
    job_kind: str = Field(min_length=1)
    daily_wage_cents: int = Field(ge=0)
    start_day: int = Field(ge=0)
    end_day: int = Field(ge=0)
    status: Literal["active", "completed", "breached", "quit"] = "active"
