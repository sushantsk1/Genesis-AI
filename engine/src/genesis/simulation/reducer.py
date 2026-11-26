"""Single authoritative SQLite event reducer (§3.3, §4, §24.4)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from genesis.domain.event import DomainEvent
from genesis.storage.sqlite import canonical_json


class ReducerError(RuntimeError):
    """Raised on conflicting duplicate event, invariant violation, or unknown event type."""


class Reducer:
    """Applies typed DomainEvents atomically inside an active SQLite transaction."""

    def apply(self, conn: sqlite3.Connection, event: DomainEvent) -> None:
        # Idempotency & sequence monotonicity check
        existing = conn.execute(
            "SELECT seq, id FROM event WHERE seq = ? OR id = ?",
            (event.seq, event.id),
        ).fetchone()
        if existing is not None:
            raise ReducerError(
                f"Duplicate/conflicting event seq={event.seq} id={event.id} (existing seq={existing['seq']} id={existing['id']})"
            )

        world_row = conn.execute("SELECT last_seq FROM world WHERE id = ?", (event.world_id,)).fetchone()
        if world_row is not None and event.seq != world_row["last_seq"] + 1:
            raise ReducerError(
                f"Non-monotonic event seq {event.seq}; expected {world_row['last_seq'] + 1}"
            )

        # Insert event log row
        conn.execute(
            """INSERT INTO event(
                seq, id, world_id, epoch_id, day, phase, type, actor_id,
                target_ids_json, tile_json, cause_ids_json, root_id, batch_id,
                batch_order, visibility, data_json, rules_version, schema_version, created_at_utc
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                event.seq,
                event.id,
                event.world_id,
                event.epoch_id,
                event.day,
                event.phase,
                event.type,
                event.actor_id,
                canonical_json(event.target_ids),
                canonical_json(list(event.tile)) if event.tile is not None else None,
                canonical_json(event.cause_ids),
                event.root_id,
                event.batch_id,
                event.batch_order,
                event.visibility,
                canonical_json(event.data),
                event.rules_version,
                event.schema_version,
                event.created_at_utc,
            ),
        )
        if world_row is not None:
            conn.execute("UPDATE world SET last_seq = ? WHERE id = ?", (event.seq, event.world_id))

        self._dispatch(conn, event)

    def _dispatch(self, conn: sqlite3.Connection, event: DomainEvent) -> None:
        t = event.type
        d = event.data

        if t == "WORLD_CLOCK_UPDATED":
            conn.execute(
                """UPDATE world SET day = ?, phase = ?, last_completed_slot = ?, pending_slot = ?,
                   days_completed_in_pending_slot = ?, skipped_slots = ?, status = ?
                   WHERE id = ?""",
                (
                    d["day"],
                    d["phase"],
                    d["last_completed_slot"],
                    d.get("pending_slot"),
                    d.get("days_completed_in_pending_slot", 0),
                    d.get("skipped_slots", 0),
                    d.get("status", "running"),
                    event.world_id,
                ),
            )
        elif t == "WORLD_PAUSED":
            conn.execute(
                "UPDATE world SET paused = 1, pause_started_at = ?, status = 'paused' WHERE id = ?",
                (d.get("pause_started_at"), event.world_id),
            )
        elif t == "WORLD_RESUMED":
            conn.execute(
                """UPDATE world SET paused = 0, pause_started_at = NULL,
                   last_completed_slot = ?, skipped_slots = skipped_slots + ?, status = ?
                   WHERE id = ?""",
                (d["last_completed_slot"], d.get("skipped_slots", 0), d.get("status", "running"), event.world_id),
            )
        elif t == "WORLD_STATUS_CHANGED":
            conn.execute("UPDATE world SET status = ? WHERE id = ?", (d["status"], event.world_id))

        elif t == "WEATHER_UPDATED":
            conn.execute(
                """UPDATE world SET weather_pattern = ?, temperature_c_tenths = ?,
                   global_moisture_milli = ?, drought_streak_days = ?, flood_streak_days = ?
                   WHERE id = ?""",
                (
                    d["weather_pattern"],
                    d["temperature_c_tenths"],
                    d["global_moisture_milli"],
                    d["drought_streak_days"],
                    d["flood_streak_days"],
                    event.world_id,
                ),
            )
        elif t == "TILE_ENVIRONMENT_UPDATED":
            conn.execute(
                """UPDATE tile SET moisture_milli = ?, fertility_milli = ?,
                   wood_stock_milli = ?, stone_stock_milli = ?, iron_ore_stock_milli = ?,
                   gold_ore_stock_milli = ?, water_stock_milli = ?, replant_days_remaining = ?
                   WHERE x = ? AND y = ?""",
                (
                    d["moisture_milli"],
                    d["fertility_milli"],
                    d["wood_stock_milli"],
                    d["stone_stock_milli"],
                    d["iron_ore_stock_milli"],
                    d["gold_ore_stock_milli"],
                    d["water_stock_milli"],
                    d.get("replant_days_remaining", 0),
                    d["x"],
                    d["y"],
                ),
            )
        elif t == "TILE_ENVIRONMENT_BATCH_UPDATED":
            conn.executemany(
                """UPDATE tile SET moisture_milli = ?, fertility_milli = ?,
                   wood_stock_milli = ?, stone_stock_milli = ?, iron_ore_stock_milli = ?,
                   gold_ore_stock_milli = ?, water_stock_milli = ?, replant_days_remaining = ?
                   WHERE x = ? AND y = ?""",
                [
                    (u[2], u[3], u[4], u[5], u[6], u[7], u[8], u[9], u[0], u[1])
                    for u in d["updates"]
                ],
            )
        elif t == "SPOILAGE_CARRY_BATCH_UPDATED":
            conn.executemany(
                "UPDATE balance SET carry_milli = ? WHERE account_id = ? AND resource_id = ?",
                [(u[2], u[0], u[1]) for u in d["updates"]],
            )
        elif t == "WILDLIFE_UPDATED":
            conn.execute(
                "UPDATE world SET wildlife_stock = ?, wildlife_capacity = ? WHERE id = ?",
                (d["wildlife_stock"], d["wildlife_capacity"], event.world_id),
            )
        elif t == "POLLUTION_UPDATED":
            conn.execute("UPDATE world SET pollution_milli = ? WHERE id = ?", (d["pollution_milli"], event.world_id))

        elif t == "LEDGER_TRANSFER":
            self._apply_ledger_transfer(conn, event.id, event.day, d)
        elif t == "LEDGER_BATCH_TRANSFER":
            for tr in d["transfers"]:
                self._apply_ledger_transfer(
                    conn,
                    event.id,
                    event.day,
                    {
                        "ledger_id": tr[0],
                        "debit_account": tr[1],
                        "credit_account": tr[2],
                        "resource_id": tr[3],
                        "quantity": tr[4],
                        "reason": tr[5],
                    },
                )

        elif t == "ACCOUNT_CREATED":
            conn.execute(
                "INSERT INTO account(id, owner_type, owner_id, kind, capacity_limits_json) VALUES (?, ?, ?, ?, ?)",
                (
                    d["id"],
                    d["owner_type"],
                    d.get("owner_id"),
                    d.get("kind", "normal"),
                    canonical_json(d.get("capacity_limits", {})),
                ),
            )

        elif t == "CITIZEN_CREATED":
            c = d["citizen"]
            conn.execute(
                """INSERT INTO citizen(
                    id, name, birth_day, death_day, death_cause, appearance_seed, reproductive_category,
                    x, y, settlement_id, household_id, account_id, job, hobby,
                    health_milli, hunger_milli, thirst_milli, fatigue_milli,
                    safety_deficit_milli, social_deficit_milli, life_satisfaction_milli,
                    emotion_json, personality_json, values_json, status,
                    last_decision_day, last_decision_mode, last_llm_day, last_llm_attempt_day,
                    last_goal_reassess_day, action_preferences_json, recent_action_families_json, failed_action_counts_json
                ) VALUES (?, ?, ?, NULL, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'alive', ?, ?, -1, -1, ?, '{}', '[]', '{}')""",
                (
                    c["id"], c["name"], c["birth_day"], c["appearance_seed"], c["reproductive_category"],
                    c["x"], c["y"], c.get("settlement_id"), c.get("household_id"), c["account_id"],
                    c.get("job"), c.get("hobby", "storytelling"),
                    c.get("health_milli", 1000), c.get("hunger_milli", 100), c.get("thirst_milli", 100),
                    c.get("fatigue_milli", 100), c.get("safety_deficit_milli", 0),
                    c.get("social_deficit_milli", 100), c.get("life_satisfaction_milli", 700),
                    canonical_json(c["emotion"]), canonical_json(c["personality"]), canonical_json(c["values"]),
                    c.get("last_decision_day", -1), c.get("last_decision_mode", "genesis"),
                    c.get("last_goal_reassess_day", 0),
                ),
            )
            for sk_id, lvl in d.get("skills", {}).items():
                conn.execute(
                    "INSERT INTO skill(citizen_id, skill_id, level, xp) VALUES (?, ?, ?, 0)",
                    (c["id"], sk_id, lvl),
                )
            for parent_id in d.get("parent_ids", []):
                conn.execute(
                    "INSERT INTO lineage(child_id, parent_id, relation_type) VALUES (?, ?, 'parent')",
                    (c["id"], parent_id),
                )

        elif t == "CITIZEN_MOVED":
            conn.execute(
                "UPDATE citizen SET x = ?, y = ?, fatigue_milli = ? WHERE id = ?",
                (d["to_x"], d["to_y"], d["fatigue_milli"], event.actor_id),
            )
        elif t == "CITIZEN_NEEDS_UPDATED":
            conn.execute(
                """UPDATE citizen SET hunger_milli = ?, thirst_milli = ?, fatigue_milli = ?,
                   safety_deficit_milli = ?, social_deficit_milli = ?,
                   health_milli = ?, life_satisfaction_milli = ?,
                   illness_days_remaining = ?, illness_daily_damage_milli = ?
                   WHERE id = ?""",
                (
                    d["hunger_milli"], d["thirst_milli"], d["fatigue_milli"],
                    d["safety_deficit_milli"], d["social_deficit_milli"],
                    d["health_milli"], d["life_satisfaction_milli"],
                    d.get("illness_days_remaining", 0), d.get("illness_daily_damage_milli", 0),
                    d["citizen_id"],
                ),
            )
        elif t == "CITIZEN_NEEDS_BATCH_UPDATED":
            conn.executemany(
                """UPDATE citizen SET hunger_milli = ?, thirst_milli = ?, fatigue_milli = ?,
                   safety_deficit_milli = ?, social_deficit_milli = ?,
                   health_milli = ?, life_satisfaction_milli = ?,
                   illness_days_remaining = ?, illness_daily_damage_milli = ?
                   WHERE id = ?""",
                [(u[1], u[2], u[3], u[4], u[5], u[6], u[7], u[8], u[9], u[0]) for u in d["updates"]],
            )
        elif t == "CITIZEN_RATION_CONSUMED":
            cid = d["citizen_id"]
            conn.execute(
                """INSERT INTO ration_service(citizen_id, day, food_consumed_milli, water_consumed_milli, slept_night, sheltered)
                   VALUES (?, ?, ?, ?, 0, 0)
                   ON CONFLICT(citizen_id, day) DO UPDATE SET
                   food_consumed_milli = food_consumed_milli + excluded.food_consumed_milli,
                   water_consumed_milli = water_consumed_milli + excluded.water_consumed_milli""",
                (cid, event.day, d.get("food_milli", 0), d.get("water_milli", 0)),
            )
            conn.execute(
                "UPDATE citizen SET hunger_milli = ?, thirst_milli = ? WHERE id = ?",
                (d["hunger_milli"], d["thirst_milli"], cid),
            )
        elif t == "CITIZEN_RATION_BATCH":
            conn.executemany(
                """INSERT INTO ration_service(citizen_id, day, food_consumed_milli, water_consumed_milli, slept_night, sheltered)
                   VALUES (?, ?, ?, ?, 0, 0)
                   ON CONFLICT(citizen_id, day) DO UPDATE SET
                   food_consumed_milli = food_consumed_milli + excluded.food_consumed_milli,
                   water_consumed_milli = water_consumed_milli + excluded.water_consumed_milli""",
                [(u[0], event.day, u[1], u[2]) for u in d["updates"]],
            )
            conn.executemany(
                "UPDATE citizen SET hunger_milli = ?, thirst_milli = ? WHERE id = ?",
                [(u[3], u[4], u[0]) for u in d["updates"]],
            )
        elif t == "CITIZEN_SLEPT":
            cid = d["citizen_id"]
            conn.execute(
                """INSERT INTO ration_service(citizen_id, day, food_consumed_milli, water_consumed_milli, slept_night, sheltered)
                   VALUES (?, ?, 0, 0, 1, ?)
                   ON CONFLICT(citizen_id, day) DO UPDATE SET
                   slept_night = 1, sheltered = excluded.sheltered""",
                (cid, event.day, 1 if d["sheltered"] else 0),
            )
            conn.execute("UPDATE citizen SET fatigue_milli = ? WHERE id = ?", (d["fatigue_milli"], cid))
        elif t == "CITIZEN_SLEEP_BATCH":
            conn.executemany(
                """INSERT INTO ration_service(citizen_id, day, food_consumed_milli, water_consumed_milli, slept_night, sheltered)
                   VALUES (?, ?, 0, 0, 1, ?)
                   ON CONFLICT(citizen_id, day) DO UPDATE SET
                   slept_night = 1, sheltered = excluded.sheltered""",
                [(u[0], event.day, u[1]) for u in d["updates"]],
            )
            conn.executemany(
                "UPDATE citizen SET fatigue_milli = ? WHERE id = ?",
                [(u[2], u[0]) for u in d["updates"]],
            )

        elif t == "CITIZEN_EMOTION_UPDATED":
            conn.execute(
                "UPDATE citizen SET emotion_json = ? WHERE id = ?",
                (canonical_json(d["emotion"]), d["citizen_id"]),
            )
        elif t == "CITIZEN_EMOTION_BATCH_UPDATED":
            conn.executemany(
                "UPDATE citizen SET emotion_json = ? WHERE id = ?",
                [(canonical_json(u[1]), u[0]) for u in d["updates"]],
            )
        elif t == "CITIZEN_DIED":
            cid = d["citizen_id"]
            conn.execute(
                "UPDATE citizen SET status = 'dead', death_day = ?, death_cause = ?, health_milli = 0 WHERE id = ?",
                (event.day, d["cause"], cid),
            )
            conn.execute(
                "UPDATE task SET status = 'cancelled' WHERE actor_id = ? AND status = 'active'",
                (cid,),
            )
            conn.execute(
                "UPDATE job_contract SET status = 'completed' WHERE worker_id = ? AND status = 'active'",
                (cid,),
            )
            conn.execute(
                "UPDATE plan SET status = 'interrupted', interrupt_reason = 'death' WHERE citizen_id = ? AND status = 'active'",
                (cid,),
            )

        elif t == "SKILL_XP_GAINED":
            conn.execute(
                """INSERT INTO skill(citizen_id, skill_id, level, xp) VALUES (?, ?, ?, ?)
                   ON CONFLICT(citizen_id, skill_id) DO UPDATE SET level = excluded.level, xp = excluded.xp""",
                (d["citizen_id"], d["skill_id"], d["new_level"], d["new_xp"]),
            )
        elif t == "PERSONALITY_NUDGED":
            conn.execute(
                "UPDATE citizen SET personality_json = ? WHERE id = ?",
                (canonical_json(d["personality"]), d["citizen_id"]),
            )
        elif t == "ACTION_PREFERENCE_UPDATED":
            conn.execute(
                """UPDATE citizen SET action_preferences_json = ?, recent_action_families_json = ?,
                   failed_action_counts_json = ?, last_decision_day = ?, last_decision_mode = ?,
                   last_llm_day = COALESCE(?, last_llm_day),
                   last_llm_attempt_day = COALESCE(?, last_llm_attempt_day)
                   WHERE id = ?""",
                (
                    canonical_json(d["action_preferences"]),
                    canonical_json(d["recent_action_families"]),
                    canonical_json(d["failed_action_counts"]),
                    event.day,
                    d["decision_mode"],
                    d.get("last_llm_day"),
                    d.get("last_llm_attempt_day"),
                    d["citizen_id"],
                ),
            )
        elif t == "ACTION_PREFERENCE_BATCH_UPDATED":
            conn.executemany(
                """UPDATE citizen SET action_preferences_json = ?, recent_action_families_json = ?,
                   failed_action_counts_json = ?, last_decision_day = ?, last_decision_mode = ?,
                   last_llm_day = COALESCE(?, last_llm_day),
                   last_llm_attempt_day = COALESCE(?, last_llm_attempt_day)
                   WHERE id = ?""",
                [
                    (
                        canonical_json(u[1]),
                        canonical_json(u[2]),
                        canonical_json(u[3]),
                        event.day,
                        u[4],
                        u[5] if len(u) > 5 else None,
                        u[6] if len(u) > 6 else None,
                        u[0],
                    )
                    for u in d["updates"]
                ],
            )
        elif t == "ROUTINE_ACTIONS_BATCH":
            # Lossless compact batch of routine REST/NO_OP phase actions
            fatigue_updates = [(u[2], u[0]) for u in d.get("rest_updates", [])]
            if fatigue_updates:
                conn.executemany("UPDATE citizen SET fatigue_milli = ? WHERE id = ?", fatigue_updates)
        elif t == "GOAL_REASSESSMENT_BATCH":
            conn.executemany(
                "UPDATE citizen SET last_goal_reassess_day = ? WHERE id = ?",
                [(event.day, cid) for cid in d["citizen_ids"]],
            )
        elif t == "HOUSEHOLD_CHILD_ATTEMPTED":
            conn.execute(
                "UPDATE household SET last_child_attempt_day = ? WHERE id = ?",
                (event.day, d["household_id"]),
            )
        elif t == "GUARDIANSHIP_ADOPTED":
            conn.execute(
                "UPDATE citizen SET household_id = ? WHERE id = ?",
                (d["household_id"], d["child_id"]),
            )
            conn.execute(
                "INSERT OR IGNORE INTO lineage(child_id, parent_id, relation_type) VALUES (?, ?, 'guardian')",
                (d["child_id"], d["guardian_id"]),
            )

        elif t == "GOAL_CREATED":
            g = d
            conn.execute(
                """INSERT INTO goal(id, citizen_id, kind, target_id, priority_milli, progress_milli, status, is_long_term, deadline_day, created_day)
                   VALUES (?, ?, ?, ?, ?, ?, 'active', ?, ?, ?)""",
                (
                    g["id"], g["citizen_id"], g["kind"], g.get("target_id"),
                    g["priority_milli"], g.get("progress_milli", 0),
                    1 if g.get("is_long_term") else 0, g.get("deadline_day"), event.day,
                ),
            )
        elif t == "GOAL_UPDATED":
            conn.execute(
                "UPDATE goal SET progress_milli = ?, status = ? WHERE id = ?",
                (d["progress_milli"], d["status"], d["goal_id"]),
            )
        elif t == "PLAN_CREATED":
            p = d
            conn.execute(
                """INSERT INTO plan(id, citizen_id, origin_decision_event, origin_mode, goal_id, template_id,
                   target_ids_json, created_day, review_due_day, expiry_day, step_index, status, interrupt_reason, rules_version)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'active', NULL, ?)""",
                (
                    p["id"], p["citizen_id"], p["origin_decision_event"], p["origin_mode"],
                    p.get("goal_id"), p["template_id"], canonical_json(p.get("target_ids", [])),
                    event.day, p["review_due_day"], p["expiry_day"], event.rules_version,
                ),
            )
        elif t == "PLAN_STEP_ADVANCED":
            conn.execute("UPDATE plan SET step_index = ? WHERE id = ?", (d["step_index"], d["plan_id"]))
        elif t == "PLAN_STATUS_CHANGED":
            conn.execute(
                "UPDATE plan SET status = ?, interrupt_reason = ? WHERE id = ?",
                (d["status"], d.get("interrupt_reason"), d["plan_id"]),
            )

        elif t == "CLAIM_CREATED":
            conn.execute(
                """INSERT INTO claim(id, kind, subject_id, object_id, content_code, origin_event_id, is_false_rumor)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    d["id"], d["kind"], d["subject_id"], d.get("object_id", ""),
                    d["content_code"], d["origin_event_id"], 1 if d.get("is_false_rumor") else 0,
                ),
            )
        elif t == "OBSERVATION_RECORDED":
            conn.execute(
                """INSERT INTO observation(id, citizen_id, claim_id, event_id, source_id, confidence_milli, observed_day)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    d["id"], d["citizen_id"], d["claim_id"], d["event_id"],
                    d["source_id"], d["confidence_milli"], event.day,
                ),
            )
        elif t == "BELIEF_UPDATED":
            conn.execute(
                """INSERT INTO belief(citizen_id, claim_id, proposition, confidence_milli, provenance_event_ids_json,
                   source_ids_json, last_updated_day, contradicts_claim_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(citizen_id, claim_id) DO UPDATE SET
                   confidence_milli = excluded.confidence_milli,
                   provenance_event_ids_json = excluded.provenance_event_ids_json,
                   source_ids_json = excluded.source_ids_json,
                   last_updated_day = excluded.last_updated_day""",
                (
                    d["citizen_id"], d["claim_id"], d["proposition"], d["confidence_milli"],
                    canonical_json(d["provenance_event_ids"]), canonical_json(d["source_ids"]),
                    event.day, d.get("contradicts_claim_id"),
                ),
            )
        elif t == "MEMORY_ADDED":
            conn.execute(
                """INSERT INTO memory(id, citizen_id, day, event_ids_json, kind, salience_milli, tags_json, summary, visibility, related_citizen_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    d["id"], d["citizen_id"], event.day, canonical_json(d["event_ids"]),
                    d["kind"], d["salience_milli"], canonical_json(d["tags"]),
                    d["summary"], d.get("visibility", "private"), d.get("related_citizen_id"),
                ),
            )
            ep_cap = int(d.get("episodic_cap", 64))
            sem_cap = int(d.get("semantic_cap", 32))
            if d["kind"] == "episodic":
                rows = conn.execute(
                    "SELECT id FROM memory WHERE citizen_id = ? AND kind = 'episodic' ORDER BY day DESC, id DESC",
                    (d["citizen_id"],),
                ).fetchall()
                if len(rows) > ep_cap:
                    conn.executemany("DELETE FROM memory WHERE id = ?", [(r["id"],) for r in rows[ep_cap:]])
            else:
                rows = conn.execute(
                    "SELECT id FROM memory WHERE citizen_id = ? AND kind != 'episodic' ORDER BY salience_milli DESC, day DESC, id DESC",
                    (d["citizen_id"],),
                ).fetchall()
                if len(rows) > sem_cap:
                    conn.executemany("DELETE FROM memory WHERE id = ?", [(r["id"],) for r in rows[sem_cap:]])

        elif t == "INTENT_PROPOSED" or t == "ACTION_SUCCEEDED" or t == "ACTION_REJECTED":
            pass

        elif t == "CROP_PLANTED":
            conn.execute(
                """INSERT INTO crop(id, plot_id, owner_id, planted_day, seed_input_milli, growth_units,
                   tended_days, last_tended_day, moisture_milli, fertility_at_planting_milli, damage_milli, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)""",
                (
                    d["id"], d["plot_id"], d["owner_id"], event.day, d["seed_input_milli"],
                    d.get("growth_units", 0), d.get("tended_days", 0), d.get("last_tended_day", -1),
                    d["moisture_milli"], d["fertility_at_planting_milli"], d.get("status", "growing"),
                ),
            )
        elif t == "CROP_PROGRESSED":
            conn.execute(
                """UPDATE crop SET growth_units = ?, tended_days = ?, last_tended_day = ?,
                   moisture_milli = ?, damage_milli = ?, status = ? WHERE id = ?""",
                (
                    d["growth_units"], d["tended_days"], d["last_tended_day"],
                    d["moisture_milli"], d["damage_milli"], d["status"], d["crop_id"],
                ),
            )
        elif t == "CROP_PROGRESSED_BATCH":
            conn.executemany(
                """UPDATE crop SET growth_units = ?, tended_days = ?, last_tended_day = ?,
                   moisture_milli = ?, damage_milli = ?, status = ? WHERE id = ?""",
                [(u[1], u[2], u[3], u[4], u[5], u[6], u[0]) for u in d["updates"]],
            )
        elif t == "CROP_HARVESTED":
            conn.execute("UPDATE crop SET status = 'harvested' WHERE id = ?", (d["crop_id"],))
        elif t == "CROP_FAILED":
            conn.execute("UPDATE crop SET status = 'failed' WHERE id = ?", (d["crop_id"],))

        elif t == "TASK_CREATED":
            conn.execute(
                """INSERT INTO task(id, actor_id, kind, target_json, progress, required_work, reserved_account_id, deadline_day, status)
                   VALUES (?, ?, ?, ?, 0, ?, ?, ?, 'active')""",
                (
                    d["id"], d.get("actor_id"), d["kind"], canonical_json(d["target"]),
                    d["required_work"], d.get("reserved_account_id"), d.get("deadline_day"),
                ),
            )
        elif t == "TASK_PROGRESSED":
            conn.execute("UPDATE task SET progress = ? WHERE id = ?", (d["progress"], d["task_id"]))
        elif t == "TASK_COMPLETED":
            conn.execute("UPDATE task SET progress = required_work, status = 'completed' WHERE id = ?", (d["task_id"],))
        elif t == "TASK_CANCELLED":
            conn.execute("UPDATE task SET status = 'cancelled' WHERE id = ?", (d["task_id"],))

        elif t == "STRUCTURE_CREATED":
            s = d
            conn.execute(
                """INSERT INTO structure(id, kind, owner_account_id, settlement_id, x, y, width, height, condition_bp, status, capacity, inventory_account_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    s["id"], s["kind"], s["owner_account_id"], s.get("settlement_id"),
                    s["x"], s["y"], s.get("width", 1), s.get("height", 1),
                    s.get("condition_bp", 10000), s.get("status", "active"),
                    s.get("capacity", 4), s.get("inventory_account_id"),
                ),
            )
            if s["kind"] == "road":
                conn.execute("UPDATE tile SET has_road = 1 WHERE x = ? AND y = ?", (s["x"], s["y"]))
                conn.execute("UPDATE world SET terrain_version = terrain_version + 1 WHERE id = ?", (event.world_id,))
            elif s["kind"] == "bridge":
                conn.execute("UPDATE tile SET has_bridge = 1, passable = 1 WHERE x = ? AND y = ?", (s["x"], s["y"]))
                conn.execute("UPDATE world SET terrain_version = terrain_version + 1 WHERE id = ?", (event.world_id,))
            if s["kind"] in ("workshop", "school", "clinic", "mill", "steam_plant", "factory", "generator", "comm_station", "solar_wind_array", "compute_lab", "observatory", "fusion_reactor"):
                conn.execute(
                    "INSERT OR IGNORE INTO facility(structure_id, settlement_id, operational, power_required_milli, power_supplied_milli, last_used_day) VALUES (?, ?, 1, ?, 0, -1)",
                    (s["id"], s.get("settlement_id"), s.get("power_required_milli", 0)),
                )
        elif t == "STRUCTURE_CONDITION_UPDATED":
            conn.execute(
                "UPDATE structure SET condition_bp = ?, status = ? WHERE id = ?",
                (d["condition_bp"], d["status"], d["structure_id"]),
            )
        elif t == "STRUCTURE_CONDITION_BATCH_UPDATED":
            conn.executemany(
                "UPDATE structure SET condition_bp = ?, status = ? WHERE id = ?",
                [(u[1], u[2], u[0]) for u in d["updates"]],
            )
        elif t == "STRUCTURE_DEMOLISHED":
            conn.execute("UPDATE structure SET condition_bp = 0, status = 'ruined' WHERE id = ?", (d["structure_id"],))

        elif t == "MARKET_ORDER_CREATED":
            o = d
            conn.execute(
                """INSERT INTO market_order(id, actor_id, market_id, side, resource, qty_remaining,
                   limit_price_cents, escrow_account_id, escrow_cents_remaining, created_seq, expiry_day, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open')""",
                (
                    o["id"], o["actor_id"], o["market_id"], o["side"], o["resource"],
                    o["qty_remaining"], o["limit_price_cents"], o["escrow_account_id"],
                    o.get("escrow_cents_remaining", 0), event.seq, o["expiry_day"],
                ),
            )
        elif t == "MARKET_ORDER_FILLED":
            conn.execute(
                "UPDATE market_order SET qty_remaining = ?, escrow_cents_remaining = ?, status = ? WHERE id = ?",
                (d["qty_remaining"], d["escrow_cents_remaining"], d["status"], d["order_id"]),
            )
            if "trade" in d:
                tr = d["trade"]
                conn.execute(
                    """INSERT INTO market_trade(id, market_id, day, resource, quantity, price_cents, buyer_id, seller_id, event_id)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (tr["id"], tr["market_id"], event.day, tr["resource"], tr["quantity"], tr["price_cents"], tr["buyer_id"], tr["seller_id"], event.id),
                )
        elif t == "MARKET_ORDER_CANCELLED":
            conn.execute("UPDATE market_order SET status = 'cancelled', qty_remaining = 0, escrow_cents_remaining = 0 WHERE id = ?", (d["order_id"],))
        elif t == "MARKET_ORDER_EXPIRED":
            conn.execute("UPDATE market_order SET status = 'expired', qty_remaining = 0, escrow_cents_remaining = 0 WHERE id = ?", (d["order_id"],))

        elif t == "JOB_CONTRACT_CREATED":
            conn.execute(
                """INSERT INTO job_contract(id, employer_account_id, worker_id, job_kind, daily_wage_cents, start_day, end_day, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 'active')""",
                (d["id"], d["employer_account_id"], d["worker_id"], d["job_kind"], d["daily_wage_cents"], event.day, d["end_day"]),
            )
            conn.execute("UPDATE citizen SET job = ? WHERE id = ?", (d["job_kind"], d["worker_id"]))
        elif t == "JOB_CONTRACT_ENDED":
            conn.execute("UPDATE job_contract SET status = ? WHERE id = ?", (d["status"], d["contract_id"]))
            conn.execute("UPDATE citizen SET job = NULL WHERE id = ?", (d["worker_id"],))

        elif t == "DEBT_CREATED":
            conn.execute(
                """INSERT INTO debt(id, creditor_account_id, debtor_account_id, principal_cents, remaining_cents, due_day, status)
                   VALUES (?, ?, ?, ?, ?, ?, 'open')""",
                (d["id"], d["creditor_account_id"], d["debtor_account_id"], d["amount_cents"], d["amount_cents"], d["due_day"]),
            )
        elif t == "DEBT_REPAID":
            conn.execute(
                "UPDATE debt SET remaining_cents = ?, status = ? WHERE id = ?",
                (d["remaining_cents"], d["status"], d["debt_id"]),
            )

        elif t == "PROPERTY_TRANSFERRED":
            if d["target_type"] == "tile":
                conn.execute("UPDATE tile SET owner_id = ? WHERE x = ? AND y = ?", (d["new_owner_account_id"], d["x"], d["y"]))
            elif d["target_type"] == "structure":
                conn.execute("UPDATE structure SET owner_account_id = ? WHERE id = ?", (d["new_owner_account_id"], d["target_id"]))

        elif t == "LEASE_CREATED":
            conn.execute(
                """INSERT INTO lease(id, lessor_account_id, lessee_account_id, target_type, target_id, daily_rent_cents, start_day, end_day, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active')""",
                (d["id"], d["lessor_account_id"], d["lessee_account_id"], d["target_type"], d["target_id"], d["daily_rent_cents"], event.day, d["end_day"]),
            )
        elif t == "LEASE_EXPIRED":
            conn.execute("UPDATE lease SET status = 'expired' WHERE id = ?", (d["lease_id"],))

        elif t == "ESTATE_OPENED":
            conn.execute(
                "INSERT INTO estate(id, deceased_citizen_id, opened_day, settled_day, status, summary_json) VALUES (?, ?, ?, NULL, 'open', '{}')",
                (d["id"], d["deceased_citizen_id"], event.day),
            )
        elif t == "ESTATE_SETTLED":
            conn.execute(
                "UPDATE estate SET settled_day = ?, status = 'settled', summary_json = ? WHERE id = ?",
                (event.day, canonical_json(d["summary"]), d["estate_id"]),
            )

        elif t == "HOUSEHOLD_CREATED":
            conn.execute(
                "INSERT INTO household(id, dwelling_id, shared_account_id, settlement_id, last_child_attempt_day) VALUES (?, ?, ?, ?, -100)",
                (d["id"], d.get("dwelling_id"), d["shared_account_id"], d.get("settlement_id")),
            )

        elif t == "RELATIONSHIP_UPDATED":
            conn.execute(
                """INSERT INTO relationship(source_id, target_id, trust, affection, respect, fear, familiarity, resentment, obligation_milli, is_friend, is_partner, last_interaction_day, evidence_event_ids_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(source_id, target_id) DO UPDATE SET
                   trust = excluded.trust, affection = excluded.affection, respect = excluded.respect,
                   fear = excluded.fear, familiarity = excluded.familiarity, resentment = excluded.resentment,
                   obligation_milli = excluded.obligation_milli, is_friend = excluded.is_friend,
                   is_partner = excluded.is_partner, last_interaction_day = excluded.last_interaction_day,
                   evidence_event_ids_json = excluded.evidence_event_ids_json""",
                (
                    d["source_id"], d["target_id"], d["trust"], d["affection"], d["respect"],
                    d["fear"], d["familiarity"], d["resentment"], d["obligation_milli"],
                    1 if d.get("is_friend") else 0, 1 if d.get("is_partner") else 0,
                    event.day, canonical_json(d.get("evidence_event_ids", [])),
                ),
            )
        elif t == "RELATIONSHIP_BATCH_UPDATED":
            conn.executemany(
                """UPDATE relationship SET trust = ?, familiarity = ?, resentment = ?
                   WHERE source_id = ? AND target_id = ?""",
                [(u[2], u[3], u[4], u[0], u[1]) for u in d["updates"]],
            )
        elif t == "PREGNANCY_STARTED":
            conn.execute(
                """INSERT INTO pregnancy(id, parent_a_id, parent_b_id, conception_day, due_day, status, household_id)
                   VALUES (?, ?, ?, ?, ?, 'active', ?)""",
                (d["pregnancy_id"], d["parent_a_id"], d["parent_b_id"], event.day, d["due_day"], d["household_id"]),
            )
            conn.execute(
                "INSERT INTO birth_reservation(id, pregnancy_id, kind, created_day, status) VALUES (?, ?, 'pregnancy', ?, 'reserved')",
                (d["reservation_id"], d["pregnancy_id"], event.day),
            )
            conn.execute(
                "UPDATE household SET last_child_attempt_day = ? WHERE id = ?",
                (event.day, d["household_id"]),
            )
        elif t == "BIRTH_COMPLETED":
            conn.execute("UPDATE pregnancy SET status = 'delivered' WHERE id = ?", (d["pregnancy_id"],))
            conn.execute("UPDATE birth_reservation SET status = 'fulfilled' WHERE pregnancy_id = ? AND status = 'reserved'", (d["pregnancy_id"],))
        elif t == "PREGNANCY_LOST":
            conn.execute("UPDATE pregnancy SET status = 'lost' WHERE id = ?", (d["pregnancy_id"],))
            conn.execute("UPDATE birth_reservation SET status = 'released' WHERE pregnancy_id = ? AND status = 'reserved'", (d["pregnancy_id"],))

        elif t == "SETTLEMENT_FOUNDED":
            conn.execute(
                "INSERT INTO settlement(id, name, center_x, center_y, founding_day, institution_id, status, public_account_id) VALUES (?, ?, ?, ?, ?, NULL, 'active', ?)",
                (d["id"], d["name"], d["center_x"], d["center_y"], event.day, d["public_account_id"]),
            )
            for cid in d.get("founder_ids", []):
                conn.execute("UPDATE citizen SET settlement_id = ? WHERE id = ?", (d["id"], cid))
        elif t == "CITIZEN_MIGRATED":
            conn.execute(
                "UPDATE citizen SET settlement_id = ? WHERE id = ?",
                (d["to_settlement_id"], d["citizen_id"]),
            )

        elif t == "INSTITUTION_CREATED":
            conn.execute(
                """INSERT INTO institution(id, name, kind, settlement_id, constitution, leader_id, term_start_day, term_days, treasury_account_id, legitimacy_milli, member_ids_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    d["id"], d["name"], d["kind"], d.get("settlement_id"), d["constitution"],
                    d.get("leader_id"), event.day, d.get("term_days", 90),
                    d["treasury_account_id"], d.get("legitimacy_milli", 700),
                    canonical_json(d["member_ids"]),
                ),
            )
            for mid in d["member_ids"]:
                conn.execute(
                    "INSERT OR IGNORE INTO membership(group_type, group_id, citizen_id, joined_day, left_day, role) VALUES ('institution', ?, ?, ?, NULL, ?)",
                    (d["id"], mid, event.day, "leader" if mid == d.get("leader_id") else "member"),
                )
            if d.get("settlement_id"):
                conn.execute(
                    "UPDATE settlement SET institution_id = COALESCE(institution_id, ?) WHERE id = ?",
                    (d["id"], d["settlement_id"]),
                )
        elif t == "INSTITUTION_MEMBERSHIP_CHANGED":
            conn.execute(
                "UPDATE institution SET member_ids_json = ? WHERE id = ?",
                (canonical_json(d["member_ids"]), d["institution_id"]),
            )
            if d["action"] == "join":
                conn.execute(
                    "INSERT OR REPLACE INTO membership(group_type, group_id, citizen_id, joined_day, left_day, role) VALUES ('institution', ?, ?, ?, NULL, 'member')",
                    (d["institution_id"], d["citizen_id"], event.day),
                )
            else:
                conn.execute(
                    "UPDATE membership SET left_day = ? WHERE group_type = 'institution' AND group_id = ? AND citizen_id = ?",
                    (event.day, d["institution_id"], d["citizen_id"]),
                )

        elif t == "PROPOSAL_CREATED":
            conn.execute(
                """INSERT INTO proposal(id, kind, initiator_id, institution_id, targets_json, terms_json, created_day, expiry_day, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'open')""",
                (
                    d["id"], d["kind"], d["initiator_id"], d.get("institution_id"),
                    canonical_json(d.get("targets", [])), canonical_json(d.get("terms", {})),
                    event.day, d["expiry_day"],
                ),
            )
        elif t == "PROPOSAL_RESPONDED":
            conn.execute(
                "INSERT OR REPLACE INTO proposal_response(proposal_id, citizen_id, choice, day) VALUES (?, ?, ?, ?)",
                (d["proposal_id"], d["citizen_id"], d["choice"], event.day),
            )
        elif t == "VOTE_CAST":
            conn.execute(
                "INSERT INTO proposal_vote(proposal_id, voter_id, choice, day, eligibility_snapshot_json) VALUES (?, ?, ?, ?, ?)",
                (d["proposal_id"], d["voter_id"], d["choice"], event.day, canonical_json(d.get("eligibility_snapshot", {}))),
            )
        elif t == "PROPOSAL_RESOLVED":
            conn.execute("UPDATE proposal SET status = ? WHERE id = ?", (d["status"], d["proposal_id"]))
        elif t == "LAW_ENACTED":
            conn.execute(
                "INSERT INTO law(id, institution_id, kind, parameter, enacted_day, repealed_day, vote_event_id) VALUES (?, ?, ?, ?, ?, NULL, ?)",
                (d["id"], d["institution_id"], d["kind"], d["parameter"], event.day, event.id),
            )
        elif t == "LAW_REPEALED":
            conn.execute("UPDATE law SET repealed_day = ? WHERE id = ?", (event.day, d["law_id"]))
        elif t == "ELECTION_RESOLVED":
            conn.execute(
                "UPDATE institution SET leader_id = ?, term_start_day = ? WHERE id = ?",
                (d["leader_id"], event.day, d["institution_id"]),
            )

        elif t == "CASE_OPENED":
            conn.execute(
                """INSERT INTO justice_case(id, institution_id, claimant_id, accused_id, offense, allegation_event_id,
                   evidence_ids_json, adjudicator_id, created_day, hearing_deadline_day, verdict, sanction_json, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, NULL, NULL, 'open')""",
                (
                    d["id"], d["institution_id"], d["claimant_id"], d["accused_id"], d["offense"],
                    d["allegation_event_id"], canonical_json(d.get("evidence_ids", [])),
                    event.day, d["hearing_deadline_day"],
                ),
            )
        elif t == "EVIDENCE_ADDED":
            conn.execute(
                "INSERT INTO evidence(id, case_id, kind, source_id, event_id, confidence_milli, day) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (d["id"], d["case_id"], d["kind"], d["source_id"], d["source_event_id"], d["confidence_milli"], event.day),
            )
            row = conn.execute("SELECT evidence_ids_json FROM justice_case WHERE id = ?", (d["case_id"],)).fetchone()
            ev_ids = json.loads(row["evidence_ids_json"])
            if d["id"] not in ev_ids:
                ev_ids.append(d["id"])
            conn.execute("UPDATE justice_case SET evidence_ids_json = ? WHERE id = ?", (canonical_json(ev_ids), d["case_id"]))
        elif t == "CASE_ADJUDICATED":
            conn.execute(
                "UPDATE justice_case SET adjudicator_id = ?, verdict = ?, sanction_json = ?, status = ? WHERE id = ?",
                (d["adjudicator_id"], d["verdict"], canonical_json(d.get("sanction", {})), d["status"], d["case_id"]),
            )
        elif t == "CASE_APPEALED":
            conn.execute(
                "UPDATE justice_case SET status = 'appealed' WHERE id = ?",
                (d["case_id"],),
            )
        elif t == "CITIZEN_DETAINED":
            conn.execute(
                "UPDATE citizen SET status = 'detained', detained_until_day = ? WHERE id = ?",
                (d["until_day"], d["citizen_id"]),
            )
        elif t == "CITIZEN_RELEASED":
            conn.execute(
                "UPDATE citizen SET status = 'alive', detained_until_day = NULL WHERE id = ? AND status = 'detained'",
                (d["citizen_id"],),
            )

        elif t == "CULTURE_CREATED":
            conn.execute(
                "INSERT INTO culture(id, name, practices_json, doctrine_tags_json, ideology_json, member_ids_json, origin_event_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    d["id"], d["name"], canonical_json(d["practices"]), canonical_json(d["doctrine_tags"]),
                    canonical_json(d["ideology"]), canonical_json(d["member_ids"]), event.id,
                ),
            )
        elif t == "CULTURE_JOINED":
            row = conn.execute("SELECT member_ids_json FROM culture WHERE id = ?", (d["culture_id"],)).fetchone()
            members = json.loads(row["member_ids_json"])
            if d["citizen_id"] not in members:
                members.append(d["citizen_id"])
            conn.execute("UPDATE culture SET member_ids_json = ? WHERE id = ?", (canonical_json(members), d["culture_id"]))

        elif t == "TECH_RESEARCH_PROGRESSED":
            conn.execute(
                """INSERT INTO technology(settlement_id, tech_id, research_points, status, unlock_event_id, unlocked_day, known_by_json)
                   VALUES (?, ?, ?, 'researching', NULL, NULL, '[]')
                   ON CONFLICT(settlement_id, tech_id) DO UPDATE SET research_points = excluded.research_points""",
                (d["settlement_id"], d["tech_id"], d["research_points"]),
            )
        elif t == "TECH_UNLOCKED":
            conn.execute(
                """INSERT INTO technology(settlement_id, tech_id, research_points, status, unlock_event_id, unlocked_day, known_by_json)
                   VALUES (?, ?, ?, 'unlocked', ?, ?, ?)
                   ON CONFLICT(settlement_id, tech_id) DO UPDATE SET
                   research_points = excluded.research_points, status = 'unlocked',
                   unlock_event_id = excluded.unlock_event_id, unlocked_day = excluded.unlocked_day,
                   known_by_json = excluded.known_by_json""",
                (
                    d["settlement_id"], d["tech_id"], d["research_points"], event.id,
                    event.day, canonical_json(d["known_by"]),
                ),
            )
        elif t == "KNOWLEDGE_TRANSFERRED":
            conn.execute(
                """INSERT INTO citizen_knowledge(citizen_id, tech_id, points, mastered, source_event_id)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(citizen_id, tech_id) DO UPDATE SET
                   points = excluded.points, mastered = excluded.mastered, source_event_id = excluded.source_event_id""",
                (d["citizen_id"], d["tech_id"], d["points"], 1 if d["mastered"] else 0, event.id),
            )
        elif t == "KNOWLEDGE_RECORD_CREATED":
            conn.execute(
                "INSERT INTO knowledge_record(id, settlement_id, tech_id, author_id, created_day, condition_bp, status) VALUES (?, ?, ?, ?, ?, 10000, 'intact')",
                (d["id"], d["settlement_id"], d["tech_id"], d["author_id"], event.day),
            )
        elif t == "KNOWLEDGE_RECORD_DAMAGED":
            conn.execute(
                "UPDATE knowledge_record SET condition_bp = ?, status = ? WHERE id = ?",
                (d["condition_bp"], d["status"], d["record_id"]),
            )
        elif t == "FACILITY_STATUS_UPDATED":
            conn.execute(
                "UPDATE facility SET operational = ?, power_required_milli = ?, power_supplied_milli = ?, last_used_day = ? WHERE structure_id = ?",
                (1 if d["operational"] else 0, d["power_required_milli"], d["power_supplied_milli"], d.get("last_used_day", event.day), d["structure_id"]),
            )
        elif t == "POWER_UPDATED":
            conn.execute(
                """INSERT INTO power_account(settlement_id, generated_milli, stored_milli, consumed_milli, lost_milli)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(settlement_id) DO UPDATE SET
                   generated_milli = excluded.generated_milli, stored_milli = excluded.stored_milli,
                   consumed_milli = excluded.consumed_milli, lost_milli = excluded.lost_milli""",
                (d["settlement_id"], d["generated_milli"], d["stored_milli"], d["consumed_milli"], d["lost_milli"]),
            )

        elif t == "TREATY_PROPOSED":
            conn.execute(
                "INSERT INTO treaty(id, parties_json, kind, terms_json, start_day, end_day, status) VALUES (?, ?, ?, ?, ?, ?, 'proposed')",
                (d["id"], canonical_json(d["parties"]), d["kind"], canonical_json(d.get("terms", {})), event.day, d["end_day"]),
            )
        elif t == "TREATY_STATUS_CHANGED":
            conn.execute("UPDATE treaty SET status = ? WHERE id = ?", (d["status"], d["treaty_id"]))

        elif t == "CONFLICT_DECLARED":
            conn.execute(
                "INSERT INTO conflict(id, parties_json, cause_event_id, status, objectives_json, readiness_json, supply_json, start_day, end_day) VALUES (?, ?, ?, 'active', ?, ?, ?, ?, NULL)",
                (
                    d["id"], canonical_json(d["parties"]), d["cause_event_id"],
                    canonical_json(d.get("objectives", {})), canonical_json(d.get("readiness", {})),
                    canonical_json(d.get("supply", {})), event.day,
                ),
            )
        elif t == "CONFLICT_UPDATED":
            conn.execute(
                "UPDATE conflict SET status = ?, readiness_json = ?, supply_json = ?, end_day = ? WHERE id = ?",
                (d["status"], canonical_json(d["readiness"]), canonical_json(d["supply"]), d.get("end_day"), d["conflict_id"]),
            )

        elif t == "SCHEDULED_EVENT_CREATED":
            conn.execute(
                "INSERT INTO scheduled_event(id, due_day, phase, priority, parent_event_id, kind, target_id, payload_json, status, cancel_reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', NULL)",
                (d["id"], d["due_day"], d["phase"], d["priority"], d["parent_event_id"], d["kind"], d.get("target_id"), canonical_json(d["payload"])),
            )
        elif t == "SCHEDULED_EVENT_APPLIED":
            conn.execute("UPDATE scheduled_event SET status = 'applied' WHERE id = ?", (d["scheduled_event_id"],))
        elif t == "SCHEDULED_EVENT_CANCELLED":
            conn.execute("UPDATE scheduled_event SET status = 'cancelled', cancel_reason = ? WHERE id = ?", (d["reason"], d["scheduled_event_id"]))

        elif t in ("CREATOR_COMMAND_APPLIED", "CREATOR_MESSAGE_RECEIVED", "CITIZEN_REPLIED_TO_CREATOR", "FESTIVAL_HELD", "WORLD_INITIALIZED", "PETITION_RECORDED"):
            if t == "CREATOR_MESSAGE_RECEIVED" and "public_text" in d or t == "CITIZEN_REPLIED_TO_CREATOR" and "public_text" in d:
                pt = d["public_text"]
                conn.execute(
                    "INSERT OR IGNORE INTO public_text(id, event_id, citizen_id, raw_hash, safe_text, withheld, withheld_reason) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (pt["id"], event.id, pt.get("citizen_id"), pt["raw_hash"], pt["safe_text"], 1 if pt.get("withheld") else 0, pt.get("withheld_reason")),
                )

        elif t == "WORLD_BOOTSTRAP_COMPLETED":
            conn.execute(
                "UPDATE world SET next_ids_json = ? WHERE id = ?",
                (canonical_json(d["next_ids"]), event.world_id),
            )
        elif t == "DAILY_METRICS_RECORDED":
            conn.execute(
                "INSERT OR REPLACE INTO metric_daily(day, metrics_json) VALUES (?, ?)",
                (event.day, canonical_json(d["metrics"])),
            )
            if "next_ids" in d:
                conn.execute(
                    "UPDATE world SET next_ids_json = ? WHERE id = ?",
                    (canonical_json(d["next_ids"]), event.world_id),
                )
        else:
            raise ReducerError(f"Unknown DomainEvent type: {t}")

    def _apply_ledger_transfer(self, conn: sqlite3.Connection, event_id: str, day: int, d: dict[str, Any]) -> None:
        qty = int(d["quantity"])
        if qty <= 0:
            raise ReducerError(f"Ledger transfer quantity must be > 0, got {qty}")
        debit = d["debit_account"]
        credit = d["credit_account"]
        res = d["resource_id"]
        reason = d["reason"]
        ledger_id = d["ledger_id"]

        debit_acct = conn.execute("SELECT kind FROM account WHERE id = ?", (debit,)).fetchone()
        credit_acct = conn.execute("SELECT kind FROM account WHERE id = ?", (credit,)).fetchone()
        if debit_acct is None or credit_acct is None:
            raise ReducerError(f"Missing account in ledger transfer: debit={debit}, credit={credit}")

        if debit_acct["kind"] != "source_sink":
            bal_row = conn.execute(
                "SELECT quantity FROM balance WHERE account_id = ? AND resource_id = ?",
                (debit, res),
            ).fetchone()
            cur = bal_row["quantity"] if bal_row is not None else 0
            if cur < qty:
                raise ReducerError(
                    f"Insufficient balance on {debit} for {res}: have {cur}, need {qty} (reason={reason})"
                )
            conn.execute(
                "UPDATE balance SET quantity = quantity - ? WHERE account_id = ? AND resource_id = ?",
                (qty, debit, res),
            )
        else:
            # Bookkeeping track on source_sink (can store cumulative issued as positive counter or negative? Keep balance >= 0 by tracking signed flow in ledger!)
            pass

        if credit_acct["kind"] != "source_sink":
            conn.execute(
                """INSERT INTO balance(account_id, resource_id, quantity, carry_milli)
                   VALUES (?, ?, ?, 0)
                   ON CONFLICT(account_id, resource_id) DO UPDATE SET quantity = quantity + excluded.quantity""",
                (credit, res, qty),
            )

        conn.execute(
            """INSERT INTO ledger(id, event_id, day, resource_id, debit_account, credit_account, quantity, reason)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (ledger_id, event_id, day, res, debit, credit, qty, reason),
        )
