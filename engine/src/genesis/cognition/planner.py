"""Declarative multi-day plan lifecycle, expiry, and goal reassessment (§24.2, §25.3)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from genesis.config import GenesisBundle
from genesis.domain.action import Intent, PlanCandidate
from genesis.ids import IdAllocator


def step_daily_plans_and_goals(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    day: int,
    emit_fn: Any,
    ids: IdAllocator,
    root_ev_id: str,
) -> None:
    """Expire plans past declared horizon (max 90d), interrupt on urgent needs, and reassess every 14d (§24.2, §25.3)."""
    for p in conn.execute("SELECT * FROM plan WHERE status = 'active' ORDER BY id").fetchall():
        if day >= p["expiry_day"]:
            emit_fn(
                "PLAN_STATUS_CHANGED",
                {"plan_id": p["id"], "status": "expired", "interrupt_reason": "horizon_reached"},
                actor_id=p["citizen_id"],
                cause_ids=[root_ev_id],
                root_id=root_ev_id,
            )
            continue
        c = conn.execute("SELECT hunger_milli, thirst_milli, health_milli FROM citizen WHERE id = ?", (p["citizen_id"],)).fetchone()
        if c and (c["hunger_milli"] >= 850 or c["thirst_milli"] >= 850 or c["health_milli"] <= 200):
            emit_fn(
                "PLAN_STATUS_CHANGED",
                {"plan_id": p["id"], "status": "interrupted", "interrupt_reason": "urgent_survival_override"},
                actor_id=p["citizen_id"],
                cause_ids=[root_ev_id],
                root_id=root_ev_id,
            )

    # Reassess goals every 14 days for living citizens >= 13 years
    reassess_days = bundle.balance["cognition"]["goal_reassess_days"]
    reassessed_cids: list[str] = []
    active_goal_cids = {
        r["citizen_id"]
        for r in conn.execute("SELECT DISTINCT citizen_id FROM goal WHERE status = 'active'").fetchall()
    }
    for c in conn.execute("SELECT * FROM citizen WHERE status != 'dead' ORDER BY id").fetchall():
        age = max(0, (day - c["birth_day"]) // 365)
        if age < 13:
            continue
        if day - c["last_goal_reassess_day"] >= reassess_days:
            reassessed_cids.append(c["id"])
            if c["id"] not in active_goal_cids:
                pers = json.loads(c["personality_json"])
                kind = "learn_invention" if pers["curiosity"] > 650 else ("accumulate_savings" if pers["ambition"] > 650 else "improve_community")
                emit_fn(
                    "GOAL_CREATED",
                    {
                        "id": ids.next_id("goal"),
                        "citizen_id": c["id"],
                        "kind": kind,
                        "priority_milli": 650,
                        "progress_milli": 0,
                        "is_long_term": False,
                        "deadline_day": day + 60,
                    },
                    actor_id=c["id"],
                    cause_ids=[root_ev_id],
                    root_id=root_ev_id,
                )
    if reassessed_cids:
        emit_fn(
            "GOAL_REASSESSMENT_BATCH",
            {"citizen_ids": reassessed_cids},
            cause_ids=[root_ev_id],
            root_id=root_ev_id,
        )


def activate_selected_plan(
    conn: sqlite3.Connection,
    ids: IdAllocator,
    intent: Intent,
    plan_candidates: list[PlanCandidate],
    decision_event_id: str,
    day: int,
    emit_fn: Any,
    cause_ids: list[str],
    root_id: str,
) -> None:
    if not intent.plan_candidate_id or not intent.horizon_days:
        return
    pc = next((p for p in plan_candidates if p.plan_candidate_id == intent.plan_candidate_id), None)
    if pc is None or intent.horizon_days not in pc.allowed_horizons:
        return
    existing = conn.execute("SELECT 1 FROM plan WHERE citizen_id = ? AND status = 'active' LIMIT 1", (intent.actor_id,)).fetchone()
    if existing is not None:
        return
    horizon = min(90, int(intent.horizon_days))
    emit_fn(
        "PLAN_CREATED",
        {
            "id": ids.next_id("plan"),
            "citizen_id": intent.actor_id,
            "origin_decision_event": decision_event_id,
            "origin_mode": intent.decision_mode,
            "goal_id": None,
            "template_id": pc.template_id,
            "target_ids": pc.target_ids,
            "review_due_day": day + min(14, horizon),
            "expiry_day": day + horizon,
        },
        actor_id=intent.actor_id,
        cause_ids=cause_ids,
        root_id=root_id,
    )
