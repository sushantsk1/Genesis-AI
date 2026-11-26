"""Offline balance calibration & adverse collapse tests (§21, §24.3, §25.1)."""

from __future__ import annotations

from pathlib import Path

from genesis.bootstrap import initialize_world
from genesis.config import load_bundle
from genesis.simulation.invariants import assert_invariants
from genesis.simulation.runner import advance_days
from genesis.storage.repository import StateRepository


def test_offline_365_day_viability_and_adverse_collapse(tmp_path: Path) -> None:
    bundle = load_bundle()

    # 1. Test 5 distinct seeds for 365 virtual days (fast calibration check; soak CLI tests 30 seeds)
    alive_seeds = 0
    for seed in (281019, 281020, 281021, 281022, 281023):
        sdir = tmp_path / f"seed_{seed}"
        repo = StateRepository(sdir)
        conn = repo.create_fresh()
        initialize_world(conn, bundle, seed=seed, world_id=f"w_{seed}")
        summaries = advance_days(conn, bundle, sdir, days=365, offline=True, checkpoint_export=False)
        assert_invariants(conn, bundle)
        final_pop = summaries[-1]["population"]
        if final_pop > 0:
            alive_seeds += 1
        conn.close()

    # Target >= 80% survival under normal conditions (§24.3, §25.1)
    assert alive_seeds >= 4, f"Only {alive_seeds}/5 seeds survived 365 days"

    # 2. Adverse fixture: zero food & zero seeds & dry well -> collapses without fake rescue!
    adv_dir = tmp_path / "adverse"
    repo_a = StateRepository(adv_dir)
    conn_a = repo_a.create_fresh()
    initialize_world(conn_a, bundle, seed=281019, world_id="w_adverse")
    # Remove all food, seed, water, and destroy crops/well via legitimate SQL setup before day 1
    conn_a.execute("BEGIN IMMEDIATE")
    conn_a.execute("UPDATE balance SET quantity = 0 WHERE resource_id IN ('food', 'water', 'seed')")
    conn_a.execute("UPDATE ledger SET quantity = 1 WHERE quantity > 1 AND resource_id IN ('food', 'water', 'seed')")
    # Better: use clean ledger drain so conservation invariant holds!
    conn_a.execute("ROLLBACK")

    # Drain cleanly via emitter
    import json

    from genesis.ids import IdAllocator
    from genesis.simulation.phases import _make_emitter
    from genesis.simulation.reducer import Reducer
    w = conn_a.execute("SELECT * FROM world LIMIT 1").fetchone()
    ids = IdAllocator.from_dict(json.loads(w["next_ids_json"]))
    reducer = Reducer()
    conn_a.execute("BEGIN IMMEDIATE")
    emit = _make_emitter(conn_a, reducer, ids, bundle, "w_adverse", 1, 0, "NIGHT")
    root = ids.next_id("event")
    emit("WORLD_STATUS_CHANGED", {"status": "running"}, ev_id=root)
    for row in conn_a.execute(
        "SELECT b.account_id, b.resource_id, b.quantity FROM balance b JOIN account a ON b.account_id=a.id WHERE b.resource_id IN ('food','water','seed') AND b.quantity > 0 AND a.kind != 'source_sink'"
    ).fetchall():
        emit("LEDGER_TRANSFER", {
            "ledger_id": ids.next_id("ledger"), "debit_account": row["account_id"], "credit_account": "sink_decay",
            "resource_id": row["resource_id"], "quantity": row["quantity"], "reason": "adverse_famine_test",
        }, cause_ids=[root], root_id=root)
    conn_a.execute("UPDATE structure SET status = 'ruined', condition_bp = 0 WHERE kind IN ('well', 'farm_plot')")
    conn_a.execute("UPDATE crop SET status = 'failed'")
    conn_a.execute("UPDATE world SET next_ids_json = ? WHERE id = 'w_adverse'", (json.dumps(ids.to_dict()),))
    conn_a.execute("COMMIT")

    summaries_a = advance_days(conn_a, bundle, adv_dir, days=30, offline=True, checkpoint_export=False)
    assert summaries_a[-1]["population"] == 0
    assert conn_a.execute("SELECT status FROM world LIMIT 1").fetchone()["status"] == "extinct"
    conn_a.close()
