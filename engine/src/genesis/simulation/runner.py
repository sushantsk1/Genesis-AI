"""Simulation runner for manual advance, UTC slot ticking, and deterministic replay (§3.1, §3.3, §24.5)."""

from __future__ import annotations

import gzip
import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from genesis.bootstrap import SOURCE_SINK_ACCOUNTS, _generate_candidate_map
from genesis.clock import ClockState
from genesis.cognition.budget import QuotaStore, _utc_day_str
from genesis.cognition.nvidia import NvidiaAdapter
from genesis.config import ConfigValidationError, GenesisBundle
from genesis.domain.event import DomainEvent
from genesis.simulation.invariants import assert_invariants
from genesis.simulation.phases import simulate_one_day
from genesis.simulation.reducer import Reducer
from genesis.storage.checkpoint import (
    compute_simulation_hash,
    export_checkpoint,
)
from genesis.storage.sqlite import open_db


def advance_days(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    state_dir: Path,
    days: int,
    offline: bool = True,
    step_while_paused: bool = False,
    command_applier: Any = None,
    checkpoint_export: bool = True,
) -> list[dict[str, Any]]:
    """Advance simulation by N virtual days locally (§17, §24.5)."""
    if bundle.ai.paid_provider_allowed:
        raise ConfigValidationError("paid_provider_allowed must be false (§3, §12.2)")

    world = conn.execute("SELECT * FROM world LIMIT 1").fetchone()
    if world["paused"] and not step_while_paused:
        return []

    adapter: NvidiaAdapter | None = None
    quota_store = QuotaStore(state_dir)
    llm_rem = 0
    strat_rem = 0
    reserved_total = 0
    reserved_ultra = 0
    reserved_day: str | None = None
    now_utc = int(time.time())
    if not offline and bundle.ai.mode == "budgeted":
        reserved_day = _utc_day_str(now_utc)
        llm_rem, strat_rem, _ = quota_store.reserve_block(
            bundle.ai, bundle.ai.max_requests_per_run, now_utc, strategic_requested=1
        )
        reserved_total = llm_rem
        reserved_ultra = strat_rem
        if llm_rem > 0:
            adapter = NvidiaAdapter(bundle.ai, quota_store=quota_store, reserved_utc_day=reserved_day)

    summaries: list[dict[str, Any]] = []
    tile_grid_cache: dict[str, Any] = {}
    start_day = world["day"] + (1 if world["last_seq"] > 0 and conn.execute("SELECT 1 FROM metric_daily WHERE day = ?", (world["day"],)).fetchone() else 0)
    # Day 0 metrics not recorded on init -> day 1 is first simulated day after init day 0
    if world["day"] == 0 and conn.execute("SELECT 1 FROM metric_daily WHERE day = 0").fetchone() is None:
        start_day = 1

    try:
        for offset in range(days):
            cur_day = start_day + offset
            w_cur = conn.execute("SELECT last_completed_slot, pending_slot, days_completed_in_pending_slot, skipped_slots FROM world LIMIT 1").fetchone()
            res = simulate_one_day(
                conn,
                bundle,
                cur_day,
                adapter=adapter,
                llm_budget_remaining=min(llm_rem, 2),
                strategic_budget_remaining=min(strat_rem, 1),
                pending_slot=w_cur["pending_slot"],
                days_in_slot=w_cur["days_completed_in_pending_slot"],
                last_completed_slot=w_cur["last_completed_slot"],
                skipped_slots=w_cur["skipped_slots"],
                command_applier=command_applier if offset == 0 else None,
                tile_grid_cache=tile_grid_cache,
            )
            llm_rem = max(0, llm_rem - res["llm_attempted"])
            summaries.append(res)
    finally:
        if adapter is not None and reserved_total > 0:
            quota_store.forfeit_unused(
                int(time.time()),
                reserved_total,
                adapter.used_attempts,
                reserved_ultra,
                adapter.used_strategic,
                reserved_utc_day=reserved_day,
            )

    if checkpoint_export:
        export_checkpoint(conn, state_dir)
    return summaries


def tick_due_slots(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    state_dir: Path,
    now_utc_seconds: int | None = None,
    deadline_seconds: int | None = None,
    offline: bool = False,
    command_applier: Any = None,
) -> dict[str, Any]:
    """Process due UTC hourly slots (7 virtual days/slot), honoring backlog cap and deadline reserve (§3.1, §25.6)."""
    if bundle.ai.paid_provider_allowed:
        raise ConfigValidationError("paid_provider_allowed must be false (§3, §12.2)")

    t_start = time.monotonic()
    now_utc = int(time.time()) if now_utc_seconds is None else now_utc_seconds
    deadline = bundle.simulation.max_run_seconds if deadline_seconds is None else deadline_seconds
    reserve_s = bundle.simulation.reserve_commit_seconds

    from genesis.operations.commands import apply_admin_pause_resume
    admin_applied = apply_admin_pause_resume(conn, bundle, now_utc)

    world = conn.execute("SELECT * FROM world LIMIT 1").fetchone()
    clock = ClockState(
        world_day=world["day"],
        phase=world["phase"],
        last_completed_slot=world["last_completed_slot"],
        pending_slot=world["pending_slot"],
        days_completed_in_pending_slot=world["days_completed_in_pending_slot"],
        paused=bool(world["paused"]),
        pause_started_at=world["pause_started_at"],
        skipped_slots=world["skipped_slots"],
    )

    slots, excess_skipped = clock.due_slots(
        now_utc,
        slot_seconds=bundle.simulation.slot_seconds,
        max_catchup_slots=bundle.simulation.max_catchup_slots,
        max_slots_per_run=bundle.simulation.max_slots_per_run,
    )
    if not slots:
        if admin_applied > 0:
            export_checkpoint(conn, state_dir)
        return {"slots_processed": 0, "days_processed": 0, "skipped_excess": excess_skipped, "paused": clock.paused, "admin_applied": admin_applied}

    quota_store = QuotaStore(state_dir)
    adapter: NvidiaAdapter | None = None
    llm_rem = 0
    strat_rem = 0
    reserved_total = 0
    reserved_ultra = 0
    reserved_day: str | None = None
    if not offline and bundle.ai.mode == "budgeted":
        reserved_day = _utc_day_str(now_utc)
        llm_rem, strat_rem, _ = quota_store.reserve_block(
            bundle.ai, bundle.ai.max_requests_per_run, now_utc, strategic_requested=1
        )
        reserved_total = llm_rem
        reserved_ultra = strat_rem
        if llm_rem > 0:
            adapter = NvidiaAdapter(bundle.ai, quota_store=quota_store, reserved_utc_day=reserved_day)

    days_per_slot = bundle.simulation.virtual_days_per_slot
    days_done = 0
    slots_done = 0
    cur_skipped = clock.skipped_slots + excess_skipped
    cur_day = world["day"]
    last_slot = clock.last_completed_slot
    tile_grid_cache: dict[str, Any] = {}

    try:
        for slot in slots:
            already_in_slot = clock.days_completed_in_pending_slot if clock.pending_slot == slot else 0
            for d_idx in range(already_in_slot + 1, days_per_slot + 1):
                elapsed = time.monotonic() - t_start
                if deadline - elapsed <= reserve_s:
                    export_checkpoint(conn, state_dir)
                    return {
                        "slots_processed": slots_done,
                        "days_processed": days_done,
                        "partial_slot": slot,
                        "days_in_partial_slot": d_idx - 1,
                        "skipped_excess": excess_skipped,
                        "stopped_near_deadline": True,
                    }
                cur_day += 1
                is_slot_complete = d_idx == days_per_slot
                new_last_slot = slot if is_slot_complete else last_slot
                new_pending = None if is_slot_complete else slot
                new_days_in_slot = 0 if is_slot_complete else d_idx

                # Disable LLM if remaining inference window too tight (§25.6)
                rem_window = deadline - (time.monotonic() - t_start) - reserve_s
                use_adapter = adapter if rem_window >= (bundle.ai.request_timeout_seconds + 10) else None

                res = simulate_one_day(
                    conn,
                    bundle,
                    cur_day,
                    adapter=use_adapter,
                    llm_budget_remaining=min(llm_rem, 2) if use_adapter else 0,
                    strategic_budget_remaining=min(strat_rem, 1) if use_adapter else 0,
                    pending_slot=new_pending,
                    days_in_slot=new_days_in_slot,
                    last_completed_slot=new_last_slot,
                    skipped_slots=cur_skipped,
                    command_applier=command_applier if days_done == 0 else None,
                    tile_grid_cache=tile_grid_cache,
                )
                llm_rem = max(0, llm_rem - res["llm_attempted"])
                days_done += 1
                if is_slot_complete:
                    last_slot = slot
                    slots_done += 1
            clock.days_completed_in_pending_slot = 0
            clock.pending_slot = None
    finally:
        if adapter is not None and reserved_total > 0:
            quota_store.forfeit_unused(
                int(time.time()),
                reserved_total,
                adapter.used_attempts,
                reserved_ultra,
                adapter.used_strategic,
                reserved_utc_day=reserved_day,
            )

    export_checkpoint(conn, state_dir)
    return {
        "slots_processed": slots_done,
        "days_processed": days_done,
        "skipped_excess": excess_skipped,
        "stopped_near_deadline": False,
    }


def verify_replay_to_day(
    state_dir: Path,
    target_day: int,
    bundle: GenesisBundle,
    tmp_db_path: Path,
) -> dict[str, Any]:
    """Replay recorded logged events from event segments up to target_day without re-running policy RNG or LLM (§3.3)."""
    manifest = json.loads((state_dir / "manifest.json").read_text(encoding="utf-8"))
    events_to_apply: list[dict[str, Any]] = []
    for seg in manifest.get("event_segments", []):
        spath = state_dir / seg["path"]
        raw = spath.read_bytes()
        lines = gzip.decompress(raw).decode("utf-8").splitlines()
        for line in lines:
            if not line.strip():
                continue
            ev = json.loads(line)
            if ev["day"] <= target_day:
                events_to_apply.append(ev)

    if not events_to_apply:
        raise ValueError(f"No logged events found up to day {target_day}")

    init_ev = events_to_apply[0]
    if init_ev["type"] != "WORLD_INITIALIZED":
        raise ValueError(f"First event must be WORLD_INITIALIZED, got {init_ev['type']}")
    init_data = json.loads(init_ev["data_json"])
    seed = int(init_data["seed"])
    world_id = init_ev["world_id"]
    scx, scy = int(init_data["center"][0]), int(init_data["center"][1])
    initial_slot = int(init_data.get("initial_slot", 0))

    generated = _generate_candidate_map(bundle, seed)
    if generated is None:
        raise ValueError(f"Failed deterministic terrain generation for seed {seed}")
    tile_rows, _ = generated
    ss = bundle.world.starting_settlement
    farm_offsets = [
        (-3, -2), (-2, -2), (-1, -2), (0, -2), (1, -2), (2, -2),
        (3, -2), (-3, 2), (-2, 2), (-1, 2), (0, 2), (1, 2),
    ]
    farm_coords = {(scx + ox, scy + oy) for ox, oy in farm_offsets[: ss.farm_plots]}
    for t in tile_rows:
        if (t["x"], t["y"]) in farm_coords:
            t["biome"] = "grass"
            t["passable"] = True
            t["fertility_milli"] = max(t["fertility_milli"], 800)

    if tmp_db_path.exists():
        tmp_db_path.unlink()
    tmp_db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = open_db(tmp_db_path)

    # Identify initial settlement_id from first SETTLEMENT_FOUNDED event
    settlement_id = next(
        (json.loads(e["data_json"])["id"] for e in events_to_apply if e["type"] == "SETTLEMENT_FOUNDED"),
        "s_000001",
    )
    reducer = Reducer()
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(
            """INSERT INTO world(
                id, seed, day, phase, schema_version, rules_version, config_hash, status, epoch_id,
                last_completed_slot, pending_slot, days_completed_in_pending_slot, paused, pause_started_at,
                skipped_slots, next_ids_json, last_seq, terrain_version, weather_pattern,
                temperature_c_tenths, global_moisture_milli, drought_streak_days, flood_streak_days,
                wildlife_stock, wildlife_capacity, pollution_milli
            ) VALUES (?, ?, 0, 'DAWN', ?, ?, ?, 'running', 1, ?, NULL, 0, 0, NULL, 0, '{}', 0, 1, 'clear', 180, 620, 0, 0, 60, 100, 0)""",
            (world_id, seed, bundle.simulation.schema_version, bundle.simulation.rules_version, bundle.config_hash, initial_slot),
        )
        conn.execute(
            "INSERT INTO world_epoch(id, world_id, previous_hash, first_seq, last_seq, archive_hash, status) VALUES (1, ?, '', 1, 0, '', 'active')",
            (world_id,),
        )
        conn.execute(
            "INSERT INTO content_registry_version(config_hash, content_hash, rules_version, recorded_day) VALUES (?, ?, ?, 0)",
            (bundle.config_hash, bundle.content.content_hash, bundle.simulation.rules_version),
        )
        conn.executemany(
            """INSERT INTO tile(
                x, y, biome, elevation, fertility_milli, moisture_milli,
                wood_stock_milli, stone_stock_milli, iron_ore_stock_milli, gold_ore_stock_milli,
                water_stock_milli, replant_days_remaining, owner_id, settlement_id, passable, has_road, has_bridge
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, NULL, ?, ?, 0, 0)""",
            [
                (
                    t["x"], t["y"], t["biome"], t["elevation"], t["fertility_milli"], t["moisture_milli"],
                    t["wood_stock_milli"], t["stone_stock_milli"], t["iron_ore_stock_milli"], t["gold_ore_stock_milli"],
                    t["water_stock_milli"],
                    settlement_id if abs(t["x"] - scx) <= 10 and abs(t["y"] - scy) <= 10 else None,
                    1 if t["passable"] else 0,
                )
                for t in tile_rows
            ],
        )
        for acct_id, otype, oid, kind in SOURCE_SINK_ACCOUNTS:
            conn.execute(
                "INSERT INTO account(id, owner_type, owner_id, kind, capacity_limits_json) VALUES (?, ?, ?, ?, '{}')",
                (acct_id, otype, oid, kind),
            )
        for ev in events_to_apply:
            de = DomainEvent(
                id=ev["id"],
                seq=ev["seq"],
                world_id=ev["world_id"],
                epoch_id=ev["epoch_id"],
                day=ev["day"],
                phase=ev["phase"],
                type=ev["type"],
                actor_id=ev.get("actor_id"),
                target_ids=json.loads(ev["target_ids_json"]),
                tile=tuple(json.loads(ev["tile_json"])) if ev.get("tile_json") else None,
                cause_ids=json.loads(ev["cause_ids_json"]),
                root_id=ev["root_id"],
                batch_id=ev.get("batch_id"),
                batch_order=ev.get("batch_order", 0),
                visibility=ev.get("visibility", "public"),
                data=json.loads(ev["data_json"]),
                rules_version=ev["rules_version"],
                schema_version=ev["schema_version"],
                created_at_utc=ev.get("created_at_utc", ""),
            )
            reducer.apply(conn, de)
        assert_invariants(conn, bundle)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        conn.close()
        raise

    world_day = conn.execute("SELECT day FROM world LIMIT 1").fetchone()["day"]
    sim_hash = compute_simulation_hash(conn)
    conn.close()

    matched = (sim_hash == manifest["simulation_hash"]) if target_day >= manifest["world_day"] else True
    return {
        "world_day": world_day,
        "target_day": target_day,
        "events_replayed": len(events_to_apply),
        "simulation_hash": sim_hash,
        "manifest_hash": manifest["simulation_hash"],
        "matched": matched,
    }
