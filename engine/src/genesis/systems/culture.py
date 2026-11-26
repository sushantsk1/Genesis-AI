"""Fictional cultures, belief groups, practices, and festivals (§10.3)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from genesis.config import GenesisBundle
from genesis.systems.economy import get_balance


def hold_cultural_festival(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    culture_id: str,
    organizer_id: str,
    practice_id: str,
    day: int,
    emit_fn: Any,
    ids: Any,
    cause_ids: list[str],
    root_id: str,
) -> tuple[bool, str]:
    cult = conn.execute("SELECT * FROM culture WHERE id = ?", (culture_id,)).fetchone()
    if cult is None:
        return False, "unknown_culture"
    practice = next((p for p in bundle.content.cultures["practices"] if p["id"] == practice_id), None)
    if practice is None:
        return False, "unknown_practice"

    org = conn.execute("SELECT * FROM citizen WHERE id = ? AND status != 'dead'", (organizer_id,)).fetchone()
    if org is None:
        return False, "invalid_organizer"

    members = [
        m for m in json.loads(cult["member_ids_json"])
        if conn.execute("SELECT 1 FROM citizen WHERE id = ? AND status != 'dead'", (m,)).fetchone() is not None
    ]
    total_food_needed = practice["food_cost_milli"] * len(members)
    if total_food_needed > 0:
        avail = get_balance(conn, org["account_id"], "food")
        if avail < total_food_needed:
            return False, "insufficient_festival_food"
        emit_fn(
            "LEDGER_TRANSFER",
            {
                "ledger_id": ids.next_id("ledger"),
                "debit_account": org["account_id"],
                "credit_account": "sink_consumption",
                "resource_id": "food",
                "quantity": total_food_needed,
                "reason": f"festival_{practice_id}",
            },
            actor_id=organizer_id,
            cause_ids=cause_ids,
            root_id=root_id,
        )

    for mid in members:
        m_row = conn.execute("SELECT emotion_json FROM citizen WHERE id = ?", (mid,)).fetchone()
        if m_row:
            emo = json.loads(m_row["emotion_json"])
            emo["joy"] = min(1000, emo["joy"] + practice["morale_bonus_milli"])
            emo["loneliness"] = max(0, emo["loneliness"] - 80)
            emit_fn("CITIZEN_EMOTION_UPDATED", {"citizen_id": mid, "emotion": emo}, actor_id=mid, cause_ids=cause_ids, root_id=root_id)

    emit_fn("FESTIVAL_HELD", {"culture_id": culture_id, "practice_id": practice_id, "participants": members}, actor_id=organizer_id, cause_ids=cause_ids, root_id=root_id)
    return True, "ok"
