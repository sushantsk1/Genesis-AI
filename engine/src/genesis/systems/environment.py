"""Daily weather, environment, resource regeneration, crops, spoilage, decay, and ecology (§7, §25.1, §25.5)."""

from __future__ import annotations

import sqlite3
from typing import Any

from genesis.clock import day_to_calendar
from genesis.config import GenesisBundle
from genesis.rng import RandomStream

SEASON_WEATHER_WEIGHTS: dict[str, tuple[tuple[str, int], ...]] = {
    "spring": (("clear", 4000), ("cloud", 2500), ("rain", 3000), ("storm", 500)),
    "summer": (("clear", 5500), ("cloud", 2000), ("rain", 2000), ("storm", 500)),
    "autumn": (("clear", 4000), ("cloud", 3000), ("rain", 2500), ("storm", 500)),
    "winter": (("clear", 3500), ("cloud", 3500), ("rain", 2500), ("storm", 500)),
}

SEASON_BASE_TEMP_TENTHS: dict[str, int] = {
    "spring": 180,
    "summer": 280,
    "autumn": 150,
    "winter": 50,
}


def step_daily_environment(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    day: int,
    emit_fn: Any,
    ids: Any,
    root_ev_id: str,
) -> None:
    """Update weather, moisture, drought/flood, forest regen, wildlife, pollution, crops, spoilage, and decay."""
    world = conn.execute("SELECT * FROM world LIMIT 1").fetchone()
    bal_env = bundle.balance["environment"]
    bal_econ = bundle.balance["economy"]
    _, season, _ = day_to_calendar(day)
    rng = RandomStream(world["seed"], day, "DAWN", "environment", "world", "daily")

    # 1. Markov weather
    cur_pattern = world["weather_pattern"]
    if rng.chance_bp(bal_env["weather_persistence_bp"]):
        new_pattern = cur_pattern
    else:
        roll = rng.rand_bp()
        acc = 0
        new_pattern = "clear"
        for pat, weight in SEASON_WEATHER_WEIGHTS[season]:
            acc += weight
            if roll < acc:
                new_pattern = pat
                break

    temp_tenths = SEASON_BASE_TEMP_TENTHS[season] + rng.rand_range(-40, 40)
    moist_delta = {"clear": -40, "cloud": 0, "rain": 150, "storm": 250}[new_pattern]
    new_moist = max(0, min(1000, world["global_moisture_milli"] + moist_delta))
    drought_streak = world["drought_streak_days"] + 1 if new_moist < 200 else 0
    flood_streak = world["flood_streak_days"] + 1 if new_moist > 900 else 0

    emit_fn(
        "WEATHER_UPDATED",
        {
            "weather_pattern": new_pattern,
            "temperature_c_tenths": temp_tenths,
            "global_moisture_milli": new_moist,
            "drought_streak_days": drought_streak,
            "flood_streak_days": flood_streak,
            "drought_active": drought_streak >= 7,
            "flood_active": flood_streak >= 3 and rng.chance_bp(3500),
        },
        cause_ids=[root_ev_id],
        root_id=root_ev_id,
    )

    # 2. Forest regeneration & deforestation check (indexed queries avoiding 16k full-table scan)
    forest_max = bal_env["forest_initial_stock"] * 1000
    regen_rate = bal_env["forest_regen_milli_per_day"]
    regen_tiles = conn.execute(
        """SELECT * FROM tile WHERE biome = 'forest' AND wood_stock_milli > 0 AND wood_stock_milli < ?
           UNION
           SELECT * FROM tile WHERE replant_days_remaining > 0""",
        (forest_max,),
    ).fetchall()
    tile_updates: list[list[Any]] = []
    for t in regen_tiles:
        replant = t["replant_days_remaining"]
        wood = t["wood_stock_milli"]
        if replant > 0:
            replant -= 1
            if replant == 0:
                wood = max(wood, 2000)
        elif wood > 0 and new_moist >= 300:
            wood = min(forest_max, wood + regen_rate)
        if replant != t["replant_days_remaining"] or wood != t["wood_stock_milli"] or new_moist != t["moisture_milli"]:
            tile_updates.append([
                t["x"],
                t["y"],
                new_moist,
                t["fertility_milli"],
                wood,
                t["stone_stock_milli"],
                t["iron_ore_stock_milli"],
                t["gold_ore_stock_milli"],
                t["water_stock_milli"],
                replant,
            ])
    if tile_updates:
        emit_fn(
            "TILE_ENVIRONMENT_BATCH_UPDATED",
            {"updates": tile_updates},
            cause_ids=[root_ev_id],
            root_id=root_ev_id,
        )

    # 3. Wildlife logistic growth (integer milliunits -> discrete stock)
    w_stock = world["wildlife_stock"]
    w_cap = world["wildlife_capacity"]
    if w_stock > 0 and w_cap > 0:
        # floor(0.02 * stock * (1 - stock/cap))
        growth_num = bal_env["wildlife_growth_rate_bp"] * w_stock * max(0, w_cap - w_stock)
        growth = growth_num // (10000 * w_cap)
        if growth == 0 and w_stock < w_cap and rng.chance_bp((bal_env["wildlife_growth_rate_bp"] * (w_cap - w_stock)) // w_cap):
            growth = 1
        new_w = min(w_cap, w_stock + growth)
        if new_w != w_stock:
            emit_fn("WILDLIFE_UPDATED", {"wildlife_stock": new_w, "wildlife_capacity": w_cap}, cause_ids=[root_ev_id], root_id=root_ev_id)

    # 4. Pollution dissipation 0.5%/day
    pol = world["pollution_milli"]
    if pol > 0:
        loss = max(1, (pol * bal_env["pollution_daily_dissipation_bp"]) // 10000)
        emit_fn("POLLUTION_UPDATED", {"pollution_milli": max(0, pol - loss)}, cause_ids=[root_ev_id], root_id=root_ev_id)

    # 5. Well daily potable water replenishment (up to 35 units/day, capped by reservoir capacity)
    well_daily_milli = bal_env["well_daily_water_units"] * 1000
    if drought_streak >= 7:
        well_daily_milli = well_daily_milli // 2
    for well in conn.execute("SELECT * FROM structure WHERE kind = 'well' AND status = 'active'").fetchall():
        inv_acct = well["inventory_account_id"]
        if not inv_acct:
            continue
        bal_row = conn.execute("SELECT quantity FROM balance WHERE account_id = ? AND resource_id = 'water'", (inv_acct,)).fetchone()
        cur_w = bal_row["quantity"] if bal_row else 0
        cap_w = bundle.world.capacities.potable_reservoir_water_units * 1000
        add_w = min(well_daily_milli, max(0, cap_w - cur_w))
        if add_w > 0:
            emit_fn(
                "LEDGER_TRANSFER",
                {
                    "ledger_id": ids.next_id("ledger"),
                    "debit_account": "src_growth",
                    "credit_account": inv_acct,
                    "resource_id": "water",
                    "quantity": add_w,
                    "reason": "well_recharge",
                },
                cause_ids=[root_ev_id],
                root_id=root_ev_id,
            )

    # 6. Active crops daily growth progression (§25.1)
    has_irrigation = conn.execute("SELECT 1 FROM technology WHERE tech_id = 'irrigation' AND status = 'unlocked' LIMIT 1").fetchone() is not None
    crop_moist = max(new_moist, 600) if has_irrigation else new_moist
    req_growth = bal_econ["crop_growth_units_required"]
    req_tend = bal_econ["crop_tending_days_required"]
    crop_updates: list[list[Any]] = []
    for crop in conn.execute("SELECT * FROM crop WHERE status IN ('growing', 'ready')").fetchall():
        if crop["status"] == "ready":
            continue
        g = crop["growth_units"]
        dmg = crop["damage_milli"]
        if crop_moist >= 300 and temp_tenths >= 50:
            g += 1
        elif crop_moist < 200:
            dmg = min(1000, dmg + 80)
        new_status = "ready" if (g >= req_growth and crop["tended_days"] >= req_tend) else "growing"
        if dmg >= 900:
            emit_fn("CROP_FAILED", {"crop_id": crop["id"], "reason": "drought_or_frost"}, cause_ids=[root_ev_id], root_id=root_ev_id)
        else:
            crop_updates.append([
                crop["id"], g, crop["tended_days"], crop["last_tended_day"], crop_moist, dmg, new_status,
            ])
    if crop_updates:
        emit_fn("CROP_PROGRESSED_BATCH", {"updates": crop_updates}, cause_ids=[root_ev_id], root_id=root_ev_id)

    # 7. Food spoilage with fixed-point carry (§8.1)
    granary_accts = {
        r["inventory_account_id"]
        for r in conn.execute("SELECT inventory_account_id FROM structure WHERE kind = 'granary' AND inventory_account_id IS NOT NULL").fetchall()
    }
    carry_updates: list[list[Any]] = []
    spoil_transfers: list[list[Any]] = []
    for row in conn.execute(
        """SELECT b.account_id, b.quantity, b.carry_milli
           FROM balance b JOIN account a ON b.account_id = a.id
           WHERE b.resource_id = 'food' AND b.quantity > 0 AND a.kind != 'source_sink'
           ORDER BY b.account_id"""
    ).fetchall():
        bp = bal_econ["food_spoilage_granary_bp"] if row["account_id"] in granary_accts else bal_econ["food_spoilage_exposed_bp"]
        total_bp = row["quantity"] * bp + row["carry_milli"]
        spoil_qty = total_bp // 10000
        new_carry = total_bp % 10000
        if new_carry != row["carry_milli"]:
            carry_updates.append([row["account_id"], "food", new_carry])
        spoil_qty = min(spoil_qty, row["quantity"])
        if spoil_qty > 0:
            spoil_transfers.append([ids.next_id("ledger"), row["account_id"], "sink_decay", "food", spoil_qty, "spoilage"])

    if carry_updates:
        emit_fn("SPOILAGE_CARRY_BATCH_UPDATED", {"updates": carry_updates}, cause_ids=[root_ev_id], root_id=root_ev_id)
    if spoil_transfers:
        emit_fn("LEDGER_BATCH_TRANSFER", {"transfers": spoil_transfers}, cause_ids=[root_ev_id], root_id=root_ev_id)

    # 8. Structure daily decay (0.05% default, masonry reduces 30%, storm exposure extra)
    has_masonry = conn.execute("SELECT 1 FROM technology WHERE tech_id = 'masonry' AND status = 'unlocked' LIMIT 1").fetchone() is not None
    struct_updates: list[list[Any]] = []
    for s in conn.execute("SELECT * FROM structure WHERE status IN ('active', 'unusable') ORDER BY id").fetchall():
        bdef = bundle.content.buildings.get(s["kind"])
        base_decay = bdef.daily_decay_bp if bdef else bal_econ["building_daily_decay_bp"]
        if has_masonry:
            base_decay = max(1, (base_decay * 7000) // 10000)
        if new_pattern == "storm":
            base_decay += 15
        new_cond = max(0, s["condition_bp"] - base_decay)
        new_status = "ruined" if new_cond == 0 else ("unusable" if new_cond < bal_econ["building_unusable_condition_bp"] else "active")
        if new_cond != s["condition_bp"] or new_status != s["status"]:
            struct_updates.append([s["id"], new_cond, new_status])
    if struct_updates:
        emit_fn("STRUCTURE_CONDITION_BATCH_UPDATED", {"updates": struct_updates}, cause_ids=[root_ev_id], root_id=root_ev_id)
