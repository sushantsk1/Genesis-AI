"""Unit and scenario verification for autonomous citizen perception candidates."""

from __future__ import annotations

from pathlib import Path

from genesis.bootstrap import initialize_world
from genesis.cognition.perception import build_phase_context, build_world_view, generate_candidates
from genesis.config import load_bundle
from genesis.simulation.invariants import assert_invariants
from genesis.simulation.runner import advance_days
from genesis.storage.repository import StateRepository


def test_repair_candidate_generated_for_damaged_local_building(tmp_path: Path) -> None:
    bundle = load_bundle()
    repo = StateRepository(tmp_path / "state")
    conn = repo.create_fresh()
    initialize_world(conn, bundle, seed=281019, world_id="test_repair")

    citizen = conn.execute("SELECT id, x, y FROM citizen WHERE status='alive' ORDER BY id LIMIT 1").fetchone()
    # Place/degrade a structure adjacent to citizen so REPAIR candidate is offered
    struct = conn.execute("SELECT id FROM structure WHERE status='active' LIMIT 1").fetchone()
    conn.execute(
        "UPDATE structure SET x=?, y=?, condition_bp=7000 WHERE id=?",
        (citizen["x"], citizen["y"], struct["id"]),
    )
    conn.commit()

    pctx = build_phase_context(conn, bundle, 1)
    view = build_world_view(conn, bundle, citizen["id"], day=1, phase="WORK", phase_ctx=pctx)
    cands, _ = generate_candidates(conn, bundle, view, phase_ctx=pctx)
    assert any(c.action_type == "REPAIR" for c in cands)
    conn.close()


def test_autonomous_society_growth_builds_trades_families_and_laws(tmp_path: Path) -> None:
    bundle = load_bundle()
    state_dir = tmp_path / "state"
    repo = StateRepository(state_dir)
    conn = repo.create_fresh()
    initialize_world(conn, bundle, seed=281019, world_id="test_auto")

    advance_days(conn, bundle, state_dir, days=60, offline=True)
    assert_invariants(conn, bundle)

    ev_counts = dict(conn.execute("SELECT type, COUNT(*) FROM event GROUP BY type").fetchall())
    assert ev_counts.get("STRUCTURE_CREATED", 0) > 15
    assert ev_counts.get("TASK_COMPLETED", 0) >= 1
    assert ev_counts.get("MARKET_ORDER_FILLED", 0) >= 1
    assert ev_counts.get("PREGNANCY_STARTED", 0) >= 1
    assert ev_counts.get("INSTITUTION_CREATED", 0) >= 1
    assert ev_counts.get("VOTE_CAST", 0) >= 1
    assert conn.execute("SELECT COUNT(*) FROM relationship WHERE is_partner=1").fetchone()[0] >= 2
    conn.close()


def test_budgeted_target_ai_serves_at_least_10_citizens(tmp_path: Path) -> None:
    from genesis.cli import _with_budgeted_target_ai
    from genesis.cognition.budget import select_citizens_for_llm

    bundle = _with_budgeted_target_ai(load_bundle())
    assert bundle.ai.mode == "budgeted"
    assert bundle.ai.profile == "target"
    assert bundle.ai.max_requests_per_run >= 20

    repo = StateRepository(tmp_path / "state")
    conn = repo.create_fresh()
    initialize_world(conn, bundle, seed=281019, world_id="test_llm_share")

    picked = select_citizens_for_llm(conn, day=1, budget=12)
    assert len(picked) == 12
    assert len(set(picked)) == 12
    conn.close()
