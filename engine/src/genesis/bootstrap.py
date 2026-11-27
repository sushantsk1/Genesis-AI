"""Deterministic world & founder bootstrap (§2.1, §25.1)."""

from __future__ import annotations

import sqlite3
from collections import deque
from typing import Any

from genesis.clock import utc_epoch_to_slot
from genesis.config import GenesisBundle
from genesis.domain.event import DomainEvent
from genesis.ids import IdAllocator
from genesis.rng import RandomStream
from genesis.simulation.invariants import assert_invariants
from genesis.simulation.reducer import Reducer
from genesis.storage.sqlite import canonical_json

SOURCE_SINK_ACCOUNTS = [
    ("src_genesis", "source_sink", None, "source_sink"),
    ("src_growth", "source_sink", None, "source_sink"),
    ("src_production", "source_sink", None, "source_sink"),
    ("src_intervention", "source_sink", None, "source_sink"),
    ("sink_consumption", "source_sink", None, "source_sink"),
    ("sink_conversion", "source_sink", None, "source_sink"),
    ("sink_decay", "source_sink", None, "source_sink"),
]

PERSONALITY_AXES = (
    "openness",
    "conscientiousness",
    "extraversion",
    "agreeableness",
    "emotional_sensitivity",
    "ambition",
    "risk_tolerance",
    "empathy",
    "honesty",
    "aggression",
    "curiosity",
)

VALUE_AXES = (
    "autonomy",
    "fairness",
    "loyalty",
    "security",
    "tradition",
    "wealth",
    "knowledge",
)

SKILL_IDS = (
    "farming",
    "crafting",
    "trade",
    "building",
    "medicine",
    "learning",
    "leadership",
    "diplomacy",
    "exploration",
)


def _value_noise_grid(width: int, height: int, seed: int) -> list[list[int]]:
    """Deterministic coarse-interpolated value noise returning 0..1000."""
    rng = RandomStream(seed, 0, "DAWN", "terrain", "world", "noise")
    step = 8
    gw = (width // step) + 2
    gh = (height // step) + 2
    coarse = [[rng.rand_range(0, 1000) for _ in range(gw)] for _ in range(gh)]

    grid = [[0] * width for _ in range(height)]
    for y in range(height):
        gy, fy = divmod(y, step)
        ty = fy / step
        for x in range(width):
            gx, fx = divmod(x, step)
            tx = fx / step
            v00 = coarse[gy][gx]
            v10 = coarse[gy][gx + 1]
            v01 = coarse[gy + 1][gx]
            v11 = coarse[gy + 1][gx + 1]
            top = v00 * (1 - tx) + v10 * tx
            bot = v01 * (1 - tx) + v11 * tx
            val = int(round(top * (1 - ty) + bot * ty))
            grid[y][x] = max(0, min(1000, val))
    return grid


def _generate_candidate_map(bundle: GenesisBundle, seed: int) -> tuple[list[dict[str, Any]], tuple[int, int]] | None:
    w = bundle.simulation.map_width
    h = bundle.simulation.map_height
    elev_grid = _value_noise_grid(w, h, seed)
    moist_grid = _value_noise_grid(w, h, seed + 1013)
    rng = RandomStream(seed, 0, "DAWN", "terrain", "world", "features")

    tiles: dict[tuple[int, int], dict[str, Any]] = {}
    for y in range(h):
        for x in range(w):
            elev = elev_grid[y][x]
            moist = moist_grid[y][x]
            if elev > 840:
                biome = "mountain"
                passable = False
            elif elev > 680:
                biome = "hill"
                passable = True
            elif moist > 540 and elev > 300:
                biome = "forest"
                passable = True
            else:
                biome = "grass"
                passable = True

            fertility = max(250, min(950, int(650 + (moist - 500) * 0.45 - max(0, elev - 600) * 0.6)))
            if biome == "grass":
                fertility = max(600, fertility)

            wood_stock = 20000 if biome == "forest" else (2000 if biome == "grass" else 0)
            stone_stock = 80000 if biome == "hill" else (120000 if biome == "mountain" else 0)
            iron_stock = 25000 if biome in ("hill", "mountain") and rng.chance_bp(3500) else 0
            gold_stock = 8000 if biome in ("hill", "mountain") and rng.chance_bp(1200) else 0

            tiles[(x, y)] = {
                "x": x,
                "y": y,
                "biome": biome,
                "elevation": elev,
                "fertility_milli": fertility,
                "moisture_milli": max(300, min(900, moist)),
                "wood_stock_milli": wood_stock,
                "stone_stock_milli": stone_stock,
                "iron_ore_stock_milli": iron_stock,
                "gold_ore_stock_milli": gold_stock,
                "water_stock_milli": 0,
                "replant_days_remaining": 0,
                "owner_id": None,
                "settlement_id": None,
                "passable": passable,
                "has_road": False,
                "has_bridge": False,
            }

    # Carve one connected river to boundary near center
    cx = w // 2
    cy = h // 2
    rx = max(4, min(w - 5, cx + rng.rand_range(-6, 6)))
    ry = 0
    river_coords: list[tuple[int, int]] = []
    while ry < h:
        river_coords.append((rx, ry))
        t = tiles[(rx, ry)]
        t["biome"] = "river"
        t["passable"] = False
        t["water_stock_milli"] = 50000
        t["wood_stock_milli"] = 0
        t["stone_stock_milli"] = 0
        # Ensure fertile banks next to river
        for dx, dy in ((-1, 0), (1, 0)):
            nx, ny = rx + dx, ry + dy
            if 0 <= nx < w and 0 <= ny < h and tiles[(nx, ny)]["biome"] != "river":
                tiles[(nx, ny)]["moisture_milli"] = max(700, tiles[(nx, ny)]["moisture_milli"])
                tiles[(nx, ny)]["fertility_milli"] = max(750, tiles[(nx, ny)]["fertility_milli"])
                if tiles[(nx, ny)]["biome"] == "mountain":
                    tiles[(nx, ny)]["biome"] = "grass"
                    tiles[(nx, ny)]["passable"] = True
        ry += 1
        drift = rng.rand_range(-1, 1)
        rx = max(3, min(w - 4, rx + drift))

    # Pick settlement center on safe traversable grass near river
    best_center: tuple[int, int] | None = None
    best_score = -1
    for dy in range(-12, 13):
        for dx in range(-12, 13):
            tx, ty = cx + dx, cy + dy
            if not (8 <= tx < w - 8 and 8 <= ty < h - 8):
                continue
            center_tile = tiles[(tx, ty)]
            if not center_tile["passable"] or center_tile["biome"] not in ("grass", "forest"):
                continue
            # Ensure 5x5 local area is mostly passable grass/forest for starting structures
            local_ok = sum(
                1
                for oy in range(-3, 4)
                for ox in range(-3, 4)
                if tiles[(tx + ox, ty + oy)]["passable"]
            )
            if local_ok < 42:
                continue
            # Distance to nearest river tile
            rdist = min(abs(tx - r_x) + abs(ty - r_y) for r_x, r_y in river_coords)
            if 3 <= rdist <= 10:
                score = local_ok * 10 - rdist
                if score > best_score:
                    best_score = score
                    best_center = (tx, ty)

    if best_center is None:
        return None

    # Ensure immediate 3x3 town crossroads is clear passable grass while keeping surrounding trees
    scx, scy = best_center
    for oy in range(-1, 2):
        for ox in range(-1, 2):
            t = tiles[(scx + ox, scy + oy)]
            if t["biome"] != "river":
                t["biome"] = "grass"
                t["passable"] = True
                t["fertility_milli"] = max(800, t["fertility_milli"])

    # BFS reachability & §2.1 resource checks
    visited: dict[tuple[int, int], int] = {(scx, scy): 0}
    q: deque[tuple[int, int]] = deque([(scx, scy)])
    fertile_12 = 0
    forest_24 = 0
    stone_24 = 0
    water_access = 0
    seen_river_adj: set[tuple[int, int]] = set()

    while q:
        px, py = q.popleft()
        dist = visited[(px, py)]
        t = tiles[(px, py)]
        if dist <= 12 and t["fertility_milli"] >= 650:
            fertile_12 += 1
        if dist <= 24 and t["biome"] == "forest" and t["wood_stock_milli"] > 0:
            forest_24 += 1
        if dist <= 24 and t["stone_stock_milli"] > 0:
            stone_24 += 1

        for nx, ny in ((px, py - 1), (px + 1, py), (px, py + 1), (px - 1, py)):
            if not (0 <= nx < w and 0 <= ny < h):
                continue
            nt = tiles[(nx, ny)]
            if nt["biome"] == "river" and dist <= 24 and (px, py) not in seen_river_adj:
                seen_river_adj.add((px, py))
                water_access += 1
            if nt["passable"] and (nx, ny) not in visited and dist + 1 <= 24:
                visited[(nx, ny)] = dist + 1
                q.append((nx, ny))

    tc = bundle.world.terrain
    if (
        fertile_12 < tc.min_fertile_tiles_within_12
        or forest_24 < tc.min_forest_tiles_within_24
        or stone_24 < tc.min_stone_tiles_within_24
        or water_access < tc.min_water_access_tiles
    ):
        return None

    ordered = [tiles[(x, y)] for y in range(h) for x in range(w)]
    return ordered, best_center


def plan_starting_settlement_layout(
    tile_rows: list[dict[str, Any]],
    scx: int,
    scy: int,
    bundle: GenesisBundle,
) -> dict[str, Any]:
    """Compute natural spaced starting layout (roads, civic core, huts, pastures) and prep those tiles."""
    ss = bundle.world.starting_settlement
    tile_by_xy = {(t["x"], t["y"]): t for t in tile_rows}

    raw_roads = (
        [(ox, 0) for ox in range(-6, 7) if ox != 0]
        + [(0, oy) for oy in range(-6, 7) if oy != 0]
        + [(-4, -2), (-4, -3), (4, 2), (4, 3), (-4, 2), (-4, 3), (3, -2), (3, -3)]
    )
    road_coords: list[tuple[int, int]] = []
    road_set: set[tuple[int, int]] = set()
    for ox, oy in raw_roads:
        rx, ry = scx + ox, scy + oy
        rt = tile_by_xy.get((rx, ry))
        if rt and rt["biome"] != "river" and (rx, ry) not in road_set:
            rt["biome"] = "grass"
            rt["passable"] = True
            road_coords.append((rx, ry))
            road_set.add((rx, ry))

    occupied_buildings: set[tuple[int, int]] = set()

    def claim_lot(dox: int, doy: int, *, require_gap: bool = True, allow_on_road: bool = False) -> tuple[int, int]:
        tx, ty = scx + dox, scy + doy
        candidates = [(tx, ty)]
        for r in range(1, 11):
            for dy in range(-r, r + 1):
                for dx in range(-r, r + 1):
                    if abs(dx) + abs(dy) == r:
                        candidates.append((tx + dx, ty + dy))

        def fits(px: int, py: int, check_gap: bool) -> bool:
            pt = tile_by_xy.get((px, py))
            if not pt or pt["biome"] == "river":
                return False
            if not allow_on_road and (px, py) in road_set:
                return False
            if (px, py) in occupied_buildings:
                return False
            if check_gap:
                for bx, by in occupied_buildings:
                    if abs(bx - px) <= 1 and abs(by - py) <= 1:
                        return False
            return True

        chosen: tuple[int, int] | None = None
        for px, py in candidates:
            if fits(px, py, require_gap):
                chosen = (px, py)
                break
        if chosen is None:
            for px, py in candidates:
                if fits(px, py, False):
                    chosen = (px, py)
                    break
        if chosen is None:
            chosen = (scx, scy)
        ct = tile_by_xy[chosen]
        ct["biome"] = "grass"
        ct["passable"] = True
        ct["fertility_milli"] = max(ct["fertility_milli"], 750)
        occupied_buildings.add(chosen)
        return chosen

    market_xy = claim_lot(0, 0, require_gap=True, allow_on_road=True)
    road_set.discard(market_xy)
    road_coords = [rc for rc in road_coords if rc != market_xy]
    well_xy = claim_lot(-2, -1)
    granary_xy = claim_lot(2, -2)
    communal_xy = claim_lot(-2, 2)
    workshop_xy = claim_lot(2, 2)

    desired_huts = [
        (-4, -1), (-4, 1), (4, -1), (4, 1),
        (-1, -4), (2, -4), (-1, 4), (2, 4),
        (-6, -2), (6, 2), (-3, -6), (5, -4),
    ]
    hut_coords = [claim_lot(ox, oy, require_gap=True) for ox, oy in desired_huts[: ss.shelters]]

    desired_farms = [
        (-5, -4), (-6, -4), (-5, -5), (-6, -5),
        (4, 4), (5, 4), (4, 5), (5, 5),
        (-5, 4), (-6, 4), (-5, 5), (-6, 5),
    ]
    farm_coords_list = [claim_lot(ox, oy, require_gap=False) for ox, oy in desired_farms[: ss.farm_plots]]
    for fx, fy in farm_coords_list:
        tile_by_xy[(fx, fy)]["fertility_milli"] = max(tile_by_xy[(fx, fy)]["fertility_milli"], 800)

    return {
        "road_coords": road_coords,
        "occupied_buildings": occupied_buildings,
        "market_xy": market_xy,
        "well_xy": well_xy,
        "granary_xy": granary_xy,
        "communal_xy": communal_xy,
        "workshop_xy": workshop_xy,
        "hut_coords": hut_coords,
        "farm_coords_list": farm_coords_list,
    }


def initialize_world(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    seed: int | None = None,
    world_id: str = "world_001",
    now_utc_seconds: int = 1795700000,
    founders_override: int | None = None,
) -> dict[str, Any]:
    """Initialize a deterministic world at day 0 with founders, structures, and genesis ledger."""
    base_seed = bundle.simulation.world_seed if seed is None else seed
    chosen_seed = base_seed
    generated: tuple[list[dict[str, Any]], tuple[int, int]] | None = None
    for retry in range(bundle.world.terrain.max_seed_retries):
        candidate_seed = base_seed + retry
        res = _generate_candidate_map(bundle, candidate_seed)
        if res is not None:
            chosen_seed = candidate_seed
            generated = res
            break

    if generated is None:
        raise RuntimeError(
            f"Failed to generate viable terrain after {bundle.world.terrain.max_seed_retries} seed retries from {base_seed}"
        )

    tile_rows, (scx, scy) = generated
    ids = IdAllocator()
    reducer = Reducer()
    slot_now = utc_epoch_to_slot(now_utc_seconds, bundle.simulation.slot_seconds)

    # Insert base world, tiles, source/sink accounts inside initial transaction
    settlement_id = ids.next_id("settlement")
    settlement_public_acct = ids.next_id("account")
    granary_acct = ids.next_id("account")
    communal_acct = ids.next_id("account")
    reservoir_acct = ids.next_id("account")
    seed_acct = ids.next_id("account")
    workshop_acct = ids.next_id("account")

    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(
            """INSERT INTO world(
                id, seed, day, phase, schema_version, rules_version, config_hash, status, epoch_id,
                last_completed_slot, pending_slot, days_completed_in_pending_slot, paused, pause_started_at,
                skipped_slots, next_ids_json, last_seq, terrain_version, weather_pattern,
                temperature_c_tenths, global_moisture_milli, drought_streak_days, flood_streak_days,
                wildlife_stock, wildlife_capacity, pollution_milli
            ) VALUES (?, ?, 0, 'DAWN', ?, ?, ?, 'running', 1, ?, NULL, 0, 0, NULL, 0, ?, 0, 1, 'clear', 180, 620, 0, 0, 60, 100, 0)""",
            (
                world_id,
                chosen_seed,
                bundle.simulation.schema_version,
                bundle.simulation.rules_version,
                bundle.config_hash,
                slot_now,
                canonical_json(ids.to_dict()),
            ),
        )
        conn.execute(
            "INSERT INTO world_epoch(id, world_id, previous_hash, first_seq, last_seq, archive_hash, status) VALUES (1, ?, '', 1, 0, '', 'active')",
            (world_id,),
        )
        conn.execute(
            "INSERT INTO content_registry_version(config_hash, content_hash, rules_version, recorded_day) VALUES (?, ?, ?, 0)",
            (bundle.config_hash, bundle.content.content_hash, bundle.simulation.rules_version),
        )

        # Plan natural spaced village layout with streets, yards, and outer farm fields
        ss = bundle.world.starting_settlement
        layout = plan_starting_settlement_layout(tile_rows, scx, scy, bundle)
        road_coords = layout["road_coords"]
        occupied_buildings = layout["occupied_buildings"]
        market_xy = layout["market_xy"]
        well_xy = layout["well_xy"]
        granary_xy = layout["granary_xy"]
        communal_xy = layout["communal_xy"]
        workshop_xy = layout["workshop_xy"]
        hut_coords = layout["hut_coords"]
        farm_coords_list = layout["farm_coords_list"]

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

        root_ev_id = ids.next_id("event")

        def emit(ev_type: str, data: dict[str, Any], actor_id: str | None = None, targets: list[str] | None = None, tile: tuple[int, int] | None = None, ev_id: str | None = None) -> str:
            eid = ev_id or ids.next_id("event")
            seq = conn.execute("SELECT last_seq FROM world WHERE id = ?", (world_id,)).fetchone()["last_seq"] + 1
            ev = DomainEvent(
                id=eid,
                seq=seq,
                world_id=world_id,
                epoch_id=1,
                day=0,
                phase="DAWN",
                type=ev_type,
                actor_id=actor_id,
                target_ids=targets or [],
                tile=tile,
                cause_ids=[] if eid == root_ev_id else [root_ev_id],
                root_id=root_ev_id,
                visibility="public",
                data=data,
                rules_version=bundle.simulation.rules_version,
                schema_version=bundle.simulation.schema_version,
                created_at_utc="",
            )
            reducer.apply(conn, ev)
            return eid

        emit("WORLD_INITIALIZED", {"seed": chosen_seed, "center": [scx, scy], "initial_slot": slot_now}, ev_id=root_ev_id)

        # Create settlement and storage accounts
        emit("ACCOUNT_CREATED", {"id": settlement_public_acct, "owner_type": "settlement", "owner_id": settlement_id, "kind": "normal"})
        emit("SETTLEMENT_FOUNDED", {
            "id": settlement_id,
            "name": bundle.world.starting_settlement.name,
            "center_x": scx,
            "center_y": scy,
            "public_account_id": settlement_public_acct,
            "founder_ids": [],
        })

        caps = bundle.world.capacities
        emit("ACCOUNT_CREATED", {"id": granary_acct, "owner_type": "structure", "owner_id": None, "kind": "normal", "capacity_limits": {"food": caps.granary_food_units * 1000}})
        emit("ACCOUNT_CREATED", {"id": communal_acct, "owner_type": "structure", "owner_id": None, "kind": "normal", "capacity_limits": {"food": caps.communal_store_food_units * 1000}})
        emit("ACCOUNT_CREATED", {"id": reservoir_acct, "owner_type": "structure", "owner_id": None, "kind": "normal", "capacity_limits": {"water": caps.potable_reservoir_water_units * 1000}})
        emit("ACCOUNT_CREATED", {"id": seed_acct, "owner_type": "structure", "owner_id": None, "kind": "normal", "capacity_limits": {"seed": caps.seed_store_units * 1000}})
        emit("ACCOUNT_CREATED", {"id": workshop_acct, "owner_type": "structure", "owner_id": None, "kind": "normal"})

        # Build spaced starting structures around settlement crossroads & lanes
        ss = bundle.world.starting_settlement
        granary_id = ids.next_id("structure")
        emit("STRUCTURE_CREATED", {"id": granary_id, "kind": "granary", "owner_account_id": settlement_public_acct, "settlement_id": settlement_id, "x": granary_xy[0], "y": granary_xy[1], "capacity": caps.granary_food_units, "inventory_account_id": granary_acct})

        communal_id = ids.next_id("structure")
        emit("STRUCTURE_CREATED", {"id": communal_id, "kind": "communal_store", "owner_account_id": settlement_public_acct, "settlement_id": settlement_id, "x": communal_xy[0], "y": communal_xy[1], "capacity": caps.communal_store_food_units, "inventory_account_id": communal_acct})

        well_id = ids.next_id("structure")
        emit("STRUCTURE_CREATED", {"id": well_id, "kind": "well", "owner_account_id": settlement_public_acct, "settlement_id": settlement_id, "x": well_xy[0], "y": well_xy[1], "capacity": 4, "inventory_account_id": reservoir_acct})

        workshop_id = ids.next_id("structure")
        emit("STRUCTURE_CREATED", {"id": workshop_id, "kind": "workshop", "owner_account_id": settlement_public_acct, "settlement_id": settlement_id, "x": workshop_xy[0], "y": workshop_xy[1], "capacity": 4, "inventory_account_id": workshop_acct})

        market_id = ids.next_id("structure")
        emit("STRUCTURE_CREATED", {"id": market_id, "kind": "market", "owner_account_id": settlement_public_acct, "settlement_id": settlement_id, "x": market_xy[0], "y": market_xy[1], "capacity": 8})

        for rx, ry in road_coords:
            if (rx, ry) in occupied_buildings:
                continue
            rid = ids.next_id("structure")
            emit("STRUCTURE_CREATED", {"id": rid, "kind": "road", "owner_account_id": settlement_public_acct, "settlement_id": settlement_id, "x": rx, "y": ry, "capacity": 1})

        # Shelters (huts) placed on spaced cottage lots along roads & outskirts
        hut_ids: list[str] = []
        for hx, hy in hut_coords:
            hid = ids.next_id("structure")
            hut_ids.append(hid)
            emit("STRUCTURE_CREATED", {"id": hid, "kind": "hut", "owner_account_id": settlement_public_acct, "settlement_id": settlement_id, "x": hx, "y": hy, "capacity": 4})

        # 12 Farm plots placed nearby with staggered initial crops (0..6 growth units)
        # (farm tile grass/fertility already prepared before tile insert for deterministic replay)

        # Genesis inventory allocations via ledger transfers
        def genesis_grant(acct_id: str, res_id: str, qty: int, reason: str = "genesis_stock") -> None:
            if qty <= 0:
                return
            emit("LEDGER_TRANSFER", {
                "ledger_id": ids.next_id("ledger"),
                "debit_account": "src_genesis",
                "credit_account": acct_id,
                "resource_id": res_id,
                "quantity": qty,
                "reason": reason,
            })

        # Split 600 food into granary (300) and communal covered store (300) per §24.3 & §25.1
        food_milli = ss.food_units * 1000
        granary_food = min(food_milli, caps.granary_food_units * 1000)
        communal_food = food_milli - granary_food
        genesis_grant(granary_acct, "food", granary_food)
        genesis_grant(communal_acct, "food", communal_food)
        genesis_grant(reservoir_acct, "water", ss.water_units * 1000)
        genesis_grant(settlement_public_acct, "seed", ss.seed_units * 1000)
        genesis_grant(settlement_public_acct, "fuel", ss.fuel_units * 1000)
        genesis_grant(settlement_public_acct, "wood", ss.wood_units * 1000)
        genesis_grant(settlement_public_acct, "stone", ss.stone_units * 1000)
        genesis_grant(settlement_public_acct, "iron_ore", ss.iron_ore_units * 1000)
        genesis_grant(settlement_public_acct, "basic_tool", ss.basic_tools)

        # Create 20 founders with diverse aptitudes, ages 18-38, 10 A / 10 B
        aptitudes: list[str] = []
        for job_key, cnt in bundle.world.aptitude_mix.items():
            mapped = {
                "farming": "farmer",
                "gathering": "gatherer",
                "crafting": "crafter",
                "trading": "trader",
                "care_learning": "healer",
                "general_labor": "laborer",
            }[job_key]
            aptitudes.extend([mapped] * cnt)

        first_names = list(bundle.content.names["first_names"])
        family_names = list(bundle.content.names["family_names"])
        rng_founders = RandomStream(chosen_seed, 0, "DAWN", "bootstrap", "founders", "init")
        seen_personalities: set[tuple[int, ...]] = set()
        founder_ids: list[str] = []
        hh_ids: list[str] = []

        founders_count = (
            founders_override if founders_override is not None else bundle.simulation.founders
        )
        if not (1 <= founders_count <= bundle.simulation.max_living_citizens):
            raise ValueError(
                f"founders_count {founders_count} must be in 1..{bundle.simulation.max_living_citizens}"
            )

        for i in range(founders_count):
            cid = ids.next_id("citizen")
            founder_ids.append(cid)
            cacct = ids.next_id("account")
            emit("ACCOUNT_CREATED", {"id": cacct, "owner_type": "citizen", "owner_id": cid, "kind": "normal"})

            # Pair 2 founders per starting shelter household (10 households)
            hh_idx = i // 2
            if i % 2 == 0:
                hh_id = ids.next_id("household")
                hh_ids.append(hh_id)
                hh_acct = ids.next_id("account")
                emit("ACCOUNT_CREATED", {"id": hh_acct, "owner_type": "household", "owner_id": hh_id, "kind": "normal"})
                emit("HOUSEHOLD_CREATED", {"id": hh_id, "dwelling_id": hut_ids[hh_idx % len(hut_ids)], "shared_account_id": hh_acct, "settlement_id": settlement_id})
                current_hh_id = hh_id
            else:
                current_hh_id = hh_ids[hh_idx]

            age_years = rng_founders.rand_range(18, 38)
            birth_day = -(age_years * 365 + rng_founders.rand_range(0, 364))
            repro_cat = "A" if i % 2 == 0 else "B"
            fname = first_names[i % len(first_names)]
            lname = family_names[(i * 3 + rng_founders.rand_range(0, 2)) % len(family_names)]
            name = f"{fname} {lname}"

            # Unique personality vector in [150, 850]
            while True:
                p_vec = {ax: rng_founders.rand_range(150, 850) for ax in PERSONALITY_AXES}
                sig = tuple(p_vec.values())
                if sig not in seen_personalities:
                    seen_personalities.add(sig)
                    break

            raw_vals = [rng_founders.rand_range(100, 900) for _ in VALUE_AXES]
            val_sum = sum(raw_vals)
            values = {ax: (raw_vals[idx] * 1000) // val_sum for idx, ax in enumerate(VALUE_AXES)}

            job = aptitudes[i % len(aptitudes)] if aptitudes else "laborer"
            primary_skill = bundle.content.jobs[job].primary_skill if job in bundle.content.jobs else "building"
            skills = {}
            for sk in SKILL_IDS:
                skills[sk] = rng_founders.rand_range(20, 55) if sk == primary_skill else rng_founders.rand_range(5, 20)

            home_xy = hut_coords[hh_idx % len(hut_coords)]
            sx, sy = home_xy[0], home_xy[1]
            emit(
                "CITIZEN_CREATED",
                {
                    "citizen": {
                        "id": cid,
                        "name": name,
                        "birth_day": birth_day,
                        "appearance_seed": rng_founders.rand_range(1, 1_000_000),
                        "reproductive_category": repro_cat,
                        "x": sx,
                        "y": sy,
                        "settlement_id": settlement_id,
                        "household_id": current_hh_id,
                        "account_id": cacct,
                        "job": job,
                        "hobby": ["storytelling", "gardening", "craft_practice", "exploration", "games"][i % 5],
                        "emotion": {
                            "fear": 0, "anger": 0, "joy": 550, "grief": 0, "stress": 80,
                            "loneliness": 50, "boredom": 0, "recognition_deficit": 0, "curiosity_drive": 350,
                        },
                        "personality": p_vec,
                        "values": values,
                    },
                    "skills": skills,
                    "parent_ids": [],
                },
                actor_id=cid,
                tile=(sx, sy),
            )
            genesis_grant(cacct, "gold", ss.gold_per_founder * 100, "founder_endowment")

            # Initial founder goal
            goal_kind = {
                "farmer": "improve_skill",
                "gatherer": "accumulate_savings",
                "crafter": "improve_skill",
                "trader": "accumulate_savings",
                "healer": "improve_community",
                "laborer": "build_home",
            }.get(job, "survive")
            emit("GOAL_CREATED", {
                "id": ids.next_id("goal"),
                "citizen_id": cid,
                "kind": goal_kind,
                "priority_milli": 700,
                "progress_milli": 0,
                "is_long_term": False,
                "deadline_day": 90,
            }, actor_id=cid)

        # Create 12 farm plots in separated outer pastures with staggered initial crops (0..6 growth units) per §25.1
        farmers = [fid for idx, fid in enumerate(founder_ids) if aptitudes[idx % len(aptitudes)] == "farmer"]
        for idx, (fx, fy) in enumerate(farm_coords_list):
            pid = ids.next_id("structure")
            owner_cid = farmers[idx % len(farmers)] if farmers else founder_ids[idx % len(founder_ids)]
            emit("STRUCTURE_CREATED", {
                "id": pid,
                "kind": "farm_plot",
                "owner_account_id": settlement_public_acct,
                "settlement_id": settlement_id,
                "x": fx,
                "y": fy,
                "capacity": 2,
            })
            stagger = idx % 7
            emit("CROP_PLANTED", {
                "id": ids.next_id("crop"),
                "plot_id": pid,
                "owner_id": owner_cid,
                "seed_input_milli": 2000,
                "growth_units": stagger,
                "tended_days": min(3, stagger // 2),
                "last_tended_day": 0 if stagger > 0 else -1,
                "moisture_milli": 750,
                "fertility_at_planting_milli": 850,
                "status": "growing",
            }, actor_id=owner_cid)

        boot_ev_id = ids.next_id("event")
        emit("WORLD_BOOTSTRAP_COMPLETED", {"next_ids": ids.to_dict()}, ev_id=boot_ev_id)
        assert_invariants(conn, bundle)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise

    return {
        "world_id": world_id,
        "seed": chosen_seed,
        "settlement_id": settlement_id,
        "center": (scx, scy),
        "founders": len(founder_ids),
    }
