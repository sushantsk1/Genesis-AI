"""Directional relationships, partnerships, reproduction, pregnancy, births, and guardianship (§9.2, §25.4)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from genesis.config import GenesisBundle
from genesis.rng import RandomStream
from genesis.systems.economy import get_balance
from genesis.systems.needs import citizen_age_years


def _ancestors(conn: sqlite3.Connection, cid: str, depth: int = 2) -> set[str]:
    result: set[str] = set()
    frontier = {cid}
    for _ in range(depth):
        nxt: set[str] = set()
        for node in frontier:
            for r in conn.execute("SELECT parent_id FROM lineage WHERE child_id = ?", (node,)).fetchall():
                pid = r["parent_id"]
                result.add(pid)
                nxt.add(pid)
        frontier = nxt
    return result


def are_close_kin(conn: sqlite3.Connection, a_id: str, b_id: str) -> bool:
    if a_id == b_id:
        return True
    anc_a = _ancestors(conn, a_id, 2)
    anc_b = _ancestors(conn, b_id, 2)
    if a_id in anc_b or b_id in anc_a:
        return True
    return len(anc_a & anc_b) > 0


def check_plan_child_eligible(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    parent_a_id: str,
    parent_b_id: str,
    day: int,
) -> tuple[bool, str]:
    bd = bundle.balance["demography"]
    living_cnt = conn.execute("SELECT COUNT(*) AS c FROM citizen WHERE status != 'dead'").fetchone()["c"]
    reserved_cnt = conn.execute("SELECT COUNT(*) AS c FROM birth_reservation WHERE status = 'reserved'").fetchone()["c"]
    if living_cnt + reserved_cnt >= bundle.simulation.max_living_citizens:
        return False, "capacity_constraint"

    pa = conn.execute("SELECT * FROM citizen WHERE id = ? AND status != 'dead'", (parent_a_id,)).fetchone()
    pb = conn.execute("SELECT * FROM citizen WHERE id = ? AND status != 'dead'", (parent_b_id,)).fetchone()
    if pa is None or pb is None:
        return False, "parent_unavailable"
    if pa["reproductive_category"] == pb["reproductive_category"]:
        return False, "incompatible_reproductive_categories"
    gest = pa if pa["reproductive_category"] == "A" else pb
    other = pb if gest is pa else pa
    gest_age = citizen_age_years(gest["birth_day"], day)
    other_age = citizen_age_years(other["birth_day"], day)
    if not (bd["gestational_min_age"] <= gest_age <= bd["gestational_max_age"]):
        return False, "gestational_age_ineligible"
    if not (bd["partner_min_age"] <= other_age <= bd["partner_max_age"]):
        return False, "partner_age_ineligible"
    if gest["health_milli"] < bd["min_health_for_child_milli"] or other["health_milli"] < bd["min_health_for_child_milli"]:
        return False, "insufficient_health"
    if are_close_kin(conn, pa["id"], pb["id"]):
        return False, "close_kin"

    # Must be mutual partners
    rel_ab = conn.execute("SELECT is_partner FROM relationship WHERE source_id = ? AND target_id = ?", (pa["id"], pb["id"])).fetchone()
    rel_ba = conn.execute("SELECT is_partner FROM relationship WHERE source_id = ? AND target_id = ?", (pb["id"], pa["id"])).fetchone()
    if not (rel_ab and rel_ab["is_partner"] and rel_ba and rel_ba["is_partner"]):
        return False, "not_mutual_partners"

    # Check active pregnancy or recent birth
    active_pg = conn.execute("SELECT 1 FROM pregnancy WHERE (parent_a_id = ? OR parent_b_id = ?) AND status = 'active'", (gest["id"], gest["id"])).fetchone()
    if active_pg:
        return False, "already_pregnant"
    last_birth = conn.execute(
        "SELECT MAX(conception_day) AS cd FROM pregnancy WHERE (parent_a_id = ? OR parent_b_id = ?) AND status = 'delivered'",
        (gest["id"], gest["id"]),
    ).fetchone()
    if last_birth and last_birth["cd"] is not None and day - (last_birth["cd"] + bd["pregnancy_duration_days"]) < bd["min_days_since_birth"]:
        return False, "birth_spacing"

    hh_id = gest["household_id"] or other["household_id"]
    if not hh_id:
        return False, "no_household"
    hh = conn.execute("SELECT * FROM household WHERE id = ?", (hh_id,)).fetchone()
    if day - hh["last_child_attempt_day"] < bd["attempt_cooldown_days"]:
        return False, "attempt_cooldown"

    # Check shelter capacity
    if not hh["dwelling_id"]:
        return False, "no_shelter"
    dw = conn.execute("SELECT capacity, status FROM structure WHERE id = ?", (hh["dwelling_id"],)).fetchone()
    if dw is None or dw["status"] != "active":
        return False, "shelter_unusable"
    hh_members = conn.execute("SELECT COUNT(*) AS c FROM citizen WHERE household_id = ? AND status != 'dead'", (hh_id,)).fetchone()["c"]
    if hh_members >= dw["capacity"]:
        return False, "shelter_full"

    # Food security: >= 14 daily household rations in household/personal/local store
    food_avail = get_balance(conn, hh["shared_account_id"], "food") + get_balance(conn, pa["account_id"], "food") + get_balance(conn, pb["account_id"], "food")
    if pa["settlement_id"]:
        for st in conn.execute("SELECT inventory_account_id FROM structure WHERE settlement_id = ? AND kind IN ('granary', 'communal_store') AND status = 'active'", (pa["settlement_id"],)).fetchall():
            if st["inventory_account_id"]:
                food_avail += get_balance(conn, st["inventory_account_id"], "food")
    if food_avail < hh_members * bd["min_household_food_days"] * 1000:
        return False, "insufficient_food_security"

    return True, "ok"


def update_relationship_edge(
    conn: sqlite3.Connection,
    source_id: str,
    target_id: str,
    day: int,
    emit_fn: Any,
    cause_ids: list[str],
    root_id: str,
    trust_delta: int = 0,
    affection_delta: int = 0,
    respect_delta: int = 0,
    fear_delta: int = 0,
    familiarity_delta: int = 0,
    resentment_delta: int = 0,
    obligation_delta: int = 0,
    is_friend: bool | None = None,
    is_partner: bool | None = None,
    evidence_event_id: str | None = None,
) -> None:
    row = conn.execute("SELECT * FROM relationship WHERE source_id = ? AND target_id = ?", (source_id, target_id)).fetchone()
    trust = row["trust"] if row else 5000
    affection = row["affection"] if row else 0
    respect = row["respect"] if row else 5000
    fear = row["fear"] if row else 0
    fam = row["familiarity"] if row else 0
    res = row["resentment"] if row else 0
    obl = row["obligation_milli"] if row else 0
    friend_flag = bool(row["is_friend"]) if row else False
    partner_flag = bool(row["is_partner"]) if row else False
    ev_ids = json.loads(row["evidence_event_ids_json"]) if row else []

    if evidence_event_id and evidence_event_id not in ev_ids:
        ev_ids = (ev_ids + [evidence_event_id])[-16:]

    trust = max(0, min(10000, trust + trust_delta))
    affection = max(0, min(10000, affection + affection_delta))
    respect = max(0, min(10000, respect + respect_delta))
    fear = max(0, min(10000, fear + fear_delta))
    fam = max(0, min(10000, fam + familiarity_delta))
    res = max(0, min(10000, res + resentment_delta))
    obl = max(0, obl + obligation_delta)
    if is_friend is not None:
        friend_flag = is_friend
    if is_partner is not None:
        partner_flag = is_partner

    emit_fn(
        "RELATIONSHIP_UPDATED",
        {
            "source_id": source_id,
            "target_id": target_id,
            "trust": trust,
            "affection": affection,
            "respect": respect,
            "fear": fear,
            "familiarity": fam,
            "resentment": res,
            "obligation_milli": obl,
            "is_friend": friend_flag,
            "is_partner": partner_flag,
            "evidence_event_ids": ev_ids,
        },
        cause_ids=cause_ids,
        root_id=root_id,
    )


def step_daily_demography(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    day: int,
    emit_fn: Any,
    ids: Any,
    root_ev_id: str,
) -> None:
    """Process due pregnancies/births, orphan guardianship, and daily relationship decay (§25.4)."""
    world = conn.execute("SELECT seed FROM world LIMIT 1").fetchone()
    bd = bundle.balance["demography"]

    # 1. Relationship daily decay (10 bp/day)
    rel_updates: list[list[Any]] = []
    for rel in conn.execute("SELECT * FROM relationship WHERE last_interaction_day < ?", (day,)).fetchall():
        new_fam = max(0, rel["familiarity"] - 10)
        new_res = max(0, rel["resentment"] - 10)
        t = rel["trust"]
        if t > 5000:
            new_t = max(5000, t - 10)
        elif t < 5000:
            new_t = min(5000, t + 10)
        else:
            new_t = 5000
        if new_fam != rel["familiarity"] or new_res != rel["resentment"] or new_t != t:
            rel_updates.append([rel["source_id"], rel["target_id"], new_t, new_fam, new_res])
    if rel_updates:
        emit_fn("RELATIONSHIP_BATCH_UPDATED", {"updates": rel_updates}, cause_ids=[root_ev_id], root_id=root_ev_id)

    # 2. Due pregnancies
    for pg in conn.execute("SELECT * FROM pregnancy WHERE status = 'active' AND due_day <= ? ORDER BY id", (day,)).fetchall():
        pa = conn.execute("SELECT * FROM citizen WHERE id = ?", (pg["parent_a_id"],)).fetchone()
        pb = conn.execute("SELECT * FROM citizen WHERE id = ?", (pg["parent_b_id"],)).fetchone()
        gest = pa if pa["reproductive_category"] == "A" else pb
        if gest["status"] == "dead" or gest["health_milli"] < 150:
            emit_fn("PREGNANCY_LOST", {"pregnancy_id": pg["id"], "reason": "gestational_health_or_death"}, cause_ids=[root_ev_id], root_id=root_ev_id)
            continue

        rng = RandomStream(world["seed"], day, "NIGHT", "birth", pg["id"], "deliver")
        child_id = ids.next_id("citizen")
        child_acct = ids.next_id("account")
        emit_fn("ACCOUNT_CREATED", {"id": child_acct, "owner_type": "citizen", "owner_id": child_id, "kind": "normal"}, cause_ids=[root_ev_id], root_id=root_ev_id)

        p_a = json.loads(pa["personality_json"])
        p_b = json.loads(pb["personality_json"])
        var = bd["child_trait_variation_milli"]
        child_p = {
            ax: max(50, min(950, (p_a[ax] + p_b[ax]) // 2 + rng.rand_range(-var, var)))
            for ax in p_a
        }
        v_a = json.loads(pa["values_json"])
        v_b = json.loads(pb["values_json"])
        child_v = {ax: (v_a[ax] + v_b[ax]) // 2 for ax in v_a}
        first_names = bundle.content.names["first_names"]
        surname = pa["name"].split()[-1] if " " in pa["name"] else "Oakhaven"
        cname = f"{rng.choice(first_names)} {surname}"

        # Atomic reservation release + child creation
        emit_fn("BIRTH_COMPLETED", {"pregnancy_id": pg["id"], "child_id": child_id}, actor_id=gest["id"], target_ids=[child_id], cause_ids=[root_ev_id], root_id=root_ev_id)
        emit_fn(
            "CITIZEN_CREATED",
            {
                "citizen": {
                    "id": child_id,
                    "name": cname,
                    "birth_day": day,
                    "appearance_seed": rng.rand_range(1, 1_000_000),
                    "reproductive_category": "A" if rng.chance_bp(5000) else "B",
                    "x": gest["x"],
                    "y": gest["y"],
                    "settlement_id": gest["settlement_id"],
                    "household_id": pg["household_id"],
                    "account_id": child_acct,
                    "job": None,
                    "hobby": "play",
                    "health_milli": min(1000, max(600, gest["health_milli"])),
                    "emotion": {
                        "fear": 0, "anger": 0, "joy": 650, "grief": 0, "stress": 20,
                        "loneliness": 0, "boredom": 0, "recognition_deficit": 0, "curiosity_drive": 500,
                    },
                    "personality": child_p,
                    "values": child_v,
                },
                "skills": {sk: 0 for sk in ("farming", "crafting", "trade", "building", "medicine", "learning", "leadership", "diplomacy", "exploration")},
                "parent_ids": [pa["id"], pb["id"]],
            },
            actor_id=child_id,
            target_ids=[pa["id"], pb["id"]],
            tile=(gest["x"], gest["y"]),
            cause_ids=[root_ev_id],
            root_id=root_ev_id,
        )
