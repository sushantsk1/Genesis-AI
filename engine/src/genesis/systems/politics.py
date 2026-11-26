"""Settlements, institutions, elections, typed laws, voting, and taxes (§10.2)."""

from __future__ import annotations

import json
import math
import sqlite3
from typing import Any

from genesis.config import GenesisBundle


def tally_due_proposals(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    day: int,
    emit_fn: Any,
    ids: Any,
    root_ev_id: str,
) -> None:
    """Resolve open proposals and elections whose voting deadline has arrived (§10.2)."""
    for prop in conn.execute(
        "SELECT * FROM proposal WHERE status = 'open' AND expiry_day <= ? ORDER BY id",
        (day,),
    ).fetchall():
        terms = json.loads(prop["terms_json"])
        if prop["kind"] == "barter":
            escrow_acct = terms.get("escrow_account_id")
            offer_res = terms.get("offer_resource")
            if escrow_acct and offer_res:
                from genesis.systems.economy import get_balance
                rem_q = get_balance(conn, escrow_acct, offer_res)
                if rem_q > 0:
                    init_c = conn.execute("SELECT account_id FROM citizen WHERE id = ?", (prop["initiator_id"],)).fetchone()
                    if init_c:
                        emit_fn(
                            "LEDGER_TRANSFER",
                            {
                                "ledger_id": ids.next_id("ledger"),
                                "debit_account": escrow_acct,
                                "credit_account": init_c["account_id"],
                                "resource_id": offer_res,
                                "quantity": rem_q,
                                "reason": "barter_expired_refund",
                            },
                            actor_id=prop["initiator_id"],
                            cause_ids=[root_ev_id],
                            root_id=root_ev_id,
                        )
            emit_fn("PROPOSAL_RESOLVED", {"proposal_id": prop["id"], "status": "expired"}, cause_ids=[root_ev_id], root_id=root_ev_id)
            continue
        inst_id = prop["institution_id"]
        if not inst_id:
            emit_fn("PROPOSAL_RESOLVED", {"proposal_id": prop["id"], "status": "rejected"}, cause_ids=[root_ev_id], root_id=root_ev_id)
            continue

        inst = conn.execute("SELECT * FROM institution WHERE id = ?", (inst_id,)).fetchone()
        if inst is None:
            emit_fn("PROPOSAL_RESOLVED", {"proposal_id": prop["id"], "status": "rejected"}, cause_ids=[root_ev_id], root_id=root_ev_id)
            continue

        members = [
            m for m in json.loads(inst["member_ids_json"])
            if conn.execute("SELECT 1 FROM citizen WHERE id = ? AND status != 'dead'", (m,)).fetchone() is not None
        ]
        quorum = math.ceil(len(members) * 0.5) if members else 1
        votes = conn.execute("SELECT * FROM proposal_vote WHERE proposal_id = ? ORDER BY voter_id", (prop["id"],)).fetchall()

        if prop["kind"] == "election":
            if len(votes) < quorum:
                emit_fn("PROPOSAL_RESOLVED", {"proposal_id": prop["id"], "status": "failed_quorum"}, cause_ids=[root_ev_id], root_id=root_ev_id)
                continue
            counts: dict[str, int] = {}
            for v in votes:
                counts[v["choice"]] = counts.get(v["choice"], 0) + 1
            # Plurality with deterministic tie-break by candidate ID
            winner = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
            emit_fn("ELECTION_RESOLVED", {"institution_id": inst_id, "leader_id": winner}, cause_ids=[root_ev_id], root_id=root_ev_id)
            emit_fn("PROPOSAL_RESOLVED", {"proposal_id": prop["id"], "status": "passed"}, cause_ids=[root_ev_id], root_id=root_ev_id)
        else:
            yes = sum(1 for v in votes if v["choice"] == "yes")
            no = sum(1 for v in votes if v["choice"] == "no")
            valid_votes = yes + no
            if valid_votes < quorum:
                emit_fn("PROPOSAL_RESOLVED", {"proposal_id": prop["id"], "status": "failed_quorum"}, cause_ids=[root_ev_id], root_id=root_ev_id)
                continue
            is_const = bool(terms.get("constitutional", False))
            passed = (yes * 3 >= valid_votes * 2) if is_const else (yes > no)
            if passed:
                emit_fn("PROPOSAL_RESOLVED", {"proposal_id": prop["id"], "status": "passed"}, cause_ids=[root_ev_id], root_id=root_ev_id)
                if prop["kind"] == "law":
                    emit_fn(
                        "LAW_ENACTED",
                        {
                            "id": ids.next_id("law"),
                            "institution_id": inst_id,
                            "kind": terms["law_kind"],
                            "parameter": int(terms["parameter"]),
                        },
                        cause_ids=[root_ev_id],
                        root_id=root_ev_id,
                    )
                elif prop["kind"] == "repeal_law" and "law_id" in terms:
                    emit_fn("LAW_REPEALED", {"law_id": terms["law_id"]}, cause_ids=[root_ev_id], root_id=root_ev_id)
            else:
                emit_fn("PROPOSAL_RESOLVED", {"proposal_id": prop["id"], "status": "rejected"}, cause_ids=[root_ev_id], root_id=root_ev_id)


def active_tax_rate_bp(conn: sqlite3.Connection, settlement_id: str | None, law_kind: str) -> int:
    if not settlement_id:
        return 0
    row = conn.execute(
        """SELECT l.parameter FROM law l
           JOIN institution i ON l.institution_id = i.id
           WHERE i.settlement_id = ? AND l.kind = ? AND l.repealed_day IS NULL
           ORDER BY l.enacted_day DESC, l.id DESC LIMIT 1""",
        (settlement_id, law_kind),
    ).fetchone()
    return min(3000, max(0, int(row["parameter"]))) if row else 0
