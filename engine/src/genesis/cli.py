"""Mandatory Genesis CLI entry point (§17)."""

from __future__ import annotations

import argparse
import gzip
import json
import os
import sqlite3
import sys
import time
from datetime import UTC
from pathlib import Path
from typing import Any

from genesis.bootstrap import initialize_world
from genesis.cognition.budget import QuotaStore
from genesis.cognition.nvidia import probe_nvidia_models
from genesis.config import ConfigValidationError, load_bundle
from genesis.operations.commands import apply_pending_dawn_commands, ingest_github_issues
from genesis.operations.recovery import recover_from_checkpoint
from genesis.operations.telemetry import emit_log
from genesis.projection.public import export_public_projection
from genesis.simulation.invariants import InvariantViolation, assert_invariants
from genesis.simulation.runner import advance_days, tick_due_slots, verify_replay_to_day
from genesis.storage.archive import check_storage_gates
from genesis.storage.checkpoint import compute_simulation_hash
from genesis.storage.git_adapter import CASConflictError, cas_commit_and_push, current_head_sha
from genesis.storage.manifest import read_health, write_health
from genesis.storage.repository import StateRepository


def _with_budgeted_target_ai(bundle: Any) -> Any:
    return bundle.model_copy(
        update={
            "ai": bundle.ai.model_copy(
                update={
                    "mode": "budgeted",
                    "profile": "target",
                    "max_requests_per_run": 24,
                    "target_requests_per_slot": 12,
                    "max_requests_per_utc_day": 300,
                    "max_requests_per_utc_month": 9000,
                    "provider_verified_daily_limit": 300,
                    "provider_verified_monthly_limit": 9000,
                }
            )
        }
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="genesis", description="Genesis AI simulation engine CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Initialize a new world")
    p_init.add_argument("--seed", type=int, default=None)
    p_init.add_argument("--state-dir", type=Path, default=Path("./state"))
    p_init.add_argument("--world-id", type=str, default="world_001")

    p_doc = sub.add_parser("doctor", help="Check configuration, environment, and optional NVIDIA capability")
    p_doc.add_argument("--probe-nvidia", action="store_true")
    p_doc.add_argument("--state-dir", type=Path, default=Path("./state"))

    p_tick = sub.add_parser("tick", help="Process due hourly UTC slots")
    p_tick.add_argument("--due-slots", action="store_true")
    p_tick.add_argument("--state-dir", type=Path, default=Path("./state"))
    p_tick.add_argument("--deadline-seconds", type=int, default=600)
    p_tick.add_argument("--offline", action="store_true")
    p_tick.add_argument("--budgeted", action="store_true")
    p_tick.add_argument("--live", action="store_true")

    p_adv = sub.add_parser("advance", help="Advance N virtual days locally")
    p_adv.add_argument("--days", type=int, default=7)
    p_adv.add_argument("--state-dir", type=Path, default=Path("./state"))
    p_adv.add_argument("--offline", action="store_true")
    p_adv.add_argument("--budgeted", action="store_true")
    p_adv.add_argument("--step-while-paused", action="store_true")

    p_val = sub.add_parser("validate", help="Validate state checkpoint and invariants")
    p_val.add_argument("--state-dir", type=Path, default=Path("./state"))

    p_rep = sub.add_parser("replay", help="Verify deterministic replay up to day N")
    p_rep.add_argument("--to-day", type=int, required=True)
    p_rep.add_argument("--state-dir", type=Path, default=Path("./state"))

    p_exp = sub.add_parser("export", help="Export static public JSON projection")
    p_exp.add_argument("--state-dir", type=Path, default=Path("./state"))
    p_exp.add_argument("--out", type=Path, default=Path("web/public"))
    p_exp.add_argument("--state-revision", type=str, default="local")

    p_bm = sub.add_parser("benchmark", help="Run offline benchmark scenario")
    p_bm.add_argument("--seed", type=int, default=281019)
    p_bm.add_argument("--days", type=int, default=365)
    p_bm.add_argument("--population", type=int, default=20)
    p_bm.add_argument("--offline", action="store_true")

    p_cmd = sub.add_parser("commands", help="Creator command operations")
    cmd_sub = p_cmd.add_subparsers(dest="cmd_action", required=True)
    p_ing = cmd_sub.add_parser("ingest", help="Ingest labeled GitHub command issues")
    p_ing.add_argument("--repo", type=str, required=True)
    p_ing.add_argument("--state-dir", type=Path, default=Path("./state"))

    p_rec = sub.add_parser("recover", help="Audited recovery from verified checkpoint")
    p_rec.add_argument("--revision", type=str, required=True)
    p_rec.add_argument("--state-dir", type=Path, default=Path("./state"))

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        bundle = load_bundle()
    except ConfigValidationError as exc:
        print(json.dumps({"error": "config_validation_failed", "detail": str(exc)}), file=sys.stderr)
        return 2

    try:
        if args.command == "init":
            repo = StateRepository(args.state_dir)
            if repo.exists():
                print(json.dumps({"error": "world_already_exists", "state_dir": str(args.state_dir)}), file=sys.stderr)
                return 2
            conn = repo.create_fresh()
            info = initialize_world(conn, bundle, seed=args.seed, world_id=args.world_id)
            manifest, _, _ = repo.commit_checkpoint(conn)
            conn.close()
            print(json.dumps({**info, "simulation_hash": manifest["simulation_hash"]}))
            return 0

        if args.command == "doctor":
            has_key = bool(os.environ.get("NVIDIA_API_KEY"))
            report: dict[str, Any] = {
                "config_hash": bundle.config_hash,
                "content_hash": bundle.content.content_hash,
                "ai_mode": bundle.ai.mode,
                "ai_profile": bundle.ai.profile,
                "provider_verified_rpm": bundle.ai.provider_verified_rpm,
                "nvidia_api_key_present": has_key,
                "github_actions_schedule_approved": bundle.owner.github_actions_schedule_approved,
            }
            if args.probe_nvidia:
                qstore = QuotaStore(args.state_dir)
                report["nvidia_probe"] = probe_nvidia_models(bundle.ai, quota_store=qstore)
            print(json.dumps(report, indent=2))
            return 0

        if args.command == "validate":
            repo = StateRepository(args.state_dir)
            conn = repo.open()
            try:
                assert_invariants(conn, bundle)
                sim_hash = compute_simulation_hash(conn)
                world = dict(conn.execute("SELECT id, day, phase, status, last_seq FROM world LIMIT 1").fetchone())
            finally:
                conn.close()
            print(json.dumps({"ok": True, "world": world, "simulation_hash": sim_hash}))
            return 0

        if args.command == "advance":
            if getattr(args, "budgeted", False) and not args.offline:
                bundle = _with_budgeted_target_ai(bundle)
            repo = StateRepository(args.state_dir)
            conn = repo.open()
            summaries = advance_days(
                conn,
                bundle,
                args.state_dir,
                days=args.days,
                offline=True if args.offline else (bundle.ai.mode == "offline"),
                step_while_paused=args.step_while_paused,
                command_applier=apply_pending_dawn_commands,
            )
            conn.close()
            print(json.dumps({"days_simulated": len(summaries), "last_day": summaries[-1] if summaries else None}))
            return 0

        if args.command == "tick":
            if getattr(args, "budgeted", False) and not args.offline:
                bundle = _with_budgeted_target_ai(bundle)
            storage_status, checkout_bytes, _ = check_storage_gates(
                args.state_dir,
                warn_mib=bundle.owner.storage_warn_mib,
                pack_warn_mib=bundle.owner.git_pack_warn_mib,
                hard_stop_mib=bundle.owner.storage_hard_stop_mib,
            )
            if storage_status == "hard_stop":
                emit_log("storage_gate_closed", checkout_bytes=checkout_bytes)
                return 5

            health = read_health(args.state_dir)
            if health.get("frozen"):
                emit_log("operations_frozen", reason=health.get("last_error"))
                return 5

            expected_head = current_head_sha(args.state_dir) if args.live else None
            repo = StateRepository(args.state_dir)
            conn = repo.open()
            res = tick_due_slots(
                conn,
                bundle,
                args.state_dir,
                deadline_seconds=args.deadline_seconds,
                offline=True if args.offline else (bundle.ai.mode == "offline"),
                command_applier=apply_pending_dawn_commands,
            )
            conn.close()

            health["consecutive_failures"] = 0
            health["storage_status"] = storage_status
            health["checkout_bytes"] = checkout_bytes
            from datetime import datetime
            health["last_success_utc"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            write_health(args.state_dir, health)

            if args.live:
                cas_commit_and_push(
                    args.state_dir,
                    bundle.owner.state_branch,
                    expected_head,
                    f"genesis tick: +{res['days_processed']} days",
                    push_remote=True,
                )
            print(json.dumps(res))
            return 0

        if args.command == "replay":
            tmp_db = args.state_dir / ".runtime" / "replay_verify.sqlite"
            res = verify_replay_to_day(args.state_dir, args.to_day, bundle, tmp_db)
            if not res["matched"]:
                return 3
            print(json.dumps(res))
            return 0

        if args.command == "export":
            try:
                repo = StateRepository(args.state_dir)
                conn = repo.open()
                manifest = export_public_projection(
                    conn, bundle, args.state_dir, args.out, state_revision=args.state_revision
                )
                conn.close()
                print(json.dumps({"snapshot_id": manifest["snapshot_id"], "day": manifest["day"], "out": str(args.out)}))
                return 0
            except Exception as exc:
                print(json.dumps({"error": "export_failed", "detail": str(exc)}), file=sys.stderr)
                return 6

        if args.command == "benchmark":
            import tempfile
            t0 = time.monotonic()
            with tempfile.TemporaryDirectory() as td:
                sdir = Path(td) / "state"
                repo = StateRepository(sdir)
                conn = repo.create_fresh()
                initialize_world(
                    conn,
                    bundle,
                    seed=args.seed,
                    world_id="bench_world",
                    founders_override=args.population if args.population != bundle.simulation.founders else None,
                )
                summaries = advance_days(conn, bundle, sdir, days=args.days, offline=True, checkpoint_export=False)
                sim_hash = compute_simulation_hash(conn)
                conn.close()
            elapsed = round(time.monotonic() - t0, 3)
            last_m = summaries[-1]["metrics"] if summaries else {}
            print(json.dumps({
                "seed": args.seed,
                "days": args.days,
                "population_requested": args.population,
                "elapsed_seconds": elapsed,
                "final_population": last_m.get("population"),
                "final_food_milli": last_m.get("total_food_milli"),
                "simulation_hash": sim_hash,
            }))
            return 0

        if args.command == "commands" and args.cmd_action == "ingest":
            repo = StateRepository(args.state_dir)
            conn = repo.open()
            recs = ingest_github_issues(conn, bundle, args.repo)
            repo.commit_checkpoint(conn)
            conn.close()
            print(json.dumps({"ingested": len(recs), "receipts": [r.model_dump() for r in recs]}))
            return 0

        if args.command == "recover":
            res = recover_from_checkpoint(args.state_dir, bundle, args.revision)
            print(json.dumps(res))
            return 0

    except InvariantViolation as exc:
        emit_log("invariant_violation", detail=str(exc))
        return 3
    except (
        FileNotFoundError,
        ValueError,
        EOFError,
        gzip.BadGzipFile,
        json.JSONDecodeError,
        sqlite3.DatabaseError,
    ) as exc:
        emit_log("state_error", detail=str(exc))
        return 3
    except CASConflictError as exc:
        emit_log("cas_conflict", detail=str(exc))
        return 4
    except ConfigValidationError as exc:
        emit_log("config_error", detail=str(exc))
        return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
