"""Local radius-4 perception snapshot & feasible candidate generator (§5.2, §5.3, §24.3, §25.2)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from genesis.cognition.memory import retrieve_memories, score_memories_from_rows
from genesis.cognition.schemas import WorldView
from genesis.config import GenesisBundle
from genesis.domain.action import CandidateAction, PlanCandidate
from genesis.systems.needs import citizen_age_years


def build_phase_context(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    day: int,
    tile_cache: dict[tuple[int, int], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Preload read-only phase state once so N citizen decisions avoid O(N) redundant SQLite queries."""
    if tile_cache is None:
        tile_cache = {
            (t["x"], t["y"]): dict(t)
            for t in conn.execute(
                """SELECT x, y, biome, passable, wood_stock_milli, stone_stock_milli,
                          iron_ore_stock_milli, fertility_milli
                   FROM tile"""
            ).fetchall()
        }

    living = [dict(r) for r in conn.execute("SELECT * FROM citizen WHERE status != 'dead' ORDER BY id").fetchall()]
    citizen_by_id = {c["id"]: c for c in living}

    balances_by_acct: dict[str, dict[str, int]] = {}
    for b in conn.execute("SELECT account_id, resource_id, quantity FROM balance WHERE quantity > 0 ORDER BY resource_id").fetchall():
        balances_by_acct.setdefault(b["account_id"], {})[b["resource_id"]] = int(b["quantity"])

    goals_by_c: dict[str, list[dict[str, Any]]] = {}
    for g in conn.execute("SELECT * FROM goal WHERE status = 'active' ORDER BY priority_milli DESC, id").fetchall():
        goals_by_c.setdefault(g["citizen_id"], []).append({
            "id": g["id"], "kind": g["kind"], "target_id": g["target_id"],
            "priority_milli": g["priority_milli"], "progress_milli": g["progress_milli"],
        })

    plans_by_c: dict[str, dict[str, Any]] = {}
    for p in conn.execute("SELECT * FROM plan WHERE status = 'active' ORDER BY created_day DESC").fetchall():
        if p["citizen_id"] not in plans_by_c:
            plans_by_c[p["citizen_id"]] = {
                "id": p["id"], "template_id": p["template_id"], "step_index": p["step_index"],
                "expiry_day": p["expiry_day"], "origin_mode": p["origin_mode"],
            }

    beliefs_by_c: dict[str, list[dict[str, Any]]] = {}
    for b in conn.execute("SELECT * FROM belief ORDER BY confidence_milli DESC, claim_id").fetchall():
        lst = beliefs_by_c.setdefault(b["citizen_id"], [])
        if len(lst) < 12:
            lst.append({
                "claim_id": b["claim_id"], "proposition": b["proposition"],
                "confidence_milli": b["confidence_milli"], "source_ids": json.loads(b["source_ids_json"]),
            })

    memories_by_c: dict[str, list[Any]] = {}
    for m in conn.execute("SELECT * FROM memory ORDER BY day DESC, id DESC").fetchall():
        lst = memories_by_c.setdefault(m["citizen_id"], [])
        if len(lst) < 96:
            lst.append(m)

    rel_fam_by_c: dict[str, dict[str, int]] = {}
    partners_by_c: dict[str, set[str]] = {}
    for rr in conn.execute("SELECT source_id, target_id, familiarity, is_partner FROM relationship").fetchall():
        rel_fam_by_c.setdefault(rr["source_id"], {})[rr["target_id"]] = int(rr["familiarity"])
        if rr["is_partner"]:
            partners_by_c.setdefault(rr["source_id"], set()).add(rr["target_id"])

    tasks_active = [
        {
            "id": t["id"],
            "actor_id": t["actor_id"],
            "kind": t["kind"],
            "target": json.loads(t["target_json"]),
            "progress": t["progress"],
            "required_work": t["required_work"],
        }
        for t in conn.execute(
            "SELECT id, actor_id, kind, target_json, progress, required_work FROM task WHERE status = 'active' ORDER BY id"
        ).fetchall()
    ]

    institutions = [
        {
            "id": i["id"],
            "name": i["name"],
            "settlement_id": i["settlement_id"],
            "members": set(json.loads(i["member_ids_json"])),
        }
        for i in conn.execute("SELECT id, name, settlement_id, member_ids_json FROM institution ORDER BY id").fetchall()
    ]

    open_proposals = [
        {
            "id": pr["id"],
            "kind": pr["kind"],
            "initiator_id": pr["initiator_id"],
            "institution_id": pr["institution_id"],
            "targets": json.loads(pr["targets_json"]),
        }
        for pr in conn.execute(
            "SELECT id, kind, initiator_id, institution_id, targets_json FROM proposal WHERE status = 'open' ORDER BY id"
        ).fetchall()
    ]
    votes_cast = {
        (v["proposal_id"], v["voter_id"])
        for v in conn.execute("SELECT proposal_id, voter_id FROM proposal_vote").fetchall()
    }
    pregnant_ids: set[str] = set()
    for pg in conn.execute("SELECT parent_a_id, parent_b_id FROM pregnancy WHERE status = 'active'").fetchall():
        pregnant_ids.add(pg["parent_a_id"])
        pregnant_ids.add(pg["parent_b_id"])
    reserved_births = conn.execute(
        "SELECT COUNT(*) AS c FROM birth_reservation WHERE status = 'reserved'"
    ).fetchone()["c"]
    settlement_names = {
        r["id"]: r["name"]
        for r in conn.execute("SELECT id, name FROM settlement WHERE status = 'active'").fetchall()
    }

    structures = [
        {
            "id": s["id"], "kind": s["kind"], "x": s["x"], "y": s["y"],
            "status": s["status"], "condition_bp": s["condition_bp"],
            "settlement_id": s["settlement_id"], "inventory_account_id": s["inventory_account_id"],
        }
        for s in conn.execute("SELECT * FROM structure WHERE status != 'ruined' ORDER BY id").fetchall()
    ]

    farms = [
        dict(r)
        for r in conn.execute(
            """SELECT s.id AS plot_id, s.x, s.y, c.id AS crop_id, c.status AS crop_status,
                      c.tended_days, c.last_tended_day
               FROM structure s
               LEFT JOIN crop c ON c.plot_id = s.id AND c.status IN ('growing', 'ready')
               WHERE s.kind = 'farm_plot' AND s.status = 'active'
               ORDER BY s.id"""
        ).fetchall()
    ]

    open_orders = [
        dict(o)
        for o in conn.execute(
            "SELECT id, side, resource, qty_remaining, limit_price_cents FROM market_order WHERE status = 'open' ORDER BY created_seq DESC LIMIT 8"
        ).fetchall()
    ]

    creator_msgs_by_c: dict[str, list[dict[str, Any]]] = {}
    for ev in conn.execute(
        """SELECT id, actor_id, day, data_json FROM event
           WHERE type = 'CREATOR_MESSAGE_RECEIVED' AND day >= ?
           ORDER BY seq DESC""",
        (max(0, day - 3),),
    ).fetchall():
        if ev["actor_id"]:
            lst = creator_msgs_by_c.setdefault(ev["actor_id"], [])
            if len(lst) < 3:
                lst.append({"event_id": ev["id"], "day": ev["day"], "text": json.loads(ev["data_json"]).get("safe_text", "")})

    hh_shared_acct = {
        r["id"]: r["shared_account_id"]
        for r in conn.execute("SELECT id, shared_account_id FROM household").fetchall()
    }
    st_pub_acct = {
        r["id"]: r["public_account_id"]
        for r in conn.execute("SELECT id, public_account_id FROM settlement").fetchall()
    }
    st_inv_accts: dict[str, list[str]] = {}
    for s in structures:
        if s["settlement_id"] and s["status"] == "active" and s["inventory_account_id"]:
            st_inv_accts.setdefault(s["settlement_id"], []).append(s["inventory_account_id"])

    tech_status: dict[tuple[str, str], str] = {
        (r["settlement_id"], r["tech_id"]): r["status"]
        for r in conn.execute("SELECT settlement_id, tech_id, status FROM technology").fetchall()
    }
    wildlife_stock = conn.execute("SELECT wildlife_stock FROM world LIMIT 1").fetchone()["wildlife_stock"]

    return {
        "tiles": tile_cache,
        "living": living,
        "citizen_by_id": citizen_by_id,
        "balances_by_acct": balances_by_acct,
        "goals_by_c": goals_by_c,
        "plans_by_c": plans_by_c,
        "beliefs_by_c": beliefs_by_c,
        "memories_by_c": memories_by_c,
        "rel_fam_by_c": rel_fam_by_c,
        "partners_by_c": partners_by_c,
        "tasks_active": tasks_active,
        "institutions": institutions,
        "open_proposals": open_proposals,
        "votes_cast": votes_cast,
        "pregnant_ids": pregnant_ids,
        "reserved_births": reserved_births,
        "settlement_names": settlement_names,
        "structures": structures,
        "farms": farms,
        "open_orders": open_orders,
        "creator_msgs_by_c": creator_msgs_by_c,
        "hh_shared_acct": hh_shared_acct,
        "st_pub_acct": st_pub_acct,
        "st_inv_accts": st_inv_accts,
        "tech_status": tech_status,
        "wildlife_stock": wildlife_stock,
    }


def build_world_view(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    citizen_id: str,
    day: int,
    phase: str,
    phase_ctx: dict[str, Any] | None = None,
) -> WorldView:
    """Build strictly local perception DTO for citizen_id; never leaks other citizens' hidden traits/memories."""
    rad = bundle.balance["cognition"]["perception_radius"]
    if phase_ctx is not None:
        c = phase_ctx["citizen_by_id"][citizen_id]
        cx, cy = c["x"], c["y"]
        age = citizen_age_years(c["birth_day"], day)
        inventory = dict(phase_ctx["balances_by_acct"].get(c["account_id"], {}))
        goals = list(phase_ctx["goals_by_c"].get(citizen_id, []))
        active_plan = phase_ctx["plans_by_c"].get(citizen_id)
        beliefs = list(phase_ctx["beliefs_by_c"].get(citizen_id, []))
        query_tags = {c["job"] or "general", phase.lower()}
        for g in goals:
            query_tags.add(g["kind"])
        memories = score_memories_from_rows(
            phase_ctx["memories_by_c"].get(citizen_id, []),
            day,
            query_tags,
            phase_ctx["rel_fam_by_c"].get(citizen_id),
            limit=bundle.ai.max_retrieved_memories,
        )
        tiles_dict = phase_ctx["tiles"]
        nearby_tiles = []
        for dist in range(0, rad + 1):
            for dx in range(-dist, dist + 1):
                rem = dist - abs(dx)
                dys = (0,) if rem == 0 else (-rem, rem)
                for dy in dys:
                    t = tiles_dict.get((cx + dx, cy + dy))
                    if t is not None:
                        nearby_tiles.append({
                            "x": t["x"], "y": t["y"], "biome": t["biome"], "passable": bool(t["passable"]),
                            "wood_stock_milli": t["wood_stock_milli"], "stone_stock_milli": t["stone_stock_milli"],
                            "iron_ore_stock_milli": t["iron_ore_stock_milli"], "fertility_milli": t["fertility_milli"],
                        })
        nearby_tiles.sort(key=lambda t: (abs(t["x"] - cx) + abs(t["y"] - cy), t["x"], t["y"]))

        nearby_structures = [
            {
                "id": s["id"], "kind": s["kind"], "x": s["x"], "y": s["y"],
                "status": s["status"], "condition_bp": s["condition_bp"],
            }
            for s in phase_ctx["structures"]
            if abs(s["x"] - cx) + abs(s["y"] - cy) <= rad
        ]
        nearby_structures.sort(key=lambda s: (abs(s["x"] - cx) + abs(s["y"] - cy), s["id"]))

        nearby_citizens = [
            {
                "id": oc["id"], "name": oc["name"], "x": oc["x"], "y": oc["y"],
                "job": oc["job"], "status": oc["status"],
            }
            for oc in phase_ctx["living"]
            if oc["id"] != citizen_id and abs(oc["x"] - cx) + abs(oc["y"] - cy) <= rad
        ]
        nearby_citizens.sort(key=lambda oc: (abs(oc["x"] - cx) + abs(oc["y"] - cy), oc["id"]))

        local_orders = list(phase_ctx["open_orders"]) if any(s["kind"] == "market" for s in nearby_structures) else []
        creator_msgs = list(phase_ctx["creator_msgs_by_c"].get(citizen_id, []))
    else:
        c = conn.execute("SELECT * FROM citizen WHERE id = ?", (citizen_id,)).fetchone()
        cx, cy = c["x"], c["y"]
        age = citizen_age_years(c["birth_day"], day)

        inv_rows = conn.execute(
            "SELECT resource_id, quantity FROM balance WHERE account_id = ? AND quantity > 0 ORDER BY resource_id",
            (c["account_id"],),
        ).fetchall()
        inventory = {r["resource_id"]: r["quantity"] for r in inv_rows}

        goals = [
            {
                "id": g["id"],
                "kind": g["kind"],
                "target_id": g["target_id"],
                "priority_milli": g["priority_milli"],
                "progress_milli": g["progress_milli"],
            }
            for g in conn.execute(
                "SELECT * FROM goal WHERE citizen_id = ? AND status = 'active' ORDER BY priority_milli DESC, id",
                (citizen_id,),
            ).fetchall()
        ]

        plan_row = conn.execute(
            "SELECT * FROM plan WHERE citizen_id = ? AND status = 'active' ORDER BY created_day DESC LIMIT 1",
            (citizen_id,),
        ).fetchone()
        active_plan = (
            {
                "id": plan_row["id"],
                "template_id": plan_row["template_id"],
                "step_index": plan_row["step_index"],
                "expiry_day": plan_row["expiry_day"],
                "origin_mode": plan_row["origin_mode"],
            }
            if plan_row
            else None
        )

        beliefs = [
            {
                "claim_id": b["claim_id"],
                "proposition": b["proposition"],
                "confidence_milli": b["confidence_milli"],
                "source_ids": json.loads(b["source_ids_json"]),
            }
            for b in conn.execute(
                "SELECT * FROM belief WHERE citizen_id = ? ORDER BY confidence_milli DESC, claim_id LIMIT 12",
                (citizen_id,),
            ).fetchall()
        ]

        query_tags = {c["job"] or "general", phase.lower()}
        for g in goals:
            query_tags.add(g["kind"])
        memories = retrieve_memories(conn, citizen_id, day, query_tags, limit=bundle.ai.max_retrieved_memories)

        nearby_tiles = [
            {
                "x": t["x"],
                "y": t["y"],
                "biome": t["biome"],
                "passable": bool(t["passable"]),
                "wood_stock_milli": t["wood_stock_milli"],
                "stone_stock_milli": t["stone_stock_milli"],
                "iron_ore_stock_milli": t["iron_ore_stock_milli"],
                "fertility_milli": t["fertility_milli"],
            }
            for t in conn.execute(
                """SELECT * FROM tile
                   WHERE x BETWEEN ? AND ? AND y BETWEEN ? AND ?
                     AND ABS(x - ?) + ABS(y - ?) <= ?
                   ORDER BY ABS(x - ?) + ABS(y - ?), x, y""",
                (cx - rad, cx + rad, cy - rad, cy + rad, cx, cy, rad, cx, cy),
            ).fetchall()
        ]

        nearby_structures = [
            {
                "id": s["id"],
                "kind": s["kind"],
                "x": s["x"],
                "y": s["y"],
                "status": s["status"],
                "condition_bp": s["condition_bp"],
            }
            for s in conn.execute(
                """SELECT * FROM structure
                   WHERE status != 'ruined' AND ABS(x - ?) + ABS(y - ?) <= ?
                   ORDER BY ABS(x - ?) + ABS(y - ?), id""",
                (cx, cy, rad, cx, cy),
            ).fetchall()
        ]

        nearby_citizens = [
            {
                "id": oc["id"],
                "name": oc["name"],
                "x": oc["x"],
                "y": oc["y"],
                "job": oc["job"],
                "status": oc["status"],
            }
            for oc in conn.execute(
                """SELECT id, name, x, y, job, status FROM citizen
                   WHERE id != ? AND status != 'dead' AND ABS(x - ?) + ABS(y - ?) <= ?
                   ORDER BY ABS(x - ?) + ABS(y - ?), id""",
                (citizen_id, cx, cy, rad, cx, cy),
            ).fetchall()
        ]

        local_orders = []
        if any(s["kind"] == "market" for s in nearby_structures):
            for o in conn.execute(
                "SELECT id, side, resource, qty_remaining, limit_price_cents FROM market_order WHERE status = 'open' ORDER BY created_seq DESC LIMIT 8"
            ).fetchall():
                local_orders.append(dict(o))

        creator_msgs = [
            {"event_id": ev["id"], "day": ev["day"], "text": json.loads(ev["data_json"]).get("safe_text", "")}
            for ev in conn.execute(
                """SELECT id, day, data_json FROM event
                   WHERE type = 'CREATOR_MESSAGE_RECEIVED' AND actor_id = ? AND day >= ?
                   ORDER BY seq DESC LIMIT 3""",
                (citizen_id, max(0, day - 3)),
            ).fetchall()
        ]

    return WorldView(
        citizen_id=citizen_id,
        name=c["name"],
        day=day,
        phase=phase,  # type: ignore[arg-type]
        age_years=age,
        x=cx,
        y=cy,
        settlement_id=c["settlement_id"],
        job=c["job"],
        needs={
            "health": c["health_milli"],
            "hunger": c["hunger_milli"],
            "thirst": c["thirst_milli"],
            "fatigue": c["fatigue_milli"],
            "social_deficit": c["social_deficit_milli"],
        },
        personality=json.loads(c["personality_json"]),
        values=json.loads(c["values_json"]),
        inventory=inventory,
        active_goals=goals,
        active_plan=active_plan,
        beliefs=beliefs,
        memories=memories,
        nearby_tiles=nearby_tiles,
        nearby_structures=nearby_structures,
        nearby_citizens=nearby_citizens,
        local_market_orders=local_orders,
        creator_messages=creator_msgs,
    )


def generate_candidates(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    view: WorldView,
    phase_ctx: dict[str, Any] | None = None,
) -> tuple[list[CandidateAction], list[PlanCandidate]]:
    """Enumerate <= 12 feasible actions and <= 4 plan candidates from current local state."""
    c_row = (
        phase_ctx["citizen_by_id"][view.citizen_id]
        if phase_ctx is not None
        else conn.execute("SELECT * FROM citizen WHERE id = ?", (view.citizen_id,)).fetchone()
    )
    if c_row["status"] == "detained":
        return [
            CandidateAction(
                candidate_id="cand_rest",
                action_type="REST",
                action_family="rest",
                need_relief_milli=400,
                priority_class="normal",
                summary="Rest while detained",
            )
        ], []

    candidates: list[CandidateAction] = []
    cx, cy = view.x, view.y
    age = view.age_years
    failed_counts = json.loads(c_row["failed_action_counts_json"])

    # Always offer REST
    fatigue_relief = min(900, view.needs["fatigue"])
    candidates.append(
        CandidateAction(
            candidate_id="cand_rest",
            action_type="REST",
            action_family="rest",
            need_relief_milli=fatigue_relief,
            priority_class="emergency" if view.needs["fatigue"] > 850 else "normal",
            summary="Rest and recover energy",
        )
    )

    # Children under 6: dependent play/rest only (§24.3)
    if age < 6:
        candidates.append(
            CandidateAction(
                candidate_id="cand_play",
                action_type="LEISURE",
                action_family="leisure",
                params={"hobby": "play"},
                social_effect_milli=300,
                priority_class="leisure",
                summary="Play safely near household",
            )
        )
        return candidates, []

    # Authorized account balance lookup shared across survival, building, and crafting checks
    if phase_ctx is not None:
        auth_accts = [c_row["account_id"]]
        if c_row["household_id"] and c_row["household_id"] in phase_ctx["hh_shared_acct"]:
            auth_accts.append(phase_ctx["hh_shared_acct"][c_row["household_id"]])
        if c_row["settlement_id"]:
            auth_accts.extend(phase_ctx["st_inv_accts"].get(c_row["settlement_id"], []))
            if c_row["settlement_id"] in phase_ctx["st_pub_acct"]:
                auth_accts.append(phase_ctx["st_pub_acct"][c_row["settlement_id"]])
        bal_map = phase_ctx["balances_by_acct"]

        def auth_qty(res_id: str) -> int:
            return sum(bal_map.get(a, {}).get(res_id, 0) for a in auth_accts)

        has_auth_food = auth_qty("food") >= 100
        has_auth_water = auth_qty("water") >= 100
    else:
        auth_accts = [c_row["account_id"]]
        if c_row["household_id"]:
            hh = conn.execute("SELECT shared_account_id FROM household WHERE id = ?", (c_row["household_id"],)).fetchone()
            if hh:
                auth_accts.append(hh["shared_account_id"])
        if c_row["settlement_id"]:
            for st in conn.execute(
                "SELECT inventory_account_id FROM structure WHERE settlement_id = ? AND status = 'active' AND inventory_account_id IS NOT NULL",
                (c_row["settlement_id"],),
            ).fetchall():
                auth_accts.append(st["inventory_account_id"])
            sr = conn.execute("SELECT public_account_id FROM settlement WHERE id = ?", (c_row["settlement_id"],)).fetchone()
            if sr:
                auth_accts.append(sr["public_account_id"])

        def auth_qty(res_id: str) -> int:
            ph = ",".join("?" for _ in auth_accts)
            row = conn.execute(
                f"SELECT COALESCE(SUM(quantity), 0) FROM balance WHERE resource_id = ? AND account_id IN ({ph})",
                (res_id, *auth_accts),
            ).fetchone()
            return int(row[0])

        has_auth_food = auth_qty("food") >= 100
        has_auth_water = auth_qty("water") >= 100

    if view.needs["hunger"] >= 500 and has_auth_food:
        candidates.append(
            CandidateAction(
                candidate_id="cand_eat_ration",
                action_type="EAT",
                action_family="sustenance",
                need_relief_milli=min(950, view.needs["hunger"]),
                priority_class="emergency" if view.needs["hunger"] >= 800 else "normal",
                summary="Seek food ration from local store",
            )
        )
    if view.needs["thirst"] >= 500 and has_auth_water:
        candidates.append(
            CandidateAction(
                candidate_id="cand_drink_water",
                action_type="DRINK",
                action_family="sustenance",
                need_relief_milli=min(950, view.needs["thirst"]),
                priority_class="emergency" if view.needs["thirst"] >= 800 else "normal",
                summary="Drink water from well or store",
            )
        )

    # Creator message reply candidate if unread recent message
    if view.creator_messages and view.phase in ("SOCIAL", "DAWN"):
        msg = view.creator_messages[0]
        candidates.append(
            CandidateAction(
                candidate_id="cand_reply_creator",
                action_type="REPLY_CREATOR",
                action_family="social",
                params={"event_id": msg["event_id"]},
                social_effect_milli=400,
                curiosity_milli=500,
                summary="Respond or reflect on mysterious message",
            )
        )

    # WORK phase & adult/adolescent production candidates
    if age >= 13 and view.phase in ("WORK", "DAWN"):
        # Check ALL farm plots: prioritize ready harvests -> empty plots -> untended growing crops (<3 tends)
        if phase_ctx is not None:
            farms = sorted(
                phase_ctx["farms"],
                key=lambda f: (abs(f["x"] - cx) + abs(f["y"] - cy), f["plot_id"]),
            )[:24]
        else:
            farms = conn.execute(
                """SELECT s.id AS plot_id, s.x, s.y, c.id AS crop_id, c.status AS crop_status,
                          c.tended_days, c.last_tended_day
                   FROM structure s
                   LEFT JOIN crop c ON c.plot_id = s.id AND c.status IN ('growing', 'ready')
                   WHERE s.kind = 'farm_plot' AND s.status = 'active'
                   ORDER BY ABS(s.x - ?) + ABS(s.y - ?), s.id LIMIT 24""",
                (cx, cy),
            ).fetchall()
        ready_f = [f for f in farms if f["crop_status"] == "ready"]
        empty_f = [f for f in farms if f["crop_id"] is None]
        tend_f = [
            f for f in farms
            if f["crop_status"] == "growing" and f["tended_days"] < 3 and f["last_tended_day"] < view.day
        ]
        c_num = sum(ord(ch) for ch in view.citizen_id)

        def _pick_plot(items: list[dict[str, Any]], *, prefer_most_tended: bool = False) -> dict[str, Any] | None:
            if not items:
                return None
            adj = [f for f in items if abs(f["x"] - cx) + abs(f["y"] - cy) <= 1]
            if adj:
                if prefer_most_tended:
                    adj.sort(key=lambda f: (-f["tended_days"], f["plot_id"]))
                return adj[0]
            if prefer_most_tended:
                items = sorted(items, key=lambda f: (-f["tended_days"], abs(f["x"] - cx) + abs(f["y"] - cy), f["plot_id"]))
                return items[0]
            return items[c_num % len(items)]

        pick_ready = _pick_plot(ready_f)
        pick_empty = _pick_plot(empty_f)
        pick_tend = _pick_plot(tend_f, prefer_most_tended=True)
        farm_bonus = 200 if view.job == "farmer" else 0
        famine_emergency = (not has_auth_food) and view.needs["hunger"] >= 450

        if pick_ready:
            f = pick_ready
            is_emerg = view.needs["hunger"] >= 650 or famine_emergency
            if abs(f["x"] - cx) + abs(f["y"] - cy) <= 1:
                candidates.append(
                    CandidateAction(
                        candidate_id=f"cand_harvest_{f['plot_id']}",
                        action_type="HARVEST",
                        action_family="farm",
                        params={"plot_id": f["plot_id"], "crop_id": f["crop_id"]},
                        target_id=f["plot_id"],
                        target_x=f["x"],
                        target_y=f["y"],
                        need_relief_milli=min(1000, (960 if famine_emergency else 700) + view.needs["hunger"] // 4),
                        goal_progress_milli=min(1000, 820 + farm_bonus),
                        commitment_milli=880,
                        priority_class="emergency" if is_emerg else "normal",
                        summary=f"Harvest mature crop at ({f['x']},{f['y']})",
                    )
                )
            else:
                candidates.append(
                    CandidateAction(
                        candidate_id=f"cand_move_farm_{f['plot_id']}",
                        action_type="MOVE",
                        action_family="move",
                        params={"to_x": f["x"], "to_y": f["y"]},
                        target_x=f["x"],
                        target_y=f["y"],
                        need_relief_milli=min(940, (920 if famine_emergency else 450) + view.needs["hunger"] // 3),
                        goal_progress_milli=min(1000, 800 + farm_bonus),
                        priority_class="emergency" if is_emerg else "normal",
                        summary=f"Walk to ready farm at ({f['x']},{f['y']})",
                    )
                )
        if pick_tend:
            f = pick_tend
            rem_tends = 3 - f["tended_days"]
            if abs(f["x"] - cx) + abs(f["y"] - cy) <= 1:
                candidates.append(
                    CandidateAction(
                        candidate_id=f"cand_tend_{f['plot_id']}",
                        action_type="FARM",
                        action_family="farm",
                        params={"plot_id": f["plot_id"], "crop_id": f["crop_id"], "op": "tend"},
                        target_id=f["plot_id"],
                        need_relief_milli=900 if famine_emergency else 200,
                        goal_progress_milli=min(1000, 810 + farm_bonus),
                        commitment_milli=800,
                        priority_class="emergency" if famine_emergency and not pick_ready else "normal",
                        summary=f"Tend crop at ({f['x']},{f['y']}) ({rem_tends} tends left to harvest)",
                    )
                )
            elif not pick_ready:
                candidates.append(
                    CandidateAction(
                        candidate_id=f"cand_move_tend_{f['plot_id']}",
                        action_type="MOVE",
                        action_family="move",
                        params={"to_x": f["x"], "to_y": f["y"]},
                        target_x=f["x"],
                        target_y=f["y"],
                        need_relief_milli=860 if famine_emergency else 150,
                        goal_progress_milli=min(1000, 740 + farm_bonus),
                        priority_class="emergency" if famine_emergency else "normal",
                        summary=f"Walk to tend crop at ({f['x']},{f['y']}) ({rem_tends} tends left)",
                    )
                )
        if pick_empty:
            f = pick_empty
            if abs(f["x"] - cx) + abs(f["y"] - cy) <= 1:
                candidates.append(
                    CandidateAction(
                        candidate_id=f"cand_plant_{f['plot_id']}",
                        action_type="PLANT",
                        action_family="farm",
                        params={"plot_id": f["plot_id"]},
                        target_id=f["plot_id"],
                        need_relief_milli=820 if famine_emergency else 150,
                        goal_progress_milli=min(1000, 780 + farm_bonus),
                        commitment_milli=760,
                        priority_class="emergency" if (famine_emergency and not pick_ready and not pick_tend) else "normal",
                        summary=f"Plant seed at plot ({f['x']},{f['y']})",
                    )
                )
            elif not pick_ready and not pick_tend:
                candidates.append(
                    CandidateAction(
                        candidate_id=f"cand_move_plant_{f['plot_id']}",
                        action_type="MOVE",
                        action_family="move",
                        params={"to_x": f["x"], "to_y": f["y"]},
                        target_x=f["x"],
                        target_y=f["y"],
                        goal_progress_milli=min(1000, 720 + farm_bonus),
                        summary=f"Walk to empty plot ({f['x']},{f['y']})",
                    )
                )

        # Gather wood/stone/water from nearby resource tiles (spiral ring lookup O(nearest) instead of O(map))
        if phase_ctx is not None:
            tiles_dict = phase_ctx["tiles"]
            wood_tile = None
            for dist in range(0, 17):
                found_ring = []
                for dx in range(-dist, dist + 1):
                    rem = dist - abs(dx)
                    for dy in ((0,) if rem == 0 else (-rem, rem)):
                        t = tiles_dict.get((cx + dx, cy + dy))
                        if t is not None and t["passable"] and t["wood_stock_milli"] >= 2000:
                            found_ring.append(t)
                if found_ring:
                    found_ring.sort(key=lambda t: (t["x"], t["y"]))
                    wood_tile = found_ring[0]
                    break
        else:
            wood_tile = conn.execute(
                """SELECT x, y, wood_stock_milli FROM tile
                   WHERE x BETWEEN ? AND ? AND y BETWEEN ? AND ?
                     AND wood_stock_milli >= 2000 AND passable = 1
                   ORDER BY ABS(x - ?) + ABS(y - ?), x, y LIMIT 1""",
                (cx - 16, cx + 16, cy - 16, cy + 16, cx, cy),
            ).fetchone()
        if wood_tile:
            dist = abs(wood_tile["x"] - cx) + abs(wood_tile["y"] - cy)
            if dist <= 1:
                candidates.append(
                    CandidateAction(
                        candidate_id="cand_gather_wood",
                        action_type="GATHER",
                        action_family="gather",
                        params={"x": wood_tile["x"], "y": wood_tile["y"], "resource": "wood"},
                        target_x=wood_tile["x"],
                        target_y=wood_tile["y"],
                        goal_progress_milli=550,
                        summary=f"Gather wood at ({wood_tile['x']},{wood_tile['y']})",
                    )
                )
            else:
                candidates.append(
                    CandidateAction(
                        candidate_id="cand_move_wood",
                        action_type="MOVE",
                        action_family="move",
                        params={"to_x": wood_tile["x"], "to_y": wood_tile["y"]},
                        target_x=wood_tile["x"],
                        target_y=wood_tile["y"],
                        goal_progress_milli=400,
                        summary=f"Walk toward forest at ({wood_tile['x']},{wood_tile['y']})",
                    )
                )

        # Stone / iron ore gathering
        if phase_ctx is not None:
            tiles_dict = phase_ctx["tiles"]
            stone_tile = None
            for dist in range(0, 2):
                found_ring = []
                for dx in range(-dist, dist + 1):
                    rem = dist - abs(dx)
                    for dy in ((0,) if rem == 0 else (-rem, rem)):
                        t = tiles_dict.get((cx + dx, cy + dy))
                        if t is not None and t["passable"] and t["stone_stock_milli"] >= 2000:
                            found_ring.append(t)
                if found_ring:
                    found_ring.sort(key=lambda t: (t["x"], t["y"]))
                    stone_tile = found_ring[0]
                    break
        else:
            stone_tile = conn.execute(
                """SELECT x, y, stone_stock_milli FROM tile
                   WHERE x BETWEEN ? AND ? AND y BETWEEN ? AND ?
                     AND stone_stock_milli >= 2000 AND passable = 1
                   ORDER BY ABS(x - ?) + ABS(y - ?), x, y LIMIT 1""",
                (cx - 1, cx + 1, cy - 1, cy + 1, cx, cy),
            ).fetchone()
        if stone_tile and abs(stone_tile["x"] - cx) + abs(stone_tile["y"] - cy) <= 1:
            candidates.append(
                CandidateAction(
                    candidate_id="cand_gather_stone",
                    action_type="GATHER",
                    action_family="gather",
                    params={"x": stone_tile["x"], "y": stone_tile["y"], "resource": "stone"},
                    target_x=stone_tile["x"],
                    target_y=stone_tile["y"],
                    goal_progress_milli=500,
                    summary="Mine stone from hill deposit",
                )
            )

        # Workshop crafting (basic tool / fuel / cloth)
        workshop = next((s for s in view.nearby_structures if s["kind"] == "workshop"), None)
        if workshop and abs(workshop["x"] - cx) + abs(workshop["y"] - cy) <= 1:
            candidates.append(
                CandidateAction(
                    candidate_id="cand_craft_tool",
                    action_type="CRAFT",
                    action_family="craft",
                    params={"recipe_id": "craft_basic_tool", "structure_id": workshop["id"]},
                    target_id=workshop["id"],
                    goal_progress_milli=600,
                    summary="Craft a basic tool at workshop",
                )
            )
        elif view.job in ("crafter", "builder") and workshop is None:
            ws_any = (
                next((s for s in phase_ctx["structures"] if s["kind"] == "workshop" and s["status"] == "active"), None)
                if phase_ctx is not None
                else conn.execute("SELECT x, y FROM structure WHERE kind = 'workshop' AND status = 'active' LIMIT 1").fetchone()
            )
            if ws_any:
                candidates.append(
                    CandidateAction(
                        candidate_id="cand_move_workshop",
                        action_type="MOVE",
                        action_family="move",
                        params={"to_x": ws_any["x"], "to_y": ws_any["y"]},
                        target_x=ws_any["x"],
                        target_y=ws_any["y"],
                        goal_progress_milli=450,
                        summary="Walk to workshop",
                    )
                )

        # Water collection from well or river
        well = next((s for s in view.nearby_structures if s["kind"] == "well"), None)
        if well and abs(well["x"] - cx) + abs(well["y"] - cy) <= 1:
            candidates.append(
                CandidateAction(
                    candidate_id="cand_collect_water",
                    action_type="COLLECT_WATER",
                    action_family="gather",
                    params={"well_id": well["id"]},
                    target_id=well["id"],
                    need_relief_milli=450,
                    summary="Draw water at the settlement well",
                )
            )

        # Hunting wildlife for food (abstract survival action for gatherers/laborers or anyone starving when wildlife > 5)
        w_stock = (
            phase_ctx["wildlife_stock"]
            if phase_ctx is not None
            else conn.execute("SELECT wildlife_stock FROM world LIMIT 1").fetchone()["wildlife_stock"]
        )
        if w_stock > 5 and (view.job in ("gatherer", "laborer") or (not has_auth_food and view.needs["hunger"] >= 500)) and view.phase in ("WORK", "DAWN"):
            candidates.append(
                CandidateAction(
                    candidate_id="cand_hunt_wildlife",
                    action_type="HUNT",
                    action_family="gather",
                    need_relief_milli=min(950, 550 + view.needs["hunger"] // 2),
                    goal_progress_milli=500,
                    priority_class="emergency" if (not has_auth_food and view.needs["hunger"] >= 700) else "normal",
                    summary="Forage and hunt local wildlife for food",
                )
            )

        # Research technology if scholar or high curiosity/knowledge
        if age >= 16 and view.settlement_id and (view.job == "healer" or view.values.get("knowledge", 0) > 150 or view.personality.get("curiosity", 500) > 650):
            # Pick first unresearched available agricultural/metallurgy tech
            for tid in ("crop_rotation", "basic_sanitation", "iron_tools", "masonry", "writing", "irrigation"):
                if phase_ctx is not None:
                    t_status = phase_ctx["tech_status"].get((view.settlement_id, tid))
                    is_unlocked = t_status == "unlocked"
                else:
                    trow = conn.execute(
                        "SELECT status FROM technology WHERE settlement_id = ? AND tech_id = ?",
                        (view.settlement_id, tid),
                    ).fetchone()
                    is_unlocked = trow is not None and trow["status"] == "unlocked"
                if not is_unlocked:
                    tdef = bundle.content.technologies[tid]
                    if phase_ctx is not None:
                        fac = next(
                            (
                                s for s in phase_ctx["structures"]
                                if s["settlement_id"] == view.settlement_id and s["kind"] == tdef.facility and s["status"] == "active"
                            ),
                            None,
                        )
                    else:
                        fac = conn.execute(
                            "SELECT id, x, y FROM structure WHERE settlement_id = ? AND kind = ? AND status = 'active' LIMIT 1",
                            (view.settlement_id, tdef.facility),
                        ).fetchone()
                    if fac and abs(fac["x"] - cx) + abs(fac["y"] - cy) <= 2:
                        candidates.append(
                            CandidateAction(
                                candidate_id=f"cand_research_{tid}",
                                action_type="RESEARCH",
                                action_family="research",
                                params={"tech_id": tid, "facility_id": fac["id"]},
                                target_id=fac["id"],
                                goal_progress_milli=600,
                                curiosity_milli=700,
                                summary=f"Research {tdef.name}",
                            )
                        )
                        break

        # Construction, repair & expansion (WORK/DAWN when basic survival reserves are healthy)
        if phase_ctx is not None and view.settlement_id:
            active_builds = [
                t for t in phase_ctx["tasks_active"]
                if t["kind"].startswith("build_") and t["target"].get("settlement_id") == view.settlement_id
            ]
            if active_builds:
                bt = active_builds[0]
                bx, by = int(bt["target"]["x"]), int(bt["target"]["y"])
                if abs(bx - cx) + abs(by - cy) <= 1:
                    candidates.append(
                        CandidateAction(
                            candidate_id=f"cand_work_build_{bt['id']}",
                            action_type="WORK_BUILD",
                            action_family="build",
                            params={"task_id": bt["id"]},
                            target_id=bt["id"],
                            target_x=bx,
                            target_y=by,
                            goal_progress_milli=720 if view.job in ("laborer", "crafter") else 580,
                            commitment_milli=700,
                            summary=f"Work on {bt['kind'].replace('build_', '')} at ({bx},{by})",
                        )
                    )
                elif view.job in ("laborer", "crafter"):
                    candidates.append(
                        CandidateAction(
                            candidate_id=f"cand_move_build_{bt['id']}",
                            action_type="MOVE",
                            action_family="move",
                            params={"to_x": bx, "to_y": by},
                            target_x=bx,
                            target_y=by,
                            goal_progress_milli=620,
                            summary=f"Walk to construction site ({bx},{by})",
                        )
                    )
            else:
                # Repair worn structures (<85% condition) if wood is available
                worn = next(
                    (s for s in view.nearby_structures if s["condition_bp"] < 8500 and abs(s["x"] - cx) + abs(s["y"] - cy) <= 1),
                    None,
                )
                if worn and auth_qty("wood") >= 1000:
                    candidates.append(
                        CandidateAction(
                            candidate_id=f"cand_repair_{worn['id']}",
                            action_type="REPAIR",
                            action_family="build",
                            params={"structure_id": worn["id"]},
                            target_id=worn["id"],
                            goal_progress_milli=590,
                            summary=f"Repair {worn['kind']} at ({worn['x']},{worn['y']})",
                        )
                    )
                elif auth_qty("wood") >= 18000 and auth_qty("stone") >= 10000 and auth_qty("food") >= 60000:
                    # Propose a new structure needed by the settlement
                    st_structs = [s for s in phase_ctx["structures"] if s["settlement_id"] == view.settlement_id]
                    st_kinds = {s["kind"] for s in st_structs}
                    huts_cnt = sum(1 for s in st_structs if s["kind"] == "hut")
                    roads_cnt = sum(1 for s in st_structs if s["kind"] == "road")
                    t_stat = phase_ctx["tech_status"]
                    build_kind: str | None = None
                    if t_stat.get((view.settlement_id, "writing")) == "unlocked" and "school" not in st_kinds:
                        build_kind = "school"
                    elif t_stat.get((view.settlement_id, "basic_sanitation")) == "unlocked" and "clinic" not in st_kinds:
                        build_kind = "clinic"
                    elif t_stat.get((view.settlement_id, "wind_water_power")) == "unlocked" and "mill" not in st_kinds:
                        build_kind = "mill"
                    elif len(phase_ctx["farms"]) < max(12, len(phase_ctx["living"]) // 2 + 4):
                        build_kind = "farm_plot"
                    elif huts_cnt < max(10, len(phase_ctx["living"]) // 2 + 2):
                        build_kind = "hut"
                    elif roads_cnt < 38:
                        build_kind = "road"

                    bdef = bundle.content.buildings.get(build_kind) if build_kind else None
                    if bdef is not None:
                        mats_ok = all(
                            auth_qty(r_id) >= (u if bundle.content.resources[r_id].discrete else u * 1000)
                            for r_id, u in bdef.materials.items()
                        )
                        if mats_ok:
                            occupied = {
                                (s["x"], s["y"])
                                for s in phase_ctx["structures"]
                                if s["kind"] not in ("road", "bridge")
                            }
                            non_farm_occ = {
                                (s["x"], s["y"])
                                for s in phase_ctx["structures"]
                                if s["kind"] not in ("road", "bridge", "farm_plot")
                            }
                            tiles_dict = phase_ctx["tiles"]
                            wants_yard = build_kind not in ("road", "bridge", "farm_plot")
                            site: tuple[int, int] | None = None
                            fallback_site: tuple[int, int] | None = None
                            start_r = 2 if wants_yard else 1
                            for r_dist in range(start_r, 8):
                                for dx in range(-r_dist, r_dist + 1):
                                    rem = r_dist - abs(dx)
                                    for dy in ((0,) if rem == 0 else (-rem, rem)):
                                        tx, ty = cx + dx, cy + dy
                                        td = tiles_dict.get((tx, ty))
                                        if (
                                            td is not None
                                            and td["passable"]
                                            and td["biome"] not in ("river", "lake", "mountain")
                                            and (build_kind in ("road", "bridge") or (tx, ty) not in occupied)
                                        ):
                                            if wants_yard and any(abs(bx - tx) <= 1 and abs(by - ty) <= 1 for bx, by in non_farm_occ):
                                                if fallback_site is None:
                                                    fallback_site = (tx, ty)
                                                continue
                                            site = (tx, ty)
                                            break
                                    if site is not None:
                                        break
                                if site is not None:
                                    break
                            if site is None:
                                site = fallback_site
                            if site is not None:
                                candidates.append(
                                    CandidateAction(
                                        candidate_id=f"cand_start_build_{build_kind}",
                                        action_type="START_BUILD",
                                        action_family="build",
                                        params={"kind": build_kind, "x": site[0], "y": site[1]},
                                        target_x=site[0],
                                        target_y=site[1],
                                        goal_progress_milli=660 if view.job in ("laborer", "crafter") else 520,
                                        summary=f"Start building {bdef.name} at ({site[0]},{site[1]})",
                                    )
                                )

    # SOCIAL phase candidates (or anytime someone is adjacent)
    if view.nearby_citizens:
        other = view.nearby_citizens[0]
        if abs(other["x"] - cx) + abs(other["y"] - cy) <= 1:
            candidates.append(
                CandidateAction(
                    candidate_id=f"cand_talk_{other['id']}",
                    action_type="TALK",
                    action_family="social",
                    params={"target_id": other["id"]},
                    target_id=other["id"],
                    social_effect_milli=650,
                    need_relief_milli=min(500, view.needs["social_deficit"]),
                    summary=f"Converse with {other['name']}",
                )
            )
            if age >= 18:
                candidates.append(
                    CandidateAction(
                        candidate_id=f"cand_friend_{other['id']}",
                        action_type="FRIEND",
                        action_family="social",
                        params={"target_id": other["id"]},
                        target_id=other["id"],
                        social_effect_milli=750,
                        summary=f"Build friendship with {other['name']}",
                    )
                )

                # Partnership proposal / acceptance & family planning (SOCIAL/DAWN)
                if phase_ctx is not None:
                    my_partners = phase_ctx["partners_by_c"].get(view.citizen_id, set())
                    if not my_partners:
                        other_row = phase_ctx["citizen_by_id"].get(other["id"])
                        open_prop = next(
                            (
                                pr for pr in phase_ctx["open_proposals"]
                                if pr["kind"] == "partnership"
                                and pr["initiator_id"] == other["id"]
                                and view.citizen_id in pr["targets"]
                            ),
                            None,
                        )
                        other_age = citizen_age_years(other_row["birth_day"], view.day) if other_row else 0
                        other_partners = phase_ctx["partners_by_c"].get(other["id"], set())
                        fam = phase_ctx["rel_fam_by_c"].get(view.citizen_id, {}).get(other["id"], 0)
                        if other_row and other_age >= 18 and not other_partners and (
                            open_prop is not None
                            or (other_row["reproductive_category"] != c_row["reproductive_category"] and fam >= 150)
                        ):
                            candidates.append(
                                CandidateAction(
                                    candidate_id=f"cand_partner_{other['id']}",
                                    action_type="PROPOSE_PARTNERSHIP",
                                    action_family="social",
                                    params={"target_id": other["id"]},
                                    target_id=other["id"],
                                    social_effect_milli=840 if open_prop else 680,
                                    goal_progress_milli=650,
                                    summary=f"{'Accept' if open_prop else 'Propose'} partnership with {other['name']}",
                                )
                            )

    if phase_ctx is not None and view.phase in ("SOCIAL", "DAWN") and age >= 18:
        my_partners = phase_ctx["partners_by_c"].get(view.citizen_id, set())
        if my_partners and age <= 45 and view.needs["health"] >= 600:
            partner_id = sorted(my_partners)[0]
            partner_row = phase_ctx["citizen_by_id"].get(partner_id)
            if (
                partner_row is not None
                and partner_row["reproductive_category"] != c_row["reproductive_category"]
                and view.citizen_id not in phase_ctx["pregnant_ids"]
                and partner_id not in phase_ctx["pregnant_ids"]
                and len(phase_ctx["living"]) + phase_ctx["reserved_births"] < bundle.simulation.max_living_citizens
                and auth_qty("food") >= 40000
            ):
                candidates.append(
                    CandidateAction(
                        candidate_id=f"cand_plan_child_{partner_id}",
                        action_type="PLAN_CHILD",
                        action_family="family",
                        params={"partner_id": partner_id},
                        target_id=partner_id,
                        social_effect_milli=800,
                        goal_progress_milli=740,
                        summary="Plan to start a family together",
                    )
                )

        # Settlement institution formation, law proposals & voting (SOCIAL)
        if view.settlement_id and view.phase == "SOCIAL":
            st_insts = [i for i in phase_ctx["institutions"] if i["settlement_id"] == view.settlement_id]
            if not st_insts:
                adult_members = [
                    oc["id"] for oc in phase_ctx["living"]
                    if oc["settlement_id"] == view.settlement_id and citizen_age_years(oc["birth_day"], view.day) >= 18
                ]
                if len(adult_members) >= 3 and (view.values.get("loyalty", 0) >= 140 or view.personality.get("ambition", 500) >= 650):
                    ordered_m = [view.citizen_id] + [m for m in adult_members if m != view.citizen_id][:2]
                    st_name = phase_ctx["settlement_names"].get(view.settlement_id, "Settlement")
                    candidates.append(
                        CandidateAction(
                            candidate_id="cand_propose_institution",
                            action_type="PROPOSE_INSTITUTION",
                            action_family="politics",
                            params={
                                "name": f"{st_name} Council",
                                "kind": "council",
                                "constitution": "majority",
                                "member_ids": ordered_m,
                            },
                            social_effect_milli=700,
                            goal_progress_milli=680,
                            summary=f"Establish {st_name} Council",
                        )
                    )
            else:
                my_inst = next((i for i in st_insts if view.citizen_id in i["members"]), None)
                if my_inst is not None:
                    open_p = next(
                        (
                            pr for pr in phase_ctx["open_proposals"]
                            if pr["institution_id"] == my_inst["id"]
                            and pr["kind"] in ("law", "election")
                            and (pr["id"], view.citizen_id) not in phase_ctx["votes_cast"]
                        ),
                        None,
                    )
                    if open_p is not None:
                        choice = "yes" if view.values.get("fairness", 0) + view.values.get("loyalty", 0) >= 220 else "no"
                        candidates.append(
                            CandidateAction(
                                candidate_id=f"cand_vote_{open_p['id']}",
                                action_type="VOTE",
                                action_family="politics",
                                params={"proposal_id": open_p["id"], "choice": choice},
                                target_id=open_p["id"],
                                social_effect_milli=740,
                                summary=f"Vote {choice} on council proposal",
                            )
                        )
                    elif view.day >= 15 and view.day % 15 == 0 and not any(
                        pr["institution_id"] == my_inst["id"] for pr in phase_ctx["open_proposals"]
                    ):
                        candidates.append(
                            CandidateAction(
                                candidate_id="cand_propose_law",
                                action_type="PROPOSE_LAW",
                                action_family="politics",
                                params={"institution_id": my_inst["id"], "law_kind": "tax_rate", "parameter": 500},
                                target_id=my_inst["id"],
                                social_effect_milli=650,
                                summary="Propose 5% settlement public tax law",
                            )
                        )

    # Market trade candidate when holding surplus goods or seeing open sell orders near market
    market = next((s for s in view.nearby_structures if s["kind"] == "market"), None)
    if age >= 18 and market:
        near_market = abs(market["x"] - cx) + abs(market["y"] - cy) <= 1
        gold_bal = view.inventory.get("gold", 0)
        sell_ord = next(
            (o for o in view.local_market_orders if o["side"] == "sell" and o["limit_price_cents"] <= gold_bal),
            None,
        )
        surplus_sell: tuple[str, int] | None = None
        for res in ("wood", "stone", "food", "basic_tool"):
            qty = view.inventory.get(res, 0)
            threshold = 2 if res == "basic_tool" else 3000
            if qty >= threshold:
                surplus_sell = (res, 1 if res == "basic_tool" else 2000)
                break

        if near_market:
            offered_trade = False
            if surplus_sell is not None:
                res, sell_q = surplus_sell
                candidates.append(
                    CandidateAction(
                        candidate_id=f"cand_sell_{res}",
                        action_type="OFFER_TRADE",
                        action_family="trade",
                        params={
                            "market_id": market["id"],
                            "side": "sell",
                            "resource": res,
                            "quantity": sell_q,
                            "limit_price_cents": bundle.content.resources[res].reference_price_cents,
                        },
                        target_id=market["id"],
                        goal_progress_milli=620 if view.job == "trader" else 560,
                        summary=f"Offer {res} on local market",
                    )
                )
                offered_trade = True
            if not offered_trade and gold_bal >= 150 and sell_ord is not None:
                res_b = sell_ord["resource"]
                res_def_b = bundle.content.resources.get(res_b)
                buy_q = 1 if (res_def_b and res_def_b.discrete) else min(1000, int(sell_ord["qty_remaining"]))
                if buy_q > 0:
                    candidates.append(
                        CandidateAction(
                            candidate_id=f"cand_buy_{res_b}",
                            action_type="OFFER_TRADE",
                            action_family="trade",
                            params={
                                "market_id": market["id"],
                                "side": "buy",
                                "resource": res_b,
                                "quantity": buy_q,
                                "limit_price_cents": int(sell_ord["limit_price_cents"]),
                            },
                            target_id=market["id"],
                            goal_progress_milli=660,
                            summary=f"Buy {res_b} on local market",
                        )
                    )
        elif view.phase in ("WORK", "DAWN") and (
            (surplus_sell is not None and view.job in ("trader", "gatherer", "crafter"))
            or (gold_bal >= 150 and sell_ord is not None)
        ):
            candidates.append(
                CandidateAction(
                    candidate_id="cand_move_market",
                    action_type="MOVE",
                    action_family="move",
                    params={"to_x": market["x"], "to_y": market["y"]},
                    target_x=market["x"],
                    target_y=market["y"],
                    goal_progress_milli=610 if view.job == "trader" else 540,
                    summary="Walk to local market square",
                )
            )

    # Leisure / exploration fallback
    if len(candidates) < 12:
        candidates.append(
            CandidateAction(
                candidate_id="cand_leisure",
                action_type="LEISURE",
                action_family="leisure",
                params={"hobby": c_row["hobby"]},
                need_relief_milli=250,
                social_effect_milli=200,
                curiosity_milli=300,
                priority_class="leisure",
                summary=f"Practice {c_row['hobby']}",
            )
        )
    if len(candidates) < 12:
        # Pick adjacent passable tile for local exploration
        for t in view.nearby_tiles:
            if t["passable"] and abs(t["x"] - cx) + abs(t["y"] - cy) == 1:
                candidates.append(
                    CandidateAction(
                        candidate_id=f"cand_explore_{t['x']}_{t['y']}",
                        action_type="EXPLORE",
                        action_family="explore",
                        params={"to_x": t["x"], "to_y": t["y"]},
                        target_x=t["x"],
                        target_y=t["y"],
                        curiosity_milli=650,
                        summary=f"Explore tile ({t['x']},{t['y']})",
                    )
                )
                break

    # Filter out actions blocked by 2 consecutive failures unless urgent (§25.3)
    filtered: list[CandidateAction] = []
    for c in candidates:
        if c.priority_class == "emergency" or failed_counts.get(c.action_type, 0) < 2:
            filtered.append(c)
    if not filtered:
        filtered = candidates[:1]

    plan_candidates: list[PlanCandidate] = []
    if age >= 13 and view.active_plan is None:
        plan_candidates = [
            PlanCandidate(
                plan_candidate_id="plan_farm",
                template_id="improve_farm",
                goal_kind="improve_skill",
                allowed_horizons=[7, 14, 30],
                summary="Secure food by tending and harvesting farm plots",
            ),
            PlanCandidate(
                plan_candidate_id="plan_trade",
                template_id="gather_trade",
                goal_kind="accumulate_savings",
                allowed_horizons=[7, 14, 30],
                summary="Gather or craft surplus goods to trade at market",
            ),
            PlanCandidate(
                plan_candidate_id="plan_community",
                template_id="social_community",
                goal_kind="improve_community",
                allowed_horizons=[7, 14, 30, 90],
                summary="Build relationships and contribute to settlement projects",
            ),
            PlanCandidate(
                plan_candidate_id="plan_research",
                template_id="research_craft",
                goal_kind="learn_invention",
                allowed_horizons=[14, 30, 90],
                summary="Advance practical knowledge and research technologies",
            ),
        ]

    return filtered[: bundle.balance["cognition"]["max_candidates"]], plan_candidates[: bundle.balance["cognition"]["max_plan_candidates"]]
