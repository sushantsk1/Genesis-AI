"""Action validation and deterministic side-effect-free resolution -> Reducer events (§6, §6.1, §24.3)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from genesis.cognition.memory import add_memory_with_compaction, compute_salience_milli
from genesis.cognition.nvidia import sanitize_public_text
from genesis.cognition.planner import activate_selected_plan
from genesis.cognition.utility import update_ema_preference
from genesis.config import GenesisBundle
from genesis.domain.action import Intent, PlanCandidate, ValidationResult
from genesis.ids import IdAllocator
from genesis.rng import RandomStream
from genesis.systems.construction import is_tile_buildable, salvage_demolish
from genesis.systems.culture import hold_cultural_festival
from genesis.systems.demography import check_plan_child_eligible, update_relationship_edge
from genesis.systems.economy import ceil_escrow_cents, get_balance
from genesis.systems.education import (
    award_skill_xp,
    has_operational_knowledge,
    transfer_knowledge_lesson,
)
from genesis.systems.justice import adjudicate_case
from genesis.systems.movement import find_path, step_along_path
from genesis.systems.needs import citizen_age_years, ration_amounts_milli
from genesis.systems.social import record_claim_and_observation
from genesis.systems.technology import can_research_tech


def _local_store_accounts(conn: sqlite3.Connection, c: sqlite3.Row) -> list[str]:
    accts = [c["account_id"]]
    if c["household_id"]:
        hh = conn.execute("SELECT shared_account_id FROM household WHERE id = ?", (c["household_id"],)).fetchone()
        if hh:
            accts.append(hh["shared_account_id"])
    if c["settlement_id"]:
        for st in conn.execute(
            """SELECT inventory_account_id FROM structure
               WHERE settlement_id = ? AND status = 'active' AND inventory_account_id IS NOT NULL
               AND kind IN ('granary', 'communal_store', 'well')
               ORDER BY CASE kind WHEN 'granary' THEN 1 WHEN 'communal_store' THEN 2 ELSE 3 END, id""",
            (c["settlement_id"],),
        ).fetchall():
            accts.append(st["inventory_account_id"])
        srow = conn.execute("SELECT public_account_id FROM settlement WHERE id = ?", (c["settlement_id"],)).fetchone()
        if srow:
            accts.append(srow["public_account_id"])
    return accts


def _withdraw_from_authorized(
    conn: sqlite3.Connection,
    accts: list[str],
    res: str,
    needed: int,
) -> list[tuple[str, int]]:
    plan: list[tuple[str, int]] = []
    rem = needed
    for a in accts:
        avail = get_balance(conn, a, res)
        if avail > 0:
            take = min(rem, avail)
            plan.append((a, take))
            rem -= take
            if rem == 0:
                return plan
    return []


def _best_store_credit_account(conn: sqlite3.Connection, c: sqlite3.Row, res: str) -> str:
    """Credit harvested food to granary/communal store if settlement has space, else settlement public store or citizen account."""
    if res == "food" and c["settlement_id"]:
        for st in conn.execute(
            """SELECT s.inventory_account_id, s.capacity FROM structure s
               WHERE s.settlement_id = ? AND s.kind IN ('granary', 'communal_store') AND s.status = 'active'
               AND s.inventory_account_id IS NOT NULL
               ORDER BY CASE s.kind WHEN 'granary' THEN 1 ELSE 2 END, s.id""",
            (c["settlement_id"],),
        ).fetchall():
            cur = get_balance(conn, st["inventory_account_id"], "food")
            if cur < st["capacity"] * 1000:
                return st["inventory_account_id"]
        srow = conn.execute("SELECT public_account_id FROM settlement WHERE id = ?", (c["settlement_id"],)).fetchone()
        if srow:
            return srow["public_account_id"]
    if res == "seed" and c["settlement_id"]:
        srow = conn.execute("SELECT public_account_id FROM settlement WHERE id = ?", (c["settlement_id"],)).fetchone()
        if srow:
            return srow["public_account_id"]
    return c["account_id"]


def validate_intent(conn: sqlite3.Connection, bundle: GenesisBundle, intent: Intent) -> ValidationResult:
    c = conn.execute("SELECT * FROM citizen WHERE id = ?", (intent.actor_id,)).fetchone()
    if c is None or c["status"] == "dead":
        return ValidationResult(ok=False, reason_code="actor_dead")
    if c["status"] == "detained" and intent.action_type != "REST":
        return ValidationResult(ok=False, reason_code="actor_detained")
    age = citizen_age_years(c["birth_day"], intent.day)
    if age < 6 and intent.action_type not in ("REST", "LEISURE"):
        return ValidationResult(ok=False, reason_code="child_under_6_restricted")
    if age < 18 and intent.action_type in (
        "COURT", "PARTNER", "PROPOSE_PARTNERSHIP", "PLAN_CHILD", "DECLARE_CONFLICT",
        "THEFT", "VOTE", "PROPOSE_LAW", "ADJUDICATE", "APPEAL", "PROPOSE_TREATY", "ACCEPT_TREATY",
    ):
        return ValidationResult(ok=False, reason_code="minor_restricted")
    return ValidationResult(ok=True)


def execute_intent(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    intent: Intent,
    plan_candidates: list[PlanCandidate],
    emit_fn: Any,
    ids: IdAllocator,
    root_ev_id: str,
    tile_grid: dict[tuple[int, int], tuple[str, bool, bool, bool]],
    routine_batch: dict[str, Any] | None = None,
) -> bool:
    """Validate against live state, resolve atomically via Reducer, update preferences/memory."""
    world = conn.execute("SELECT * FROM world LIMIT 1").fetchone()
    c = conn.execute("SELECT * FROM citizen WHERE id = ?", (intent.actor_id,)).fetchone()
    if c is None or c["status"] == "dead":
        return False

    llm_day = intent.day if intent.decision_mode in ("llm_primary", "llm_strategic") else None
    llm_attempt_day = intent.day if intent.decision_mode in ("llm_primary", "llm_strategic", "fallback") else None

    # Fast compact batch path for routine utility REST when running inside daily phase loop
    if (
        routine_batch is not None
        and intent.action_type == "REST"
        and intent.decision_mode == "utility"
        and not intent.plan_candidate_id
        and c["status"] == "alive"
    ):
        new_fat = max(0, c["fatigue_milli"] - 250)
        prefs = json.loads(c["action_preferences_json"])
        recent = json.loads(c["recent_action_families_json"])
        fails = json.loads(c["failed_action_counts_json"])
        fails["REST"] = 0
        new_prefs = update_ema_preference(prefs, "rest", 550)
        recent = (recent + ["rest"])[-8:]
        routine_batch["rest_updates"].append([c["id"], intent.candidate_id, new_fat])
        routine_batch["pref_updates"].append([c["id"], new_prefs, recent, fails, intent.decision_mode, llm_day, llm_attempt_day])
        routine_batch["counts"]["REST"] = routine_batch["counts"].get("REST", 0) + 1
        return True

    batch_id = ids.next_id("batch")
    proposed_ev_id = emit_fn(
        "INTENT_PROPOSED",
        {
            "candidate_id": intent.candidate_id,
            "action_type": intent.action_type,
            "params": intent.params,
            "decision_mode": intent.decision_mode,
            "rationale": intent.rationale,
        },
        actor_id=intent.actor_id,
        cause_ids=[root_ev_id],
        root_id=root_ev_id,
        batch_id=batch_id,
    )

    v = validate_intent(conn, bundle, intent)
    if not v.ok:
        _record_rejection(conn, c, intent, v.reason_code, emit_fn, proposed_ev_id, root_ev_id, batch_id, routine_batch=routine_batch)
        return False

    ok, reason, reward, skill_xp_pair = _execute_action_body(
        conn, bundle, c, intent, emit_fn, ids, proposed_ev_id, root_ev_id, batch_id, tile_grid, world
    )

    prefs = json.loads(c["action_preferences_json"])
    recent = json.loads(c["recent_action_families_json"])
    fails = json.loads(c["failed_action_counts_json"])

    if ok:
        emit_fn(
            "ACTION_SUCCEEDED",
            {"action_type": intent.action_type, "candidate_id": intent.candidate_id, "detail": reason},
            actor_id=c["id"],
            cause_ids=[proposed_ev_id],
            root_id=root_ev_id,
            batch_id=batch_id,
        )
        if skill_xp_pair:
            award_skill_xp(conn, c["id"], skill_xp_pair[0], skill_xp_pair[1], emit_fn, [proposed_ev_id], root_ev_id)
        if intent.plan_candidate_id:
            activate_selected_plan(conn, ids, intent, plan_candidates, proposed_ev_id, intent.day, emit_fn, [proposed_ev_id], root_ev_id)
        fails[intent.action_type] = 0
        new_prefs = update_ema_preference(prefs, intent.action_type.lower(), reward)
        recent = (recent + [intent.action_type.lower()])[-8:]
        # Add concise episodic memory for significant actions
        if intent.action_type in ("HARVEST", "CRAFT", "START_BUILD", "WORK_BUILD", "OFFER_TRADE", "PLAN_CHILD", "RESEARCH", "FOUND_SETTLEMENT", "PROPOSE_INSTITUTION", "LAW_ENACTED", "THEFT", "REPLY_CREATOR", "CARAVAN", "BARTER"):
            sal = compute_salience_milli(500, 600, 700, 300)
            add_memory_with_compaction(
                conn, ids, c["id"], "episodic", [proposed_ev_id], sal,
                [intent.action_type.lower()], f"Completed {intent.action_type}: {reason}",
                emit_fn, [proposed_ev_id], root_ev_id,
            )
    else:
        _record_rejection(conn, c, intent, reason, emit_fn, proposed_ev_id, root_ev_id, batch_id, routine_batch=routine_batch)
        return False

    if routine_batch is not None:
        routine_batch["pref_updates"].append([c["id"], new_prefs, recent, fails, intent.decision_mode, llm_day, llm_attempt_day])
    else:
        emit_fn(
            "ACTION_PREFERENCE_UPDATED",
            {
                "citizen_id": c["id"],
                "action_preferences": new_prefs,
                "recent_action_families": recent,
                "failed_action_counts": fails,
                "decision_mode": intent.decision_mode,
                "last_llm_day": llm_day,
                "last_llm_attempt_day": llm_attempt_day,
            },
            actor_id=c["id"],
            cause_ids=[proposed_ev_id],
            root_id=root_ev_id,
            batch_id=batch_id,
        )

    return True


def _record_rejection(
    conn: sqlite3.Connection,
    c: sqlite3.Row,
    intent: Intent,
    reason: str,
    emit_fn: Any,
    proposed_ev_id: str,
    root_ev_id: str,
    batch_id: str,
    routine_batch: dict[str, Any] | None = None,
) -> None:
    emit_fn(
        "ACTION_REJECTED",
        {"action_type": intent.action_type, "candidate_id": intent.candidate_id, "reason": reason},
        actor_id=c["id"],
        cause_ids=[proposed_ev_id],
        root_id=root_ev_id,
        batch_id=batch_id,
    )
    prefs = json.loads(c["action_preferences_json"])
    recent = json.loads(c["recent_action_families_json"])
    fails = json.loads(c["failed_action_counts_json"])
    fails[intent.action_type] = fails.get(intent.action_type, 0)
    # Only count non-contention structural failures toward temporary blocklist (§25.3)
    if reason not in ("crop_not_ready", "plot_occupied", "already_tended_today", "crop_not_tendable", "target_unreachable"):
        fails[intent.action_type] = fails[intent.action_type] + 1
    new_prefs = update_ema_preference(prefs, intent.action_type.lower(), 200)
    llm_day = intent.day if intent.decision_mode in ("llm_primary", "llm_strategic") else None
    llm_attempt_day = intent.day if intent.decision_mode in ("llm_primary", "llm_strategic", "fallback") else None
    if routine_batch is not None:
        routine_batch["pref_updates"].append([c["id"], new_prefs, recent, fails, intent.decision_mode, llm_day, llm_attempt_day])
    else:
        emit_fn(
            "ACTION_PREFERENCE_UPDATED",
            {
                "citizen_id": c["id"],
                "action_preferences": new_prefs,
                "recent_action_families": recent,
                "failed_action_counts": fails,
                "decision_mode": intent.decision_mode,
                "last_llm_day": llm_day,
                "last_llm_attempt_day": llm_attempt_day,
            },
            actor_id=c["id"],
            cause_ids=[proposed_ev_id],
            root_id=root_ev_id,
            batch_id=batch_id,
        )


def _execute_action_body(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    c: sqlite3.Row,
    intent: Intent,
    emit_fn: Any,
    ids: IdAllocator,
    cause_id: str,
    root_id: str,
    batch_id: str,
    tile_grid: dict[tuple[int, int], tuple[str, bool, bool, bool]],
    world: sqlite3.Row,
) -> tuple[bool, str, int, tuple[str, int] | None]:
    at = intent.action_type
    p = intent.params
    cid = c["id"]
    day = intent.day
    rng = RandomStream(world["seed"], day, intent.phase, "action", cid, at)

    if at in ("REST", "SLEEP"):
        new_fat = max(0, c["fatigue_milli"] - 250)
        emit_fn(
            "CITIZEN_NEEDS_UPDATED",
            {
                "citizen_id": cid, "hunger_milli": c["hunger_milli"], "thirst_milli": c["thirst_milli"],
                "fatigue_milli": new_fat, "safety_deficit_milli": c["safety_deficit_milli"],
                "social_deficit_milli": c["social_deficit_milli"], "health_milli": c["health_milli"],
                "life_satisfaction_milli": c["life_satisfaction_milli"],
                "illness_days_remaining": c["illness_days_remaining"], "illness_daily_damage_milli": c["illness_daily_damage_milli"],
            },
            actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id,
        )
        return True, "rested", 550, None

    if at in ("EAT", "DRINK", "RESERVE_SERVICE"):
        res = "food" if at == "EAT" else "water"
        age = citizen_age_years(c["birth_day"], day)
        max_f, max_w = ration_amounts_milli(age, bundle)
        cap = max_f if res == "food" else max_w
        rrow = conn.execute("SELECT * FROM ration_service WHERE citizen_id = ? AND day = ?", (cid, day)).fetchone()
        already = (rrow["food_consumed_milli"] if rrow else 0) if res == "food" else (rrow["water_consumed_milli"] if rrow else 0)
        rem = cap - already
        if rem <= 0:
            return False, "daily_ration_already_consumed", 200, None
        accts = _local_store_accounts(conn, c)
        wplan = _withdraw_from_authorized(conn, accts, res, min(rem, cap))
        if not wplan:
            return False, f"no_{res}_in_authorized_stock", 200, None
        taken = sum(q for _, q in wplan)
        for acct, q in wplan:
            emit_fn("LEDGER_TRANSFER", {
                "ledger_id": ids.next_id("ledger"), "debit_account": acct, "credit_account": "sink_consumption",
                "resource_id": res, "quantity": q, "reason": f"action_{at.lower()}",
            }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        relief = (bundle.balance["needs"]["food_ration_relief_milli"] * taken) // cap if res == "food" else (bundle.balance["needs"]["water_ration_relief_milli"] * taken) // cap
        new_h = max(0, c["hunger_milli"] - relief) if res == "food" else c["hunger_milli"]
        new_t = max(0, c["thirst_milli"] - relief) if res == "water" else c["thirst_milli"]
        emit_fn("CITIZEN_RATION_CONSUMED", {
            "citizen_id": cid, "food_milli": taken if res == "food" else 0, "water_milli": taken if res == "water" else 0,
            "hunger_milli": new_h, "thirst_milli": new_t,
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, f"consumed_{res}", 800, None

    if at in ("MOVE", "EXPLORE"):
        tx, ty = int(p["to_x"]), int(p["to_y"])
        path = find_path(conn, (c["x"], c["y"]), (tx, ty), max_nodes=bundle.simulation.max_path_search_nodes, terrain_version=world["terrain_version"], tile_grid=tile_grid)
        if not path or len(path) < 2:
            return False, "unreachable_tile", 200, None
        new_pos, spent = step_along_path(path, tile_grid, movement_budget=4)
        new_fat = min(1000, c["fatigue_milli"] + bundle.balance["needs"]["move_fatigue_milli"])
        emit_fn("CITIZEN_MOVED", {"from_x": c["x"], "from_y": c["y"], "to_x": new_pos[0], "to_y": new_pos[1], "cost": spent, "fatigue_milli": new_fat}, actor_id=cid, tile=new_pos, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, f"moved_to_{new_pos[0]}_{new_pos[1]}", 600, ("exploration", 10 if at == "EXPLORE" else 4)

    if at == "GATHER":
        tx, ty, res = int(p["x"]), int(p["y"]), str(p["resource"])
        if abs(tx - c["x"]) + abs(ty - c["y"]) > 1:
            return False, "out_of_range", 200, None
        t = conn.execute("SELECT * FROM tile WHERE x = ? AND y = ?", (tx, ty)).fetchone()
        if t is None:
            return False, "invalid_tile", 200, None
        col = {"wood": "wood_stock_milli", "stone": "stone_stock_milli", "iron_ore": "iron_ore_stock_milli", "gold_ore": "gold_ore_stock_milli"}.get(res)
        if col is None:
            return False, "unsupported_gather_resource", 200, None
        avail = t[col]
        if avail < 1000:
            return False, "deposit_depleted", 200, None
        # Tool bonus
        has_tool = get_balance(conn, c["account_id"], "basic_tool") > 0 or get_balance(conn, c["account_id"], "iron_tool") > 0
        yield_milli = min(avail, 3000 if has_tool else 2000)
        new_tile = dict(t)
        new_tile[col] = avail - yield_milli
        if res == "wood" and new_tile[col] == 0:
            new_tile["replant_days_remaining"] = bundle.balance["environment"]["replant_growth_days"]
        emit_fn("TILE_ENVIRONMENT_UPDATED", new_tile, actor_id=cid, tile=(tx, ty), cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        credit = c["account_id"]
        if c["settlement_id"]:
            srow = conn.execute("SELECT public_account_id FROM settlement WHERE id = ?", (c["settlement_id"],)).fetchone()
            if srow and c["job"] in ("gatherer", "laborer"):
                credit = srow["public_account_id"]
        emit_fn("LEDGER_TRANSFER", {
            "ledger_id": ids.next_id("ledger"), "debit_account": "src_growth", "credit_account": credit,
            "resource_id": res, "quantity": yield_milli, "reason": f"gather_{res}",
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, f"gathered_{res}", 700, ("exploration", 12)

    if at == "COLLECT_WATER":
        well = conn.execute("SELECT * FROM structure WHERE id = ? AND kind = 'well' AND status = 'active'", (p["well_id"],)).fetchone()
        if well is None or abs(well["x"] - c["x"]) + abs(well["y"] - c["y"]) > 1:
            return False, "well_unreachable", 200, None
        inv = well["inventory_account_id"]
        avail = get_balance(conn, inv, "water") if inv else 0
        if avail < 1000:
            return False, "well_dry", 200, None
        take = min(2000, avail)
        emit_fn("LEDGER_TRANSFER", {
            "ledger_id": ids.next_id("ledger"), "debit_account": inv, "credit_account": c["account_id"],
            "resource_id": "water", "quantity": take, "reason": "collect_water",
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, "collected_water", 680, None

    if at in ("HUNT", "FISH"):
        if world["wildlife_stock"] <= 0:
            return False, "wildlife_extinct", 200, None
        if at == "FISH":
            near_water = any(
                conn.execute("SELECT biome FROM tile WHERE x = ? AND y = ?", (c["x"] + dx, c["y"] + dy)).fetchone()
                and conn.execute("SELECT biome FROM tile WHERE x = ? AND y = ?", (c["x"] + dx, c["y"] + dy)).fetchone()["biome"] in ("river", "lake", "coast")
                for dx, dy in ((0, -1), (1, 0), (0, 1), (-1, 0))
            )
            if not near_water:
                return False, "no_water_adjacent", 200, None
        take_animals = min(world["wildlife_stock"], 1)
        emit_fn("WILDLIFE_UPDATED", {"wildlife_stock": world["wildlife_stock"] - take_animals, "wildlife_capacity": world["wildlife_capacity"]}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        emit_fn("LEDGER_TRANSFER", {
            "ledger_id": ids.next_id("ledger"), "debit_account": "src_growth", "credit_account": c["account_id"],
            "resource_id": "food", "quantity": 3000, "reason": f"wildlife_{at.lower()}",
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, f"{at.lower()}_success", 720, ("exploration", 12)

    if at == "PLANT":
        plot = conn.execute("SELECT * FROM structure WHERE id = ? AND kind = 'farm_plot' AND status = 'active'", (p["plot_id"],)).fetchone()
        if plot is None or abs(plot["x"] - c["x"]) + abs(plot["y"] - c["y"]) > 1:
            return False, "plot_unreachable", 200, None
        active_crop = conn.execute("SELECT 1 FROM crop WHERE plot_id = ? AND status IN ('growing', 'ready')", (plot["id"],)).fetchone()
        if active_crop:
            return False, "plot_occupied", 200, None
        accts = _local_store_accounts(conn, c)
        wplan = _withdraw_from_authorized(conn, accts, "seed", 2000)
        if not wplan:
            return False, "insufficient_seed", 200, None
        for acct, q in wplan:
            emit_fn("LEDGER_TRANSFER", {
                "ledger_id": ids.next_id("ledger"), "debit_account": acct, "credit_account": "sink_conversion",
                "resource_id": "seed", "quantity": q, "reason": "plant_crop",
            }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        t = conn.execute("SELECT fertility_milli, moisture_milli FROM tile WHERE x = ? AND y = ?", (plot["x"], plot["y"])).fetchone()
        emit_fn("CROP_PLANTED", {
            "id": ids.next_id("crop"), "plot_id": plot["id"], "owner_id": cid, "seed_input_milli": 2000,
            "growth_units": 0, "tended_days": 1, "last_tended_day": day,
            "moisture_milli": t["moisture_milli"], "fertility_at_planting_milli": t["fertility_milli"], "status": "growing",
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, "planted_crop", 750, ("farming", 10)

    if at == "FARM":
        crop = conn.execute("SELECT * FROM crop WHERE id = ? AND status = 'growing'", (p["crop_id"],)).fetchone()
        plot = conn.execute("SELECT * FROM structure WHERE id = ?", (p["plot_id"],)).fetchone()
        if crop is None or plot is None or abs(plot["x"] - c["x"]) + abs(plot["y"] - c["y"]) > 1:
            return False, "crop_not_tendable", 200, None
        if crop["last_tended_day"] == day:
            return False, "already_tended_today", 200, None
        new_tend = crop["tended_days"] + 1
        new_status = "ready" if (crop["growth_units"] >= bundle.balance["economy"]["crop_growth_units_required"] and new_tend >= bundle.balance["economy"]["crop_tending_days_required"]) else "growing"
        emit_fn("CROP_PROGRESSED", {
            "crop_id": crop["id"], "growth_units": crop["growth_units"], "tended_days": new_tend,
            "last_tended_day": day, "moisture_milli": crop["moisture_milli"], "damage_milli": crop["damage_milli"], "status": new_status,
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, "tended_crop", 720, ("farming", 10)

    if at == "HARVEST":
        crop = conn.execute("SELECT * FROM crop WHERE id = ? AND status = 'ready'", (p["crop_id"],)).fetchone()
        plot = conn.execute("SELECT * FROM structure WHERE id = ?", (p["plot_id"],)).fetchone()
        if crop is None or plot is None or abs(plot["x"] - c["x"]) + abs(plot["y"] - c["y"]) > 1:
            return False, "crop_not_ready", 200, None
        sk_row = conn.execute("SELECT level FROM skill WHERE citizen_id = ? AND skill_id = 'farming'", (cid,)).fetchone()
        sk = sk_row["level"] if sk_row else 10
        skill_factor_milli = 750 + (sk * 500) // 100  # 0.75..1.25
        m_raw = crop["moisture_milli"]
        if m_raw >= 600:
            moist_factor_milli = min(1000, 850 + (m_raw - 600) * 150 // 400)
        elif m_raw >= 350:
            moist_factor_milli = 700 + (m_raw - 350) * 150 // 250
        else:
            moist_factor_milli = max(300, m_raw * 2)
        fert_milli = max(500, min(1000, crop["fertility_at_planting_milli"]))
        base_food = bundle.balance["economy"]["crop_base_food_units"] * 1000
        # Apply crop_rotation +15% if operational in settlement
        if c["settlement_id"] and has_operational_knowledge(conn, c["settlement_id"], "crop_rotation"):
            base_food = (base_food * 11500) // 10000
        food_yield = max(2000, (base_food * fert_milli // 1000) * moist_factor_milli // 1000 * skill_factor_milli // 1000)
        seed_yield = rng.rand_range(3, 5) * 1000 if crop["damage_milli"] < 500 else 1000
        emit_fn("CROP_HARVESTED", {"crop_id": crop["id"], "food_milli": food_yield, "seed_milli": seed_yield}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        food_dest = _best_store_credit_account(conn, c, "food")
        seed_dest = _best_store_credit_account(conn, c, "seed")
        emit_fn("LEDGER_TRANSFER", {
            "ledger_id": ids.next_id("ledger"), "debit_account": "src_growth", "credit_account": food_dest,
            "resource_id": "food", "quantity": food_yield, "reason": "harvest_food",
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        emit_fn("LEDGER_TRANSFER", {
            "ledger_id": ids.next_id("ledger"), "debit_account": "src_growth", "credit_account": seed_dest,
            "resource_id": "seed", "quantity": seed_yield, "reason": "harvest_seed",
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, f"harvested_{food_yield // 1000}_food", 900, ("farming", 18)

    if at in ("CRAFT", "OPERATE_FACILITY"):
        rdef = bundle.content.recipes.get(p["recipe_id"])
        st = conn.execute("SELECT * FROM structure WHERE id = ? AND status = 'active'", (p["structure_id"],)).fetchone()
        if rdef is None or st is None or st["kind"] != rdef.facility or abs(st["x"] - c["x"]) + abs(st["y"] - c["y"]) > 1:
            return False, "invalid_recipe_or_facility", 200, None
        if rdef.required_tech and (not c["settlement_id"] or not has_operational_knowledge(conn, c["settlement_id"], rdef.required_tech)):
            return False, f"missing_tech:{rdef.required_tech}", 200, None
        if rdef.energy_cost > 0:
            fac = conn.execute("SELECT operational, power_supplied_milli FROM facility WHERE structure_id = ?", (st["id"],)).fetchone()
            if fac is None or not fac["operational"] or fac["power_supplied_milli"] < rdef.energy_cost * 1000:
                return False, "facility_power_outage", 200, None
        accts = _local_store_accounts(conn, c)
        withdrawals: list[tuple[str, str, int]] = []
        for res_id, units in rdef.inputs.items():
            res_def = bundle.content.resources[res_id]
            qty = units if res_def.discrete else units * 1000
            wplan = _withdraw_from_authorized(conn, accts, res_id, qty)
            if not wplan:
                return False, f"insufficient_{res_id}", 200, None
            for acct, q in wplan:
                withdrawals.append((acct, res_id, q))
        for acct, res_id, q in withdrawals:
            emit_fn("LEDGER_TRANSFER", {
                "ledger_id": ids.next_id("ledger"), "debit_account": acct, "credit_account": "sink_conversion",
                "resource_id": res_id, "quantity": q, "reason": f"craft_{rdef.id}_input",
            }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        for res_id, units in rdef.outputs.items():
            res_def = bundle.content.resources[res_id]
            qty = units if res_def.discrete else (units * 100 if res_id == "gold" else units * 1000)
            emit_fn("LEDGER_TRANSFER", {
                "ledger_id": ids.next_id("ledger"), "debit_account": "src_production", "credit_account": c["account_id"],
                "resource_id": res_id, "quantity": qty, "reason": f"craft_{rdef.id}_output",
            }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        if rdef.pollution != 0:
            new_pol = max(0, world["pollution_milli"] + rdef.pollution * 50)
            emit_fn("POLLUTION_UPDATED", {"pollution_milli": new_pol}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, f"crafted_{rdef.id}", 760, (rdef.skill, 15)

    if at == "START_BUILD":
        kind = str(p["kind"])
        tx, ty = int(p["x"]), int(p["y"])
        bdef = bundle.content.buildings.get(kind)
        if bdef is None or not is_tile_buildable(conn, tx, ty, kind):
            return False, "invalid_build_site", 200, None
        if bdef.required_tech and (not c["settlement_id"] or not has_operational_knowledge(conn, c["settlement_id"], bdef.required_tech)):
            return False, f"missing_tech:{bdef.required_tech}", 200, None
        accts = _local_store_accounts(conn, c)
        escrow_acct = ids.next_id("account")
        wplans: list[tuple[str, str, int]] = []
        for res_id, units in bdef.materials.items():
            res_def = bundle.content.resources[res_id]
            qty = units if res_def.discrete else units * 1000
            wp = _withdraw_from_authorized(conn, accts, res_id, qty)
            if not wp:
                return False, f"insufficient_build_{res_id}", 200, None
            for acct, q in wp:
                wplans.append((acct, res_id, q))
        emit_fn("ACCOUNT_CREATED", {"id": escrow_acct, "owner_type": "market_escrow", "owner_id": cid, "kind": "escrow"}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        for acct, res_id, q in wplans:
            emit_fn("LEDGER_TRANSFER", {
                "ledger_id": ids.next_id("ledger"), "debit_account": acct, "credit_account": escrow_acct,
                "resource_id": res_id, "quantity": q, "reason": f"build_escrow_{kind}",
            }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        tid = ids.next_id("task")
        emit_fn("TASK_CREATED", {
            "id": tid, "actor_id": cid, "kind": f"build_{kind}",
            "target": {"kind": kind, "x": tx, "y": ty, "settlement_id": c["settlement_id"], "owner_account_id": c["account_id"]},
            "required_work": bdef.work_units, "reserved_account_id": escrow_acct, "deadline_day": day + 30,
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, f"started_build_{kind}", 740, ("building", 10)

    if at == "WORK_BUILD":
        task = conn.execute("SELECT * FROM task WHERE id = ? AND status = 'active'", (p["task_id"],)).fetchone()
        if task is None:
            return False, "task_not_active", 200, None
        target = json.loads(task["target_json"])
        if abs(target["x"] - c["x"]) + abs(target["y"] - c["y"]) > 1:
            return False, "out_of_range", 200, None
        sk_row = conn.execute("SELECT level FROM skill WHERE citizen_id = ? AND skill_id = 'building'", (cid,)).fetchone()
        bonus = 1 if (sk_row and sk_row["level"] >= 35) else 0
        prog = min(task["required_work"], task["progress"] + 1 + bonus)
        if prog >= task["required_work"]:
            # Consume escrow into conversion sink and create structure
            escrow = task["reserved_account_id"]
            if escrow:
                for bal in conn.execute("SELECT resource_id, quantity FROM balance WHERE account_id = ? AND quantity > 0", (escrow,)).fetchall():
                    emit_fn("LEDGER_TRANSFER", {
                        "ledger_id": ids.next_id("ledger"), "debit_account": escrow, "credit_account": "sink_conversion",
                        "resource_id": bal["resource_id"], "quantity": bal["quantity"], "reason": "build_consumed",
                    }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            bdef = bundle.content.buildings[target["kind"]]
            sid = ids.next_id("structure")
            inv_acct = None
            if target["kind"] in ("granary", "communal_store", "well", "workshop"):
                inv_acct = ids.next_id("account")
                emit_fn("ACCOUNT_CREATED", {"id": inv_acct, "owner_type": "structure", "owner_id": sid, "kind": "normal"}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            emit_fn("STRUCTURE_CREATED", {
                "id": sid, "kind": target["kind"], "owner_account_id": target["owner_account_id"],
                "settlement_id": target.get("settlement_id"), "x": target["x"], "y": target["y"],
                "capacity": bdef.capacity, "inventory_account_id": inv_acct,
                "power_required_milli": 4000 if target["kind"] == "factory" else 0,
            }, actor_id=cid, tile=(target["x"], target["y"]), cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            emit_fn("TASK_COMPLETED", {"task_id": task["id"]}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            return True, f"completed_{target['kind']}", 880, ("building", 20)
        else:
            emit_fn("TASK_PROGRESSED", {"task_id": task["id"], "progress": prog}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            return True, "progressed_build", 700, ("building", 12)

    if at == "DEMOLISH":
        st = conn.execute("SELECT * FROM structure WHERE id = ? AND status != 'ruined'", (p["structure_id"],)).fetchone()
        if st is None or st["owner_account_id"] != c["account_id"]:
            return False, "not_owner_or_ruined", 200, None
        salvage_demolish(conn, bundle, st["id"], c["account_id"], emit_fn, ids, [cause_id], root_id)
        return True, "demolished_structure", 550, ("building", 5)

    if at == "OFFER_TRADE":
        market = conn.execute("SELECT * FROM structure WHERE id = ? AND kind = 'market' AND status = 'active'", (p["market_id"],)).fetchone()
        if market is None or abs(market["x"] - c["x"]) + abs(market["y"] - c["y"]) > 1:
            return False, "market_unreachable", 200, None
        side = str(p["side"])
        res = str(p["resource"])
        qty = int(p["quantity"])
        limit_cents = int(p["limit_price_cents"])
        res_def = bundle.content.resources.get(res)
        if res_def is None or qty <= 0 or limit_cents <= 0:
            return False, "invalid_order_params", 200, None
        escrow_acct = ids.next_id("account")
        if side == "sell":
            if get_balance(conn, c["account_id"], res) < qty:
                return False, f"insufficient_{res}_for_sell", 200, None
            emit_fn("ACCOUNT_CREATED", {"id": escrow_acct, "owner_type": "market_escrow", "owner_id": cid, "kind": "escrow"}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            emit_fn("LEDGER_TRANSFER", {
                "ledger_id": ids.next_id("ledger"), "debit_account": c["account_id"], "credit_account": escrow_acct,
                "resource_id": res, "quantity": qty, "reason": "market_sell_escrow",
            }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            escrow_cents = 0
        else:
            escrow_cents = ceil_escrow_cents(limit_cents, qty, res_def.discrete)
            if get_balance(conn, c["account_id"], "gold") < escrow_cents:
                return False, "insufficient_gold_for_buy", 200, None
            emit_fn("ACCOUNT_CREATED", {"id": escrow_acct, "owner_type": "market_escrow", "owner_id": cid, "kind": "escrow"}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            emit_fn("LEDGER_TRANSFER", {
                "ledger_id": ids.next_id("ledger"), "debit_account": c["account_id"], "credit_account": escrow_acct,
                "resource_id": "gold", "quantity": escrow_cents, "reason": "market_buy_escrow",
            }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)

        oid = ids.next_id("order")
        emit_fn("MARKET_ORDER_CREATED", {
            "id": oid, "actor_id": cid, "market_id": market["id"], "side": side, "resource": res,
            "qty_remaining": qty, "limit_price_cents": limit_cents, "escrow_account_id": escrow_acct,
            "escrow_cents_remaining": escrow_cents, "expiry_day": day + bundle.balance["economy"]["market_order_max_days"],
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, f"placed_{side}_order_{res}", 700, ("trade", 10)

    if at in ("GIFT", "REPAY"):
        target = conn.execute("SELECT * FROM citizen WHERE id = ? AND status != 'dead'", (p["target_id"],)).fetchone()
        if target is None or abs(target["x"] - c["x"]) + abs(target["y"] - c["y"]) > 1:
            return False, "target_unreachable", 200, None
        res = str(p["resource"])
        qty = int(p["quantity"])
        if qty <= 0 or get_balance(conn, c["account_id"], res) < qty:
            return False, "insufficient_balance", 200, None
        emit_fn("LEDGER_TRANSFER", {
            "ledger_id": ids.next_id("ledger"), "debit_account": c["account_id"], "credit_account": target["account_id"],
            "resource_id": res, "quantity": qty, "reason": at.lower(),
        }, actor_id=cid, target_ids=[target["id"]], cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        update_relationship_edge(conn, target["id"], cid, day, emit_fn, [cause_id], root_id, trust_delta=400, affection_delta=200, familiarity_delta=200, evidence_event_id=cause_id)
        return True, f"{at.lower()}_sent", 720, None

    if at == "BUY_LAND":
        tx, ty = int(p["x"]), int(p["y"])
        price = int(p["price_cents"])
        tile = conn.execute("SELECT * FROM tile WHERE x = ? AND y = ?", (tx, ty)).fetchone()
        if tile is None or tile["owner_id"] == c["account_id"]:
            return False, "invalid_land_parcel", 200, None
        seller_acct = tile["owner_id"]
        if seller_acct is None:
            if not c["settlement_id"]:
                return False, "no_settlement_land_authority", 200, None
            seller_acct = conn.execute("SELECT public_account_id FROM settlement WHERE id = ?", (c["settlement_id"],)).fetchone()["public_account_id"]
        if get_balance(conn, c["account_id"], "gold") < price:
            return False, "insufficient_gold", 200, None
        emit_fn("LEDGER_TRANSFER", {
            "ledger_id": ids.next_id("ledger"), "debit_account": c["account_id"], "credit_account": seller_acct,
            "resource_id": "gold", "quantity": price, "reason": "buy_land",
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        emit_fn("PROPERTY_TRANSFERRED", {"target_type": "tile", "x": tx, "y": ty, "new_owner_account_id": c["account_id"]}, actor_id=cid, tile=(tx, ty), cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, f"bought_land_{tx}_{ty}", 800, ("trade", 10)

    if at in ("TALK", "FRIEND", "HELP", "CARE"):
        target = conn.execute("SELECT * FROM citizen WHERE id = ? AND status != 'dead'", (p["target_id"],)).fetchone()
        if target is None or abs(target["x"] - c["x"]) + abs(target["y"] - c["y"]) > 1:
            return False, "target_unreachable", 200, None
        if at == "CARE" and target["illness_days_remaining"] > 0:
            med_avail = get_balance(conn, c["account_id"], "medicine")
            if med_avail >= 1000:
                emit_fn("LEDGER_TRANSFER", {
                    "ledger_id": ids.next_id("ledger"), "debit_account": c["account_id"], "credit_account": "sink_consumption",
                    "resource_id": "medicine", "quantity": 1000, "reason": "medical_care",
                }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            healed = min(1000, target["health_milli"] + (40 if med_avail >= 1000 else 15))
            emit_fn("CITIZEN_NEEDS_UPDATED", {
                "citizen_id": target["id"], "hunger_milli": target["hunger_milli"], "thirst_milli": target["thirst_milli"],
                "fatigue_milli": target["fatigue_milli"], "safety_deficit_milli": target["safety_deficit_milli"],
                "social_deficit_milli": max(0, target["social_deficit_milli"] - 100), "health_milli": healed,
                "life_satisfaction_milli": target["life_satisfaction_milli"],
                "illness_days_remaining": max(0, target["illness_days_remaining"] - (2 if med_avail >= 1000 else 0)),
                "illness_daily_damage_milli": target["illness_daily_damage_milli"],
            }, actor_id=cid, target_ids=[target["id"]], cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)

        # Mutual social deficit reduction + directional relationship updates (at most 1 scored interaction per pair/phase)
        emit_fn("CITIZEN_NEEDS_UPDATED", {
            "citizen_id": cid, "hunger_milli": c["hunger_milli"], "thirst_milli": c["thirst_milli"],
            "fatigue_milli": c["fatigue_milli"], "safety_deficit_milli": c["safety_deficit_milli"],
            "social_deficit_milli": max(0, c["social_deficit_milli"] - 200), "health_milli": c["health_milli"],
            "life_satisfaction_milli": c["life_satisfaction_milli"],
            "illness_days_remaining": c["illness_days_remaining"], "illness_daily_damage_milli": c["illness_daily_damage_milli"],
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)

        t_delta = 300 if at in ("HELP", "CARE") else 100
        a_delta = 250 if at == "FRIEND" else 100
        make_friend = True if at == "FRIEND" else None
        update_relationship_edge(conn, cid, target["id"], day, emit_fn, [cause_id], root_id, trust_delta=t_delta, affection_delta=a_delta, familiarity_delta=200, is_friend=make_friend, evidence_event_id=cause_id)
        update_relationship_edge(conn, target["id"], cid, day, emit_fn, [cause_id], root_id, trust_delta=t_delta, affection_delta=a_delta, familiarity_delta=200, is_friend=make_friend, evidence_event_id=cause_id)
        return True, f"{at.lower()}_with_{target['id']}", 680, ("medicine" if at == "CARE" else "diplomacy", 8)

    if at in ("PROPOSE_PARTNERSHIP", "PARTNER"):
        target = conn.execute("SELECT * FROM citizen WHERE id = ? AND status != 'dead'", (p["target_id"],)).fetchone()
        if target is None or citizen_age_years(target["birth_day"], day) < 18:
            return False, "partner_ineligible", 200, None
        # Mutual acceptance check via open proposal
        existing_prop = conn.execute(
            "SELECT * FROM proposal WHERE kind = 'partnership' AND status = 'open' AND initiator_id = ? AND json_extract(targets_json, '$[0]') = ?",
            (target["id"], cid),
        ).fetchone()
        if existing_prop:
            emit_fn("PROPOSAL_RESPONDED", {"proposal_id": existing_prop["id"], "citizen_id": cid, "choice": "accept"}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            emit_fn("PROPOSAL_RESOLVED", {"proposal_id": existing_prop["id"], "status": "accepted"}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            update_relationship_edge(conn, cid, target["id"], day, emit_fn, [cause_id], root_id, trust_delta=500, affection_delta=500, familiarity_delta=300, is_partner=True, evidence_event_id=cause_id)
            update_relationship_edge(conn, target["id"], cid, day, emit_fn, [cause_id], root_id, trust_delta=500, affection_delta=500, familiarity_delta=300, is_partner=True, evidence_event_id=cause_id)
            return True, "partnership_formed", 900, None
        else:
            prop_id = ids.next_id("proposal")
            emit_fn("PROPOSAL_CREATED", {
                "id": prop_id, "kind": "partnership", "initiator_id": cid, "institution_id": None,
                "targets": [target["id"]], "terms": {}, "expiry_day": day + 7,
            }, actor_id=cid, target_ids=[target["id"]], cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            return True, "partnership_proposed", 650, None

    if at == "PLAN_CHILD":
        partner_id = str(p["partner_id"])
        ok_pc, reason_pc = check_plan_child_eligible(conn, bundle, cid, partner_id, day)
        if not ok_pc:
            return False, reason_pc, 200, None
        pa = conn.execute("SELECT * FROM citizen WHERE id = ?", (cid,)).fetchone()
        pb = conn.execute("SELECT * FROM citizen WHERE id = ?", (partner_id,)).fetchone()
        hh_id = pa["household_id"] or pb["household_id"]
        if rng.chance_bp(bundle.balance["demography"]["conception_chance_bp"]):
            pg_id = ids.next_id("pregnancy")
            br_id = ids.next_id("birth_reservation")
            emit_fn("PREGNANCY_STARTED", {
                "pregnancy_id": pg_id, "reservation_id": br_id, "parent_a_id": cid, "parent_b_id": partner_id,
                "due_day": day + bundle.balance["demography"]["pregnancy_duration_days"], "household_id": hh_id,
            }, actor_id=cid, target_ids=[partner_id], cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            return True, "conception_started", 950, None
        emit_fn("HOUSEHOLD_CHILD_ATTEMPTED", {"household_id": hh_id}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, "plan_child_attempted", 600, None

    if at == "RESEARCH":
        tech_id = str(p["tech_id"])
        fac_id = str(p["facility_id"])
        if not c["settlement_id"]:
            return False, "no_settlement", 200, None
        ok_r, rsn_r = can_research_tech(conn, bundle, c["settlement_id"], tech_id)
        if not ok_r:
            return False, rsn_r, 200, None
        st = conn.execute("SELECT * FROM structure WHERE id = ? AND status = 'active'", (fac_id,)).fetchone()
        tdef = bundle.content.technologies[tech_id]
        if st is None or st["kind"] != tdef.facility or abs(st["x"] - c["x"]) + abs(st["y"] - c["y"]) > 2:
            return False, "facility_unreachable", 200, None
        accts = _local_store_accounts(conn, c)
        wplans: list[tuple[str, str, int]] = []
        for res_id, units in tdef.research_inputs.items():
            res_def = bundle.content.resources[res_id]
            qty = units if res_def.discrete else units * 1000
            wp = _withdraw_from_authorized(conn, accts, res_id, qty)
            if not wp:
                return False, f"insufficient_research_{res_id}", 200, None
            for acct, q in wp:
                wplans.append((acct, res_id, q))
        for acct, res_id, q in wplans:
            emit_fn("LEDGER_TRANSFER", {
                "ledger_id": ids.next_id("ledger"), "debit_account": acct, "credit_account": "sink_conversion",
                "resource_id": res_id, "quantity": q, "reason": f"research_{tech_id}",
            }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)

        sk_row = conn.execute("SELECT level FROM skill WHERE citizen_id = ? AND skill_id = 'learning'", (cid,)).fetchone()
        sk_lvl = sk_row["level"] if sk_row else 10
        fac_bonus = 2 if st["kind"] in ("school", "compute_lab", "observatory") else 1
        pts_gain = min(10, max(1, sk_lvl // 20) * fac_bonus)
        if has_operational_knowledge(conn, c["settlement_id"], "computing"):
            pts_gain = min(15, (pts_gain * 15000) // 10000)

        trow = conn.execute("SELECT research_points FROM technology WHERE settlement_id = ? AND tech_id = ?", (c["settlement_id"], tech_id)).fetchone()
        new_pts = (trow["research_points"] if trow else 0) + pts_gain
        if new_pts >= tdef.points_required:
            emit_fn("TECH_UNLOCKED", {
                "settlement_id": c["settlement_id"], "tech_id": tech_id, "research_points": new_pts, "known_by": [cid],
            }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            emit_fn("KNOWLEDGE_TRANSFERRED", {
                "citizen_id": cid, "tech_id": tech_id, "points": 100, "mastered": True, "teacher_id": cid,
            }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            return True, f"unlocked_{tech_id}", 980, ("learning", 25)
        else:
            emit_fn("TECH_RESEARCH_PROGRESSED", {
                "settlement_id": c["settlement_id"], "tech_id": tech_id, "research_points": new_pts,
            }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            return True, f"researched_{tech_id}", 760, ("learning", 15)

    if at == "TEACH":
        learner_id = str(p["learner_id"])
        tech_id = str(p["tech_id"])
        learner = conn.execute("SELECT * FROM citizen WHERE id = ? AND status != 'dead'", (learner_id,)).fetchone()
        if learner is None or abs(learner["x"] - c["x"]) + abs(learner["y"] - c["y"]) > 1:
            return False, "learner_unreachable", 200, None
        has_fe = bool(c["settlement_id"] and has_operational_knowledge(conn, c["settlement_id"], "formal_education"))
        ok_t, _ = transfer_knowledge_lesson(conn, cid, learner_id, tech_id, emit_fn, [cause_id], root_id, has_formal_education=has_fe)
        if not ok_t:
            return False, "teacher_lacks_mastery", 200, None
        return True, f"taught_{tech_id}", 750, ("learning", 10)

    if at == "WRITE_RECORD":
        tech_id = str(p["tech_id"])
        if not c["settlement_id"] or not has_operational_knowledge(conn, c["settlement_id"], "writing"):
            return False, "writing_not_unlocked", 200, None
        tk = conn.execute("SELECT mastered FROM citizen_knowledge WHERE citizen_id = ? AND tech_id = ?", (cid, tech_id)).fetchone()
        if tk is None or not tk["mastered"]:
            return False, "author_lacks_mastery", 200, None
        accts = _local_store_accounts(conn, c)
        wp = _withdraw_from_authorized(conn, accts, "wood", 1000)
        if not wp:
            return False, "insufficient_wood", 200, None
        for acct, q in wp:
            emit_fn("LEDGER_TRANSFER", {
                "ledger_id": ids.next_id("ledger"), "debit_account": acct, "credit_account": "sink_conversion",
                "resource_id": "wood", "quantity": q, "reason": "write_knowledge_record",
            }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        emit_fn("KNOWLEDGE_RECORD_CREATED", {
            "id": ids.next_id("knowledge_record"), "settlement_id": c["settlement_id"], "tech_id": tech_id, "author_id": cid,
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, f"archived_{tech_id}", 780, ("learning", 10)

    if at == "SHARE_KNOWLEDGE":
        target = conn.execute("SELECT * FROM citizen WHERE id = ? AND status != 'dead'", (p["target_id"],)).fetchone()
        if target is None or abs(target["x"] - c["x"]) + abs(target["y"] - c["y"]) > 1:
            return False, "target_unreachable", 200, None
        claim_id = str(p["claim_id"])
        belief = conn.execute("SELECT * FROM belief WHERE citizen_id = ? AND claim_id = ?", (cid, claim_id)).fetchone()
        claim = conn.execute("SELECT * FROM claim WHERE id = ?", (claim_id,)).fetchone()
        if belief is None or claim is None:
            return False, "unknown_claim", 200, None
        rel = conn.execute("SELECT trust FROM relationship WHERE source_id = ? AND target_id = ?", (target["id"], cid)).fetchone()
        trust = rel["trust"] if rel else 5000
        # Speaker confidence * listener trust mapped to 200..700 rumor confidence
        ev_conf = max(200, min(700, (belief["confidence_milli"] * trust) // 10000))
        record_claim_and_observation(
            conn, ids, target["id"], claim["kind"], claim["subject_id"], claim["object_id"],
            claim["content_code"], belief["proposition"], cause_id, cid, ev_conf, day, emit_fn, [cause_id], root_id,
            is_false_rumor=bool(claim["is_false_rumor"]),
        )
        return True, f"shared_claim_{claim_id}", 650, None

    if at == "FOUND_SETTLEMENT":
        name = str(p["name"])
        tx, ty = c["x"], c["y"]
        founders = [str(f) for f in p.get("founder_ids", [cid])]
        if len(founders) < 3:
            return False, "need_3_consenting_adults", 200, None
        for existing_s in conn.execute("SELECT center_x, center_y, name FROM settlement WHERE status = 'active'").fetchall():
            if abs(existing_s["center_x"] - tx) + abs(existing_s["center_y"] - ty) < 8:
                return False, "too_close_to_existing_settlement", 200, None
            if existing_s["name"] == name:
                name = f"{name}_{ids.peek_next('settlement')}"
        sid = ids.next_id("settlement")
        sacct = ids.next_id("account")
        emit_fn("ACCOUNT_CREATED", {"id": sacct, "owner_type": "settlement", "owner_id": sid, "kind": "normal"}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        emit_fn("SETTLEMENT_FOUNDED", {"id": sid, "name": name, "center_x": tx, "center_y": ty, "public_account_id": sacct, "founder_ids": founders}, actor_id=cid, tile=(tx, ty), cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, f"founded_{name}", 900, ("leadership", 20)

    if at == "MIGRATE":
        to_sid = str(p["settlement_id"])
        st = conn.execute("SELECT * FROM settlement WHERE id = ? AND status = 'active'", (to_sid,)).fetchone()
        if st is None:
            return False, "unknown_settlement", 200, None
        if abs(st["center_x"] - c["x"]) + abs(st["center_y"] - c["y"]) > 4:
            return False, "must_travel_to_destination", 200, None
        emit_fn("CITIZEN_MIGRATED", {"citizen_id": cid, "to_settlement_id": to_sid}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, f"migrated_{to_sid}", 700, None

    if at == "PROPOSE_INSTITUTION":
        members = [str(m) for m in p["member_ids"]]
        if len(members) < 3 or cid not in members:
            return False, "need_3_members", 200, None
        iid = ids.next_id("institution")
        tacct = ids.next_id("account")
        emit_fn("ACCOUNT_CREATED", {"id": tacct, "owner_type": "institution", "owner_id": iid, "kind": "normal"}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        emit_fn("INSTITUTION_CREATED", {
            "id": iid, "name": str(p["name"]), "kind": str(p["kind"]), "settlement_id": c["settlement_id"],
            "constitution": str(p["constitution"]), "leader_id": cid, "treasury_account_id": tacct, "member_ids": members,
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, f"created_institution_{iid}", 850, ("leadership", 15)

    if at == "PROPOSE_LAW":
        inst = conn.execute("SELECT * FROM institution WHERE id = ?", (p["institution_id"],)).fetchone()
        if inst is None or cid not in json.loads(inst["member_ids_json"]):
            return False, "not_institution_member", 200, None
        prop_id = ids.next_id("proposal")
        emit_fn("PROPOSAL_CREATED", {
            "id": prop_id, "kind": "law", "initiator_id": cid, "institution_id": inst["id"],
            "targets": [], "terms": {"law_kind": p["law_kind"], "parameter": int(p["parameter"]), "constitutional": bool(p.get("constitutional", False))},
            "expiry_day": day + 7,
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, f"proposed_law_{prop_id}", 750, ("leadership", 10)

    if at == "VOTE":
        prop = conn.execute("SELECT * FROM proposal WHERE id = ? AND status = 'open'", (p["proposal_id"],)).fetchone()
        if prop is None or not prop["institution_id"]:
            return False, "proposal_not_open", 200, None
        inst = conn.execute("SELECT * FROM institution WHERE id = ?", (prop["institution_id"],)).fetchone()
        if inst is None or cid not in json.loads(inst["member_ids_json"]):
            return False, "ineligible_voter", 200, None
        emit_fn("VOTE_CAST", {
            "proposal_id": prop["id"], "voter_id": cid, "choice": str(p["choice"]), "eligibility_snapshot": {"day": day},
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, f"voted_{p['choice']}", 700, None

    if at == "PAY_TAX":
        inst = conn.execute("SELECT * FROM institution WHERE id = ?", (p["institution_id"],)).fetchone()
        if inst is None:
            return False, "unknown_institution", 200, None
        amt = int(p["amount_cents"])
        if amt <= 0 or get_balance(conn, c["account_id"], "gold") < amt:
            return False, "insufficient_gold_for_tax", 200, None
        emit_fn("LEDGER_TRANSFER", {
            "ledger_id": ids.next_id("ledger"), "debit_account": c["account_id"], "credit_account": inst["treasury_account_id"],
            "resource_id": "gold", "quantity": amt, "reason": "tax_payment",
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, "paid_tax", 650, None

    if at == "THEFT":
        target = conn.execute("SELECT * FROM citizen WHERE id = ? AND status != 'dead'", (p["target_id"],)).fetchone()
        if target is None or abs(target["x"] - c["x"]) + abs(target["y"] - c["y"]) > 1:
            return False, "target_unreachable", 200, None
        res = str(p.get("resource", "gold"))
        qty = int(p.get("quantity", 100))
        avail = get_balance(conn, target["account_id"], res)
        if avail < qty or qty <= 0:
            return False, "target_lacks_resource", 200, None
        emit_fn("LEDGER_TRANSFER", {
            "ledger_id": ids.next_id("ledger"), "debit_account": target["account_id"], "credit_account": c["account_id"],
            "resource_id": res, "quantity": qty, "reason": "theft",
        }, actor_id=cid, target_ids=[target["id"]], tile=(c["x"], c["y"]), cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        # Local witnesses within radius 2 observe theft (no global omniscience!)
        for wit in conn.execute(
            "SELECT id FROM citizen WHERE id NOT IN (?, ?) AND status != 'dead' AND ABS(x - ?) + ABS(y - ?) <= 2 ORDER BY id",
            (cid, target["id"], c["x"], c["y"]),
        ).fetchall():
            record_claim_and_observation(
                conn, ids, wit["id"], "theft_witness", cid, target["id"], f"theft_{res}",
                f"{cid} took {res} from {target['id']}", cause_id, wit["id"], 900, day, emit_fn, [cause_id], root_id,
            )
        return True, f"stole_{res}", 650, None

    if at == "REPORT":
        inst = conn.execute("SELECT * FROM institution WHERE settlement_id = ? LIMIT 1", (c["settlement_id"],)).fetchone()
        if inst is None:
            return False, "no_justice_institution", 200, None
        case_id = ids.next_id("case")
        emit_fn("CASE_OPENED", {
            "id": case_id, "institution_id": inst["id"], "claimant_id": cid, "accused_id": str(p["accused_id"]),
            "offense": str(p["offense"]), "allegation_event_id": cause_id, "hearing_deadline_day": day + 14,
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, f"opened_case_{case_id}", 700, None

    if at == "ADJUDICATE":
        ok_adj, rsn_adj = adjudicate_case(conn, str(p["case_id"]), cid, day, emit_fn, ids, [cause_id], root_id)
        return ok_adj, rsn_adj, 750 if ok_adj else 200, ("leadership", 10) if ok_adj else None

    if at == "FOUND_CULTURE":
        members = [str(m) for m in p["member_ids"]]
        if len(members) < 3 or cid not in members:
            return False, "need_3_adopters", 200, None
        cuid = ids.next_id("culture")
        emit_fn("CULTURE_CREATED", {
            "id": cuid, "name": str(p["name"]), "practices": p.get("practices", ["storytelling"]),
            "doctrine_tags": p.get("doctrine_tags", ["hearth_stewards"]),
            "ideology": p.get("ideology", {"collective_vs_private": 500}), "member_ids": members,
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, f"founded_culture_{cuid}", 800, None

    if at in ("FESTIVAL", "PRACTICE"):
        ok_f, rsn_f = hold_cultural_festival(conn, bundle, str(p["culture_id"]), cid, str(p["practice_id"]), day, emit_fn, ids, [cause_id], root_id)
        return ok_f, rsn_f, 750 if ok_f else 200, None

    if at == "PROPOSE_TREATY":
        tid = ids.next_id("treaty")
        emit_fn("TREATY_PROPOSED", {
            "id": tid, "parties": p["parties"], "kind": str(p["kind"]),
            "terms": p.get("terms", {}), "end_day": day + int(p.get("duration_days", 90)),
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, f"proposed_treaty_{tid}", 750, ("diplomacy", 12)

    if at == "ACCEPT_TREATY":
        emit_fn("TREATY_STATUS_CHANGED", {"treaty_id": str(p["treaty_id"]), "status": "active"}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, "accepted_treaty", 800, ("diplomacy", 12)

    if at == "DECLARE_CONFLICT":
        cfid = ids.next_id("conflict")
        emit_fn("CONFLICT_DECLARED", {
            "id": cfid, "parties": p["parties"], "cause_event_id": str(p["grievance_event_id"]),
            "objectives": p.get("objectives", {}), "readiness": {sid: 100 for sid in p["parties"]}, "supply": {sid: 100 for sid in p["parties"]},
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, f"declared_conflict_{cfid}", 600, ("leadership", 10)

    if at == "SEEK_PEACE":
        emit_fn("CONFLICT_UPDATED", {
            "conflict_id": str(p["conflict_id"]), "status": "peace_settled", "readiness": {}, "supply": {}, "end_day": day,
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, "peace_settled", 850, ("diplomacy", 15)

    if at == "LEISURE":
        emo = json.loads(c["emotion_json"])
        emo["stress"] = max(0, emo["stress"] - 60)
        emo["boredom"] = max(0, emo["boredom"] - 120)
        emit_fn("CITIZEN_EMOTION_UPDATED", {"citizen_id": cid, "emotion": emo}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, f"leisure_{p.get('hobby', 'rest')}", 600, None

    if at == "REPLY_CREATOR":
        raw_reply = intent.message or f"{c['name']} ponders the strange voice quietly."
        safe_reply, withheld, w_reason = sanitize_public_text(raw_reply, bundle.ai.max_dialogue_chars)
        import hashlib
        pt_id = f"pt_{cause_id}"
        emit_fn("CITIZEN_REPLIED_TO_CREATOR", {
            "citizen_id": cid, "in_reply_to_event_id": p.get("event_id"), "safe_text": safe_reply,
            "public_text": {
                "id": pt_id, "citizen_id": cid,
                "raw_hash": hashlib.sha256(raw_reply.encode("utf-8")).hexdigest(),
                "safe_text": safe_reply, "withheld": withheld, "withheld_reason": w_reason,
            },
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, "replied_to_creator", 650, None

    if at == "CARAVAN":
        if "task_id" in p:
            task = conn.execute("SELECT * FROM task WHERE id = ? AND status = 'active'", (p["task_id"],)).fetchone()
            if task is None or task["kind"] != "caravan":
                return False, "caravan_task_not_active", 200, None
            tgt = json.loads(task["target_json"])
            path = find_path(conn, (c["x"], c["y"]), (tgt["to_x"], tgt["to_y"]), max_nodes=bundle.simulation.max_path_search_nodes, terrain_version=world["terrain_version"], tile_grid=tile_grid)
            if not path:
                return False, "caravan_route_blocked", 200, None
            new_pos, spent = step_along_path(path, tile_grid, movement_budget=4)
            if new_pos != (c["x"], c["y"]):
                emit_fn("CITIZEN_MOVED", {"from_x": c["x"], "from_y": c["y"], "to_x": new_pos[0], "to_y": new_pos[1], "cost": spent, "fatigue_milli": min(1000, c["fatigue_milli"] + 40)}, actor_id=cid, tile=new_pos, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            if abs(new_pos[0] - tgt["to_x"]) + abs(new_pos[1] - tgt["to_y"]) <= 1:
                escrow = task["reserved_account_id"]
                avail = get_balance(conn, escrow, tgt["resource"]) if escrow else 0
                if avail > 0:
                    emit_fn("LEDGER_TRANSFER", {
                        "ledger_id": ids.next_id("ledger"), "debit_account": escrow, "credit_account": tgt["receiver_account_id"],
                        "resource_id": tgt["resource"], "quantity": avail, "reason": "caravan_delivery",
                    }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
                emit_fn("TASK_COMPLETED", {"task_id": task["id"]}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
                return True, "caravan_delivered", 880, ("trade", 15)
            emit_fn("TASK_PROGRESSED", {"task_id": task["id"], "progress": min(task["required_work"], task["progress"] + 1)}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            return True, "caravan_en_route", 700, ("trade", 6)

        to_sid = str(p["to_settlement_id"])
        res = str(p["resource"])
        qty = int(p["quantity"])
        st = conn.execute("SELECT * FROM settlement WHERE id = ? AND status = 'active'", (to_sid,)).fetchone()
        if st is None or res not in bundle.content.resources or qty <= 0:
            return False, "invalid_caravan_params", 200, None
        if get_balance(conn, c["account_id"], res) < qty:
            return False, "insufficient_caravan_cargo", 200, None
        receiver_acct = str(p.get("target_account_id") or st["public_account_id"])
        if conn.execute("SELECT 1 FROM account WHERE id = ? AND kind != 'source_sink'", (receiver_acct,)).fetchone() is None:
            return False, "invalid_receiver_account", 200, None
        path = find_path(conn, (c["x"], c["y"]), (st["center_x"], st["center_y"]), max_nodes=bundle.simulation.max_path_search_nodes, terrain_version=world["terrain_version"], tile_grid=tile_grid)
        if not path:
            return False, "caravan_unreachable", 200, None
        escrow_acct = ids.next_id("account")
        emit_fn("ACCOUNT_CREATED", {"id": escrow_acct, "owner_type": "market_escrow", "owner_id": cid, "kind": "escrow"}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        emit_fn("LEDGER_TRANSFER", {
            "ledger_id": ids.next_id("ledger"), "debit_account": c["account_id"], "credit_account": escrow_acct,
            "resource_id": res, "quantity": qty, "reason": "caravan_escrow",
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        new_pos, spent = step_along_path(path, tile_grid, movement_budget=4)
        if new_pos != (c["x"], c["y"]):
            emit_fn("CITIZEN_MOVED", {"from_x": c["x"], "from_y": c["y"], "to_x": new_pos[0], "to_y": new_pos[1], "cost": spent, "fatigue_milli": min(1000, c["fatigue_milli"] + 40)}, actor_id=cid, tile=new_pos, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        tid = ids.next_id("task")
        req_work = max(1, (len(path) + 3) // 4)
        emit_fn("TASK_CREATED", {
            "id": tid, "actor_id": cid, "kind": "caravan",
            "target": {"to_settlement_id": to_sid, "to_x": st["center_x"], "to_y": st["center_y"], "resource": res, "quantity": qty, "receiver_account_id": receiver_acct},
            "required_work": req_work, "reserved_account_id": escrow_acct, "deadline_day": day + 30,
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        if abs(new_pos[0] - st["center_x"]) + abs(new_pos[1] - st["center_y"]) <= 1:
            emit_fn("LEDGER_TRANSFER", {
                "ledger_id": ids.next_id("ledger"), "debit_account": escrow_acct, "credit_account": receiver_acct,
                "resource_id": res, "quantity": qty, "reason": "caravan_delivery",
            }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            emit_fn("TASK_COMPLETED", {"task_id": tid}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            return True, "caravan_delivered", 880, ("trade", 15)
        return True, f"caravan_started_{tid}", 720, ("trade", 8)

    if at == "BARTER":
        target = conn.execute("SELECT * FROM citizen WHERE id = ? AND status != 'dead'", (p["target_id"],)).fetchone()
        if target is None or abs(target["x"] - c["x"]) + abs(target["y"] - c["y"]) > 1:
            return False, "target_unreachable", 200, None
        offer_res = str(p["offer_resource"])
        offer_qty = int(p["offer_quantity"])
        req_res = str(p["request_resource"])
        req_qty = int(p["request_quantity"])
        if offer_qty <= 0 or req_qty <= 0 or offer_res not in bundle.content.resources or req_res not in bundle.content.resources:
            return False, "invalid_barter_params", 200, None
        if get_balance(conn, c["account_id"], offer_res) < offer_qty:
            return False, f"insufficient_{offer_res}_for_barter", 200, None
        # Check matching open barter proposal from target to actor
        open_barter = None
        for pr in conn.execute("SELECT * FROM proposal WHERE kind = 'barter' AND status = 'open' AND initiator_id = ?", (target["id"],)).fetchall():
            terms = json.loads(pr["terms_json"])
            if (
                cid in json.loads(pr["targets_json"])
                and terms.get("offer_resource") == req_res
                and terms.get("offer_quantity") == req_qty
                and terms.get("request_resource") == offer_res
                and terms.get("request_quantity") == offer_qty
            ):
                open_barter = (pr, terms)
                break
        if open_barter is not None:
            pr, terms = open_barter
            escrow_acct = terms["escrow_account_id"]
            if get_balance(conn, escrow_acct, req_res) < req_qty:
                return False, "barter_escrow_depleted", 200, None
            emit_fn("LEDGER_TRANSFER", {
                "ledger_id": ids.next_id("ledger"), "debit_account": c["account_id"], "credit_account": target["account_id"],
                "resource_id": offer_res, "quantity": offer_qty, "reason": "barter_exchange",
            }, actor_id=cid, target_ids=[target["id"]], cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            emit_fn("LEDGER_TRANSFER", {
                "ledger_id": ids.next_id("ledger"), "debit_account": escrow_acct, "credit_account": c["account_id"],
                "resource_id": req_res, "quantity": req_qty, "reason": "barter_exchange",
            }, actor_id=cid, target_ids=[target["id"]], cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            emit_fn("PROPOSAL_RESPONDED", {"proposal_id": pr["id"], "citizen_id": cid, "choice": "accept"}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            emit_fn("PROPOSAL_RESOLVED", {"proposal_id": pr["id"], "status": "accepted"}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            update_relationship_edge(conn, cid, target["id"], day, emit_fn, [cause_id], root_id, trust_delta=200, familiarity_delta=150, evidence_event_id=cause_id)
            update_relationship_edge(conn, target["id"], cid, day, emit_fn, [cause_id], root_id, trust_delta=200, familiarity_delta=150, evidence_event_id=cause_id)
            return True, "barter_completed", 820, ("trade", 12)
        else:
            escrow_acct = ids.next_id("account")
            emit_fn("ACCOUNT_CREATED", {"id": escrow_acct, "owner_type": "market_escrow", "owner_id": cid, "kind": "escrow"}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            emit_fn("LEDGER_TRANSFER", {
                "ledger_id": ids.next_id("ledger"), "debit_account": c["account_id"], "credit_account": escrow_acct,
                "resource_id": offer_res, "quantity": offer_qty, "reason": "barter_escrow",
            }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            prop_id = ids.next_id("proposal")
            emit_fn("PROPOSAL_CREATED", {
                "id": prop_id, "kind": "barter", "initiator_id": cid, "institution_id": None,
                "targets": [target["id"]],
                "terms": {"offer_resource": offer_res, "offer_quantity": offer_qty, "request_resource": req_res, "request_quantity": req_qty, "escrow_account_id": escrow_acct},
                "expiry_day": day + 3,
            }, actor_id=cid, target_ids=[target["id"]], cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            return True, f"barter_proposed_{prop_id}", 680, ("trade", 5)

    if at in ("HAUL", "DELIVER"):
        res = str(p["resource"])
        qty = int(p["quantity"])
        from_acct = str(p.get("from_account_id") or c["account_id"])
        to_acct = str(p["to_account_id"])
        auth_accts = set(_local_store_accounts(conn, c))
        if from_acct not in auth_accts:
            return False, "unauthorized_source_account", 200, None
        if qty <= 0 or res not in bundle.content.resources or get_balance(conn, from_acct, res) < qty:
            return False, "insufficient_stock_for_haul", 200, None
        dest_row = conn.execute("SELECT kind FROM account WHERE id = ?", (to_acct,)).fetchone()
        if dest_row is None or dest_row["kind"] == "source_sink":
            return False, "invalid_destination_account", 200, None
        emit_fn("LEDGER_TRANSFER", {
            "ledger_id": ids.next_id("ledger"), "debit_account": from_acct, "credit_account": to_acct,
            "resource_id": res, "quantity": qty, "reason": f"{at.lower()}_{res}",
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, f"delivered_{res}", 700, None

    if at == "TREAT_WATER":
        well = conn.execute("SELECT * FROM structure WHERE id = ? AND kind = 'well' AND status = 'active'", (p["well_id"],)).fetchone()
        if well is None or abs(well["x"] - c["x"]) + abs(well["y"] - c["y"]) > 1:
            return False, "well_unreachable", 200, None
        accts = _local_store_accounts(conn, c)
        wplan = _withdraw_from_authorized(conn, accts, "fuel", 1000)
        if not wplan:
            return False, "insufficient_fuel_for_water_treatment", 200, None
        for acct, q in wplan:
            emit_fn("LEDGER_TRANSFER", {
                "ledger_id": ids.next_id("ledger"), "debit_account": acct, "credit_account": "sink_conversion",
                "resource_id": "fuel", "quantity": q, "reason": "treat_water_fuel",
            }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        credit_acct = well["inventory_account_id"] or c["account_id"]
        emit_fn("LEDGER_TRANSFER", {
            "ledger_id": ids.next_id("ledger"), "debit_account": "src_production", "credit_account": credit_acct,
            "resource_id": "water", "quantity": 4000, "reason": "treat_water_output",
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, "treated_water", 740, ("medicine", 10)

    if at == "MAINTAIN_TOOL":
        accts = _local_store_accounts(conn, c)
        wp_wood = _withdraw_from_authorized(conn, accts, "wood", 1000)
        wp_stone = _withdraw_from_authorized(conn, accts, "stone", 1000)
        if not wp_wood or not wp_stone:
            return False, "insufficient_materials_for_tool_maintenance", 200, None
        for acct, q in wp_wood:
            emit_fn("LEDGER_TRANSFER", {"ledger_id": ids.next_id("ledger"), "debit_account": acct, "credit_account": "sink_conversion", "resource_id": "wood", "quantity": q, "reason": "maintain_tool"}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        for acct, q in wp_stone:
            emit_fn("LEDGER_TRANSFER", {"ledger_id": ids.next_id("ledger"), "debit_account": acct, "credit_account": "sink_conversion", "resource_id": "stone", "quantity": q, "reason": "maintain_tool"}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        emit_fn("LEDGER_TRANSFER", {"ledger_id": ids.next_id("ledger"), "debit_account": "src_production", "credit_account": c["account_id"], "resource_id": "basic_tool", "quantity": 1, "reason": "maintain_tool_output"}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, "maintained_tool", 750, ("crafting", 12)

    if at == "CARE_DEPENDENT":
        dep = conn.execute("SELECT * FROM citizen WHERE id = ? AND status != 'dead'", (p["child_id"],)).fetchone()
        if dep is None or abs(dep["x"] - c["x"]) + abs(dep["y"] - c["y"]) > 1:
            return False, "dependent_unreachable", 200, None
        dep_age = citizen_age_years(dep["birth_day"], day)
        if dep_age >= 13:
            return False, "not_a_dependent", 200, None
        max_f, max_w = ration_amounts_milli(dep_age, bundle)
        rrow = conn.execute("SELECT * FROM ration_service WHERE citizen_id = ? AND day = ?", (dep["id"], day)).fetchone()
        rem_f = max_f - (rrow["food_consumed_milli"] if rrow else 0)
        rem_w = max_w - (rrow["water_consumed_milli"] if rrow else 0)
        accts = _local_store_accounts(conn, c)
        food_given = 0
        water_given = 0
        if rem_f > 0:
            wf = _withdraw_from_authorized(conn, accts, "food", rem_f)
            if wf:
                food_given = sum(q for _, q in wf)
                for acct, q in wf:
                    emit_fn("LEDGER_TRANSFER", {"ledger_id": ids.next_id("ledger"), "debit_account": acct, "credit_account": "sink_consumption", "resource_id": "food", "quantity": q, "reason": "care_dependent_food"}, actor_id=cid, target_ids=[dep["id"]], cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        if rem_w > 0:
            ww = _withdraw_from_authorized(conn, accts, "water", rem_w)
            if ww:
                water_given = sum(q for _, q in ww)
                for acct, q in ww:
                    emit_fn("LEDGER_TRANSFER", {"ledger_id": ids.next_id("ledger"), "debit_account": acct, "credit_account": "sink_consumption", "resource_id": "water", "quantity": q, "reason": "care_dependent_water"}, actor_id=cid, target_ids=[dep["id"]], cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        if food_given == 0 and water_given == 0 and dep["social_deficit_milli"] < 100:
            return False, "no_care_supplies_or_need", 200, None
        new_h = max(0, dep["hunger_milli"] - ((bundle.balance["needs"]["food_ration_relief_milli"] * food_given) // max_f if food_given else 0))
        new_t = max(0, dep["thirst_milli"] - ((bundle.balance["needs"]["water_ration_relief_milli"] * water_given) // max_w if water_given else 0))
        if food_given > 0 or water_given > 0:
            emit_fn("CITIZEN_RATION_CONSUMED", {"citizen_id": dep["id"], "food_milli": food_given, "water_milli": water_given, "hunger_milli": new_h, "thirst_milli": new_t}, actor_id=cid, target_ids=[dep["id"]], cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        emit_fn("CITIZEN_NEEDS_UPDATED", {
            "citizen_id": dep["id"], "hunger_milli": new_h, "thirst_milli": new_t,
            "fatigue_milli": dep["fatigue_milli"], "safety_deficit_milli": dep["safety_deficit_milli"],
            "social_deficit_milli": max(0, dep["social_deficit_milli"] - 200), "health_milli": dep["health_milli"],
            "life_satisfaction_milli": dep["life_satisfaction_milli"],
            "illness_days_remaining": dep["illness_days_remaining"], "illness_daily_damage_milli": dep["illness_daily_damage_milli"],
        }, actor_id=cid, target_ids=[dep["id"]], cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, f"cared_for_{dep['id']}", 780, ("medicine", 8)

    if at == "ADOPT_GUARDIANSHIP":
        child = conn.execute("SELECT * FROM citizen WHERE id = ? AND status != 'dead'", (p["child_id"],)).fetchone()
        if child is None or citizen_age_years(child["birth_day"], day) >= 18:
            return False, "invalid_minor_for_guardianship", 200, None
        if citizen_age_years(c["birth_day"], day) < 18 or not c["household_id"]:
            return False, "guardian_ineligible", 200, None
        living_parent = conn.execute(
            "SELECT 1 FROM lineage l JOIN citizen p_c ON l.parent_id = p_c.id WHERE l.child_id = ? AND p_c.status != 'dead' LIMIT 1",
            (child["id"],),
        ).fetchone()
        if living_parent is not None:
            return False, "child_has_living_guardian_or_parent", 200, None
        emit_fn("GUARDIANSHIP_ADOPTED", {"child_id": child["id"], "guardian_id": cid, "household_id": c["household_id"]}, actor_id=cid, target_ids=[child["id"]], cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, f"adopted_guardianship_{child['id']}", 850, None

    if at == "TRANSFER_PROPERTY":
        ttype = str(p["target_type"])
        to_acct = str(p["to_account_id"])
        if conn.execute("SELECT 1 FROM account WHERE id = ? AND kind != 'source_sink'", (to_acct,)).fetchone() is None:
            return False, "invalid_recipient_account", 200, None
        price = int(p.get("price_cents", 0))
        if ttype == "tile":
            tx, ty = int(p["x"]), int(p["y"])
            tile = conn.execute("SELECT owner_id FROM tile WHERE x = ? AND y = ?", (tx, ty)).fetchone()
            if tile is None or tile["owner_id"] != c["account_id"]:
                return False, "not_tile_owner", 200, None
            if price > 0:
                if get_balance(conn, to_acct, "gold") < price:
                    return False, "recipient_insufficient_gold", 200, None
                emit_fn("LEDGER_TRANSFER", {"ledger_id": ids.next_id("ledger"), "debit_account": to_acct, "credit_account": c["account_id"], "resource_id": "gold", "quantity": price, "reason": "property_transfer"}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            emit_fn("PROPERTY_TRANSFERRED", {"target_type": "tile", "x": tx, "y": ty, "new_owner_account_id": to_acct}, actor_id=cid, tile=(tx, ty), cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            return True, f"transferred_tile_{tx}_{ty}", 760, ("trade", 8)
        elif ttype == "structure":
            sid = str(p["target_id"])
            st = conn.execute("SELECT owner_account_id FROM structure WHERE id = ?", (sid,)).fetchone()
            if st is None or st["owner_account_id"] != c["account_id"]:
                return False, "not_structure_owner", 200, None
            if price > 0:
                if get_balance(conn, to_acct, "gold") < price:
                    return False, "recipient_insufficient_gold", 200, None
                emit_fn("LEDGER_TRANSFER", {"ledger_id": ids.next_id("ledger"), "debit_account": to_acct, "credit_account": c["account_id"], "resource_id": "gold", "quantity": price, "reason": "property_transfer"}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            emit_fn("PROPERTY_TRANSFERRED", {"target_type": "structure", "target_id": sid, "new_owner_account_id": to_acct}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            return True, f"transferred_structure_{sid}", 760, ("trade", 8)
        return False, "invalid_property_type", 200, None

    if at == "OPEN_ESTATE":
        dec_id = str(p["deceased_citizen_id"])
        dec = conn.execute("SELECT status FROM citizen WHERE id = ?", (dec_id,)).fetchone()
        if dec is None or dec["status"] != "dead":
            return False, "citizen_not_dead", 200, None
        existing = conn.execute("SELECT 1 FROM estate WHERE deceased_citizen_id = ?", (dec_id,)).fetchone()
        if existing is not None:
            return False, "estate_already_opened", 200, None
        from genesis.systems.economy import release_citizen_on_death
        release_citizen_on_death(conn, dec_id, emit_fn, ids, root_id)
        return True, f"opened_estate_{dec_id}", 700, None

    if at == "POWER_DISPATCH":
        sid = str(p.get("settlement_id") or c["settlement_id"] or "")
        struct_id = str(p["structure_id"])
        power_req = int(p.get("power_milli", 4000))
        if not sid or not has_operational_knowledge(conn, sid, "electricity"):
            return False, "electricity_not_operational", 200, None
        fac = conn.execute("SELECT * FROM facility WHERE structure_id = ? AND settlement_id = ?", (struct_id, sid)).fetchone()
        pa = conn.execute("SELECT * FROM power_account WHERE settlement_id = ?", (sid,)).fetchone()
        if fac is None or pa is None or pa["stored_milli"] < power_req or power_req <= 0:
            return False, "insufficient_stored_power", 200, None
        emit_fn("POWER_UPDATED", {
            "settlement_id": sid,
            "generated_milli": pa["generated_milli"],
            "stored_milli": pa["stored_milli"] - power_req,
            "consumed_milli": pa["consumed_milli"] + power_req,
            "lost_milli": pa["lost_milli"],
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        emit_fn("FACILITY_STATUS_UPDATED", {
            "structure_id": struct_id, "operational": True, "power_required_milli": fac["power_required_milli"],
            "power_supplied_milli": power_req, "last_used_day": day,
        }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, f"dispatched_power_{struct_id}", 750, ("crafting", 8)

    if at == "APPEAL":
        case_id = str(p["case_id"])
        case = conn.execute("SELECT * FROM justice_case WHERE id = ?", (case_id,)).fetchone()
        if case is None or case["status"] != "closed" or case["verdict"] != "guilty":
            return False, "case_not_appealable", 200, None
        if cid not in (case["accused_id"], case["claimant_id"]):
            return False, "not_case_party", 200, None
        if day - case["created_day"] > 21:
            return False, "appeal_window_expired", 200, None
        emit_fn("CASE_APPEALED", {"case_id": case_id}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, f"appealed_{case_id}", 700, None

    if at == "REPAIR":
        st = conn.execute("SELECT * FROM structure WHERE id = ? AND status != 'ruined'", (p["structure_id"],)).fetchone()
        if st is None or abs(st["x"] - c["x"]) + abs(st["y"] - c["y"]) > 1:
            return False, "structure_unreachable", 200, None
        if st["condition_bp"] >= 10000:
            return False, "already_full_condition", 200, None
        accts = _local_store_accounts(conn, c)
        wp = _withdraw_from_authorized(conn, accts, "wood", 1000)
        if not wp:
            return False, "insufficient_wood_for_repair", 200, None
        for acct, q in wp:
            emit_fn("LEDGER_TRANSFER", {"ledger_id": ids.next_id("ledger"), "debit_account": acct, "credit_account": "sink_conversion", "resource_id": "wood", "quantity": q, "reason": "repair_structure"}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        new_c = min(10000, st["condition_bp"] + 2500)
        emit_fn("STRUCTURE_CONDITION_UPDATED", {"structure_id": st["id"], "condition_bp": new_c, "status": "active"}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, f"repaired_{st['id']}", 740, ("building", 10)

    if at == "LEARN":
        tech_id = str(p["tech_id"])
        if not c["settlement_id"]:
            return False, "no_settlement", 200, None
        rec = conn.execute(
            "SELECT id FROM knowledge_record WHERE settlement_id = ? AND tech_id = ? AND status = 'intact' AND condition_bp >= 2000 LIMIT 1",
            (c["settlement_id"], tech_id),
        ).fetchone()
        if rec is None:
            return False, "no_intact_knowledge_record", 200, None
        cur_k = conn.execute("SELECT points, mastered FROM citizen_knowledge WHERE citizen_id = ? AND tech_id = ?", (cid, tech_id)).fetchone()
        cur_pts = cur_k["points"] if cur_k else 0
        new_pts = min(100, cur_pts + 25)
        mastered = new_pts >= 100
        emit_fn("KNOWLEDGE_TRANSFERRED", {"citizen_id": cid, "tech_id": tech_id, "points": new_pts, "mastered": mastered, "teacher_id": rec["id"]}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, f"studied_record_{tech_id}", 760, ("learning", 12)

    if at == "PETITION":
        inst = conn.execute("SELECT id FROM institution WHERE id = ?", (p["institution_id"],)).fetchone()
        if inst is None:
            return False, "unknown_institution", 200, None
        emit_fn("PETITION_RECORDED", {"institution_id": inst["id"], "topic": str(p.get("topic", "welfare"))[:80]}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
        return True, "petition_submitted", 680, None

    if at in ("TAKE_JOB", "QUIT_JOB", "WORK_JOB", "ACCEPT_TRADE", "CANCEL_ORDER", "LEND", "LEASE_LAND", "COURT", "SEPARATE", "JOIN", "LEAVE", "RESIGN", "INVESTIGATE", "SHARE_IDEA", "DEFEND", "REPLANT", "START_PROJECT", "CANCEL_PROJECT", "PROPOSE_ELECTION", "NOMINATE", "REQUEST_HELP"):
        if at == "CANCEL_ORDER":
            order = conn.execute("SELECT * FROM market_order WHERE id = ? AND actor_id = ? AND status = 'open'", (p["order_id"], cid)).fetchone()
            if order is None:
                return False, "order_not_open", 200, None
            if order["side"] == "sell" and order["qty_remaining"] > 0:
                ref = min(order["qty_remaining"], get_balance(conn, order["escrow_account_id"], order["resource"]))
                if ref > 0:
                    emit_fn("LEDGER_TRANSFER", {"ledger_id": ids.next_id("ledger"), "debit_account": order["escrow_account_id"], "credit_account": c["account_id"], "resource_id": order["resource"], "quantity": ref, "reason": "cancel_order_refund"}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            elif order["side"] == "buy" and order["escrow_cents_remaining"] > 0:
                ref = min(order["escrow_cents_remaining"], get_balance(conn, order["escrow_account_id"], "gold"))
                if ref > 0:
                    emit_fn("LEDGER_TRANSFER", {"ledger_id": ids.next_id("ledger"), "debit_account": order["escrow_account_id"], "credit_account": c["account_id"], "resource_id": "gold", "quantity": ref, "reason": "cancel_order_refund"}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            emit_fn("MARKET_ORDER_CANCELLED", {"order_id": order["id"]}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            return True, "order_cancelled", 650, None
        if at == "LEND":
            target = conn.execute("SELECT * FROM citizen WHERE id = ? AND status != 'dead'", (p["target_id"],)).fetchone()
            amt = int(p["amount_cents"])
            if target is None or amt <= 0 or get_balance(conn, c["account_id"], "gold") < amt:
                return False, "cannot_lend", 200, None
            emit_fn("LEDGER_TRANSFER", {"ledger_id": ids.next_id("ledger"), "debit_account": c["account_id"], "credit_account": target["account_id"], "resource_id": "gold", "quantity": amt, "reason": "loan"}, actor_id=cid, target_ids=[target["id"]], cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            emit_fn("DEBT_CREATED", {"id": ids.next_id("debt"), "creditor_account_id": c["account_id"], "debtor_account_id": target["account_id"], "amount_cents": amt, "due_day": day + int(p.get("duration_days", 30))}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            return True, "loan_issued", 700, ("trade", 6)
        if at in ("JOIN", "LEAVE"):
            inst = conn.execute("SELECT * FROM institution WHERE id = ?", (p["institution_id"],)).fetchone()
            if inst is None:
                return False, "unknown_institution", 200, None
            members = json.loads(inst["member_ids_json"])
            if at == "JOIN" and cid not in members:
                members.append(cid)
                emit_fn("INSTITUTION_MEMBERSHIP_CHANGED", {"institution_id": inst["id"], "citizen_id": cid, "action": "join", "member_ids": members}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
                return True, "joined_institution", 700, None
            if at == "LEAVE" and cid in members:
                members.remove(cid)
                emit_fn("INSTITUTION_MEMBERSHIP_CHANGED", {"institution_id": inst["id"], "citizen_id": cid, "action": "leave", "member_ids": members}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
                return True, "left_institution", 650, None
            return False, "membership_unchanged", 200, None
        if at == "PROPOSE_ELECTION":
            inst = conn.execute("SELECT * FROM institution WHERE id = ?", (p["institution_id"],)).fetchone()
            if inst is None or cid not in json.loads(inst["member_ids_json"]):
                return False, "not_institution_member", 200, None
            prop_id = ids.next_id("proposal")
            emit_fn("PROPOSAL_CREATED", {"id": prop_id, "kind": "election", "initiator_id": cid, "institution_id": inst["id"], "targets": [], "terms": {}, "expiry_day": day + 7}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            return True, f"proposed_election_{prop_id}", 720, ("leadership", 8)
        if at == "REPLANT":
            tx, ty = int(p["x"]), int(p["y"])
            if abs(tx - c["x"]) + abs(ty - c["y"]) > 1:
                return False, "out_of_range", 200, None
            t = conn.execute("SELECT * FROM tile WHERE x = ? AND y = ? AND biome = 'forest'", (tx, ty)).fetchone()
            if t is None:
                return False, "not_forest_tile", 200, None
            accts = _local_store_accounts(conn, c)
            wp = _withdraw_from_authorized(conn, accts, "seed", 1000)
            if not wp:
                return False, "insufficient_seed", 200, None
            for acct, q in wp:
                emit_fn("LEDGER_TRANSFER", {"ledger_id": ids.next_id("ledger"), "debit_account": acct, "credit_account": "sink_conversion", "resource_id": "seed", "quantity": q, "reason": "replant_forest"}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            nt = dict(t)
            nt["replant_days_remaining"] = bundle.balance["environment"]["replant_growth_days"]
            emit_fn("TILE_ENVIRONMENT_UPDATED", nt, actor_id=cid, tile=(tx, ty), cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            return True, "replanted_forest", 740, ("farming", 8)
        if at == "INVESTIGATE":
            case = conn.execute("SELECT * FROM justice_case WHERE id = ? AND status IN ('open', 'appealed')", (p["case_id"],)).fetchone()
            if case is None:
                return False, "case_not_open", 200, None
            emit_fn("EVIDENCE_ADDED", {
                "id": ids.next_id("evidence"), "case_id": case["id"], "kind": "direct_physical",
                "source_id": cid, "source_event_id": cause_id, "confidence_milli": int(p.get("confidence_milli", 800)),
            }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            return True, f"investigated_{case['id']}", 720, None
        if at == "TAKE_JOB":
            emp = str(p["employer_account_id"])
            wage = int(p.get("daily_wage_cents", 20))
            if conn.execute("SELECT 1 FROM account WHERE id = ? AND kind != 'source_sink'", (emp,)).fetchone() is None or wage < 0:
                return False, "invalid_employer", 200, None
            emit_fn("JOB_CONTRACT_CREATED", {
                "id": ids.next_id("job_contract"), "employer_account_id": emp, "worker_id": cid,
                "job_kind": str(p.get("job_kind", "laborer")), "daily_wage_cents": wage, "end_day": day + int(p.get("duration_days", 30)),
            }, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            return True, "took_job", 720, None
        if at == "QUIT_JOB":
            jc = conn.execute("SELECT id FROM job_contract WHERE worker_id = ? AND status = 'active' LIMIT 1", (cid,)).fetchone()
            if jc is None:
                return False, "no_active_job", 200, None
            emit_fn("JOB_CONTRACT_ENDED", {"contract_id": jc["id"], "worker_id": cid, "status": "quit"}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            return True, "quit_job", 620, None
        if at == "WORK_JOB":
            jc = conn.execute("SELECT * FROM job_contract WHERE worker_id = ? AND status = 'active' LIMIT 1", (cid,)).fetchone()
            if jc is None:
                return False, "no_active_job", 200, None
            wage = min(jc["daily_wage_cents"], get_balance(conn, jc["employer_account_id"], "gold"))
            if wage > 0:
                emit_fn("LEDGER_TRANSFER", {"ledger_id": ids.next_id("ledger"), "debit_account": jc["employer_account_id"], "credit_account": c["account_id"], "resource_id": "gold", "quantity": wage, "reason": "job_wage"}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            return True, "worked_job", 740, ("crafting", 8)
        if at == "LEASE_LAND":
            tx, ty = int(p["x"]), int(p["y"])
            rent = int(p["daily_rent_cents"])
            tile = conn.execute("SELECT owner_id FROM tile WHERE x = ? AND y = ?", (tx, ty)).fetchone()
            if tile is None or not tile["owner_id"] or rent < 0 or get_balance(conn, c["account_id"], "gold") < rent:
                return False, "cannot_lease_land", 200, None
            if rent > 0:
                emit_fn("LEDGER_TRANSFER", {"ledger_id": ids.next_id("ledger"), "debit_account": c["account_id"], "credit_account": tile["owner_id"], "resource_id": "gold", "quantity": rent, "reason": "land_lease"}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            emit_fn("LEASE_CREATED", {"id": ids.next_id("lease"), "lessor_account_id": tile["owner_id"], "lessee_account_id": c["account_id"], "target_type": "tile", "target_id": f"{tx},{ty}", "daily_rent_cents": rent, "end_day": day + int(p.get("duration_days", 30))}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            return True, "leased_land", 700, None
        if at in ("REQUEST_HELP", "COURT", "SEPARATE", "RESIGN", "SHARE_IDEA", "DEFEND", "ACCEPT_TRADE", "START_PROJECT", "CANCEL_PROJECT", "NOMINATE"):
            if at == "SEPARATE" and "target_id" in p:
                update_relationship_edge(conn, cid, str(p["target_id"]), day, emit_fn, [cause_id], root_id, is_partner=False, evidence_event_id=cause_id)
                update_relationship_edge(conn, str(p["target_id"]), cid, day, emit_fn, [cause_id], root_id, is_partner=False, evidence_event_id=cause_id)
            elif at in ("COURT", "REQUEST_HELP", "SHARE_IDEA") and "target_id" in p:
                tid = str(p["target_id"])
                tgt = conn.execute("SELECT id FROM citizen WHERE id = ? AND status != 'dead'", (tid,)).fetchone()
                if tgt is None:
                    return False, "target_missing", 200, None
                update_relationship_edge(conn, cid, tid, day, emit_fn, [cause_id], root_id, affection_delta=150 if at == "COURT" else 50, familiarity_delta=150, evidence_event_id=cause_id)
            elif at == "CANCEL_PROJECT" and "task_id" in p:
                task = conn.execute("SELECT * FROM task WHERE id = ? AND status = 'active'", (p["task_id"],)).fetchone()
                if task is None:
                    return False, "task_not_active", 200, None
                if task["reserved_account_id"]:
                    for bal in conn.execute("SELECT resource_id, quantity FROM balance WHERE account_id = ? AND quantity > 0", (task["reserved_account_id"],)).fetchall():
                        emit_fn("LEDGER_TRANSFER", {"ledger_id": ids.next_id("ledger"), "debit_account": task["reserved_account_id"], "credit_account": c["account_id"], "resource_id": bal["resource_id"], "quantity": bal["quantity"], "reason": "cancel_project_refund"}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
                emit_fn("TASK_CANCELLED", {"task_id": task["id"]}, actor_id=cid, cause_ids=[cause_id], root_id=root_id, batch_id=batch_id)
            return True, f"completed_{at.lower()}", 680, None

    return False, f"unhandled_action_{at}", 200, None
