"""Building placement, construction tasks, repair, and demolition (§7)."""

from __future__ import annotations

import sqlite3
from typing import Any

from genesis.config import GenesisBundle


def is_tile_buildable(conn: sqlite3.Connection, x: int, y: int, kind: str) -> bool:
    t = conn.execute("SELECT * FROM tile WHERE x = ? AND y = ?", (x, y)).fetchone()
    if t is None:
        return False
    if kind == "bridge":
        if t["biome"] != "river":
            return False
    else:
        if not t["passable"] or t["biome"] in ("river", "lake", "mountain"):
            return False
    if kind not in ("road", "bridge"):
        existing = conn.execute(
            "SELECT 1 FROM structure WHERE x = ? AND y = ? AND status != 'ruined' AND kind NOT IN ('road', 'bridge')",
            (x, y),
        ).fetchone()
        if existing is not None:
            return False
    return True


def find_nearby_build_site(conn: sqlite3.Connection, cx: int, cy: int, kind: str, radius: int = 5) -> tuple[int, int] | None:
    for r in range(1, radius + 1):
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                if abs(dx) + abs(dy) != r:
                    continue
                if is_tile_buildable(conn, cx + dx, cy + dy, kind):
                    return (cx + dx, cy + dy)
    return None


def salvage_demolish(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    structure_id: str,
    credit_account_id: str,
    emit_fn: Any,
    ids: Any,
    cause_ids: list[str],
    root_id: str,
) -> None:
    s = conn.execute("SELECT * FROM structure WHERE id = ?", (structure_id,)).fetchone()
    if s is None or s["status"] == "ruined":
        return
    bdef = bundle.content.buildings.get(s["kind"])
    salvage_bp = bundle.balance["economy"]["demolish_salvage_cap_bp"]
    if bdef:
        for res, units in bdef.materials.items():
            res_def = bundle.content.resources[res]
            qty = (units * salvage_bp) // 10000 if res_def.discrete else (units * 1000 * salvage_bp) // 10000
            if qty > 0:
                emit_fn(
                    "LEDGER_TRANSFER",
                    {
                        "ledger_id": ids.next_id("ledger"),
                        "debit_account": "src_production",
                        "credit_account": credit_account_id,
                        "resource_id": res,
                        "quantity": qty,
                        "reason": "demolish_salvage",
                    },
                    cause_ids=cause_ids,
                    root_id=root_id,
                )
    emit_fn("STRUCTURE_DEMOLISHED", {"structure_id": structure_id}, cause_ids=cause_ids, root_id=root_id)
