"""Typed TOML configuration and JSON content registry loader with boot validation (§2, §24.10)."""

from __future__ import annotations

import hashlib
import json
import tomllib
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ConfigValidationError(ValueError):
    """Raised on invalid TOML or content registry configuration (exit code 2)."""


class SimulationConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: int = Field(ge=1)
    rules_version: str = Field(min_length=1)
    world_seed: int = Field(ge=0)
    map_width: int = Field(ge=16, le=512)
    map_height: int = Field(ge=16, le=512)
    founders: int = Field(ge=1, le=200)
    virtual_days_per_slot: int = Field(ge=1, le=30)
    slot_seconds: int = Field(ge=60)
    phases_per_day: Literal[4] = 4
    max_slots_per_run: int = Field(ge=1, le=24)
    max_catchup_slots: int = Field(ge=1, le=168)
    max_living_citizens: int = Field(ge=1, le=1000)
    max_actions_per_citizen_per_day: int = Field(ge=1, le=16)
    max_reactions_per_day: int = Field(ge=1, le=2000)
    max_causal_depth_per_day: int = Field(ge=1, le=16)
    max_path_search_nodes: int = Field(ge=64, le=16384)
    max_run_seconds: int = Field(ge=30, le=3600)
    reserve_commit_seconds: int = Field(ge=5, le=300)
    checkpoint_each_day: bool = True
    calendar_days_per_year: Literal[365] = 365

    @model_validator(mode="after")
    def _check_founders_le_cap(self) -> SimulationConfig:
        if self.founders > self.max_living_citizens:
            raise ValueError("founders cannot exceed max_living_citizens")
        return self


class AIConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    provider: Literal["nvidia"] = "nvidia"
    primary_model: str = Field(min_length=1)
    strategic_model: str = Field(min_length=1)
    paid_provider_allowed: Literal[False] = False
    mode: Literal["offline", "budgeted"] = "offline"
    max_requests_per_run: int = Field(ge=0, le=100)
    target_requests_per_slot: int = Field(ge=0, le=100)
    max_requests_per_utc_month: int = Field(ge=0)
    max_requests_per_utc_day: int = Field(ge=0)
    max_strategic_requests_per_utc_day: int = Field(ge=0)
    max_requests_per_citizen_per_virtual_day: int = Field(ge=0, le=4)
    max_concurrency: int = Field(ge=1, le=4)
    rate_limit_rpm: int = Field(ge=1, le=60)
    profile: Literal["offline", "pilot", "target"] = "pilot"
    provider_verified_rpm: int = Field(ge=0)
    provider_verified_daily_limit: int = Field(ge=0)
    provider_verified_monthly_limit: int = Field(ge=0)
    provider_verified_lifetime_limit: int = Field(ge=0)
    request_timeout_seconds: int = Field(ge=1, le=120)
    max_attempts_per_intent: int = Field(ge=1, le=3)
    input_token_budget: int = Field(ge=256, le=8192)
    output_token_budget: int = Field(ge=64, le=2048)
    max_retrieved_memories: int = Field(ge=1, le=32)
    max_dialogue_chars: int = Field(ge=40, le=1000)


class TerrainConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    tile_size_px: int = Field(ge=8, le=64)
    min_fertile_tiles_within_12: int = Field(ge=10)
    min_forest_tiles_within_24: int = Field(ge=10)
    min_stone_tiles_within_24: int = Field(ge=5)
    min_water_access_tiles: int = Field(ge=1)
    max_seed_retries: int = Field(ge=1, le=100)
    chunk_size: int = Field(ge=8, le=64)


class StartingSettlementConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(min_length=1, max_length=64)
    shelters: int = Field(ge=1)
    farm_plots: int = Field(ge=1)
    wells: int = Field(ge=1)
    granaries: int = Field(ge=1)
    communal_stores: int = Field(ge=1)
    workshops: int = Field(ge=1)
    markets: int = Field(ge=1)
    basic_tools: int = Field(ge=0)
    food_units: int = Field(ge=0)
    water_units: int = Field(ge=0)
    seed_units: int = Field(ge=0)
    fuel_units: int = Field(ge=0)
    wood_units: int = Field(ge=0)
    stone_units: int = Field(ge=0)
    iron_ore_units: int = Field(ge=0)
    gold_per_founder: int = Field(ge=0)


class CapacitiesConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    granary_food_units: int = Field(ge=1)
    communal_store_food_units: int = Field(ge=1)
    potable_reservoir_water_units: int = Field(ge=1)
    seed_store_units: int = Field(ge=1)
    outdoor_tile_soft_capacity: int = Field(ge=1)


class WorldConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    terrain: TerrainConfig
    starting_settlement: StartingSettlementConfig
    capacities: CapacitiesConfig
    aptitude_mix: dict[str, int]


class OwnerConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    owner_github_user_id: int = Field(ge=0)
    owner_github_username: str
    repository: str
    state_branch: str = Field(min_length=1)
    source_branch: str = Field(min_length=1)
    github_actions_schedule_approved: bool = False
    max_commands_per_run: int = Field(ge=1, le=100)
    max_creator_messages_per_run: int = Field(ge=1, le=20)
    storage_warn_mib: int = Field(ge=10)
    git_pack_warn_mib: int = Field(ge=10)
    storage_hard_stop_mib: int = Field(ge=20)


class ResourceDef(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    unit: Literal["milliunit", "item", "cent"]
    discrete: bool
    perishable_bp: int = Field(ge=0, le=10000)
    granary_perishable_bp: int = Field(ge=0, le=10000)
    reference_price_cents: int = Field(ge=1)
    min_price_cents: int = Field(ge=1)
    max_price_cents: int = Field(ge=1)
    tech_tier: str


class BuildingDef(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    width: int = Field(ge=1)
    height: int = Field(ge=1)
    materials: dict[str, int]
    work_units: int = Field(ge=1)
    capacity: int = Field(ge=1)
    adult_capacity: int = Field(ge=0)
    child_capacity: int = Field(ge=0)
    daily_decay_bp: int = Field(ge=0, le=1000)
    required_tech: str | None = None
    sprite: str = Field(min_length=1)


class RecipeDef(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    facility: str = Field(min_length=1)
    required_tech: str | None = None
    inputs: dict[str, int]
    outputs: dict[str, int]
    work_units: int = Field(ge=1)
    skill: str = Field(min_length=1)
    energy_cost: int = Field(ge=0)
    pollution: int


class TechDef(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    tier: str = Field(min_length=1)
    points_required: int = Field(ge=1)
    prerequisites: list[str]
    facility: str = Field(min_length=1)
    research_inputs: dict[str, int]
    effect: str = Field(min_length=1)


class JobDef(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    primary_skill: str = Field(min_length=1)
    default_wage_cents: int = Field(ge=0)


class ContentRegistry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    resources: dict[str, ResourceDef]
    buildings: dict[str, BuildingDef]
    recipes: dict[str, RecipeDef]
    technologies: dict[str, TechDef]
    jobs: dict[str, JobDef]
    laws: dict[str, Any]
    cultures: dict[str, Any]
    names: dict[str, list[str]]
    content_hash: str


class GenesisBundle(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    simulation: SimulationConfig
    ai: AIConfig
    world: WorldConfig
    balance: dict[str, Any]
    owner: OwnerConfig
    content: ContentRegistry
    config_hash: str


def _canonical_hash(obj: Any) -> str:
    encoded = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _index_unique(items: list[dict[str, Any]], label: str) -> dict[str, dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    for item in items:
        item_id = item.get("id")
        if not item_id or not isinstance(item_id, str):
            raise ConfigValidationError(f"Missing string id in {label}")
        if item_id in seen:
            raise ConfigValidationError(f"Duplicate id '{item_id}' in {label}")
        seen[item_id] = item
    return seen


def validate_content_graph(
    resources: dict[str, ResourceDef],
    buildings: dict[str, BuildingDef],
    recipes: dict[str, RecipeDef],
    technologies: dict[str, TechDef],
    starting_resources: set[str],
) -> None:
    """Validate foreign references, tech DAG acyclicity, and reachability from genesis resources."""
    # Check recipe references
    for r in recipes.values():
        if r.facility not in buildings:
            raise ConfigValidationError(f"Recipe '{r.id}' references unknown facility '{r.facility}'")
        if r.required_tech is not None and r.required_tech not in technologies:
            raise ConfigValidationError(f"Recipe '{r.id}' references unknown tech '{r.required_tech}'")
        for res_id, qty in r.inputs.items():
            if res_id not in resources or qty <= 0:
                raise ConfigValidationError(f"Recipe '{r.id}' invalid input '{res_id}': {qty}")
        for res_id, qty in r.outputs.items():
            if res_id not in resources or qty <= 0:
                raise ConfigValidationError(f"Recipe '{r.id}' invalid output '{res_id}': {qty}")

    # Check building references
    for b in buildings.values():
        if b.required_tech is not None and b.required_tech not in technologies:
            raise ConfigValidationError(f"Building '{b.id}' references unknown tech '{b.required_tech}'")
        for res_id, qty in b.materials.items():
            if res_id not in resources or qty <= 0:
                raise ConfigValidationError(f"Building '{b.id}' invalid material '{res_id}': {qty}")

    # Check tech prerequisites and DAG acyclicity (Kahn's algorithm)
    in_degree: dict[str, int] = {tid: 0 for tid in technologies}
    dependents: dict[str, list[str]] = {tid: [] for tid in technologies}
    for tid, tech in technologies.items():
        if tech.facility not in buildings:
            raise ConfigValidationError(f"Tech '{tid}' references unknown facility '{tech.facility}'")
        for res_id, qty in tech.research_inputs.items():
            if res_id not in resources or qty <= 0:
                raise ConfigValidationError(f"Tech '{tid}' invalid research input '{res_id}': {qty}")
        for prereq in tech.prerequisites:
            if prereq not in technologies:
                raise ConfigValidationError(f"Tech '{tid}' references unknown prerequisite '{prereq}'")
            in_degree[tid] += 1
            dependents[prereq].append(tid)

    queue = [tid for tid, deg in in_degree.items() if deg == 0]
    visited = 0
    while queue:
        cur = queue.pop(0)
        visited += 1
        for nxt in dependents[cur]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                queue.append(nxt)
    if visited != len(technologies):
        raise ConfigValidationError("Cyclic prerequisite detected in technologies.json")

    # Forward reachability from genesis resources + natural extractables
    available_resources = set(starting_resources) | {
        "food", "water", "seed", "wood", "stone", "iron_ore", "gold_ore", "gold", "basic_tool", "fuel"
    }
    unlocked_techs: set[str] = set()
    available_buildings = {b.id for b in buildings.values() if b.required_tech is None}
    changed = True
    while changed:
        changed = False
        # Unlock recipes whose facility, tech, and inputs are reachable
        for r in recipes.values():
            if (
                r.facility in available_buildings
                and (r.required_tech is None or r.required_tech in unlocked_techs)
                and all(res in available_resources for res in r.inputs)
            ):
                for out_res in r.outputs:
                    if out_res not in available_resources:
                        available_resources.add(out_res)
                        changed = True
        # Unlock buildings whose tech and materials are reachable
        for b in buildings.values():
            if (
                b.id not in available_buildings
                and (b.required_tech is None or b.required_tech in unlocked_techs)
                and all(res in available_resources for res in b.materials)
            ):
                available_buildings.add(b.id)
                changed = True
        # Unlock techs whose prereqs, facility, and inputs are reachable
        for t in technologies.values():
            if (
                t.id not in unlocked_techs
                and t.facility in available_buildings
                and all(p in unlocked_techs for p in t.prerequisites)
                and all(res in available_resources for res in t.research_inputs)
            ):
                unlocked_techs.add(t.id)
                changed = True

    missing_techs = set(technologies.keys()) - unlocked_techs
    if missing_techs:
        raise ConfigValidationError(f"Unreachable technologies from genesis resources: {sorted(missing_techs)}")
    unreachable_recipes = [
        r.id
        for r in recipes.values()
        if r.facility not in available_buildings
        or (r.required_tech is not None and r.required_tech not in unlocked_techs)
        or not all(res in available_resources for res in r.inputs)
    ]
    if unreachable_recipes:
        raise ConfigValidationError(f"Unreachable recipes from genesis resources: {sorted(unreachable_recipes)}")


def default_repo_root() -> Path:
    # engine/src/genesis/config.py -> repo root is 3 levels up
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "config").is_dir() and (parent / "content").is_dir():
            return parent
    return Path.cwd()


def load_bundle(root: Path | None = None) -> GenesisBundle:
    repo = root if root is not None else default_repo_root()
    cfg_dir = repo / "config"
    cnt_dir = repo / "content"
    try:
        sim_raw = tomllib.loads((cfg_dir / "simulation.toml").read_text(encoding="utf-8"))
        ai_raw = tomllib.loads((cfg_dir / "ai.toml").read_text(encoding="utf-8"))
        world_raw = tomllib.loads((cfg_dir / "world.toml").read_text(encoding="utf-8"))
        balance_raw = tomllib.loads((cfg_dir / "balance.toml").read_text(encoding="utf-8"))
        owner_raw = tomllib.loads((cfg_dir / "owner.toml").read_text(encoding="utf-8"))

        sim = SimulationConfig.model_validate(sim_raw)
        ai = AIConfig.model_validate(ai_raw)
        world = WorldConfig.model_validate(world_raw)
        owner = OwnerConfig.model_validate(owner_raw)

        if sum(world.aptitude_mix.values()) != sim.founders:
            raise ConfigValidationError(
                f"aptitude_mix sum ({sum(world.aptitude_mix.values())}) != founders ({sim.founders})"
            )

        res_list = json.loads((cnt_dir / "resources.json").read_text(encoding="utf-8"))["resources"]
        bld_list = json.loads((cnt_dir / "buildings.json").read_text(encoding="utf-8"))["buildings"]
        rec_list = json.loads((cnt_dir / "recipes.json").read_text(encoding="utf-8"))["recipes"]
        tech_list = json.loads((cnt_dir / "technologies.json").read_text(encoding="utf-8"))["technologies"]
        job_list = json.loads((cnt_dir / "jobs.json").read_text(encoding="utf-8"))["jobs"]
        laws_raw = json.loads((cnt_dir / "laws.json").read_text(encoding="utf-8"))
        cultures_raw = json.loads((cnt_dir / "cultures.json").read_text(encoding="utf-8"))
        names_raw = json.loads((cnt_dir / "names.json").read_text(encoding="utf-8"))

        resources = {k: ResourceDef.model_validate(v) for k, v in _index_unique(res_list, "resources").items()}
        buildings = {k: BuildingDef.model_validate(v) for k, v in _index_unique(bld_list, "buildings").items()}
        recipes = {k: RecipeDef.model_validate(v) for k, v in _index_unique(rec_list, "recipes").items()}
        technologies = {k: TechDef.model_validate(v) for k, v in _index_unique(tech_list, "technologies").items()}
        jobs = {k: JobDef.model_validate(v) for k, v in _index_unique(job_list, "jobs").items()}
    except Exception as exc:
        if isinstance(exc, ConfigValidationError):
            raise
        raise ConfigValidationError(f"Failed loading configuration/content: {exc}") from exc

    starting_res = {"food", "water", "seed", "wood", "stone", "iron_ore", "gold_ore", "gold", "basic_tool", "fuel"}
    validate_content_graph(resources, buildings, recipes, technologies, starting_res)

    content_hash = _canonical_hash(
        {
            "resources": {k: v.model_dump() for k, v in sorted(resources.items())},
            "buildings": {k: v.model_dump() for k, v in sorted(buildings.items())},
            "recipes": {k: v.model_dump() for k, v in sorted(recipes.items())},
            "technologies": {k: v.model_dump() for k, v in sorted(technologies.items())},
            "jobs": {k: v.model_dump() for k, v in sorted(jobs.items())},
            "laws": laws_raw,
            "cultures": cultures_raw,
            "names": names_raw,
        }
    )
    content = ContentRegistry(
        resources=resources,
        buildings=buildings,
        recipes=recipes,
        technologies=technologies,
        jobs=jobs,
        laws=laws_raw,
        cultures=cultures_raw,
        names=names_raw,
        content_hash=content_hash,
    )
    config_hash = _canonical_hash(
        {
            "simulation": sim.model_dump(),
            "world": world.model_dump(),
            "balance": balance_raw,
            "content_hash": content_hash,
        }
    )
    return GenesisBundle(
        simulation=sim,
        ai=ai,
        world=world,
        balance=balance_raw,
        owner=owner,
        content=content,
        config_hash=config_hash,
    )
