"""Tests for all mandatory action families from §6.1 and §24.3.

Verifies that action handlers produce valid typed events and that
conservation and world invariants hold after every action.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from genesis.bootstrap import initialize_world
from genesis.config import load_bundle
from genesis.domain.action import Intent
from genesis.ids import IdAllocator
from genesis.simulation.invariants import assert_invariants
from genesis.simulation.phases import _load_tile_grid, _make_emitter
from genesis.simulation.reducer import Reducer
from genesis.simulation.resolver import execute_intent
from genesis.storage.repository import StateRepository
from genesis.systems.economy import get_balance


def _setup(tmp_path: Path):
    """Return (conn, bundle, ids, reducer, tile_grid, emit_fn, root_id)."""
    bundle = load_bundle()
    repo = StateRepository(tmp_path / "state")
    conn = repo.create_fresh()
    initialize_world(conn, bundle, seed=281019, world_id="test_w")
    world = conn.execute("SELECT * FROM world LIMIT 1").fetchone()
    ids = IdAllocator.from_dict(json.loads(world["next_ids_json"]))
    reducer = Reducer()
    tile_grid = _load_tile_grid(conn)
    conn.execute("BEGIN IMMEDIATE")
    emit = _make_emitter(conn, reducer, ids, bundle, "test_w", 1, 1, "WORK")
    root = ids.next_id("event")
    emit("WORLD_STATUS_CHANGED", {"status": "running"}, ev_id=root)
    return conn, bundle, ids, reducer, tile_grid, emit, root


def test_haul_deliver_transfers_resource(tmp_path: Path) -> None:
    """HAUL/DELIVER moves resources between authorized accounts (§6.1)."""
    conn, bundle, ids, _, tile_grid, emit, root = _setup(tmp_path)
    st = conn.execute("SELECT * FROM settlement LIMIT 1").fetchone()
    c1 = conn.execute("SELECT * FROM citizen WHERE id = 'c_000001'").fetchone()

    emit("LEDGER_TRANSFER", {
        "ledger_id": ids.next_id("ledger"),
        "debit_account": "src_genesis",
        "credit_account": c1["account_id"],
        "resource_id": "food",
        "quantity": 3000,
        "reason": "test_grant",
    }, cause_ids=[root], root_id=root)
    before = get_balance(conn, st["public_account_id"], "food")

    ok = execute_intent(
        conn, bundle,
        Intent(
            actor_id="c_000001", day=1, phase="WORK", candidate_id="haul",
            action_type="HAUL",
            params={"resource": "food", "quantity": 3000, "to_account_id": st["public_account_id"]},
        ),
        [], emit, ids, root, tile_grid,
    )
    assert ok
    assert get_balance(conn, st["public_account_id"], "food") == before + 3000
    assert_invariants(conn, bundle)
    conn.execute("COMMIT")
    conn.close()


def test_maintain_tool_produces_basic_tool(tmp_path: Path) -> None:
    """MAINTAIN_TOOL consumes raw materials and produces a basic_tool (§6.1)."""
    conn, bundle, ids, _, tile_grid, emit, root = _setup(tmp_path)
    c1 = conn.execute("SELECT * FROM citizen WHERE id = 'c_000001'").fetchone()

    for res, qty in [("wood", 2000), ("stone", 2000)]:
        emit("LEDGER_TRANSFER", {
            "ledger_id": ids.next_id("ledger"),
            "debit_account": "src_genesis",
            "credit_account": c1["account_id"],
            "resource_id": res,
            "quantity": qty,
            "reason": "test_grant",
        }, cause_ids=[root], root_id=root)

    tool_before = get_balance(conn, c1["account_id"], "basic_tool")
    ok = execute_intent(
        conn, bundle,
        Intent(actor_id="c_000001", day=1, phase="WORK", candidate_id="maintain", action_type="MAINTAIN_TOOL", params={}),
        [], emit, ids, root, tile_grid,
    )
    assert ok
    assert get_balance(conn, c1["account_id"], "basic_tool") == tool_before + 1
    assert_invariants(conn, bundle)
    conn.execute("COMMIT")
    conn.close()


def test_care_dependent_and_adopt_guardianship(tmp_path: Path) -> None:
    """CARE_DEPENDENT feeds a dependent child and ADOPT_GUARDIANSHIP places an orphan (§6.1)."""
    conn, bundle, ids, _, tile_grid, emit, root = _setup(tmp_path)
    c1 = conn.execute("SELECT * FROM citizen WHERE id = 'c_000001'").fetchone()

    child_id = ids.next_id("citizen")
    child_acct = ids.next_id("account")
    emit("ACCOUNT_CREATED", {"id": child_acct, "owner_type": "citizen", "owner_id": child_id, "kind": "normal"}, cause_ids=[root], root_id=root)
    emit("CITIZEN_CREATED", {
        "citizen": {
            "id": child_id,
            "name": "Little Orphan",
            "birth_day": -365 * 4,
            "appearance_seed": 42,
            "reproductive_category": "A",
            "x": c1["x"],
            "y": c1["y"],
            "settlement_id": c1["settlement_id"],
            "household_id": None,
            "account_id": child_acct,
            "job": "dependent",
            "hobby": "games",
            "emotion": {"fear": 0, "anger": 0, "joy": 500, "grief": 0, "stress": 50, "loneliness": 50, "boredom": 0, "recognition_deficit": 0, "curiosity_drive": 300},
            "personality": {ax: 500 for ax in ("openness", "conscientiousness", "extraversion", "agreeableness", "emotional_sensitivity", "ambition", "risk_tolerance", "empathy", "honesty", "aggression", "curiosity")},
            "values": {ax: 100 for ax in ("autonomy", "fairness", "loyalty", "security", "tradition", "wealth", "knowledge")},
        },
        "skills": {"farming": 1},
        "parent_ids": [],
    }, cause_ids=[root], root_id=root)

    ok_adopt = execute_intent(
        conn, bundle,
        Intent(actor_id="c_000001", day=1, phase="WORK", candidate_id="adopt", action_type="ADOPT_GUARDIANSHIP", params={"child_id": child_id}),
        [], emit, ids, root, tile_grid,
    )
    assert ok_adopt

    for res, qty in [("food", 2000), ("water", 2000)]:
        emit("LEDGER_TRANSFER", {
            "ledger_id": ids.next_id("ledger"),
            "debit_account": "src_genesis",
            "credit_account": c1["account_id"],
            "resource_id": res,
            "quantity": qty,
            "reason": "test_grant",
        }, cause_ids=[root], root_id=root)

    ok_care = execute_intent(
        conn, bundle,
        Intent(actor_id="c_000001", day=1, phase="WORK", candidate_id="care_dep", action_type="CARE_DEPENDENT", params={"child_id": child_id}),
        [], emit, ids, root, tile_grid,
    )
    assert ok_care
    assert_invariants(conn, bundle)
    conn.execute("COMMIT")
    conn.close()


def test_collect_and_treat_water(tmp_path: Path) -> None:
    """COLLECT_WATER draws from well; TREAT_WATER uses fuel at well (§6.1)."""
    conn, bundle, ids, _, tile_grid, emit, root = _setup(tmp_path)
    c1 = conn.execute("SELECT * FROM citizen WHERE id = 'c_000001'").fetchone()
    well = conn.execute("SELECT * FROM structure WHERE kind = 'well' AND status = 'active' LIMIT 1").fetchone()
    assert well is not None

    conn.execute("UPDATE citizen SET x = ?, y = ? WHERE id = 'c_000001'", (well["x"], well["y"]))
    water_before = get_balance(conn, c1["account_id"], "water")
    ok_collect = execute_intent(
        conn, bundle,
        Intent(actor_id="c_000001", day=1, phase="WORK", candidate_id="collect_w", action_type="COLLECT_WATER", params={"well_id": well["id"]}),
        [], emit, ids, root, tile_grid,
    )
    assert ok_collect
    assert get_balance(conn, c1["account_id"], "water") > water_before

    emit("LEDGER_TRANSFER", {
        "ledger_id": ids.next_id("ledger"),
        "debit_account": "src_genesis",
        "credit_account": c1["account_id"],
        "resource_id": "fuel",
        "quantity": 1000,
        "reason": "test_fuel",
    }, cause_ids=[root], root_id=root)
    well_water_before = get_balance(conn, well["inventory_account_id"], "water")
    ok_treat = execute_intent(
        conn, bundle,
        Intent(actor_id="c_000001", day=1, phase="WORK", candidate_id="treat_w", action_type="TREAT_WATER", params={"well_id": well["id"]}),
        [], emit, ids, root, tile_grid,
    )
    assert ok_treat
    assert get_balance(conn, well["inventory_account_id"], "water") == well_water_before + 4000
    assert_invariants(conn, bundle)
    conn.execute("COMMIT")
    conn.close()


def test_hunt_and_fish(tmp_path: Path) -> None:
    """HUNT succeeds with wildlife stock; FISH enforces water adjacency (§6.1)."""
    conn, bundle, ids, _, tile_grid, emit, root = _setup(tmp_path)
    c1 = conn.execute("SELECT * FROM citizen WHERE id = 'c_000001'").fetchone()
    food_before = get_balance(conn, c1["account_id"], "food")

    ok_hunt = execute_intent(
        conn, bundle,
        Intent(actor_id="c_000001", day=1, phase="WORK", candidate_id="hunt", action_type="HUNT", params={}),
        [], emit, ids, root, tile_grid,
    )
    assert ok_hunt
    assert get_balance(conn, c1["account_id"], "food") > food_before

    water_tile = conn.execute("SELECT x, y FROM tile WHERE biome IN ('river', 'lake', 'coast') LIMIT 1").fetchone()
    if water_tile is not None:
        passable_adj = conn.execute(
            "SELECT x, y FROM tile WHERE passable = 1 AND ABS(x - ?) + ABS(y - ?) = 1 LIMIT 1",
            (water_tile["x"], water_tile["y"]),
        ).fetchone()
        if passable_adj is not None:
            conn.execute("UPDATE citizen SET x = ?, y = ? WHERE id = 'c_000001'", (passable_adj["x"], passable_adj["y"]))
            ok_fish = execute_intent(
                conn, bundle,
                Intent(actor_id="c_000001", day=1, phase="WORK", candidate_id="fish", action_type="FISH", params={}),
                [], emit, ids, root, tile_grid,
            )
            assert ok_fish

    assert_invariants(conn, bundle)
    conn.execute("COMMIT")
    conn.close()


def test_justice_appeal_and_investigate(tmp_path: Path) -> None:
    """REPORT, INVESTIGATE, ADJUDICATE, and APPEAL work in sequence (§6.1, §9)."""
    conn, bundle, ids, _, tile_grid, emit, root = _setup(tmp_path)
    # Create an institution so justice cases can open
    ok_inst = execute_intent(
        conn, bundle,
        Intent(
            actor_id="c_000001", day=1, phase="SOCIAL", candidate_id="inst",
            action_type="PROPOSE_INSTITUTION",
            params={"name": "Oakhaven Court", "kind": "council", "constitution": "majority", "member_ids": ["c_000001", "c_000002", "c_000003"]},
        ),
        [], emit, ids, root, tile_grid,
    )
    assert ok_inst

    ok_rep = execute_intent(
        conn, bundle,
        Intent(actor_id="c_000002", day=1, phase="SOCIAL", candidate_id="rep", action_type="REPORT", params={"accused_id": "c_000004", "offense": "theft"}),
        [], emit, ids, root, tile_grid,
    )
    assert ok_rep
    case_row = conn.execute("SELECT id FROM justice_case ORDER BY id DESC LIMIT 1").fetchone()
    assert case_row is not None

    ok_inv = execute_intent(
        conn, bundle,
        Intent(actor_id="c_000003", day=1, phase="SOCIAL", candidate_id="inv", action_type="INVESTIGATE", params={"case_id": case_row["id"], "confidence_milli": 900}),
        [], emit, ids, root, tile_grid,
    )
    assert ok_inv

    ok_adj = execute_intent(
        conn, bundle,
        Intent(actor_id="c_000001", day=1, phase="SOCIAL", candidate_id="adj", action_type="ADJUDICATE", params={"case_id": case_row["id"]}),
        [], emit, ids, root, tile_grid,
    )
    assert ok_adj

    closed = conn.execute("SELECT status, verdict FROM justice_case WHERE id = ?", (case_row["id"],)).fetchone()
    if closed["status"] == "closed" and closed["verdict"] == "guilty":
        ok_app = execute_intent(
            conn, bundle,
            Intent(actor_id="c_000004", day=1, phase="SOCIAL", candidate_id="app", action_type="APPEAL", params={"case_id": case_row["id"]}),
            [], emit, ids, root, tile_grid,
        )
        assert ok_app

    assert_invariants(conn, bundle)
    conn.execute("COMMIT")
    conn.close()


def test_treaty_conflict_and_seek_peace(tmp_path: Path) -> None:
    """FOUND_SETTLEMENT, PROPOSE_TREATY, ACCEPT_TREATY, DECLARE_CONFLICT, SEEK_PEACE (§6.1, §12)."""
    conn, bundle, ids, _, tile_grid, emit, root = _setup(tmp_path)
    st1 = conn.execute("SELECT * FROM settlement LIMIT 1").fetchone()

    # Move 3 citizens 12 tiles away on passable tile to found a second settlement
    far_tile = conn.execute(
        "SELECT x, y FROM tile WHERE passable = 1 AND ABS(x - ?) + ABS(y - ?) >= 10 LIMIT 1",
        (st1["center_x"], st1["center_y"]),
    ).fetchone()
    assert far_tile is not None
    conn.execute("UPDATE citizen SET x = ?, y = ? WHERE id IN ('c_000018', 'c_000019', 'c_000020')", (far_tile["x"], far_tile["y"]))

    ok_found = execute_intent(
        conn, bundle,
        Intent(
            actor_id="c_000018", day=1, phase="WORK", candidate_id="found_s",
            action_type="FOUND_SETTLEMENT",
            params={"name": "Riverton", "founder_ids": ["c_000018", "c_000019", "c_000020"]},
        ),
        [], emit, ids, root, tile_grid,
    )
    assert ok_found
    s2 = conn.execute("SELECT * FROM settlement WHERE name LIKE 'Riverton%'").fetchone()
    assert s2 is not None

    ok_treaty = execute_intent(
        conn, bundle,
        Intent(
            actor_id="c_000001", day=1, phase="SOCIAL", candidate_id="treaty",
            action_type="PROPOSE_TREATY",
            params={"parties": [st1["id"], s2["id"]], "kind": "trade_pact", "duration_days": 60},
        ),
        [], emit, ids, root, tile_grid,
    )
    assert ok_treaty
    trow = conn.execute("SELECT id FROM treaty ORDER BY id DESC LIMIT 1").fetchone()
    assert execute_intent(
        conn, bundle,
        Intent(actor_id="c_000018", day=1, phase="SOCIAL", candidate_id="acc_t", action_type="ACCEPT_TREATY", params={"treaty_id": trow["id"]}),
        [], emit, ids, root, tile_grid,
    )

    ok_conflict = execute_intent(
        conn, bundle,
        Intent(
            actor_id="c_000001", day=1, phase="SOCIAL", candidate_id="conflict",
            action_type="DECLARE_CONFLICT",
            params={"parties": [st1["id"], s2["id"]], "grievance_event_id": root},
        ),
        [], emit, ids, root, tile_grid,
    )
    assert ok_conflict
    cfrow = conn.execute("SELECT id FROM conflict ORDER BY id DESC LIMIT 1").fetchone()
    assert execute_intent(
        conn, bundle,
        Intent(actor_id="c_000018", day=1, phase="SOCIAL", candidate_id="peace", action_type="SEEK_PEACE", params={"conflict_id": cfrow["id"]}),
        [], emit, ids, root, tile_grid,
    )

    assert_invariants(conn, bundle)
    conn.execute("COMMIT")
    conn.close()


def test_culture_festival_and_power_dispatch(tmp_path: Path) -> None:
    """FOUND_CULTURE, FESTIVAL, and POWER_DISPATCH operate cleanly (§6.1, §10, §11)."""
    conn, bundle, ids, _, tile_grid, emit, root = _setup(tmp_path)
    st = conn.execute("SELECT * FROM settlement LIMIT 1").fetchone()

    ok_cult = execute_intent(
        conn, bundle,
        Intent(
            actor_id="c_000001", day=1, phase="SOCIAL", candidate_id="fc",
            action_type="FOUND_CULTURE",
            params={"name": "Sunkeepers", "member_ids": ["c_000001", "c_000002", "c_000003"], "practices": ["harvest_feast"]},
        ),
        [], emit, ids, root, tile_grid,
    )
    assert ok_cult
    cult = conn.execute("SELECT id FROM culture ORDER BY id DESC LIMIT 1").fetchone()
    emit("LEDGER_TRANSFER", {
        "ledger_id": ids.next_id("ledger"),
        "debit_account": "src_genesis",
        "credit_account": "a_000001",
        "resource_id": "food",
        "quantity": 5000,
        "reason": "fest_food",
    }, cause_ids=[root], root_id=root)
    execute_intent(
        conn, bundle,
        Intent(actor_id="c_000001", day=1, phase="SOCIAL", candidate_id="fest", action_type="FESTIVAL", params={"culture_id": cult["id"], "practice_id": "harvest_feast"}),
        [], emit, ids, root, tile_grid,
    )

    # Power dispatch (unlock prerequisite chain up to electricity)
    for tech in ("iron_tools", "masonry", "wind_water_power", "mechanical_engineering", "steam_power", "manufacturing", "electricity"):
        emit("TECH_UNLOCKED", {"settlement_id": st["id"], "tech_id": tech, "research_points": 100, "known_by": ["c_000001"]}, cause_ids=[root], root_id=root)
        emit("KNOWLEDGE_TRANSFERRED", {"citizen_id": "c_000001", "tech_id": tech, "points": 100, "mastered": True, "teacher_id": "c_000001"}, cause_ids=[root], root_id=root)
    fac_id = ids.next_id("structure")
    emit("STRUCTURE_CREATED", {
        "id": fac_id, "kind": "factory", "owner_account_id": st["public_account_id"], "settlement_id": st["id"],
        "x": st["center_x"] + 2, "y": st["center_y"] + 2, "power_required_milli": 4000,
    }, cause_ids=[root], root_id=root)
    emit("POWER_UPDATED", {"settlement_id": st["id"], "generated_milli": 10000, "stored_milli": 10000, "consumed_milli": 0, "lost_milli": 0}, cause_ids=[root], root_id=root)

    ok_pow = execute_intent(
        conn, bundle,
        Intent(actor_id="c_000001", day=1, phase="WORK", candidate_id="pow", action_type="POWER_DISPATCH", params={"structure_id": fac_id, "power_milli": 4000}),
        [], emit, ids, root, tile_grid,
    )
    assert ok_pow
    assert_invariants(conn, bundle)
    conn.execute("COMMIT")
    conn.close()


def test_transfer_property_and_open_estate(tmp_path: Path) -> None:
    """TRANSFER_PROPERTY moves parcel ownership; OPEN_ESTATE distributes deceased assets (§6.1)."""
    conn, bundle, ids, _, tile_grid, emit, root = _setup(tmp_path)
    st = conn.execute("SELECT * FROM settlement LIMIT 1").fetchone()
    c1 = conn.execute("SELECT * FROM citizen WHERE id = 'c_000001'").fetchone()
    c2 = conn.execute("SELECT * FROM citizen WHERE id = 'c_000002'").fetchone()

    tx, ty = st["center_x"] + 5, st["center_y"] + 5
    ok_buy = execute_intent(
        conn, bundle,
        Intent(actor_id="c_000001", day=1, phase="WORK", candidate_id="buy", action_type="BUY_LAND", params={"x": tx, "y": ty, "price_cents": 200}),
        [], emit, ids, root, tile_grid,
    )
    assert ok_buy
    ok_tp = execute_intent(
        conn, bundle,
        Intent(
            actor_id="c_000001", day=1, phase="WORK", candidate_id="tp",
            action_type="TRANSFER_PROPERTY",
            params={"target_type": "tile", "x": tx, "y": ty, "to_account_id": c2["account_id"], "price_cents": 100},
        ),
        [], emit, ids, root, tile_grid,
    )
    assert ok_tp
    assert conn.execute("SELECT owner_id FROM tile WHERE x = ? AND y = ?", (tx, ty)).fetchone()["owner_id"] == c2["account_id"]

    # Die c_000003 and open estate
    emit("CITIZEN_DIED", {"citizen_id": "c_000003", "cause": "accident"}, cause_ids=[root], root_id=root)
    ok_est = execute_intent(
        conn, bundle,
        Intent(actor_id=c1["id"], day=1, phase="WORK", candidate_id="est", action_type="OPEN_ESTATE", params={"deceased_citizen_id": "c_000003"}),
        [], emit, ids, root, tile_grid,
    )
    assert ok_est
    assert_invariants(conn, bundle)
    conn.execute("COMMIT")
    conn.close()


@pytest.mark.parametrize("action_type", [
    "REST", "LEISURE", "MOVE", "CRAFT", "BARTER", "CARAVAN", "OFFER_TRADE",
    "RESEARCH", "START_BUILD", "HARVEST", "LEND", "TAKE_JOB", "REPLANT",
    "PROPOSE_ELECTION", "PETITION",
])
def test_conservation_holds_after_common_actions(tmp_path: Path, action_type: str) -> None:
    """Resource conservation and invariants hold after every common action (§4.3, §24.3)."""
    conn, bundle, ids, _, tile_grid, emit, root = _setup(tmp_path)
    st = conn.execute("SELECT * FROM settlement LIMIT 1").fetchone()
    c1 = conn.execute("SELECT * FROM citizen WHERE id = 'c_000001'").fetchone()
    for res, qty in [("wood", 5000), ("stone", 5000), ("food", 5000), ("seed", 5000), ("gold", 500), ("water", 5000)]:
        emit("LEDGER_TRANSFER", {
            "ledger_id": ids.next_id("ledger"),
            "debit_account": "src_genesis",
            "credit_account": c1["account_id"],
            "resource_id": res,
            "quantity": qty,
            "reason": "test_grant",
        }, cause_ids=[root], root_id=root)

    params: dict = {}
    if action_type == "MOVE":
        params = {"to_x": st["center_x"] + 2, "to_y": st["center_y"]}
    elif action_type == "CRAFT":
        ws = conn.execute("SELECT id, x, y FROM structure WHERE kind = 'workshop' LIMIT 1").fetchone()
        conn.execute("UPDATE citizen SET x = ?, y = ? WHERE id = 'c_000001'", (ws["x"], ws["y"]))
        params = {"recipe_id": "make_basic_tool", "structure_id": ws["id"]}
    elif action_type == "BARTER":
        c2 = conn.execute("SELECT x, y FROM citizen WHERE id = 'c_000002'").fetchone()
        conn.execute("UPDATE citizen SET x = ?, y = ? WHERE id = 'c_000001'", (c2["x"], c2["y"]))
        params = {"target_id": "c_000002", "offer_resource": "wood", "offer_quantity": 500, "request_resource": "stone", "request_quantity": 500}
    elif action_type == "CARAVAN":
        params = {"to_settlement_id": st["id"], "resource": "food", "quantity": 1000}
    elif action_type == "OFFER_TRADE":
        mkt = conn.execute("SELECT id, x, y FROM structure WHERE kind = 'market' LIMIT 1").fetchone()
        conn.execute("UPDATE citizen SET x = ?, y = ? WHERE id = 'c_000001'", (mkt["x"], mkt["y"]))
        params = {"market_id": mkt["id"], "side": "sell", "resource": "wood", "quantity": 1000, "limit_price_cents": 100}
    elif action_type == "RESEARCH":
        ws = conn.execute("SELECT id FROM structure WHERE kind = 'workshop' LIMIT 1").fetchone()
        params = {"tech_id": "crop_rotation", "facility_id": ws["id"]}
    elif action_type == "START_BUILD":
        params = {"kind": "house", "x": st["center_x"] + 5, "y": st["center_y"] + 5}
    elif action_type == "HARVEST":
        crop = conn.execute("SELECT id, plot_id FROM crop LIMIT 1").fetchone()
        params = {"crop_id": crop["id"], "plot_id": crop["plot_id"]}
    elif action_type == "LEND":
        params = {"target_id": "c_000002", "amount_cents": 50}
    elif action_type == "TAKE_JOB":
        params = {"employer_account_id": st["public_account_id"], "job_kind": "laborer", "daily_wage_cents": 10}
    elif action_type == "REPLANT":
        ft = conn.execute("SELECT x, y FROM tile WHERE biome = 'forest' LIMIT 1").fetchone()
        conn.execute("UPDATE citizen SET x = ?, y = ? WHERE id = 'c_000001'", (ft["x"], ft["y"]))
        params = {"x": ft["x"], "y": ft["y"]}
    elif action_type in ("PROPOSE_ELECTION", "PETITION"):
        params = {"institution_id": "i_000001"}

    execute_intent(
        conn, bundle,
        Intent(actor_id="c_000001", day=1, phase="WORK", candidate_id="act", action_type=action_type, params=params),
        [], emit, ids, root, tile_grid,
    )
    assert_invariants(conn, bundle)
    conn.execute("COMMIT")
    conn.close()
