"""Unit tests for action handlers, market clearing, ceil escrow, and conservation (§6.1, §8, §24.3)."""

from __future__ import annotations

import json
from pathlib import Path

from genesis.bootstrap import initialize_world
from genesis.config import load_bundle
from genesis.domain.action import Intent
from genesis.ids import IdAllocator
from genesis.simulation.invariants import assert_invariants
from genesis.simulation.phases import _load_tile_grid, _make_emitter
from genesis.simulation.reducer import Reducer
from genesis.simulation.resolver import execute_intent
from genesis.storage.repository import StateRepository
from genesis.systems.economy import clear_markets_and_expire, compute_gini_cents, get_balance
from genesis.systems.movement import find_path


def test_market_matching_ceil_escrow_and_conservation(tmp_path: Path) -> None:
    bundle = load_bundle()
    repo = StateRepository(tmp_path / "state")
    conn = repo.create_fresh()
    initialize_world(conn, bundle, seed=281019, world_id="test_w")

    world = conn.execute("SELECT * FROM world LIMIT 1").fetchone()
    ids = IdAllocator.from_dict(json.loads(world["next_ids_json"]))
    reducer = Reducer()
    tile_grid = _load_tile_grid(conn)

    market = conn.execute("SELECT * FROM structure WHERE kind = 'market' LIMIT 1").fetchone()
    c1 = conn.execute("SELECT * FROM citizen WHERE id = 'c_000001'").fetchone()
    c2 = conn.execute("SELECT * FROM citizen WHERE id = 'c_000002'").fetchone()

    conn.execute("BEGIN IMMEDIATE")
    # Move both to market and give c1 wood to sell
    conn.execute("UPDATE citizen SET x = ?, y = ? WHERE id IN ('c_000001', 'c_000002')", (market["x"], market["y"]))
    emit = _make_emitter(conn, reducer, ids, bundle, "test_w", 1, 1, "WORK")
    root = ids.next_id("event")
    emit("LEDGER_TRANSFER", {
        "ledger_id": ids.next_id("ledger"), "debit_account": "src_genesis", "credit_account": c1["account_id"],
        "resource_id": "wood", "quantity": 2500, "reason": "test_grant",
    }, ev_id=root)

    # c1 places sell order 2500 milli wood at 110 cents/unit
    ok1 = execute_intent(
        conn, bundle,
        Intent(
            actor_id="c_000001", day=1, phase="WORK", candidate_id="sell_wood", action_type="OFFER_TRADE",
            params={"market_id": market["id"], "side": "sell", "resource": "wood", "quantity": 2500, "limit_price_cents": 110},
        ),
        [], emit, ids, root, tile_grid,
    )
    assert ok1

    # c2 places buy order 1500 milli wood at 150 cents/unit -> ceil(150*1500/1000)=225 cents escrow, matches at older order limit 110 -> 165 cents!
    ok2 = execute_intent(
        conn, bundle,
        Intent(
            actor_id="c_000002", day=1, phase="WORK", candidate_id="buy_wood", action_type="OFFER_TRADE",
            params={"market_id": market["id"], "side": "buy", "resource": "wood", "quantity": 1500, "limit_price_cents": 150},
        ),
        [], emit, ids, root, tile_grid,
    )
    assert ok2

    c1_gold_before = get_balance(conn, c1["account_id"], "gold")
    c2_gold_before = get_balance(conn, c2["account_id"], "gold")
    clear_markets_and_expire(conn, bundle, 1, emit, ids, root)

    # c1 gained 165 cents; c2 got 1500 wood and 60 cents excess escrow refunded
    assert get_balance(conn, c1["account_id"], "gold") == c1_gold_before + 165
    assert get_balance(conn, c2["account_id"], "wood") == 1500
    assert get_balance(conn, c2["account_id"], "gold") == c2_gold_before + 60
    assert_invariants(conn, bundle)
    conn.execute("COMMIT")
    conn.close()


def test_pathfinding_and_gini_null_cases(tmp_path: Path) -> None:
    bundle = load_bundle()
    repo = StateRepository(tmp_path / "state")
    conn = repo.create_fresh()
    info = initialize_world(conn, bundle, seed=281019, world_id="test_w")
    cx, cy = info["center"]
    path = find_path(conn, (cx, cy), (cx + 3, cy + 2))
    assert path is not None
    assert path[0] == (cx, cy)
    assert path[-1] == (cx + 3, cy + 2)
    conn.close()

    assert compute_gini_cents([]) is None
    assert compute_gini_cents([0, 0, 0]) is None
    assert compute_gini_cents([100, 100, 100]) == 0.0
