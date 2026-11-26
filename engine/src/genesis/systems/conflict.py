"""Abstract aggregate conflict and peace resolution (§10.4)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from genesis.rng import RandomStream
from genesis.systems.economy import get_balance


def step_daily_conflicts(
    conn: sqlite3.Connection,
    day: int,
    emit_fn: Any,
    ids: Any,
    root_ev_id: str,
) -> None:
    world = conn.execute("SELECT seed FROM world LIMIT 1").fetchone()
    for cf in conn.execute("SELECT * FROM conflict WHERE status = 'active' ORDER BY id").fetchall():
        parties = json.loads(cf["parties_json"])
        readiness = json.loads(cf["readiness_json"])
        supply = json.loads(cf["supply_json"])

        # Each side consumes food supply daily; if unable to sustain, conflict ends
        ended = False
        for sid in parties:
            st = conn.execute("SELECT public_account_id FROM settlement WHERE id = ?", (sid,)).fetchone()
            if st is None:
                ended = True
                break
            food_avail = get_balance(conn, st["public_account_id"], "food")
            cost = 2000
            if food_avail < cost:
                ended = True
                break
            emit_fn(
                "LEDGER_TRANSFER",
                {
                    "ledger_id": ids.next_id("ledger"),
                    "debit_account": st["public_account_id"],
                    "credit_account": "sink_consumption",
                    "resource_id": "food",
                    "quantity": cost,
                    "reason": "conflict_supply",
                },
                cause_ids=[root_ev_id],
                root_id=root_ev_id,
            )
            supply[sid] = max(0, supply.get(sid, 100) - 5)

        if ended:
            emit_fn(
                "CONFLICT_UPDATED",
                {"conflict_id": cf["id"], "status": "ended_exhaustion", "readiness": readiness, "supply": supply, "end_day": day},
                cause_ids=[root_ev_id],
                root_id=root_ev_id,
            )
            continue

        rng = RandomStream(world["seed"], day, "SOCIAL", "conflict", cf["id"], "skirmish")
        for sid in parties:
            readiness[sid] = max(0, readiness.get(sid, 100) - rng.rand_range(1, 5))

        emit_fn(
            "CONFLICT_UPDATED",
            {"conflict_id": cf["id"], "status": "active", "readiness": readiness, "supply": supply, "end_day": None},
            cause_ids=[root_ev_id],
            root_id=root_ev_id,
        )
