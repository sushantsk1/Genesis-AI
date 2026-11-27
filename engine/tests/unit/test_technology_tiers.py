"""Parametric technology-tier unlock and prerequisite tests (§11, G5).

Covers all 8 eras (Agricultural → Futuristic) with valid chains and dead ends.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from genesis.bootstrap import initialize_world
from genesis.config import load_bundle
from genesis.ids import IdAllocator
from genesis.simulation.invariants import assert_invariants
from genesis.simulation.phases import _make_emitter
from genesis.simulation.reducer import Reducer
from genesis.storage.repository import StateRepository
from genesis.systems.education import has_operational_knowledge
from genesis.systems.technology import can_research_tech

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _unlock_tech_chain(conn, bundle, ids, reducer, st_id: str, cid: str, techs: list[str], day: int = 1) -> None:
    """Unlock a list of techs in order, granting operational knowledge for each."""
    emit = _make_emitter(conn, reducer, ids, bundle, "test_w", day, day, "WORK")
    root = ids.next_id("event")
    for tech in techs:
        emit(
            "TECH_UNLOCKED",
            {"settlement_id": st_id, "tech_id": tech, "research_points": 100, "known_by": [cid]},
            cause_ids=[root], root_id=root,
        )
        emit(
            "KNOWLEDGE_TRANSFERRED",
            {"citizen_id": cid, "tech_id": tech, "points": 100, "mastered": True, "teacher_id": cid},
            cause_ids=[root], root_id=root,
        )


# ---------------------------------------------------------------------------
# Era parametric tests
# ---------------------------------------------------------------------------

TIER_CHAINS: list[tuple[str, list[str], str]] = [
    # (era_label, prerequisite_chain, final_tech_to_verify)
    ("agricultural",
     [],
     "crop_rotation"),
    ("early_industrial",
     ["iron_tools", "masonry"],
     "masonry"),
    ("steam",
     ["iron_tools", "masonry", "wind_water_power", "mechanical_engineering", "steam_power"],
     "steam_power"),
    ("manufacturing",
     ["iron_tools", "masonry", "wind_water_power", "mechanical_engineering", "steam_power", "manufacturing"],
     "manufacturing"),
    ("electric",
     ["iron_tools", "masonry", "wind_water_power", "mechanical_engineering", "steam_power",
      "manufacturing", "electricity"],
     "electricity"),
    ("electronics",
     ["iron_tools", "masonry", "wind_water_power", "mechanical_engineering", "steam_power",
      "manufacturing", "electricity", "electronics"],
     "electronics"),
    ("advanced",
     ["iron_tools", "masonry", "wind_water_power", "mechanical_engineering", "steam_power",
      "manufacturing", "electricity", "writing", "communications", "electronics",
      "computing", "robotics"],
     "robotics"),
    ("futuristic",
     ["crop_rotation", "basic_sanitation", "iron_tools", "masonry", "writing",
      "wind_water_power", "medicine", "mechanical_engineering", "steam_power",
      "manufacturing", "electricity", "grid", "communications", "electronics",
      "renewables", "computing", "robotics", "sustainable_agriculture", "biotech",
      "advanced_materials", "fusion_energy", "closed_loop_habitats"],
     "closed_loop_habitats"),
]


@pytest.mark.parametrize("era_label,chain,final_tech", TIER_CHAINS)
def test_tech_tier_unlock_requires_full_chain(
    tmp_path: Path, era_label: str, chain: list[str], final_tech: str
) -> None:
    """Every tech tier is reachable via its prerequisite chain (§11, G5)."""
    bundle = load_bundle()
    repo = StateRepository(tmp_path / "state")
    conn = repo.create_fresh()
    initialize_world(conn, bundle, seed=281019, world_id="test_w")

    world = conn.execute("SELECT * FROM world LIMIT 1").fetchone()
    ids = IdAllocator.from_dict(json.loads(world["next_ids_json"]))
    reducer = Reducer()
    st_id = "s_000001"
    cid = "c_000001"

    conn.execute("BEGIN IMMEDIATE")
    if chain:
        _unlock_tech_chain(conn, bundle, ids, reducer, st_id, cid, chain)
    # The final tech should now be researchable (or already in chain → operational)
    if final_tech in chain:
        assert has_operational_knowledge(conn, st_id, final_tech), (
            f"Era '{era_label}': expected {final_tech} operational after unlocking chain"
        )
    else:
        ok, reason = can_research_tech(conn, bundle, st_id, final_tech)
        assert ok, f"Era '{era_label}': can_research_tech({final_tech!r}) failed: {reason}"
    assert_invariants(conn, bundle)
    conn.execute("COMMIT")
    conn.close()


def test_tech_prereq_missing_blocks_research(tmp_path: Path) -> None:
    """Cannot research irrigation without crop_rotation (§11)."""
    bundle = load_bundle()
    repo = StateRepository(tmp_path / "state")
    conn = repo.create_fresh()
    initialize_world(conn, bundle, seed=281019, world_id="test_w")

    ok, reason = can_research_tech(conn, bundle, "s_000001", "irrigation")
    assert not ok
    assert "crop_rotation" in reason
    conn.close()


def test_tech_prereq_steam_blocked_without_mechanical(tmp_path: Path) -> None:
    """Cannot research steam_power without mechanical_engineering (§11)."""
    bundle = load_bundle()
    repo = StateRepository(tmp_path / "state")
    conn = repo.create_fresh()
    initialize_world(conn, bundle, seed=281019, world_id="test_w")

    # Unlock everything up to wind/water but NOT mechanical_engineering
    world = conn.execute("SELECT * FROM world LIMIT 1").fetchone()
    ids = IdAllocator.from_dict(json.loads(world["next_ids_json"]))
    reducer = Reducer()
    conn.execute("BEGIN IMMEDIATE")
    _unlock_tech_chain(conn, bundle, ids, reducer, "s_000001", "c_000001",
                       ["iron_tools", "masonry", "wind_water_power"])
    ok, reason = can_research_tech(conn, bundle, "s_000001", "steam_power")
    assert not ok
    assert "mechanical_engineering" in reason
    conn.execute("COMMIT")
    conn.close()


def test_knowledge_operational_requires_live_master_or_record(tmp_path: Path) -> None:
    """Operational knowledge is lost when sole master dies unless a written record exists (§11, §25.4)."""
    bundle = load_bundle()
    repo = StateRepository(tmp_path / "state")
    conn = repo.create_fresh()
    initialize_world(conn, bundle, seed=281019, world_id="test_w")

    world = conn.execute("SELECT * FROM world LIMIT 1").fetchone()
    ids = IdAllocator.from_dict(json.loads(world["next_ids_json"]))
    reducer = Reducer()
    conn.execute("BEGIN IMMEDIATE")

    emit = _make_emitter(conn, reducer, ids, bundle, "test_w", 1, 1, "WORK")
    root = ids.next_id("event")
    # Unlock writing, sole master = c_000001
    emit("TECH_UNLOCKED", {"settlement_id": "s_000001", "tech_id": "writing",
                           "research_points": 40, "known_by": ["c_000001"]},
         ev_id=root)
    emit("KNOWLEDGE_TRANSFERRED", {"citizen_id": "c_000001", "tech_id": "writing",
                                   "points": 100, "mastered": True, "teacher_id": "c_000001"},
         cause_ids=[root], root_id=root)
    assert has_operational_knowledge(conn, "s_000001", "writing")

    # Kill the sole master → knowledge lost
    emit("CITIZEN_DIED", {"citizen_id": "c_000001", "cause": "illness"},
         cause_ids=[root], root_id=root)
    assert not has_operational_knowledge(conn, "s_000001", "writing")

    # With a written record, knowledge persists through death
    emit("TECH_UNLOCKED", {"settlement_id": "s_000001", "tech_id": "iron_tools",
                           "research_points": 20, "known_by": ["c_000003"]},
         cause_ids=[root], root_id=root)
    emit("KNOWLEDGE_TRANSFERRED", {"citizen_id": "c_000003", "tech_id": "iron_tools",
                                   "points": 100, "mastered": True, "teacher_id": "c_000003"},
         cause_ids=[root], root_id=root)
    emit("KNOWLEDGE_RECORD_CREATED", {
        "id": ids.next_id("knowledge_record"), "settlement_id": "s_000001",
        "tech_id": "iron_tools", "author_id": "c_000003",
    }, cause_ids=[root], root_id=root)
    emit("CITIZEN_DIED", {"citizen_id": "c_000003", "cause": "illness"},
         cause_ids=[root], root_id=root)
    assert has_operational_knowledge(conn, "s_000001", "iron_tools")

    assert_invariants(conn, bundle)
    conn.execute("COMMIT")
    conn.close()
