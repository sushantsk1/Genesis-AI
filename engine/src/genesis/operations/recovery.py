"""Audited checkpoint recovery creating new world epoch without reusing IDs (§14.1, §17)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from genesis.config import GenesisBundle
from genesis.simulation.invariants import assert_invariants
from genesis.storage.checkpoint import (
    export_checkpoint,
    restore_checkpoint,
)
from genesis.storage.sqlite import immediate_tx, open_db


def recover_from_checkpoint(state_dir: Path, bundle: GenesisBundle, revision_label: str) -> dict[str, Any]:
    """Restore verified checkpoint, validate invariants, advance epoch ID, and record recovery audit (§14.1)."""
    db_path = state_dir / ".runtime" / "world.sqlite"
    if db_path.exists():
        db_path.unlink()
    conn = open_db(db_path)
    manifest = restore_checkpoint(state_dir, conn)
    assert_invariants(conn, bundle)

    with immediate_tx(conn):
        world = conn.execute("SELECT * FROM world LIMIT 1").fetchone()
        new_epoch = world["epoch_id"] + 1
        conn.execute("UPDATE world_epoch SET status = 'archived' WHERE id = ?", (world["epoch_id"],))
        conn.execute(
            "INSERT INTO world_epoch(id, world_id, previous_hash, first_seq, last_seq, archive_hash, status) VALUES (?, ?, ?, ?, ?, ?, 'recovered')",
            (new_epoch, world["id"], manifest["simulation_hash"], world["last_seq"] + 1, world["last_seq"], revision_label),
        )
        conn.execute("UPDATE world SET epoch_id = ?, paused = 0, status = 'running' WHERE id = ?", (new_epoch, world["id"]))

    new_manifest = export_checkpoint(conn, state_dir, previous_state_hash=manifest["simulation_hash"])
    conn.close()
    return {
        "recovered_epoch": new_epoch,
        "revision": revision_label,
        "simulation_hash": new_manifest["simulation_hash"],
    }
