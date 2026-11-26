"""Theft, witness observation, evidence, adjudication, and bounded sanctions (§10.2)."""

from __future__ import annotations

import sqlite3
from typing import Any

from genesis.systems.economy import get_balance


def adjudicate_case(
    conn: sqlite3.Connection,
    case_id: str,
    adjudicator_id: str,
    day: int,
    emit_fn: Any,
    ids: Any,
    cause_ids: list[str],
    root_id: str,
) -> tuple[bool, str]:
    """Adjudicate a justice case requiring >=0.75 confidence and >=2 independent sources or direct verified evidence."""
    case = conn.execute("SELECT * FROM justice_case WHERE id = ?", (case_id,)).fetchone()
    if case is None or case["status"] not in ("open", "appealed"):
        return False, "case_not_open"
    if case["status"] == "appealed" and case["adjudicator_id"] == adjudicator_id:
        return False, "same_adjudicator_cannot_hear_appeal"

    ev_rows = conn.execute("SELECT * FROM evidence WHERE case_id = ?", (case_id,)).fetchall()
    independent_sources = {r["source_id"] for r in ev_rows}
    has_direct = any(r["kind"] == "direct_physical" and r["confidence_milli"] >= 750 for r in ev_rows)
    max_conf = max((r["confidence_milli"] for r in ev_rows), default=0)

    if max_conf >= 750 and (len(independent_sources) >= 2 or has_direct):
        verdict = "guilty"
        # Bounded sanction: restitution/fine up to 200 cents or detention up to 3 days
        accused = conn.execute("SELECT * FROM citizen WHERE id = ?", (case["accused_id"],)).fetchone()
        claimant = conn.execute("SELECT * FROM citizen WHERE id = ?", (case["claimant_id"],)).fetchone()
        fine_cents = 150
        sanction: dict[str, Any] = {"fine_cents": 0, "detained_days": 0}
        if accused and accused["status"] != "dead":
            gold = get_balance(conn, accused["account_id"], "gold")
            paid = min(gold, fine_cents)
            if paid > 0 and claimant:
                emit_fn(
                    "LEDGER_TRANSFER",
                    {
                        "ledger_id": ids.next_id("ledger"),
                        "debit_account": accused["account_id"],
                        "credit_account": claimant["account_id"],
                        "resource_id": "gold",
                        "quantity": paid,
                        "reason": "justice_restitution",
                    },
                    actor_id=adjudicator_id,
                    cause_ids=cause_ids,
                    root_id=root_id,
                )
                sanction["fine_cents"] = paid
            if paid < fine_cents:
                detain_days = 3
                emit_fn(
                    "CITIZEN_DETAINED",
                    {"citizen_id": accused["id"], "until_day": day + detain_days},
                    actor_id=adjudicator_id,
                    cause_ids=cause_ids,
                    root_id=root_id,
                )
                sanction["detained_days"] = detain_days
        emit_fn(
            "CASE_ADJUDICATED",
            {"case_id": case_id, "adjudicator_id": adjudicator_id, "verdict": verdict, "sanction": sanction, "status": "closed"},
            actor_id=adjudicator_id,
            cause_ids=cause_ids,
            root_id=root_id,
        )
        return True, "guilty"
    else:
        emit_fn(
            "CASE_ADJUDICATED",
            {"case_id": case_id, "adjudicator_id": adjudicator_id, "verdict": "insufficient_evidence", "sanction": {}, "status": "acquitted"},
            actor_id=adjudicator_id,
            cause_ids=cause_ids,
            root_id=root_id,
        )
        return True, "acquitted"
