"""Technology research, DAG unlocks, power grid & outages (§11, §24.10)."""

from __future__ import annotations

import sqlite3
from typing import Any

from genesis.config import GenesisBundle
from genesis.systems.economy import get_balance
from genesis.systems.education import has_operational_knowledge


def settlement_era(conn: sqlite3.Connection, bundle: GenesisBundle, settlement_id: str) -> str:
    """Compute highest implemented tier with sustained actual operational use (§11)."""
    tiers = ["agricultural", "early_metallurgy", "medieval", "early_industrial", "electrical", "modern", "advanced", "futuristic"]
    highest = "agricultural"
    unlocked = {
        r["tech_id"]
        for r in conn.execute("SELECT tech_id FROM technology WHERE settlement_id = ? AND status = 'unlocked'", (settlement_id,)).fetchall()
    }
    for t_id in unlocked:
        tdef = bundle.content.technologies.get(t_id)
        if tdef and has_operational_knowledge(conn, settlement_id, t_id) and tiers.index(tdef.tier) > tiers.index(highest):
            highest = tdef.tier
    return highest


def can_research_tech(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    settlement_id: str,
    tech_id: str,
) -> tuple[bool, str]:
    tdef = bundle.content.technologies.get(tech_id)
    if tdef is None:
        return False, "unknown_tech"
    cur = conn.execute(
        "SELECT status FROM technology WHERE settlement_id = ? AND tech_id = ?",
        (settlement_id, tech_id),
    ).fetchone()
    if cur and cur["status"] == "unlocked":
        return False, "already_unlocked"

    unlocked = {
        r["tech_id"]
        for r in conn.execute("SELECT tech_id FROM technology WHERE settlement_id = ? AND status = 'unlocked'", (settlement_id,)).fetchall()
    }
    for prereq in tdef.prerequisites:
        if prereq not in unlocked:
            return False, f"missing_prerequisite:{prereq}"

    fac = conn.execute(
        "SELECT 1 FROM structure WHERE settlement_id = ? AND kind = ? AND status = 'active' LIMIT 1",
        (settlement_id, tdef.facility),
    ).fetchone()
    if fac is None:
        return False, f"missing_facility:{tdef.facility}"

    return True, "ok"


def update_daily_power_grid(
    conn: sqlite3.Connection,
    bundle: GenesisBundle,
    day: int,
    emit_fn: Any,
    ids: Any,
    root_ev_id: str,
) -> None:
    """Update settlement power generation, grid losses, and disable powered facilities during outages (§11, §18.2)."""
    for st in conn.execute("SELECT id, public_account_id FROM settlement WHERE status = 'active' ORDER BY id").fetchall():
        sid = st["id"]
        has_grid = has_operational_knowledge(conn, sid, "grid")
        has_elec = has_operational_knowledge(conn, sid, "electricity")
        if not has_elec:
            continue
        pa = conn.execute("SELECT * FROM power_account WHERE settlement_id = ?", (sid,)).fetchone()
        stored = pa["stored_milli"] if pa else 0

        # Active generators/renewables/fusion reactors supply power from fuel if available
        generated = 0
        for gen in conn.execute(
            "SELECT * FROM structure WHERE settlement_id = ? AND kind IN ('generator', 'solar_wind_array', 'fusion_reactor') AND status = 'active' ORDER BY id",
            (sid,),
        ).fetchall():
            if gen["kind"] == "solar_wind_array":
                world = conn.execute("SELECT weather_pattern FROM world LIMIT 1").fetchone()
                generated += 8000 if world["weather_pattern"] in ("clear", "cloud") else 4000
            elif gen["kind"] == "generator":
                fuel_avail = get_balance(conn, st["public_account_id"], "fuel")
                if fuel_avail >= 2000:
                    emit_fn(
                        "LEDGER_TRANSFER",
                        {
                            "ledger_id": ids.next_id("ledger"),
                            "debit_account": st["public_account_id"],
                            "credit_account": "sink_conversion",
                            "resource_id": "fuel",
                            "quantity": 2000,
                            "reason": "generator_fuel",
                        },
                        cause_ids=[root_ev_id],
                        root_id=root_ev_id,
                    )
                    generated += 10000
            elif gen["kind"] == "fusion_reactor":
                ff_avail = get_balance(conn, st["public_account_id"], "fusion_fuel")
                if ff_avail >= 1000:
                    emit_fn(
                        "LEDGER_TRANSFER",
                        {
                            "ledger_id": ids.next_id("ledger"),
                            "debit_account": st["public_account_id"],
                            "credit_account": "sink_conversion",
                            "resource_id": "fusion_fuel",
                            "quantity": 1000,
                            "reason": "fusion_fuel",
                        },
                        cause_ids=[root_ev_id],
                        root_id=root_ev_id,
                    )
                    generated += 40000

        # Wiring losses (10% without grid, 5% with grid)
        loss_bp = 500 if has_grid else 1000
        lost = (generated * loss_bp) // 10000
        available = stored + generated - lost
        consumed = 0

        for fac in conn.execute(
            """SELECT f.*, s.kind FROM facility f JOIN structure s ON f.structure_id = s.id
               WHERE f.settlement_id = ? AND f.power_required_milli > 0 ORDER BY f.structure_id""",
            (sid,),
        ).fetchall():
            req = fac["power_required_milli"]
            if available >= req:
                available -= req
                consumed += req
                emit_fn(
                    "FACILITY_STATUS_UPDATED",
                    {"structure_id": fac["structure_id"], "operational": True, "power_required_milli": req, "power_supplied_milli": req, "last_used_day": fac["last_used_day"]},
                    cause_ids=[root_ev_id],
                    root_id=root_ev_id,
                )
            else:
                emit_fn(
                    "FACILITY_STATUS_UPDATED",
                    {"structure_id": fac["structure_id"], "operational": False, "power_required_milli": req, "power_supplied_milli": 0, "last_used_day": fac["last_used_day"]},
                    cause_ids=[root_ev_id],
                    root_id=root_ev_id,
                )

        emit_fn(
            "POWER_UPDATED",
            {
                "settlement_id": sid,
                "generated_milli": generated,
                "stored_milli": min(50000, available),
                "consumed_milli": consumed,
                "lost_milli": lost,
            },
            cause_ids=[root_ev_id],
            root_id=root_ev_id,
        )
