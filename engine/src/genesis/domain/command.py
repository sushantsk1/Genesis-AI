"""Creator command envelope and receipt contracts (§13)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

CommandType = Literal[
    "RAIN",
    "DROUGHT",
    "FLOOD",
    "EARTHQUAKE",
    "DISEASE",
    "GIFT_RESOURCE",
    "DISCOVER_DEPOSIT",
    "INTRODUCE_CITIZENS",
    "MESSAGE_CITIZEN",
    "PAUSE",
    "RESUME",
    "ADVANCE",
]


class CreatorCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal[1] = 1
    world_id: str = Field(min_length=1)
    type: CommandType
    target: str = Field(default="world", max_length=64)
    params: dict[str, Any] = Field(default_factory=dict)
    note: str | None = Field(default=None, max_length=400)


class CommandReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    external_id: str = Field(min_length=1)
    payload_hash: str = Field(min_length=1)
    actor_id: str = Field(min_length=1)
    status: Literal["accepted", "pending", "applied", "rejected", "failed"]
    reason: str = ""
    result_event_ids: list[str] = Field(default_factory=list)
    accepted_at: str = ""
