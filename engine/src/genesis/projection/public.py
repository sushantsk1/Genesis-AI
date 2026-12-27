"""Static public JSON projection exporter for GitHub Pages (§15, §24.7, §24.8)."""

from __future__ import annotations

import json
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from genesis.clock import day_to_calendar
from genesis.config import GenesisBundle
from genesis.projection.chronicle import format_event_headline, rank_top_events
from genesis.storage.checkpoint import compute_simulation_hash
from genesis.storage.manifest import read_health
from genesis.storage.sqlite import canonical_json
from genesis.systems.needs import citizen_age_years
from genesis.systems.technology import settlement_era

TERRAIN_CHUNK_SIZE = 16


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(canonical_json(obj), encoding="utf-8")


def export_public_projection(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    state_dir: Path,
    out_dir: Path,
    state_revision: str = "local",
    last_success_utc: str | None = None,
) -> dict[str, Any]:
    """Export immutable snapshot chunks + manifest.json for static frontend (§15)."""
    world = dict(conn.execute("SELECT * FROM world LIMIT 1").fetchone())
    sim_hash = compute_simulation_hash(conn)
    snapshot_id = sim_hash[:16]
    year, season, day_of_season = day_to_calendar(world["day"])
    health = read_health(state_dir)

    snap_root = out_dir / "data" / "snapshots" / snapshot_id
    # Keep previous up to 2 snapshots if present (§15)
    snapshots_parent = out_dir / "data" / "snapshots"
    if snapshots_parent.exists():
        existing_snaps = sorted(
            [p for p in snapshots_parent.iterdir() if p.is_dir() and p.name != snapshot_id],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for old_p in existing_snaps[2:]:
            shutil.rmtree(old_p, ignore_errors=True)

    citizens_rows = [dict(r) for r in conn.execute("SELECT * FROM citizen ORDER BY id").fetchall()]
    citizen_names = {c["id"]: c["name"] for c in citizens_rows}

    # 1. World summary
    structures = [dict(r) for r in conn.execute("SELECT * FROM structure ORDER BY id").fetchall()]
    settlements = [dict(r) for r in conn.execute("SELECT * FROM settlement ORDER BY id").fetchall()]
    for st in settlements:
        st["era"] = settlement_era(conn, bundle, st["id"])
        st["population"] = sum(1 for c in citizens_rows if c["settlement_id"] == st["id"] and c["status"] != "dead")
        st["stocks"] = {
            r["resource_id"]: r["quantity"]
            for r in conn.execute("SELECT resource_id, quantity FROM balance WHERE account_id = ? AND quantity > 0", (st["public_account_id"],)).fetchall()
        }

    _write_json(snap_root / "world.json", {
        "world_id": world["id"],
        "seed": world["seed"],
        "day": world["day"],
        "year": year,
        "season": season,
        "day_of_season": day_of_season,
        "phase": world["phase"],
        "status": world["status"],
        "map_width": bundle.simulation.map_width,
        "map_height": bundle.simulation.map_height,
        "weather_pattern": world["weather_pattern"],
        "temperature_c_tenths": world["temperature_c_tenths"],
        "global_moisture_milli": world["global_moisture_milli"],
        "wildlife_stock": world["wildlife_stock"],
        "pollution_milli": world["pollution_milli"],
        "settlements": settlements,
        "structures": structures,
    })

    # 2. Terrain chunks (16x16)
    terrain_chunks: list[str] = []
    tiles = [dict(r) for r in conn.execute("SELECT x, y, biome, elevation, fertility_milli, moisture_milli, wood_stock_milli, stone_stock_milli, iron_ore_stock_milli, owner_id, settlement_id, passable, has_road, has_bridge FROM tile ORDER BY x, y").fetchall()]
    grouped_tiles: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for t in tiles:
        grouped_tiles.setdefault((t["x"] // TERRAIN_CHUNK_SIZE, t["y"] // TERRAIN_CHUNK_SIZE), []).append(t)
    for (cx, cy), chunk in sorted(grouped_tiles.items()):
        rel = f"terrain/chunk-{cx}-{cy}.json"
        terrain_chunks.append(rel)
        _write_json(snap_root / rel, chunk)

    # 3. Citizens index & per-citizen detail (<=20 KiB hot target)
    c_index: list[dict[str, Any]] = []
    for c in citizens_rows:
        age = citizen_age_years(c["birth_day"], world["day"])
        c_index.append({
            "id": c["id"],
            "name": c["name"],
            "age_years": age,
            "birth_day": c["birth_day"],
            "death_day": c["death_day"],
            "death_cause": c["death_cause"],
            "appearance_seed": c["appearance_seed"],
            "reproductive_category": c["reproductive_category"],
            "x": c["x"],
            "y": c["y"],
            "settlement_id": c["settlement_id"],
            "household_id": c["household_id"],
            "job": c["job"],
            "hobby": c["hobby"],
            "status": c["status"],
            "health_milli": c["health_milli"],
            "life_satisfaction_milli": c["life_satisfaction_milli"],
            "last_decision_mode": c["last_decision_mode"],
            "last_decision_day": c["last_decision_day"],
        })

        skills = [dict(r) for r in conn.execute("SELECT skill_id, level, xp FROM skill WHERE citizen_id = ? ORDER BY skill_id", (c["id"],)).fetchall()]
        goals = [dict(r) for r in conn.execute("SELECT * FROM goal WHERE citizen_id = ? ORDER BY id DESC LIMIT 10", (c["id"],)).fetchall()]
        plans = [dict(r) for r in conn.execute("SELECT * FROM plan WHERE citizen_id = ? ORDER BY created_day DESC LIMIT 5", (c["id"],)).fetchall()]
        inv = {r["resource_id"]: r["quantity"] for r in conn.execute("SELECT resource_id, quantity FROM balance WHERE account_id = ? AND quantity > 0", (c["account_id"],)).fetchall()}
        rels = [dict(r) for r in conn.execute("SELECT target_id, trust, affection, respect, fear, familiarity, is_friend, is_partner FROM relationship WHERE source_id = ? ORDER BY familiarity DESC LIMIT 20", (c["id"],)).fetchall()]
        beliefs = [dict(r) for r in conn.execute("SELECT claim_id, proposition, confidence_milli, last_updated_day FROM belief WHERE citizen_id = ? ORDER BY last_updated_day DESC LIMIT 16", (c["id"],)).fetchall()]
        mems = [dict(r) for r in conn.execute("SELECT id, day, kind, salience_milli, summary FROM memory WHERE citizen_id = ? ORDER BY day DESC, id DESC LIMIT 20", (c["id"],)).fetchall()]
        parents = [r["parent_id"] for r in conn.execute("SELECT parent_id FROM lineage WHERE child_id = ?", (c["id"],)).fetchall()]
        children = [r["child_id"] for r in conn.execute("SELECT child_id FROM lineage WHERE parent_id = ?", (c["id"],)).fetchall()]
        personal_ev = [
            {
                "id": e["id"], "seq": e["seq"], "day": e["day"], "phase": e["phase"], "type": e["type"],
                "cause_ids": json.loads(e["cause_ids_json"]), "root_id": e["root_id"],
                "headline": format_event_headline({
                    "id": e["id"], "seq": e["seq"], "day": e["day"], "type": e["type"],
                    "actor_id": e["actor_id"], "data": json.loads(e["data_json"]),
                }, citizen_names),
            }
            for e in conn.execute("SELECT * FROM event WHERE actor_id = ? ORDER BY seq DESC LIMIT 30", (c["id"],)).fetchall()
        ]
        _write_json(snap_root / f"citizens/{c['id']}.json", {
            "profile": c_index[-1],
            "needs": {
                "health_milli": c["health_milli"], "hunger_milli": c["hunger_milli"],
                "thirst_milli": c["thirst_milli"], "fatigue_milli": c["fatigue_milli"],
                "safety_deficit_milli": c["safety_deficit_milli"], "social_deficit_milli": c["social_deficit_milli"],
            },
            "emotion": json.loads(c["emotion_json"]),
            "personality": json.loads(c["personality_json"]),
            "values": json.loads(c["values_json"]),
            "skills": skills,
            "goals": goals,
            "plans": plans,
            "inventory": inv,
            "relationships": rels,
            "beliefs": beliefs,
            "memories": mems,
            "family": {"parents": parents, "children": children},
            "chronicle": personal_ev,
        })
    _write_json(snap_root / "citizens/index.json", c_index)

    # 4. Recent events (last 30 days) + causal explorer index + paginated yearly history
    recent_cutoff = max(0, world["day"] - 30)
    recent_rows = conn.execute(
        """SELECT * FROM event
           WHERE day >= ? AND type NOT IN (
               'CITIZEN_NEEDS_UPDATED', 'CITIZEN_NEEDS_BATCH_UPDATED',
               'CITIZEN_EMOTION_UPDATED', 'CITIZEN_EMOTION_BATCH_UPDATED',
               'CITIZEN_RATION_CONSUMED', 'CITIZEN_RATION_BATCH',
               'CITIZEN_SLEPT', 'CITIZEN_SLEEP_BATCH',
               'TILE_ENVIRONMENT_UPDATED', 'TILE_ENVIRONMENT_BATCH_UPDATED',
               'SPOILAGE_CARRY_BATCH_UPDATED', 'ACTION_PREFERENCE_UPDATED',
               'ACTION_PREFERENCE_BATCH_UPDATED', 'ROUTINE_ACTIONS_BATCH',
               'GOAL_REASSESSMENT_BATCH', 'RELATIONSHIP_BATCH_UPDATED'
           )
           ORDER BY seq DESC LIMIT 400""",
        (recent_cutoff,),
    ).fetchall()
    recent_events = []
    for e in recent_rows:
        ev_dict = {
            "id": e["id"], "seq": e["seq"], "day": e["day"], "phase": e["phase"], "type": e["type"],
            "actor_id": e["actor_id"], "target_ids": json.loads(e["target_ids_json"]),
            "tile": json.loads(e["tile_json"]) if e["tile_json"] else None,
            "cause_ids": json.loads(e["cause_ids_json"]), "root_id": e["root_id"],
            "data": json.loads(e["data_json"]),
        }
        ev_dict["headline"] = format_event_headline(ev_dict, citizen_names)
        recent_events.append(ev_dict)
    top_events = rank_top_events(recent_events, limit=5)
    _write_json(snap_root / "events/recent.json", {"events": recent_events, "top_events": top_events})

    # Activity (citizen movement/actions and visible world milestones from last 7 days for replay)
    act_rows = conn.execute(
        """SELECT seq, id, day, phase, type, actor_id, tile_json, data_json
           FROM event
           WHERE day >= ? AND type IN (
               'CITIZEN_MOVED', 'ACTION_SUCCEEDED', 'CITIZEN_CREATED', 'CITIZEN_DIED',
               'CROP_HARVESTED', 'CROP_PLANTED', 'STRUCTURE_CREATED', 'TASK_PROGRESSED',
               'MARKET_ORDER_CREATED', 'MARKET_ORDER_FILLED',
               'TECH_RESEARCH_PROGRESSED', 'TECH_UNLOCKED',
               'PROPOSAL_CREATED', 'BIRTH_COMPLETED', 'FESTIVAL_HELD'
           )
           ORDER BY seq DESC LIMIT 600""",
        (max(0, world["day"] - 7),),
    ).fetchall()
    _write_json(snap_root / "activity.json", [
        {
            "seq": r["seq"], "id": r["id"], "day": r["day"], "phase": r["phase"], "type": r["type"],
            "actor_id": r["actor_id"], "tile": json.loads(r["tile_json"]) if r["tile_json"] else None,
            "data": json.loads(r["data_json"]),
        }
        for r in reversed(act_rows)
    ])

    # Paginated yearly history
    history_pages: list[str] = []
    all_sig = conn.execute(
        "SELECT * FROM event WHERE type IN ('WORLD_INITIALIZED','BIRTH_COMPLETED','CITIZEN_DIED','TECH_UNLOCKED','SETTLEMENT_FOUNDED','INSTITUTION_CREATED','LAW_ENACTED','ELECTION_RESOLVED','CULTURE_CREATED','FESTIVAL_HELD','CREATOR_COMMAND_APPLIED','CREATOR_MESSAGE_RECEIVED','CITIZEN_REPLIED_TO_CREATOR','STRUCTURE_CREATED','CROP_HARVESTED','CASE_ADJUDICATED','CONFLICT_DECLARED','TREATY_PROPOSED') ORDER BY seq DESC LIMIT 1000"
    ).fetchall()
    by_year: dict[int, list[dict[str, Any]]] = {}
    for e in all_sig:
        y, _, _ = day_to_calendar(e["day"])
        ev_d = {
            "id": e["id"], "seq": e["seq"], "day": e["day"], "phase": e["phase"], "type": e["type"],
            "actor_id": e["actor_id"], "target_ids": json.loads(e["target_ids_json"]),
            "cause_ids": json.loads(e["cause_ids_json"]), "root_id": e["root_id"],
            "data": json.loads(e["data_json"]),
        }
        ev_d["headline"] = format_event_headline(ev_d, citizen_names)
        by_year.setdefault(y, []).append(ev_d)
    if not by_year:
        by_year[1] = []
    for y, evs in sorted(by_year.items()):
        rel = f"history/year-{y:04d}/page-1.json"
        history_pages.append(rel)
        _write_json(snap_root / rel, {"year": y, "page": 1, "events": evs[:200]})

    # 5. Economy, institutions, technology, commands
    metrics_hist = [json.loads(r["metrics_json"]) for r in conn.execute("SELECT metrics_json FROM metric_daily ORDER BY day DESC LIMIT 90").fetchall()]
    metrics_hist.reverse()
    open_orders = [dict(r) for r in conn.execute("SELECT id, actor_id, market_id, side, resource, qty_remaining, limit_price_cents, expiry_day FROM market_order WHERE status = 'open' ORDER BY created_seq DESC LIMIT 50").fetchall()]
    recent_trades = [dict(r) for r in conn.execute("SELECT * FROM market_trade ORDER BY day DESC, id DESC LIMIT 50").fetchall()]
    _write_json(snap_root / "economy.json", {
        "metrics_history": metrics_hist,
        "open_orders": open_orders,
        "recent_trades": recent_trades,
        "resources": {k: v.model_dump() for k, v in bundle.content.resources.items()},
    })

    _write_json(snap_root / "institutions.json", {
        "institutions": [dict(r) for r in conn.execute("SELECT * FROM institution ORDER BY id").fetchall()],
        "laws": [dict(r) for r in conn.execute("SELECT * FROM law ORDER BY enacted_day DESC").fetchall()],
        "proposals": [dict(r) for r in conn.execute("SELECT * FROM proposal ORDER BY created_day DESC LIMIT 30").fetchall()],
        "cases": [dict(r) for r in conn.execute("SELECT * FROM justice_case ORDER BY created_day DESC LIMIT 30").fetchall()],
        "cultures": [dict(r) for r in conn.execute("SELECT * FROM culture ORDER BY id").fetchall()],
        "treaties": [dict(r) for r in conn.execute("SELECT * FROM treaty ORDER BY id").fetchall()],
        "conflicts": [dict(r) for r in conn.execute("SELECT * FROM conflict ORDER BY id").fetchall()],
    })

    _write_json(snap_root / "technology.json", {
        "catalog": {k: v.model_dump() for k, v in bundle.content.technologies.items()},
        "progress": [dict(r) for r in conn.execute("SELECT * FROM technology ORDER BY settlement_id, tech_id").fetchall()],
        "knowledge_records": [dict(r) for r in conn.execute("SELECT * FROM knowledge_record ORDER BY id").fetchall()],
        "power_accounts": [dict(r) for r in conn.execute("SELECT * FROM power_account ORDER BY settlement_id").fetchall()],
    })

    _write_json(snap_root / "commands.json", {
        "receipts": [dict(r) for r in conn.execute("SELECT * FROM command_receipt ORDER BY accepted_at DESC LIMIT 50").fetchall()],
        "public_texts": [dict(r) for r in conn.execute("SELECT * FROM public_text ORDER BY id DESC LIMIT 50").fetchall()],
    })

    now_iso = last_success_utc or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    next_slot_epoch = (world["last_completed_slot"] + 1) * bundle.simulation.slot_seconds
    next_slot_iso = datetime.fromtimestamp(next_slot_epoch, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    latest_metrics = metrics_hist[-1] if metrics_hist else {
        "day": world["day"],
        "population": sum(1 for c in citizens_rows if c["status"] != "dead"),
    }

    quota_path = state_dir / "ops" / "quota.json"
    observed_ai_mode = bundle.ai.mode
    observed_ai_profile = bundle.ai.profile
    if quota_path.exists():
        try:
            qdata = json.loads(quota_path.read_text(encoding="utf-8"))
            if int(qdata.get("lifetime_used", 0)) > 0 or int(qdata.get("reserved_today", 0)) > 0:
                if observed_ai_mode == "offline":
                    observed_ai_mode = "budgeted"
                if int(qdata.get("used_today", 0)) > 5 or int(qdata.get("reserved_today", 0)) > 5:
                    observed_ai_profile = "target"
        except Exception:
            pass

    manifest = {
        "world_id": world["id"],
        "schema_version": world["schema_version"],
        "rules_version": world["rules_version"],
        "snapshot_id": snapshot_id,
        "day": world["day"],
        "year": year,
        "season": season,
        "day_of_season": day_of_season,
        "phase": world["phase"],
        "status": world["status"],
        "last_success_utc": now_iso,
        "last_slot": world["last_completed_slot"],
        "next_nominal_slot_utc": next_slot_iso if bundle.owner.github_actions_schedule_approved else None,
        "schedule_enabled": bundle.owner.github_actions_schedule_approved,
        "state_revision": state_revision,
        "latest_event_seq": world["last_seq"],
        "ai_mode": observed_ai_mode,
        "ai_profile": observed_ai_profile,
        "primary_model": bundle.ai.primary_model,
        "metrics": latest_metrics,
        "available_chunks": {
            "terrain": terrain_chunks,
            "history": history_pages,
        },
        "health": health,
    }
    _write_json(out_dir / "data" / "manifest.json", manifest)
    return manifest
