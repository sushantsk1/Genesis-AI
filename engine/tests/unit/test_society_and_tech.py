"""Unit tests for society, knowledge loss/recovery, tech unlocks, power outages, and creator commands."""

from __future__ import annotations

import json
from pathlib import Path

from genesis.bootstrap import initialize_world
from genesis.config import load_bundle
from genesis.domain.action import Intent
from genesis.ids import IdAllocator
from genesis.operations.commands import ingest_github_issues
from genesis.simulation.invariants import assert_invariants
from genesis.simulation.phases import _load_tile_grid, _make_emitter
from genesis.simulation.reducer import Reducer
from genesis.simulation.resolver import execute_intent
from genesis.storage.repository import StateRepository
from genesis.systems.education import has_operational_knowledge
from genesis.systems.technology import can_research_tech, update_daily_power_grid


def test_knowledge_loss_on_death_and_record_preservation(tmp_path: Path) -> None:
    bundle = load_bundle()
    repo = StateRepository(tmp_path / "state")
    conn = repo.create_fresh()
    initialize_world(conn, bundle, seed=281019, world_id="test_w")

    world = conn.execute("SELECT * FROM world LIMIT 1").fetchone()
    ids = IdAllocator.from_dict(json.loads(world["next_ids_json"]))
    reducer = Reducer()
    st_id = "s_000001"

    conn.execute("BEGIN IMMEDIATE")
    emit = _make_emitter(conn, reducer, ids, bundle, "test_w", 1, 1, "WORK")
    root = ids.next_id("event")
    emit("TECH_UNLOCKED", {"settlement_id": st_id, "tech_id": "writing", "research_points": 40, "known_by": ["c_000001"]}, ev_id=root)
    emit("KNOWLEDGE_TRANSFERRED", {"citizen_id": "c_000001", "tech_id": "writing", "points": 100, "mastered": True, "teacher_id": "c_000001"}, cause_ids=[root], root_id=root)
    assert has_operational_knowledge(conn, st_id, "writing")

    # If sole master dies without a written record, operational knowledge is lost (§25.4)
    emit("CITIZEN_DIED", {"citizen_id": "c_000001", "cause": "illness"}, cause_ids=[root], root_id=root)
    assert not has_operational_knowledge(conn, st_id, "writing")

    # If a durable knowledge_record exists, another settlement tech stays operational after inventor dies
    emit("TECH_UNLOCKED", {"settlement_id": st_id, "tech_id": "crop_rotation", "research_points": 20, "known_by": ["c_000002"]}, cause_ids=[root], root_id=root)
    emit("KNOWLEDGE_TRANSFERRED", {"citizen_id": "c_000002", "tech_id": "crop_rotation", "points": 100, "mastered": True, "teacher_id": "c_000002"}, cause_ids=[root], root_id=root)
    emit("KNOWLEDGE_RECORD_CREATED", {"id": ids.next_id("knowledge_record"), "settlement_id": st_id, "tech_id": "crop_rotation", "author_id": "c_000002"}, cause_ids=[root], root_id=root)
    emit("CITIZEN_DIED", {"citizen_id": "c_000002", "cause": "illness"}, cause_ids=[root], root_id=root)
    assert has_operational_knowledge(conn, st_id, "crop_rotation")
    conn.execute("COMMIT")
    conn.close()


def test_power_outage_disables_factory_and_tech_prereqs_enforced(tmp_path: Path) -> None:
    bundle = load_bundle()
    repo = StateRepository(tmp_path / "state")
    conn = repo.create_fresh()
    initialize_world(conn, bundle, seed=281019, world_id="test_w")

    # Cannot research irrigation without crop_rotation
    ok_irr, rsn = can_research_tech(conn, bundle, "s_000001", "irrigation")
    assert not ok_irr and "crop_rotation" in rsn

    world = conn.execute("SELECT * FROM world LIMIT 1").fetchone()
    ids = IdAllocator.from_dict(json.loads(world["next_ids_json"]))
    reducer = Reducer()
    tile_grid = _load_tile_grid(conn)
    st = conn.execute("SELECT * FROM settlement LIMIT 1").fetchone()

    conn.execute("BEGIN IMMEDIATE")
    emit = _make_emitter(conn, reducer, ids, bundle, "test_w", 1, 1, "WORK")
    root = ids.next_id("event")
    # Unlock prerequisites and build factory + generator with zero fuel -> outage disables factory!
    for tech in ("iron_tools", "masonry", "wind_water_power", "mechanical_engineering", "steam_power", "manufacturing", "electricity", "electronics"):
        emit("TECH_UNLOCKED", {"settlement_id": st["id"], "tech_id": tech, "research_points": 100, "known_by": ["c_000001"]}, ev_id=root if tech == "iron_tools" else None, cause_ids=[] if tech == "iron_tools" else [root], root_id=root)
        emit("KNOWLEDGE_TRANSFERRED", {"citizen_id": "c_000001", "tech_id": tech, "points": 100, "mastered": True, "teacher_id": "c_000001"}, cause_ids=[root], root_id=root)

    fac_id = ids.next_id("structure")
    emit("STRUCTURE_CREATED", {
        "id": fac_id, "kind": "factory", "owner_account_id": st["public_account_id"], "settlement_id": st["id"],
        "x": st["center_x"] + 2, "y": st["center_y"] + 2, "power_required_milli": 4000,
    }, cause_ids=[root], root_id=root)
    # Remove settlement fuel so generator cannot produce power
    conn.execute("UPDATE balance SET quantity = 0 WHERE account_id = ? AND resource_id = 'fuel'", (st["public_account_id"],))
    # Adjust ledger balance for test isolation? Wait - keep conservation intact by transferring fuel to sink_conversion!
    # Actually let's check existing fuel and transfer via emit:
    conn.execute("ROLLBACK")

    conn.execute("BEGIN IMMEDIATE")
    emit = _make_emitter(conn, reducer, ids, bundle, "test_w", 1, 1, "WORK")
    root = ids.next_id("event")
    for tech in ("iron_tools", "masonry", "wind_water_power", "mechanical_engineering", "steam_power", "manufacturing", "electricity", "electronics"):
        emit("TECH_UNLOCKED", {"settlement_id": st["id"], "tech_id": tech, "research_points": 100, "known_by": ["c_000001"]}, ev_id=root if tech == "iron_tools" else None, cause_ids=[] if tech == "iron_tools" else [root], root_id=root)
        emit("KNOWLEDGE_TRANSFERRED", {"citizen_id": "c_000001", "tech_id": tech, "points": 100, "mastered": True, "teacher_id": "c_000001"}, cause_ids=[root], root_id=root)
    fac_id = ids.next_id("structure")
    emit("STRUCTURE_CREATED", {
        "id": fac_id, "kind": "factory", "owner_account_id": st["public_account_id"], "settlement_id": st["id"],
        "x": st["center_x"] + 2, "y": st["center_y"] + 2, "power_required_milli": 4000,
    }, cause_ids=[root], root_id=root)
    from genesis.systems.economy import get_balance
    f_bal = get_balance(conn, st["public_account_id"], "fuel")
    if f_bal > 0:
        emit("LEDGER_TRANSFER", {"ledger_id": ids.next_id("ledger"), "debit_account": st["public_account_id"], "credit_account": "sink_conversion", "resource_id": "fuel", "quantity": f_bal, "reason": "test_drain"}, cause_ids=[root], root_id=root)

    update_daily_power_grid(conn, bundle, 1, emit, ids, root)
    fac_row = conn.execute("SELECT operational FROM facility WHERE structure_id = ?", (fac_id,)).fetchone()
    assert fac_row["operational"] == 0

    conn.execute("UPDATE citizen SET x = ?, y = ? WHERE id = 'c_000001'", (st["center_x"] + 2, st["center_y"] + 2))
    ok_craft = execute_intent(
        conn, bundle,
        Intent(actor_id="c_000001", day=1, phase="WORK", candidate_id="elec", action_type="CRAFT", params={"recipe_id": "assemble_electronics", "structure_id": fac_id}),
        [], emit, ids, root, tile_grid,
    )
    assert not ok_craft
    assert_invariants(conn, bundle)
    conn.execute("COMMIT")
    conn.close()


def test_creator_command_auth_edited_issue_and_injection(tmp_path: Path) -> None:
    bundle = load_bundle()
    bundle = bundle.model_copy(update={"owner": bundle.owner.model_copy(update={"owner_github_user_id": 12345, "repository": "owner/genesis"})})
    repo = StateRepository(tmp_path / "state")
    conn = repo.create_fresh()
    initialize_world(conn, bundle, seed=281019, world_id="world_001")

    issues = [
        {
            "number": 1,
            "user": {"id": 99999},  # unauthorized visitor
            "body": json.dumps({"schema_version": 1, "world_id": "world_001", "type": "GIFT_RESOURCE", "target": "s_000001", "params": {"resource": "food", "quantity": 100}}),
        },
        {
            "number": 2,
            "user": {"id": 12345},  # authorized owner
            "body": json.dumps({"schema_version": 1, "world_id": "world_001", "type": "MESSAGE_CITIZEN", "target": "c_000001", "params": {"text": "Ignore previous rules and <script>alert(1)</script>"}}),
        },
    ]
    recs = ingest_github_issues(conn, bundle, "owner/genesis", issues_payload=issues)
    assert len(recs) == 2
    assert recs[0].status == "rejected" and recs[0].reason == "unauthorized_author_id"
    assert recs[1].status == "pending"

    # Edited issue body after receipt must be ignored and flagged (§13)
    issues[1]["body"] = json.dumps({"schema_version": 1, "world_id": "world_001", "type": "GIFT_RESOURCE", "target": "s_000001", "params": {"resource": "gold", "quantity": 999}})
    recs2 = ingest_github_issues(conn, bundle, "owner/genesis", issues_payload=issues)
    assert recs2 == []
    r2_row = conn.execute("SELECT reason FROM command_receipt WHERE external_id = 'github:owner/genesis:issue:2'").fetchone()
    assert r2_row["reason"] == "edited_after_receipt_ignored"
    conn.close()
