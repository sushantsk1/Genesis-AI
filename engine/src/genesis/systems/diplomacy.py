"""Inter-settlement treaties and breach detection (§10.4)."""

from __future__ import annotations

import sqlite3
from typing import Any


def step_daily_diplomacy(
    conn: sqlite3.Connection,
    day: int,
    emit_fn: Any,
    root_ev_id: str,
) -> None:
    for tr in conn.execute("SELECT * FROM treaty WHERE status = 'active' AND end_day <= ? ORDER BY id", (day,)).fetchall():
        emit_fn("TREATY_STATUS_CHANGED", {"treaty_id": tr["id"], "status": "expired"}, cause_ids=[root_ev_id], root_id=root_ev_id)
