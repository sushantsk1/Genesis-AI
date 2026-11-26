"""Skill XP, teaching, learning, durable knowledge records, and operational capability loss (§5.1, §25.4)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any


def award_skill_xp(
    conn: sqlite3.Connection,
    citizen_id: str,
    skill_id: str,
    xp_gain: int,
    emit_fn: Any,
    cause_ids: list[str],
    root_id: str,
) -> None:
    if xp_gain <= 0:
        return
    row = conn.execute(
        "SELECT level, xp FROM skill WHERE citizen_id = ? AND skill_id = ?",
        (citizen_id, skill_id),
    ).fetchone()
    cur_lvl = row["level"] if row else 0
    cur_xp = row["xp"] if row else 0
    total_xp = cur_xp + xp_gain
    gained_levels = total_xp // 100
    new_lvl = min(100, cur_lvl + gained_levels)
    rem_xp = total_xp % 100 if new_lvl < 100 else 0
    emit_fn(
        "SKILL_XP_GAINED",
        {"citizen_id": citizen_id, "skill_id": skill_id, "new_level": new_lvl, "new_xp": rem_xp, "xp_gained": xp_gain},
        actor_id=citizen_id,
        cause_ids=cause_ids,
        root_id=root_id,
    )


def transfer_knowledge_lesson(
    conn: sqlite3.Connection,
    teacher_id: str,
    learner_id: str,
    tech_id: str,
    emit_fn: Any,
    cause_ids: list[str],
    root_id: str,
    has_formal_education: bool = False,
) -> tuple[bool, int]:
    """Transfer bounded knowledge points (10/lesson, +5 with formal education) toward mastery (100)."""
    teacher_k = conn.execute(
        "SELECT mastered FROM citizen_knowledge WHERE citizen_id = ? AND tech_id = ?",
        (teacher_id, tech_id),
    ).fetchone()
    if teacher_k is None or not teacher_k["mastered"]:
        return False, 0

    learner_k = conn.execute(
        "SELECT points, mastered FROM citizen_knowledge WHERE citizen_id = ? AND tech_id = ?",
        (learner_id, tech_id),
    ).fetchone()
    cur_pts = learner_k["points"] if learner_k else 0
    gain = 15 if has_formal_education else 10
    new_pts = min(100, cur_pts + gain)
    mastered = new_pts >= 100
    emit_fn(
        "KNOWLEDGE_TRANSFERRED",
        {"citizen_id": learner_id, "tech_id": tech_id, "points": new_pts, "mastered": mastered, "teacher_id": teacher_id},
        actor_id=teacher_id,
        target_ids=[learner_id],
        cause_ids=cause_ids,
        root_id=root_id,
    )
    if mastered:
        c = conn.execute("SELECT settlement_id FROM citizen WHERE id = ?", (learner_id,)).fetchone()
        if c and c["settlement_id"]:
            trow = conn.execute(
                "SELECT * FROM technology WHERE settlement_id = ? AND tech_id = ?",
                (c["settlement_id"], tech_id),
            ).fetchone()
            if trow and trow["status"] == "unlocked":
                known = json.loads(trow["known_by_json"])
                if learner_id not in known:
                    known.append(learner_id)
                    emit_fn(
                        "TECH_UNLOCKED",
                        {
                            "settlement_id": c["settlement_id"],
                            "tech_id": tech_id,
                            "research_points": trow["research_points"],
                            "known_by": known,
                        },
                        actor_id=learner_id,
                        cause_ids=cause_ids,
                        root_id=root_id,
                    )
    return True, new_pts


def has_operational_knowledge(conn: sqlite3.Connection, settlement_id: str, tech_id: str) -> bool:
    """Return True if settlement unlocked tech AND either a living resident mastered it OR an intact knowledge_record exists (§25.4)."""
    trow = conn.execute(
        "SELECT status FROM technology WHERE settlement_id = ? AND tech_id = ?",
        (settlement_id, tech_id),
    ).fetchone()
    if trow is None or trow["status"] != "unlocked":
        return False
    living_master = conn.execute(
        """SELECT 1 FROM citizen_knowledge ck JOIN citizen c ON ck.citizen_id = c.id
           WHERE ck.tech_id = ? AND ck.mastered = 1 AND c.status != 'dead' AND c.settlement_id = ? LIMIT 1""",
        (tech_id, settlement_id),
    ).fetchone()
    if living_master is not None:
        return True
    intact_record = conn.execute(
        "SELECT 1 FROM knowledge_record WHERE settlement_id = ? AND tech_id = ? AND status = 'intact' AND condition_bp >= 2000 LIMIT 1",
        (settlement_id, tech_id),
    ).fetchone()
    return intact_record is not None
