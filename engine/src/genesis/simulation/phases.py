"""Daily 4-phase orchestration (`DAWN`, `WORK`, `SOCIAL`, `NIGHT`) (§3.2, §24.3)."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from typing import Any

from genesis.cognition.budget import select_citizens_for_llm
from genesis.cognition.graph import build_decision_graph
from genesis.cognition.nvidia import NvidiaAdapter
from genesis.cognition.perception import build_phase_context, build_world_view, generate_candidates
from genesis.cognition.planner import step_daily_plans_and_goals
from genesis.cognition.utility import choose_utility_intent
from genesis.config import GenesisBundle
from genesis.domain.action import CandidateAction, Intent, PlanCandidate
from genesis.domain.event import DomainEvent
from genesis.ids import IdAllocator
from genesis.rng import RandomStream
from genesis.simulation.event_queue import fetch_due_scheduled_events
from genesis.simulation.invariants import assert_invariants
from genesis.simulation.reducer import Reducer
from genesis.simulation.resolver import execute_intent
from genesis.systems.conflict import step_daily_conflicts
from genesis.systems.demography import step_daily_demography
from genesis.systems.diplomacy import step_daily_diplomacy
from genesis.systems.economy import clear_markets_and_expire, compute_daily_metrics
from genesis.systems.environment import step_daily_environment
from genesis.systems.needs import (
    advance_phase_needs,
    fulfill_daily_rations_and_sleep,
    step_nightly_biology_and_emotions,
)
from genesis.systems.politics import tally_due_proposals
from genesis.systems.technology import update_daily_power_grid


def _make_emitter(
    conn: sqlite3.Connection,
    reducer: Reducer,
    ids: IdAllocator,
    bundle: GenesisBundle,
    world_id: str,
    epoch_id: int,
    day: int,
    phase: str,
):
    seq_state = {"seq": conn.execute("SELECT last_seq FROM world WHERE id = ?", (world_id,)).fetchone()["last_seq"]}

    def emit(
        ev_type: str,
        data: dict[str, Any],
        actor_id: str | None = None,
        target_ids: list[str] | None = None,
        tile: tuple[int, int] | None = None,
        cause_ids: list[str] | None = None,
        root_id: str | None = None,
        batch_id: str | None = None,
        ev_id: str | None = None,
        visibility: str = "public",
    ) -> str:
        eid = ev_id or ids.next_id("event")
        seq_state["seq"] += 1
        ev = DomainEvent(
            id=eid,
            seq=seq_state["seq"],
            world_id=world_id,
            epoch_id=epoch_id,
            day=day,
            phase=phase,  # type: ignore[arg-type]
            type=ev_type,
            actor_id=actor_id,
            target_ids=target_ids or [],
            tile=tile,
            cause_ids=cause_ids or [],
            root_id=root_id or eid,
            batch_id=batch_id,
            visibility=visibility,  # type: ignore[arg-type]
            data=data,
            rules_version=bundle.simulation.rules_version,
            schema_version=bundle.simulation.schema_version,
            created_at_utc="",
        )
        reducer.apply(conn, ev)
        return eid

    return emit


def _load_tile_grid(conn: sqlite3.Connection) -> dict[tuple[int, int], tuple[str, bool, bool, bool]]:
    return {
        (r["x"], r["y"]): (r["biome"], bool(r["has_road"]), bool(r["has_bridge"]), bool(r["passable"]))
        for r in conn.execute("SELECT x, y, biome, has_road, has_bridge, passable FROM tile").fetchall()
    }


def _collect_phase_decisions(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    world_seed: int,
    day: int,
    phase: str,
    llm_citizen_ids: set[str],
    adapter: NvidiaAdapter | None,
    use_strategic_for: set[str],
) -> list[tuple[int, str, Intent, list[PlanCandidate]]]:
    """Gather read-only perception snapshots & decide intents before deterministic resolution."""
    phase_ctx = build_phase_context(conn, bundle, day)
    living = phase_ctx["living"]
    if not living:
        return []

    rng_init = RandomStream(world_seed, day, phase, "initiative", "world", "order")

    # Fast synchronous path when no LLM calls are scheduled this phase
    if not llm_citizen_ids or adapter is None:
        results: list[tuple[int, str, Intent, list[PlanCandidate]]] = []
        for c in living:
            view = build_world_view(conn, bundle, c["id"], day, phase, phase_ctx=phase_ctx)
            cands, pcands = generate_candidates(conn, bundle, view, phase_ctx=phase_ctx)
            init_score = rng_init.rand_bp()
            prefs = json.loads(c["action_preferences_json"])
            intent = choose_utility_intent(view, cands, pcands, prefs, world_seed, bundle, mode="utility")
            chosen_c = next((x for x in cands if x.candidate_id == intent.candidate_id), cands[0])
            prio = {"emergency": 0, "commitment": 1, "normal": 2, "leisure": 3}[chosen_c.priority_class]
            results.append((prio * 100000 + init_score, c["id"], intent, pcands))
        results.sort(key=lambda item: (item[0], item[1]))
        return results

    graph = build_decision_graph(bundle, adapter=adapter)
    inputs: list[tuple[dict[str, Any], Any, list[CandidateAction], list[PlanCandidate], int]] = []
    for c in living:
        view = build_world_view(conn, bundle, c["id"], day, phase, phase_ctx=phase_ctx)
        cands, pcands = generate_candidates(conn, bundle, view, phase_ctx=phase_ctx)
        init_score = rng_init.rand_bp()
        inputs.append((c, view, cands, pcands, init_score))

    async def _run_all() -> list[tuple[int, str, Intent, list[PlanCandidate]]]:
        tasks = []
        meta = []
        for c, view, cands, pcands, init_score in inputs:
            prefs = json.loads(c["action_preferences_json"])
            use_llm = c["id"] in llm_citizen_ids
            state = {
                "view": view,
                "candidates": cands,
                "plan_candidates": pcands,
                "action_prefs": prefs,
                "world_seed": world_seed,
                "use_llm": use_llm,
                "use_strategic": c["id"] in use_strategic_for,
                "selected_intent": None,
                "mode": "utility",
                "error": None,
            }
            tasks.append(graph.ainvoke(state))
            meta.append((c["id"], cands, pcands, init_score))
        outputs = await asyncio.gather(*tasks)

        results: list[tuple[int, str, Intent, list[PlanCandidate]]] = []
        for (cid, cands, pcands, init_score), out in zip(meta, outputs, strict=True):
            intent: Intent = out["selected_intent"]
            chosen_c = next((x for x in cands if x.candidate_id == intent.candidate_id), cands[0])
            prio = {"emergency": 0, "commitment": 1, "normal": 2, "leisure": 3}[chosen_c.priority_class]
            results.append((prio * 100000 + init_score, cid, intent, pcands))
        return results

    decisions = asyncio.run(_run_all())
    decisions.sort(key=lambda item: (item[0], item[1]))
    return decisions


def simulate_one_day(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    day: int,
    adapter: NvidiaAdapter | None = None,
    llm_budget_remaining: int = 0,
    strategic_budget_remaining: int = 0,
    pending_slot: int | None = None,
    days_in_slot: int = 0,
    last_completed_slot: int = 0,
    skipped_slots: int = 0,
    command_applier: Any = None,
    tile_grid_cache: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute one full virtual day (DAWN, WORK, SOCIAL, NIGHT) inside a single BEGIN IMMEDIATE transaction."""
    world = conn.execute("SELECT * FROM world LIMIT 1").fetchone()
    world_id = world["id"]
    epoch_id = world["epoch_id"]
    ids = IdAllocator.from_dict(json.loads(world["next_ids_json"]))
    reducer = Reducer()

    # Pre-select citizens eligible for LLM during WORK/SOCIAL if budget > 0
    llm_targets: set[str] = set()
    strategic_targets: set[str] = set()
    if llm_budget_remaining > 0 and adapter is not None:
        chosen_list = select_citizens_for_llm(conn, day, llm_budget_remaining)
        llm_targets = set(chosen_list)
        if strategic_budget_remaining > 0 and chosen_list:
            strategic_targets = set(chosen_list[:strategic_budget_remaining])

    if tile_grid_cache is not None:
        if tile_grid_cache.get("terrain_version") != world["terrain_version"]:
            tile_grid_cache["terrain_version"] = world["terrain_version"]
            tile_grid_cache["grid"] = _load_tile_grid(conn)
        tile_grid = tile_grid_cache["grid"]
    else:
        tile_grid = _load_tile_grid(conn)
    actions_ok = 0
    actions_rejected = 0

    conn.execute("BEGIN IMMEDIATE")
    try:
        def _run_phase_actions(
            phase_name: str,
            emit_fn: Any,
            phase_root: str,
            p_llm_targets: set[str],
            p_adapter: NvidiaAdapter | None,
            p_strat_targets: set[str],
        ) -> tuple[int, int]:
            ok_cnt = 0
            rej_cnt = 0
            routine_batch: dict[str, Any] = {"rest_updates": [], "pref_updates": [], "counts": {}}
            for _, _, intent, pcands in _collect_phase_decisions(
                conn, bundle, world["seed"], day, phase_name, p_llm_targets, p_adapter, p_strat_targets
            ):
                if execute_intent(conn, bundle, intent, pcands, emit_fn, ids, phase_root, tile_grid, routine_batch=routine_batch):
                    ok_cnt += 1
                else:
                    rej_cnt += 1
            if routine_batch["rest_updates"]:
                emit_fn(
                    "ROUTINE_ACTIONS_BATCH",
                    {"rest_updates": routine_batch["rest_updates"], "counts": routine_batch["counts"]},
                    cause_ids=[phase_root],
                    root_id=phase_root,
                )
            if routine_batch["pref_updates"]:
                emit_fn(
                    "ACTION_PREFERENCE_BATCH_UPDATED",
                    {"updates": routine_batch["pref_updates"]},
                    cause_ids=[phase_root],
                    root_id=phase_root,
                )
            return ok_cnt, rej_cnt

        # ---------------- DAWN ----------------
        emit_dawn = _make_emitter(conn, reducer, ids, bundle, world_id, epoch_id, day, "DAWN")
        dawn_root = ids.next_id("event")
        emit_dawn("WORLD_CLOCK_UPDATED", {
            "day": day, "phase": "DAWN", "last_completed_slot": last_completed_slot,
            "pending_slot": pending_slot, "days_completed_in_pending_slot": days_in_slot,
            "skipped_slots": skipped_slots, "status": world["status"],
        }, ev_id=dawn_root)

        if command_applier is not None:
            command_applier(conn, bundle, day, emit_dawn, ids, dawn_root)

        # Apply due scheduled events
        for se in fetch_due_scheduled_events(conn, day, "DAWN"):
            emit_dawn("SCHEDULED_EVENT_APPLIED", {"scheduled_event_id": se.id}, cause_ids=[dawn_root], root_id=dawn_root)

        step_daily_environment(conn, bundle, day, emit_dawn, ids, dawn_root)
        fulfill_daily_rations_and_sleep(conn, bundle, day, "DAWN", emit_dawn, ids, dawn_root)
        d_ok, d_rej = _run_phase_actions("DAWN", emit_dawn, dawn_root, set(), None, set())
        actions_ok += d_ok
        actions_rejected += d_rej

        # ---------------- WORK ----------------
        emit_work = _make_emitter(conn, reducer, ids, bundle, world_id, epoch_id, day, "WORK")
        work_root = ids.next_id("event")
        emit_work("WORLD_CLOCK_UPDATED", {
            "day": day, "phase": "WORK", "last_completed_slot": last_completed_slot,
            "pending_slot": pending_slot, "days_completed_in_pending_slot": days_in_slot,
            "skipped_slots": skipped_slots, "status": world["status"],
        }, ev_id=work_root)
        advance_phase_needs(conn, bundle, day, "WORK", emit_work, work_root)
        w_ok, w_rej = _run_phase_actions("WORK", emit_work, work_root, llm_targets, adapter, strategic_targets)
        actions_ok += w_ok
        actions_rejected += w_rej
        clear_markets_and_expire(conn, bundle, day, emit_work, ids, work_root)

        # ---------------- SOCIAL ----------------
        emit_soc = _make_emitter(conn, reducer, ids, bundle, world_id, epoch_id, day, "SOCIAL")
        soc_root = ids.next_id("event")
        emit_soc("WORLD_CLOCK_UPDATED", {
            "day": day, "phase": "SOCIAL", "last_completed_slot": last_completed_slot,
            "pending_slot": pending_slot, "days_completed_in_pending_slot": days_in_slot,
            "skipped_slots": skipped_slots, "status": world["status"],
        }, ev_id=soc_root)
        advance_phase_needs(conn, bundle, day, "SOCIAL", emit_soc, soc_root)
        s_ok, s_rej = _run_phase_actions("SOCIAL", emit_soc, soc_root, set(), None, set())
        actions_ok += s_ok
        actions_rejected += s_rej
        tally_due_proposals(conn, bundle, day, emit_soc, ids, soc_root)
        clear_markets_and_expire(conn, bundle, day, emit_soc, ids, soc_root)

        # ---------------- NIGHT ----------------
        emit_night = _make_emitter(conn, reducer, ids, bundle, world_id, epoch_id, day, "NIGHT")
        night_root = ids.next_id("event")
        emit_night("WORLD_CLOCK_UPDATED", {
            "day": day, "phase": "NIGHT", "last_completed_slot": last_completed_slot,
            "pending_slot": pending_slot, "days_completed_in_pending_slot": days_in_slot,
            "skipped_slots": skipped_slots, "status": world["status"],
        }, ev_id=night_root)
        advance_phase_needs(conn, bundle, day, "NIGHT", emit_night, night_root)
        fulfill_daily_rations_and_sleep(conn, bundle, day, "NIGHT", emit_night, ids, night_root)
        step_nightly_biology_and_emotions(conn, bundle, day, emit_night, ids, night_root)
        step_daily_demography(conn, bundle, day, emit_night, ids, night_root)
        step_daily_plans_and_goals(conn, bundle, day, emit_night, ids, night_root)
        update_daily_power_grid(conn, bundle, day, emit_night, ids, night_root)
        step_daily_diplomacy(conn, day, emit_night, night_root)
        step_daily_conflicts(conn, day, emit_night, ids, night_root)

        metrics = compute_daily_metrics(conn, day)
        new_status = "extinct" if metrics["population"] == 0 else ("paused" if world["paused"] else "running")
        if new_status != world["status"]:
            emit_night("WORLD_STATUS_CHANGED", {"status": new_status}, cause_ids=[night_root], root_id=night_root)

        metrics_ev_id = ids.next_id("event")
        emit_night(
            "DAILY_METRICS_RECORDED",
            {"metrics": metrics, "next_ids": ids.to_dict()},
            cause_ids=[night_root],
            root_id=night_root,
            ev_id=metrics_ev_id,
        )

        assert_invariants(conn, bundle)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise

    return {
        "day": day,
        "population": metrics["population"],
        "actions_ok": actions_ok,
        "actions_rejected": actions_rejected,
        "llm_attempted": len(llm_targets),
        "metrics": metrics,
    }
