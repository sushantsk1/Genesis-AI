"""Golden replay & checkpoint restore determinism tests (§3.3, §18.2)."""

from __future__ import annotations

from pathlib import Path

from genesis.bootstrap import initialize_world
from genesis.config import load_bundle
from genesis.simulation.runner import advance_days, verify_replay_to_day
from genesis.storage.checkpoint import compute_simulation_hash
from genesis.storage.repository import StateRepository


def test_golden_replay_identical_hashes_days_1_7_30(tmp_path: Path) -> None:
    bundle = load_bundle()

    def run_world(label: str) -> dict[int, str]:
        repo = StateRepository(tmp_path / label)
        conn = repo.create_fresh()
        initialize_world(conn, bundle, seed=281019, world_id="golden_w")
        hashes: dict[int, str] = {}
        advance_days(conn, bundle, tmp_path / label, days=1, offline=True)
        hashes[1] = compute_simulation_hash(conn)
        advance_days(conn, bundle, tmp_path / label, days=6, offline=True)
        hashes[7] = compute_simulation_hash(conn)
        advance_days(conn, bundle, tmp_path / label, days=23, offline=True)
        hashes[30] = compute_simulation_hash(conn)
        conn.close()
        return hashes

    h_a = run_world("run_a")
    h_b = run_world("run_b")
    assert h_a == h_b

    # Checkpoint restore produces exact same simulation hash
    rep = verify_replay_to_day(tmp_path / "run_a", 30, bundle, tmp_path / "replay.sqlite")
    assert rep["matched"]
    assert rep["simulation_hash"] == h_a[30]
