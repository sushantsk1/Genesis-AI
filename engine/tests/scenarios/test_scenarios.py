"""Adversarial & integration scenarios covering §18.2."""

from __future__ import annotations

import json
from pathlib import Path

from genesis.bootstrap import initialize_world
from genesis.config import load_bundle
from genesis.domain.action import Intent
from genesis.domain.command import CreatorCommand
from genesis.ids import IdAllocator
from genesis.operations.commands import apply_command_direct
from genesis.simulation.invariants import assert_invariants
from genesis.simulation.phases import _load_tile_grid, _make_emitter
from genesis.simulation.reducer import Reducer
from genesis.simulation.resolver import execute_intent
from genesis.simulation.runner import advance_days, tick_due_slots
from genesis.storage.repository import StateRepository
from genesis.systems.economy import get_balance
from genesis.systems.politics import active_tax_rate_bp, tally_due_proposals


def test_three_citizens_compete_for_final_ration(tmp_path: Path) -> None:
    bundle = load_bundle()
    repo = StateRepository(tmp_path / "state")
    conn = repo.create_fresh()
    initialize_world(conn, bundle, seed=281019, world_id="scen_1")
    world = conn.execute("SELECT * FROM world LIMIT 1").fetchone()
    ids = IdAllocator.from_dict(json.loads(world["next_ids_json"]))
    reducer = Reducer()
    tile_grid = _load_tile_grid(conn)

    conn.execute("BEGIN IMMEDIATE")
    emit = _make_emitter(conn, reducer, ids, bundle, "scen_1", 1, 1, "WORK")
    root = ids.next_id("event")
    emit("WORLD_STATUS_CHANGED", {"status": "running"}, ev_id=root)

    # Drain settlement food down to exactly 1000 milliunits (1 ration)
    for row in conn.execute("SELECT b.account_id, b.quantity FROM balance b JOIN account a ON b.account_id=a.id WHERE b.resource_id='food' AND a.kind!='source_sink'").fetchall():
        if row["quantity"] > 0:
            emit("LEDGER_TRANSFER", {"ledger_id": ids.next_id("ledger"), "debit_account": row["account_id"], "credit_account": "sink_consumption", "resource_id": "food", "quantity": row["quantity"], "reason": "drain"}, cause_ids=[root], root_id=root)
    granary = conn.execute("SELECT inventory_account_id FROM structure WHERE kind = 'granary'").fetchone()
    emit("LEDGER_TRANSFER", {"ledger_id": ids.next_id("ledger"), "debit_account": "src_genesis", "credit_account": granary["inventory_account_id"], "resource_id": "food", "quantity": 1000, "reason": "final_ration"}, cause_ids=[root], root_id=root)

    results = []
    for cid in ("c_000001", "c_000002", "c_000003"):
        ok = execute_intent(
            conn, bundle,
            Intent(actor_id=cid, day=1, phase="WORK", candidate_id="eat", action_type="EAT"),
            [], emit, ids, root, tile_grid,
        )
        results.append(ok)
    assert results == [True, False, False]
    assert get_balance(conn, granary["inventory_account_id"], "food") == 0
    assert_invariants(conn, bundle)
    conn.execute("COMMIT")
    conn.close()


def test_two_citizens_buy_same_parcel_one_owner_only(tmp_path: Path) -> None:
    bundle = load_bundle()
    repo = StateRepository(tmp_path / "state")
    conn = repo.create_fresh()
    info = initialize_world(conn, bundle, seed=281019, world_id="scen_2")
    cx, cy = info["center"]
    world = conn.execute("SELECT * FROM world LIMIT 1").fetchone()
    ids = IdAllocator.from_dict(json.loads(world["next_ids_json"]))
    reducer = Reducer()
    tile_grid = _load_tile_grid(conn)

    conn.execute("BEGIN IMMEDIATE")
    emit = _make_emitter(conn, reducer, ids, bundle, "scen_2", 1, 1, "WORK")
    root = ids.next_id("event")
    emit("WORLD_STATUS_CHANGED", {"status": "running"}, ev_id=root)
    # c1 and c2 both try to buy (cx+4, cy+4); first acquires it, second tries to buy same parcel from c1 but lacks enough or buys atomically from c1
    ok1 = execute_intent(
        conn, bundle,
        Intent(actor_id="c_000001", day=1, phase="WORK", candidate_id="buy1", action_type="BUY_LAND", params={"x": cx + 4, "y": cy + 4, "price_cents": 500}),
        [], emit, ids, root, tile_grid,
    )
    assert ok1
    # Second buyer has 1000 cents, tries to buy for 2000 cents -> fails insufficient_gold, c1 remains sole owner
    ok2 = execute_intent(
        conn, bundle,
        Intent(actor_id="c_000002", day=1, phase="WORK", candidate_id="buy2", action_type="BUY_LAND", params={"x": cx + 4, "y": cy + 4, "price_cents": 2000}),
        [], emit, ids, root, tile_grid,
    )
    assert not ok2
    tile = conn.execute("SELECT owner_id FROM tile WHERE x = ? AND y = ?", (cx + 4, cy + 4)).fetchone()
    c1 = conn.execute("SELECT account_id FROM citizen WHERE id = 'c_000001'").fetchone()
    assert tile["owner_id"] == c1["account_id"]
    assert_invariants(conn, bundle)
    conn.execute("COMMIT")
    conn.close()


def test_secret_theft_witnessed_locally_and_false_rumor_contradicted(tmp_path: Path) -> None:
    bundle = load_bundle()
    repo = StateRepository(tmp_path / "state")
    conn = repo.create_fresh()
    info = initialize_world(conn, bundle, seed=281019, world_id="scen_3")
    cx, cy = info["center"]
    world = conn.execute("SELECT * FROM world LIMIT 1").fetchone()
    ids = IdAllocator.from_dict(json.loads(world["next_ids_json"]))
    reducer = Reducer()
    tile_grid = _load_tile_grid(conn)

    conn.execute("BEGIN IMMEDIATE")
    # Put c1, c2 (victim), c3 (witness) together; put c4 far away (dist > 10)
    conn.execute("UPDATE citizen SET x = ?, y = ? WHERE id IN ('c_000001', 'c_000002', 'c_000003')", (cx, cy))
    conn.execute("UPDATE citizen SET x = ?, y = ? WHERE id = 'c_000004'", (cx + 15, cy))
    emit = _make_emitter(conn, reducer, ids, bundle, "scen_3", 1, 1, "SOCIAL")
    root = ids.next_id("event")
    emit("WORLD_STATUS_CHANGED", {"status": "running"}, ev_id=root)

    ok_theft = execute_intent(
        conn, bundle,
        Intent(actor_id="c_000001", day=1, phase="SOCIAL", candidate_id="steal", action_type="THEFT", params={"target_id": "c_000002", "resource": "gold", "quantity": 200}),
        [], emit, ids, root, tile_grid,
    )
    assert ok_theft
    # Witness c3 observed theft; distant c4 has zero beliefs!
    b3 = conn.execute("SELECT * FROM belief WHERE citizen_id = 'c_000003'").fetchall()
    b4 = conn.execute("SELECT * FROM belief WHERE citizen_id = 'c_000004'").fetchall()
    assert len(b3) >= 1
    assert len(b4) == 0

    # Contradict belief via evidence
    from genesis.systems.social import record_claim_and_observation
    old_conf = b3[0]["confidence_milli"]
    record_claim_and_observation(
        conn, ids, "c_000003", "alibi", "c_000001", "c_000002", "alibi_confirmed",
        "c_000001 had an alibi", root, "alibi_src", 800, 1, emit, [root], root,
        contradicts_claim_id=b3[0]["claim_id"],
    )
    updated_b3 = conn.execute("SELECT confidence_milli FROM belief WHERE citizen_id = 'c_000003' AND claim_id = ?", (b3[0]["claim_id"],)).fetchone()
    assert updated_b3["confidence_milli"] < old_conf
    conn.execute("COMMIT")
    conn.close()


def test_partnership_plan_child_birth_and_estate_inheritance(tmp_path: Path) -> None:
    bundle = load_bundle()
    repo = StateRepository(tmp_path / "state")
    conn = repo.create_fresh()
    initialize_world(conn, bundle, seed=281019, world_id="scen_4")
    world = conn.execute("SELECT * FROM world LIMIT 1").fetchone()
    ids = IdAllocator.from_dict(json.loads(world["next_ids_json"]))
    reducer = Reducer()
    tile_grid = _load_tile_grid(conn)

    # c_000001 (cat A) and c_000002 (cat B) share household h_000001
    conn.execute("BEGIN IMMEDIATE")
    emit = _make_emitter(conn, reducer, ids, bundle, "scen_4", 1, 1, "SOCIAL")
    root = ids.next_id("event")
    emit("WORLD_STATUS_CHANGED", {"status": "running"}, ev_id=root)
    assert execute_intent(conn, bundle, Intent(actor_id="c_000001", day=1, phase="SOCIAL", candidate_id="pp", action_type="PROPOSE_PARTNERSHIP", params={"target_id": "c_000002"}), [], emit, ids, root, tile_grid)
    assert execute_intent(conn, bundle, Intent(actor_id="c_000002", day=1, phase="SOCIAL", candidate_id="pa", action_type="PROPOSE_PARTNERSHIP", params={"target_id": "c_000001"}), [], emit, ids, root, tile_grid)

    # Force a pregnancy due at day 5 and simulate birth + parent death estate inheritance
    pg_id = ids.next_id("pregnancy")
    br_id = ids.next_id("birth_reservation")
    emit("PREGNANCY_STARTED", {"pregnancy_id": pg_id, "reservation_id": br_id, "parent_a_id": "c_000001", "parent_b_id": "c_000002", "due_day": 5, "household_id": "h_000001"}, actor_id="c_000001", cause_ids=[root], root_id=root)
    conn.execute("UPDATE world SET next_ids_json = ? WHERE id = 'scen_4'", (json.dumps(ids.to_dict()),))
    conn.execute("COMMIT")

    # Advance 5 days -> baby born!
    advance_days(conn, bundle, tmp_path / "state", days=5, offline=True)
    pop = conn.execute("SELECT COUNT(*) AS c FROM citizen WHERE status != 'dead'").fetchone()["c"]
    assert pop == 21
    br_status = conn.execute("SELECT status FROM birth_reservation WHERE id = ?", (br_id,)).fetchone()["status"]
    assert br_status == "fulfilled"

    # Kill parent c_000001 -> estate settles to household heirs (c_000002 + baby) conserving all gold!
    from genesis.systems.economy import release_citizen_on_death
    total_gold_before = conn.execute("SELECT SUM(b.quantity) AS g FROM balance b JOIN account a ON b.account_id=a.id WHERE b.resource_id='gold' AND a.kind!='source_sink'").fetchone()["g"]
    conn.execute("BEGIN IMMEDIATE")
    world2 = conn.execute("SELECT * FROM world LIMIT 1").fetchone()
    ids2 = IdAllocator.from_dict(json.loads(world2["next_ids_json"]))
    emit2 = _make_emitter(conn, reducer, ids2, bundle, "scen_4", 1, 6, "NIGHT")
    root2 = ids2.next_id("event")
    emit2("CITIZEN_DIED", {"citizen_id": "c_000001", "cause": "illness"}, ev_id=root2)
    release_citizen_on_death(conn, "c_000001", emit2, ids2, root2)
    conn.execute("UPDATE world SET next_ids_json = ? WHERE id = 'scen_4'", (json.dumps(ids2.to_dict()),))
    assert_invariants(conn, bundle)
    conn.execute("COMMIT")

    total_gold_after = conn.execute("SELECT SUM(b.quantity) AS g FROM balance b JOIN account a ON b.account_id=a.id WHERE b.resource_id='gold' AND a.kind!='source_sink'").fetchone()["g"]
    assert total_gold_before == total_gold_after
    conn.close()


def test_government_vote_quorum_and_law_enactment(tmp_path: Path) -> None:
    bundle = load_bundle()
    repo = StateRepository(tmp_path / "state")
    conn = repo.create_fresh()
    initialize_world(conn, bundle, seed=281019, world_id="scen_5")
    world = conn.execute("SELECT * FROM world LIMIT 1").fetchone()
    ids = IdAllocator.from_dict(json.loads(world["next_ids_json"]))
    reducer = Reducer()
    tile_grid = _load_tile_grid(conn)

    conn.execute("BEGIN IMMEDIATE")
    emit = _make_emitter(conn, reducer, ids, bundle, "scen_5", 1, 1, "SOCIAL")
    root = ids.next_id("event")
    emit("WORLD_STATUS_CHANGED", {"status": "running"}, ev_id=root)
    assert execute_intent(conn, bundle, Intent(actor_id="c_000001", day=1, phase="SOCIAL", candidate_id="inst", action_type="PROPOSE_INSTITUTION", params={"name": "Oakhaven Council", "kind": "council", "constitution": "council", "member_ids": ["c_000001", "c_000002", "c_000003"]}), [], emit, ids, root, tile_grid)
    inst_id = conn.execute("SELECT id FROM institution LIMIT 1").fetchone()["id"]
    assert execute_intent(conn, bundle, Intent(actor_id="c_000001", day=1, phase="SOCIAL", candidate_id="law", action_type="PROPOSE_LAW", params={"institution_id": inst_id, "law_kind": "income_tax", "parameter": 500}), [], emit, ids, root, tile_grid)
    prop_id = conn.execute("SELECT id FROM proposal WHERE kind = 'law' LIMIT 1").fetchone()["id"]
    assert execute_intent(conn, bundle, Intent(actor_id="c_000001", day=1, phase="SOCIAL", candidate_id="v1", action_type="VOTE", params={"proposal_id": prop_id, "choice": "yes"}), [], emit, ids, root, tile_grid)
    assert execute_intent(conn, bundle, Intent(actor_id="c_000002", day=1, phase="SOCIAL", candidate_id="v2", action_type="VOTE", params={"proposal_id": prop_id, "choice": "yes"}), [], emit, ids, root, tile_grid)
    tally_due_proposals(conn, bundle, 8, emit, ids, root)
    assert active_tax_rate_bp(conn, "s_000001", "income_tax") == 500
    assert_invariants(conn, bundle)
    conn.execute("COMMIT")
    conn.close()


def test_extinct_world_continues_nature_no_auto_resurrection_until_creator(tmp_path: Path) -> None:
    bundle = load_bundle()
    repo = StateRepository(tmp_path / "state")
    conn = repo.create_fresh()
    initialize_world(conn, bundle, seed=281019, world_id="scen_extinct")
    world = conn.execute("SELECT * FROM world LIMIT 1").fetchone()
    ids = IdAllocator.from_dict(json.loads(world["next_ids_json"]))
    reducer = Reducer()

    conn.execute("BEGIN IMMEDIATE")
    emit = _make_emitter(conn, reducer, ids, bundle, "scen_extinct", 1, 0, "NIGHT")
    root = ids.next_id("event")
    emit("WORLD_STATUS_CHANGED", {"status": "extinct"}, ev_id=root)
    for c in conn.execute("SELECT id FROM citizen").fetchall():
        emit("CITIZEN_DIED", {"citizen_id": c["id"], "cause": "test_collapse"}, cause_ids=[root], root_id=root)
    conn.execute("UPDATE world SET next_ids_json = ? WHERE id = 'scen_extinct'", (json.dumps(ids.to_dict()),))
    conn.execute("COMMIT")

    # Simulate 30 days of nature with 0 population -> stays extinct!
    advance_days(conn, bundle, tmp_path / "state", days=30, offline=True)
    w_after = conn.execute("SELECT day, status FROM world LIMIT 1").fetchone()
    pop_after = conn.execute("SELECT COUNT(*) AS c FROM citizen WHERE status != 'dead'").fetchone()["c"]
    assert w_after["day"] == 30
    assert w_after["status"] == "extinct"
    assert pop_after == 0

    # Creator INTRODUCE_CITIZENS revives world!
    conn.execute("BEGIN IMMEDIATE")
    world2 = conn.execute("SELECT * FROM world LIMIT 1").fetchone()
    ids2 = IdAllocator.from_dict(json.loads(world2["next_ids_json"]))
    emit2 = _make_emitter(conn, reducer, ids2, bundle, "scen_extinct", 1, 30, "DAWN")
    root2 = ids2.next_id("event")
    emit2("WORLD_STATUS_CHANGED", {"status": "extinct"}, ev_id=root2)
    cmd = CreatorCommand(world_id="scen_extinct", type="INTRODUCE_CITIZENS", params={"count": 4})
    ok, _, _ = apply_command_direct(conn, bundle, cmd, "local:revive", 30, emit2, ids2, root2)
    assert ok
    conn.execute("UPDATE world SET next_ids_json = ? WHERE id = 'scen_extinct'", (json.dumps(ids2.to_dict()),))
    assert_invariants(conn, bundle)
    conn.execute("COMMIT")

    assert conn.execute("SELECT COUNT(*) AS c FROM citizen WHERE status != 'dead'").fetchone()["c"] == 4
    assert conn.execute("SELECT status FROM world LIMIT 1").fetchone()["status"] == "running"
    conn.close()


def test_due_slots_backlog_cap_and_pause_no_catchup(tmp_path: Path) -> None:
    bundle = load_bundle()
    repo = StateRepository(tmp_path / "state")
    conn = repo.create_fresh()
    t0 = 1795700000
    initialize_world(conn, bundle, seed=281019, world_id="scen_slots", now_utc_seconds=t0)

    # 3 hours later -> processes 2 slots (max_slots_per_run=2) = 14 virtual days
    res = tick_due_slots(conn, bundle, tmp_path / "state", now_utc_seconds=t0 + 3 * 3600, offline=True)
    assert res["slots_processed"] == 2
    assert res["days_processed"] == 14

    # Pause -> due slots returns 0 even if 10 hours pass
    conn.execute("BEGIN IMMEDIATE")
    conn.execute("UPDATE world SET paused = 1, status = 'paused'")
    conn.execute("COMMIT")
    res_p = tick_due_slots(conn, bundle, tmp_path / "state", now_utc_seconds=t0 + 13 * 3600, offline=True)
    assert res_p["days_processed"] == 0
    assert res_p["paused"] is True
    conn.close()
