"""World, tile, weather, ecology, and epoch domain contracts."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

BiomeType = Literal["grass", "forest", "hill", "mountain", "river", "lake", "coast"]
WeatherPattern = Literal["clear", "cloud", "rain", "storm"]
WorldStatus = Literal["running", "paused", "extinct", "stale", "storage_paused", "degraded"]


class WorldMeta(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1)
    seed: int = Field(ge=0)
    day: int = Field(ge=0)
    phase: Literal["DAWN", "WORK", "SOCIAL", "NIGHT"]
    schema_version: int = Field(ge=1)
    rules_version: str = Field(min_length=1)
    config_hash: str = Field(min_length=1)
    status: WorldStatus = "running"
    epoch_id: int = Field(default=1, ge=1)
    last_completed_slot: int = Field(ge=0)
    pending_slot: int | None = None
    days_completed_in_pending_slot: int = Field(default=0, ge=0)
    paused: bool = False
    pause_started_at: int | None = None
    skipped_slots: int = Field(default=0, ge=0)
    last_seq: int = Field(default=0, ge=0)
    terrain_version: int = Field(default=1, ge=1)
    weather_pattern: WeatherPattern = "clear"
    temperature_c_tenths: int = 180
    global_moisture_milli: int = Field(default=600, ge=0, le=1000)
    drought_streak_days: int = Field(default=0, ge=0)
    flood_streak_days: int = Field(default=0, ge=0)
    wildlife_stock: int = Field(default=60, ge=0)
    wildlife_capacity: int = Field(default=100, ge=0)
    pollution_milli: int = Field(default=0, ge=0)


class TileState(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    x: int = Field(ge=0)
    y: int = Field(ge=0)
    biome: BiomeType
    elevation: int = Field(ge=0, le=1000)
    fertility_milli: int = Field(ge=0, le=1000)
    moisture_milli: int = Field(ge=0, le=1000)
    wood_stock_milli: int = Field(default=0, ge=0)
    stone_stock_milli: int = Field(default=0, ge=0)
    iron_ore_stock_milli: int = Field(default=0, ge=0)
    gold_ore_stock_milli: int = Field(default=0, ge=0)
    water_stock_milli: int = Field(default=0, ge=0)
    replant_days_remaining: int = Field(default=0, ge=0)
    owner_id: str | None = None
    settlement_id: str | None = None
    passable: bool = True
    has_road: bool = False
    has_bridge: bool = False


class WorldEpoch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: int = Field(ge=1)
    world_id: str
    previous_hash: str
    first_seq: int = Field(ge=0)
    last_seq: int = Field(ge=0)
    archive_hash: str = ""
    status: Literal["active", "archived", "recovered"] = "active"
