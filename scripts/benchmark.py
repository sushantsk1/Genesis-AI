"""Offline soak & performance benchmark script (§18.2, §19)."""

from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine" / "src"))

from genesis.bootstrap import initialize_world
from genesis.config import load_bundle
from genesis.simulation.invariants import assert_invariants
from genesis.simulation.runner import advance_days
from genesis.storage.archive import measure_tree_bytes
from genesis.storage.checkpoint import export_checkpoint
from genesis.storage.repository import StateRepository


def main() -> None:
    bundle = load_bundle()
    results = []
    for seed in (281019, 281020, 281021):
        t0 = time.monotonic()
        with tempfile.TemporaryDirectory() as td:
            sdir = Path(td) / "state"
            repo = StateRepository(sdir)
            conn = repo.create_fresh()
            initialize_world(conn, bundle, seed=seed, world_id=f"bm_{seed}")
            summaries = advance_days(conn, bundle, sdir, days=365, offline=True, checkpoint_export=False)
            assert_invariants(conn, bundle)
            export_checkpoint(conn, sdir)
            bytes_used = measure_tree_bytes(sdir)
            conn.close()
        elapsed = round(time.monotonic() - t0, 3)
        results.append({
            "seed": seed,
            "days": 365,
            "elapsed_s": elapsed,
            "final_pop": summaries[-1]["population"],
            "checkpoint_bytes": bytes_used,
        })
    print(json.dumps({"benchmarks": results}, indent=2))


if __name__ == "__main__":
    main()
