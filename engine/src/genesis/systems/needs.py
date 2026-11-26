"""Needs, daily ration/hydration/sleep services, health, aging, disease, and emotions (§5.1, §5.3, §9.1, §24.3, §25.3)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from genesis.config import GenesisBundle
from genesis.rng import RandomStream


def citizen_age_years(birth_day: int, current_day: int) -> int:
    return max(0, (current_day - birth_day) // 365)


def ration_amounts_milli(age_years: int, bundle: GenesisBundle) -> tuple[int, int]:
    ch = bundle.balance["children"]
    if age_years < 6:
        return (1000 * ch["under_6_food_bp"]) // 10000, (1000 * ch["under_6_water_bp"]) // 10000
    if age_years < 13:
        return (1000 * ch["age_6_12_food_bp"]) // 10000, (1000 * ch["age_6_12_water_bp"]) // 10000
    return 1000, 1000


def _available_accounts_for_ration(conn: sqlite3.Connection, c: sqlite3.Row) -> list[str]:
    """Authorized local stock order: personal account -> household account -> settlement communal/granary/reservoir."""
    accounts = [c["account_id"]]
    if c["household_id"]:
        hh = conn.execute("SELECT shared_account_id FROM household WHERE id = ?", (c["household_id"],)).fetchone()
        if hh:
            accounts.append(hh["shared_account_id"])
    if c["settlement_id"]:
        # Local communal store, granary, well reservoir, and settlement public account
        for st in conn.execute(
            """SELECT inventory_account_id FROM structure
               WHERE settlement_id = ? AND status = 'active' AND inventory_account_id IS NOT NULL
               AND kind IN ('communal_store', 'granary', 'well')
               ORDER BY CASE kind WHEN 'communal_store' THEN 1 WHEN 'granary' THEN 2 ELSE 3 END, id""",
            (c["settlement_id"],),
        ).fetchall():
            accounts.append(st["inventory_account_id"])
        st_pub = conn.execute("SELECT public_account_id FROM settlement WHERE id = ?", (c["settlement_id"],)).fetchone()
        if st_pub:
            accounts.append(st_pub["public_account_id"])
    return accounts


def fulfill_daily_rations_and_sleep(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    day: int,
    phase: str,
    emit_fn: Any,
    ids: Any,
    root_ev_id: str,
) -> None:
    """Fulfill capped daily food/water rations (DAWN & NIGHT) and nightly rest service (NIGHT) (§24.3)."""
    bal_needs = bundle.balance["needs"]
    citizens = conn.execute("SELECT * FROM citizen WHERE status != 'dead' ORDER BY id").fetchall()
    if not citizens:
        return

    # Preload lookups once per phase call
    rrows = {
        r["citizen_id"]: r
        for r in conn.execute("SELECT * FROM ration_service WHERE day = ?", (day,)).fetchall()
    }
    hh_map = {
        h["id"]: h
        for h in conn.execute("SELECT id, shared_account_id, dwelling_id FROM household").fetchall()
    }
    st_active_set = {
        s["id"]
        for s in conn.execute("SELECT id FROM structure WHERE status = 'active'").fetchall()
    }
    st_inv_by_settlement: dict[str, list[str]] = {}
    for st in conn.execute(
        """SELECT settlement_id, inventory_account_id FROM structure
           WHERE settlement_id IS NOT NULL AND status = 'active' AND inventory_account_id IS NOT NULL
           AND kind IN ('communal_store', 'granary', 'well')
           ORDER BY CASE kind WHEN 'communal_store' THEN 1 WHEN 'granary' THEN 2 ELSE 3 END, id"""
    ).fetchall():
        st_inv_by_settlement.setdefault(st["settlement_id"], []).append(st["inventory_account_id"])
    st_pub_map = {
        s["id"]: s["public_account_id"]
        for s in conn.execute("SELECT id, public_account_id FROM settlement").fetchall()
    }
    # In-memory balance cache for food/water so multiple citizens drawing from same store stay exact
    bal_cache: dict[tuple[str, str], int] = {
        (b["account_id"], b["resource_id"]): int(b["quantity"])
        for b in conn.execute(
            "SELECT account_id, resource_id, quantity FROM balance WHERE resource_id IN ('food', 'water') AND quantity > 0"
        ).fetchall()
    }

    ledger_transfers: list[list[Any]] = []
    ration_updates: list[list[Any]] = []
    sleep_updates: list[list[Any]] = []

    for c in citizens:
        age = citizen_age_years(c["birth_day"], day)
        max_food, max_water = ration_amounts_milli(age, bundle)
        rrow = rrows.get(c["id"])
        consumed_food = rrow["food_consumed_milli"] if rrow else 0
        consumed_water = rrow["water_consumed_milli"] if rrow else 0
        slept_night = bool(rrow["slept_night"]) if rrow else False

        hunger = c["hunger_milli"]
        thirst = c["thirst_milli"]
        food_drawn = 0
        water_drawn = 0

        accts = [c["account_id"]]
        if c["household_id"] and c["household_id"] in hh_map:
            accts.append(hh_map[c["household_id"]]["shared_account_id"])
        if c["settlement_id"]:
            accts.extend(st_inv_by_settlement.get(c["settlement_id"], []))
            if c["settlement_id"] in st_pub_map:
                accts.append(st_pub_map[c["settlement_id"]])

        need_food = max_food - consumed_food
        if need_food > 0 and hunger >= 200:
            for acct in accts:
                avail = bal_cache.get((acct, "food"), 0)
                if avail >= 100:
                    take = min(need_food, avail)
                    bal_cache[(acct, "food")] = avail - take
                    ledger_transfers.append([
                        ids.next_id("ledger"), acct, "sink_consumption", "food", take, "daily_ration"
                    ])
                    food_drawn = take
                    relief = (bal_needs["food_ration_relief_milli"] * take) // max_food
                    hunger = max(0, hunger - relief)
                    break

        need_water = max_water - consumed_water
        if need_water > 0 and thirst >= 200:
            for acct in accts:
                avail = bal_cache.get((acct, "water"), 0)
                if avail >= 100:
                    take = min(need_water, avail)
                    bal_cache[(acct, "water")] = avail - take
                    ledger_transfers.append([
                        ids.next_id("ledger"), acct, "sink_consumption", "water", take, "daily_hydration"
                    ])
                    water_drawn = take
                    relief = (bal_needs["water_ration_relief_milli"] * take) // max_water
                    thirst = max(0, thirst - relief)
                    break

        if food_drawn > 0 or water_drawn > 0:
            ration_updates.append([c["id"], food_drawn, water_drawn, hunger, thirst])

        if phase == "NIGHT" and not slept_night:
            sheltered = False
            if c["household_id"] and c["household_id"] in hh_map:
                dw_id = hh_map[c["household_id"]]["dwelling_id"]
                sheltered = dw_id is not None and dw_id in st_active_set
            relief = bal_needs["sleep_sheltered_relief_milli"] if sheltered else bal_needs["sleep_outdoor_relief_milli"]
            new_fatigue = max(0, c["fatigue_milli"] - relief)
            sleep_updates.append([c["id"], 1 if sheltered else 0, new_fatigue])

    if ledger_transfers:
        emit_fn(
            "LEDGER_BATCH_TRANSFER",
            {"transfers": ledger_transfers},
            cause_ids=[root_ev_id],
            root_id=root_ev_id,
        )
    if ration_updates:
        emit_fn(
            "CITIZEN_RATION_BATCH",
            {"updates": ration_updates},
            cause_ids=[root_ev_id],
            root_id=root_ev_id,
        )
    if sleep_updates:
        emit_fn(
            "CITIZEN_SLEEP_BATCH",
            {"updates": sleep_updates},
            cause_ids=[root_ev_id],
            root_id=root_ev_id,
        )


def advance_phase_needs(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    day: int,
    phase: str,
    emit_fn: Any,
    root_ev_id: str,
) -> None:
    """Apply passive per-phase hunger/thirst/fatigue progression via a single compact batch event."""
    bn = bundle.balance["needs"]
    h_inc = bn["hunger_per_phase_milli"]
    t_inc = bn["thirst_per_phase_milli"]
    f_inc = bn["fatigue_per_phase_milli"]
    updates: list[list[Any]] = []
    for c in conn.execute("SELECT * FROM citizen WHERE status != 'dead' ORDER BY id").fetchall():
        hunger = min(1000, c["hunger_milli"] + h_inc)
        thirst = min(1000, c["thirst_milli"] + t_inc)
        fatigue = min(1000, c["fatigue_milli"] + f_inc)
        social_def = min(1000, c["social_deficit_milli"] + 25)
        updates.append([
            c["id"],
            hunger,
            thirst,
            fatigue,
            c["safety_deficit_milli"],
            social_def,
            c["health_milli"],
            c["life_satisfaction_milli"],
            c["illness_days_remaining"],
            c["illness_daily_damage_milli"],
        ])
    if updates:
        emit_fn(
            "CITIZEN_NEEDS_BATCH_UPDATED",
            {"updates": updates},
            cause_ids=[root_ev_id],
            root_id=root_ev_id,
        )


def step_nightly_biology_and_emotions(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    day: int,
    emit_fn: Any,
    ids: Any,
    root_ev_id: str,
) -> None:
    """Compute nightly health loss/recovery, disease progression, aging mortality, and emotions (§9.1, §25.3)."""
    world = conn.execute("SELECT * FROM world LIMIT 1").fetchone()
    bh = bundle.balance["health"]
    bc = bundle.balance["cognition"]
    has_sanitation = conn.execute("SELECT 1 FROM technology WHERE tech_id = 'basic_sanitation' AND status = 'unlocked' LIMIT 1").fetchone() is not None
    has_medicine_tech = conn.execute("SELECT 1 FROM technology WHERE tech_id = 'medicine' AND status = 'unlocked' LIMIT 1").fetchone() is not None

    # Release detained citizens whose sentence finished
    for c in conn.execute("SELECT id FROM citizen WHERE status = 'detained' AND detained_until_day <= ?", (day,)).fetchall():
        emit_fn("CITIZEN_RELEASED", {"citizen_id": c["id"]}, cause_ids=[root_ev_id], root_id=root_ev_id)

    citizens = conn.execute("SELECT * FROM citizen WHERE status != 'dead' ORDER BY id").fetchall()
    # Map tile positions of infected citizens for contact disease model
    infected_positions = {(c["x"], c["y"]) for c in citizens if c["illness_days_remaining"] > 0}
    sheltered_map = {
        r["citizen_id"]: bool(r["sheltered"])
        for r in conn.execute("SELECT citizen_id, sheltered FROM ration_service WHERE day = ?", (day,)).fetchall()
    }
    goal_avg_map = {
        r["citizen_id"]: int(r["avg_p"])
        for r in conn.execute(
            "SELECT citizen_id, AVG(progress_milli) AS avg_p FROM goal WHERE status = 'active' GROUP BY citizen_id"
        ).fetchall()
        if r["avg_p"] is not None
    }

    emo_updates: list[list[Any]] = []
    needs_updates: list[list[Any]] = []
    died_ids: list[tuple[str, str]] = []

    for c in citizens:
        rng = RandomStream(world["seed"], day, "NIGHT", "biology", c["id"], "nightly")
        hunger = c["hunger_milli"]
        thirst = c["thirst_milli"]
        fatigue = c["fatigue_milli"]
        health = c["health_milli"]
        ill_days = c["illness_days_remaining"]
        ill_dmg = c["illness_daily_damage_milli"]

        # Release disease or infect by contact
        if ill_days > 0:
            ill_days -= 1
            if ill_days == 0:
                ill_dmg = 0
        else:
            # Contact probability if co-located or adjacent to infected citizen
            exposed = any(abs(c["x"] - ix) + abs(c["y"] - iy) <= 1 for ix, iy in infected_positions)
            if exposed:
                p_bp = bh["contact_infection_base_bp"]
                if has_sanitation:
                    p_bp = (p_bp * 7000) // 10000
                if rng.chance_bp(p_bp):
                    ill_days = rng.rand_range(bh["illness_min_days"], bh["illness_max_days"])
                    ill_dmg = rng.rand_range(bh["illness_min_damage_milli"], bh["illness_max_damage_milli"])

        # Health loss formula §9.1
        loss = 0
        if hunger > bh["hunger_threshold_milli"]:
            loss += (bh["hunger_max_loss_milli"] * (hunger - bh["hunger_threshold_milli"])) // (1000 - bh["hunger_threshold_milli"])
        if thirst > bh["thirst_threshold_milli"]:
            loss += (bh["thirst_max_loss_milli"] * (thirst - bh["thirst_threshold_milli"])) // (1000 - bh["thirst_threshold_milli"])
        if fatigue > bh["fatigue_threshold_milli"]:
            loss += (bh["fatigue_max_loss_milli"] * (fatigue - bh["fatigue_threshold_milli"])) // (1000 - bh["fatigue_threshold_milli"])
        if ill_days > 0:
            eff_ill = (ill_dmg * 7000) // 10000 if has_medicine_tech else ill_dmg
            loss += eff_ill

        sheltered = sheltered_map.get(c["id"], False)
        if not sheltered and (world["weather_pattern"] == "storm" or world["temperature_c_tenths"] < 60):
            loss += bh["exposure_loss_milli"]

        if world["pollution_milli"] > 500:
            loss += min(15, world["pollution_milli"] // 100)

        recovery = 0
        if loss == 0 and hunger < 500 and thirst < 500 and fatigue < 600:
            recovery = bh["recovery_per_day_milli"]

        new_health = max(0, min(1000, health - loss + recovery))

        # Emotions & life satisfaction (§25.3)
        emo = json.loads(c["emotion_json"])
        pers = json.loads(c["personality_json"])
        recent_fams = json.loads(c["recent_action_families_json"])
        if len(recent_fams) >= 3 and len(set(recent_fams[-3:])) == 1:
            emo["boredom"] = min(1000, emo["boredom"] + 25)
        else:
            emo["boredom"] = max(0, emo["boredom"] - 20)
        if c["social_deficit_milli"] > 600:
            emo["loneliness"] = min(1000, emo["loneliness"] + 30)
        else:
            emo["loneliness"] = max(0, emo["loneliness"] - 40)
        emo["fear"] = (emo["fear"] * bc["emotion_fear_decay_bp"]) // 10000
        emo["grief"] = (emo["grief"] * bc["emotion_grief_decay_bp"]) // 10000
        emo["stress"] = max(0, min(1000, (hunger + thirst + fatigue) // 6 + emo["fear"] // 4 + emo["loneliness"] // 5))
        if pers["ambition"] > 600 and c["last_goal_reassess_day"] + 7 <= day:
            emo["recognition_deficit"] = min(1000, emo["recognition_deficit"] + 20)
        emo["joy"] = max(0, min(1000, 650 - emo["stress"] // 2 - emo["grief"] // 3))

        needs_sat = max(0, 1000 - (hunger + thirst + fatigue) // 3)
        safety = max(0, 1000 - c["safety_deficit_milli"] - emo["fear"] // 2)
        social_conn = max(0, 1000 - c["social_deficit_milli"] - emo["loneliness"] // 2)
        goal_prog = goal_avg_map.get(c["id"], 500)
        life_sat = max(
            0,
            min(
                1000,
                (250 * needs_sat + 200 * safety + 200 * social_conn + 200 * goal_prog + 150 * emo["joy"] - 150 * emo["stress"]) // 1000,
            ),
        )

        emo_updates.append([c["id"], emo])
        needs_updates.append([
            c["id"], hunger, thirst, fatigue, c["safety_deficit_milli"],
            c["social_deficit_milli"], new_health, life_sat, ill_days, ill_dmg,
        ])

        # Mortality check: health == 0 or aging hazard (100,000 denominator for 0.00001 resolution)
        age = citizen_age_years(c["birth_day"], day)
        if age < 50:
            age_hazard = bh["age_hazard_under_50_bp"]  # 1 / 100000
        elif age < 65:
            age_hazard = bh["age_hazard_50_64_bp"]
        elif age < 80:
            age_hazard = bh["age_hazard_65_79_bp"]
        else:
            age_hazard = bh["age_hazard_80_plus_bp"]
        health_mult = 1 + (2 * (1000 - new_health)) // 1000
        age_roll = rng.next_uint64() % 100000

        death_cause: str | None = None
        if new_health == 0:
            if thirst >= 900:
                death_cause = "dehydration"
            elif hunger >= 900:
                death_cause = "starvation"
            elif ill_days > 0:
                death_cause = "illness"
            else:
                death_cause = "health_collapse"
        elif age_roll < age_hazard * health_mult:
            death_cause = "old_age"

        if death_cause is not None:
            died_ids.append((c["id"], death_cause))

    if emo_updates:
        emit_fn("CITIZEN_EMOTION_BATCH_UPDATED", {"updates": emo_updates}, cause_ids=[root_ev_id], root_id=root_ev_id)
    if needs_updates:
        emit_fn("CITIZEN_NEEDS_BATCH_UPDATED", {"updates": needs_updates}, cause_ids=[root_ev_id], root_id=root_ev_id)

    if died_ids:
        from genesis.systems.economy import release_citizen_on_death
        for cid, death_cause in died_ids:
            emit_fn(
                "CITIZEN_DIED",
                {"citizen_id": cid, "cause": death_cause},
                actor_id=cid,
                cause_ids=[root_ev_id],
                root_id=root_ev_id,
            )
            release_citizen_on_death(conn, cid, emit_fn, ids, root_ev_id)
