"""Offline soak & performance benchmark script (§18.2, §19, G1, G8).

Usage:
  uv run python scripts/benchmark.py                           # 3-seed × 365-day
  uv run python scripts/benchmark.py --seeds 30                # 30-seed × 365-day calibration (G1)
  uv run python scripts/benchmark.py --seeds 10 --days 3650    # 10-seed × 3650-day soak (G8)
  uv run python scripts/benchmark.py --seeds 1 --days 365 --population 200  # 200-citizen stress (G8)
  uv run python scripts/benchmark.py --out docs/calibration-report.md       # write markdown

Exit codes:
  0 — all seeds met survival threshold
  1 — below survival threshold
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine" / "src"))

from genesis.bootstrap import initialize_world
from genesis.config import load_bundle
from genesis.simulation.invariants import assert_invariants
from genesis.simulation.runner import advance_days
from genesis.storage.archive import measure_tree_bytes
from genesis.storage.checkpoint import export_checkpoint
from genesis.storage.repository import StateRepository

DEFAULT_30_SEEDS: list[int] = [
    281019, 281020, 281021, 281022, 281023,
    100001, 100002, 100003, 100004, 100005,
    200001, 200002, 200003, 200004, 200005,
    300001, 300002, 300003, 300004, 300005,
    400001, 400002, 400003, 400004, 400005,
    999001, 999002, 999003, 999004, 999005,
]


def _run_one_seed(seed: int, days: int, population: int | None) -> dict:
    """Run one seed in an isolated temp directory and return summary metrics."""
    bundle = load_bundle()
    t0 = time.monotonic()
    with tempfile.TemporaryDirectory() as td:
        sdir = Path(td) / "state"
        repo = StateRepository(sdir)
        conn = repo.create_fresh()
        kw: dict = {}
        if population is not None:
            kw["founders_override"] = population
        initialize_world(conn, bundle, seed=seed, world_id=f"bm_{seed}", **kw)

        from genesis.operations.commands import apply_pending_dawn_commands  # noqa: PLC0415
        summaries = advance_days(
            conn, bundle, sdir, days=days, offline=True,
            checkpoint_export=False,
            command_applier=apply_pending_dawn_commands,
        )
        assert_invariants(conn, bundle)
        export_checkpoint(conn, sdir)
        bytes_used = measure_tree_bytes(sdir)
        last_m = summaries[-1]["metrics"] if summaries else {}
        final_pop = summaries[-1]["population"] if summaries else 0
        gini = last_m.get("gini")
        trades = sum(s["metrics"].get("trades_count", 0) for s in summaries)
        births = sum(s["metrics"].get("births", 0) for s in summaries)
        deaths = sum(s["metrics"].get("deaths", 0) for s in summaries)
        unlocked_techs = last_m.get("unlocked_techs", 0)
        food_milli = last_m.get("total_food_milli", 0)
        water_milli = last_m.get("total_water_milli", 0)
        conn.close()

    elapsed = round(time.monotonic() - t0, 3)
    return {
        "seed": seed,
        "days": days,
        "elapsed_s": elapsed,
        "final_pop": final_pop,
        "survived": final_pop > 0,
        "births": births,
        "deaths": deaths,
        "trades": trades,
        "unlocked_techs": unlocked_techs,
        "final_food_milli": food_milli,
        "final_water_milli": water_milli,
        "gini": gini,
        "checkpoint_bytes": bytes_used,
    }


def _write_markdown(results: list[dict], days: int, threshold: float, out: Path) -> None:
    """Write a markdown calibration report."""
    survivors = sum(1 for r in results if r["survived"])
    pct = survivors / len(results) * 100 if results else 0
    total_elapsed = sum(r["elapsed_s"] for r in results)
    avg_pop = sum(r["final_pop"] for r in results) / len(results) if results else 0
    avg_bytes = sum(r["checkpoint_bytes"] for r in results) / len(results) if results else 0
    max_bytes = max((r["checkpoint_bytes"] for r in results), default=0)

    rows = "\n".join(
        f"| {r['seed']} | {r['days']} | {r['final_pop']} | {r.get('births', 0)}/{r.get('deaths', 0)} | "
        f"{r.get('trades', 0)} | {r.get('unlocked_techs', 0)} | {'YES' if r['survived'] else 'NO'} | "
        f"{r['elapsed_s']:.1f}s | {r['checkpoint_bytes'] / (1024 * 1024):.2f} MiB |"
        for r in results
    )
    threshold_pct = int(threshold * 100)
    md = f"""# Genesis AI Calibration & Benchmark Report

**Seeds:** {len(results)} | **Days:** {days} | **Survival threshold:** >= {threshold_pct}%

## Summary

| Metric | Value |
|--------|-------|
| Seeds tested | {len(results)} |
| Survivors (pop > 0 at day {days}) | {survivors} / {len(results)} ({pct:.1f}%) |
| **Gate passed** | {'YES' if pct >= threshold_pct else 'NO'} |
| Cumulative CPU time | {total_elapsed:.1f}s |
| Avg final population | {avg_pop:.1f} |
| Avg checkpoint size | {avg_bytes / (1024 * 1024):.2f} MiB |
| Max checkpoint size | {max_bytes / (1024 * 1024):.2f} MiB |

## Per-Seed Results

| Seed | Days | Final Pop | Births/Deaths | Trades | Techs | Survived | Elapsed | Checkpoint |
|------|------|-----------|---------------|--------|-------|----------|---------|------------|
{rows}

> Generated by `scripts/benchmark.py` — Genesis AI §18.2, §19, G1, G8
"""
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    print(f"Report written to {out}", flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Genesis AI offline calibration benchmark (§18.2, §19, G1, G8)"
    )
    parser.add_argument("--seeds", type=int, default=3, help="Number of seeds to run (max 30)")
    parser.add_argument("--days", type=int, default=365, help="Days per seed")
    parser.add_argument("--population", type=int, default=None, help="Override founders count (default 20)")
    parser.add_argument("--workers", type=int, default=0, help="Parallel worker processes (0 = auto)")
    parser.add_argument("--out", type=Path, default=None, help="Write markdown report to this file")
    parser.add_argument("--threshold", type=float, default=0.80, help="Survival rate threshold (default 0.80)")
    args = parser.parse_args(argv)

    n_seeds = min(args.seeds, 30)
    seeds = DEFAULT_30_SEEDS[:n_seeds]
    workers = args.workers if args.workers > 0 else min(n_seeds, max(1, (os.cpu_count() or 2) - 2))

    wall_t0 = time.monotonic()
    print(f"Running {n_seeds} seeds x {args.days} days offline (workers={workers}) ...", flush=True)
    results_by_seed: dict[int, dict] = {}

    if workers <= 1 or n_seeds == 1:
        for i, seed in enumerate(seeds, 1):
            r = _run_one_seed(seed, args.days, args.population)
            results_by_seed[seed] = r
            print(
                f"  [{i}/{n_seeds}] seed={seed} pop={r['final_pop']} elapsed={r['elapsed_s']:.1f}s "
                f"size={r['checkpoint_bytes'] / (1024 * 1024):.2f}MiB",
                flush=True,
            )
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            futs = {pool.submit(_run_one_seed, s, args.days, args.population): s for s in seeds}
            for done_cnt, fut in enumerate(as_completed(futs), 1):
                seed = futs[fut]
                try:
                    r = fut.result()
                    results_by_seed[seed] = r
                    print(
                        f"  [{done_cnt}/{n_seeds}] seed={seed} pop={r['final_pop']} elapsed={r['elapsed_s']:.1f}s "
                        f"size={r['checkpoint_bytes'] / (1024 * 1024):.2f}MiB",
                        flush=True,
                    )
                except Exception as exc:  # noqa: BLE001
                    print(f"  [{done_cnt}/{n_seeds}] seed={seed} ERROR: {exc}", flush=True)
                    results_by_seed[seed] = {
                        "seed": seed, "days": args.days, "elapsed_s": 0.0,
                        "final_pop": 0, "survived": False, "checkpoint_bytes": 0,
                    }

    results = [results_by_seed[s] for s in seeds]
    survivors = sum(1 for r in results if r["survived"])
    pct = survivors / len(results) * 100 if results else 0
    wall_elapsed = round(time.monotonic() - wall_t0, 2)
    print(f"\nSurvival: {survivors}/{len(results)} = {pct:.1f}% (threshold {int(args.threshold * 100)}%) in {wall_elapsed}s wall time")

    summary = {
        "seeds_tested": len(results),
        "survivors": survivors,
        "survival_pct": round(pct, 2),
        "wall_elapsed_s": wall_elapsed,
        "results": results,
    }
    print(json.dumps(summary, indent=2))

    if args.out:
        _write_markdown(results, args.days, args.threshold, args.out)

    gate_passed = (survivors / len(results) >= args.threshold) if results else False
    if not gate_passed:
        print(f"GATE FAILED: survival {pct:.1f}% < threshold {int(args.threshold * 100)}%", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
